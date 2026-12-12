# NIFTY 50 Options Desk (Zerodha Kite Connect)

A live dashboard for NIFTY 50 options with a signal engine for **buying calls and puts only**, plus paper-trade
monitoring. It streams data from Zerodha Kite Connect. A built-in simulator lets you try it without a login,
for example in the evening or at weekends.

## Tabs

| Tab | What it shows |
|---|---|
| **Overview** | Candles (futures or spot, 1m to 1D) with VWAP, EMA 9/21, signal arrows and OI walls; animated signal gauge; call and put readiness; CVD, PCR, A/D and IV mini charts |
| **Option Chain** | ±8/12/20 strikes for any expiry: OI with bars, change in OI, volume, IV, delta, total bid/ask quantity, LTP, build-up tag (LB/SB/SC/LU); PCR, PCR of COI, max pain, OI support and resistance, straddle; OI, COI, volume by strike and total OI through the day. Click an LTP to open a paper trade. |
| **Greeks & IV** | Delta, gamma, theta (with daily burn %), vega, IV and spread around the money; IV smile; ATM/call/put IV vs India VIX through the day; gamma exposure by strike; straddle premium |
| **Order Flow** | Aggressor buy/sell split for futures, calls and puts; futures cumulative volume delta and per-minute delta; option net aggressive buying; total bid ÷ ask quantity for calls, puts and futures; futures depth ladder; large-trade tape |
| **Futures** | LTP, VWAP, OI and change, basis, volume, build-up; price, OI, basis and volume charts |
| **Breadth** | Advances / declines of the NIFTY 50 stocks, ratio and weighted breadth through the day, heat map sized by index weight, top gainers and losers |
| **Trade Signals** | Composite score history, the eight score components, BUY CALL and BUY PUT checklists with the suggested contract, entry, stop and targets, the signal log, and editable strategy settings |
| **Live Trades** | Paper trades with live P&L, a price track between stop and target 2, MFE/MAE, R multiple and an event log; closed trades with estimated charges; equity curve; your real Kite positions and orders (read only) |

## Setup

1. Python 3.9 or newer: `pip install -r requirements.txt`
2. Create an app at <https://developers.kite.trade> and set its **Redirect URL** to `http://127.0.0.1:8000/callback`.
3. Run `python server.py` and open <http://127.0.0.1:8000>. Press **Set up API keys**, paste the API key and secret
   (saved to `config.json` on your computer only), then **Login with Kite**.
4. Kite tokens expire every morning at 06:00. Log in again each trading day; during the day a restart reuses the saved token.

Simulator: `python server.py --sim`, or press **Try the simulator** on the login banner. Everything in the simulator is
synthetic and clearly labelled.

Start the server before 09:15 for the fullest picture: OI history, previous-day OI, index and futures candles and
breadth are backfilled from Kite's historical API, but tick-based measures (order flow, CVD, bid/ask history) start
when the server starts.

Optional Telegram alerts: add a bot token and chat id on the setup page.

## How a signal is made

Every 5 seconds eight readings are scored from −1 (bearish) to +1 (bullish) and weighted into a score from −100 to +100:

| Component | Weight | Bullish when |
|---|---|---|
| Trend (EMA 9/21 on the chosen time frame, price vs VWAP) | 18 | EMA 9 above EMA 21 and futures above VWAP |
| Futures order flow (CVD, 15 min) | 15 | aggressive buying exceeds selling |
| Futures build-up (15 min) | 10 | long build-up or short covering |
| Option OI writing near the money (now and last 30 min) | 14 | more put OI added than call OI |
| Option aggressive buying flow (15 min) | 12 | calls bought / puts sold |
| Total bid vs ask quantity (calls vs puts, futures) | 10 | call and futures bids heavier |
| NIFTY 50 advance / decline, weighted breadth | 13 | more stocks and weight advancing |
| IV momentum (call IV vs put IV) | 8 | call IV rising faster than put IV |

A **BUY CALL** (score ≥ +45) or **BUY PUT** (score ≤ −45) is issued only when all gates pass: the score holds for
3 checks in a row, trend agrees, futures or option flow agrees, breadth is not against, ATM IV is under the cap and
not spiking, time is inside the entry window (09:25–14:45), a liquid contract with delta 0.40–0.65 and spread ≤ 2 % exists,
and risk limits allow it (max trades per day, one open trade, cool-down, daily loss limit). On expiry day after 13:00 the
next expiry is used.

**Trade plan:** the stop is an adverse index move of 1 ATR translated to premium with delta and gamma (kept between 10 % and 30 %
of the premium). Target 1 = 1.5R books half and moves the stop to cost; the stop then trails by 1R below the highest price;
target 2 = 3R. Exits also happen on a 40-minute time stop without target 1, a reversal of the score, and a 15:15 square-off.
All values are editable on the Trade Signals tab.

Signals open **paper trades only**; no real order is ever placed. Charges shown are estimates.

## Files

```
server.py            Flask app: login, setup, JSON API
core/feed_kite.py    Kite Connect: instruments, KiteTicker full-mode stream, historical backfill, positions
core/feed_sim.py     market simulator
core/store.py        live state, tick normalisation, aggressor (buy/sell) classification, 1-minute candles
core/analytics.py    option chain, Greeks, max pain, OI walls, futures, breadth, per-minute series
core/greeks.py       Black-Scholes, implied volatility, Greeks
core/signals.py      signal engine
core/trades.py       paper trade manager and charges
core/engine.py       loop that ties it together; settings, signal log and trades are saved under data/
static/              dashboard (HTML, CSS, JS) with Chart.js and TradingView Lightweight Charts bundled
```

This is a decision-support tool, not investment advice. Test it on paper before trading real money.
