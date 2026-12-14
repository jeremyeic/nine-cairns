"""Nine Cairns headless test suite. Build first (python3 build.py), then:  python test/run_all.py  [section ...]
Sections: engine local online upgrade homealerts link relay seat sound   (default: all)
LIVE=https://jeremyeic.github.io/nine-cairns/ runs them against the published site and the real game relay.
Uses test/mock_relay.py for the game relay and ntfy alerts (see harness.py) and a vendored copy of ggwave for the sound tests.
Every console error or page error in any phone counts as a failure."""
import sys, os, json, time, base64, random, tempfile, wave, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

HERE = os.path.dirname(os.path.abspath(__file__))
SHOTS = os.environ.get('SHOTS') or tempfile.mkdtemp(prefix='nc-shots-')
fails = []
def ok(c, m):
    if not c: fails.append(m); print('FAIL', m, flush=True)
    elif os.environ.get('V'): print('ok', m, flush=True)
    return c
rng = random.Random(7)

CLEAR = ['[data-act=gateok]', '.toast [data-act=toastok]', '.recap[data-act=recapok]', '.scrim [data-act=close]']
def clear(page):
    for _ in range(10):
        did = False
        for sel in CLEAR:
            if page.query_selector(sel):
                try: page.click(sel, timeout=1500); did = True; break
                except Exception: pass
        if not did: break

ST = """() => { const N = window.__NC, S = N.S, G = N.G; return S ? {phase:S.phase, turn:S.turn, v:S.v, moves:G.moves.length, hash:N.P.stateHash(S),
  mySeat:G.mySeat, oneSeat:G.oneSeat, role:G.role, warn:G.warn, over:S.phase === 'over', actor:N.E.actor(S), gid:G.gid} : null; }"""
def st(page): return page.evaluate(ST)

def click(page, sel, strip=False):
    kw = {'position': {'x': 18, 'y': 8}} if strip else {}
    try: page.click(sel, timeout=4000, **kw)
    except Exception:
        clear(page)
        try: page.click(sel, timeout=6000, **kw)
        except Exception:
            page.screenshot(path=os.path.join(SHOTS, 'clickfail.png'))
            print('CLICK FAILED', sel, page.evaluate("() => { const {S,E,ui} = window.__NC; return JSON.stringify({turn:S.turn, phase:S.phase, hand:S.hand[S.turn], actor:E.actor(S), sel:ui.sel, gsel:ui.gsel, sheet:ui.sheet && ui.sheet.k, gate:ui.gate, domHand:[...document.querySelectorAll('#hand [data-c]')].map(e => e.dataset.c)}); }"), flush=True)
            raise

def bot_move(page, undo=0.0):
    """Pick a legal move like a person might, and perform it by tapping the UI."""
    clear(page)
    info = page.evaluate("""() => { const {S, E} = window.__NC; return {L:E.legal(S), canUndo:E.canUndo(S), phase:S.phase, me:E.actor(S),
       env:Object.fromEntries([64,65].map(c => [c, true]))}; }""")
    L = info['L']
    if not L: return None
    me = info['me']
    by = lambda t: [x for x in L if x['type'] == t]
    r = rng.random()
    if undo and info['canUndo'] and r < undo: m = {'type': 'undo'}
    elif info['phase'] != 'play': m = rng.choice(L)
    else:
        war = [x for x in by('play') if x['c'] < 60]
        tac = [x for x in L if not (x['type'] == 'play' and x['c'] < 60) and x['type'] != 'pass']
        if tac and (r < 0.2 or not war): m = rng.choice(tac)
        elif war: m = rng.choice(war)
        else: m = rng.choice(L)
    t = m['type']
    hand = lambda c: click(page, '#hand [data-act=hcard][data-c="%d"]' % c)
    bcard = lambda c: click(page, '[data-act=bcard][data-c="%d"]' % c, strip=page.evaluate('c => !window.__NC.E.findCard(window.__NC.S, c).env', c))
    zone = lambda f: click(page, '.zone[data-f="%d"][data-w="%s"]' % (f, me))
    cairn = lambda f: click(page, '.cairn[data-f="%d"]' % f)
    if t == 'play':
        hand(m['c'])
        if m['c'] in (64, 65): cairn(m['f'])
        else: zone(m['f'])
    elif t == 'scout': hand(66); click(page, '.selbar [data-act=scout]')
    elif t == 'draw': click(page, '.turnbar [data-act=draw][data-d=%s]' % m['d'])
    elif t == 'ret': hand(m['c']); click(page, '.selbar [data-act=doret]')
    elif t == 'regroup':
        env = page.evaluate('c => !!window.__NC.E.findCard(window.__NC.S, c).env', m['t'])
        hand(67); bcard(m['t'])
        if m['f'] == 'z': click(page, '.selbar [data-act=regdisc]')
        elif env: cairn(m['f'])
        else: zone(m['f'])
    elif t == 'ambush': hand(68); bcard(m['t'])
    elif t == 'turncoat': hand(69); bcard(m['t']); zone(m['f'])
    elif t == 'pass': click(page, '.turnbar [data-act=pass]')
    elif t == 'undo':
        v0 = page.evaluate('() => window.__NC.S.v')
        for _ in range(2):
            click(page, '.turnbar [data-act=undo]'); click(page, '[data-act=doundo]')
            try: page.wait_for_function('v => window.__NC.S.v > v', arg=v0, timeout=3000); break
            except Exception: clear(page)
    return m

