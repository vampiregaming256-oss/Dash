"""Shared live state. Every feed (Kite or simulator) pushes normalised ticks into one Store."""
import collections, datetime, threading
from .util import IST, mins, num, OPEN_MIN, CLOSE_MIN

NIFTY50 = ('ADANIENT ADANIPORTS APOLLOHOSP ASIANPAINT AXISBANK BAJAJ-AUTO BAJFINANCE BAJAJFINSV BEL BHARTIARTL '
           'CIPLA COALINDIA DRREDDY EICHERMOT ETERNAL GRASIM HCLTECH HDFCBANK HDFCLIFE HINDALCO '
           'HINDUNILVR ICICIBANK INDIGO INFY ITC JIOFIN JSWSTEEL KOTAKBANK LT M&M '
           'MARUTI MAXHEALTH NESTLEIND NTPC ONGC POWERGRID RELIANCE SBILIFE SBIN SHRIRAMFIN '
           'SUNPHARMA TATACONSUM TATASTEEL TCS TECHM TITAN TMPV TRENT ULTRACEMCO WIPRO').split()
# approximate index weights (%), used for weighted breadth and the heat map size; unknown symbols get 1.0
WEIGHTS = {'HDFCBANK': 12.9, 'ICICIBANK': 8.9, 'RELIANCE': 8.6, 'INFY': 4.8, 'BHARTIARTL': 4.7, 'LT': 3.9, 'ITC': 3.4,
           'TCS': 2.9, 'AXISBANK': 3.0, 'SBIN': 3.2, 'KOTAKBANK': 2.7, 'M&M': 2.6, 'BAJFINANCE': 2.3, 'HINDUNILVR': 1.9,
           'SUNPHARMA': 1.6, 'HCLTECH': 1.5, 'MARUTI': 1.6, 'NTPC': 1.4, 'TITAN': 1.3, 'ETERNAL': 1.3, 'ULTRACEMCO': 1.2,
           'TATASTEEL': 1.2, 'BEL': 1.2, 'POWERGRID': 1.1, 'TRENT': 0.9, 'ASIANPAINT': 0.9, 'BAJAJFINSV': 0.9,
           'ADANIPORTS': 0.9, 'JSWSTEEL': 0.9, 'GRASIM': 0.8, 'ONGC': 0.8, 'HINDALCO': 0.9, 'SHRIRAMFIN': 0.9,
           'TECHM': 0.8, 'BAJAJ-AUTO': 0.8, 'CIPLA': 0.7, 'COALINDIA': 0.7, 'EICHERMOT': 0.8, 'SBILIFE': 0.7,
           'HDFCLIFE': 0.7, 'NESTLEIND': 0.7, 'TATACONSUM': 0.6, 'DRREDDY': 0.6, 'APOLLOHOSP': 0.6, 'JIOFIN': 0.8,
           'ADANIENT': 0.6, 'WIPRO': 0.6, 'INDIGO': 1.0, 'MAXHEALTH': 0.6, 'TMPV': 0.6}


