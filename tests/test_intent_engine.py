from datetime import datetime, timedelta, timezone
from uuid import uuid4
import pytest
from crier.intent_engine import IntentEngine

class Broker:
    def __init__(self):
        self.orders = {}; self.sent = []; self.available = 100; self.timeout = False; self.on_submit = None
    def verify(self, environment):
        if environment != 'paper': raise ValueError('environment mismatch')
        return 'test-account'
    def lookup(self, cid): return self.orders.get(cid)
    def submit(self, order):
        self.sent.append(order)
        row = dict(order, id=order['client_order_id'], status='new', filled_qty='0')
        self.orders[row['id']] = row
        if self.on_submit: self.on_submit()
        if self.timeout: raise TimeoutError()
        return row
    def cancel(self, oid): self.orders[oid]['status'] = 'canceled'
    def position(self, symbol): return self.available

def event(action='enter', sequence=1, trade_id=None, **changes):
    now = datetime.now(timezone.utc)
    result = dict(version=1,event_id=str(uuid4()),trade_id=trade_id or str(uuid4()),sequence=sequence,action=action,environment='paper',symbol='AAPL',asset='stock',quantity=10,limit_price='10.00',created_at=now.isoformat(),expires_at=(now+timedelta(seconds=20)).isoformat())
    result.update(changes); return result

@pytest.fixture
def pair(tmp_path):
    b=Broker(); e=IntentEngine(tmp_path/'intent.db', b); e.save_settings({'enabled':True}); return e,b

def test_cancel_before_enter(pair):
    e,b=pair; x=event('cancel',2); e.accept(x); e.accept(event(trade_id=x['trade_id'])); e.tick(); assert not b.sent


@pytest.mark.parametrize('changes', [
    {'filled_qty':'1.5'}, {'status':'unrecognized_status'},
    {'id':''}, {'id':None}, {'id':42},
    {'filled_avg_price':'-0.20'}, {'filled_avg_price':'NaN'},
    {'filled_avg_price':'Infinity'}, {'filled_avg_price':'0'},
])
def test_malformed_broker_snapshot_does_not_mutate_execution_journal(pair, changes):
    engine, broker = pair
    instruction = event(symbol='SPY261218C00750000', asset='option')
    original = broker.submit

    def malformed(request):
        result = original(request)
        result.update(changes)
        return result

    broker.submit = malformed
    engine.accept(instruction)
    result = engine.tick()
    assert result[0]['state'] == 'reconcile_required'
    order = engine.status()['orders'][0]
    assert order['filled'] == '0'
    assert order['broker_id'] is None
    assert order['status'] == 'unknown'
    assert len(broker.sent) == 1
    # A subsequent exit cannot use malformed evidence to authorize a sale.
    engine.accept(event('exit', 2, instruction['trade_id'],
                        symbol=instruction['symbol'], asset='option'))
    assert engine.tick()[0]['state'] == 'reconcile_required'
    assert len(broker.sent) == 1


def test_reconciliation_recovers_after_corrected_evidence_without_duplicate_buy(pair):
    engine, broker = pair
    instruction = event(symbol='SPY261218C00750000', asset='option')
    engine.accept(instruction)
    engine.tick()
    row = next(iter(broker.orders.values()))
    row.update(filled_qty='2.5', filled_avg_price='0.20')
    assert engine.tick()[0]['state'] == 'reconcile_required'
    assert engine.status()['orders'][0]['filled'] == '0'

    # Restart retains ownership and rejects the same malformed snapshot.
    engine = IntentEngine(engine.path, broker)
    assert engine.tick()[0]['state'] == 'reconcile_required'
    row.update(filled_qty='2.000', status='partially_filled', filled_avg_price='0.2000')
    assert engine.tick()[0]['state'] == 'working'
    assert engine.status()['orders'][0]['filled'] == '2.000'
    assert len(broker.sent) == 1
    detail = [entry['details'] for entry in engine.trade_trace(instruction['trade_id'])
              if entry['stage'] == 'broker_reconciled'][-1]
    assert detail['avg_fill_price'] == '0.2000'