def wait_same(a, b, label, ms=8000):
    t0 = time.time(); x = y = None
    while time.time() - t0 < ms / 1000:
        x, y = st(a), st(b)
        if x and y and x['moves'] == y['moves'] and x['hash'] == y['hash']: return True
        time.sleep(0.08)
    ok(False, label + ' phones in sync: %s vs %s' % (x, y)); return False

def prefs(page): return page.evaluate("() => JSON.parse(localStorage.getItem('cairns.prefs'))")

def host_join(A, B, an='Ann', bn='Bob'):
    clear(A); clear(B)
    A.fill('#myname', an); A.click('[data-act=hostnet]'); clear(A)
    gid = A.evaluate('() => window.__NC.G.gid')
    B.fill('#myname', bn); B.click('[data-act=joinnet]'); B.fill('#jcode', gid); B.click('[data-act=joingo]')
    B.wait_for_function('() => window.__NC.G && window.__NC.G.mySeat', timeout=8000)
    A.wait_for_function('() => window.__NC.G.joined', timeout=8000)
    clear(A); clear(B)
    return gid

def turn_page(A, B):
    wait_same(A, B, 'before choosing whose turn')
    s = st(A); return A if s['actor'] == s['mySeat'] else B

def alerts_on(page):
    clear(page); page.click('[data-act=menu]'); page.click('.sheet [data-act=alerts]'); page.click('[data-act=talerts]')

# ------------------------------------------------------------------------------------------
def t_engine(pw, browser, srv, errors):
    ctx, page = new_phone(pw, browser, srv, 'engine', errors)
    src = open(os.path.join(HERE, 'engine_test.js')).read()
    res = page.evaluate('() => { const E = window.__NC.E, P = window.__NC.P;\n' + src + '\n}')
    print(res['text'], flush=True)
    ok(res['fails'] == 0, 'engine/protocol tests (%d failures)' % res['fails'])
    ctx.close()

def t_local(pw, browser, srv, errors):
    ctx, page = new_phone(pw, browser, srv, 'local', errors)
    clear(page)
    for game in range(2):
        page.click('[data-act=local]'); clear(page)
        n = 0
        while n < 500:
            s = st(page)
            if s['over']: break
            m = bot_move(page, undo=0.04)
            if not m: break
            n += 1
            s2 = st(page)
            if not ok(s2['v'] > s['v'], 'local game %d: move %d (%s) applied' % (game, n, m)):
                page.screenshot(path=os.path.join(SHOTS, 'stuck-%d.png' % game)); break
        s = st(page)
        ok(s['over'], 'local game %d reached the end in %d moves' % (game, n))
        page.wait_for_timeout(600)
        win = page.evaluate("""() => { const {S, E} = window.__NC, w = S.winner, held = x => S.flags.filter(F => F.claimed === x).length;
          let run = 0, best = 0; S.flags.forEach(F => { run = F.claimed === w.who ? run + 1 : 0; best = Math.max(best, run); });
          return {who:w.who, how:w.how, held:w.who === 'tie' ? 0 : held(w.who), other:w.who === 'tie' ? 0 : held(E.opp(w.who)), run:best, shown:(document.querySelector('.banner h2') || {}).textContent || ''}; }""")
        real = (win['how'] == 'five' and win['held'] >= 5) or (win['how'] == 'three' and win['run'] >= 3) or (win['how'] == 'stuck' and (win['who'] == 'tie' or win['held'] > win['other']))
        ok(real, 'winner condition real %s' % win)
        ok('wins!' in win['shown'] or 'draw' in win['shown'], 'final screen shows the winner: ' + win['shown'])
        if game == 0: page.screenshot(path=os.path.join(SHOTS, 'ui-over.png'))
        page.click('[data-act=closeover]')
        page.click('[data-act=menu]'); page.click('[data-act=home]')
    ok(len(page.query_selector_all('.grow')) >= 2, 'home lists saved games')
    page.screenshot(path=os.path.join(SHOTS, 'ui-home.png'))
    ctx.close()

