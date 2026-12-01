import asyncio
from datetime import datetime,timezone
from uuid import uuid4
import pytest
from crier.intent_device import IntentDevice
from crier.intent_broker import BrokerNotSubmitted
from test_intent_engine import Broker
from test_intent_relay import event

class Engine:
    def __init__(self): self.events=[]; self.settings={'enabled':True}
    def load_settings(self): return self.settings
    def accept(self,e): self.events.append(e)
    def pending_host_cancels(self): return []
    def status(self): return {'orders':[],'trades':[],'settings':self.settings}
    def save_settings(self,value): self.settings.update(value); return self.settings

def device(tmp_path):
    result=IntentDevice(tmp_path)
    result.configure({'url':'https://example.test','token':'x'*40,'environment':'paper','role':'host'})
    result.engine=Engine()
    return result

def test_host_journals_before_dispatch_and_sequences(tmp_path):
    d=device(tmp_path)
    first=d.command('enter',symbol='SPY261212C00750000',asset='option',quantity=2,limit_price='0.20')
    second=d.command('cancel',trade_id=first.trade_id)
    assert first.sequence==1 and second.sequence==2
    assert d.engine.events==[first,second]
    assert d.outgoing()[0]['action']=='cancel' # obsolete entry invalidated before sending
    assert 'token' not in d.status()['pair']

def test_host_command_wakes_idle_publisher(tmp_path):
    d=device(tmp_path)
    assert not d.publish_changed.is_set()
    d.command('enter',symbol='AAPL',asset='stock',quantity=1,limit_price='1')
    assert d.publish_changed.is_set()

def test_receiver_cannot_publish(tmp_path):
    d=IntentDevice(tmp_path)
    d.configure({'url':'https://example.test','token':'x'*40,'environment':'paper','role':'follower'})
    d.engine=Engine()
    with pytest.raises(ValueError): d.command('enter',symbol='AAPL',asset='stock',quantity=1,limit_price='1')

def test_pairing_secret_is_not_plaintext(tmp_path):
    d=device(tmp_path)
    assert b'x'*40 not in (tmp_path/'intent-pairing.secret').read_bytes()
    reloaded=IntentDevice(tmp_path)
    assert reloaded.pair['token']=='x'*40

@pytest.mark.parametrize('url',['http://example.com','https://user:pass@example.com','https://example.com/path','https://example.com?token=x'])
def test_invalid_pairing_url(tmp_path,url):
    with pytest.raises(ValueError): IntentDevice(tmp_path).configure({'url':url,'token':'x'*40,'environment':'paper','role':'host'})


def test_replace_cannot_poison_outbox_with_changed_symbol(tmp_path):
    d=device(tmp_path)
    first=d.command('enter',symbol='AAPL',asset='stock',quantity=2,limit_price='1')
    with pytest.raises(ValueError): d.command('replace',trade_id=first.trade_id,symbol='MSFT')
    assert len(d.outgoing())==1
    cancel=d.command('cancel',trade_id=first.trade_id)
    assert cancel.sequence==2


def test_receiver_quarantines_bad_event_and_processes_next(tmp_path,monkeypatch):
    import asyncio
    import json
    import httpx
    from datetime import timedelta
    from crier import intent_device
    d=IntentDevice(tmp_path)
    d.configure({'url':'https://example.test','token':'x'*40,'environment':'paper','role':'follower'})
    d.engine=Engine()
    good=event()
    # Existing relay fixtures return a wire-format dictionary.
    valid=good if isinstance(good,dict) else good.to_dict()
    calls=0
    async def respond(request):
        nonlocal calls
        # Model actual network scheduling so an empty long-poll response cannot
        # starve the test's stop task when MockTransport returns immediately.
        await asyncio.sleep(.001)
        if request.url.path.endswith('/stream'): return httpx.Response(404)
        if request.url.path.endswith('/dashboard'): return httpx.Response(404)
        calls+=1
        if calls>1: return httpx.Response(200,json={'events':[]})
        return httpx.Response(200,json={'events':[{'cursor':1,'event':{'version':99}},
                                                  {'cursor':2,'event':valid}]})
    transport=httpx.MockTransport(respond)
    original=httpx.AsyncClient
    monkeypatch.setattr(intent_device.httpx,'AsyncClient',
        lambda **kwargs: original(transport=transport,**kwargs))
    async def run():
        stop=asyncio.Event()
        task=asyncio.create_task(d.receive_loop(stop))
        for _ in range(100):
            await asyncio.sleep(.01)
            with d.db() as db:
                cursor=db.execute('SELECT cursor FROM cursors').fetchone()
            if cursor and cursor[0]==2: break
        stop.set()
        await task
    asyncio.run(run())
    with d.db() as db:
        assert db.execute('SELECT cursor FROM cursors').fetchone()[0]==2
        assert db.execute('SELECT count(*) FROM quarantined_events').fetchone()[0]==1
    assert len(d.engine.events)==1