def test_duplicate_and_timeout_never_resubmit(pair):
    e,b=pair; x=event(); b.timeout=True; e.accept(x); e.tick(); e.accept(x); e.tick(); e.tick(); assert len(b.sent)==1

def test_exit_waits_for_cancel_fill_race(pair):
    e,b=pair; x=event(); e.accept(x); e.tick(); row=next(iter(b.orders.values())); row['filled_qty']='4'
    e.accept(event('exit',2,x['trade_id'])); e.tick(); row['filled_qty']='6'; e.tick()
    assert b.sent[-1]['side']=='sell'; assert b.sent[-1]['qty']=='6'

def test_cancel_during_submit(pair):
    e,b=pair; x=event(); b.on_submit=lambda:e.accept(event('cancel',2,x['trade_id'])); e.accept(x); e.tick(); e.tick(); assert next(iter(b.orders.values()))['status']=='canceled'

def test_paused_is_permanent(pair):
    engine, broker = pair
    instruction = event()
    engine.save_settings({'enabled': False})
    engine.accept(instruction)
    engine.save_settings({'enabled': True})
    engine.tick()
    assert not broker.sent
    assert any(row['stage'] == 'entry_skipped' and row['details']['reason'] == 'entries_paused'
               for row in engine.trade_trace(instruction['trade_id']))

def test_expired_and_environment(pair):
    e,b=pair; e.accept(event(created_at=(datetime.now(timezone.utc)-timedelta(seconds=21)).isoformat(),expires_at=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat())); e.tick(); assert not b.sent
    e.accept(event(environment='live')); e.tick(); assert not b.sent

def test_exit_before_fill_and_unrelated_holdings(pair):
    e,b=pair; x=event('exit',2); e.accept(x); e.accept(event(trade_id=x['trade_id'])); e.tick(); assert not b.sent

def test_replace_only_remaining_target(pair):
    e,b=pair; x=event(); e.accept(x); e.tick(); row=next(iter(b.orders.values())); row['filled_qty']='4'
    e.accept(event('replace',2,x['trade_id'],quantity=12)); e.tick(); e.tick()
    assert len(b.sent)==2 and b.sent[-1]['qty']=='8'

def test_bounded_price_and_holdings_cap(pair):
    e,b=pair; e.save_settings({'mode':'bounded_limit'}); x=event(); e.accept(x); e.tick(); assert b.sent[0]['limit_price']=='10.02'
    row=next(iter(b.orders.values())); row.update(status='filled',filled_qty='10'); b.available=3
    e.accept(event('exit',2,x['trade_id'])); e.tick(); assert b.sent[-1]['qty']=='3'; assert b.sent[-1]['limit_price']=='9.98'

def test_account_pin_survives_restart(pair):
    e,b=pair; b.verify=lambda env:'account-one'; e.accept(event()); e.tick()
    b.verify=lambda env:'account-two'; other=IntentEngine(e.path,b); other.accept(event()); other.tick(); assert len(b.sent)==1

def test_broker_account_environment_checks():
    import httpx
    from crier.intent_broker import AlpacaIntentBroker
    calls=[]
    def respond(request):
        calls.append(request)
        return httpx.Response(200,json={'id':'wrong','status':'ACTIVE'})
    b=AlpacaIntentBroker('paper','key','secret','expected',httpx.Client(transport=httpx.MockTransport(respond)))
    with pytest.raises(ValueError): b.verify('live')
    assert not calls
    with pytest.raises(ValueError): b.verify('paper')
    assert len(calls)==1

def test_unknown_absent_survives_restart(pair):
    e,b=pair; x=event(); b.timeout=True; e.accept(x); e.tick(); b.orders.clear(); e=IntentEngine(e.path,b); e.tick(); e.tick(); assert len(b.sent)==1

def test_cancel_is_requested_once(pair):
    e,b=pair; calls=[]; x=event(); e.accept(x); e.tick(); b.cancel=lambda oid:calls.append(oid)
    e.accept(event('cancel',2,x['trade_id'])); e.tick(); e.tick(); assert len(calls)==1

