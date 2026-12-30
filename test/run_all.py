"""Nine Cairns headless test suite. Build first (python3 build.py), then:  python test/run_all.py  [section ...]
Sections: engine local online upgrade homealerts link relay seat table races onephone appdelete appname report sound   (default: all)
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
                did = True
                try: page.click(sel, timeout=1500); break
                except Exception: pass        # a busy Mac: try again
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
    elif t == 'pass': page.wait_for_timeout(650); click(page, '.turnbar [data-act=pass]')     # right after the other's pass a tap is taken for a double tap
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
    # mismatch warning: by sound there is no shared log, so a conflicting copy of move 1 is a real disagreement. (Online the
    # first copy in the log counts and a later one is ignored: no warning.)
    clear(B)
    if B.query_selector('[data-act=closeover]'): B.click('[data-act=closeover]')
    conflict = "via => { const G = window.__NC.G; const alt = G.moves[0] === 'n' ? 'dt' : 'n'; window.__NC.onText('M' + G.gid + '00' + alt + '0', via); }"
    B.evaluate(conflict, 'internet'); B.wait_for_timeout(300)
    ok(B.query_selector('.bar2.bad') is None and st(B)['hash'] == hb['hash'], 'online, a late copy of a settled move changes nothing')
    B.evaluate(conflict, 'sound'); B.wait_for_timeout(300)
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

# ------------------------------------------------------------------------------------------
# The table device, two devices for one player, and races.
ACT = "a => { const X = window.__NC, n = X.G.moves.length; X.act(a); return X.G.moves.length > n; }"
def eng(page, kind):     # one legal move of a kind, straight through act(): 'war' a warrior, 't' / 'x' a draw
    return page.evaluate("""k => { const X = window.__NC, L = X.E.legal(X.S), m = k === 'war' ? L.find(a => a.type === 'play' && a.c < 60) : L.find(a => a.type === 'draw' && a.d === k);
      if (!m) return null; X.act(m); return m; }""", kind)
# Everything private that the table device's page shows, in its text, labels or marks (none: []).
HIDDEN = """() => { const X = window.__NC, S = X.S, out = [], said = S.log.map(l => l.t).join(' | ');
  const all = X.ui.sheet && ['rules', 'deck', 'primer'].includes(X.ui.sheet.k);      // these name every tactic
  const attrs = [...document.querySelectorAll('#app *, #layer *, #fx *')].flatMap(e => [...e.attributes].map(a => a.name + '=' + a.value));
  const text = ['#app', '#layer', '#fx'].map(q => document.querySelector(q).textContent).join(' ') + ' ' + attrs.join(' ; ');
  if (!all) for (const c of [...S.hand.A, ...S.hand.B, ...S.deck, ...S.tdeck]){ const n = X.E.cname(c);
    if (new RegExp('(^|[^A-Za-z0-9])' + n + '(?![A-Za-z0-9])').test(text) && !said.includes(n)) out.push(n);
    if (attrs.some(a => a === 'data-c=' + c || a === 'data-k=c' + c || a.endsWith('=#tc-' + c))) out.push('marks ' + n); }
  for (const q of ['.hand', '.sug', '.selbar', '.zone.can', '.card.pick', '.card.sel', '.gate', '.recap']) if (document.querySelector(q)) out.push(q);
  return out; }"""
def table_join(T, gid):
    clear(T); T.click('[data-act=astable]'); T.fill('#jcode', gid); T.click('[data-act=joingo]')
    T.wait_for_function('() => window.__NC.G && window.__NC.G.table && window.__NC.G.hostSeat', timeout=8000)
def watch_flash(page):
    page.evaluate("""() => { window.__fl = 0; if (window.__flw) return; window.__flw = 1;
      new MutationObserver(l => l.forEach(m => m.addedNodes.forEach(n => { if (n.classList && n.classList.contains('turnflash')) window.__fl++; }))).observe(document.querySelector('#fx'), {childList:true}); }""")

def t_table(pw, browser, srv, errors):
    RELAY.alerts.clear()
    cA, A = new_phone(pw, browser, srv, 'A8', errors); cB, B = new_phone(pw, browser, srv, 'B8', errors)
    cT, T = new_phone(pw, browser, srv, 'T8', errors); T.set_viewport_size({'width': 1180, 'height': 820})
    clear(A); A.fill('#myname', 'Ana'); A.click('[data-act=hostnet]'); clear(A); gid = A.evaluate('() => window.__NC.G.gid')
    table_join(T, gid)            # the table may come first
    ok(T.query_selector('.scrim, .toast, .gate') is None, 'table: nothing covers it')
    T.wait_for_timeout(300); ok(not A.evaluate('() => window.__NC.G.joined'), 'table: takes no seat')
    clear(B); B.fill('#myname', 'Ben'); B.click('[data-act=joinnet]'); B.fill('#jcode', gid); B.click('[data-act=joingo]')
    B.wait_for_function('() => window.__NC.G && window.__NC.G.mySeat === "B"', timeout=8000)
    T.wait_for_function('() => window.__NC.S.names.B === "Ben"', timeout=8000)
    ok(T.evaluate('() => [window.__NC.G.names.A, window.__NC.G.mySeat]') == ['Ana', None], 'table: knows both names, has no seat')
    alerts_on(B); clear(B); bkey = prefs(B)['alertKey']
    T.wait_for_function('() => (window.__NC.G.alert || {}).B', timeout=8000)
    A.wait_for_timeout(6000); clear(A); clear(B); watch_flash(A); watch_flash(B)
    # Ana plays a card on her phone and draws on the table
    ok(T.evaluate("() => !window.__NC.canAct() && !document.querySelector('.turnbar [data-act=draw], .turnbar [data-act=pass]')"), 'table: a card is played on the phone')
    ok(T.evaluate(ACT, {'type': 'play', 'c': A.evaluate('() => window.__NC.S.hand.A[0]'), 'f': 0}) is False, 'table: act() refuses a card from a hand')
    eng(A, 'war'); wait_same(A, T, 'table: sees the card')
    ok(T.evaluate(HIDDEN) == [], 'table: nothing private %s' % T.evaluate(HIDDEN))
    B.evaluate('() => window.__hide(true)'); T.wait_for_function('() => !window.__NC.NET.here("B")', timeout=10000); n0 = len(RELAY.alerts)
    T.click('#deck-t'); wait_same(A, T, 'table: drew on it'); wait_same(A, B, 'table: the draw reached everyone'); A.wait_for_timeout(500)
    al = [x for x in RELAY.alerts[n0:] if x.get('topic') == 'nca-' + bkey]
    ok(len(al) == 1 and 'Your turn' in al[0]['title'] and 'Ana sends' in al[0]['message'] and 's=B' in al[0]['click'], 'table: sends the next player’s turn alert, once: %s' % al)
    B.evaluate('() => window.__hide(false)')
    ok(A.evaluate('() => window.__fl === 0 && !window.__NC.ui.recap'), 'table: no flash or recap on the phone of the player who drew there')
    ok(B.evaluate('() => window.__fl === 1 && !!window.__NC.ui.recap'), 'table: the other player gets both')
    clear(B)
    # take back: only the table's own last move, signed by the player whose move it was
    T.click('.turnbar [data-act=undo]'); T.click('[data-act=doundo]'); wait_same(A, T, 'table: took back')
    ok(T.evaluate('() => window.__NC.G.moves.at(-1)') == 'uA', 'table: the take-back is Ana’s')
    wait_same(A, B, 'table: take-back everywhere'); A.wait_for_timeout(300)
    ok(A.evaluate('() => window.__fl === 0') and st(A)['actor'] == 'A', 'table: her turn again, without a flash')
    ok(T.query_selector('.turnbar [data-act=undo]') is None, 'table: one take-back')
    eng(A, 'war'); wait_same(A, T, 'table: next card'); ok(T.query_selector('.turnbar [data-act=undo]') is None, 'table: can’t take back a phone’s move')
    # phone and table draw at the same moment, from different decks: the first in the log counts, everywhere
    RELAY.lag = 0.3
    for k in range(4):
        p = {'A': A, 'B': B}[st(T)['actor']]; wait_same(p, T, 'table: before the race')
        if k: eng(p, 'war'); wait_same(p, T, 'table: race card')
        i = st(T)['moves']
        one, two = (T, p) if k % 2 else (p, T)
        one.evaluate("() => { window.__NC.act({type:'draw', d:'x'}); }"); two.evaluate("() => { window.__NC.act({type:'draw', d:'t'}); }")
        A.wait_for_timeout(1500); wait_same(A, T, 'table: race %d' % k); wait_same(A, B, 'table: race %d, both phones' % k)
        ok(st(A)['moves'] == i + 1, 'table: race %d is one draw' % k)
        kept = T.evaluate('() => window.__NC.G.moves.at(-1)') == ('dx' if one is T else 'dt')
        ok((T.query_selector('.turnbar [data-act=undo]') is not None) == kept, 'table: take-back only if its own draw counted (race %d, %s)' % (k, kept))
        clear(A); clear(B); clear(T)
    RELAY.lag = 0
    # one phone for both players, with the table: a hand never shows before the phone has been passed on
    gate = lambda p: p.evaluate("() => (document.querySelector('.gate h2') || {}).textContent || ''")
    for _ in range(6):
        if st(A)['actor'] == 'B' and st(A)['phase'] == 'play': break
        p = {'A': A, 'B': B}[st(A)['actor']]; clear(p); eng(p, 'war') if st(p)['phase'] == 'play' else eng(p, 't'); wait_same(A, B, 'table: to Ben’s turn')
    clear(A); A.click('[data-act=menu]'); A.click('[data-act=onephone]')
    ok(gate(A) == 'Pass to Ben' and A.query_selector('#hand [data-act=hcard]') is None, 'one phone for both on Ben’s turn: the pass screen first')
    clear(A); eng(A, 'war'); T.wait_for_function('() => window.__NC.S.phase === "draw"', timeout=8000); T.click('#deck-t'); wait_same(A, T, 'table: drew for one phone')
    ok(gate(A) == 'Pass to Ana' and A.query_selector('#hand [data-act=hcard]') is None, 'one phone for both: the pass screen also when the table made the move')
    clear(A); A.click('[data-act=menu]'); A.click('[data-act=twophones]'); wait_same(A, B, 'table: two phones again'); clear(A); clear(B)
    # play on; every sheet of the table shows only public things
    n = 0; idle = 0
    while not st(A)['over'] and n < 400 and idle < 300:
        d = rng.choice([A, B, T])
        m = d.evaluate("""r => { const X = window.__NC; if (!X.canAct()) return null; let L = X.E.legal(X.S); if (X.G.table) L = L.filter(X.tableMay); if (!L.length) return null; X.act(L[Math.floor(r * L.length)]); return 1; }""", rng.random())
        n += 1 if m else 0; idle = 0 if m else idle + 1
        if not m: d.wait_for_timeout(20); continue
        if n % 6 == 0:
            wait_same(A, T, 'table: move %d' % n, 12000); h = T.evaluate(HIDDEN); ok(h == [], 'table: nothing private at move %d: %s' % (n, h))
        if n == 40:
            wait_same(A, T, 'table: before its sheets'); T.wait_for_timeout(300)
            for sel in ['#band-A', '#band-B', '[data-act=discards]', '.cairn[data-f="3"]', '[data-act=bcard]', '[data-act=log]', '[data-act=menu]', '.top [data-act=link]']:
                T.evaluate('q => document.querySelector(q).click()', sel); h = T.evaluate(HIDDEN)
                ok(T.query_selector('.sheet') is not None and h == [], 'table: %s shows only public things: %s' % (sel, h)); T.evaluate("() => document.querySelector('.sheet [data-act=close]').click()")
            T.click('[data-act=menu]'); T.wait_for_timeout(200)
            ok(T.query_selector('.sheet [data-act=onephone], .sheet [data-act=takeover], .sheet [data-act=askrematch], .sheet [data-act=alerts], .sheet [data-act=rename]') is None, 'table: no seat actions in its menu'); clear(T)
    ok(idle < 300, 'table: someone can always move %s' % [(st(p), p.evaluate('() => [window.__NC.canAct(), window.__NC.NET.status, window.__NC.G.table, window.__NC.G.moved]')) for p in ((A, B, T) if idle >= 300 else ())])
    wait_same(A, T, 'table: at the end', 12000); wait_same(A, B, 'table: at the end, both phones')
    ok(st(T)['over'], 'table: game finished'); T.wait_for_timeout(800)
    ok(T.query_selector('.banner h2') is not None and T.query_selector('[data-act=rematch]') is None and T.evaluate(HIDDEN) == [], 'table: shows the result, and still no hand')
    # it reopens by itself as the table; the next game is one tap away and it stays the table
    T.reload(); T.wait_for_function('() => window.__NC && window.__NC.G && window.__NC.NET.status === "online"', timeout=15000)
    ok(T.evaluate('() => !!window.__NC.G.table && !window.__NC.G.mySeat && window.__NC.S.phase === "over"'), 'table: reopened as the table')
    A.evaluate("() => { const b = document.querySelector('[data-act=rematch]') || (document.querySelector('[data-act=showover]').click(), document.querySelector('[data-act=rematch]')); b.click(); }")
    T.wait_for_selector('[data-act=invjoin]', timeout=8000); T.evaluate("() => document.querySelector('[data-act=invjoin]').click()"); T.wait_for_timeout(500)
    ok(T.evaluate('() => window.__NC.G.gid') == A.evaluate('() => window.__NC.G.gid') and T.evaluate('() => !!window.__NC.G.table && !window.__NC.G.mySeat') and not A.evaluate('() => window.__NC.G.joined'), 'table: followed to the new game, still no seat')
    cA.close(); cB.close(); cT.close()

def t_races(pw, browser, srv, errors):
    cA, A = new_phone(pw, browser, srv, 'A9', errors); cB, B = new_phone(pw, browser, srv, 'B9', errors)
    gid = host_join(A, B, 'Ana', 'Ben')
    for k in range(4): bot_move(turn_page(A, B)); wait_same(A, B, 'races move %d' % k)
    # an open take-back closes when the other player moves under it
    p = turn_page(A, B); q = B if p is A else A
    while st(p)['phase'] != 'play': bot_move(p)
    p = turn_page(A, B); q = B if p is A else A
    clear(q); q.click('.turnbar [data-act=undo]'); ok(q.query_selector('[data-act=doundo]') is not None, 'races: take-back asked')
    eng(p, 'war'); wait_same(A, B, 'races: moved meanwhile'); ok(q.query_selector('[data-act=doundo]') is None, 'races: the question closed when the game moved on')
    # both start a new game at the same moment: both end up in the one that was first
    for x in (A, B):
        clear(x); x.click('[data-act=menu]'); x.click('[data-act=askrematch]')
    RELAY.lag = 0.3
    for x in (A, B): x.evaluate("() => { document.querySelector('[data-act=confirmok]').click(); }")
    A.wait_for_timeout(300); g1, g2 = [x.evaluate('() => window.__NC.G.gid') for x in (A, B)]; RELAY.lag = 0
    ok(g1 != g2, 'races: crossed new games')
    A.wait_for_function('() => window.__NC.G.joined || window.__NC.G.role === "join"', timeout=15000); A.wait_for_timeout(1000)
    g1, g2 = [x.evaluate('() => window.__NC.G.gid') for x in (A, B)]
    ok(g1 == g2, 'races: one game for both %s %s' % (g1, g2))
    ok(st(A)['mySeat'] != st(B)['mySeat'] and A.evaluate('() => Object.values(window.__NC.G.names).sort().join()') == 'Ana,Ben', 'races: seats and names kept')
    for k in range(4): bot_move(turn_page(A, B)); wait_same(A, B, 'races: new game move %d' % k)
    # a second device of the same player goes to the new game as that player, and an invite stays with its own game
    host = A if st(A)['role'] == 'host' else B; guest = B if host is A else A; hs = st(host)['mySeat']
    cC, C = new_phone(pw, browser, srv, 'C9', errors); clear(C); C.click('[data-act=joinnet]'); C.fill('#jcode', g1); C.click('[data-act=joingo]')
    C.wait_for_selector('[data-act=seatpick]', timeout=20000); C.click('[data-act=seatpick][data-s=%s]' % hs); wait_same(host, C, 'races: second device')
    clear(host); host.click('[data-act=menu]'); host.click('[data-act=askrematch]'); host.click('[data-act=confirmok]')
    C.wait_for_selector('[data-act=invjoin]', timeout=8000); guest.wait_for_selector('[data-act=invjoin]', timeout=8000)
    clear(guest); guest.click('[data-act=menu]'); guest.click('[data-act=home]'); guest.click('[data-act=local]'); guest.wait_for_timeout(300)
    ok(guest.query_selector('[data-act=invjoin]') is None, 'races: the invite does not follow into another game')
    C.click('[data-act=invjoin]'); C.wait_for_timeout(600)
    ok(st(C)['mySeat'] == hs and st(C)['gid'] == st(host)['gid'] and not host.evaluate('() => window.__NC.G.joined'), 'races: the second device keeps the seat')
    cA.close(); cB.close(); cC.close()

def t_onephone(pw, browser, srv, errors):
    ctx, page = new_phone(pw, browser, srv, 'one', errors); clear(page)
    page.fill('#myname', 'Ana'); page.click('#homealerts'); page.click('[data-act=talerts]'); clear(page)
    ok(page.input_value('#myname') == 'Ana', 'one phone: a typed name survives the home screen redrawing')
    page.click('[data-act=local]'); clear(page)
    top = page.evaluate("() => { const c = document.querySelector('#hand .card'), a = c.getBoundingClientRect(), b = c.querySelector('.cb').getBoundingClientRect(); return Math.round(b.top - a.top); }")
    ok(top <= 1, 'one phone: the band with the number is at the top of a card (%s px down)' % top)
    # with "Turn the field" off, the second player still gets their own hand
    page.click('[data-act=menu]'); page.click('[data-act=pref][data-p=flip]'); clear(page)
    eng(page, 'war'); eng(page, 't'); page.wait_for_timeout(200); clear(page)
    mine = page.evaluate("() => [...document.querySelectorAll('#hand [data-act=hcard]')].map(e => +e.dataset.c).join() === window.__NC.S.hand.B.join()")
    ok(mine, 'one phone: field not turning, the second player sees their hand')
    v = st(page)['v']; bot_move(page); ok(st(page)['v'] > v, 'one phone: and plays from it')
    # reopening shows the pass screen, not the hand
    page.reload(); page.wait_for_function('() => window.__NC && window.__NC.G'); page.wait_for_timeout(300)
    ok(page.query_selector('.gate') is not None and page.query_selector('#hand [data-act=hcard]') is None, 'one phone: reopened on the pass screen')
    clear(page)
    while st(page)['phase'] != 'play': bot_move(page)
    clear(page); page.click('[data-act=menu]'); page.click('[data-act=pref][data-p=gate]'); clear(page)
    page.evaluate("() => { const S = window.__NC.S; S.hand.A = [60, 61]; S.hand.B = [62, 63]; }"); page.click('[data-act=menu]'); page.click('[data-act=pref][data-p=recap]'); clear(page)
    page.evaluate("() => { document.querySelector('[data-act=pass]').click(); const b = document.querySelector('[data-act=pass]'); if (b) b.click(); }"); page.wait_for_timeout(100)
    ok(not st(page)['over'], 'one phone: a double tap on Pass does not pass for both players')
    page.wait_for_timeout(700); page.click('[data-act=pass]'); ok(st(page)['over'], 'one phone: the second pass, a moment later, ends the game')
    # a sheet keeps its place and open parts while the page redraws behind it
    clear(page); page.evaluate("() => { const b = document.querySelector('[data-act=closeover]'); if (b) b.click(); }"); page.click('[data-act=rules]'); page.locator('.sheet summary').nth(4).click(); page.evaluate("() => { document.querySelector('.sheet').scrollTop = 150; window.__NC.ui.toastQ.push({t:'x', p:'y'}); }")
    page.evaluate("() => { const b = document.createElement('button'); b.dataset.act = 'toastok'; document.body.appendChild(b); b.click(); b.remove(); }")
    ok(page.evaluate("() => document.querySelector('.sheet').scrollTop === 150 && document.querySelectorAll('.sheet details[open]').length === 2 && !!document.querySelector('.scrim.still')"), 'one phone: the rules sheet keeps its place when the page redraws')
    ctx.close()

# ---- Pocket Table's home page: games in progress and deleting them (games-ios docs/LAYOUT.md, sections 3 and 4) ----
# The app's bridges, stood in for: what the page posts is kept in window.__sent. What a page starts is counted in
# window.__count, so ?applist=1 and ?appdelete=<code> can be shown to start nothing.
APP_STUB = """(() => { window.__sent = [];
  const h = n => ({postMessage: m => { try { window.__sent.push([n, JSON.parse(JSON.stringify(m))]); } catch (_) {} }});
  window.webkit = {messageHandlers: {app: h('app'), nearby: h('nearby')}};
  const C = window.__count = {ws: 0, fetch: 0, xhr: 0, raf: 0, interval: 0, audio: 0, play: 0, sw: 0};
  const WS = window.WebSocket; window.WebSocket = class extends WS { constructor(...a){ super(...a); C.ws++; } };
  const F = window.fetch; window.fetch = function(...a){ C.fetch++; return F.apply(this, a); };
  const XO = XMLHttpRequest.prototype.open; XMLHttpRequest.prototype.open = function(...a){ C.xhr++; return XO.apply(this, a); };
  const RAF = window.requestAnimationFrame; window.requestAnimationFrame = function(f){ C.raf++; return RAF.call(window, f); };
  const SI = window.setInterval; window.setInterval = function(...a){ C.interval++; return SI.apply(window, a); };
  const AC = window.AudioContext; if (AC) window.AudioContext = class extends AC { constructor(...a){ super(...a); C.audio++; } };
  const PL = HTMLMediaElement.prototype.play; HTMLMediaElement.prototype.play = function(){ C.play++; return PL.apply(this, arguments); };
  if (window.ServiceWorkerContainer){ const SR = ServiceWorkerContainer.prototype.register; ServiceWorkerContainer.prototype.register = function(...a){ C.sw++; return SR.apply(this, a); }; }
})();"""
STORE = '() => { const o = {}; for (let i = 0; i < localStorage.length; i++){ const k = localStorage.key(i); o[k] = localStorage.getItem(k); } return o; }'
STOPPED = ('applist: the list is told', 'appdelete: the list is told')    # the deliberate stop of those two pages
# What those pages may start: nothing but the relay client's idle heartbeat timer (NET, set when the script loads; it
# sends only over an open connection, and none is opened).
def started(count): return {k: v for k, v in count.items() if v and not (k == 'interval' and v == 1)}
JSONKEYS = ('cairns.games', 'near.gids', 'near.hosts')
def changed(a, b):
    "the keys whose values differ (the saved games and nearby marks compared as JSON)"
    val = lambda o, k: json.loads(o[k]) if k in JSONKEYS and o.get(k) is not None else o.get(k)
    return sorted(k for k in set(a) | set(b) if val(a, k) != val(b, k))

def t_appdelete(pw, browser, srv, errors):
    ctx = browser.new_context(**PHONE); setup_context(ctx, srv.url); ctx.add_init_script(APP_STUB); ctx.add_init_script("window.__appPlayer = {name: 'Rosalind'};")
    page = ctx.new_page(); mine = []; watch_errors(page, 'app', mine)
    J = page.evaluate
    def sent(op=None): return [m for m in J('() => window.__sent') if op is None or (m[1] or {}).get('op') == op]
    def tap(act, **data):     # a button the page draws (the nearby list comes from the app, so it's put here by hand)
        J('([a, d]) => { const b = document.createElement("button"); b.dataset.act = a; Object.assign(b.dataset, d); document.getElementById("app").appendChild(b); b.click(); b.remove(); }', [act, data])
    def home(): clear(page); tap('home'); page.wait_for_function('() => window.__NC.ui.home && !window.__NC.G')
    def saved(): return json.loads(J("() => localStorage.getItem('cairns.games')") or '{}')
    def marks(): return J("() => [JSON.parse(localStorage.getItem('near.gids') || '[]'), JSON.parse(localStorage.getItem('near.hosts') || '[]')]")
    def delete(gid):          # __deleteSaved, and the lists it posted during the call
        return J('id => { const n = window.__sent.length, r = window.__deleteSaved(id); return [r, window.__sent.slice(n).filter(m => m[1].op === "ongoing").map(m => m[1])]; }', gid)
    def listed(m): return [e['id'] for e in m['list']]
    page.goto(srv.url); page.wait_for_function('() => window.__NC'); clear(page); page.fill('#myname', 'Ana')
    ids = {}
    for k in ('local', 'kept', 'asked', 'appdel'):
        page.click('[data-act=local]'); clear(page); ids[k] = J('() => window.__NC.G.gid'); home()
    page.click('[data-act=hostnet]'); clear(page); ids['online'] = J('() => window.__NC.G.gid')
    page.wait_for_function('() => window.__NC.NET.status === "online"', timeout=10000); home()
    for k in ('nearhost', 'nearhost2'):
        page.click('[data-act=hostnear]'); clear(page); ids[k] = J('() => window.__NC.G.gid'); home()
    ids['nearjoin'] = 'qz9k2'; tap('nearjoin', g='qz9k2'); joined_at = time.time(); home()
    ids['nearjoin2'] = 'qz9k3'; tap('nearjoin', g='qz9k3'); home()
    J('() => { window.__NC.ui.asTable = true; }'); ids['table'] = 'tb7x3'; tap('nearjoin', g='tb7x3'); home()
    page.wait_for_timeout(400)
    L = sent('ongoing'); last = L[-1][1] if L else {'list': []}
    ok(L and all(m[1].get('canDelete') is True for m in L), 'app: the list is posted, every time with canDelete %s' % [m[1].get('canDelete') for m in L])
    modes = {e['id']: e['mode'] for e in last['list']}
    ok(all(ids[k] in modes for k in ids) and modes[ids['local']] == 'One device' and modes[ids['online']] == 'Online'
       and modes[ids['nearhost']] == modes[ids['nearjoin']] == 'Nearby' and modes[ids['table']] == 'Table', 'app: every kind of game is listed %s' % modes)
    ok(all(ids[k] in marks()[0] for k in ('nearhost', 'nearhost2', 'nearjoin', 'nearjoin2', 'table')) and ids['nearhost'] in marks()[1], 'app: the nearby games are marked %s' % marks())
    topics = {m[1].get('topic') for m in sent('alerts')}
    for bad in ('zzzzz', '', 'toString', '__proto__'):
        r, posts = delete(bad); ok(r is False and not posts and len(saved()) == len(ids), 'app: __deleteSaved(%r) is false and changes nothing %s' % (bad, (r, posts)))
    # a one-device game, from the home screen
    n1 = len(sent('ongoing')); r, posts = delete(ids['local'])
    ok(r is True and ids['local'] not in saved() and ids['local'] not in J('() => window.__NC.games'), 'app: __deleteSaved deletes a one-device game')
    ok(len(posts) == 1 and posts[0].get('canDelete') is True and ids['local'] not in listed(posts[0]) and ids['kept'] in listed(posts[0]), 'app: and posts the new list at once, with canDelete %s' % posts)
    page.wait_for_timeout(500)
    ok(len(sent('ongoing')) == n1 + 1, 'app: only once (%d)' % (len(sent('ongoing')) - n1))
    ok(page.query_selector('[data-act=gopen][data-g="%s"]' % ids['local']) is None and page.query_selector('[data-act=gopen][data-g="%s"]' % ids['kept']) is not None, 'app: the home screen no longer shows it')
    # its own question is open on the home screen when the app deletes it
    page.click('[data-act=gdel][data-g="%s"]' % ids['asked'])
    r, posts = delete(ids['asked'])
    ok(r is True and not J('() => window.__NC.ui.sheet') and page.query_selector('[data-act=confirmok]') is None, 'app: a "Delete this game?" for that game closes')
    # the open online game: home first, the relay connection closed
    J('id => window.__openSaved(id)', ids['online']); clear(page)
    page.wait_for_function('() => window.__NC.NET.status === "online"', timeout=10000)
    r, posts = delete(ids['online'])
    ok(r is True and J('() => window.__NC.ui.home && !window.__NC.G && !window.__NC.S') and page.query_selector('.home h1') is not None, 'app: deleting the open online game goes home')
    ok(J('() => window.__NC.NET.status') == 'off' and not J('() => window.__NC.NET.gid'), 'app: and leaves the relay %s' % J('() => window.__NC.NET.status'))
    ok(ids['online'] not in saved() and posts and ids['online'] not in listed(posts[-1]), 'app: the online game is gone from storage and the list')
    # the open nearby game this device hosts
    J('id => window.__openSaved(id)', ids['nearhost']); clear(page); n0 = len(sent())
    r, posts = delete(ids['nearhost'])
    after = [m[1] for m in sent()[n0:] if m[0] == 'nearby']
    ok(r is True and J('() => window.__NC.ui.home && !window.__NC.G'), 'app: deleting the open nearby game goes home')
    ok(any(m.get('op') == 'close' and m.get('gid') == ids['nearhost'] and m.get('host') is True for m in after), 'app: its nearby log is closed, as the host %s' % after)
    ok(ids['nearhost'] not in marks()[0] and ids['nearhost'] not in marks()[1], 'app: and its nearby marks are gone at once %s' % marks())
    # a joined nearby game, open while it is still reading the game from the devices nearby
    J('id => window.__openSaved(id)', ids['nearjoin']); n_join = len(sent())
    r, posts = delete(ids['nearjoin'])
    ok(r is True and ids['nearjoin'] not in saved() and ids['nearjoin'] not in marks()[0] and J('() => window.__NC.ui.home'), 'app: a joined nearby game, open, is deleted and the page goes home')
    # a joined nearby game and the table, from the home screen
    for k in ('nearjoin2', 'table'):
        r, posts = delete(ids[k])
        ok(r is True and ids[k] not in saved() and ids[k] not in marks()[0] and posts and ids[k] not in listed(posts[-1]), 'app: __deleteSaved deletes a %s game' % k)
    ok(not [m for m in sent() if m[0] == 'nearby' and m[1].get('op') == 'left'], 'app: the other devices are never told (no "left")')
    ok(len({m[1].get('topic') for m in sent('alerts')}) == len(topics) == 1, "app: the alert topic is the device's, and stays %s" % topics)
    # the game's own ✕ still deletes after its question, and the app hears it
    page.click('[data-act=local]'); clear(page); own = J('() => window.__NC.G.gid'); home()
    page.click('[data-act=gdel][data-g="%s"]' % own); page.click('[data-act=confirmok]'); page.wait_for_timeout(500)
    ok(own not in saved() and own not in listed(sent('ongoing')[-1][1]), 'app: the ✕ in Your games still deletes')
    # the joined game's look-up had been running when it was deleted: once it would have ended, nothing went out for it
    page.wait_for_timeout(int(max(0, joined_at + 16.5 - time.time()) * 1000))
    stray = [m for m in sent()[n_join:] if m[0] == 'nearby' and m[1].get('gid') == ids['nearjoin'] and m[1].get('op') != 'close']
    ok(not stray and not any(ids['nearjoin'] in t for t in RELAY.msgs), 'app: nothing is sent for the deleted joined game afterwards %s' % stray)
    errors.extend(mine); del mine[:]

    # ?applist=1 and ?appdelete=<code>: a fresh page, as the app's hidden view loads it
    missing = []; page.on('response', lambda r: r.status == 404 and missing.append(r.url))
    page.goto(srv.url + 'icon-192.png'); before = J(STORE)          # a page of the game's origin that runs nothing
    page.goto(srv.url + '?applist=1'); page.wait_for_timeout(1500); lst = J(STORE); posts = sent(); count = J('() => window.__count')
    ok(json.loads(before.get('cairns.name') or '""') == 'Ana', "applist: the app's name is not applied there %s" % before.get('cairns.name'))
    ok(lst == before, 'applist: writes nothing %s' % [k for k in set(lst) | set(before) if lst.get(k) != before.get(k)])
    ok(len(posts) == 1 and posts[0][1].get('op') == 'ongoing' and posts[0][1].get('canDelete') is True, 'applist: posts the list once, with canDelete %s' % posts)
    ok(not started(count) and not J('() => window.__NC') and not J('() => document.getElementById("app").innerHTML.trim()'), 'applist: starts nothing %s' % count)
    for target in (ids['nearhost2'], ids['appdel'], 'zzzzz'):
        page.goto(srv.url + '?appdelete=' + target); page.wait_for_timeout(1500); now = J(STORE); posts = sent(); count = J('() => window.__count')
        want = dict(before); g = json.loads(want['cairns.games']); g.pop(target, None); want['cairns.games'] = json.dumps(g, separators=(',', ':'))
        for k in ('near.gids', 'near.hosts'): want[k] = json.dumps([x for x in json.loads(before.get(k) or '[]') if x != target], separators=(',', ':'))
        if target == 'zzzzz': want = before
        diff = changed(now, want)
        ok(not diff and (target == 'zzzzz' or target in json.loads(before['cairns.games'])), 'appdelete %s: deletes that game only, writes nothing else %s' % (target, diff))
        ok(len(posts) == 1 and posts[0][0] == 'app' and posts[0][1].get('op') == 'ongoing' and posts[0][1].get('canDelete') is True
           and target not in listed(posts[0][1]) and ids['kept'] in listed(posts[0][1]), 'appdelete %s: posts the new list once, with canDelete %s' % (target, posts))
        ok(not started(count) and not J('() => window.__NC') and not J('() => document.getElementById("app").innerHTML.trim()'), 'appdelete %s: opens, draws, connects, plays and registers nothing %s' % (target, count))
        before = now
    other = [e for e in mine if not any(s in e for s in STOPPED) and '404' not in e]; del mine[:]
    ok(not other, 'applist/appdelete: no other page errors %s' % other)
    ok(all(u.endswith('/favicon.ico') for u in missing), "applist/appdelete: nothing missing but the picture page's favicon %s" % missing)
    # back to the normal page: the deleted games stay deleted, the others are there
    page.goto(srv.url); page.wait_for_function('() => window.__NC'); page.wait_for_timeout(400); count = J('() => window.__count')
    ok(count['interval'] > 1 and count['sw'] > 0, 'app: a normal start does start things (the counters work) %s' % count)
    ok(ids['nearhost2'] not in J('() => window.__NC.games') and ids['appdel'] not in J('() => window.__NC.games') and ids['kept'] in J('() => window.__NC.games'), 'app: after ?appdelete the game is gone from the page too')
    errors.extend(mine); ctx.close()

    # the website: no app bridge, so ?appdelete is an ordinary visit and the ✕ works as before
    cW, W = new_phone(pw, browser, srv, 'web', errors); clear(W); W.fill('#myname', 'Ana')
    W.click('[data-act=local]'); clear(W); a = W.evaluate('() => window.__NC.G.gid'); W.click('[data-act=menu]'); W.click('.sheet [data-act=home]'); clear(W)
    W.click('[data-act=local]'); clear(W); b = W.evaluate('() => window.__NC.G.gid'); W.click('[data-act=menu]'); W.click('.sheet [data-act=home]'); clear(W)
    W.goto(srv.url + '?appdelete=' + a); W.wait_for_function('() => window.__NC'); clear(W)
    ok(a in W.evaluate('() => window.__NC.games') and W.query_selector('[data-act=gopen][data-g="%s"]' % a) is not None, 'website: ?appdelete is ignored')
    W.click('[data-act=gdel][data-g="%s"]' % b); W.click('[data-act=confirmok]')
    ok(b not in W.evaluate('() => window.__NC.games') and W.query_selector('[data-act=gopen][data-g="%s"]' % b) is None and W.evaluate('() => window.__NC.ui.home'), 'website: the ✕ deletes after its question')
    cW.close()

def t_appname(pw, browser, srv, errors):
    """Pocket Table's one name for every game (games-ios docs/LAYOUT.md 6): window.__appPlayer, the appplayer event, op 'name'."""
    ctx = browser.new_context(**PHONE); setup_context(ctx, srv.url); ctx.add_init_script(APP_STUB); ctx.add_init_script("window.__appPlayer = {name: ''};")
    page = ctx.new_page(); watch_errors(page, 'name', errors)
    J = page.evaluate
    def names(): return [m[1]['name'] for m in J('() => window.__sent') if m[1].get('op') == 'name']
    def saved(): return json.loads(J("() => localStorage.getItem('cairns.name')") or '""')
    def change(sel, v):       # typed into a box, then the box is left (the other player's box may be folded away)
        J('([s, v]) => { const e = document.querySelector(s); e.value = v; e.dispatchEvent(new Event("input", {bubbles: true})); e.dispatchEvent(new Event("change", {bubbles: true})); }', [sel, v])
    def app_name(n): J('n => { window.__appPlayer = {name: n}; window.dispatchEvent(new Event("appplayer")); }', n)
    def home(): clear(page); page.click('[data-act=menu]'); page.click('.sheet [data-act=home]'); page.wait_for_function('() => window.__NC.ui.home'); clear(page)
    def start(): page.wait_for_function('() => window.__NC'); page.wait_for_timeout(300); clear(page)
    # the app has no name, nor has the game
    page.goto(srv.url); start()
    ok(names() == [] and page.input_value('#myname') == '', 'name: nothing to tell at first %s' % names())
    change('#myname', 'Ana'); ok(names() == ['Ana'] and saved() == 'Ana', 'name: the player names themself: the app hears it %s' % names())
    page.click('[data-act=local]'); clear(page)
    ok(names() == ['Ana'] and 'Ana' in J('() => Object.values(window.__NC.G.names)'), 'name: starting a game with it tells nothing more %s' % names())
    page.click('[data-act=menu]'); page.fill('#rnB', 'Zed'); page.click('[data-act=rename]'); clear(page)
    ok(names() == ['Ana'] and J('() => window.__NC.G.names.B') == 'Zed', 'name: renaming the players of a one-device game tells nothing %s' % names())
    home(); change('#name2', 'Bo'); ok(names() == ['Ana'], "name: the other player's box tells nothing %s" % names())
    page.reload(); start()
    ok(names() == ['Ana'], 'name: while the app has none, the saved name is told once at start %s' % names())
    # now the app has a name: cleaned and shortened as the name box does, saved, nothing told back
    ctx.add_init_script("window.__appPlayer = {name: 'Rosalind Q!'};"); page.reload(); start()
    if J('() => !window.__NC.ui.home'): home()
    ok(page.input_value('#myname') == 'Rosalind' and saved() == 'Rosalind', "name: the app's name fills the name box, cleaned and shortened %s" % [page.input_value('#myname'), saved()])
    ok(names() == [], 'name: and nothing is told back %s' % names())
    page.click('[data-act=local]'); clear(page)
    ok(J('() => window.__NC.G.names.A') == 'Rosalind', 'name: a new game is under it %s' % J('() => window.__NC.G.names'))
    app_name('Mo-2 ok')
    ok(saved() == 'Mo-2 ok' and names() == [], 'name: a new app name is saved at once %s' % [saved(), names()])
    ok(J('() => window.__NC.G.names.A') == 'Rosalind', 'name: a game already started keeps its names')
    home(); ok(page.input_value('#myname') == 'Mo-2 ok', 'name: the home screen shows the new name')
    app_name('Una'); ok(page.input_value('#myname') == 'Una' and saved() == 'Una', 'name: a name box on screen follows it')
    app_name(''); ok(page.input_value('#myname') == 'Una' and saved() == 'Una' and names() == [], 'name: an empty app name changes nothing')
    page.click('[data-act=hostnear]'); clear(page)
    ok(J('() => window.__NC.G.names[window.__NC.G.hostSeat]') == 'Una' and names() == [], 'name: hosting nearby uses it %s' % [J('() => window.__NC.G.names'), names()])
    home(); change('#myname', ' Tess*#'); ok(names() == ['Tess'] and saved() == 'Tess', 'name: the player changes it in the game: the app hears it cleaned %s' % names())
    page.click('[data-act=local]'); clear(page); ok(names() == ['Tess'], 'name: told once %s' % names())
    ctx.close()
    # the website: no app, so no name from it, and the typed name is saved as before
    cW, W = new_phone(pw, browser, srv, 'webname', errors); clear(W); W.fill('#myname', 'Ana'); W.click('[data-act=local]'); clear(W)
    ok(json.loads(W.evaluate("() => localStorage.getItem('cairns.name')")) == 'Ana' and W.evaluate('() => window.__NC.G.names.A') == 'Ana', 'name: the website saves the typed name as before')
    cW.close()