class RejectingBroker(Broker):
    def submit(self, order):
        raise BrokerNotSubmitted("Synthetic broker refusal")


class BrokerReportingRejection(Broker):
    def submit(self, order):
        result = super().submit(order)
        result["status"] = "rejected"
        return result


@pytest.mark.parametrize('broker_type', [RejectingBroker, BrokerReportingRejection])
@pytest.mark.parametrize('older_profile', [False, True])
@pytest.mark.parametrize('interrupt_before_settlement', [False, True])
def test_host_requeues_rejection_cancel_after_restart(
        tmp_path, monkeypatch, broker_type, older_profile, interrupt_before_settlement):
    broker = broker_type()
    host = IntentDevice(tmp_path, broker)
    host.configure({"url": "https://example.test", "token": "x" * 40,
                    "environment": "paper", "role": "host"})
    entry = host.command("enter", symbol="AAPL", asset="stock", quantity=1, limit_price="10")
    with host.db() as db:
        db.execute("UPDATE outgoing SET state='sent' WHERE id=?", (entry.event_id,))

    if interrupt_before_settlement:
        def terminate(*args, **kwargs):
            raise SystemExit

        with monkeypatch.context() as patch, pytest.raises(SystemExit):
            patch.setattr(host.engine, "_settle", terminate)
            host.engine.tick()
        host.engine.save_settings({"enabled": False})
    else:
        assert host.engine.tick()[0]["state"] == "rejected"
    if older_profile:
        with host.engine._db() as db:
            db.execute("DROP TABLE intent_host_cancels")

    restarted = IntentDevice(tmp_path, broker)

    async def run_cycle():
        stop = asyncio.Event()

        async def end_cycle(waiter, timeout):
            waiter.close()
            stop.set()

        with monkeypatch.context() as patch:
            patch.setattr("crier.intent_device.asyncio.wait_for", end_cycle)
            await restarted.execute_loop(stop)

    asyncio.run(run_cycle())
    asyncio.run(run_cycle())
    with restarted.db() as db:
        rows = db.execute("SELECT action, sequence, state FROM outgoing ORDER BY sequence").fetchall()
        assert [tuple(row) for row in rows] == [("enter", 1, "sent"), ("cancel", 2, "pending")]


@pytest.mark.parametrize('new_action', ['cancel', 'replace'])
def test_recovery_keeps_newer_host_instruction(tmp_path, new_action):
    broker = RejectingBroker()
    host = IntentDevice(tmp_path, broker)
    host.configure({"url": "https://example.test", "token": "x" * 40,
                    "environment": "paper", "role": "host"})
    entry = host.command("enter", symbol="AAPL", asset="stock", quantity=1, limit_price="10")
    assert host.engine.tick()[0]["state"] == "rejected"
    newer = host.command(new_action, trade_id=entry.trade_id)

    restarted = IntentDevice(tmp_path, broker)
    restarted.recover_host_cancels()
    assert restarted.engine.pending_host_cancels() == []
    with restarted.db() as db:
        rows = db.execute("SELECT id FROM outgoing ORDER BY sequence").fetchall()
        assert [row[0] for row in rows] == [entry.event_id, newer.event_id]


def test_publisher_recovers_cancel_committed_before_local_accept(tmp_path, monkeypatch):
    import httpx

    broker = RejectingBroker()
    host = IntentDevice(tmp_path, broker)
    host.configure({"url": "https://example.test", "token": "x" * 40,
                    "environment": "paper", "role": "host"})
    entry = host.command("enter", symbol="AAPL", asset="stock", quantity=1, limit_price="10")
    with host.db() as db:
        db.execute("UPDATE outgoing SET state='sent' WHERE id=?", (entry.event_id,))
    assert host.engine.tick()[0]["state"] == "rejected"

    def terminate(*args):
        raise SystemExit

    with monkeypatch.context() as patch, pytest.raises(SystemExit):
        patch.setattr(host.engine, "accept", terminate)
        host.recover_host_cancels()

    restarted = IntentDevice(tmp_path, broker)
    cancel = restarted.outgoing()[0]
    assert cancel["action"] == "cancel"
    delivered = []

    async def publish():
        stop = asyncio.Event()

        async def respond(request):
            delivered.append(request)
            stop.set()
            return httpx.Response(200, json={"cursor": 2})

        real_client = httpx.AsyncClient
        monkeypatch.setattr("crier.intent_device.httpx.AsyncClient",
                            lambda **kwargs: real_client(transport=httpx.MockTransport(respond), **kwargs))
        await asyncio.wait_for(restarted.publish_loop(stop), 2)

    asyncio.run(publish())
    assert len(delivered) == 1
    assert restarted.outgoing() == []
    assert restarted.engine.pending_host_cancels() == []
    with restarted.db() as db:
        sent = db.execute("SELECT id, state FROM outgoing WHERE action='cancel'").fetchall()
        assert [tuple(row) for row in sent] == [(cancel["id"], "sent")]
