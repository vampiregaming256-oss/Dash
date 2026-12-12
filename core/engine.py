"""Engine loop: samples metrics, evaluates signals, opens and monitors trades, builds UI snapshots."""
import datetime, json, os, threading, time, traceback
import requests
from . import analytics
from .signals import SignalEngine, DEFAULTS
from .trades import TradeManager, DATA
from .util import mins, resample, OPEN_MIN, CLOSE_MIN

SETTINGS_FILE = os.path.join(DATA, 'settings.json')


def load_settings():
    s = dict(DEFAULTS)
    try:
        s.update({k: v for k, v in json.load(open(SETTINGS_FILE)).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return s


class Engine:
    def __init__(self, store, feed, cfg):
        self.st, self.feed, self.cfg = store, feed, cfg
        self.settings = load_settings()
        self.dir = os.path.join(DATA, 'sim' if feed.name == 'SIMULATOR' else 'live')
        if feed.name == 'SIMULATOR':                  # every simulator run starts with a clean book
            import shutil
            shutil.rmtree(self.dir, ignore_errors=True)
        self.sig = SignalEngine(store, self.settings)
        self.trades = TradeManager(store, self.settings, self.dir)
        self.running = False
        self._last_eval = 0
        self._cache = {}
        self.err = ''

    # ------------------------------------------------------------------ settings
    def update_settings(self, d):
        for k, v in d.items():
            if k not in DEFAULTS:
                continue
            dv = DEFAULTS[k]
            try:
                self.settings[k] = (v in (True, 'true', '1', 1, 'on')) if isinstance(dv, bool) else type(dv)(v)
            except (TypeError, ValueError):
                pass
        os.makedirs(DATA, exist_ok=True)
        json.dump(self.settings, open(SETTINGS_FILE, 'w'), indent=1)

    # ------------------------------------------------------------------ loop
    def start(self):
        if self.running:
            return
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self.running = False

    def _loop(self):
        while self.running:
            t0 = time.time()
            try:
                self.step(self.feed.now())
            except Exception as e:                     # never let the loop die
                self.err = f'{type(e).__name__}: {e}'
                traceback.print_exc()
            time.sleep(max(0.05, 1.0 - (time.time() - t0)))

    def signal_expiry(self, now):
        ex = self.st.expiries
        if not ex:
            return None
        if ex[0] == now.date().isoformat() and mins(now) >= 13 * 60 and len(ex) > 1:
            return ex[1]                               # expiry day afternoon: trade next week's contracts
        return ex[0]

    def step(self, now, fast=False):
        day = now.date().isoformat()
        if self.trades.day != day:
            self.trades.load(day)
            self.sig.log = self._load_signals(day)
        ts = now.timestamp()
        self.trades.update(now, self.sig.last if self.sig.last else None)
        if ts - self._last_eval < (60 if fast else 5):
            return
        self._last_eval = ts
        if not OPEN_MIN <= mins(now) <= CLOSE_MIN:
            return
        exp = self.signal_expiry(now)
        if not exp:
            return
        with self.st.lock:
            ch = analytics.chain(self.st, exp, now)
            fu = analytics.futures(self.st)
            br = analytics.breadth(self.st)
            near = ch if exp == (self.st.expiries[0] if self.st.expiries else None) else None
            analytics.sample(self.st, now, near)
            if not ch['rows'] or not fu:
                return
            s = self.sig.evaluate(ch, fu, br, now, self.trades)
        if s:
            self._save_signals(day)
            self._notify(s)
            if self.settings['auto_paper']:
                self.trades.open(now, s['side'], s['tok'], s['entry'], s['sl'], s['t1'], s['t2'], s['risk'], sig=s)

    # ------------------------------------------------------------------ signal log persistence / alerts
    def _load_signals(self, day):
        try:
            return json.load(open(os.path.join(self.dir, f'signals-{day}.json')))
        except (OSError, ValueError):
            return []

    def _save_signals(self, day):
        os.makedirs(self.dir, exist_ok=True)
        json.dump(self.sig.log, open(os.path.join(self.dir, f'signals-{day}.json'), 'w'))

    def _notify(self, s):
        tk, ch = self.cfg.get('telegram_token'), self.cfg.get('telegram_chat')
        if not (tk and ch):
            return
        txt = (f"{s['time']} NIFTY BUY {'CALL' if s['side'] == 'CE' else 'PUT'} {s['tsym']} @ {s['entry']:.1f} | "
               f"{s['strength']} score {s['score']:+.0f} | SL {s['sl']:.1f} T1 {s['t1']:.1f} T2 {s['t2']:.1f}")
        threading.Thread(target=lambda: requests.post(f'https://api.telegram.org/bot{tk}/sendMessage',
                                                      json={'chat_id': ch, 'text': txt}, timeout=8), daemon=True).start()

    # ------------------------------------------------------------------ UI payloads
    def snapshot(self, expiry=None, width=15):
        now = self.feed.now()
        key = (expiry, width, int(time.time() * 2))
        if key in self._cache:
            return self._cache[key]
        st = self.st
        with st.lock:
            exps = list(st.expiries)
            exp = expiry if expiry in exps else (exps[0] if exps else None)
            if exp:
                self.feed.ensure_expiry(exp)
            ch = analytics.chain(st, exp, now, width) if exp else {'rows': [], 'agg': {}}
            fu = analytics.futures(st)
            br = analytics.breadth(st)
            vix = st.ticks.get(st.VIX, {})
            spot_t = st.ticks.get(st.SPOT, {})
            out = dict(now=int(now.timestamp()), clock=now.strftime('%d %b %H:%M:%S'), status=dict(st.status, engine_err=self.err),
                       spot=dict(ltp=spot_t.get('ltp', 0), chg=round(spot_t.get('ltp', 0) - spot_t.get('c', 0), 2) if spot_t.get('c') else 0,
                                 pct=round(st.chg_pct(st.SPOT), 2), o=spot_t.get('o', 0), h=spot_t.get('h', 0), l=spot_t.get('l', 0), pc=spot_t.get('c', 0)),
                       vix=dict(ltp=vix.get('ltp', 0), pct=round(st.chg_pct(st.VIX), 2)),
                       expiries=exps, expiry=exp, chain=ch, fut=fu, breadth=br, lot=st.lot, step=st.step,
                       series=st.series[-400:], ad=st.ad_hist[-400:], tape=list(st.tape)[:40],
                       signal=self.sig.last, signals=self.sig.log[:100], settings=self.settings,
                       trades=self.trades.trades[:200], stats=self.trades.today_stats(), equity=self.trades.equity,
                       positions=self.feed.positions())
        self._cache = {key: out}
        return out

    def candles(self, src='fut', tf=5):
        with self.st.lock:
            base = self.st.c1['fut'] if src == 'fut' and self.st.c1['fut'] else self.st.c1['spot']
            cs = resample(base, tf)
        return cs[-600:]
