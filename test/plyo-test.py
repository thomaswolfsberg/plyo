#!/usr/bin/env python3
"""Fast test for Plyo. Kører appen i en rigtig Chrome og sammenligner tallene på skærmen
med en uafhængig udregning direkte fra backup-filen.

Brug:  python3 test/plyo-test.py [backup.json]
Uden backup bruges et indbygget testsæt. Ret testsættet, ikke appen, hvis testen er forkert.
Kræver: python-playwright og Chrome (/usr/bin/google-chrome)."""
import json, sys, threading, functools, datetime, re, copy
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parent.parent
EXPECT_VERSION = '1.1.2'
KEY = 'plyo.v1'
# Uafhængig kopi af øvelseskataloget (id: kropsdel, pr. ben, mål). Skal holdes i takt med appen.
DEF = {'cmj': ('ben', 0, 'height'), 'pogo': ('ben', 0, None), 'lat': ('ben', 0, None), 'box': ('ben', 0, 'height'),
       'broad': ('ben', 0, 'distance'), 'tuck': ('ben', 0, None), 'skater': ('ben', 1, 'distance'), 'hurdle': ('ben', 0, 'height'),
       'depth': ('ben', 0, 'height'), 'bound': ('ben', 0, 'distance'), 'slhop': ('ben', 1, 'distance'),
       'mbchest': ('overkrop', 0, 'distance'), 'mbslam': ('overkrop', 0, None), 'pushup': ('overkrop', 0, None)}
NAMES = {'cmj': 'Countermovement jump', 'pogo': 'Pogo hop', 'lat': 'Sidehop over linje', 'box': 'Box jump', 'broad': 'Længdespring',
         'tuck': 'Tuck jump', 'skater': 'Skater jump', 'hurdle': 'Hækkehop', 'depth': 'Depth jump', 'bound': 'Bounding', 'slhop': 'Etbens-hop',
         'mbchest': 'Medicinbold brystkast', 'mbslam': 'Medicinbold slam', 'pushup': 'Plyo armstrække'}

def js_num(x):
    """Som JavaScripts +x: hele strengen skal være et tal, ellers 0 (appen bruger +s.r||0)."""
    try: v = float(str(x).strip()) if str(x).strip() not in ('', 'inf', '-inf', 'nan', 'infinity', '-infinity') else 0
    except ValueError: v = 0
    return v if v == v else 0
def js_parsefloat(x):
    """Som JavaScripts parseFloat: læser det tal, strengen starter med ('45 cm' → 45)."""
    m = re.match(r'\s*([+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?)', str(x if x is not None else ''))
    return float(m.group(1)) if m else float('nan')

results = []
def check(name, ok, detail=''):
    results.append((ok, name, detail))
    print(('OK    ' if ok else 'FEJL  ') + name + ('' if ok else f'  → {detail}'))

def iso(d): return d.isoformat()
TODAY = datetime.date.today()
MON = TODAY - datetime.timedelta(days=TODAY.weekday())

def fixture():
    d = lambda n: iso(TODAY - datetime.timedelta(days=n))
    S = lambda ex, reps, v='', **k: {'ex': ex, 'sets': [{'r': r, 'v': v, **k} for r in reps]}
    return {'sessions': [
        {'id': 'a', 'date': iso(TODAY), 'items': [S('pogo', [10, 10]), S('skater', [6, 6], '180'), S('mbchest', [6, 6], '540')], 'rpe': 7, 'note': ''},
        {'id': 'b', 'date': iso(MON) if TODAY != MON else d(9), 'items': [S('c1', [5, 5]), S('c2', [4])], 'rpe': None, 'note': 'to sessioner samme dag'},
        {'id': 'c', 'date': d(9), 'items': [S('depth', [5, 5], '45'), S('box', [5], '70'), S('pushup', [8])], 'rpe': 8, 'note': 'gammelt format: depth uden faldhøjde'},
        {'id': 'd', 'date': d(20), 'items': [S('broad', [5], '231'), S('slhop', [4, 4], '150')], 'rpe': 6, 'note': '<b>escape-test</b>', 'sample': True},
    ], 'custom': [
        {'id': 'c1', 'name': 'Trappehop', 'cat': 'ben', 'lvl': 2, 'metric': None, 'side': True},
        {'id': 'c2', 'name': 'Klapsprings-armstræk', 'cat': 'overkrop', 'lvl': 2, 'metric': None, 'side': False}],
     'level': 'oevet', 'draft': None}

