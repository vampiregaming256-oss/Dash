"""Derived analytics: option chain with Greeks, futures, breadth, order flow, per-minute series."""
import datetime, math, time
from . import greeks
from .store import WEIGHTS
from .util import IST, num, mins, OPEN_MIN, CLOSE_MIN

NEAR = 5   # strikes either side of ATM counted as "near the money"


def years_to_expiry(expiry, now):
    d = datetime.date.fromisoformat(expiry)
    exp_dt = datetime.datetime.combine(d, datetime.time(15, 30), IST)
    return max((exp_dt - now).total_seconds() / (365 * 86400), 1e-6)


def buildup(dp, doi):
    if not doi or not dp:
        return ''
    if dp > 0 and doi > 0: return 'LB'     # long buildup
    if dp < 0 and doi > 0: return 'SB'     # short buildup
    if dp > 0 and doi < 0: return 'SC'     # short covering
    return 'LU'                            # long unwinding


def _leg(st, tok, spot, ty, cp):
    t = st.ticks.get(tok)
    if not t:
        return None
    f = st.flow.get(tok, {})
    bid = t['buy'][0] if t['buy'] else (0, 0, 0)
    ask = t['sell'][0] if t['sell'] else (0, 0, 0)
    coi = st.coi(tok)
    o = dict(tok=tok, tsym=st.meta[tok]['tsym'], ltp=t['ltp'], chg=round(t['ltp'] - t['c'], 2) if t['c'] else 0.0,
             oi=t['oi'], coi=coi, vol=t['vol'], tbq=t['tbq'], tsq=t['tsq'], bid=bid[0], bq=bid[1], ask=ask[0], aq=ask[1],
             bv=f.get('bv', 0.0), sv=f.get('sv', 0.0), bu=buildup(t['ltp'] - t['c'] if t['c'] else 0, coi))
    o['spr'] = round((ask[0] - bid[0]) / t['ltp'] * 100, 2) if bid[0] and ask[0] and t['ltp'] else None
    o.update(greeks.full(spot, st.meta[tok]['strike'], ty, t['ltp'], cp) if spot else {})
    return o


def chain(st, expiry, now, width=20):
    """Rows for ATM +- width strikes plus aggregates."""
    spot = st.spot()
    strikes = sorted(st.chain.get(expiry, {}))
    if not strikes or not spot:
        return {'rows': [], 'agg': {}}
    atm = min(strikes, key=lambda k: abs(k - spot))
    i = strikes.index(atm)
    sel = strikes[max(0, i - width): i + width + 1]
    ty = years_to_expiry(expiry, now)
    rows = []
    for K in sel:
        leg = st.chain[expiry][K]
        ce = _leg(st, leg.get('CE'), spot, ty, 'c') if leg.get('CE') else None
        pe = _leg(st, leg.get('PE'), spot, ty, 'p') if leg.get('PE') else None
        rows.append({'K': K, 'CE': ce, 'PE': pe})
    return {'rows': rows, 'agg': aggregate(rows, atm, spot), 'atm': atm, 'spot': spot, 'expiry': expiry,
            'dte': round(ty * 365, 2)}


def aggregate(rows, atm, spot):
    g = lambda r, s, k: (r[s] or {}).get(k) or 0.0
    near = [r for r in rows if abs(r['K'] - atm) <= NEAR * (rows[1]['K'] - rows[0]['K'] if len(rows) > 1 else 50)]
    s = lambda rs, side, k: sum(g(r, side, k) for r in rs)
    ce_oi, pe_oi = s(rows, 'CE', 'oi'), s(rows, 'PE', 'oi')
    a = dict(ce_oi=ce_oi, pe_oi=pe_oi, pcr=round(pe_oi / ce_oi, 3) if ce_oi else 0,
             ce_coi=s(rows, 'CE', 'coi'), pe_coi=s(rows, 'PE', 'coi'),
             ce_coi_n=s(near, 'CE', 'coi'), pe_coi_n=s(near, 'PE', 'coi'),
             ce_vol=s(rows, 'CE', 'vol'), pe_vol=s(rows, 'PE', 'vol'),
             ce_tbq=s(near, 'CE', 'tbq'), ce_tsq=s(near, 'CE', 'tsq'), pe_tbq=s(near, 'PE', 'tbq'), pe_tsq=s(near, 'PE', 'tsq'),
             ce_bv=s(rows, 'CE', 'bv'), ce_sv=s(rows, 'CE', 'sv'), pe_bv=s(rows, 'PE', 'bv'), pe_sv=s(rows, 'PE', 'sv'))
    a['pcr_coi'] = round(a['pe_coi'] / a['ce_coi'], 3) if a['ce_coi'] > 0 else None
    above = [r for r in rows if r['K'] >= spot]; below = [r for r in rows if r['K'] <= spot]
    a['res'] = max(above, key=lambda r: g(r, 'CE', 'oi'))['K'] if above else 0      # call OI wall
    a['sup'] = max(below, key=lambda r: g(r, 'PE', 'oi'))['K'] if below else 0      # put OI wall
    best, mp = None, 0                     # max pain
    for r0 in rows:
        k0 = r0['K']
        pain = sum(g(r, 'CE', 'oi') * max(0, k0 - r['K']) + g(r, 'PE', 'oi') * max(0, r['K'] - k0) for r in rows)
        if best is None or pain < best:
            best, mp = pain, k0
    a['max_pain'] = mp
    ar = next((r for r in rows if r['K'] == atm), None)
    if ar:
        ci, pi = g(ar, 'CE', 'iv'), g(ar, 'PE', 'iv')
        a['ce_iv'], a['pe_iv'] = ci, pi
        a['atm_iv'] = round((ci + pi) / 2, 2) if ci and pi else (ci or pi)
        a['straddle'] = round(g(ar, 'CE', 'ltp') + g(ar, 'PE', 'ltp'), 2)
    step = rows[1]['K'] - rows[0]['K'] if len(rows) > 1 else 50
    up = next((r for r in rows if r['K'] == atm + 2 * step), None); dn = next((r for r in rows if r['K'] == atm - 2 * step), None)
    a['skew'] = round(g(dn, 'PE', 'iv') - g(up, 'CE', 'iv'), 2) if up and dn and g(dn, 'PE', 'iv') and g(up, 'CE', 'iv') else 0
    return a


