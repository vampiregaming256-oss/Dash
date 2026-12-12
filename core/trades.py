"""Trade manager: paper trades opened from signals (or by hand) and tracked tick by tick.

Exit rules, checked every second: stop loss, target 1 (books half, moves stop to cost and starts trailing),
target 2, time stop, signal reversal and end-of-day square-off. Charges are estimated for NSE options.
"""
import json, os, threading
from .util import mins

DATA = 'data'


def charges(buy_val, sell_val, orders=2):
    """Approximate Zerodha F&O option charges (brokerage, STT, exchange, SEBI, stamp, GST)."""
    brok = 20.0 * orders
    stt = 0.001 * sell_val
    exch = 0.0003503 * (buy_val + sell_val)
    sebi = 10e-7 * (buy_val + sell_val)
    stamp = 0.00003 * buy_val
    gst = 0.18 * (brok + exch + sebi)
    return round(brok + stt + exch + sebi + stamp + gst, 2)


class TradeManager:
    def __init__(self, store, settings, data_dir=DATA):
        self.st, self.cfg, self.dir = store, settings, data_dir
        self.trades = []
        self.lock = threading.RLock()
        self.day = None
        self.equity = []          # [epoch, cumulative net P&L]

    # ------------------------------------------------------------------ persistence
    def path(self):
        return os.path.join(self.dir, f'trades-{self.day}.json')

    def load(self, day):
        self.day = day; self.trades = []; self.equity = []
        try:
            d = json.load(open(self.path()))
            self.trades, self.equity = d.get('trades', []), d.get('equity', [])
        except (OSError, ValueError):
            pass

    def save(self):
        if not self.day:
            return
        os.makedirs(self.dir, exist_ok=True)
        tmp = self.path() + '.tmp'
        with open(tmp, 'w') as fh:
            json.dump({'trades': self.trades, 'equity': self.equity}, fh)
        os.replace(tmp, self.path())

    # ------------------------------------------------------------------ open / close
    def open(self, now, side, tok, entry, sl, t1, t2, risk, source='signal', sig=None):
        m = self.st.meta.get(tok, {})
        lots = int(self.cfg.get('lots', 1)); lot = m.get('lot') or self.st.lot
        tr = dict(id=f"T{int(now.timestamp() * 1000) % 10 ** 10}", side=side, tok=tok, tsym=m.get('tsym', str(tok)), K=m.get('strike'),
                  expiry=m.get('expiry').isoformat() if m.get('expiry') else '', lots=lots, lot=lot, qty=lots * lot, open_qty=lots * lot,
                  entry=entry, sl=sl, sl0=sl, t1=t1, t2=t2, risk=risk, opened=int(now.timestamp()), status='OPEN', ltp=entry, peak=entry,
                  mfe=0.0, mae=0.0, t1_hit=False, realized=0.0, pnl=0.0, r=0.0, exit=None, closed=None, reason='', source=source,
                  score=sig.get('score') if sig else None, spot=round(self.st.spot(), 2), sig=sig.get('id') if sig else None,
                  events=[[int(now.timestamp()), f"Bought {lots * lot} {m.get('tsym', '')} @ {entry:.2f} | SL {sl:.2f} T1 {t1:.2f} T2 {t2:.2f}"]])
        with self.lock:
            self.trades.insert(0, tr); self.save()
        return tr

    def manual(self, now, tok):
        """Open a paper trade by hand on any chain contract with the default risk model (20 % stop)."""
        t = self.st.ticks.get(tok); m = self.st.meta.get(tok)
        if not t or not m or m.get('kind') != 'OPT' or not t['ltp']:
            return None
        entry = t['sell'][0][0] if t['sell'] and t['sell'][0][0] else t['ltp']
        risk = round(entry * 0.2, 2)
        return self.open(now, m['opt'], tok, entry, round(entry - risk, 2), round(entry + self.cfg['t1_r'] * risk, 2),
                         round(entry + self.cfg['t2_r'] * risk, 2), risk, source='manual')

    def _exit(self, tr, now, px, qty, why):
        tr['realized'] += (px - tr['entry']) * qty
        tr['open_qty'] -= qty
        tr['events'].append([int(now.timestamp()), f'Sold {qty} @ {px:.2f}: {why}'])
        if tr['open_qty'] <= 0:
            tr.update(status='CLOSED', exit=px, closed=int(now.timestamp()), reason=why)
            tr['charges'] = charges(tr['entry'] * tr['qty'], tr['realized'] + tr['entry'] * tr['qty'], 2 + (1 if tr['t1_hit'] and tr['qty'] >= 2 * tr['lot'] else 0))
            tr['net'] = round(tr['realized'] - tr['charges'], 2)
            tr['pnl'] = round(tr['realized'], 2)
            tr['r'] = round(tr['realized'] / (tr['risk'] * tr['qty']), 2) if tr['risk'] else 0
            last = self.equity[-1][1] if self.equity else 0.0
            self.equity.append([int(now.timestamp()), round(last + tr['net'], 2)])

    def close(self, now, tid, why='Closed by hand'):
        with self.lock:
            for tr in self.trades:
                if tr['id'] == tid and tr['status'] == 'OPEN':
                    self._exit(tr, now, self._exit_px(tr), tr['open_qty'], why); self.save(); return tr
        return None

    def _exit_px(self, tr):
        t = self.st.ticks.get(tr['tok'])
        if not t:
            return tr['ltp']
        return t['buy'][0][0] if t['buy'] and t['buy'][0][0] else t['ltp']

    # ------------------------------------------------------------------ monitoring
    def update(self, now, signal_state=None):
        sq = self.cfg['square_off'].split(':'); sq = int(sq[0]) * 60 + int(sq[1])
        changed = False
        with self.lock:
            for tr in self.trades:
                if tr['status'] != 'OPEN':
                    continue
                t = self.st.ticks.get(tr['tok'])
                if not t or not t['ltp']:
                    continue
                ltp = t['ltp']; px = self._exit_px(tr)
                tr['ltp'] = ltp; tr['peak'] = max(tr['peak'], ltp)
                move = ltp - tr['entry']
                tr['mfe'] = round(max(tr['mfe'], move), 2); tr['mae'] = round(min(tr['mae'], move), 2)
                tr['pnl'] = round(tr['realized'] + move * tr['open_qty'], 2)
                tr['r'] = round(tr['pnl'] / (tr['risk'] * tr['qty']), 2) if tr['risk'] else 0
                age = (now.timestamp() - tr['opened']) / 60
                if ltp <= tr['sl']:
                    why = 'Stop loss' if not tr['t1_hit'] else ('Trailing stop' if tr['sl'] > tr['entry'] else 'Stop at cost')
                    self._exit(tr, now, min(px, ltp), tr['open_qty'], why); changed = True; continue
                if not tr['t1_hit'] and ltp >= tr['t1']:
                    tr['t1_hit'] = True
                    half = (tr['qty'] // tr['lot'] // 2) * tr['lot']
                    if half:
                        self._exit(tr, now, px, half, 'Target 1 (half booked)')
                    tr['sl'] = max(tr['sl'], tr['entry'])
                    tr['events'].append([int(now.timestamp()), f"Target 1 hit: stop moved to cost {tr['sl']:.2f}, trailing by {tr['risk']:.2f}"])
                    changed = True
                if tr['t1_hit']:
                    nsl = round(tr['peak'] - tr['risk'], 2)
                    if nsl > tr['sl'] + 0.05:
                        tr['sl'] = nsl; changed = True
                if ltp >= tr['t2']:
                    self._exit(tr, now, px, tr['open_qty'], 'Target 2'); changed = True; continue
                if not tr['t1_hit'] and age >= self.cfg['time_stop_min']:
                    self._exit(tr, now, px, tr['open_qty'], f"Time stop ({self.cfg['time_stop_min']} min without target 1)"); changed = True; continue
                if age >= 3 and signal_state and signal_state.get(tr['side'], {}).get('reversing'):
                    self._exit(tr, now, px, tr['open_qty'], 'Signal reversed'); changed = True; continue
                if mins(now) >= sq:
                    self._exit(tr, now, px, tr['open_qty'], 'End-of-day square-off'); changed = True
            if changed:
                self.save()

    def today_stats(self):
        with self.lock:
            cl = [t for t in self.trades if t['status'] == 'CLOSED']
            op = [t for t in self.trades if t['status'] == 'OPEN']
            wins = [t for t in cl if t.get('net', 0) > 0]; losses = [t for t in cl if t.get('net', 0) <= 0]
            net = sum(t.get('net', 0) for t in cl) + sum(t['pnl'] for t in op)
            eq = [e[1] for e in self.equity]; peak = dd = 0.0
            for v in eq:
                peak = max(peak, v); dd = min(dd, v - peak)
            return dict(count=len(self.trades), open=len(op), closed=len(cl), wins=len(wins), losses=len(losses),
                        win_rate=round(len(wins) / len(cl) * 100, 1) if cl else 0.0, net=round(net, 2),
                        realized=round(sum(t.get('net', 0) for t in cl), 2), unrealized=round(sum(t['pnl'] for t in op), 2),
                        avg_win=round(sum(t['net'] for t in wins) / len(wins), 2) if wins else 0.0,
                        avg_loss=round(sum(t['net'] for t in losses) / len(losses), 2) if losses else 0.0,
                        avg_r=round(sum(t['r'] for t in cl) / len(cl), 2) if cl else 0.0, max_dd=round(dd, 2),
                        charges=round(sum(t.get('charges', 0) for t in cl), 2),
                        last_exit=max((t['closed'] for t in cl), default=0))
