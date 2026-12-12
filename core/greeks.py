"""Black-Scholes pricing, implied volatility and Greeks for European index options."""
import math

R = 0.065  # risk-free rate used for NIFTY options
SQ2PI = math.sqrt(2 * math.pi)


def _n(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def price(S, K, t, v, cp, r=R):
    if t <= 0 or v <= 0:
        return max(0.0, S - K) if cp == 'c' else max(0.0, K - S)
    sv = v * math.sqrt(t)
    d1 = (math.log(S / K) + (r + v * v / 2) * t) / sv
    d2 = d1 - sv
    if cp == 'c':
        return S * _n(d1) - K * math.exp(-r * t) * _n(d2)
    return K * math.exp(-r * t) * _n(-d2) - S * _n(-d1)


def greeks_at(S, K, t, v, cp, r=R):
    sv = v * math.sqrt(t)
    d1 = (math.log(S / K) + (r + v * v / 2) * t) / sv
    d2 = d1 - sv
    pdf = math.exp(-d1 * d1 / 2) / SQ2PI
    disc = K * math.exp(-r * t)
    if cp == 'c':
        delta, th2 = _n(d1), -r * disc * _n(d2)
    else:
        delta, th2 = _n(d1) - 1, r * disc * _n(-d2)
    theta = (-S * pdf * v / (2 * math.sqrt(t)) + th2) / 365      # per calendar day
    return delta, pdf / (S * sv), theta, S * pdf * math.sqrt(t) / 100  # vega per 1 vol point


def implied_vol(S, K, t, prem, cp, r=R):
    if prem <= 0 or t <= 0 or S <= 0 or K <= 0:
        return None
    intrinsic = max(0.0, S - K * math.exp(-r * t)) if cp == 'c' else max(0.0, K * math.exp(-r * t) - S)
    if prem <= intrinsic + 1e-6:
        return None
    lo, hi = 0.005, 4.0
    if price(S, K, t, hi, cp, r) < prem:
        return None
    v = 0.2
    for _ in range(8):                      # Newton first, bisection fallback
        p = price(S, K, t, v, cp, r)
        vega = greeks_at(S, K, t, v, cp, r)[3] * 100
        if vega < 1e-8:
            break
        nv = v - (p - prem) / vega
        if not (lo < nv < hi):
            break
        if abs(nv - v) < 1e-5:
            return nv
        v = nv
    for _ in range(60):
        m = (lo + hi) / 2
        if price(S, K, t, m, cp, r) < prem:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


def full(S, K, t, prem, cp):
    """Return dict(iv, delta, gamma, theta, vega) or {} when IV cannot be solved."""
    v = implied_vol(S, K, t, prem, cp)
    if not v:
        return {}
    d, g, th, vg = greeks_at(S, K, t, v, cp)
    return dict(iv=round(v * 100, 2), delta=round(d, 3), gamma=round(g, 5), theta=round(th, 2), vega=round(vg, 2))