def expected(B):
    cat = {k: v for k, v in DEF.items()}
    names = dict(NAMES)
    for c in B.get('custom', []): cat[c['id']] = (c['cat'], 1 if c.get('side') else 0, c.get('metric')); names[c['id']] = c['name']
    def split(s):
        f = u = 0
        for it in s['items']:
            c, side, _ = cat.get(it['ex'], ('ben', 0, None))
            n = sum(js_num(x.get('r')) for x in it['sets']) * (2 if side else 1)
            if c == 'overkrop': u += n
            else: f += n
        return f, u
    week = [s for s in B['sessions'] if MON <= datetime.date.fromisoformat(s['date']) < MON + datetime.timedelta(days=7)]
    rec = {}
    for s in B['sessions']:
        for it in s['items']:
            if not cat.get(it['ex'], (0, 0, None))[2]: continue
            for x in it['sets']:
                v = js_parsefloat(x.get('v'))
                if v > 0 and v > rec.get(it['ex'], 0): rec[it['ex']] = v
    return {'split': split, 'week_f': sum(split(s)[0] for s in week), 'week_u': sum(split(s)[1] for s in week),
            'all_f': sum(split(s)[0] for s in B['sessions']), 'all_u': sum(split(s)[1] for s in B['sessions']), 'rec': {names.get(k, 'Ukendt øvelse'): v for k, v in rec.items()},
            'last': max(B['sessions'], key=lambda s: s['date']) if B['sessions'] else None}