def test_failed_cancel_is_retried_after_reconciliation(pair):
    e,b=pair
    clock=[100.0]; e.clock=lambda:clock[0]
    x=event()
    e.accept(x)
    e.tick()
    attempts=[]
    original=b.cancel
    def flaky_cancel(oid):
        attempts.append(oid)
        if len(attempts)==1:
            raise TimeoutError('cancel outcome uncertain')
        original(oid)
    b.cancel=flaky_cancel
    e.accept(event('cancel',2,x['trade_id']))
    assert e.tick()[0]['state']=='reconcile_required'
    assert next(iter(b.orders.values()))['status']=='new'
    assert e.tick()[0]['state']=='cancel_pending'
    assert len(attempts)==1
    clock[0]+=5
    e.tick()
    assert len(attempts)==2
    assert next(iter(b.orders.values()))['status']=='canceled'
    e.tick()
    assert len(attempts)==2

@pytest.mark.parametrize('status,known,expected', [('new',True,1),('pending_cancel',True,0),('filled',True,0),('new',False,0)])
def test_cancel_marker_recovers_after_restart_only_with_fresh_active_order(pair,status,known,expected):
    e,b=pair; x=event(); e.accept(x); e.tick()
    cid=b.sent[0]['client_order_id']; calls=[]; b.cancel=lambda oid:calls.append(oid)
    e.accept(event('cancel',2,x['trade_id']))
    # Legacy marker also represents a crash between durable reservation and DELETE.
    with e._db() as db:
        db.execute('INSERT INTO intent_cancel_requested(cid) VALUES (?)',(cid,))
    b.orders[cid]['status']=status
    if status=='filled': b.orders[cid]['filled_qty']='10'
    if not known: b.orders.clear()
    e=IntentEngine(e.path,b); e.tick()
    assert len(calls)==expected
    assert len(b.sent)==1

def test_cancel_cooldown_survives_restart(pair):
    e,b=pair; e.clock=lambda:100.0; x=event(); e.accept(x); e.tick()
    calls=[]; b.cancel=lambda oid:calls.append(oid)
    e.accept(event('cancel',2,x['trade_id'])); e.tick()
    e=IntentEngine(e.path,b,clock=lambda:104.99); e.tick(); assert len(calls)==1
    e.clock=lambda:105.0; e.tick(); assert len(calls)==2

def test_legacy_cancellation_schema_is_migrated(tmp_path):
    import sqlite3
    path=tmp_path/'legacy.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE intent_cancel_requested(cid TEXT PRIMARY KEY)')
        db.execute("INSERT INTO intent_cancel_requested VALUES ('legacy-client')")
    engine=IntentEngine(path,Broker())
    with engine._db() as db:
        row=db.execute('SELECT cid,attempted_at FROM intent_cancel_requested').fetchone()
    assert tuple(row)==('legacy-client',None)


def test_ambiguous_cancel_that_succeeded_does_not_repeat(pair):
    e,b=pair
    x=event()
    e.accept(x)
    e.tick()
    attempts=[]
    original=b.cancel
    def cancel_then_timeout(oid):
        attempts.append(oid)
        original(oid)
        raise TimeoutError('response lost after broker accepted cancel')
    b.cancel=cancel_then_timeout
    e.accept(event('cancel',2,x['trade_id']))
    assert e.tick()[0]['state']=='reconcile_required'
    e.tick()
    assert len(attempts)==1
    assert next(iter(b.orders.values()))['status']=='canceled'


def test_broker_order_identity_mismatch(pair):
    e,b=pair; x=event(); e.accept(x); e.tick(); row=next(iter(b.orders.values())); row.update(symbol='MSFT',status='filled',filled_qty='10')
    e.accept(event('exit',2,x['trade_id'])); result=e.tick(); assert result[0]['state']=='reconcile_required'; assert len(b.sent)==1

def test_definite_preflight_rejection(pair):
    from crier.intent_broker import BrokerNotSubmitted
    e,b=pair
    def reject(order): raise BrokerNotSubmitted('Contract unavailable')
    b.submit=reject; e.accept(event()); result=e.tick(); assert result[0]['state']=='rejected'; assert e.status()['orders'][0]['status']=='rejected'

