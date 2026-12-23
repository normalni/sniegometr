#!/usr/bin/env python3
"""Build the Poland / Czechia / Slovakia page from the Alpine page.

    python3 tools/make_region.py sniegometr-immersive.html site/immersive-pcs.html

The Alpine page (sniegometr-immersive.html) is the only hand-edited page. This script swaps in
the region's resort list, countries, map outline, terrain and data file, so every design change
made to the Alpine page reaches this page on the next deploy. Each swap must match exactly once:
if the Alpine page changes in a way that breaks a swap, the script stops and names the swap.

Region assets in regions/pcs/:
  resorts.txt    name|country|region|lat|lon|summit m|blue|red|black piste km|gondolas.chairlifts.drag lifts
                 (piste km and lifts from OpenSkiMap / OpenStreetMap, ODbL; lifts via tools/lift_counts.py)
  heightmap.png  terrain, lon 12–23 E, lat 51.2–48.3 N (Web Mercator), 8-bit, sqrt-encoded up to 2700 m
                 (AWS Terrain Tiles / Mapzen terrarium, zoom 8)
  world.svg      country outlines (Natural Earth 1:10m) projected like the map, plus country names
"""
import shutil
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REG = ROOT / 'regions' / 'pcs'

LON0, LAT0 = 12.0, 51.2           # map origin (top left); the Alps use 4.5, 48.5
LON1, LAT1 = 23.0, 48.3           # far corner of the terrain


