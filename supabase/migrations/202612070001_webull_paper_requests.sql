-- Only the Edge Function's service role can call these RPCs.
create schema if not exists crier_webull_paper;
revoke all on schema crier_webull_paper from public, anon, authenticated;

create table crier_webull_paper.requests (
  id bigint generated always as identity primary key,
  owner uuid not null,
  request_key text not null check (length(request_key) <= 80),
  method text not null check (method in ('GET', 'POST')),
  path text not null check (length(path) <= 512),
  body jsonb,
  created_at timestamptz not null default clock_timestamp(),
  expires_at timestamptz not null default (clock_timestamp() + interval '10 seconds'),
  claim uuid,
  result jsonb,
  unique (owner, request_key)
);
alter table crier_webull_paper.requests enable row level security;
create index on crier_webull_paper.requests (owner, id) where claim is null;

create function public.crier_webull_enqueue(p_owner uuid, p_key text, p_method text, p_path text, p_body jsonb)
returns bigint language plpgsql security definer set search_path = '' as $$
declare saved crier_webull_paper.requests%rowtype;
begin
  perform pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(p_owner::text, 4));
  delete from crier_webull_paper.requests
    where owner = p_owner and method = 'GET'
      and created_at < clock_timestamp() - interval '15 minutes';
  select * into saved from crier_webull_paper.requests where owner = p_owner and request_key = p_key;
  if found then
    if saved.method is distinct from p_method or saved.path is distinct from p_path
        or saved.body is distinct from p_body then return null; end if;
    return saved.id;
  end if;
  if (select count(*) from crier_webull_paper.requests where owner = p_owner
      and created_at > clock_timestamp() - interval '60 seconds') >= 60 then
    return -1;
  end if;
  insert into crier_webull_paper.requests(owner, request_key, method, path, body)
    values (p_owner, p_key, p_method, p_path, p_body) returning id into saved.id;
  return saved.id;
end;
$$;

create function public.crier_webull_claim(p_owner uuid)
returns jsonb language sql security definer set search_path = '' as $$
  with candidate as (
    select id from crier_webull_paper.requests
    where owner = p_owner and claim is null and expires_at > clock_timestamp()
    order by id limit 1 for update skip locked
  ), leased as (
    update crier_webull_paper.requests as r set claim = pg_catalog.gen_random_uuid()
    from candidate where r.id = candidate.id
    returning r.id, r.claim, r.method, r.path, r.body, r.expires_at
  )
  select to_jsonb(leased) from leased;
$$;

create function public.crier_webull_finish(p_owner uuid, p_id bigint, p_claim uuid, p_result jsonb)
returns boolean language sql security definer set search_path = '' as $$
  with settled as (
    update crier_webull_paper.requests set result = p_result
    where owner = p_owner and id = p_id and claim = p_claim and result is null
      and octet_length(p_result::text) <= 8192
    returning id
  ) select exists(select 1 from settled);
$$;

create function public.crier_webull_result(p_owner uuid, p_id bigint)
returns jsonb language sql stable security definer set search_path = '' as $$
  select result from crier_webull_paper.requests where owner = p_owner and id = p_id;
$$;

revoke execute on function public.crier_webull_enqueue(uuid,text,text,text,jsonb),
  public.crier_webull_claim(uuid), public.crier_webull_finish(uuid,bigint,uuid,jsonb),
  public.crier_webull_result(uuid,bigint) from public, anon, authenticated;
grant execute on function public.crier_webull_enqueue(uuid,text,text,text,jsonb),
  public.crier_webull_claim(uuid), public.crier_webull_finish(uuid,bigint,uuid,jsonb),
  public.crier_webull_result(uuid,bigint) to service_role;
