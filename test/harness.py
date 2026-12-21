"""Test harness: static server for the built site + test/mock_relay.py (the game relay and ntfy alerts), and Playwright helpers.
Run tests with the venv that has playwright installed:  python test/run_all.py"""
import json, os, threading, time, http.server, socketserver, urllib.parse
from playwright.sync_api import sync_playwright

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
GG = open(os.path.join(os.path.dirname(__file__), 'vendor', 'ggwave.js'), 'rb').read()
TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.png': 'image/png', '.webmanifest': 'application/manifest+json', '.md': 'text/plain', '.wav': 'audio/wav'}

# The game relay (moves, POST + WebSocket) and ntfy.sh (turn alerts) are both stood in for by test/mock_relay.py.
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mock_relay import RELAY, serve_relay
# LIVE=https://jeremyeic.github.io/nine-cairns/ plays the published site through the real game relay (alerts stay caught)
LIVE = os.environ.get('LIVE')
# which browser: the installed Google Chrome by default, like the other games' tests (PW_CHANNEL= for Playwright's own Chromium)
CHANNEL = os.environ.get('PW_CHANNEL', 'chrome')
LAUNCH = {'channel': CHANNEL} if CHANNEL else {}

class H(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def cors(self):
        self.send_header('Access-Control-Allow-Origin', '*')
    def do_OPTIONS(self):
        self.send_response(204); self.cors(); self.send_header('Access-Control-Allow-Methods', 'POST,GET'); self.send_header('Access-Control-Allow-Headers', '*'); self.send_header('Content-Length', '0'); self.end_headers()
    def body(self):
        n = int(self.headers.get('Content-Length') or 0); return self.rfile.read(n).decode('utf-8') if n else ''
    def reply(self, code, data, ctype='application/json'):
        b = data.encode() if isinstance(data, str) else data
        self.send_response(code); self.cors(); self.send_header('Content-Type', ctype); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        p = urllib.parse.unquote(u.path)
        f = os.path.join(ROOT, p.lstrip('/'))
        if p.endswith('/'): f = os.path.join(f, 'index.html')
        f = os.path.abspath(f)
        if not f.startswith(ROOT) or not os.path.isfile(f): return self.reply(404, 'nf', 'text/plain')
        self.reply(200, open(f, 'rb').read(), TYPES.get(os.path.splitext(f)[1], 'application/octet-stream'))

class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True; allow_reuse_address = True
    def handle_error(self, request, client_address): pass   # browsers dropping SSE streams is normal

SRV_RELAY = ['']   # the mock relay's base, set by start_server

def start_server():
    s = Srv(('127.0.0.1', 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    s.url = LIVE or 'http://127.0.0.1:%d/' % s.server_address[1]
    r = serve_relay(0); s.relay = SRV_RELAY[0] = 'http://127.0.0.1:%d' % r.server_address[1]
    return s

def _fake_ntfy(route, request):
    """LIVE: turn alerts are caught here instead of reaching ntfy.sh (an https page can't reach the local mock)."""
    if request.method == 'POST':
        try: RELAY.alerts.append(json.loads(request.post_data or '{}'))
        except ValueError: pass
    route.fulfill(status=200, body='{}', headers={'Access-Control-Allow-Origin': '*', 'Content-Type': 'application/json'})

def setup_context(ctx, url):
    ctx.route('https://cdn.jsdelivr.net/**', lambda r: r.fulfill(body=GG, content_type='text/javascript', headers={'Access-Control-Allow-Origin': '*'}))
    ctx.route(lambda u: 'fonts.googleapis.com' in u or 'fonts.gstatic.com' in u, lambda r: r.fulfill(body='', content_type='text/css'))
    # window.__hide(true|false): the page acts as if hidden (phone locked, app in the background) or shown again
    hide = """window.__hide = h => { Object.defineProperty(document, 'visibilityState', {configurable:true, get:() => h ? 'hidden' : 'visible'});
      Object.defineProperty(document, 'hidden', {configurable:true, get:() => !!h}); document.dispatchEvent(new Event('visibilitychange')); };"""
    if LIVE:
        ctx.route('https://ntfy.sh/**', _fake_ntfy)
        ctx.route('https://game-relay.jeremyeichhorn.workers.dev/alert', _fake_ntfy)
        ctx.add_init_script(hide)
        return
    relay = SRV_RELAY[0]
    ctx.add_init_script("""(base => {
      window.__RELAY = base;
      // the service worker leaves the real relay alone (by its name) but would cache this one's history, so each read gets its own address
      const fix = u => typeof u === 'string' ? u.replace('https://ntfy.sh/', base + '/').replace('/json?', () => '/json?_=' + Math.random() + '&') : u;
      const F = window.fetch; window.fetch = (u, o) => F(fix(u), o);
    })(%s);""" % json.dumps(relay) + hide)

def watch_errors(page, tag, errors):
    page.on('console', lambda m: errors.append('%s console: %s' % (tag, m.text)) if m.type == 'error' else None)
    page.on('pageerror', lambda e: errors.append('%s pageerror: %s' % (tag, e)))

PHONE = dict(viewport={'width': 390, 'height': 844}, device_scale_factor=1, is_mobile=True, has_touch=True, permissions=['microphone'])

def new_phone(pw, browser, srv, tag, errors, persistent_dir=None, launch_args=None, goto=None):
    if persistent_dir:
        ctx = pw.chromium.launch_persistent_context(persistent_dir, headless=True, args=launch_args or [], **LAUNCH, **PHONE)
    else:
        ctx = browser.new_context(**PHONE)
    setup_context(ctx, srv.url)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    watch_errors(page, tag, errors)
    page.goto(goto or srv.url)
    page.wait_for_function('() => window.__NC')
    return ctx, page