def main(src, dst):
    s = Path(src).read_text(encoding='utf-8')

    def swap(old, new, count=1):
        nonlocal s
        n = s.count(old)
        if n != count:
            sys.exit(f'make_region: expected {count}x, found {n}x: {old[:90]!r}')
        s = s.replace(old, new)

    def swap_re(pattern, new):
        nonlocal s
        s, n = re.subn(pattern, lambda m: new, s, count=1, flags=re.S)
        if n != 1:
            sys.exit(f'make_region: pattern not found: {pattern[:90]!r}')

    # resorts and countries
    resorts = (REG / 'resorts.txt').read_text(encoding='utf-8').strip()
    swap_re(r'const R=`.*?`\.trim\(\)', 'const R=`' + resorts + '\n`.trim()')
    swap_re(r'const C=\{.*?\};\n', "const C={PL:['Polska','#fff 50%,#dc143c 0'],"
            "CZ:['Czechy','90deg,#11457e 34%,transparent 0),linear-gradient(#fff 50%,#d7141a 0'],"
            "SK:['Słowacja','#fff 33%,#0b4ea2 0 66%,#ee1c25 0']};\n")

    # projection origin, used by the 2D map, the stations and the 3D terrain
    swap('(16.6-4.5)*130', f'({LON1}-{LON0})*130')
    swap('PY0=(MX(48.5)-MX(48.6))*130,PY1=(MX(48.5)-MX(43.4))*130', f'PY0=0,PY1=(MX({LAT0})-MX({LAT1}))*130')
    s = s.replace('-4.5)*130', f'-{LON0})*130').replace('M(48.5)', f'M({LAT0})')
    if '4.5)*130' in s or 'M(48.5)' in s:
        sys.exit('make_region: Alpine projection constants left over')

    # 2D fallback framing (no WebGL): fit the whole region on every screen
    swap('if(innerWidth>900){ // same framing', 'if(false){ // same framing')
    swap('const W=X(15.4)-X(4.8),H=Y(43.9)-Y(48.8)', 'const W=X(22.8)-X(12.2),H=Y(48.4)-Y(51.1)')
    swap('translate(-X(10.1),-(Y(48.8)+H/2))', 'translate(-X(17.5),-(Y(51.1)+H/2))')

    # map outline and country names
    world = (REG / 'world.svg').read_text(encoding='utf-8').strip()
    swap_re(r'<g id="world">.*?<g id="dots">', '<g id="world">' + world + '<g id="dots">')
    # page head: title, description, address and preview image of this region
    swap('Gdzie spadł śnieg w Alpach? Świeży śnieg z ostatnich 24 h, prognoza na 7 dni i zagrożenie lawinowe w ośrodkach narciarskich na mapie 3D.',
         'Gdzie spadł śnieg w Polsce, Czechach i na Słowacji? Świeży śnieg z ostatnich 24 h i prognoza na 7 dni w ośrodkach narciarskich na mapie 3D.', 2)
    swap('SNOWBUDDY – raport śniegowy: Alpy', 'SNOWBUDDY – raport śniegowy: Polska, Czechy, Słowacja', 2)
    swap('"https://snowbuddy.eu/"', '"https://snowbuddy.eu/immersive-pcs.html"', 4)
    swap('"https://snowbuddy.eu/immersive-en.html"', '"https://snowbuddy.eu/immersive-pcs-en.html"')
    swap('og-alps-pl.jpg', 'og-pcs-pl.jpg')
    swap('aria-label="Mapa opadów w Alpach"', 'aria-label="Mapa opadów w Polsce, Czechach i na Słowacji"')

    # terrain: new height map, lower mountains get a little more exaggeration
    # terrain: a separate, cacheable file next to the page
    shutil.copyfile(REG / 'heightmap.png', Path(dst).parent / 'hm-pcs.png')
    swap('hm-alps.png', 'hm-pcs.png', 2)
    swap('const HMAX=4600,VS=0.62/HMAX;', 'const HMAX=2700,VS=0.62/2400;')
    # camera: from the south, looking north over the Tatras towards the Sudetes
    swap_re(r'const c=toW\(\([\d.]+-[\d.]+\)\*130,\(MX\([\d.]+\)-MX\([\d.]+\)\)\*130\);',
            f'const c=toW((18.2-{LON0})*130,(MX({LAT0})-MX(49.3))*130);')
    swap(',tilt=1.0,az=2.28;', ',tilt=1.0,az=0.25;')
    swap('const OFS=.12,OFSY=.09,SPAN=8;', 'const OFS=.12,OFSY=.09,SPAN=12;')
    swap('const MSPAN=6.2,MLON=8.9,MLAT=46.55,ML0=4.5,MA0=48.5;', f'const MSPAN=7,MLON=17.8,MLAT=50.1,ML0={LON0},MA0={LAT0};')

    # data: own file and browser cache; station sources and credits
    swap("fetch('data.json?t='", "fetch('data-pcs.json?t='")
    swap("throw Error('data.json '", "throw Error('data-pcs.json '")
    swap("const OMC='sn_om1';", "const OMC='sn_om_pcs1';")
    swap("localStorage.getItem('sn_hid')", "localStorage.getItem('sn_hid_pcs')")
    swap("localStorage.setItem('sn_hid'", "localStorage.setItem('sn_hid_pcs'")
    swap("estimated:'szacunek GeoSphere'", "estimated:'szacunek z pomiaru'")
    swap_re(r'<div id="src">Dane: .*?</div>',
            '<div id="src">Dane: <a href="https://opendata.chmi.cz">ČHMÚ</a>, <a href="https://opendata.shmu.sk">SHMÚ</a> (CC BY 4.0), '
            '<a href="https://open-meteo.com/">Open-Meteo</a>, <a href="https://openskimap.org">OpenSkiMap</a> (© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>), lawiny: <a href="https://www.avalanches.org">EAWS</a></div>')
    swap('<button data-z="0">całe Alpy</button>', '<button data-z="0">cały region</button>')

    # region switcher: this page is the active one
    swap('<a class="on" data-r="alps" href="immersive.html" aria-current="page">', '<a data-r="alps" href="immersive.html">')
    swap('<a data-r="pcs" href="immersive-pcs.html">', '<a class="on" data-r="pcs" href="immersive-pcs.html" aria-current="page">')
    swap('<a class="on" href="immersive.html" hreflang="pl" lang="pl" aria-current="page">PL</a><a href="immersive-en.html" hreflang="en" lang="en">EN</a>',
         '<a class="on" href="immersive-pcs.html" hreflang="pl" lang="pl" aria-current="page">PL</a><a href="immersive-pcs-en.html" hreflang="en" lang="en">EN</a>')
    s = s.replace('Alpine ski resorts', 'ski resorts in Poland, Czechia and Slovakia')

    Path(dst).write_text(s, encoding='utf-8')
    print(f'make_region: wrote {dst} ({len(s)} bytes)')


if __name__ == '__main__':
    main(*sys.argv[1:3])
