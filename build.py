#!/usr/bin/env python3
"""Build the standalone site from the single source file.
Writes the site next to this script: index.html, sw.js, manifest.webmanifest, icons, README.md.
The cache name in sw.js changes on every build so phones pick up new versions."""
import hashlib, json, os, time
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, 'src', 'cairns.src.html')
OUT = ROOT  # GitHub Pages serves the repo root

src = open(SRC, encoding='utf-8').read()
for name in ('ENGINE', 'PROTO', 'NET', 'UI'):
    assert f'/*@@{name}-BEGIN@@*/' in src and f'/*@@{name}-END@@*/' in src, f'missing {name} markers'
digest = hashlib.sha256(src.encode()).hexdigest()[:8]
version = os.environ.get('NC_VERSION') or time.strftime('%Y%m%d-%H%M') + '-' + digest
html = src.replace('@@VERSION@@', version)
open(os.path.join(OUT, 'index.html'), 'w', encoding='utf-8').write(html)

LIB = 'https://cdn.jsdelivr.net/npm/ggwave@0.4.0/ggwave.js'
sw = f"""// Nine Cairns service worker. Pages: network first (so updates arrive), everything else: cache first.
const CACHE = 'cairns-{version}';
const LIB = '{LIB}';
const CORE = ['./', 'index.html', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png', 'apple-touch-icon.png'];
self.addEventListener('install', e => {{
  e.waitUntil(caches.open(CACHE).then(async c => {{
    await c.addAll(CORE);
    try {{ const r = await fetch(LIB, {{mode: 'cors'}}); if (r.ok) await c.put(LIB, r); }} catch (_) {{}}
  }}).then(() => self.skipWaiting()));
}});
self.addEventListener('activate', e => {{
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
}});
self.addEventListener('fetch', e => {{
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.hostname.endsWith('ntfy.sh') || url.hostname.startsWith('game-relay.')) return;   // live relay and alerts: never cache
  if (req.mode === 'navigate') {{
    e.respondWith(fetch(req).then(r => {{ if (r.ok) {{ const copy = r.clone(); caches.open(CACHE).then(c => c.put('index.html', copy)); }} return r; }})
      .catch(() => caches.match('index.html', {{ignoreSearch: true}})));
    return;
  }}
  e.respondWith(caches.open(CACHE).then(async c => {{
    const hit = await c.match(req, {{ignoreSearch: url.origin === location.origin}});
    if (hit) return hit;
    try {{ const r = await fetch(req); if (r.ok || r.type === 'opaque') c.put(req, r.clone()); return r; }}
    catch (_) {{ return url.origin === location.origin ? c.match('index.html') : Response.error(); }}
  }}));
}});
"""
open(os.path.join(OUT, 'sw.js'), 'w').write(sw)