def test_subdollar_option_price_uses_cent_tick(pair):
    e,b=pair; e.save_settings({'mode':'bounded_limit'}); e.accept(event(asset='option',symbol='AAPL261218C00300000',limit_price='0.50')); e.tick(); assert b.sent[0]['limit_price']=='0.50'

def test_settled_trades_do_not_poll_forever(pair):
    e,b=pair; e.accept(event()); e.tick(); row=next(iter(b.orders.values())); row.update(status='filled',filled_qty='10'); e.tick()
    calls=[]; b.verify=lambda env:calls.append(env); assert e.tick()==[]; assert not calls

def test_adapter_option_contract_and_preflight_rejection():
    import httpx
    from crier.intent_broker import AlpacaIntentBroker, BrokerNotSubmitted
    paths=[]
    def handler(request):
        paths.append(request.url.path)
        if request.url.path=='/v2/account': return httpx.Response(200,json={'id':'pinned','status':'ACTIVE'})
        return httpx.Response(200,json={'symbol':'AAPL261218C00300000','tradable':False,'status':'inactive','size':'100'})
    b=AlpacaIntentBroker('paper','key','secret','pinned',httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(BrokerNotSubmitted): b.submit({'symbol':'AAPL261218C00300000','asset':'option','side':'buy'})
    assert paths==['/v2/account','/v2/options/contracts/AAPL261218C00300000']

def test_adapter_missing_available_position_fails_closed():
    import httpx
    from crier.intent_broker import AlpacaIntentBroker
    b=AlpacaIntentBroker('paper','key','secret','pinned',httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'symbol':'AAPL','qty':'100'}))))
    with pytest.raises(ValueError): b.position('AAPL')

def test_broker_rejected_snapshot_is_reported(pair):
    e,b=pair
    original=b.submit
    def reject(order):
        row=original(order); row['status']='rejected'; return row
    b.submit=reject; e.accept(event()); assert e.tick()[0]['state']=='rejected'

def test_exit_waits_for_available_then_finishes_remaining(pair):
    e,b=pair; x=event(); e.accept(x); e.tick(); row=next(iter(b.orders.values())); row.update(status='filled',filled_qty='10')
    b.available=0; e.accept(event('exit',2,x['trade_id'],quantity=5)); assert e.tick()[0]['state']=='waiting_for_availability'
    b.available=2; e.tick(); first=b.sent[-1]; assert first['qty']=='2'; b.orders[first['client_order_id']].update(status='filled',filled_qty='2')
    b.available=8; e.tick(); second=b.sent[-1]; assert second['qty']=='3'; assert second['client_order_id']!=first['client_order_id']
    b.orders[second['client_order_id']].update(status='filled',filled_qty='3'); assert e.tick()[0]['state']=='settled'; assert len(b.sent)==3

def test_canceled_exit_needs_manual_reconciliation(pair):
    e,b=pair; x=event(); e.accept(x); e.tick(); next(iter(b.orders.values())).update(status='filled',filled_qty='10')
    e.accept(event('exit',2,x['trade_id'],quantity=5)); e.tick(); row=b.orders[b.sent[-1]['client_order_id']]; row.update(status='canceled',filled_qty='2')
    assert e.tick()[0]['state']=='manual_reconcile'; e.tick(); assert len(b.sent)==2

def test_future_entry_is_skipped(pair):
    e,b=pair; now=datetime.now(timezone.utc); e.accept(event(created_at=(now+timedelta(seconds=5)).isoformat(),expires_at=(now+timedelta(seconds=25)).isoformat())); e.tick(); assert not b.sent