class Store:
    SPOT, VIX = 256265, 264969            # Kite instrument tokens: NSE:NIFTY 50, NSE:INDIA VIX

    def __init__(self):
        self.lock = threading.RLock()
        self.reset()

    def reset(self):
        self.ticks = {}            # token -> normalised tick
        self.meta = {}             # token -> {tsym, kind: SPOT/VIX/FUT/OPT/EQ, strike, opt: CE/PE, expiry(date), lot}
        self.chain = {}            # expiry 'YYYY-MM-DD' -> {strike: {'CE': token, 'PE': token}}
        self.expiries = []         # sorted 'YYYY-MM-DD'
        self.fut = None            # token of the near-month NIFTY future
        self.lot = 65
        self.step = 50
        self.stocks = {}           # token -> symbol
        self.prev_oi = {}          # token -> previous session closing OI
        self.oi_hist = {}          # token -> {epoch_minute: oi}
        self.flow = {}             # token -> aggressor volume classification
        self.c1 = {'spot': [], 'fut': []}   # 1-minute candles, several sessions
        self.series = []           # one row per minute of derived metrics (for charts and the signal engine)
        self.tape = collections.deque(maxlen=60)   # large aggressive trades
        self.ad_hist = []          # [epoch, adv, dec] (backfilled + live)
        self.day = None
        self.status = {'feed': 'idle', 'msg': 'Not started', 'mode': '-', 'backfill': ''}

    # ---------------- instruments ----------------
    def add_meta(self, token, **kw):
        self.meta[token] = kw
        if kw.get('kind') == 'OPT':
            e = kw['expiry'].isoformat()
            self.chain.setdefault(e, {}).setdefault(kw['strike'], {})[kw['opt']] = token
            if e not in self.expiries:
                self.expiries.append(e); self.expiries.sort()

    # ---------------- ticks ----------------
    def on_tick(self, token, ltp, ts, vol=None, oi=None, tbq=None, tsq=None, avg=None, ohlc=None, depth=None, ltq=None):
        """Normalised tick. depth = {'buy': [(price, qty, orders)...], 'sell': [...]}"""
        with self.lock:
            t = self.ticks.get(token)
            if t is None:
                t = self.ticks[token] = {'ltp': 0.0, 'vol': 0.0, 'oi': 0.0, 'tbq': 0.0, 'tsq': 0.0, 'avg': 0.0,
                                         'o': 0.0, 'h': 0.0, 'l': 0.0, 'c': 0.0, 'buy': [], 'sell': [], 'ts': 0}
            prev_ltp, prev_vol = t['ltp'], t['vol']
            prev_bid = t['buy'][0][0] if t['buy'] else 0
            prev_ask = t['sell'][0][0] if t['sell'] else 0
            t['ltp'] = num(ltp); t['ts'] = ts
            if vol is not None: t['vol'] = num(vol)
            if oi is not None: t['oi'] = num(oi)
            if tbq is not None: t['tbq'] = num(tbq)
            if tsq is not None: t['tsq'] = num(tsq)
            if avg is not None: t['avg'] = num(avg)
            if ohlc:
                t['o'], t['h'], t['l'], t['c'] = (num(ohlc.get(k)) for k in ('open', 'high', 'low', 'close'))
            if depth:
                t['buy'] = [x for x in depth.get('buy', []) if x[1] > 0 or x[0] > 0]
                t['sell'] = [x for x in depth.get('sell', []) if x[1] > 0 or x[0] > 0]
            m = self.meta.get(token, {})
            kind = m.get('kind')
            # ---- aggressor classification (order flow): trade at ask = buyer, at bid = seller, else tick rule
            if vol is not None and kind in ('FUT', 'OPT'):
                f = self.flow.setdefault(token, {'bv': 0.0, 'sv': 0.0, 'dir': 0, 'init': False})
                dv = t['vol'] - prev_vol
                if not f['init'] or dv < 0:        # first tick of the session / new day: only set the baseline
                    f['init'] = True
                elif dv > 0:
                    p = t['ltp']
                    if prev_ask and p >= prev_ask: d = 1
                    elif prev_bid and p <= prev_bid: d = -1
                    elif p > prev_ltp: d = 1
                    elif p < prev_ltp: d = -1
                    else: d = f['dir']
                    f['dir'] = d
                    if d > 0: f['bv'] += dv
                    elif d < 0: f['sv'] += dv
                    lots = dv / (m.get('lot') or self.lot)
                    big = 40 if kind == 'FUT' else 100
                    if d and lots >= big:
                        self.tape.appendleft({'t': ts, 'sym': m.get('tsym', ''), 'side': 'BUY' if d > 0 else 'SELL',
                                              'lots': round(lots), 'px': p, 'kind': kind, 'opt': m.get('opt', '')})
            # ---- 1-minute candles for spot and futures
            key = 'spot' if token == self.SPOT else 'fut' if token == self.fut else None
            if key and t['ltp']:
                dt = datetime.datetime.fromtimestamp(ts, IST)
                mm = mins(dt)
                if OPEN_MIN <= mm < CLOSE_MIN:
                    bt = int(ts // 60 * 60)
                    cs = self.c1[key]
                    dv = max(0.0, t['vol'] - prev_vol) if key == 'fut' and prev_vol else 0.0
                    if cs and cs[-1]['time'] == bt:
                        c = cs[-1]; c['h'] = max(c['h'], t['ltp']); c['l'] = min(c['l'], t['ltp']); c['c'] = t['ltp']; c['v'] += dv
                        if key == 'fut': c['oi'] = t['oi']
                    elif not cs or bt > cs[-1]['time']:
                        cs.append({'time': bt, 'o': t['ltp'], 'h': t['ltp'], 'l': t['ltp'], 'c': t['ltp'], 'v': dv, 'oi': t['oi']})
                        del cs[:-4000]

    # ---------------- helpers ----------------
    def ltp(self, token):
        t = self.ticks.get(token)
        return t['ltp'] if t else 0.0

    def spot(self):
        return self.ltp(self.SPOT) or self.ltp(self.fut)

    def chg_pct(self, token):
        t = self.ticks.get(token)
        if not t or not t['c'] or not t['ltp']:
            return 0.0
        return (t['ltp'] - t['c']) / t['c'] * 100

    def coi(self, token):
        t = self.ticks.get(token)
        if not t:
            return 0.0
        base = self.prev_oi.get(token)
        return t['oi'] - base if base is not None else 0.0

    def atm(self, spot=None):
        s = spot or self.spot()
        return int(round(s / self.step) * self.step) if s else 0