# ---- Report a problem (games-ios docs/LAYOUT.md section 7): the shared REPORT sheet ----
RSHOTS = os.environ.get('RSHOTS') or SHOTS       # pictures of the sheet from home and from the menu, 393x852 at 2x
EXPECTED = ('net::', 'status of 4', 'boom in a test', 'ggwave')      # the relay refusing on purpose, no internet, the test's own error
def t_report(pw, browser, srv, errors):
    """From home and the menu (one device, a table device), the relay's answers, kept while offline, secrets and alert keys left out,
    keys kept in the sheet, the app's way, and the tutorial that opens with the first game waits for the sheet."""
    if LIVE: print('report: not run with LIVE (it would send test reports to the real relay)', flush=True); return
    RELAY.reports.clear(); RELAY.report_status = 0
    def device(tag, app=False, w=393, h=852, fresh=False):
        ctx = browser.new_context(viewport={'width': w, 'height': h}, device_scale_factor=2, is_mobile=True, has_touch=True)
        setup_context(ctx, srv.url)
        if app: ctx.add_init_script(APP_STUB)
        if not fresh: ctx.add_init_script("""(() => { try { const p = JSON.parse(localStorage.getItem('cairns.prefs') || '{}'); p.seen = Object.assign(p.seen || {}, {primer:1}); localStorage.setItem('cairns.prefs', JSON.stringify(p)); } catch (e){} })();""")
        page = ctx.new_page(); page.errs = []
        page.on('pageerror', lambda e, p=page: p.errs.append('%s pageerror: %s' % (tag, e)) if not any(x in str(e) for x in EXPECTED) else None)
        page.on('console', lambda m, p=page: p.errs.append('%s console: %s' % (tag, m.text)) if m.type == 'error' and not any(x in m.text for x in EXPECTED) else None)
        page.goto(srv.url); page.wait_for_function('() => window.__NC')
        return ctx, page
    def js(page, body): return page.evaluate('() => { const {G, S, ui, P, E} = window.__NC; ' + body + ' }')
    def until(page, cond, secs=6):
        t = time.time()
        while time.time() - t < secs:
            if page.evaluate('() => { try { return !!(' + cond + '); } catch (e){ return false; } }'): return True
            page.wait_for_timeout(100)
        return False
    def got(page, n, t=8):
        t0 = time.time()
        while time.time() - t0 < t and len(RELAY.reports) < n: page.wait_for_timeout(100)
        return len(RELAY.reports) >= n
    def say(page): return page.evaluate('() => { const h = document.querySelector("#report-sheet"); return h && h.shadowRoot ? h.shadowRoot.querySelector(".say").textContent : null; }')
    def says(page, word, t=8): return until(page, '/%s/.test(document.querySelector("#report-sheet").shadowRoot.querySelector(".say").textContent)' % word, t)
    def gone(page, t=5000):
        try: page.wait_for_function('() => !document.querySelector("#report-sheet")', timeout=t); return True
        except Exception: return False
    def queue(page): return json.loads(page.evaluate("() => localStorage.getItem('report.queue.v1')") or '[]')
    def sheet(page): return page.locator('#report-sheet')
    def from_menu(page):
        clear(page); page.click('header [data-act=menu]'); page.click('.scrim [data-act=report]'); page.wait_for_selector('#report-sheet textarea', timeout=3000)
    def send(page, text): page.locator('#report-sheet textarea').fill(text); page.locator('#report-sheet .go').click()
    def shoot(page, name):
        os.makedirs(RSHOTS, exist_ok=True)
        until(page, '(() => { const h = document.querySelector("#report-sheet"); return h && h.shadowRoot.activeElement && h.shadowRoot.activeElement.tagName === "TEXTAREA"; })()', 3)
        page.wait_for_timeout(150); page.screenshot(path=os.path.join(RSHOTS, name))
    def move(page):
        page.evaluate("() => { const X = window.__NC, L = X.E.legal(X.S).filter(a => a.type !== 'undo'); X.act(L.find(a => a.type === 'play' && a.c < 60) || L.find(a => a.type === 'draw') || L[0]); }")
        page.wait_for_timeout(150); clear(page)

    # ----- the website, from home
    cW, W = device('rweb')
    W.fill('#myname', 'Ana')
    build = W.evaluate('() => document.querySelector("meta[name=build]").content')
    W.click('.home [data-act=report]')
    ok(sheet(W).count() == 1 and W.locator('#report-sheet h2').inner_text() == 'Report a problem', 'report: the home screen opens the sheet')
    ok(W.locator('#report-sheet .go').is_disabled(), 'report: Send waits for words')
    W.locator('#report-sheet input[type=file]').set_input_files(os.path.join(ROOT, 'icon-512.png'))
    W.wait_for_function('() => { const i = document.querySelector("#report-sheet").shadowRoot.querySelector(".pic img"); return i && !i.hidden; }')
    W.locator('#report-sheet textarea').fill('The home screen looks odd'); W.locator('#report-sheet textarea').focus()
    shoot(W, 'ninecairns-home.png')
    W.locator('#report-sheet .go').click(); g1 = got(W, 1)
    r = RELAY.reports[0] if g1 else {}
    ok(g1 and r.get('game') == 'ninecairns' and r.get('where') == 'web' and r.get('text') == 'The home screen looks odd' and r.get('name') == 'Ana', 'report: from home it reaches the relay %s' % {k: r.get(k) for k in ('game', 'where', 'text', 'name')})
    ok(r.get('build') == build and (r.get('device') or {}).get('w') == W.evaluate('innerWidth') and (r.get('shot') or '').startswith('data:image/jpeg') and len(r['shot']) < 600000, 'report: with the build, the screen and the picture %s' % [r.get('build'), build, len(r.get('shot') or '')])
    st0 = r.get('state') or {}
    ok(st0.get('screen') == 'home' and st0.get('game') is None and 'coach' in (st0.get('prefs') or {}) and 'alertKey' not in (st0.get('prefs') or {}), 'report: at home the state says so %s' % st0)
    ok(says(W, 'Sent', 3) and gone(W), 'report: the sheet says "Sent" and closes')

    # ----- a one-device game: from the menu
    W.click('[data-act=local]'); clear(W); move(W); move(W)
    from_menu(W)
    ok(sheet(W).count() == 1 and not js(W, 'return ui.sheet'), 'report: the menu closes, the sheet opens')
    shoot(W, 'ninecairns-menu.png')
    W.keyboard.press('Escape'); ok(sheet(W).count() == 0, 'report: Escape closes it')
    from_menu(W); W.click('#report-sheet .no'); ok(sheet(W).count() == 0 and not js(W, 'return ui.sheet'), 'report: Cancel closes it')
    # seat and alert secrets never go with a report, at any depth (the shared block drops them)
    js(W, "G.alertIds = {A:'s3cr3t-a'}; G.nonce = 'n0nce-1'; G.net.nonces = ['n0nce-2']; G.exp.pushToken = 'tok-1';")
    from_menu(W); send(W, 'A move went wrong'); g2 = got(W, 2); r = RELAY.reports[1] if g2 else {}
    st = r.get('state') or {}; g = st.get('game') or {}; dump = json.dumps(st)
    ok(g2 and st.get('screen') == 'game' and g.get('gid') == js(W, 'return G.gid') and g.get('role') == 'local' and len(g.get('moves', [])) == js(W, 'return G.moves.length') >= 2
       and (st.get('now') or {}).get('hash') == js(W, 'return P.stateHash(S)'), 'report: from a game, its saved record goes with it %s' % [st.get('screen'), g.get('gid'), len(g.get('moves', []))])
    ok(g2 and all(k not in dump for k in ('alertIds', 'nonce', 'pushToken', 's3cr3t', 'n0nce', 'tok-1')) and (g.get('net') or {}).get('internet') is False, 'report: no seat or alert secrets in the state, at any depth %s' % [k for k in ('alertIds', 'nonce', 'pushToken') if k in dump])
    js(W, "delete G.alertIds; delete G.nonce; delete G.net.nonces; delete G.exp.pushToken;")
    gone(W)
    from_menu(W); W.locator('#report-sheet input.st').uncheck(); send(W, 'No game please'); g3 = got(W, 3)
    ok(g3 and RELAY.reports[2].get('state') is None and RELAY.reports[2].get('text') == 'No game please', 'report: unticked, no game goes')
    gone(W)
    ok(not W.errs, 'report: no page errors so far %s' % W.errs[:3])
    W.evaluate('() => setTimeout(() => { throw new Error("boom in a test"); })'); W.wait_for_timeout(300)
    from_menu(W); send(W, 'After an error'); g4 = got(W, 4)
    ok(g4 and any('boom in a test' in e for e in RELAY.reports[3].get('errors', [])), 'report: recent errors go with it')
    gone(W)
    # keys typed into the sheet stay in it
    SIG = 'return [G.moves.length, S.v, P.stateHash(S), JSON.stringify(ui.sel), JSON.stringify(ui.gsel), ui.sheet, ui.home]'
    before = js(W, SIG)
    from_menu(W); W.locator('#report-sheet textarea').click()
    for k in ['t', 'a', 'k', 'e', 'Space', 'Enter', '1', 'Backspace', 'ArrowLeft', 'u']: W.keyboard.press(k)
    typed = W.locator('#report-sheet textarea').input_value()
    ok(typed == 'take u\n', 'report: typing in the sheet stays in the sheet %r' % typed)
    W.keyboard.press('Escape')
    ok(js(W, SIG) == before, 'report: and the game is as it was %s' % [before, js(W, SIG)])
    # an older relay (no /report yet): kept, never "Sent"; one that says it isn't a report: refused and dropped
    RELAY.report_status = 404
    from_menu(W); send(W, 'An old relay')
    ok(says(W, 'Kept on this device') and len(queue(W)) == 1 and len(RELAY.reports) == 4, 'report: a relay without /report: kept, not "Sent" (%s)' % say(W))
    gone(W)
    RELAY.report_status = 400
    from_menu(W); send(W, 'Not a report')
    ok(says(W, 'refused') and queue(W) == [], 'report: refused as not a report: dropped, and it says so (%s)' % say(W))
    RELAY.report_status = 0
    gone(W)
    # no internet: kept on the device, sent by itself on the next load once it is back
    RELAY.go_down()
    from_menu(W); send(W, 'Sent while offline')
    ok(says(W, 'Kept on this device') and len(RELAY.reports) == 4 and len(queue(W)) == 1, 'report: offline, it is kept (%s)' % say(W))
    gone(W)
    RELAY.come_up(); W.reload(); W.wait_for_function('() => window.__NC && window.__NC.S'); g5 = got(W, 5, 12)
    ok(g5 and RELAY.reports[4].get('text') == 'Sent while offline' and queue(W) == [], 'report: back online, it goes by itself %s' % [x.get('text') for x in RELAY.reports])
    ok(not W.errs, 'report: website, no unexpected page errors %s' % W.errs[:3])
    cW.close()

    # ----- a table device has it in its menu
    cH, H = device('rhost'); H.fill('#myname', 'Ben')
    H.click('#homealerts'); H.click('.scrim [data-act=talerts]'); clear(H); H.keyboard.press('Escape')      # turn alerts on, as a player would
    key = json.loads(H.evaluate("() => localStorage.getItem('cairns.prefs')"))['alertKey']
    H.click('[data-act=hostnet]'); clear(H); code = H.evaluate('() => window.__NC.G.gid')
    cT, T = device('rtable', w=1180, h=820); table_join(T, code); clear(T)
    T.click('header [data-act=menu]'); ok(T.locator('.scrim [data-act=report]').count() == 1, "report: the table device's menu has the button")
    T.click('.scrim [data-act=report]'); T.wait_for_selector('#report-sheet textarea', timeout=3000)
    ok(not js(T, 'return ui.sheet'), 'report: table, the menu closes, the sheet opens')
    send(T, 'From the table'); g6 = got(T, 6); r = RELAY.reports[5] if g6 else {}
    st = r.get('state') or {}
    ok(g6 and st.get('screen') == 'table' and (st.get('game') or {}).get('table') is True and (st.get('game') or {}).get('gid') == code, 'report: table, its record goes with it %s' % [st.get('screen')])
    # the host, alerts on: its own key went with the invite, and another player's arrives; neither goes with a report
    ok(js(H, 'return G.sentA') == key and len(key) == 9, 'report: host, alerts on, its key was announced (%s)' % js(H, 'return G.sentA'))
    js(H, "G.alert.B = 'zzk3yb0th'")
    from_menu(H); send(H, 'Alerts went wrong'); g7 = got(H, 7); r = RELAY.reports[6] if g7 else {}
    st = r.get('state') or {}; dump = json.dumps(st); gm = st.get('game') or {}
    ok(g7 and key not in dump and 'zzk3yb0th' not in dump and gm.get('alert') == {'B': 'set'} and gm.get('sentA') == 'set' and (st.get('prefs') or {}).get('alerts') is True,
       'report: host, no alert key goes, only that there is one %s' % [gm.get('alert'), gm.get('sentA'), key in dump])
    ok(not H.errs and not T.errs, 'report: host and table, no unexpected page errors %s' % (H.errs[:2] + T.errs[:2]))
    cH.close(); cT.close()

    # ----- in the app: the app takes the picture and sends it (op snap, then op report)
    cA, A = device('rapp', app=True)
    A.click('.home [data-act=report]')
    ok(until(A, 'window.__sent.some(m => m[1].op === "snap")', 3), 'report: app, the app is asked for a picture of the screen')
    A.evaluate('() => window.__reportSnapped("data:image/jpeg;base64,/9j/4AAQ")')
    A.wait_for_selector('#report-sheet input.sh', timeout=3000)
    ok(A.locator('#report-sheet input[type=file]').count() == 0, 'report: app, no file box, a picture box instead')
    A.locator('#report-sheet textarea').fill('From the app'); A.locator('#report-sheet .go').click()
    ok(until(A, 'window.__sent.some(m => m[1].op === "report")', 3), 'report: app, the report is handed to the app')
    m = ([x[1] for x in A.evaluate('() => window.__sent') if x[1].get('op') == 'report'] or [{}])[0]; rep = m.get('report') or {}
    ok(rep.get('game') == 'ninecairns' and rep.get('text') == 'From the app' and m.get('shot') is True and rep.get('where') == 'app', 'report: app, the game, the words and the picture asked for')
    A.wait_for_timeout(300); ok(len(RELAY.reports) == 7, 'report: app, nothing went to the relay from the page (%d)' % len(RELAY.reports))
    A.evaluate('() => window.__reportDone({sent: true})')
    ok(says(A, 'Sent', 3), 'report: app, the app says sent, and so does the sheet')
    ok(not A.errs, 'report: app, no unexpected page errors %s' % A.errs[:3])
    cA.close()

    # ----- in the app the tutorial opens with the first game: with the report sheet up it waits, then opens on its first page
    cF, F = device('rtut', app=True, fresh=True)
    F.click('[data-act=hostnet]')
    ok(until(F, "window.__NC.ui.sheet && window.__NC.ui.sheet.k === 'primer'", 3), 'report: app, hosting a first game opens the tutorial')
    F.evaluate("() => { const p = JSON.parse(localStorage.getItem('cairns.prefs')); p.seen = {}; p.coach = true; localStorage.setItem('cairns.prefs', JSON.stringify(p)); }")
    F.reload()
    # the game opens again and the tutorial is due 0.7 s later: the menu is opened at once, then Report a problem
    F.wait_for_function("() => { const N = window.__NC; if (!N || !N.S) return false; const b = document.querySelector('header [data-act=menu]'); if (b) b.click(); return !!b; }")
    F.click('.scrim [data-act=report]')
    ok(until(F, 'window.__sent.some(m => m[1].op === "snap")', 3), 'report: app tutorial, the report sheet is opening')
    F.evaluate('() => window.__reportSnapped(null)'); F.wait_for_selector('#report-sheet textarea', timeout=3000)
    F.wait_for_timeout(1800)
    ok(sheet(F).count() == 1 and js(F, 'return ui.sheet') is None and not F.evaluate("() => JSON.parse(localStorage.getItem('cairns.prefs')).seen.primer"), 'report: app tutorial, it does not open behind the report sheet (%s)' % js(F, 'return ui.sheet'))
    F.click('#report-sheet .no')
    ok(until(F, "window.__NC.ui.sheet && window.__NC.ui.sheet.k === 'primer' && !window.__NC.ui.sheet.n", 4) and sheet(F).count() == 0, 'report: app tutorial, once the sheet is closed, the tutorial opens on its first page (%s)' % js(F, 'return ui.sheet'))
    ok(not F.errs, 'report: app tutorial, no unexpected page errors %s' % F.errs[:3])
    cF.close()

SECTIONS = [('engine', t_engine), ('local', t_local), ('online', t_online), ('upgrade', t_upgrade), ('homealerts', t_homealerts), ('link', t_link), ('relay', t_relay), ('seat', t_seat), ('table', t_table), ('races', t_races), ('onephone', t_onephone), ('appdelete', t_appdelete), ('appname', t_appname), ('report', t_report), ('sound', t_sound)]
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
