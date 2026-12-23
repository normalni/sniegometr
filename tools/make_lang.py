#!/usr/bin/env python3
"""Build the English page from a Polish one (Alps or PL/CZ/SK, after make_region.py).

    python3 tools/make_lang.py site/immersive.html site/immersive-en.html
    python3 tools/make_lang.py site/immersive-pcs.html site/immersive-pcs-en.html

Every phrase is replaced as an exact string. A phrase marked REQUIRED must be found, so a
change to the Polish page that breaks the translation stops the deploy instead of shipping
a half-Polish page. Phrases that exist on one region only are optional.
"""
import re
import sys
from pathlib import Path

REQ, OPT = 1, 0

# (polish, english, required) - longer phrases first where one contains another
PHRASES = [
    ('aria-label="Legenda mapy"><span><i></i>ośrodek narciarski</span><span><i class="s"></i>stacja pomiarowa</span>', 'aria-label="Map legend"><span><i></i>ski resort</span><span><i class="s"></i>weather station</span>', REQ),
    # document
    ('<html lang="pl">', '<html lang="en">', REQ),
    ('SNOWBUDDY – raport śniegowy: Alpy', 'SNOWBUDDY – snow report: the Alps', OPT),
    ('SNOWBUDDY – raport śniegowy: Polska, Czechy, Słowacja', 'SNOWBUDDY – snow report: Poland, Czechia, Slovakia', OPT),
    ('Gdzie spadł śnieg w Alpach? Świeży śnieg z ostatnich 24 h, prognoza na 7 dni i zagrożenie lawinowe w ośrodkach narciarskich na mapie 3D.',
     'Where did it snow in the Alps? Fresh snow in the last 24 h, the 7-day forecast and avalanche danger for ski resorts on a 3D map.', OPT),
    ('Gdzie spadł śnieg w Polsce, Czechach i na Słowacji? Świeży śnieg z ostatnich 24 h i prognoza na 7 dni w ośrodkach narciarskich na mapie 3D.',
     'Where did it snow in Poland, Czechia and Slovakia? Fresh snow in the last 24 h and the 7-day forecast for ski resorts on a 3D map.', OPT),
    ('<meta property="og:locale" content="pl_PL">', '<meta property="og:locale" content="en_GB">', REQ),
    ('-pl.jpg"', '-en.jpg"', REQ),
    ('Śniegometr is a Polish-language snow report for', 'SNOWBUDDY is a snow report for', REQ),
    ("toLocaleDateString('pl-PL'", "toLocaleDateString('en-GB'", REQ),
    ("toLocaleString('pl-PL'", "toLocaleString('en-GB'", REQ),
    (".toFixed(1).replace('.',',')", ".toFixed(1)", REQ),
    ("DAY=['nd','pn','wt','śr','cz','pt','sb']", "DAY=['Sun','Mon','Tue','Wed','Thu','Fri','Sat']", REQ),
    ('Pobieram dane…', 'Loading data…', REQ),
    # rankings and summary
    ('Top śniegu dziś <small>gdzie sypnęło najwięcej w ostatnie 24h?</small>', 'Top snow today <small>where did it snow most in the last 24 h?</small>', REQ),
    ('Top ostatni tydzień <small class="sw">według <button type="button" data-w="c" aria-pressed="true">krajów</button> / <button type="button" data-w="r" aria-pressed="false">ośrodków</button></small><small class="nw" hidden>średni opad dziś według krajów</small>',
     'Top last week <small class="sw">by <button type="button" data-w="c" aria-pressed="true">country</button> / <button type="button" data-w="r" aria-pressed="false">resort</button></small><small class="nw" hidden>average snowfall today by country</small>', REQ),
    ('Top najbliższy tydzień <small>prognozowany opad</small>', 'Top next week <small>forecast snowfall</small>', REQ),
    ('<small>cm</small>', '<small>cm</small>', REQ),
    (' z ${K.length} ośrodków zanotowało dziś świeży śnieg.', ' of ${K.length} resorts had fresh snow today.', REQ),
    ('Najgrubsza pokrywa na szczycie to ', 'The deepest snow on a summit is ', REQ),
    ('z opadem</div>', 'with snowfall</div>', REQ),
    ("'W ostatnich 24 h nigdzie nie spadł śnieg.'", "'No snow anywhere in the last 24 h.'", REQ),
    ("'Brak danych. Spróbuj za chwilę.'", "'No data. Please try again shortly.'", REQ),
    (': suma opadu z ostatnich 7 dni (model)', ': snowfall over the last 7 days (model)', REQ),
    (': prognozowana suma opadu na 7 dni (model)', ': forecast snowfall for the next 7 days (model)', REQ),
    ('Średnia suma opadu z ostatnich 7 dni, ${d.of} ośrodków, śnieg w ${d.n} z nich', 'Average snowfall over the last 7 days, ${d.of} resorts, snow at ${d.n} of them', REQ),
    ('Średnia z ${d.of} ośrodków na liście, opad w ${d.n} z nich', 'Average of ${d.of} resorts, snowfall at ${d.n} of them', REQ),
    # sources of the numbers
    ("KIND={om:'model Open-Meteo',slf:'model SLF',est:'szacunek ze stacji',modelled:'model SLF',", "KIND={om:'Open-Meteo model',slf:'SLF model',est:'station estimate',modelled:'SLF model',", REQ),
    ("estimated:'szacunek GeoSphere'", "estimated:'GeoSphere estimate'", OPT),
    ("estimated:'szacunek z pomiaru'", "estimated:'estimate from measurement'", OPT),
    ("KS={om:'Open-Meteo',slf:'SLF',est:'stacja'}", "KS={om:'Open-Meteo',slf:'SLF',est:'station'}", REQ),
    ("'model MeteoSwiss ICON-CH1 (1 km)'", "'MeteoSwiss ICON-CH1 model (1 km)'", REQ),
    # resort and station card
    ('aria-label="Zamknij"', 'aria-label="Close"', REQ),
    ("L=['niebieskie','czerwone','czarne']", "L=['blue','red','black']", REQ),
    ('data-t="Trasy zjazdowe: ', 'data-t="Ski runs: ', REQ),
    ("PTH=['Najwięcej tras niebieskich','Najwięcej tras czerwonych','Najwięcej tras czarnych']", "PTH=['Most blue runs','Most red runs','Most black runs']", REQ),
    ('aria-label="Trasy zjazdowe ', 'aria-label="Ski runs ', REQ),
    ("AVL=['','niskie','umiarkowane','znaczne','duże','bardzo duże']", "AVL=['','low','moderate','considerable','high','very high']", REQ),
    ('title="Stopień ${x.v}: ', 'title="Level ${x.v}: ', REQ),
    ('brak komunikatu', 'no bulletin', REQ),
    ('Zagrożenie lawinowe <i>', 'Avalanche danger <i>', REQ),
    ("[k(0),'dziś'],[k(1),'jutro']", "[k(0),'today'],[k(1),'tomorrow']", REQ),
    ('świeżego śniegu w 24 h', 'fresh snow in 24 h', REQ),
    ("'Pokrywa na stacji <i>(pomiar)</i>':'Pokrywa na szczycie <i>(model)</i>'", "'Snow depth at station <i>(measured)</i>':'Snow depth on summit <i>(model)</i>'", REQ),
    ('Temperatura <i>(model)</i>', 'Temperature <i>(model)</i>', REQ),
    ('Wysokość szczytu', 'Summit elevation', REQ),
    ('Stacja ${Math.round(r.st.km)} km stąd', 'Station ${Math.round(r.st.km)} km away', REQ),
    ('Pokrywa <i>(pomiar)</i>', 'Snow depth <i>(measured)</i>', REQ),
    ('<dt>Wysokość</dt>', '<dt>Elevation</dt>', REQ),
    ('<dt>Źródło</dt><dd>Stacja ', '<dt>Source</dt><dd>Station ', REQ),
    ("${i?DAY[new Date(t+'T12:00:00Z').getUTCDay()]:'dziś'}", "${i?DAY[new Date(t+'T12:00:00Z').getUTCDay()]:'today'}", REQ),
    ('Prognoza na 7 dni dla wysokości szczytu: opad śniegu (cm), temperatura max i min.', '7-day forecast at summit elevation: snowfall (cm), max and min temperature.', REQ),
    ('stacja pomiarowa', 'weather station', REQ),
    # status line
    ("'Stacje: '", "'Stations: '", REQ),
    ('Dane ze stacji są nieaktualne (', 'Station data is out of date (', REQ),
    (') i zostały pominięte.', ') and was left out.', REQ),
    ('Brak danych ze stacji.', 'No station data.', REQ),
    ('Model zapasowy (MET Norway): tylko prognoza, bez opadu z ostatnich 24 h.', 'Backup model (MET Norway): forecast only, no snowfall for the last 24 h.', REQ),
    ("'Model: ostatni odczyt '", "'Model: last reading '", REQ),
    (' (źródło chwilowo niedostępne)', ' (source temporarily unavailable)', REQ),
    ('Model nie odświeżył się, ostatni odczyt ', 'The model did not update, last reading ', REQ),
    ('Brak danych z modelu.', 'No model data.', REQ),
    # map, controls, menus
    ('aria-label="Mapa opadów w Alpach"', 'aria-label="Snowfall map of the Alps"', OPT),
    ('aria-label="Mapa opadów w Polsce, Czechach i na Słowacji"', 'aria-label="Snowfall map of Poland, Czechia and Slovakia"', OPT),
    ('Przewiń, by przybliżyć · kliknij ośrodek, by zobaczyć więcej', 'Scroll to zoom · click a resort for details', REQ),
    ('Rozsuń palce, by przybliżyć · dotknij ośrodka, by zobaczyć więcej', 'Pinch to zoom · tap a resort for details', REQ),
    ('Przeciągnij, by obracać · przewiń, by przybliżyć · kliknij ośrodek, by zobaczyć więcej', 'Drag to rotate · scroll to zoom · click a resort for details', REQ),
    ('Przesuń palcem, by obracać · rozsuń palce, by przybliżyć · dotknij ośrodka', 'Swipe to rotate · pinch to zoom · tap a resort', REQ),
    ('aria-label="Filtr krajów"', 'aria-label="Country filter"', REQ),
    ('>dostosuj mapę<', '>adjust map<', REQ),
    ('aria-label="Przybliż"', 'aria-label="Zoom in"', REQ),
    ('aria-label="Oddal"', 'aria-label="Zoom out"', REQ),
    ('<button data-z="0">całe Alpy</button>', '<button data-z="0">all Alps</button>', OPT),
    ('<button data-z="0">cały region</button>', '<button data-z="0">whole region</button>', OPT),
    ('placeholder="znajdź ośrodek"', 'placeholder="find a resort"', REQ),
    ('aria-label="Szukaj ośrodka lub stacji"', 'aria-label="Search resorts and stations"', REQ),
    ('aria-label="Wyniki wyszukiwania"', 'aria-label="Search results"', REQ),
    ("'<li class=\"none\">Brak wyników</li>'", "'<li class=\"none\">No results</li>'", REQ),
    ('<div class="fh">Pokaż kraje</div>', '<div class="fh">Show countries</div>', REQ),
    ('data-a="all">Wszystkie</button>', 'data-a="all">All</button>', REQ),
    ('data-a="none">Żaden</button>', 'data-a="none">None</button>', REQ),
    ("'<div class=\"fh lgh\">Pokaż na mapie</div>'", "'<div class=\"fh lgh\">Show on map</div>'", REQ),
    ("['r','ośrodki narciarskie','']", "['r','ski resorts','']", REQ),
    ("['s','stacje pomiarowe',' s']", "['s','weather stations',' s']", REQ),
    ('aria-label="Zmień region"><p>Zmień region:</p>', 'aria-label="Change region"><p>Change region:</p>', REQ),
    ('Austria, Włochy,<br>Szwajcaria, Francja, Niemcy', 'Austria, Italy,<br>Switzerland, France, Germany', REQ),
    ('Polska, Czechy,<br>Słowacja', 'Poland, Czechia,<br>Slovakia', REQ),
    ("b.textContent='zmień region'", "b.textContent='change region'", REQ),
    ("p.setAttribute('aria-label','Zmień region')", "p.setAttribute('aria-label','Change region')", REQ),
    # lift counts on the resort card
    ("LF=[['gondola','gondole','gondoli'],['krzesło','krzesła','krzeseł'],['orczyk','orczyki','orczyków']]", "LF=[['gondola','gondolas','gondolas'],['chairlift','chairlifts','chairlifts'],['drag lift','drag lifts','drag lifts']]", REQ),
    ('Dane: <a', 'Data: <a', REQ),
    (', lawiny: <a', ', avalanches: <a', REQ),
    # countries: card / list names and map labels
    ("['Francja',", "['France',", OPT), ("['Szwajcaria',", "['Switzerland',", OPT), ("['Włochy',", "['Italy',", OPT),
    ("['Niemcy',", "['Germany',", OPT), ("['Słowenia',", "['Slovenia',", OPT), ("['Polska',", "['Poland',", OPT),
    ("['Czechy',", "['Czechia',", OPT), ("['Słowacja',", "['Slovakia',", OPT),
    ('>FRANCJA</text>', '>FRANCE</text>', OPT), ('>SZWAJCARIA</text>', '>SWITZERLAND</text>', OPT), ('>WŁOCHY</text>', '>ITALY</text>', OPT),
    ('>NIEMCY</text>', '>GERMANY</text>', OPT), ('>SŁOWENIA</text>', '>SLOVENIA</text>', OPT), ('>POLSKA</text>', '>POLAND</text>', OPT),
    ('>CZECHY</text>', '>CZECHIA</text>', OPT), ('>SŁOWACJA</text>', '>SLOVAKIA</text>', OPT),
]

