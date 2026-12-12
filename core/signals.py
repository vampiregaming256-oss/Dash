"""Confluence signal engine: option BUYING only (BUY CALL when bullish, BUY PUT when bearish).

Eight independent readings are scored from -1 (bearish) to +1 (bullish), weighted into a composite score
from -100 to +100, then passed through hard gates (time, trend/flow agreement, IV, risk limits, persistence)
before a signal is issued with a contract, entry, stop and targets.
"""
import math, time
from .analytics import window, years_to_expiry
from .util import clip, ema_series, atr, resample, mins

DEFAULTS = dict(
    tf=5,                 # candle time frame in minutes for trend / ATR
    entry_score=45,       # composite needed for a MODERATE signal (STRONG at strong_score)
    strong_score=65,
    confirm_evals=3,      # consecutive evaluations (5 s apart) beyond the threshold
    start='09:25', last_entry='14:45', square_off='15:15',
    iv_cap=35.0,          # never buy when ATM IV is above this
    iv_spike=1.18,        # ...or when ATM IV is 18 % above its 30-minute average
    delta_lo=0.40, delta_hi=0.65, max_spread=2.0, min_premium=15.0,
    sl_atr=1.0,           # stop = adverse underlying move of sl_atr x ATR translated with delta/gamma
    t1_r=1.5, t2_r=3.0,   # targets in multiples of the risk
    min_risk_pct=10.0, max_risk_pct=30.0,
    time_stop_min=40, reverse_score=20,
    max_trades=6, max_open=1, cooldown_min=10, daily_loss_limit=-15000.0,
    lots=1, auto_paper=True,
    w_trend=18, w_cvd=15, w_fut=10, w_oi=14, w_oflow=12, w_bidask=10, w_breadth=13, w_iv=8,
)


def _hm(s):
    h, m = s.split(':')
    return int(h) * 60 + int(m)