def t_online(pw, browser, srv, errors):
    RELAY.alerts.clear()
    cA, A = new_phone(pw, browser, srv, 'A', errors); cB, B = new_phone(pw, browser, srv, 'B', errors)
    gid = host_join(A, B)
    ok(A.evaluate('() => window.__NC.S.names.B') == 'Bob', 'host sees guest name')
    ok(B.evaluate('() => window.__NC.S.names.A') == 'Ann', 'guest sees host name')
    alerts_on(B)
    bkey = prefs(B)['alertKey']
    A.wait_for_function('() => window.__NC.G.alert && window.__NC.G.alert.B', timeout=8000)
    ok(A.evaluate('() => window.__NC.G.alert.B') == bkey, 'host learned the guest alert topic')
    B.click('[data-act=testalert]'); B.wait_for_timeout(800)
    ok(any(x.get('topic') == 'nca-' + bkey and 'test' in x.get('title', '') for x in RELAY.alerts), 'test alert published to own topic')
    clear(B)
    # B has the game open in front of it: A skips the push when the turn passes to B
    A.wait_for_function('() => window.__NC.NET.here("B")', timeout=20000)
    n0 = len(RELAY.alerts); n = 0
    while n < 8:
        p = turn_page(A, B); m = bot_move(p)
        if not m: break
        n += 1; wait_same(A, B, 'online move %d %s' % (n, m['type']))
    A.wait_for_timeout(800)
    ok(not [x for x in RELAY.alerts[n0:] if 'Your turn' in x.get('title', '')], 'no turn alerts while the guest is looking at the game')
    # B puts the phone away (page hidden): the pushes go again
    B.evaluate('() => window.__hide(true)')
    A.wait_for_function('() => !window.__NC.NET.here("B")', timeout=10000)
    n = 0
    while n < 30:
        p = turn_page(A, B); m = bot_move(p)
        if not m: break
        n += 1; wait_same(A, B, 'online move %d %s' % (n, m['type']))
    turn_alerts = [x for x in RELAY.alerts if x.get('topic') == 'nca-' + bkey and 'Your turn' in x.get('title', '')]
    ok(len(turn_alerts) >= 3 and all('check ' in x['message'] and x.get('click') for x in turn_alerts), 'turn alerts sent to the guest: %d' % len(turn_alerts))
    ok(not any(x.get('topic') != 'nca-' + bkey for x in RELAY.alerts), 'no alerts to the host (alerts off there)')
    # internet off on B: A's moves do not arrive; back on: B catches up
    for _ in range(4):
        if turn_page(A, B) is A: break
        bot_move(B)
    wait_same(A, B, 'before internet off')
    clear(B); B.click('.syncw .sync, [data-act=link]'); B.click('[data-act=tnet]'); clear(B)
    ok(B.evaluate('() => !window.__NC.G.net.internet'), 'guest turned internet off')
    before = st(B)['moves']
    while st(A)['actor'] == st(A)['mySeat'] and st(A)['moves'] < before + 4:
        bot_move(A)
    A.wait_for_timeout(800)
    ok(st(B)['moves'] == before, 'with internet off the guest did not receive moves')
    B.click('.syncw .sync, [data-act=link]'); B.click('[data-act=tnet]'); clear(B)
    wait_same(A, B, 'guest caught up after turning internet back on')
    # take-back by the player who just moved, then by the other player
    for who in ('mover', 'other'):
        p = turn_page(A, B)
        while True:      # finish so the turn passes to the other player (draws included)
            m = bot_move(p)
            if not m or turn_page(A, B) is not p: break
        wait_same(A, B, 'before undo')
        before = st(A)
        q = p if who == 'mover' else (B if p is A else A)
        clear(q)
        if ok(q.query_selector('.turnbar [data-act=undo]') is not None, 'undo button visible for ' + who):
            q.click('.turnbar [data-act=undo]'); q.click('[data-act=doundo]')
        wait_same(A, B, 'after undo by ' + who)
        after = st(A); ok(after['v'] > before['v'] and after['moves'] == before['moves'] + 1, 'undo synced (%s)' % who)
    # one phone: A plays both sides; B watches read-only
    clear(A); A.click('[data-act=menu]'); A.click('[data-act=onephone]')
    B.wait_for_function('() => window.__NC.G.oneSeat', timeout=8000)
    ok('Watching' in (B.text_content('.turnbar .msg') or ''), 'other phone shows watching live')
    ok(B.query_selector('#hand [data-act=hcard]') is None or B.evaluate("() => !document.querySelector('.zone.can')"), 'watcher cannot act')
    for _ in range(8):
        if not bot_move(A): break
    wait_same(A, B, 'watching phone caught up')
    clear(A); A.click('[data-act=menu]'); A.click('[data-act=twophones]')
    B.wait_for_function('() => !window.__NC.G.oneSeat', timeout=8000)
    wait_same(A, B, 'back to two phones')
    n = 0; last = None
    while n < 500:
        if st(A)['over']: break
        last = turn_page(A, B); m = bot_move(last)
        if not m: break
        n += 1; wait_same(A, B, 'online late move %d' % n)
    ok(st(A)['over'] and st(B)['over'], 'online game finished on both phones')
    ha, hb = st(A), st(B)
    ok(ha['hash'] == hb['hash'] and not ha['warn'] and not hb['warn'], 'game check codes match, no warnings')
    end_alerts = [x for x in RELAY.alerts if x.get('topic') == 'nca-' + bkey and 'Nine Cairns' in x.get('title', '') and 'Your turn' not in x.get('title', '') and 'test' not in x.get('title', '')]
    ok((len(end_alerts) >= 1) == (last is A), 'game-end alert sent only by the phone that ended the game (%d, ended by %s)' % (len(end_alerts), 'A' if last is A else 'B'))
    # mismatch warning: B gets a conflicting copy of move 1
    clear(B)
    if B.query_selector('[data-act=closeover]'): B.click('[data-act=closeover]')
    B.evaluate("() => { const G = window.__NC.G; const alt = G.moves[0] === 'n' ? 'dt' : 'n'; window.__NC.onText('M' + G.gid + '00' + alt + '0', 'internet'); }")
    B.wait_for_timeout(300)
    ok(B.query_selector('.bar2.bad [data-act=resend]') is not None, 'out-of-step warning with Resend shown')
    posts = RELAY.posts; B.click('.bar2.bad [data-act=resend]'); B.wait_for_timeout(600)
    if not LIVE: ok(RELAY.posts > posts, 'Resend republished the moves')
    B.evaluate('() => { window.__NC.G.warn = null; }')
    # rematch: B gets an invite
    clear(A)
    if A.query_selector('[data-act=closeover]'): A.click('[data-act=closeover]')
    A.click('[data-act=menu]'); A.click('[data-act=askrematch]'); A.click('[data-act=confirmok]')
    B.wait_for_selector('[data-act=invjoin]', timeout=8000); B.click('[data-act=invjoin]')
    B.wait_for_function('g => window.__NC.G.gid !== g && window.__NC.G.mySeat', arg=gid, timeout=8000)
    A.wait_for_function('() => window.__NC.G.joined', timeout=8000)
    ok(A.evaluate('() => window.__NC.G.gid') == B.evaluate('() => window.__NC.G.gid'), 'rematch joined')
    cA.close(); cB.close()

