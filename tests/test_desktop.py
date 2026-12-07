import asyncio
import json
import httpx
import pytest
from crier.desktop_runtime import DesktopSession, discover_account
from crier.device_secrets import load_secret

PAIR = dict(url='https://relay.example', token='t'*40, environment='paper', role='follower')

def test_desktop_diagnostics_include_transport_and_export(tmp_path):
    async def run():
        session = DesktopSession(tmp_path, account_lookup=account, broker_factory=Broker, start_workers=False)
        with pytest.raises(ValueError, match='Connect'):
            await session.diagnostics('trade')
        await session.connect(json.dumps(PAIR), 'key', 'secret')
        session.device._trace('trade', 'receiver_instruction_arrived', event_id='event')
        report = await session.diagnostics('trade')
        assert report['timeline'][0]['stage'] == 'receiver_instruction_arrived'
        assert json.loads(await session.export_diagnostics('trade', 'json')) == report
        await session.disconnect()
    asyncio.run(run())

def test_recent_trade_records_survive_disconnection_and_restart(tmp_path):
    async def run():
        pair = dict(PAIR, role='host')
        session = DesktopSession(tmp_path, account_lookup=account, broker_factory=Broker, start_workers=False)
        await session.connect(json.dumps(pair), 'key', 'secret')
        session.settings({'enabled':True})
        trade = session.device.command('enter', symbol='SPY', asset='stock', quantity=1, limit_price='10')
        await session.disconnect()
        def unavailable(*args, **kwargs):
            pytest.fail('Reading saved records must not contact the broker')
        restarted = DesktopSession(tmp_path, account_lookup=unavailable, broker_factory=unavailable, start_workers=False)
        records = await restarted.recent_trade_records()
        assert [row['id'] for row in records] == [trade.trade_id]
        assert records[0]['event']['symbol'] == 'SPY'
        report = await restarted.diagnostics(trade.trade_id)
        assert any(row['stage'] == 'sender_instruction_journaled' for row in report['timeline'])
        assert json.loads(await restarted.export_diagnostics(trade.trade_id)) == report
        with pytest.raises(ValueError, match='No saved records'):
            await restarted.diagnostics('another-route-trade')
        assert await DesktopSession(tmp_path / 'other').recent_trade_records() == []
    asyncio.run(run())

class Broker:
    def __init__(self, environment, key, secret, account):
        self.environment = environment
        self.account = account
        self.closed = False
    def close(self): self.closed = True

async def account(environment, key, secret):
    return 'account-one'

def test_account_discovery_uses_selected_broker_and_checks_status():
    async def run():
        def handler(request):
            assert request.url.host == 'paper-api.alpaca.markets'
            assert request.headers['APCA-API-KEY-ID'] == 'key'
            return httpx.Response(200, json={'id':'account-one','status':'ACTIVE'})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            assert await discover_account('paper','key','secret',client=client) == 'account-one'
    asyncio.run(run())

@pytest.mark.parametrize('base',['https://relay.example','https://project.supabase.co/functions/v1/crier'])
def test_desktop_connection_is_paused_and_secrets_protected(tmp_path, base):
    async def run():
        session = DesktopSession(tmp_path, account_lookup=account, broker_factory=Broker, start_workers=False)
        await session.connect(json.dumps(dict(PAIR, url=base+'/')), 'private-key', 'private-secret')
        assert session.device.pair['url'] == base+'/'
        assert not session.status()['execution']['settings']['enabled']
        assert session.status()['account'] == 'account-one'
        assert 'private-secret' not in json.dumps(session.status())
        saved = tmp_path/'desktop-credentials.secret'
        assert b'private-secret' not in saved.read_bytes()
        assert json.loads(load_secret(saved))['secret'] == 'private-secret'
        session.settings({'enabled':True})
        broker = session.broker
        await session.disconnect()
        assert broker.closed
        await session.connect('', '', '')
        assert not session.status()['execution']['settings']['enabled']
        await session.disconnect()
    asyncio.run(run())

def test_desktop_refuses_account_or_channel_switch(tmp_path):
    async def run():
        session = DesktopSession(tmp_path, account_lookup=account, broker_factory=Broker, start_workers=False)
        await session.connect(json.dumps(PAIR), 'key', 'secret')
        await session.disconnect()
        other = dict(PAIR, token='z'*40)
        with pytest.raises(ValueError, match='pinned'):
            await session.connect(json.dumps(other), 'key', 'secret')
        async def changed(*args): return 'account-two'
        session.account_lookup = changed
        with pytest.raises(ValueError, match='pinned'):
            await session.connect(json.dumps(PAIR), 'key', 'secret')
        assert not session.status()['connected']
    asyncio.run(run())

