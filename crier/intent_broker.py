"""Alpaca order adapter with explicit environment and account identity pinning.

No HTTP retries are configured: a timed-out POST is resolved by the engine using
its persisted client_order_id. Credentials are kept in memory, never the journal.
"""
from decimal import Decimal
from threading import Lock
from time import monotonic, time
from urllib.parse import quote
import httpx

from .alpaca import MAX_RETRY_AFTER_SECONDS, retry_after_seconds

HOSTS={'paper':'https://paper-api.alpaca.markets','live':'https://api.alpaca.markets'}
_rate_limit_lock = Lock()
_rate_limit_until = {}

def alpaca_headers(key='', secret='', *, bearer=''):
    if bearer:
        if key or secret or not isinstance(bearer,str) or any(ord(c)<33 or ord(c)>126 for c in bearer):
            raise ValueError('Use one credential mode')
        return {'Authorization':'Bearer '+bearer}
    if not all(isinstance(x,str) and x.strip() for x in (key,secret)):
        raise ValueError('Both API credentials required')
    return {'APCA-API-KEY-ID':key,'APCA-API-SECRET-KEY':secret}

class BrokerNotSubmitted(RuntimeError):
    """Broker definitely did not accept an order; safe to invalidate the intent."""

class BrokerRateLimited(BrokerNotSubmitted):
    """Alpaca explicitly refused the request or its cooldown prevented dispatch."""

    def __init__(self, retry_after):
        super().__init__('Alpaca HTTP 429 rate limit')
        self.retry_after = retry_after


def _rate_limit_delay(headers):
    retry_after = retry_after_seconds(headers)
    if retry_after:
        return retry_after
    try:
        return max(1, min(MAX_RETRY_AFTER_SECONDS, int(headers['X-RateLimit-Reset']) - time()))
    except (KeyError, ValueError, OverflowError):
        return 5


class BrokerSuperseded(RuntimeError):
    """Preflight finished but the durable instruction changed before dispatch."""