def futures(st):
    t = st.ticks.get(st.fut)
    if not t:
        return {}
    spot = st.spot(); f = st.flow.get(st.fut, {})
    lot = st.meta.get(st.fut, {}).get('lot') or st.lot
    coi = st.coi(st.fut)
    return dict(tsym=st.meta[st.fut]['tsym'], ltp=t['ltp'], chg=round(t['ltp'] - t['c'], 2) if t['c'] else 0,
                chg_pct=round(st.chg_pct(st.fut), 2), oi=t['oi'], coi=coi, vol=t['vol'], vwap=t['avg'], basis=round(t['ltp'] - spot, 2) if spot else 0,
                tbq=t['tbq'], tsq=t['tsq'], o=t['o'], h=t['h'], l=t['l'], pc=t['c'], lot=lot,
                bu=buildup(t['ltp'] - t['c'] if t['c'] else 0, coi), cvd=f.get('bv', 0) - f.get('sv', 0),
                bv=f.get('bv', 0), sv=f.get('sv', 0),
                depth={'buy': [[p, q / lot, o] for p, q, o in t['buy']], 'sell': [[p, q / lot, o] for p, q, o in t['sell']]})


def breadth(st):
    adv = dec = unch = 0; wsum = wtot = 0.0; heat = []
    for tok, sym in st.stocks.items():
        t = st.ticks.get(tok)
        if not t or not t['c'] or not t['ltp']:
            continue
        p = (t['ltp'] - t['c']) / t['c'] * 100
        w = WEIGHTS.get(sym, 1.0)
        if p > 0.0001: adv += 1
        elif p < -0.0001: dec += 1
        else: unch += 1
        wsum += w * (1 if p > 0 else -1 if p < 0 else 0); wtot += w
        heat.append({'s': sym, 'p': round(p, 2), 'w': w, 'ltp': t['ltp']})
    heat.sort(key=lambda x: -x['w'])
    return dict(adv=adv, dec=dec, unch=unch, ratio=round(adv / dec, 2) if dec else float(adv),
                wb=round(wsum / wtot * 100, 1) if wtot else 0.0, heat=heat)


def sample(st, now, ch=None):
    """Append one metrics row for the current minute (called once a minute by the engine)."""
    with st.lock:
        mm = mins(now)
        if not OPEN_MIN <= mm <= CLOSE_MIN:
            return None
        exp = st.expiries[0] if st.expiries else None
        ch = ch or (chain(st, exp, now) if exp else {'agg': {}})
        a = ch.get('agg', {}); fu = futures(st); br = breadth(st)
        row = dict(t=int(now.timestamp() // 60 * 60), spot=st.spot(), fut=fu.get('ltp', 0), fut_oi=fu.get('oi', 0),
                   fut_vol=fu.get('vol', 0), cvd=fu.get('cvd', 0), fut_bv=fu.get('bv', 0), fut_sv=fu.get('sv', 0),
                   fut_tbq=fu.get('tbq', 0), fut_tsq=fu.get('tsq', 0), vix=st.ltp(st.VIX), adv=br['adv'], dec=br['dec'], wb=br['wb'])
        for k in ('pcr', 'ce_oi', 'pe_oi', 'ce_coi', 'pe_coi', 'ce_coi_n', 'pe_coi_n', 'ce_vol', 'pe_vol', 'ce_tbq', 'ce_tsq', 'pe_tbq', 'pe_tsq',
                  'ce_bv', 'ce_sv', 'pe_bv', 'pe_sv', 'atm_iv', 'ce_iv', 'pe_iv', 'straddle', 'skew', 'max_pain'):
            row[k] = a.get(k, 0)
        if st.series and st.series[-1]['t'] == row['t']:
            row['score'] = st.series[-1].get('score')
            st.series[-1] = row
        else:
            st.series.append(row)
            del st.series[:-800]
        if br['adv'] + br['dec']:
            if st.ad_hist and st.ad_hist[-1][0] == row['t']:
                st.ad_hist[-1] = [row['t'], br['adv'], br['dec']]
            else:
                st.ad_hist.append([row['t'], br['adv'], br['dec']])
        return row


def window(series, minutes):
    """Rows covering the last N minutes (at least two rows when available)."""
    if not series:
        return []
    cut = series[-1]['t'] - minutes * 60
    w = [r for r in series if r['t'] >= cut]
    return w if len(w) >= 2 else series[-2:]
