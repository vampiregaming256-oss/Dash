"""Market simulator: a realistic synthetic NIFTY session so the dashboard can be tried without a Kite login
(evenings, weekends, or to test the signal engine). Prices, OI, depth and order flow are all simulated."""
import datetime, math, random, threading, time
from . import greeks
from .store import NIFTY50, WEIGHTS
from .util import IST, mins, OPEN_MIN, CLOSE_MIN


def _tuesdays(start, n):
    d = start + datetime.timedelta(days=(1 - start.weekday()) % 7)
    return [d + datetime.timedelta(days=7 * i) for i in range(n)]


def _last_tuesday(y, m):
    d = datetime.date(y + (m == 12), m % 12 + 1, 1) - datetime.timedelta(days=1)
    return d - datetime.timedelta(days=(d.weekday() - 1) % 7)


class SimFeed:
    name = 'SIMULATOR'

    def __init__(self, store, seed=None, start_at='10:40'):
        self.st = store
        self.rng = random.Random(seed)
        real = datetime.datetime.now(IST)
        h, m = map(int, start_at.split(':'))
        if real.weekday() < 5 and OPEN_MIN + 20 <= mins(real) < CLOSE_MIN:
            self.v0 = real                    # market hours: follow the real clock
        else:
            self.v0 = real.replace(hour=h, minute=m, second=0, microsecond=0)
        self.r0 = time.time()
        self.lock = threading.Lock()
        self.vt = None                        # forced virtual time while fast-forwarding

    # ---------------------------------------------------------------- clock
    def now(self):
        if self.vt is not None:
            return self.vt
        return self.v0 + datetime.timedelta(seconds=time.time() - self.r0)

    def positions(self):
        return {'available': False, 'note': 'Simulator: no broker positions', 'net': []}

    def ensure_expiry(self, exp):
        pass

    # ---------------------------------------------------------------- setup
    def setup(self):
        st, R = self.st, self.rng
        st.reset(); st.status.update(mode='SIMULATOR', feed='connecting', msg='Building simulated market')
        day = self.v0.date()
        self.pc = round(R.uniform(24800, 26200), 2)
        self.spot = self.pc * (1 + R.gauss(0, 0.003))
        self.base_iv = R.uniform(0.11, 0.15)
        self.regime, self.regime_left = 0.0, 0
        st.step, st.lot = 50, 65
        tok = iter(range(1_000_001, 9_999_999))
        st.add_meta(st.SPOT, tsym='NIFTY 50', kind='SPOT')
        st.add_meta(st.VIX, tsym='INDIA VIX', kind='VIX')
        fexp = _last_tuesday(day.year, day.month)
        if fexp < day:
            fexp = _last_tuesday(day.year + (day.month == 12), day.month % 12 + 1)
        st.fut = next(tok)
        st.add_meta(st.fut, tsym=f"NIFTY{fexp.strftime('%y%b').upper()}FUT", kind='FUT', expiry=fexp, lot=st.lot)
        self.fexp = fexp
        self.opts = {}
        self.near_e = _tuesdays(day, 1)[0]
        atm = round(self.spot / 50) * 50
        for e in _tuesdays(day, 3):
            for K in range(atm - 20 * 50, atm + 21 * 50, 50):
                for o in ('CE', 'PE'):
                    t = next(tok)
                    st.add_meta(t, tsym=f"NIFTY{e.strftime('%y%b').upper()}{K}{o}", kind='OPT', strike=K, opt=o, expiry=e, lot=st.lot)
                    dist = abs(K - atm) / 50
                    oi0 = max(65 * 50, R.lognormvariate(math.log(65 * 6000 / (1 + 0.25 * dist)), 0.4)) * (1.3 if (o == 'CE') == (K > atm) else 0.8)
                    self.opts[t] = dict(K=K, o=o, e=e, oi=round(oi0 / 65) * 65, vol=0.0, prev=None)
                    st.prev_oi[t] = self.opts[t]['oi']
        self.stk = {}
        for s in NIFTY50:
            t = next(tok)
            st.stocks[t] = s
            st.add_meta(t, tsym=s, kind='EQ')
            pc = R.uniform(200, 6000)
            self.stk[t] = dict(pc=pc, px=pc * (1 + R.gauss(0, 0.004)), beta=R.uniform(0.6, 1.4), o=None, h=0, l=1e18)
        self.fut_oi = R.uniform(1.2e7, 1.6e7); st.prev_oi[st.fut] = self.fut_oi
        self.fut_vol = 0.0; self.vix_pc = R.uniform(11.5, 15); self.vix = self.vix_pc
        self.ohlc = {}
        self.depth = {}
        self._history()

    def _history(self):
        """Two previous sessions of 1-minute spot / futures candles so higher time frames have data."""
        st, R = self.st, self.rng
        px = self.pc * (1 + R.gauss(0, 0.01))
        d = self.v0.date()
        days = []
        while len(days) < 2:
            d -= datetime.timedelta(days=1)
            if d.weekday() < 5:
                days.append(d)
        for d in reversed(days):
            target = self.pc if d == days[0] else None
            n = 375; seq = []
            for i in range(n):
                o = px; px *= 1 + R.gauss(0, 0.00035)
                seq.append((o, px))
            if target:                       # make the last bar close at the previous close
                adj = target / px
                seq = [(o * (1 + (adj - 1) * i / n), c * (1 + (adj - 1) * (i + 1) / n)) for i, (o, c) in enumerate(seq)]
                px = target
            for i, (o, c) in enumerate(seq):
                t = int(datetime.datetime.combine(d, datetime.time(9, 15), IST).timestamp()) + 60 * i
                h = max(o, c) * (1 + abs(R.gauss(0, 0.00015))); l = min(o, c) * (1 - abs(R.gauss(0, 0.00015)))
                st.c1['spot'].append(dict(time=t, o=o, h=h, l=l, c=c, v=0))
                b = 1 + 0.0035
                st.c1['fut'].append(dict(time=t, o=o * b, h=h * b, l=l * b, c=c * b, v=R.uniform(1500, 5000), oi=self.fut_oi))

    # ---------------------------------------------------------------- market step
    def _quote(self, token, fair, tick, ts, buy_prob, flow, qty_scale, oi=None, ohlc_pc=None, lot=65, biasq=0.0, spr_pct=0.0015):
        """Emit one tick for a traded instrument: optional trade at bid/ask, then fresh depth around fair."""
        R, st = self.rng, self.st
        fair = max(tick, fair)
        prev = self.depth.get(token)
        vol = None; ltp = None
        o = self.ohlc.setdefault(token, {'open': fair, 'high': fair, 'low': fair, 'close': ohlc_pc or fair, 'vol': 0.0})
        if prev and R.random() < flow:
            side = 1 if R.random() < buy_prob else -1
            ltp = prev['sell'][0][0] if side > 0 else prev['buy'][0][0]
            o['vol'] += lot * max(1, int(R.expovariate(1 / (qty_scale * (2.5 if R.random() < 0.04 else 1)))))
        else:
            ltp = st.ltp(token) or fair
        o['high'] = max(o['high'], ltp); o['low'] = min(o['low'], ltp)
        spr = max(tick, round(fair * spr_pct * self.rng.uniform(0.6, 1.4) / tick) * tick) if fair > 40 else tick
        bid = math.floor((fair - spr / 2) / tick) * tick; ask = bid + spr
        bq = 1 + biasq; aq = 1 - biasq
        depth = {'buy': [(round(bid - i * tick, 2), lot * max(1, int(R.expovariate(1 / (qty_scale * 3 * bq)))), R.randint(1, 30)) for i in range(5)],
                 'sell': [(round(ask + i * tick, 2), lot * max(1, int(R.expovariate(1 / (qty_scale * 3 * aq)))), R.randint(1, 30)) for i in range(5)]}
        self.depth[token] = depth
        tb = sum(q for _, q, _ in depth['buy']) * R.uniform(18, 26); ts_ = sum(q for _, q, _ in depth['sell']) * R.uniform(18, 26)
        st.on_tick(token, round(ltp, 2), ts, vol=o['vol'], oi=oi, tbq=tb, tsq=ts_, avg=None,
                   ohlc={'open': o['open'], 'high': o['high'], 'low': o['low'], 'close': o['close']}, depth=depth)

    def step(self, now, dt):
        R, st = self.rng, self.st
        ts = now.timestamp()
        if not OPEN_MIN <= mins(now) < CLOSE_MIN:
            return
        if self.regime_left <= 0:                       # trend regimes of 15-45 minutes
            self.regime = R.choice([0.9, 0.6, 0, 0, -0.6, -0.9]) * R.uniform(0.6, 1.2)
            self.regime_left = R.uniform(900, 2700)
        self.regime_left -= dt
        sig = 0.13 / math.sqrt(252 * 22500) * 0.9
        drift = self.regime * 0.0010 / 1800              # ~0.12 % per 30 min in a full trend
        ret = drift * dt + sig * math.sqrt(dt) * R.gauss(0, 1)
        self.spot *= 1 + ret
        up = self.regime
        self.base_iv = min(0.35, max(0.08, self.base_iv * (1 - ret * 3) + R.gauss(0, 0.00005) * math.sqrt(dt)))
        self.vix = max(8, self.vix * (1 - ret * 4) + R.gauss(0, 0.002))
        with st.lock:
            for tok, nm in ((st.SPOT, 'spot'), (st.VIX, 'vix')):
                v = self.spot if nm == 'spot' else self.vix
                o = self.ohlc.setdefault(tok, {'open': v, 'high': v, 'low': v, 'close': self.pc if nm == 'spot' else self.vix_pc})
                o['high'] = max(o['high'], v); o['low'] = min(o['low'], v)
                st.on_tick(tok, round(v, 2), ts, ohlc=dict(o, close=o['close']))
            # futures
            tf = max((datetime.datetime.combine(self.fexp, datetime.time(15, 30), IST) - now).total_seconds() / 31536000, 0)
            fair = self.spot * (1 + 0.065 * tf)
            bp = 0.5 + 0.18 * up
            self.fut_oi += R.gauss(0, 1500) * math.sqrt(dt) + (abs(up) * 2200 if up else -600) * dt * (1 if R.random() < 0.7 else -1)
            self._quote(st.fut, fair, 0.1, ts, bp, min(1, 0.8 * dt), 12, oi=round(self.fut_oi / 65) * 65,
                        ohlc_pc=self.pc * 1.0035, biasq=0.25 * up, spr_pct=0.000008)
            t = st.ticks.get(st.fut)
            if t:
                vw = self.ohlc[st.fut]
                vw['pv'] = vw.get('pv', 0) + t['ltp'] * max(0, t['vol'] - vw.get('lv', 0)); vw['lv'] = t['vol']
                t['avg'] = vw['pv'] / t['vol'] if t['vol'] else t['ltp']
            # options
            atm = round(self.spot / 50) * 50
            for tok, op in self.opts.items():
                ty = max((datetime.datetime.combine(op['e'], datetime.time(15, 30), IST) - now).total_seconds() / 31536000, 1e-5)
                m = math.log(op['K'] / self.spot)
                iv = self.base_iv * (1 + 0.9 * m * m * 100 - 1.1 * m) + (0.004 * up if op['o'] == 'CE' else -0.004 * up)
                fair = greeks.price(self.spot, op['K'], ty, max(0.05, iv), 'c' if op['o'] == 'CE' else 'p')
                if op['prev'] is None:
                    op['prev'] = greeks.price(self.pc, op['K'], ty + 1 / 365, max(0.05, iv), 'c' if op['o'] == 'CE' else 'p')
                dist = abs(op['K'] - atm) / 50
                act = math.exp(-dist / 4) * (1.6 if op['e'] == self.near_e else 0.5) if dist < 30 else 0
                bull = up if op['o'] == 'CE' else -up
                if act > 0.02:                            # OI changes: writers add on the side the market moves away from
                    w = -bull                             # bullish: puts written (OI up), calls covered
                    op['oi'] = max(65 * 10, op['oi'] + 65 * round(R.gauss((2.2 * w + 0.5) * act * dt / 5, 6 * act * math.sqrt(dt / 5))))
                tick = 0.05
                if fair < 0.1:
                    continue
                self._quote(tok, fair, tick, ts, 0.5 + 0.2 * bull, min(1, 0.7 * act * dt), 12 * act + 1, oi=op['oi'],
                            ohlc_pc=max(0.05, op['prev']), biasq=0.3 * bull * act)
            # stocks
            for tok, s in self.stk.items():
                s['px'] *= 1 + s['beta'] * ret + R.gauss(0, 0.00012) * math.sqrt(dt) + s['beta'] * drift * dt * 0.3
                o = self.ohlc.setdefault(tok, {'open': s['px'], 'high': s['px'], 'low': s['px'], 'close': s['pc']})
                o['high'] = max(o['high'], s['px']); o['low'] = min(o['low'], s['px'])
                st.on_tick(tok, round(s['px'], 2), ts, ohlc=o)

    # ---------------------------------------------------------------- run
    def start(self, engine):
        self.setup()
        st = self.st
        # fast-forward from the open to the virtual start time so charts and signals have a history
        t = self.v0.replace(hour=9, minute=15, second=0, microsecond=0)
        st.status.update(feed='fast-forward', msg='Replaying the session up to now')
        while t < self.v0:
            self.vt = t
            self.step(t, 10)
            engine.step(t, fast=True)
            t += datetime.timedelta(seconds=10)
        self.vt = None
        engine._last_eval = 0
        st.status.update(feed='live', msg='Simulated market running (not real prices)')
        threading.Thread(target=self._run, daemon=True).start()
        engine.start()

    def _run(self):
        last = self.now()
        while True:
            time.sleep(0.5)
            n = self.now()
            try:
                self.step(n, (n - last).total_seconds())
            except Exception as e:
                print('sim error', e)
            last = n
