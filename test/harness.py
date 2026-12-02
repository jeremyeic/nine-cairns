"""Test harness: static server for the built site + a tiny mock of ntfy.sh (POST + SSE), and Playwright helpers.
Run tests with the venv that has playwright installed:  python test/run_all.py"""
import json, os, threading, time, http.server, socketserver, urllib.parse
from playwright.sync_api import sync_playwright

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
GG = open(os.path.join(os.path.dirname(__file__), 'vendor', 'ggwave.js'), 'rb').read()
TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.png': 'image/png', '.webmanifest': 'application/manifest+json', '.md': 'text/plain', '.wav': 'audio/wav'}

class Relay:
    def __init__(self):
        self.topics, self.next_id, self.alerts, self.posts, self.lock = {}, 1, [], 0, threading.Lock()
    def topic(self, t):
        with self.lock:
            return self.topics.setdefault(t, {'msgs': [], 'subs': []})
    def clear(self):           # simulate the relay's 12-hour expiry
        with self.lock:
            for t in self.topics.values(): t['msgs'] = []

RELAY = Relay()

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
    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if not u.path.startswith('/ntfy/'): return self.reply(404, 'nf')
        topic = u.path[6:].split('/')[0]; b = self.body()
        if not topic:
            try: RELAY.alerts.append(json.loads(b)); return self.reply(200, '{}')
            except Exception: return self.reply(400, 'bad json')
        T = RELAY.topic(topic)
        with RELAY.lock:
            m = {'id': 'm%d' % RELAY.next_id, 'time': int(time.time()), 'event': 'message', 'topic': topic, 'message': b}; RELAY.next_id += 1
            T['msgs'].append(m); RELAY.posts += 1; subs = list(T['subs'])
        line = ('data: ' + json.dumps(m) + '\n\n').encode()
        for s in subs:
            try: s.write(line); s.flush()
            except Exception: pass
        self.reply(200, json.dumps(m))
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        if u.path.startswith('/ntfy/'):
            parts = u.path[6:].split('/'); topic = parts[0]
            if len(parts) > 1 and parts[1] == 'sse':
                self.send_response(200); self.cors(); self.send_header('Content-Type', 'text/event-stream'); self.send_header('Cache-Control', 'no-cache'); self.end_headers()
                T = RELAY.topic(topic)
                try:
                    self.wfile.write(('data: ' + json.dumps({'id': 'o', 'event': 'open', 'topic': topic}) + '\n\n').encode())
                    with RELAY.lock:
                        for m in T['msgs']: self.wfile.write(('data: ' + json.dumps(m) + '\n\n').encode())
                        T['subs'].append(self.wfile)
                    self.wfile.flush()
                    while True:
                        time.sleep(15); self.wfile.write(b': keepalive\n\n'); self.wfile.flush()
                except Exception:
                    pass
                finally:
                    with RELAY.lock:
                        if self.wfile in T['subs']: T['subs'].remove(self.wfile)
                return
            return self.reply(404, 'nf')
        p = urllib.parse.unquote(u.path)
        f = os.path.join(ROOT, p.lstrip('/'))
        if p.endswith('/'): f = os.path.join(f, 'index.html')
        f = os.path.abspath(f)
        if not f.startswith(ROOT) or not os.path.isfile(f): return self.reply(404, 'nf', 'text/plain')
        self.reply(200, open(f, 'rb').read(), TYPES.get(os.path.splitext(f)[1], 'application/octet-stream'))

class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True; allow_reuse_address = True
    def handle_error(self, request, client_address): pass   # browsers dropping SSE streams is normal

def start_server():
    s = Srv(('127.0.0.1', 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    s.url = 'http://127.0.0.1:%d/' % s.server_address[1]
    return s

def setup_context(ctx, url):
    ctx.route('https://cdn.jsdelivr.net/**', lambda r: r.fulfill(body=GG, content_type='text/javascript', headers={'Access-Control-Allow-Origin': '*'}))
    ctx.route(lambda u: 'fonts.googleapis.com' in u or 'fonts.gstatic.com' in u, lambda r: r.fulfill(body='', content_type='text/css'))
    ctx.add_init_script("""(base => {
      const fix = u => typeof u === 'string' ? u.replace('https://ntfy.sh/', base + 'ntfy/') : u;
      const F = window.fetch; window.fetch = (u, o) => F(fix(u), o);
      const ES = window.EventSource; window.EventSource = function(u, o){ return new ES(fix(u), o); };
    })(%s)""" % json.dumps(url))

def watch_errors(page, tag, errors):
    page.on('console', lambda m: errors.append('%s console: %s' % (tag, m.text)) if m.type == 'error' else None)
    page.on('pageerror', lambda e: errors.append('%s pageerror: %s' % (tag, e)))

PHONE = dict(viewport={'width': 390, 'height': 844}, device_scale_factor=1, is_mobile=True, has_touch=True, permissions=['microphone'])

def new_phone(pw, browser, srv, tag, errors, persistent_dir=None, launch_args=None, goto=None):
    if persistent_dir:
        ctx = pw.chromium.launch_persistent_context(persistent_dir, headless=True, args=launch_args or [], **PHONE)
    else:
        ctx = browser.new_context(**PHONE)
    setup_context(ctx, srv.url)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    watch_errors(page, tag, errors)
    page.goto(goto or srv.url)
    page.wait_for_function('() => window.__NC')
    return ctx, page