class AlpacaIntentBroker:
    def __init__(self, environment, key, secret, account, client=None, *, bearer=''):
        if environment not in HOSTS or not all(isinstance(x,str) and x.strip() for x in (account,)):
            raise ValueError('Environment, credentials and pinned account are required')
        self.environment, self.account = environment, account
        self.data_headers=alpaca_headers(key,secret,bearer=bearer)
        self.url=HOSTS[environment]
        self.client=client or httpx.Client(headers=self.data_headers,timeout=15,trust_env=False,follow_redirects=False)

    def _request(self, method, path, **kwargs):
        scope = (self.environment, self.account)
        with _rate_limit_lock:
            remaining = _rate_limit_until.get(scope, 0) - monotonic()
            if remaining > 0:
                raise BrokerRateLimited(remaining)
            _rate_limit_until.pop(scope, None)
        response=self.client.request(method,self.url+path,follow_redirects=False,**kwargs)
        if response.status_code == 429:
            delay = _rate_limit_delay(response.headers)
            with _rate_limit_lock:
                now = monotonic()
                deadline = max(_rate_limit_until.get(scope, 0), now + delay)
                _rate_limit_until[scope] = deadline
            raise BrokerRateLimited(deadline - now)
        response.raise_for_status()
        return response.json() if response.content else None
    def verify(self, environment):
        self._account(environment)
        return self.account
    def _account(self, environment):
        if environment!=self.environment: raise ValueError('Broker environment mismatch')
        account=self._request('GET','/v2/account')
        if account.get('id')!=self.account: raise ValueError('Broker account mismatch')
        if account.get('status')!='ACTIVE' or account.get('trading_blocked') or account.get('account_blocked'): raise ValueError('Account cannot trade')
        return account
    def _asset(self, symbol, asset):
        if asset=='option':
            contract=self._request('GET','/v2/options/contracts/'+quote(symbol,safe=''))
            if contract.get('symbol')!=symbol or not contract.get('tradable') or contract.get('status')!='active' or Decimal(str(contract.get('size','0')))!=100: raise ValueError('Unsupported option contract')
            return contract
        else:
            info=self._request('GET','/v2/assets/'+quote(symbol,safe=''))
            if info.get('symbol')!=symbol or info.get('class')!='us_equity' or not info.get('tradable') or info.get('status')!='active': raise ValueError('Asset is not tradable')
            return info
    def metadata(self, event):
        account=self._account(event['environment'])
        instrument=self._asset(event['symbol'],event['asset'])
        if account.get('currency')!='USD' or instrument.get('currency','USD')!='USD':
            raise ValueError('Execution policy requires verified USD metadata')
        return dict(account=self.account,environment=self.environment,symbol=event['symbol'],
                    asset=event['asset'],currency='USD',multiplier=100 if event['asset']=='option' else 1)
    def submit(self, order):
        return self.submit_checked(order, lambda: True)
    def submit_checked(self, order, can_submit):
        try:
            if '_policy_metadata' in order:
                fresh=self.metadata(dict(order,environment=self.environment))
                if fresh!=order['_policy_metadata']:
                    raise BrokerSuperseded('Policy metadata changed during preflight')
            else:
                self.verify(self.environment)
                self._asset(order['symbol'],order['asset'])
        except (BrokerSuperseded, BrokerRateLimited):
            raise
        except Exception as exc:
            raise BrokerNotSubmitted('Account or instrument preflight failed') from exc
        body={k:v for k,v in order.items() if k not in ('asset','_policy_metadata')}
        body['time_in_force']='day'
        # position_intent also makes Alpaca reject a close that could create a short.
        body['position_intent']='buy_to_open' if order['side']=='buy' else 'sell_to_close'
        if not can_submit(): raise BrokerSuperseded('Intent superseded during preflight')
        try: return self._request('POST','/v2/orders',json=body)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (400,401,403,404):
                raise BrokerNotSubmitted('Broker rejected submission') from exc
            if exc.response.status_code==422:
                # A duplicate client_order_id may mean an earlier POST succeeded.
                # Only explicitly identified validation failures are definitive.
                try:
                    detail=exc.response.json()
                except ValueError:
                    detail={}
                message=str(detail.get('message','')).lower() if isinstance(detail,dict) else ''
                duplicate=any(word in message for word in ('client_order_id','duplicate','already exists','must be unique'))
                validation=any(word in message for word in ('invalid qty','invalid quantity','quantity must','invalid limit_price','invalid limit price','price must'))
                if validation and not duplicate:
                    raise BrokerNotSubmitted('Broker rejected order parameters') from exc
            raise
    def lookup(self, client_order_id):
        try: return self._request('GET','/v2/orders:by_client_order_id',params={'client_order_id':client_order_id})
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code==404: return None
            raise
    def cancel(self, broker_order_id):
        self.verify(self.environment)
        try: return self._request('DELETE','/v2/orders/'+quote(broker_order_id,safe=''))
        except httpx.HTTPStatusError as exc:
            # A fill can race cancellation; the engine obtains terminal truth next tick.
            if exc.response.status_code in (404,422): return None
            raise
    def position(self, symbol):
        try: row=self._request('GET','/v2/positions/'+quote(symbol,safe=''))
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code==404: return Decimal(0)
            raise
        if row.get('symbol')!=symbol: raise ValueError('Position identity mismatch')
        if 'qty_available' not in row: raise ValueError('Available position quantity missing')
        quantity=Decimal(str(row['qty_available']))
        if not quantity.is_finite(): raise ValueError('Invalid position quantity')
        return max(Decimal(0),quantity)
    def close(self): self.client.close()

    def allocation_funds(self):
        from datetime import datetime, timezone
        from .host_allocation import _amount, _format
        observed=datetime.now(timezone.utc)
        account=self._account(self.environment)
        if account.get('currency')!='USD': raise ValueError('USD account funds required')
        # Use cash and available non-margin buying power, never margin leverage.
        amounts=[_amount(str(account['cash'])),_amount(str(account['non_marginable_buying_power']))]
        options_cash=None
        if account.get('options_buying_power') is not None:
            try:options_cash=_format(min(min(amounts),_amount(str(account['options_buying_power']))))
            except ValueError:pass # Unusable options evidence never authorizes an option buy.
        return dict(account=self.account,environment=self.environment,currency='USD',
                    cash=_format(min(amounts)),options_cash=options_cash,equity=_format(_amount(str(account['equity']))),observed_at=observed)

    def allocation_positions(self):
        rows=self._request('GET','/v2/positions')
        if not isinstance(rows,list): raise ValueError('Complete positions required')
        positions={}
        for row in rows:
            symbol=row.get('symbol');quantity=Decimal(str(row.get('qty')))
            if (not isinstance(symbol,str) or not symbol or symbol in positions or
                    row.get('side')!='long' or row.get('asset_class') not in ('us_equity','us_option') or
                    not quantity.is_finite() or quantity<0 or quantity!=quantity.to_integral_value()):
                raise ValueError('Managed account requires verified whole long positions')
            positions[symbol]=int(quantity)
        return positions