manifest = {
    "name": "Nine Cairns", "short_name": "Cairns",
    "description": "A two-player card duel of clans and formations. One phone, two phones online, or by sound.",
    "start_url": "./", "scope": "./", "display": "standalone", "orientation": "portrait",
    "background_color": "#0f1716", "theme_color": "#1b2624",
    "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]}
open(os.path.join(OUT, 'manifest.webmanifest'), 'w').write(json.dumps(manifest, indent=2) + '\n')

# Original icon: a stone cairn on a hill at dusk, with a gold pennant.
def icon(size):
    S = 1024
    im = Image.new('RGB', (S, S), (27, 38, 36))
    d = ImageDraw.Draw(im)
    for y in range(S):
        t = y / S
        d.line([(0, y), (S, y)], fill=(int(42 + 120 * t * t), int(58 + 66 * t * t), int(55 + 6 * t)))
    d.ellipse([S*0.62, S*0.12, S*0.84, S*0.34], fill=(246, 215, 126))
    d.polygon([(0, S*0.78), (S*0.3, S*0.66), (S*0.6, S*0.72), (S, S*0.62), (S, S), (0, S)], fill=(45, 58, 49))
    stones = [(0.50, 0.70, 0.30, 0.075, (91, 98, 93)), (0.49, 0.60, 0.23, 0.07, (133, 140, 135)),
              (0.52, 0.505, 0.165, 0.06, (162, 168, 163)), (0.50, 0.42, 0.105, 0.05, (195, 200, 196))]
    for cx, cy, rx, ry, col in stones:
        d.ellipse([S*(cx-rx), S*(cy-ry), S*(cx+rx), S*(cy+ry)], fill=col, outline=(60, 66, 62), width=6)
    d.line([(S*0.5, S*0.37), (S*0.5, S*0.14)], fill=(42, 35, 26), width=int(S*0.018))
    d.polygon([(S*0.51, S*0.145), (S*0.70, S*0.19), (S*0.51, S*0.235)], fill=(226, 179, 60))
    return im.resize((size, size), Image.LANCZOS)
for name, size in (('icon-512.png', 512), ('icon-192.png', 192), ('apple-touch-icon.png', 180)):
    icon(size).save(os.path.join(OUT, name), optimize=True)

readme = f"""# Nine Cairns

A two-player card duel. Nine stone cairns stand in a line between two chiefs. Send warriors from six clans
to your side of each cairn, three at a time, and build the stronger formation. Claim five cairns, or three
side by side, to win. Ten tactics cards (wild leaders, weather, tricks) bend the rules.

**Play:** https://jeremyeic.github.io/nine-cairns/

## Ways to play
- **One phone:** pass and play, with a pass-the-phone screen that hides hands between turns.
- **Two phones online:** one phone taps *Host online* and shares the 5-character code; the other taps *Join online*.
  Moves travel through the game relay, a small Cloudflare Worker (`relay/` in the Games folder). No accounts.
- **Two phones by sound:** *Host by sound* / *Join by sound*. Moves are sent as short chirps from speaker to
  microphone using [ggwave](https://github.com/ggerganov/ggwave). No internet needed. Ultrasonic by default (near-silent);
  audible modes if ultrasonic misses. When sound is on, a small ↻ button in the top bar re-chirps the last move.
- **Game check:** the Connection menu shows a 4-letter code for the current game state. Every device should match.
- **A table device:** *Use this device as the table* on a tablet or laptop shows the whole field for a game played on two
  other devices, and never a hand. On it the player to move can draw (or pass when no warrior fits); cards are played on
  the players' own devices. It works from this page too when the players use the iPhone app online.
- **Turn alerts:** Menu → Push alerts (or *Turn alerts* on the home screen). Subscribe to the shown topic in the free
  ntfy app; the other phone pushes a notification when it hands you the turn (not when you already have the game open
  in front of you). Tapping it reopens that game in your browser.
- Switch modes anytime: internet or sound on/off, one phone (the other watches live) and back, or upgrade a
  pass-and-play game to two phones. In the iPhone app a game also switches between online and nearby play.

## How sync works
Both phones build the same game from a seed derived from the game code, then replay the same short move codes.
Each move message (at most 16 characters) carries the game code, the move number and a checksum of the
resulting state, so a phone that falls out of step shows a warning and can ask for a resend. Every device reads the
moves in the relay's one order, and the first move that fits counts (the shared SYNC block), so two devices can play for
the same player.

The relay (https://game-relay.jeremyeichhorn.workers.dev) keeps a game's moves for 30 days after its last one, with no
daily limit. Turn alerts still go through ntfy.sh, which allows about 250 a day per network. If the phones ever
disagree, tap *Resend everything* in the Connection menu.

## Development
Everything lives in one file, `src/cairns.src.html`, split into marked sections
(`/*@@ENGINE-BEGIN@@*/` ... `/*@@UI-END@@*/`). `python3 build.py` writes the site files (index.html, sw.js,
manifest, icons, README) next to it. Headless tests live in `test/` (Python + Playwright).

Build: {version}
"""
open(os.path.join(OUT, 'README.md'), 'w').write(readme)
print('built', version)
