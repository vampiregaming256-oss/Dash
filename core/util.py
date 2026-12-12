"""Small shared helpers: IST clock, maths, safe numbers."""
import datetime, math

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
OPEN_MIN, CLOSE_MIN = 9 * 60 + 15, 15 * 60 + 30


def ist_now():
    return datetime.datetime.now(IST)


def mins(dt):
    """Minutes since midnight for an IST datetime."""
    return dt.hour * 60 + dt.minute


def num(x, d=0.0):
    try:
        v = float(x)
        return v if math.isfinite(v) else d
    except (TypeError, ValueError):
        return d


def clip(x, lo=-1.0, hi=1.0):
    return max(lo, min(hi, x))


def ema_series(vals, n):
    out, k, p = [], 2 / (n + 1), None
    for v in vals:
        p = v if p is None else p + k * (v - p)
        out.append(p)
    return out


def atr(candles, n=14):
    if len(candles) < 2:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        c, pc = candles[i], candles[i - 1]['c']
        trs.append(max(c['h'] - c['l'], abs(c['h'] - pc), abs(c['l'] - pc)))
    trs = trs[-n:]
    return sum(trs) / len(trs)


def resample(c1, minutes):
    """Aggregate 1-minute candles [{time,o,h,l,c,v}] into N-minute candles aligned to 09:15 IST."""
    if minutes <= 1:
        return [dict(x) for x in c1]
    out, cur, key = [], None, None
    for x in c1:
        dt = datetime.datetime.fromtimestamp(x['time'], IST)
        m = mins(dt)
        if minutes >= 375:
            k = dt.date().toordinal()
        else:
            k = (dt.date().toordinal(), (m - OPEN_MIN) // minutes)
        if k != key:
            if cur:
                out.append(cur)
            key = k
            if minutes >= 375:
                start = int(datetime.datetime.combine(dt.date(), datetime.time(9, 15), IST).timestamp())
            else:
                bm = OPEN_MIN + ((m - OPEN_MIN) // minutes) * minutes
                start = int(datetime.datetime.combine(dt.date(), datetime.time(bm // 60, bm % 60), IST).timestamp())
            cur = dict(time=start, o=x['o'], h=x['h'], l=x['l'], c=x['c'], v=x.get('v', 0))
        else:
            cur['h'] = max(cur['h'], x['h']); cur['l'] = min(cur['l'], x['l']); cur['c'] = x['c']; cur['v'] += x.get('v', 0)
    if cur:
        out.append(cur)
    return out