def serve():
    class Q(SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    h = functools.partial(Q, directory=str(APP))
    srv = ThreadingHTTPServer(('127.0.0.1', 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f'http://127.0.0.1:{srv.server_port}/'

def num(t): return int(re.sub(r'\D', '', t) or 0)
def fmt(n): return str(int(n)) if float(n).is_integer() else str(n)

def main():
    B = json.load(open(sys.argv[1])) if len(sys.argv) > 1 else fixture()
    B.setdefault('custom', []); B['draft'] = None
    E = expected(B)
    print(f'Data: {"backup " + sys.argv[1] if len(sys.argv) > 1 else "indbygget testsæt"} · {len(B["sessions"])} sessioner\n')
    # Ikoner: findes og har de størrelser, manifest.json angiver; apple-touch-icon skal være 180x180
    from PIL import Image
    man = json.load(open(APP / 'manifest.json'))
    for ic in man['icons']:
        w = int(ic['sizes'].split('x')[0]); sz = Image.open(APP / ic['src']).size
        check(f'Ikon {ic["src"]} er {ic["sizes"]}', sz == (w, w), sz)
    sz = Image.open(APP / 'apple-touch-icon.png').size
    check('Ikon apple-touch-icon.png er 180x180', sz == (180, 180), sz)
    srv, url = serve()
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox'])
        ctx = br.new_context(viewport={'width': 360, 'height': 740}, service_workers='allow')
        # Testmiljøet har ikke internet: skrifttyper og favicon besvares tomt, så de ikke giver falske konsolfejl.
        ctx.route(re.compile(r'https://fonts\.(googleapis|gstatic)\.com/.*'), lambda r: r.fulfill(status=200, body='', content_type='text/css'))
        ctx.route(re.compile(r'.*/favicon\.ico$'), lambda r: r.fulfill(status=204, body=''))
        pg = ctx.new_page(); errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.on('console', lambda m: m.type == 'error' and 'favicon' not in m.text and errs.append(m.text))
        # 1) Forbered: data + en fremmed cache og en gammel Plyo-cache
        pg.goto(url + 'manifest.json')
        pg.evaluate("""async ([k,v])=>{localStorage.setItem(k,v);for(const n of ['fremmed-cache','plyo-v1'])await (await caches.open(n)).put('/x-'+n,new Response('x'))}""", [KEY, json.dumps(B)])
        pg.goto(url); pg.wait_for_timeout(300)
        pg.evaluate("navigator.serviceWorker.ready"); pg.wait_for_timeout(500)
        ck = pg.evaluate("caches.keys()")
        check('Offline: caches, der ikke er Plyos, bevares', 'fremmed-cache' in ck, ck)
        check('Offline: gammel Plyo-cache slettes', 'plyo-v1' not in ck, ck)
        check(f'Offline: ny cache plyo-v{EXPECT_VERSION} findes', f'plyo-v{EXPECT_VERSION}' in ck, ck)
        # 2) I dag
        big = num(pg.locator('.big').inner_text())
        check('I dag: ugens fodkontakter', big == E['week_f'], f'skærm {big}, forventet {E["week_f"]}')
        hero = pg.locator('.hero').inner_text()
        bar = pg.locator('.bars .now em').inner_text().strip()
        check('I dag: søjle for denne uge = ugens fodkontakter', num(bar) == E['week_f'], f'søjle {bar!r}, forventet {E["week_f"]}')
        if E['last']:
            lf, lu = E['split'](E['last'])
            same = [s for s in B['sessions'] if s['date'] == E['last']['date']]
            if len(same) == 1:
                want = f'{fmt(lf)} fodkontakter' + (f' + {fmt(lu)} overkrop' if lu else '')
                check('I dag: "Seneste session" viser fodkontakter og overkrop for sig', want in hero, f'{hero!r}, forventet {want!r}')
        if E['week_u']: check('I dag: ugens overkrop vises for sig', f'Overkrop denne uge: {fmt(E["week_u"])}' in hero, hero)
        else: check('I dag: ingen overkroplinje uden overkrop', 'Overkrop denne uge' not in hero, hero)
        # 3) Historik
        pg.click('nav [data-go=historik]')
        top = pg.locator('main p.mute').first.inner_text()
        check('Historik: fodkontakter i alt', f'{fmt(E["all_f"])} fodkontakter i alt' in top, top)
        if E['all_u']: check('Historik: overkrop i alt', f'+ {fmt(E["all_u"])} overkrop' in top, top)
        srt = sorted(B['sessions'], key=lambda s: s['date'], reverse=True)
        shown = [num(t) for t in pg.locator('details summary .num').all_inner_texts()]
        want = [E['split'](s)[0] for s in srt]
        # sessioner på samme dato kan stå i vilkårlig rækkefølge → sammenlign som multisæt
        check('Historik: fodkontakter pr. session', sorted(shown) == sorted(want) and len(shown) == len(want), f'skærm {shown}, forventet {want}')
        check('Historik: tekst escapes (ingen <b> fra note)', pg.locator('details b:text("escape-test")').count() == 0)
        # 4) Fremgang: rekorder
        pg.click('nav [data-go=fremgang]')
        rows = pg.locator('main table tr').all_inner_texts()[1:]
        got = {}
        for r in rows:
            m = re.search(r'([\d.,]+)\s*cm', r)
            if m: got[r.split('\n')[0].strip()] = float(m.group(1).replace(',', '.'))
        check('Fremgang: rekorder pr. øvelse', got == E['rec'], f'skærm {got}, forventet {E["rec"]}')
        # 5) Mere: version, egen øvelse med intensitet
        pg.click('nav [data-go=mere]')
        check(f'Mere: viser Version {EXPECT_VERSION}', pg.locator(f'text=Version {EXPECT_VERSION}').count() == 1)
        pg.fill('#exName', 'Testspring'); pg.select_option('#exLvl', '3'); pg.click('#exForm button')
        st = json.loads(pg.evaluate(f"localStorage.getItem('{KEY}')"))
        c = [x for x in st['custom'] if x['name'] == 'Testspring']
        check('Egen øvelse: intensitet Høj gemmes som 3', bool(c) and c[0]['lvl'] == 3, c)
        old = [x for x in st['custom'] if x['id'] in ('c1', 'c2')]
        if not sys.argv[1:]: check('Eksisterende egne øvelser uændrede', old == fixture()['custom'], old)
        # 5b) Slet egen øvelse: brugt i en session → skjules og beholder kropsdel; ikke brugt → fjernes helt
        usedc = [c for c in B['custom'] if c['cat'] == 'overkrop' and any(it['ex'] == c['id'] for s in B['sessions'] for it in s['items'])]
        if usedc:
            c0 = usedc[0]
            row = pg.locator('main .row', has_text=c0['name']).first
            row.locator('[data-act=delEx]').click(); row.locator('[data-act=delEx]').click()
            st = json.loads(pg.evaluate(f"localStorage.getItem('{KEY}')"))
            kept = [x for x in st['custom'] if x['id'] == c0['id']]
            check('Slet brugt egen overkropsøvelse: beholdes skjult med kropsdel overkrop', len(kept) == 1 and kept[0].get('hidden') is True and kept[0]['cat'] == 'overkrop', kept)
            check('Slet brugt egen øvelse: vises ikke længere under Egne øvelser', pg.locator('main .row', has_text=c0['name']).count() == 0)
            pg.click('nav [data-go=historik]')
            top = pg.locator('main p.mute').first.inner_text()
            check('Slet brugt egen overkropsøvelse: fodkontakter og overkrop i alt uændrede', f'{fmt(E["all_f"])} fodkontakter i alt' in top and (not E['all_u'] or f'+ {fmt(E["all_u"])} overkrop' in top), top)
            check('Slet brugt egen øvelse: navnet vises stadig i Historik', pg.locator('main', has_text=c0['name']).count() == 1 and 'Ukendt øvelse' not in pg.locator('main').text_content())
            pg.click('nav [data-go=mere]')
        else: print('       (springes over: ingen egen overkropsøvelse brugt i data)')
        row = pg.locator('main .row', has_text='Testspring').first
        row.locator('[data-act=delEx]').click(); row.locator('[data-act=delEx]').click()
        st = json.loads(pg.evaluate(f"localStorage.getItem('{KEY}')"))
        check('Slet ubrugt egen øvelse: fjernes helt', not [x for x in st['custom'] if x['name'] == 'Testspring'], st['custom'])
        # 6) Depth jump med faldhøjde og springhøjde
        pg.click('nav [data-go=idag]'); pg.click('[data-act=start],[data-act=resume]')
        pg.click('[data-act=openPick]')
        if usedc: check('Vælg øvelse: skjult egen øvelse står ikke på listen', pg.locator('.sheet', has_text=usedc[0]['name']).count() == 0)
        pg.click('[data-act=add][data-id=depth]')
        pg.fill('[data-f=d][data-j="0"]', '40'); pg.fill('[data-f=v][data-j="0"]', '35,5')
        pg.click('[data-act=openPick]'); pg.click('[data-act=add][data-id=mbslam]')
        top = pg.locator('.sheet .top').inner_text()
        check('Sessionsark: tal er fodkontakter, overkrop for sig', top.split()[1] == '5' and '+ 8 overkrop' in top, top)
        pg.click('[data-act=addSet][data-i="0"]')
        dr = json.loads(pg.evaluate(f"localStorage.getItem('{KEY}')"))['draft']['items'][0]['sets']
        check('Depth jump: nyt sæt starter tomt', dr[1] == {'r': 5, 'v': ''}, dr)
        sw = pg.evaluate("[document.querySelector('.sheet').scrollWidth, document.querySelector('.sheet').clientWidth]")
        check('Telefon 360 px: sessionsark uden vandret scroll', sw[0] <= sw[1], sw)
        pg.click('[data-act=saveS]')
        toast = pg.locator('#toast').inner_text()
        check('Gem: besked viser fodkontakter og overkrop for sig', toast == 'Gemt: 10 fodkontakter + 8 overkrop', toast)
        ss = json.loads(pg.evaluate(f"localStorage.getItem('{KEY}')"))['sessions']
        nw = [s for s in ss if s['id'] not in {x['id'] for x in B['sessions']}]
        check('Depth jump: gemt med d=40 og v=35.5', nw and nw[0]['items'][0]['sets'][0] == {'r': 5, 'v': '35.5', 'd': '40'}, nw)
        pg.click('nav [data-go=historik]'); pg.locator('details', has_text='fra 40 cm').first.locator('summary').click()
        pg.locator('details', has_text='fra 40 cm').first.locator('[data-act=edit]').click()
        check('Redigér: faldhøjde og springhøjde står i felterne', pg.input_value('[data-f=d][data-j="0"]') == '40' and pg.input_value('[data-f=v][data-j="0"]') == '35.5')
        pg.click('[data-act=close]')
        pg.click('nav [data-go=historik]')
        check('Historik: viser "fra 40 cm @ 35.5"', pg.locator('text=fra 40 cm @ 35.5').count() >= 1)
        pg.click('nav [data-go=fremgang]')
        check('Fremgang: depth jump-rekord står som springhøjde', 'cm springhøjde' in pg.locator('main').inner_text())
        # 6b) Igangværende kladde overskrives ikke af Gentag eller Redigér
        dk = pg.evaluate(f"localStorage.getItem('{KEY}')"); d0 = json.loads(dk)['draft']
        check('Kladde findes før test af Gentag/Redigér', bool(d0) and bool(d0.get('items')), d0)
        for act in ['dup', 'edit']:
            pg.click('nav [data-go=historik]')
            other = pg.locator('details', has_not_text='fra 40 cm').first
            other.locator('summary').click(); other.locator(f'[data-act={act}]').click()
            d1 = json.loads(pg.evaluate(f"localStorage.getItem('{KEY}')"))['draft']
            same = d1 and d1['id'] == d0['id'] and d1['items'] == d0['items'] and d1['date'] == d0['date']
            check(f'Kladde: {"Gentag" if act == "dup" else "Redigér"} overskriver ikke den igangværende session', bool(same), d1)
            check(f'Kladde: {"Gentag" if act == "dup" else "Redigér"} åbner den igangværende session med besked', pg.locator('.sheet').count() == 1 and 'gem eller kassér den først' in pg.locator('#toast').inner_text(), pg.locator('#toast').inner_text())
            pg.click('[data-act=close]')
        for v in ['idag', 'historik', 'fremgang', 'mere']:
            pg.click(f'nav [data-go={v}]'); w = pg.evaluate("document.documentElement.scrollWidth")
            check(f'Telefon 360 px: {v} uden vandret scroll', w <= 360, w)
        # 7) Backup ud og ind igen
        dump = pg.evaluate(f"localStorage.getItem('{KEY}')")
        before = json.loads(dump); before['draft'] = None
        pg.click('nav [data-go=mere]'); pg.fill('#imp', json.dumps(before))
        pg.click('[data-act=import]'); pg.click('[data-act=import]')
        after = json.loads(pg.evaluate(f"localStorage.getItem('{KEY}')"))
        check('Backup: gendan giver samme data', after == before, 'forskel')
        # 8) Separat side: tom Historik med kladde, og egen øvelse der kun bruges i kladden
        dr = {'id': 'k1', 'date': iso(TODAY), 'items': [{'ex': 'k2', 'sets': [{'r': 8, 'v': ''}]}], 'rpe': None, 'note': '', 'open': False}
        E2 = {'sessions': [], 'custom': [{'id': 'k2', 'name': 'Kladdekast', 'cat': 'overkrop', 'lvl': 1, 'metric': None, 'side': False}], 'level': 'begynder', 'draft': dr}
        pg.evaluate("([k,v])=>localStorage.setItem(k,v)", [KEY, json.dumps(E2)]); pg.reload(); pg.wait_for_timeout(300)
        pg.click('nav [data-go=historik]'); pg.click('main [data-act=start]')
        d1 = json.loads(pg.evaluate(f"localStorage.getItem('{KEY}')"))['draft']
        check('Kladde: Start fra tom Historik overskriver ikke den igangværende session', d1 and d1['id'] == 'k1' and d1['items'] == dr['items'], d1)
        check('Kladde: Start fra tom Historik åbner den igangværende session med besked', pg.locator('.sheet').count() == 1 and 'gem eller kassér den først' in pg.locator('#toast').inner_text())
        pg.click('[data-act=close]'); pg.click('nav [data-go=mere]')
        row = pg.locator('main .row', has_text='Kladdekast').first
        row.locator('[data-act=delEx]').click(); row.locator('[data-act=delEx]').click()
        cu = json.loads(pg.evaluate(f"localStorage.getItem('{KEY}')"))['custom']
        check('Slet egen øvelse, der kun bruges i kladden: beholdes skjult', len(cu) == 1 and cu[0].get('hidden') is True and cu[0]['cat'] == 'overkrop', cu)
        pg.click('nav [data-go=idag]'); pg.click('[data-act=resume]'); pg.click('[data-act=saveS]')
        toast = pg.locator('#toast').inner_text()
        check('Kladde med skjult overkropsøvelse gemmes som overkrop', toast == 'Gemt: 0 fodkontakter + 8 overkrop', toast)
        check('Ingen fejl i konsollen', not errs, errs)
        br.close()
    srv.shutdown()
    bad = [r for r in results if not r[0]]
    print(f'\n{len(results) - len(bad)} af {len(results)} test bestået.' + (' TESTEN FEJLEDE.' if bad else ''))
    sys.exit(1 if bad else 0)

if __name__ == '__main__': main()