def t_upgrade(pw, browser, srv, errors):
    d = tempfile.mkdtemp(prefix='nc-')
    cC, C = new_phone(pw, browser, srv, 'C', errors, persistent_dir=d)
    clear(C); C.click('[data-act=local]'); clear(C)
    for _ in range(12): bot_move(C)
    clear(C); before = st(C); cC.close()
    cC2, C2 = new_phone(pw, browser, srv, 'C2', errors, persistent_dir=d)
    after = st(C2)
    ok(after and after['hash'] == before['hash'] and after['moves'] == before['moves'], 'saved game reopened identically after restart')
    clear(C2); C2.click('[data-act=menu]'); C2.click('[data-act=upgrade]'); C2.click('[data-act=upseat][data-s=B]'); C2.click('[data-act=upgo]')
    gid = C2.evaluate('() => window.__NC.G.gid')
    cD, D = new_phone(pw, browser, srv, 'D', errors); clear(D)
    D.click('[data-act=joinnet]'); D.fill('#jcode', gid); D.click('[data-act=joingo]')
    # the game already has moves, so the second phone asks which player it is; the guest seat is still open
    D.wait_for_selector('[data-act=seatpick]', timeout=20000)
    labels = D.locator('[data-act=seatpick]').all_inner_texts()
    ok(any('Join as' in l for l in labels), 'upgrade: the second phone offers the open seat under its own name %s' % labels)
    D.click('[data-act=seatpick][data-s=A]')
    D.wait_for_function('() => window.__NC.G && window.__NC.G.mySeat', timeout=8000)
    wait_same(C2, D, 'upgraded game caught up')
    ok(st(D)['mySeat'] == 'A' and st(C2)['mySeat'] == 'B', 'seats after upgrade')
    for k in range(10):
        p = C2 if st(C2)['actor'] == 'B' else D
        bot_move(p); wait_same(C2, D, 'upgraded move %d' % k)
    cC2.close(); cD.close()

