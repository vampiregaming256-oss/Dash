"""NIFTY 50 options dashboard on Zerodha Kite Connect.

    python server.py            live (log in with Kite from the page)
    python server.py --sim      simulated market, no login needed
Open http://127.0.0.1:8000
"""
import argparse, datetime, json, os, socket, threading, traceback
from flask import Flask, jsonify, request, redirect, send_from_directory, Response

from core.store import Store
from core.engine import Engine
from core.feed_sim import SimFeed
from core.util import ist_now

try:
    from core.feed_kite import KiteFeed, KiteConnect
except Exception:          # pragma: no cover
    KiteFeed = KiteConnect = None

CFG_FILE, TOKEN_FILE = 'config.json', os.path.join('data', 'token.json')
cfg = json.load(open(CFG_FILE)) if os.path.exists(CFG_FILE) else {}
APP = {'engine': None, 'feed': None, 'store': None, 'msg': 'Not logged in', 'busy': False}
app = Flask(__name__, static_folder='static', static_url_path='/static')


# ---------------------------------------------------------------- session control
def _stop():
    if APP['engine']:
        APP['engine'].stop()
    if APP['feed'] and hasattr(APP['feed'], 'stop'):
        APP['feed'].stop()
    APP.update(engine=None, feed=None, store=None)


def start(feed_factory, msg):
    if APP['busy']:
        return
    APP['busy'] = True
    def run():
        try:
            _stop()
            st = Store()
            feed = feed_factory(st)
            eng = Engine(st, feed, cfg)
            APP.update(store=st, feed=feed, engine=eng, msg=msg)
            feed.start(eng)
        except Exception as e:
            traceback.print_exc()
            APP['msg'] = f'Start failed: {e}'
            _stop()
        finally:
            APP['busy'] = False
    threading.Thread(target=run, daemon=True).start()


def start_sim():
    start(lambda st: SimFeed(st), 'Simulator')


def start_live(token):
    start(lambda st: KiteFeed(st, cfg['api_key'], token), 'Kite live')


def token_valid(d):
    """Kite access tokens expire at 06:00 IST the next morning."""
    now = ist_now()
    cut = now.replace(hour=6, minute=0, second=0, microsecond=0)
    if now < cut:
        cut -= datetime.timedelta(days=1)
    return d.get('ts', 0) >= cut.timestamp()


# ---------------------------------------------------------------- pages
PAGE = ('<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><title>Setup</title>'
        '<body style="font:15px system-ui;max-width:560px;margin:30px auto;padding:0 14px;background:#0b0f17;color:#e6edf3">'
        '<style>input{width:100%;padding:10px;margin:4px 0;background:#121a26;color:#e6edf3;border:1px solid #2a3546;border-radius:6px}'
        'button,.b{display:inline-block;padding:11px 16px;border-radius:8px;border:0;background:#338ced;color:#fff;font-weight:600;text-decoration:none;cursor:pointer}a{color:#6aabf1}</style>')


@app.route('/')
def home():
    rt = request.args.get('request_token')
    if rt:
        return callback()
    return send_from_directory('static', 'dashboard.html')


@app.route('/callback')
def callback():
    rt = request.args.get('request_token')
    if not rt or request.args.get('status') not in (None, 'success'):
        return PAGE + '<h3>Login was cancelled</h3><a href="/">Back</a>'
    try:
        k = KiteConnect(api_key=cfg['api_key'])
        d = k.generate_session(rt, api_secret=cfg['api_secret'])
    except Exception as e:
        return PAGE + f'<h3>Token exchange failed</h3><p>{e}</p><a href="/login">Try again</a>'
    os.makedirs('data', exist_ok=True)
    json.dump({'access_token': d['access_token'], 'user': d.get('user_id', ''), 'ts': ist_now().timestamp()}, open(TOKEN_FILE, 'w'))
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except OSError:
        pass
    start_live(d['access_token'])
    return redirect('/')


@app.route('/login')
def login():
    if KiteConnect is None:
        return PAGE + '<h3>Install the Kite package first</h3><p><code>pip install kiteconnect</code></p>'
    if not cfg.get('api_key') or not cfg.get('api_secret'):
        return redirect('/setup')
    return redirect(KiteConnect(api_key=cfg['api_key']).login_url())