class SignalEngine:
    def __init__(self, store, settings):
        self.st, self.cfg = store, settings
        self.streak = {'CE': 0, 'PE': 0}
        self.rev = {'CE': 0, 'PE': 0}
        self.last = {}            # latest evaluation (served to the UI)
        self.log = []             # issued signals, newest first

    # ------------------------------------------------------------------ components
    def components(self, ch, fu, br, now):
        st, c = self.st, self.cfg
        ser = st.series
        out = []
        def add(key, name, score, detail):
            out.append(dict(key=key, name=name, score=round(clip(score), 3), w=c['w_' + key], detail=detail))

        base = st.c1['fut'] if len(st.c1['fut']) > 30 else st.c1['spot']
        cs = resample(base, c['tf'])
        a = atr(cs, 14) or (st.spot() * 0.0012)
        # 1. Trend: EMA 9/21 + price vs VWAP
        if len(cs) >= 22:
            cl = [x['c'] for x in cs]
            e9, e21 = ema_series(cl, 9)[-1], ema_series(cl, 21)[-1]
            s1 = clip((e9 - e21) / (0.5 * a)) if a else 0
            vw = fu.get('vwap') or 0
            px = fu.get('ltp') if base is st.c1['fut'] else st.spot()
            s2 = clip((px - vw) / a) if vw and a and base is st.c1['fut'] else s1
            add('trend', f'Trend {c["tf"]}m (EMA 9/21, VWAP)', 0.6 * s1 + 0.4 * s2,
                f'EMA9 {e9:.1f} vs EMA21 {e21:.1f}; price {px:.1f} vs VWAP {vw:.1f}')
        else:
            add('trend', f'Trend {c["tf"]}m (EMA 9/21, VWAP)', 0, 'Not enough candles yet')
        w15 = window(ser, 15)
        # 2. Futures cumulative volume delta
        if len(w15) >= 2:
            dc = w15[-1]['cvd'] - w15[0]['cvd']; dv = w15[-1]['fut_vol'] - w15[0]['fut_vol']
            add('cvd', 'Futures order flow (CVD 15m)', dc / dv * 2.5 if dv > 0 else 0,
                f'Aggressive buy-sell {dc / (fu.get("lot") or st.lot):+.0f} lots of {dv / (fu.get("lot") or st.lot):.0f} traded')
            # 3. Futures price / OI build-up
            dp = w15[-1]['fut'] - w15[0]['fut']; doi = w15[-1]['fut_oi'] - w15[0]['fut_oi']
            mag = clip(abs(dp) / (0.5 * a), 0, 1) if a else 0
            if doi > 0: b, lab = (1, 'Long build-up') if dp > 0 else (-1, 'Short build-up')
            elif doi < 0: b, lab = (0.6, 'Short covering') if dp > 0 else (-0.6, 'Long unwinding')
            else: b, lab = (0.5 if dp > 0 else -0.5 if dp < 0 else 0), 'Flat OI'
            add('fut', 'Futures build-up (15m)', b * mag, f'{lab}: price {dp:+.1f}, OI {doi:+,.0f}')
        else:
            add('cvd', 'Futures order flow (CVD 15m)', 0, 'Collecting data')
            add('fut', 'Futures build-up (15m)', 0, 'Collecting data')
        ag = ch.get('agg', {})
        # 4. Option writers: put vs call OI added near the money (now and last 30 min)
        pe, ce = ag.get('pe_coi_n', 0), ag.get('ce_coi_n', 0)
        s1 = (pe - ce) / (abs(pe) + abs(ce)) if abs(pe) + abs(ce) else 0
        w30 = window(ser, 30); s2 = 0
        if len(w30) >= 2:
            dpe = w30[-1]['pe_coi_n'] - w30[0]['pe_coi_n']; dce = w30[-1]['ce_coi_n'] - w30[0]['ce_coi_n']
            s2 = (dpe - dce) / (abs(dpe) + abs(dce)) if abs(dpe) + abs(dce) else 0
        add('oi', 'Option OI writing (ATM +-5)', 0.4 * s1 + 0.6 * s2,
            f'Put COI {pe / 1e5:+.1f}L vs call COI {ce / 1e5:+.1f}L; PCR {ag.get("pcr", 0):.2f}')
        # 5. Option aggressor flow
        if len(w15) >= 2:
            d = lambda k: w15[-1][k] - w15[0][k]
            cn, pn = d('ce_bv') - d('ce_sv'), d('pe_bv') - d('pe_sv'); tot = d('ce_bv') + d('ce_sv') + d('pe_bv') + d('pe_sv')
            add('oflow', 'Option buying flow (15m)', (cn - pn) / tot * 2.5 if tot > 0 else 0,
                f'Call net {cn / 1e5:+.1f}L, put net {pn / 1e5:+.1f}L contracts')
        else:
            add('oflow', 'Option buying flow (15m)', 0, 'Collecting data')
        # 6. Bid / ask quantity
        cr = ag.get('ce_tbq', 0) / ag['ce_tsq'] if ag.get('ce_tsq') else 1
        pr = ag.get('pe_tbq', 0) / ag['pe_tsq'] if ag.get('pe_tsq') else 1
        fr = fu.get('tbq', 0) / fu['tsq'] if fu.get('tsq') else 1
        lg = lambda x: math.log(x) if x > 0 else 0
        add('bidask', 'Bid / ask quantity', 0.6 * clip(lg(cr / pr) * 1.5) + 0.4 * clip(lg(fr) * 2),
            f'Call bid/ask {cr:.2f}, put {pr:.2f}, futures {fr:.2f}')
        # 7. Breadth (advance / decline, weighted)
        n = br['adv'] + br['dec']
        ad = (br['adv'] - br['dec']) / n if n else 0
        add('breadth', 'NIFTY 50 advance / decline', 0.5 * ad * 1.4 + 0.5 * br['wb'] / 100 * 1.4,
            f'{br["adv"]} adv / {br["dec"]} dec (ratio {br["ratio"]:.2f}), weighted {br["wb"]:+.0f}%')
        # 8. IV: call vs put IV momentum (demand side)
        if len(w15) >= 2 and w15[0].get('ce_iv') and w15[-1].get('ce_iv'):
            dci = w15[-1]['ce_iv'] - w15[0]['ce_iv']; dpi = w15[-1]['pe_iv'] - w15[0]['pe_iv']
            add('iv', 'IV momentum (call vs put)', (dci - dpi) / 0.6, f'Call IV {dci:+.2f}, put IV {dpi:+.2f} in 15m; skew {ag.get("skew", 0):+.2f}')
        else:
            add('iv', 'IV momentum (call vs put)', 0, 'Collecting data')
        return out, a, cs

    # ------------------------------------------------------------------ contract and risk
    def pick(self, ch, side):
        c = self.cfg; best = None
        for r in ch.get('rows', []):
            o = r.get(side)
            if not o or not o.get('delta') or o['ltp'] < c['min_premium']:
                continue
            d = abs(o['delta'])
            if not c['delta_lo'] <= d <= c['delta_hi']:
                continue
            if o['spr'] is not None and o['spr'] > c['max_spread']:
                continue
            key = (abs(d - 0.5), -o['vol'])
            if best is None or key < best[0]:
                best = (key, r['K'], o)
        return (best[1], best[2]) if best else (None, None)

    def plan(self, o, a):
        c = self.cfg
        entry = o['ask'] if o.get('ask') else o['ltp']
        x = c['sl_atr'] * a
        loss = abs(o['delta']) * x - 0.5 * (o.get('gamma') or 0) * x * x
        risk = clip(loss, entry * c['min_risk_pct'] / 100, entry * c['max_risk_pct'] / 100)
        return dict(entry=round(entry, 2), sl=round(entry - risk, 2), t1=round(entry + c['t1_r'] * risk, 2),
                    t2=round(entry + c['t2_r'] * risk, 2), risk=round(risk, 2))

    # ------------------------------------------------------------------ evaluation
    def evaluate(self, ch, fu, br, now, trades):
        c = self.cfg
        comps, a, cs = self.components(ch, fu, br, now)
        wt = sum(x['w'] for x in comps) or 1
        score = round(sum(x['score'] * x['w'] for x in comps) / wt * 100, 1)
        if self.st.series:
            self.st.series[-1]['score'] = score
        byk = {x['key']: x for x in comps}
        ag = ch.get('agg', {})
        m = mins(now)
        w30 = window(self.st.series, 30)
        ivs = [r['atm_iv'] for r in w30 if r.get('atm_iv')]
        iv_avg = sum(ivs) / len(ivs) if ivs else 0
        iv = ag.get('atm_iv') or 0
        stats = trades.today_stats()
        res = {}
        for side, z in (('CE', 1), ('PE', -1)):
            sc = score * z
            self.streak[side] = self.streak[side] + 1 if sc >= c['entry_score'] else 0
            self.rev[side] = self.rev[side] + 1 if sc <= -c['reverse_score'] else 0
            K, o = self.pick(ch, side)
            gates = [
                ('Score ' + ('>= +' if z > 0 else '<= -') + str(c['entry_score']), sc >= c['entry_score'], f'{score:+.0f}'),
                ('Held for %d checks' % c['confirm_evals'], self.streak[side] >= c['confirm_evals'], f'{self.streak[side]} in a row'),
                ('Trend agrees', byk['trend']['score'] * z > 0.1, f"{byk['trend']['score']:+.2f}"),
                ('Order flow agrees (futures or options)', max(byk['cvd']['score'] * z, byk['oflow']['score'] * z) > 0.1,
                 f"CVD {byk['cvd']['score']:+.2f}, options {byk['oflow']['score']:+.2f}"),
                ('Breadth not against', byk['breadth']['score'] * z > -0.2, f"{byk['breadth']['score']:+.2f}"),
                ('IV affordable', bool(iv) and iv <= c['iv_cap'] and (not iv_avg or iv <= iv_avg * c['iv_spike']),
                 f'ATM IV {iv:.1f} (30m avg {iv_avg:.1f}, cap {c["iv_cap"]:.0f})'),
                ('Entry window %s-%s' % (c['start'], c['last_entry']), _hm(c['start']) <= m <= _hm(c['last_entry']), now.strftime('%H:%M')),
                ('Liquid contract (delta %.2f-%.2f, spread <= %.1f%%)' % (c['delta_lo'], c['delta_hi'], c['max_spread']), o is not None,
                 f'{K} {side} @ {o["ltp"]:.1f}, delta {o["delta"]:.2f}' if o else 'none found'),
                ('Risk limits', stats['count'] < c['max_trades'] and stats['open'] < c['max_open'] and stats['net'] > c['daily_loss_limit']
                 and now.timestamp() - stats['last_exit'] >= c['cooldown_min'] * 60,
                 f"{stats['count']}/{c['max_trades']} trades, {stats['open']} open, P&L {stats['net']:+,.0f}"),
            ]
            ok = all(g[1] for g in gates)
            strength = 'STRONG' if sc >= c['strong_score'] else 'MODERATE' if sc >= c['entry_score'] else ''
            p = self.plan(o, a) if o else None
            res[side] = dict(side=side, ready=ok, strength=strength, readiness=round(sum(1 for g in gates if g[1]) / len(gates) * 100),
                             gates=[[g[0], bool(g[1]), g[2]] for g in gates], K=K, opt=o and {k: o.get(k) for k in ('tok', 'tsym', 'ltp', 'delta', 'gamma', 'theta', 'iv', 'spr', 'ask', 'bid')},
                             plan=p, reversing=self.rev[side] >= 2)
        verdict = 'BUY CALL' if res['CE']['ready'] else 'BUY PUT' if res['PE']['ready'] else 'WAIT'
        bias = 'Bullish' if score >= 20 else 'Bearish' if score <= -20 else 'Neutral'
        self.last = dict(t=int(now.timestamp()), score=score, bias=bias, verdict=verdict, comps=comps, CE=res['CE'], PE=res['PE'],
                         atr=round(a, 1), tf=c['tf'], iv=iv, iv_avg=round(iv_avg, 2))
        sig = None
        for side in ('CE', 'PE'):
            r = res[side]
            if r['ready']:
                sig = dict(id=f"S{int(now.timestamp())}{side}", t=int(now.timestamp()), time=now.strftime('%H:%M:%S'), side=side,
                           strength=r['strength'] or 'MODERATE', score=score, K=r['K'], tsym=r['opt']['tsym'], tok=r['opt']['tok'],
                           expiry=ch.get('expiry'), spot=round(self.st.spot(), 2), delta=r['opt']['delta'], iv=r['opt']['iv'],
                           reasons=[f"{x['name']}: {x['detail']}" for x in comps if x['score'] * (1 if side == 'CE' else -1) > 0.15],
                           **r['plan'])
                self.log.insert(0, sig); del self.log[300:]
                self.streak[side] = 0
                break
        return sig