def t_homealerts(pw, browser, srv, errors):
    d = tempfile.mkdtemp(prefix='nca-')
    cH, H = new_phone(pw, browser, srv, 'H', errors, persistent_dir=d); clear(H)
    ok('off' in H.text_content('#homealerts'), 'home shows turn alerts off')
    H.click('#homealerts'); H.click('[data-act=talerts]'); clear(H)
    ok(' on' in H.text_content('#homealerts'), 'home shows turn alerts on after toggling')
    key = prefs(H)['alertKey']; cH.close()
    cH2, H2 = new_phone(pw, browser, srv, 'H2', errors, persistent_dir=d); clear(H2)
    ok(' on' in H2.text_content('#homealerts'), 'alerts setting survives a restart')
    ok(prefs(H2)['alertKey'] == key, 'same topic after restart')
    H2.click('[data-act=hostnet]'); clear(H2)
    gid = H2.evaluate('() => window.__NC.G.gid')
    cJ, J = new_phone(pw, browser, srv, 'J', errors); clear(J)
    J.click('[data-act=joinnet]'); J.fill('#jcode', gid); J.click('[data-act=joingo]')
    try: J.wait_for_function('() => window.__NC.G && window.__NC.G.alert && window.__NC.G.alert.A', timeout=8000)
    except Exception: pass
    ok(J.evaluate('() => (window.__NC.G.alert || {}).A') == key, 'a brand-new game learns the host alert topic')
    cH2.close(); cJ.close()

def t_link(pw, browser, srv, errors):
    RELAY.alerts.clear()
    dD = tempfile.mkdtemp(prefix='ncd-')
    cC, C = new_phone(pw, browser, srv, 'C5', errors)
    cD, D = new_phone(pw, browser, srv, 'D5', errors, persistent_dir=dD)
    gid = host_join(C, D, 'Cat', 'Dan')
    alerts_on(D); clear(D)
    C.wait_for_function('() => window.__NC.G.alert && window.__NC.G.alert.B', timeout=8000)
    D.evaluate('() => window.__hide(true)')       # D is put away, so C's moves push alerts to it
    C.wait_for_function('() => !window.__NC.NET.here("B")', timeout=10000)
    for k in range(10):
        bot_move(turn_page(C, D)); wait_same(C, D, 'link setup move %d' % k)
    while turn_page(C, D) is D: bot_move(D)       # make sure the last alert is the newest state
    while turn_page(C, D) is C: bot_move(C)
    wait_same(C, D, 'link setup done')
    dkey = prefs(D)['alertKey']
    al = [x for x in RELAY.alerts if x.get('topic') == 'nca-' + dkey and 'Your turn' in x.get('title', '')][-1]
    cl = al.get('click', '')
    ok('g=' + gid in cl and 's=B' in cl and 'h=A' in cl and 'a=Cat' in cl and 'b=Dan' in cl, 'alert link carries code, seat, host and names: ' + cl)
    ok(st(C)['hash'] in al['message'], 'alert carries the game check code')
    # open the link in a separate browser profile, like tapping the notification
    browser2 = pw.chromium.launch(**LAUNCH)
    E = browser2.new_context(**PHONE); setup_context(E, srv.url)
    Ep = E.new_page(); watch_errors(Ep, 'E5', errors)
    Ep.goto(cl.replace('https://jeremyeic.github.io/nine-cairns/', srv.url))
    Ep.wait_for_function('() => window.__NC && window.__NC.G')
    wait_same(C, Ep, 'link copy caught up')
    info = Ep.evaluate("() => ({seat:window.__NC.G.mySeat, role:window.__NC.G.role, names:window.__NC.S.names, url:location.search, recap:!!document.querySelector('.recap'), splash:!!document.querySelector('.splash,.confetti')})")
    ok(info['seat'] == 'B' and info['role'] == 'join' and info['names'] == {'A': 'Cat', 'B': 'Dan'} and info['url'] == '', 'link copy rebuilt the game for the right seat: %s' % info)
    ok(not info['recap'] and not info['splash'], 'catch-up was quiet (no recap or splash)')
    Ep.screenshot(path=os.path.join(SHOTS, 'ui-linkcopy.png'))
    cD.close()
    for k in range(6):
        p = C if st(C)['actor'] == 'A' else Ep
        bot_move(p); wait_same(C, Ep, 'link copy move %d' % k)
    cD, D = new_phone(pw, browser, srv, 'D5b', errors, persistent_dir=dD)
    wait_same(C, D, 'Home Screen copy caught up on reopening')
    cD.close(); RELAY.clear()
    F = browser2.new_context(**PHONE); setup_context(F, srv.url)
    Fp = F.new_page(); watch_errors(Fp, 'F5', errors)
    Fp.goto(cl.replace('https://jeremyeic.github.io/nine-cairns/', srv.url))
    Fp.wait_for_function('() => window.__NC && window.__NC.G')
    wait_same(C, Fp, 'fresh browser recovered moves after relay expiry (R catch-up)', 12000)
    browser2.close(); cC.close()