@app.route('/setup', methods=['GET', 'POST'])
def setup():
    fields = ('api_key', 'api_secret', 'telegram_token', 'telegram_chat')
    if request.method == 'POST':
        for k in fields:
            v = (request.form.get(k) or '').strip()
            if v:
                cfg[k] = v
        json.dump(cfg, open(CFG_FILE, 'w'), indent=1)
        try:
            os.chmod(CFG_FILE, 0o600)
        except OSError:
            pass
        return redirect('/login')
    st = lambda k: 'saved' if cfg.get(k) else 'not set'
    host = request.host_url.rstrip('/')
    return PAGE + f'''<h2>Kite Connect setup</h2>
<p>Create an app at <a href="https://developers.kite.trade" target=_blank>developers.kite.trade</a> and set its
<b>Redirect URL</b> to <code>{host}/callback</code>. Then paste the app's key and secret here (stored only in config.json on this computer).</p>
<form method=post>
<input name=api_key placeholder="API key ({st('api_key')})"><input name=api_secret type=password placeholder="API secret ({st('api_secret')})">
<p style="color:#9aa4b2">Optional Telegram alerts for new signals</p>
<input name=telegram_token placeholder="Telegram bot token ({st('telegram_token')})"><input name=telegram_chat placeholder="Telegram chat id ({st('telegram_chat')})">
<p><button>Save and log in</button> &nbsp; <a href="/">Back to dashboard</a></p></form>'''


# ---------------------------------------------------------------- API
@app.route('/api/snapshot')
def snapshot():
    eng = APP['engine']
    if not eng:
        return jsonify(auth=False, msg=APP['msg'], busy=APP['busy'], has_keys=bool(cfg.get('api_key') and cfg.get('api_secret')))
    try:
        d = eng.snapshot(request.args.get('expiry') or None, int(request.args.get('width', 15)))
    except Exception as e:
        traceback.print_exc()
        return jsonify(auth=True, error=str(e))
    return Response(json.dumps(dict(d, auth=True, mode=eng.feed.name), separators=(',', ':'), default=str), mimetype='application/json')


@app.route('/api/candles')
def candles():
    eng = APP['engine']
    if not eng:
        return jsonify([])
    tf = request.args.get('tf', '5')
    tf = 375 if tf == 'D' else max(1, min(375, int(tf)))
    return jsonify(eng.candles(request.args.get('src', 'fut'), tf))


@app.route('/api/trade/open', methods=['POST'])
def trade_open():
    eng = APP['engine']
    if not eng:
        return jsonify(ok=False, msg='Not running'), 400
    tr = eng.trades.manual(eng.feed.now(), int((request.json or {}).get('tok', 0)))
    return jsonify(ok=bool(tr), trade=tr, msg='' if tr else 'No live price for that contract')


@app.route('/api/trade/close', methods=['POST'])
def trade_close():
    eng = APP['engine']
    if not eng:
        return jsonify(ok=False), 400
    tr = eng.trades.close(eng.feed.now(), (request.json or {}).get('id', ''))
    return jsonify(ok=bool(tr), trade=tr)


@app.route('/api/settings', methods=['POST'])
def settings():
    eng = APP['engine']
    if not eng:
        return jsonify(ok=False), 400
    eng.update_settings(request.json or {})
    return jsonify(ok=True, settings=eng.settings)


@app.route('/api/sim', methods=['POST'])
def sim():
    start_sim()
    return jsonify(ok=True)


@app.route('/api/logout', methods=['POST'])
def logout():
    _stop(); APP['msg'] = 'Stopped'
    return jsonify(ok=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--sim', action='store_true', help='run the market simulator instead of Kite')
    ap.add_argument('--port', type=int, default=8000)
    ap.add_argument('--host', default='0.0.0.0')
    a = ap.parse_args()
    if a.sim:
        start_sim()
    else:
        try:
            d = json.load(open(TOKEN_FILE))
            if token_valid(d) and cfg.get('api_key'):
                print('Reusing today\'s Kite session'); start_live(d['access_token'])
            else:
                print('Kite token is old or missing: log in from the dashboard')
        except (OSError, ValueError):
            print('No saved Kite login: open the dashboard and press "Login with Kite"')
    try:
        ip = socket.gethostbyname(socket.gethostname())
    except OSError:
        ip = '<this-computer-ip>'
    print(f'\n  Dashboard: http://127.0.0.1:{a.port}   (same Wi-Fi: http://{ip}:{a.port})\n')
    app.run(host=a.host, port=a.port, threaded=True)
