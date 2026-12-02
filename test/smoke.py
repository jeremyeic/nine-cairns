import sys, os; sys.path.insert(0, os.path.dirname(__file__))
from harness import *
OUT = sys.argv[1]
errors = []
srv = start_server()
with sync_playwright() as pw:
    b = pw.chromium.launch()
    ctx, page = new_phone(pw, b, srv, 'A', errors)
    page.screenshot(path=OUT + '/s0_primer.png')
    page.click('[data-act=close]')
    page.fill('#myname', 'Ana')
    page.click('[data-act=local]')
    page.wait_for_timeout(300)
    page.screenshot(path=OUT + '/s1_start.png', full_page=True)
    # play a few moves through the UI
    for k in range(6):
        for sel in ['[data-act=gateok]', '.toast [data-act=toastok]', '.recap[data-act=recapok]']:
            if page.query_selector(sel): page.click(sel)
        info = page.evaluate('() => { const {S,E}=window.__NC; return {L:E.legal(S), phase:S.phase}; }')
        L = info['L']
        m = next((x for x in L if x['type']=='play' and x['c']<60), L[0])
        if m['type'] == 'play':
            page.click('#hand [data-c="%d"]' % m['c']); page.click('.zone.can[data-f="%d"]' % m['f'])
        elif m['type'] == 'draw':
            page.click('.turnbar [data-act=draw][data-d=%s]' % m['d'])
        page.wait_for_timeout(250)
    for sel in ['[data-act=gateok]', '.toast [data-act=toastok]', '.recap[data-act=recapok]']:
        if page.query_selector(sel): page.click(sel)
    page.wait_for_timeout(300)
    page.screenshot(path=OUT + '/s2_mid.png')
    page.click('.cairn[data-f="0"]'); page.wait_for_timeout(200)
    page.screenshot(path=OUT + '/s3_cairn.png')
print('\n'.join(errors) or 'no errors')