def test_failed_verification_does_not_persist_credentials(tmp_path):
    async def run():
        async def denied(*args): raise ValueError('Account unavailable')
        session = DesktopSession(tmp_path, account_lookup=denied, start_workers=False)
        with pytest.raises(ValueError):
            await session.connect(json.dumps(PAIR), 'key', 'secret')
        assert not (tmp_path/'desktop-credentials.secret').exists()
        assert not session.status()['connected']
    asyncio.run(run())

def test_live_requires_explicit_local_selection(tmp_path):
    async def run():
        session = DesktopSession(tmp_path, account_lookup=account, start_workers=False)
        with pytest.raises(ValueError, match='live'):
            await session.connect(json.dumps(dict(PAIR, environment='live')), 'key', 'secret')
    asyncio.run(run())

def test_manual_pair_cannot_replace_provisional_quick_pair(tmp_path):
    from crier.device_secrets import save_secret
    async def run():
        save_secret(tmp_path/'connection-pair.secret',json.dumps(PAIR))
        session=DesktopSession(tmp_path,account_lookup=account,broker_factory=Broker,start_workers=False)
        with pytest.raises(ValueError,match='pairing'):
            await session.connect(json.dumps(dict(PAIR,token='z'*40)), 'key','secret')
        assert not session.status()['connected']
    asyncio.run(run())

@pytest.mark.parametrize('prefix',['','/functions/v1/crier'])
def test_ios_wire_event_reaches_desktop_broker_without_waiting_for_fill(tmp_path, monkeypatch, prefix):
    from fastapi import FastAPI
    from crier.intent_relay import IntentRelay, sync_router
    from test_intent_relay import event
    from crier import intent_device

    class TradingBroker(Broker):
        def __init__(self, *args):
            super().__init__(*args)
            self.requests = []
            self.order = None
        def verify(self, environment):
            assert environment == self.environment
            return self.account
        def submit_checked(self, order, can_submit):
            assert can_submit()
            self.requests.append(order)
            self.order = dict(order, id='paper-order', status='accepted', filled_qty='0')
            return self.order
        def lookup(self, client_order_id): return self.order
        def cancel(self, order_id): self.order['status'] = 'canceled'

    async def run():
        relay = IntentRelay(tmp_path/'relay.sqlite3')
        app = FastAPI()
        app.include_router(sync_router(relay, lambda: None), prefix=prefix)
        @app.middleware('http')
        async def polling_recovery(request,call_next):
            # httpx ASGITransport buffers streams; real socket push is tested separately.
            if request.url.path.endswith('/stream'):
                from starlette.responses import Response
                return Response(status_code=404)
            return await call_next(request)
        channel = relay.create('iPhone to desktop', 'paper')
        pairing = dict(PAIR, url=PAIR['url']+prefix, token=channel['follower_token'])
        client_type = httpx.AsyncClient
        transport = httpx.ASGITransport(app=app)
        monkeypatch.setattr(intent_device.httpx, 'AsyncClient',
                            lambda **kwargs: client_type(transport=transport, **kwargs))
        session = DesktopSession(tmp_path/'desktop', account_lookup=account, broker_factory=TradingBroker)
        try:
            await session.connect(json.dumps(pairing), 'key', 'secret')
            session.settings({'enabled':True})
            # Same JSON contract as IntentEvent.make in the native iOS app.
            instruction = event(symbol='SPY261212C00750000', asset='option', quantity=2, limit_price='0.20')
            async with client_type(transport=transport, base_url=PAIR['url']) as client:
                response = await client.post(prefix+'/api/sync/events', json=instruction.to_dict(),
                    headers={'Authorization':'Bearer '+channel['host_token']})
                assert response.status_code == 200
                async def received():
                    while not session.broker.requests:
                        await asyncio.sleep(.01)
                await asyncio.wait_for(received(), 5)
                order = session.broker.requests[0]
                assert (order['symbol'], order['qty'], order['limit_price'], order['side']) == (
                    'SPY261212C00750000', '2', '0.20', 'buy')
                assert session.broker.order['filled_qty'] == '0'
                await session.disconnect()
        finally:
            await session.disconnect()
    asyncio.run(run())


def test_receiver_enable_rechecks_the_policy_at_dispatch(tmp_path):
    async def run():
        session = DesktopSession(tmp_path, account_lookup=account, broker_factory=Broker, start_workers=False)
        await session.connect(json.dumps(PAIR), 'key', 'secret')
        state = session.status()
        reviewed = (state['account'], state['environment'], state['pair'], state['execution']['settings'])
        session.settings({'max_age_seconds': 8})
        with pytest.raises(ValueError, match='Review them again'):
            session.settings({'enabled': True}, reviewed=reviewed)
        assert not session.status()['execution']['settings']['enabled']
        await session.disconnect()
    asyncio.run(run())