# ------------------------------------------------------------------------------------------
# Sound: real ggwave chirps rendered to WAV in a browser, then fed to headless Chrome as its microphone.
def make_wavs(pw, srv, jobs):
    b = pw.chromium.launch(**LAUNCH); ctx = b.new_context(); setup_context(ctx, srv.url); page = ctx.new_page()
    page.goto(srv.url); page.wait_for_function('() => typeof ggwave_factory === "function"')
    for texts, path in jobs:
        data = page.evaluate("""async texts => { const gg = await ggwave_factory(); const p = gg.getDefaultParameters(); p.sampleRateInp = 48000; p.sampleRateOut = 48000;
            const inst = gg.init(p); const parts = [new Float32Array(24000)];
            for (const t of texts){ const w = gg.encode(inst, t, gg.ProtocolId.GGWAVE_PROTOCOL_ULTRASOUND_FAST, 50); parts.push(new Float32Array(w.buffer.slice(w.byteOffset, w.byteOffset + w.byteLength))); parts.push(new Float32Array(36000)); }
            const n = parts.reduce((s, x) => s + x.length, 0), out = new Int16Array(n); let o = 0;
            for (const x of parts) for (let i = 0; i < x.length; i++) out[o++] = Math.round(Math.max(-1, Math.min(1, x[i])) * 32767);
            let s = ''; const u8 = new Uint8Array(out.buffer); for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000)); return btoa(s); }""", texts)
        w = wave.open(path, 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(48000); w.writeframes(base64.b64decode(data)); w.close()
    b.close()

def snd_args(f): return ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--use-file-for-fake-audio-capture=' + f, '--autoplay-policy=no-user-gesture-required']

def simple_play(page):
    clear(page)
    m = page.evaluate("() => { const {S, E} = window.__NC; return E.legal(S).find(x => x.type === 'play' && x.c < 60); }")
    page.click('#hand [data-act=hcard][data-c="%d"]' % m['c']); page.click('.zone[data-f="%d"][data-w="%s"]' % (m['f'], st(page)['actor']))
    page.wait_for_timeout(300); clear(page)
    while st(page)['phase'] == 'draw': page.click('.turnbar [data-act=draw][data-d=t]'); page.wait_for_timeout(300)

def t_sound(pw, browser, srv, errors):
    tmp = tempfile.mkdtemp(prefix='ncs-'); silence = os.path.join(tmp, 'silence.wav')
    make_wavs(pw, srv, [([], silence)])
    dA, dB = os.path.join(tmp, 'A'), os.path.join(tmp, 'B')
    cA, A = new_phone(pw, None, srv, 'sA', errors, persistent_dir=dA, launch_args=snd_args(silence))
    clear(A); A.fill('#myname', 'Ann'); A.click('[data-act=hostsnd]')
    try: A.wait_for_function('() => window.__NC.G && window.__NC.SND.started', timeout=25000)
    except Exception:
        A.screenshot(path=os.path.join(SHOTS, 'sndfail.png')); print('SND', A.evaluate('() => [!!window.__NC.G, window.__NC.SND.started, window.__NC.SND.status && window.__NC.SND.status(), typeof ggwave_factory]')); raise
    clear(A); simple_play(A)
    A.wait_for_function("() => (window.__sndLog || []).some(t => /(^|\\n)M/.test(t)) && !window.__NC.SND.sending", timeout=30000)
    logA = A.evaluate('() => window.__sndLog.slice()')
    ok(any(t.startswith('N') for t in logA) and any(t.startswith('M') or '\nM' in t for t in logA), 'host chirped invite and move: %s' % logA)
    ok(A.query_selector('.syncw .qrs') is not None, 'quick resend button in the top bar')
    sa = st(A); cA.close()
    wB = os.path.join(tmp, 'toB.wav'); make_wavs(pw, srv, [(logA, wB)])
    cB, B = new_phone(pw, None, srv, 'sB', errors, persistent_dir=dB, launch_args=snd_args(wB))
    clear(B); B.fill('#myname', 'Bob'); B.click('[data-act=joinsnd]')
    try: B.wait_for_function('m => window.__NC.G && window.__NC.G.mySeat && window.__NC.G.moves.length >= m', arg=sa['moves'], timeout=40000)
    except Exception: pass
    sb = st(B)
    ok(sb and sb['mySeat'] == 'B' and sb['hash'] == sa['hash'] and sb['moves'] == sa['moves'], 'joiner heard the invite and the moves by sound: %s vs %s' % (sb, sa))
    clear(B); B.evaluate('() => { window.__sndLog = []; }')
    simple_play(B)
    B.wait_for_function("() => (window.__sndLog || []).some(t => /(^|\\n)M/.test(t)) && !window.__NC.SND.sending", timeout=30000)
    logB = B.evaluate('() => window.__sndLog.slice()')
    ok('J' in '\n'.join(logB), 'guest chirped its join with the first move')
    sb2 = st(B); B.screenshot(path=os.path.join(SHOTS, 'ui-sound.png')); cB.close()
    wA = os.path.join(tmp, 'toA.wav'); make_wavs(pw, srv, [(logB, wA)])
    cA, A = new_phone(pw, None, srv, 'sA2', errors, persistent_dir=dA, launch_args=snd_args(wA))
    clear(A)
    ok(A.query_selector('[data-act=soundon]') is not None, 'reopened game offers to turn sound back on')
    A.click('.bar2 [data-act=soundon]')
    try: A.wait_for_function('m => window.__NC.G.moves.length >= m', arg=sb2['moves'], timeout=40000)
    except Exception: pass
    sa2 = st(A)
    ok(sa2['hash'] == sb2['hash'] and sa2['moves'] == sb2['moves'], 'host heard the guest moves by sound after reopening: %s vs %s' % (sa2, sb2))
    ok(A.evaluate('() => window.__NC.G.names.B') == 'Bob', 'host learned guest name by sound')
    clear(A); A.click('.syncw .sync'); ok(A.text_content('#shash') == sa2['hash'], 'game check code in connection sheet')
    A.screenshot(path=os.path.join(SHOTS, 'ui-link.png'))
    cA.close()

def t_relay(pw, browser, srv, errors):
    """The game relay: a dropped connection comes back by itself and fetches only what it missed; a relay that has
    forgotten the game (as on the switch from ntfy.sh, or after 30 quiet days) is refilled by the phone that reopens."""
    cA, A = new_phone(pw, browser, srv, 'A6', errors); cB, B = new_phone(pw, browser, srv, 'B6', errors)
    gid = host_join(A, B, 'Ana', 'Ben')
    for k in range(6):
        bot_move(turn_page(A, B)); wait_same(A, B, 'relay move %d' % k)
    topic = A.evaluate('() => window.__NC.NET.topicOf(window.__NC.G.gid)')
    ok(topic.startswith('cairns-' + gid + '-'), 'moves go to the game topic ' + topic)
    ok(len(RELAY.sockets(topic)) == 2, 'both phones hold a socket: %d' % len(RELAY.sockets(topic)))
    RELAY.drop(topic)
    A.wait_for_function('() => window.__NC.NET.status === "online"', timeout=15000)
    B.wait_for_function('() => window.__NC.NET.status === "online"', timeout=15000)
    ok(len(RELAY.sockets(topic)) == 2, 'both reconnect after a dropped connection')
    for k in range(6):
        bot_move(turn_page(A, B)); wait_same(A, B, 'relay move after reconnect %d' % k)
    # the relay forgets the game; B closes and reopens it: A answers B's catch-up request
    RELAY.clear(); n = st(A)['moves']
    B.reload(); B.wait_for_function('() => window.__NC && window.__NC.G && window.__NC.NET.status === "online"', timeout=15000); clear(B)
    wait_same(A, B, 'reload after the relay forgot the game')
    for k in range(4):
        bot_move(turn_page(A, B)); wait_same(A, B, 'relay move after reload %d' % k)
    ok(st(A)['moves'] > n, 'play continues after the relay forgot the game')
    cA.close(); cB.close()

def t_seat(pw, browser, srv, errors):
    """A phone that enters the code of a game already under way asks which player it is and takes over that side
    (no new name, no new guest); a fresh invite still joins without asking; it also works after the relay forgot the game."""
    cA, A = new_phone(pw, browser, srv, 'A7', errors); cB, B = new_phone(pw, browser, srv, 'B7', errors)
    gid = host_join(A, B, 'Ana', 'Ben')
    ok(st(B)['mySeat'] == 'B' and not B.query_selector('[data-act=seatpick]'), 'seat: a fresh invite joins as the guest without asking')
    for k in range(5):
        bot_move(turn_page(A, B)); wait_same(A, B, 'seat move %d' % k)
    names = lambda p: p.evaluate('() => window.__NC.G.names')
    def join_code(p, name):
        clear(p); p.fill('#myname', name); p.click('[data-act=joinnet]'); p.fill('#jcode', gid); p.click('[data-act=joingo]')
        p.wait_for_selector('[data-act=seatpick]', timeout=20000)
        return p.locator('[data-act=seatpick]').all_inner_texts()
    # a new phone with another name takes over Ana's side
    cC, C = new_phone(pw, browser, srv, 'C7', errors); labels = join_code(C, 'Cyd')
    ok(any('Ana' in l for l in labels) and any('Ben' in l for l in labels), 'seat: the picker names both players %s' % labels)
    C.wait_for_timeout(1000); C.screenshot(path=os.path.join(SHOTS, 'seat-picker.png'))
    C.click('[data-act=seatpick][data-s=A]')
    C.wait_for_function('() => window.__NC.G.mySeat === "A"', timeout=10000)
    wait_same(A, C, 'seat: new phone caught up')
    ok(st(C)['role'] == 'host', 'seat: the new phone holds the host seat')
    ok(names(A) == names(B) == names(C) == {'A': 'Ana', 'B': 'Ben'}, 'seat: names unchanged on every phone %s %s %s' % (names(A), names(B), names(C)))
    cA.close(); clear(C)          # the old phone is gone: play on with the new one
    for k in range(4):
        bot_move(turn_page(C, B)); wait_same(C, B, 'seat: new phone and guest, move %d' % k)
    if not LIVE:
        # the relay forgets the game; one more phone takes over Ben's side while the others are open
        RELAY.clear()
        cD, D = new_phone(pw, browser, srv, 'D7', errors); labels = join_code(D, 'Dee')
        ok(any('Ana' in l for l in labels) and any('Ben' in l for l in labels), 'seat: after the relay forgot, the picker still names both players %s' % labels)
        D.click('[data-act=seatpick][data-s=B]')
        D.wait_for_function('() => window.__NC.G.mySeat === "B"', timeout=10000)
        wait_same(C, D, 'seat: replacement phone caught up after the relay forgot')
        cB.close(); clear(D)
        for k in range(4):
            bot_move(turn_page(C, D)); wait_same(C, D, 'seat: two replacement phones, move %d' % k)
        ok(names(C) == names(D) == {'A': 'Ana', 'B': 'Ben'}, 'seat: names still unchanged %s %s' % (names(C), names(D)))
        cD.close()
    else: cB.close()
    cC.close()

SECTIONS = [('engine', t_engine), ('local', t_local), ('online', t_online), ('upgrade', t_upgrade), ('homealerts', t_homealerts), ('link', t_link), ('relay', t_relay), ('seat', t_seat), ('sound', t_sound)]
if __name__ == '__main__':
    want = sys.argv[1:] or [n for n, _ in SECTIONS]
    srv = start_server(); errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**LAUNCH)
        for name, fn in SECTIONS:
            if name not in want: continue
            t0 = time.time(); n0 = len(fails)
            try: fn(pw, browser, srv, errors)
            except Exception as e:
                import traceback; traceback.print_exc(); fails.append('%s crashed: %s' % (name, str(e).splitlines()[0]))
            print('== %s: %s (%.0fs)' % (name, 'ok' if len(fails) == n0 else '%d failures' % (len(fails) - n0), time.time() - t0), flush=True)
        browser.close()
    print('relay posts:', RELAY.posts, ' screenshots:', SHOTS)
    for e in errors[:30]: print(e)
    total = len(fails) + len(errors)
    print('%d failures' % total if total else 'ALL TESTS PASSED')
    sys.exit(1 if total else 0)