def test_cancel_arriving_during_adapter_preflight_blocks_post(tmp_path):
    import httpx
    from crier.intent_broker import AlpacaIntentBroker
    x=event(); calls=[]; account_calls=0
    def handler(request):
        nonlocal account_calls
        calls.append(request.method+' '+request.url.path)
        if request.url.path=='/v2/account':
            account_calls+=1
            if account_calls==2: engine.accept(event('cancel',2,x['trade_id']))
            return httpx.Response(200,json={'id':'pinned','status':'ACTIVE'})
        if request.url.path.startswith('/v2/assets/'):
            return httpx.Response(200,json={'symbol':'AAPL','class':'us_equity','tradable':True,'status':'active'})
        if request.url.path=='/v2/orders:by_client_order_id': return httpx.Response(404,json={})
        return httpx.Response(200,json={})
    broker=AlpacaIntentBroker('paper','key','secret','pinned',httpx.Client(transport=httpx.MockTransport(handler)))
    engine=IntentEngine(tmp_path/'checked.db',broker); engine.save_settings({'enabled':True}); engine.accept(x)
    assert engine.tick()[0]['state']=='superseded'; assert not any(c.startswith('POST') for c in calls)
    engine.tick(); assert engine.status()['orders'][0]['status']=='skipped'

def test_shared_crossplatform_client_ids(pair):
    e,b=pair; x=event(); e.accept(x); e.tick(); assert b.sent[-1]['client_order_id']=='si-'+x['event_id']+'-b'
    next(iter(b.orders.values())).update(status='filled',filled_qty='10')
    close=event('exit',2,x['trade_id'],quantity=5); b.available=2; e.accept(close); e.tick()
    first=b.sent[-1]; assert first['client_order_id']=='si-'+close['event_id']+'-s0'
    b.orders[first['client_order_id']].update(status='filled',filled_qty='2'); b.available=8; e.tick()
    assert b.sent[-1]['client_order_id']=='si-'+close['event_id']+'-s1'

