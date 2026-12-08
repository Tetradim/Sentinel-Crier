"""Durable route identity and isolated Windows sessions (Alpaca execution only)."""
import asyncio
from contextlib import AsyncExitStack, closing, contextmanager
import inspect
import json
import re
from .device_secrets import load_secret
from pathlib import Path
import sqlite3
import threading
from uuid import uuid4

from .desktop_runtime import DesktopSession
from .error_log import ErrorLog, emit_event
from .allocation_bank import AccountBank, BankConflict
from .host_allocation import Scope
from .managed_account import ManagedAccount, verify_legacy_journal


class DesktopConnections:
    def __init__(self, folder, session_factory=DesktopSession):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.factory = session_factory
        self.bank = AccountBank(self.folder/'account-bank.sqlite3')
        self.guard = threading.RLock()
        self.operations = asyncio.Lock()
        self.recovering = set()
        self.sessions = {}
        self.stopping = False
        with self.database() as db:
            db.execute('CREATE TABLE IF NOT EXISTS routes (id TEXT PRIMARY KEY, label TEXT NOT NULL, legacy INTEGER NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS ownership (broker TEXT NOT NULL, environment TEXT NOT NULL, account TEXT NOT NULL, route TEXT NOT NULL, PRIMARY KEY(broker,environment,account))')
            db.execute('CREATE TABLE IF NOT EXISTS selection (singleton INTEGER PRIMARY KEY CHECK(singleton=1), route TEXT NOT NULL)')
            if not db.execute('SELECT 1 FROM routes').fetchone():
                identity = uuid4().hex
                db.execute('INSERT INTO routes VALUES (?, ?, 1)', (identity, 'Original connection'))
                db.execute('INSERT INTO selection VALUES (1, ?)', (identity,))
            self.selected = db.execute('SELECT route FROM selection WHERE singleton=1').fetchone()[0]
        routes = self.routes()
        if sum(route['legacy'] == 1 for route in routes) != 1 or any(route['legacy'] not in (0, 1) for route in routes):
            raise ValueError('Invalid legacy connection registry.')
        if any(not isinstance(route['label'], str) or not 1 <= len(route['label'].strip()) <= 80 for route in routes):
            raise ValueError('Invalid connection name in registry.')
        with self.database() as db:
            if db.execute('SELECT 1 FROM ownership WHERE route NOT IN (SELECT id FROM routes)').fetchone():
                raise ValueError('Account ownership references missing connection evidence.')
        if len(routes) > 16 or self.selected not in {route['id'] for route in routes}:
            raise ValueError('Invalid connection registry; restore its private recovery backup.')
        for route in routes:
            if not re.fullmatch(r'[0-9a-f]{32}', route['id']):
                raise ValueError('Invalid connection identity.')
            session = self._session(route)
            # Preserve original protected credentials and journals in place.
            for path in (session.credentials, session.alerts_credentials):
                if path.exists():
                    saved = json.loads(load_secret(path))
                    environment = saved.get('environment') or saved.get('pair', {}).get('environment')
                    self.claim(route['id'], environment, saved['account'])
            self.import_journal_claims(route['id'], session.folder)

    @contextmanager
    def database(self):
        with closing(sqlite3.connect(self.folder / 'connections.sqlite3')) as db, db:
            yield db

    def routes(self):
        with self.database() as db:
            return [dict(id=row[0], label=row[1], legacy=row[2])
                    for row in db.execute('SELECT id,label,legacy FROM routes ORDER BY rowid')]

    def _session(self, route):
        identity = route['id']
        if identity not in self.sessions:
            folder = self.folder if route['legacy'] else self.folder / 'connections' / identity
            if not route['legacy'] and folder.resolve() != self.folder.resolve() / 'connections' / identity:
                raise ValueError('Connection directory redirects outside its private route.')
            session = self.factory(folder, error_log=ErrorLog(folder / 'logs'))
            raw_factory=session.broker_factory
            session._bank_raw_factory=raw_factory
            def managed_factory(environment,key,secret,account,_factory=raw_factory,_route=identity,**kwargs):
                raw=_factory(environment,key,secret,account,**kwargs)
                scope=Scope('alpaca',account,environment)
                return ManagedAccount(self.bank,scope,_route,raw) if self.bank.enabled(scope) else raw
            session.broker_factory=managed_factory
            for name in ('account_lookup', 'alerts_lookup'):
                lookup = getattr(session, name)
                credentials = session.credentials if name == 'account_lookup' else session.alerts_credentials
                async def checked(environment, *args, _lookup=lookup, _credentials=credentials,
                                  _trading=name == "account_lookup", **kwargs):
                    account = await _lookup(environment, *args, **kwargs)
                    if _credentials.exists():
                        saved = json.loads(load_secret(_credentials))
                        saved_environment = saved.get('environment') or saved.get('pair', {}).get('environment')
                        if (saved_environment, saved['account']) != (environment, account):
                            raise ValueError('This route is pinned to its original account and environment. Add a separate connection.')
                    retained = self.import_journal_claims(identity, session.folder)
                    if _trading and any(env == environment and old != account for env, old in retained):
                        raise ValueError("This route has retained execution history for another account. Recover it in the original route; add a separate connection for a new account.")
                    self.claim(identity, environment, account)
                    return account
                setattr(session, name, checked)
            self.sessions[identity] = session
            emit_event(session.error_log, "desktop.connection_loaded")
        return self.sessions[identity]

    def import_journal_claims(self, identity, folder):
        # Engine journals retain ownership even if protected credentials were lost.
        # Open read-only: migration must never create, rewrite or recover a journal.
        bindings = set()
        for path in (folder / 'journal').glob('intent-*.sqlite3'):
            if path.name == 'intent-device.sqlite3': continue
            try:
                with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
                    rows = db.execute('SELECT id,environment,account FROM intent_pin').fetchall()
                if len(rows) > 1 or (rows and rows[0][0] != 1):
                    raise ValueError('Conflicting retained journal account evidence.')
                if rows:
                    self.claim(identity, rows[0][1], rows[0][2])
                    bindings.add((rows[0][1], rows[0][2]))
            except sqlite3.Error as exc:
                raise ValueError('Cannot verify retained journal account ownership; restore its private recovery backup.') from exc
        return bindings

    def claim(self, identity, environment, account):
        if environment not in ('paper', 'live') or not isinstance(account, str) or not account:
            raise ValueError('Cannot establish broker account ownership.')
        with self.database() as db:
            db.execute('BEGIN IMMEDIATE')
            owner = db.execute('SELECT route FROM ownership WHERE broker=? AND environment=? AND account=?',
                               ('alpaca', environment, account)).fetchone()
            if owner and owner[0] != identity and not self.bank.enabled(Scope('alpaca',account,environment)):
                raise ValueError('This Alpaca account and environment belongs to another route. Its journal must be retained.')
            db.execute('INSERT OR IGNORE INTO ownership VALUES (?, ?, ?, ?)', ('alpaca', environment, account, identity))

    @property
    def session(self):
        with self.guard:
            return self.sessions[self.selected]

    def add(self, label):
        label = str(label).strip()
        if not label or len(label) > 80:
            raise ValueError('Enter a connection name of 1–80 characters.')
        with self.guard:
            if self.stopping:
                raise ValueError('Connections are shutting down.')
            if len(self.sessions) >= 16:
                raise ValueError('Maximum 16 connections. Existing journals must be retained.')
            identity = uuid4().hex
            route = dict(id=identity, label=label, legacy=False)
            self._session(route)
            with self.database() as db:
                db.execute('INSERT INTO routes VALUES (?, ?, 0)', (identity, label))
            self.select(identity)
            return identity

    def select(self, identity):
        with self.guard:
            if identity not in self.sessions:
                raise ValueError('Unknown connection.')
            with self.database() as db:
                db.execute('UPDATE selection SET route=? WHERE singleton=1', (identity,))
            self.selected = identity

    async def invoke(self, identity, method, *args, **kwargs):
        if method=='provider_return':
            from .oauth_return import parse_oauth_return
            flow=parse_oauth_return(args[0])
            # Only route by the opaque, locally pending flow. The originating
            # client still validates owner, expiry, generation and one-shot proof.
            async with self.operations:
                if self.stopping: raise ValueError('Connections are shutting down.')
                origins=[session for session in self.sessions.values()
                         if flow and session.oauth and session.oauth.pending and session.oauth.flow==flow]
                if len(origins)!=1: raise ValueError('No unique pending provider connection on this device.')
                return await self._invoke(origins[0],'provider_complete',*args,**kwargs)
        session=self.sessions[identity]
        settings=args[0] if args else kwargs.get('settings',{})
        if method=='settings' and settings.get('enabled'):
            if isinstance(session.broker,ManagedAccount) and session.broker.scope in self.recovering:
                raise ValueError('Account recovery in progress; entries must stay paused.')
        if method in ('bank_enable','bank_status','bank_configure','bank_recovery','bank_repair'):
            async with self.operations:
                if self.stopping: raise ValueError('Connections are shutting down.')
                return await self.bank_operation(identity,method,*args,**kwargs)
        if method in ('disconnect_all', 'shutdown'):
            async with self.operations:
                if method == 'shutdown': self.stopping = True
                results = await asyncio.gather(*(self._invoke(session, 'shutdown' if method == 'shutdown' else 'disconnect')
                                                for session in self.sessions.values()), return_exceptions=True)
                for result in results:
                    if isinstance(result, BaseException): raise result
            return
        # Serialize account verification through broker installation across every route.
        # The lookup check therefore cannot race another route's connect.
        if method in ('connect', 'connect_alerts', 'provider_complete'):
            async with self.operations:
                if self.stopping: raise ValueError('Connections are shutting down.')
                return await self._invoke(self.sessions[identity], method, *args, **kwargs)
        if self.stopping: raise ValueError('Connections are shutting down.')
        return await self._invoke(self.sessions[identity], method, *args, **kwargs)

    def bank_scope(self,identity):
        session=self.sessions[identity]
        if not session.credentials.exists(): raise ValueError('Connect and save an Alpaca trade account first.')
        saved=json.loads(load_secret(session.credentials))
        return Scope('alpaca',saved['account'],saved['pair']['environment']),saved

    async def bank_operation(self,identity,method,*args,**kwargs):
        scope,saved=self.bank_scope(identity)
        if method in ('bank_recovery','bank_repair'):
            broker=self.sessions[identity].broker
            if not isinstance(broker,ManagedAccount): raise ValueError('Reconnect this account with its ID bank enabled first.')
            affected=[session for session in self.sessions.values()
                      if isinstance(session.broker,ManagedAccount) and session.broker.scope==scope]
            def pause():
                for session in affected:
                    if session.device:
                        session.device.engine.save_settings({'enabled':False})
                        session.device.changed.set()
            self.recovering.add(scope)
            try:
                # Pause durably before the first await, including cancellation
                # while another route is finishing its lifecycle transition.
                pause()
                async with AsyncExitStack() as stack:
                    for session in affected:
                        await stack.enter_async_context(session.lifecycle)
                    if self.sessions[identity].broker is not broker: raise ValueError('Connection changed; reconnect before checking evidence.')
                    task=asyncio.create_task(asyncio.to_thread(broker.repair_flat_account if method=='bank_repair' else broker.recovery_check))
                    try: return await asyncio.shield(task)
                    except asyncio.CancelledError:
                        await task
                        raise
            finally:
                try: pause()
                finally: self.recovering.discard(scope)
        if method=='bank_status':
            enabled=self.bank.enabled(scope)
            from .recovery_assistant import recovery_report
            return dict(enabled=enabled,account=scope.account,environment=scope.environment,
                recovery=recovery_report(self.bank,scope) if enabled else None,
                balance=self.bank.account(scope) if enabled else {},
                active=self.bank.active(scope) if enabled else [],
                history=self.bank.history_rows(scope) if enabled else [],
                fees={asset:self.bank.fee(scope,identity,asset) for asset in ('stock','option')} if enabled else {},
                policies={asset:self.bank.policy(scope,identity,asset) for asset in ('stock','option')} if enabled else {})
        if method=='bank_configure':
            asset,mode,value,fee=args
            self.bank.configure(scope,identity,asset,dict(mode=mode,value=value),fee)
            return await self.bank_operation(identity,'bank_status')
        # Drain every worker before transitioning an exclusive account to banked
        # execution. The user's existing enable-orders settings are not restored.
        for session in self.sessions.values():
            await session.disconnect()
        session=self.sessions[identity]
        if saved.get('bearer'): session.require_oauth_owner(saved)
        raw=session._bank_raw_factory(scope.environment,saved.get('key',''),saved.get('secret',''),scope.account,
                **({'bearer':saved['bearer']} if saved.get('bearer') else {}))
        try:
            def setup():
                with self.bank.locked(scope):
                    raw.verify(scope.environment)
                    journals=[]
                    for route,other in self.sessions.items():
                        for path in (other.folder/'journal').glob('intent-*.sqlite3'):
                            if path.name=='intent-device.sqlite3': continue
                            with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
                                pin=db.execute('SELECT environment,account FROM intent_pin WHERE id=1').fetchone()
                            if pin and tuple(pin)==(scope.environment,scope.account):
                                verify_legacy_journal(path,raw,scope,self.bank,route)
                                journals.append((route,path))
                    funds=raw.allocation_funds()
                    if (funds.get('account'),funds.get('environment'),funds.get('currency'))!=(scope.account,scope.environment,'USD'):
                        raise BankConflict('Verified destination USD funds required')
                    from datetime import datetime,timezone
                    if not 0<=(datetime.now(timezone.utc)-funds['observed_at']).total_seconds()<=10:
                        raise BankConflict('Fresh account funds required')
                    positions=raw.allocation_positions()
                    for route,path in journals:
                        self.bank.register_journal(scope,route,path,path.stem[len('intent-'):])
                    self.bank.enable(scope,funds['cash'],funds['equity'])
                    self.bank.inventory(scope,positions)
            task=asyncio.create_task(asyncio.to_thread(setup))
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise
        finally:
            raw.close()
        return await self.bank_operation(identity,'bank_status')

    async def _invoke(self, session, method, *args, **kwargs):
        tracked = method.startswith('provider_') or method in ('customer_login', 'customer_refresh')
        task = asyncio.current_task()
        if tracked: session.oauth_jobs.add(task)
        try:
            value = getattr(session, method)(*args, **kwargs)
            return await value if inspect.isawaitable(value) else value
        finally:
            if tracked: session.oauth_jobs.discard(task)
