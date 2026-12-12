"""Zerodha Kite Connect feed: instruments, KiteTicker websocket (full mode), historical backfill, positions."""
import datetime, threading, time, traceback
from .store import NIFTY50
from .util import IST, ist_now

try:
    from kiteconnect import KiteConnect, KiteTicker
except ImportError:                     # the simulator still works without the package
    KiteConnect = KiteTicker = None

WIDTH = 20          # strikes either side of ATM subscribed per expiry
LIVE_EXPIRIES = 2   # expiries streamed from the start; others are added when opened in the UI


class KiteFeed:
    name = 'KITE'

    def __init__(self, store, api_key, access_token):
        if KiteConnect is None:
            raise RuntimeError('pip install kiteconnect')
        self.st = store
        self.kite = KiteConnect(api_key=api_key)
        self.kite.set_access_token(access_token)
        self.api_key, self.token = api_key, access_token
        self.kws = None
        self.subscribed = set()
        self.full = set()
        self.opt_index = {}            # expiry -> {strike: {'CE': inst, 'PE': inst}} for every listed strike
        self._pos = {'available': True, 'net': [], 'orders': [], 't': 0, 'note': ''}
        self._hist_lock = threading.Lock()
        self.backfilled = set()
        self.streamed = set()

    def now(self):
        return ist_now()

    # ---------------------------------------------------------------- instruments
    def load_instruments(self):
        st = self.st
        st.reset(); st.status.update(mode='KITE LIVE', feed='loading', msg='Downloading instrument list')
        st.add_meta(st.SPOT, tsym='NIFTY 50', kind='SPOT')
        st.add_meta(st.VIX, tsym='INDIA VIX', kind='VIX')
        nfo = self.kite.instruments('NFO')
        today = ist_now().date()
        futs, self.opt_index = [], {}
        for i in nfo:
            if i.get('name') != 'NIFTY' or not i.get('expiry') or i['expiry'] < today:
                continue
            if i['instrument_type'] == 'FUT':
                futs.append(i)
            elif i['instrument_type'] in ('CE', 'PE'):
                self.opt_index.setdefault(i['expiry'].isoformat(), {}).setdefault(int(i['strike']), {})[i['instrument_type']] = i
        futs.sort(key=lambda x: x['expiry'])
        if not futs or not self.opt_index:
            raise RuntimeError('NIFTY contracts not found in the NFO instrument list')
        f = futs[0]
        st.fut = f['instrument_token']; st.lot = int(f['lot_size'])
        st.add_meta(st.fut, tsym=f['tradingsymbol'], kind='FUT', expiry=f['expiry'], lot=st.lot)
        ks = sorted(next(iter(self.opt_index.values())))
        steps = [b - a for a, b in zip(ks, ks[1:]) if b > a]
        st.step = min(steps, key=steps.count) if steps else 50
        st.step = 50 if st.step not in (50, 100) else st.step
        for e in sorted(self.opt_index):
            st.expiries.append(e)
        st.expiries.sort()
        nse = self.kite.instruments('NSE')
        want = set(NIFTY50)
        for i in nse:
            if i['tradingsymbol'] in want and i.get('instrument_type') == 'EQ' and i.get('segment') == 'NSE':
                st.stocks[i['instrument_token']] = i['tradingsymbol']
                st.add_meta(i['instrument_token'], tsym=i['tradingsymbol'], kind='EQ')
        spot = self.kite.ltp(['NSE:NIFTY 50'])['NSE:NIFTY 50']['last_price']
        st.ticks[st.SPOT] = {'ltp': spot, 'vol': 0, 'oi': 0, 'tbq': 0, 'tsq': 0, 'avg': 0, 'o': 0, 'h': 0, 'l': 0, 'c': 0, 'buy': [], 'sell': [], 'ts': time.time()}
        return spot

    def _option_tokens(self, exp, spot):
        idx = self.opt_index.get(exp, {})
        ks = sorted(idx)
        if not ks:
            return []
        atm = min(ks, key=lambda k: abs(k - spot))
        i = ks.index(atm)
        out = []
        for K in ks[max(0, i - WIDTH): i + WIDTH + 1]:
            for o, ins in idx[K].items():
                tok = ins['instrument_token']
                if tok not in self.st.meta:
                    self.st.add_meta(tok, tsym=ins['tradingsymbol'], kind='OPT', strike=K, opt=o, expiry=ins['expiry'], lot=int(ins['lot_size']))
                out.append(tok)
        return out

    def _subscribe(self, tokens, full=True):
        new = [t for t in tokens if t not in self.subscribed]
        self.subscribed.update(new)
        if full:
            self.full.update(new)
        if self.kws and self.kws.is_connected() and new:
            self.kws.subscribe(new)
            self.kws.set_mode(self.kws.MODE_FULL if full else self.kws.MODE_QUOTE, new)
        return new

    def ensure_expiry(self, exp):
        """Called from the UI when an expiry is opened: stream it if it is not streamed yet."""
        if exp in self.opt_index and exp not in self.streamed:
            self.streamed.add(exp)
            new = self._subscribe(self._option_tokens(exp, self.st.spot()))
            if new:
                threading.Thread(target=self._backfill_options, args=(new,), daemon=True).start()

    # ---------------------------------------------------------------- websocket
    def _on_ticks(self, ws, ticks):
        now = time.time()
        st = self.st
        for t in ticks:
            tok = t.get('instrument_token')
            if tok is None:
                continue
            d = t.get('depth')
            depth = None
            if d:
                depth = {'buy': [(x['price'], x['quantity'], x['orders']) for x in d.get('buy', [])],
                         'sell': [(x['price'], x['quantity'], x['orders']) for x in d.get('sell', [])]}
            st.on_tick(tok, t.get('last_price', 0), now, vol=t.get('volume_traded'), oi=t.get('oi'),
                       tbq=t.get('total_buy_quantity'), tsq=t.get('total_sell_quantity'), avg=t.get('average_traded_price'),
                       ohlc=t.get('ohlc'), depth=depth)

    def _on_connect(self, ws, resp):
        full = list(self.full); quote = [t for t in self.subscribed if t not in self.full]
        if full:
            ws.subscribe(full); ws.set_mode(ws.MODE_FULL, full)
        if quote:
            ws.subscribe(quote); ws.set_mode(ws.MODE_QUOTE, quote)
        self.st.status.update(feed='live', msg=f'Streaming {len(self.subscribed)} instruments')

    def _on_close(self, ws, code, reason):
        self.st.status.update(feed='reconnecting', msg=f'Websocket closed ({code} {reason}); reconnecting')

    def _on_error(self, ws, code, reason):
        self.st.status.update(feed='error', msg=f'Websocket error {code}: {reason}')

    def _on_noreconnect(self, ws):
        self.st.status.update(feed='down', msg='Websocket gave up reconnecting: log in again')

    # ---------------------------------------------------------------- start
    def start(self, engine):
        spot = self.load_instruments()
        st = self.st
        base = [st.SPOT, st.VIX, st.fut]
        opts = []
        for e in st.expiries[:LIVE_EXPIRIES]:
            opts += self._option_tokens(e, spot)
            self.streamed.add(e)
        self.subscribed.update(base + opts); self.full.update(base + opts)
        self.subscribed.update(st.stocks)                       # stocks in quote mode (no depth needed)
        self.kws = KiteTicker(self.api_key, self.token, reconnect=True, reconnect_max_tries=300)
        self.kws.on_ticks = self._on_ticks
        self.kws.on_connect = self._on_connect
        self.kws.on_close = self._on_close
        self.kws.on_error = self._on_error
        self.kws.on_noreconnect = self._on_noreconnect
        self.kws.on_reconnect = lambda ws, n: st.status.update(feed='reconnecting', msg=f'Reconnecting (attempt {n})')
        self.kws.connect(threaded=True)
        engine.start()
        threading.Thread(target=self._backfill_all, args=(opts,), daemon=True).start()
        threading.Thread(target=self._housekeeping, daemon=True).start()

    def stop(self):
        try:
            if self.kws:
                self.kws.close()
        except Exception:
            pass

    # ---------------------------------------------------------------- historical backfill (3 requests / second limit)
    def _hist(self, tok, days, interval, oi=False):
        with self._hist_lock:
            time.sleep(0.36)
            to = ist_now().replace(tzinfo=None)
            return self.kite.historical_data(tok, to - datetime.timedelta(days=days), to, interval, oi=oi)

    @staticmethod
    def _epoch(d):
        if d.tzinfo is None:
            d = d.replace(tzinfo=IST)
        return int(d.timestamp())

    def _backfill_all(self, opts):
        st = self.st
        try:
            st.status['backfill'] = 'index candles'
            rows = self._hist(st.SPOT, 6, 'minute')
            c = [dict(time=self._epoch(r['date']), o=r['open'], h=r['high'], l=r['low'], c=r['close'], v=0) for r in rows]
            with st.lock:
                live = [x for x in st.c1['spot'] if not c or x['time'] > c[-1]['time']]
                st.c1['spot'] = c + live
            rows = self._hist(st.fut, 6, 'minute', oi=True)
            c = [dict(time=self._epoch(r['date']), o=r['open'], h=r['high'], l=r['low'], c=r['close'], v=r['volume'], oi=r.get('oi', 0)) for r in rows]
            today = ist_now().date()
            prev = [r for r in rows if r['date'].date() < today]
            with st.lock:
                live = [x for x in st.c1['fut'] if not c or x['time'] > c[-1]['time']]
                st.c1['fut'] = c + live
                if prev:
                    st.prev_oi[st.fut] = prev[-1].get('oi', 0)
            self._backfill_options(opts)
            self._backfill_breadth()
            st.status['backfill'] = 'done'
        except Exception as e:
            st.status['backfill'] = f'error: {e}'
            traceback.print_exc()

    def _backfill_options(self, toks):
        st = self.st
        spot = st.spot()
        toks = sorted(toks, key=lambda t: abs(st.meta[t].get('strike', 0) - spot))     # near the money first
        today = ist_now().date()
        for n, tok in enumerate(toks):
            if tok in self.backfilled:
                continue
            st.status['backfill'] = f'option OI {n + 1}/{len(toks)}'
            try:
                rows = self._hist(tok, 5, 'minute', oi=True)
            except Exception as e:
                print('oi backfill', tok, e)
                continue
            self.backfilled.add(tok)
            prev = [r for r in rows if r['date'].date() < today]
            with st.lock:
                if prev:
                    st.prev_oi[tok] = prev[-1].get('oi', 0)
                h = st.oi_hist.setdefault(tok, {})
                for r in rows:
                    if r['date'].date() == today and r.get('oi'):
                        h[self._epoch(r['date'])] = r['oi']

    def _backfill_breadth(self):
        st = self.st
        today = ist_now().date()
        counts = {}
        for n, (tok, sym) in enumerate(list(st.stocks.items())):
            st.status['backfill'] = f'breadth {n + 1}/{len(st.stocks)}'
            try:
                rows = self._hist(tok, 6, '5minute')
            except Exception as e:
                print('breadth backfill', sym, e)
                continue
            prev = [r for r in rows if r['date'].date() < today]
            if not prev:
                continue
            pc = prev[-1]['close']
            for r in rows:
                if r['date'].date() == today:
                    a = counts.setdefault(self._epoch(r['date']) + 300, [0, 0])
                    a[0] += r['close'] > pc; a[1] += r['close'] < pc
        with st.lock:
            live = [x for x in st.ad_hist if not counts or x[0] > max(counts)]
            st.ad_hist = [[t, a, d] for t, (a, d) in sorted(counts.items())] + live

    # ---------------------------------------------------------------- re-centre strikes, poll positions
    def _housekeeping(self):
        while True:
            time.sleep(60)
            try:
                spot = self.st.spot()
                for e in sorted(self.streamed):
                    new = self._subscribe(self._option_tokens(e, spot))
                    if new:
                        self._backfill_options(new)
            except Exception as e:
                print('housekeeping', e)

    def positions(self):
        p = self._pos
        if time.time() - p['t'] > 4:
            p['t'] = time.time()
            try:
                net = self.kite.positions().get('net', [])
                orders = self.kite.orders()
                rows = []
                for x in net:
                    tok = x.get('instrument_token')
                    t = self.st.ticks.get(tok)
                    ltp = t['ltp'] if t and t['ltp'] else x.get('last_price', 0)
                    q = x.get('quantity', 0)
                    pnl = (x.get('sell_value', 0) - x.get('buy_value', 0)) + q * ltp * x.get('multiplier', 1)
                    rows.append(dict(tsym=x['tradingsymbol'], exch=x['exchange'], product=x['product'], qty=q,
                                     avg=x.get('average_price', 0), ltp=ltp, pnl=round(pnl, 2)))
                p.update(net=rows, orders=[dict(t=str(o.get('order_timestamp', ''))[11:19], tsym=o['tradingsymbol'], side=o['transaction_type'],
                                                qty=o['quantity'], px=o.get('average_price') or o.get('price'), status=o['status'])
                                           for o in orders[-25:]][::-1], note='')
            except Exception as e:
                p['note'] = f'Could not read positions: {e}'
        return {k: v for k, v in p.items() if k != 't'}