def test_duplicate_422_is_not_definite_rejection():
    import httpx
    from crier.intent_broker import AlpacaIntentBroker
    def handler(request):
        if request.url.path=='/v2/account': return httpx.Response(200,json={'id':'pinned','status':'ACTIVE'})
        if request.url.path.startswith('/v2/assets/'):
            return httpx.Response(200,json={'symbol':'AAPL','class':'us_equity','tradable':True,'status':'active'})
        return httpx.Response(422,json={'message':'client_order_id must be unique'})
    broker=AlpacaIntentBroker('paper','key','secret','pinned',httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(httpx.HTTPStatusError): broker.submit({'symbol':'AAPL','asset':'stock','side':'buy'})


def test_explicit_422_invalid_quantity_is_definitive_rejection():
    import httpx
    from crier.intent_broker import AlpacaIntentBroker, BrokerNotSubmitted
    def handler(request):
        if request.url.path=='/v2/account':
            return httpx.Response(200,json={'id':'pinned','status':'ACTIVE'})
        if request.url.path.startswith('/v2/assets/'):
            return httpx.Response(200,json={'symbol':'AAPL','class':'us_equity','tradable':True,'status':'active'})
        return httpx.Response(422,json={'message':'invalid qty'})
    broker=AlpacaIntentBroker('paper','key','secret','pinned',httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(BrokerNotSubmitted):
        broker.submit({'symbol':'AAPL','asset':'stock','side':'buy'})


def test_unknown_422_remains_ambiguous():
    import httpx
    from crier.intent_broker import AlpacaIntentBroker
    def handler(request):
        if request.url.path=='/v2/account':
            return httpx.Response(200,json={'id':'pinned','status':'ACTIVE'})
        if request.url.path.startswith('/v2/assets/'):
            return httpx.Response(200,json={'symbol':'AAPL','class':'us_equity','tradable':True,'status':'active'})
        return httpx.Response(422,json={'message':'order rejected'})
    broker=AlpacaIntentBroker('paper','key','secret','pinned',httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(httpx.HTTPStatusError):
        broker.submit({'symbol':'AAPL','asset':'stock','side':'buy'})


def test_future_entry_waits_without_permanent_skip(pair):
    e,b=pair
    now=datetime.now(timezone.utc)
    x=event(created_at=(now+timedelta(seconds=5)).isoformat(),
            expires_at=(now+timedelta(seconds=25)).isoformat())
    e.accept(x)
    assert e.tick()[0]['state']=='waiting_for_start'
    assert not e.status()['trades'][0]['skipped']
    assert not b.sent


def test_future_entry_does_not_poison_later_revision(pair):
    e,b=pair
    now=datetime.now(timezone.utc)
    x=event(created_at=(now+timedelta(seconds=5)).isoformat(),
            expires_at=(now+timedelta(seconds=25)).isoformat())
    e.accept(x)
    e.tick()
    replacement=event('replace',2,x['trade_id'])
    e.accept(replacement)
    assert e.tick()[0]['state']=='submitted'
    assert len(b.sent)==1


def test_trade_flight_recorder_persists_timeline_and_fill_evidence(pair):
    e,b=pair
    instruction=event()
    e.accept(instruction)
    e.tick()
    trace=e.trade_trace(instruction['trade_id'])
    stages=[entry['stage'] for entry in trace]
    assert 'instruction_stored' in stages
    assert 'broker_submit_started' in stages
    assert 'broker_submit_returned' in stages
    assert 'broker_reconciled' in stages
    assert all(entry['timestamp'] and entry['monotonic_ns'] for entry in trace)
    assert next(entry for entry in trace if entry['stage']=='broker_submit_started')['details']['limit_price']=='10.00'
    assert next(entry for entry in trace if entry['stage']=='broker_reconciled')['details']['filled_qty']=='0'
    assert not any('token' in str(entry).lower() or 'secret' in str(entry).lower() for entry in trace)
    from crier.intent_engine import IntentEngine
    reopened=IntentEngine(e.path,b)
    assert reopened.trade_trace(instruction['trade_id'])==trace


def test_trade_report_compares_observed_ask_not_limit_price(pair):
    e,b=pair
    instruction=event(limit_price='2.00')
    e.accept(instruction)
    tid=instruction['trade_id']
    timestamp=datetime.now(timezone.utc).isoformat()
    e.record_quote(tid,'sender',dict(source='test-feed',quote_timestamp=timestamp,bid='2.30',ask='2.40'))
    e.record_quote(tid,'receiver',dict(source='test-feed',quote_timestamp=timestamp,bid='2.36',ask='2.44'))
    report=e.trade_report(tid)
    # Manual quotes carry no verified clock sample, so cross-device freshness
    # cannot be established. Raw quote evidence remains in the timeline.
    assert report['premium_movement']['status']=='unavailable'
    assert report['cross_device_latency_ms'] is None
    assert any(row['details'].get('source')=='test-feed' for row in report['timeline'])


def test_trade_report_never_fabricates_missing_quote(pair):
    e,b=pair
    instruction=event()
    e.accept(instruction)
    report=e.trade_report(instruction['trade_id'])
    assert report['premium_movement']['status']=='unavailable'
    assert report['quotes']=={}


def test_trade_quote_requires_source_and_timestamp(pair):
    e,b=pair
    instruction=event()
    e.accept(instruction)
    with pytest.raises(ValueError):
        e.record_quote(instruction['trade_id'],'sender',{'ask':'2.40'})
    with pytest.raises(ValueError):
        e.record_quote(instruction['trade_id'],'receiver',{'source':'test','quote_timestamp':'2026-01-01T12:00:00','ask':'2.40'})


def test_trade_diagnostic_exports_are_parseable_and_complete(pair):
    import csv
    import io
    import json
    e,b=pair
    instruction=event()
    e.accept(instruction)
    e.tick()
    tid=instruction['trade_id']
    exported=json.loads(e.export_trade(tid,'json'))
    assert exported['trade_id']==tid
    assert any(x['stage']=='broker_submit_started' for x in exported['timeline'])
    rows=list(csv.DictReader(io.StringIO(e.export_trade(tid,'csv'))))
    assert len(rows)==len(exported['timeline'])
    assert all(row['trade_id']==tid for row in rows)
    assert any(json.loads(row['details_json']).get('client_order_id') for row in rows)
    with pytest.raises(ValueError):
        e.export_trade(tid,'xml')