# Polish exonyms of resort regions (third field of the resort table)
REGIONS = {
    'Bawaria': 'Bavaria', 'Górna Austria': 'Upper Austria', 'Berno': 'Bern', 'Górna Kraina': 'Upper Carniola', 'Karyntia': 'Carinthia', 'Lombardia': 'Lombardy',
    'Piemont': 'Piedmont', 'Styria': 'Styria', 'Trydent': 'Trentino', 'Tyrol Płd.': 'South Tyrol', 'Wenecja Euganejska': 'Veneto',
    'Bańska Bystrzyca': 'Banská Bystrica', 'Czechy Płd.': 'South Bohemia', 'Dolny Śląsk': 'Lower Silesia', 'Karlowe Wary': 'Karlovy Vary',
    'Koszyce': 'Košice', 'Małopolska': 'Lesser Poland', 'Morawy': 'Moravia', 'Ołomuniec': 'Olomouc', 'Pilzno': 'Plzeň',
    'Podkarpacie': 'Subcarpathia', 'Preszów': 'Prešov', 'Trenczyn': 'Trenčín', 'Ujście': 'Ústí', 'Zlin': 'Zlín', 'Śląsk': 'Silesia',
    'Żylina': 'Žilina',
}


def main(src, dst):
    s = Path(src).read_text(encoding='utf-8')
    missing = []
    for pl, en, req in PHRASES:
        n = s.count(pl)
        if n == 0 and req:
            missing.append(pl)
        s = s.replace(pl, en)
    if missing:
        sys.exit('make_lang: not found:\n  ' + '\n  '.join(m[:100] for m in missing))

    # resort table: translate region names
    i = s.index('const R=`') + len('const R=`')
    j = s.index('`.trim()', i)
    rows = []
    for line in s[i:j].split('\n'):
        f = line.split('|')
        if len(f) > 2:
            f[2] = REGIONS.get(f[2], f[2])
        rows.append('|'.join(f))
    s = s[:i] + '\n'.join(rows) + s[j:]

    # links: region switcher points to the English pages; language menu marks EN as current
    s = re.sub(r'(<a (?:class="on" )?data-r="alps" href=")immersive\.html"', r'\1immersive-en.html"', s)
    s = re.sub(r'(<a (?:class="on" )?data-r="pcs" href=")immersive-pcs\.html"', r'\1immersive-pcs-en.html"', s)
    s, n = re.subn(r'<nav id="lang" aria-label="Język / Language"><a class="on" href="([^"]+)" hreflang="pl" lang="pl" aria-current="page">PL</a><a href="([^"]+)" hreflang="en" lang="en">EN</a></nav>',
                   r'<nav id="lang" aria-label="Język / Language"><a href="\1" hreflang="pl" lang="pl">PL</a><a class="on" href="\2" hreflang="en" lang="en" aria-current="page">EN</a></nav>', s)
    if n != 1:
        sys.exit('make_lang: language menu not found')

    # page head: this page's own address (the PL/EN alternates stay as they are)
    to_en = lambda m: m.group(1) + ('immersive-en.html' if m.group(2) == '' else m.group(2).replace('.html', '-en.html')) + '">'
    for tag in (r'(<link rel="canonical" href="https://snowbuddy\.eu/)([^"]*)">', r'(<meta property="og:url" content="https://snowbuddy\.eu/)([^"]*)">'):
        s, n = re.subn(tag, to_en, s)
        if n != 1:
            sys.exit('make_lang: page address not found: ' + tag)
    if not re.search(r'<title>SNOWBUDDY – snow report: ', s):
        sys.exit('make_lang: page title not translated')

    left = sorted(set(re.findall(r'[^\x00-\x7f]*[ąćęłńśźżĄĆĘŁŃŚŹŻ][^\s<>"\'`]*', s)))
    Path(dst).write_text(s, encoding='utf-8')
    print(f'make_lang: wrote {dst} ({len(s)} bytes); Polish letters left: {len(left)}')


if __name__ == '__main__':
    main(*sys.argv[1:3])
