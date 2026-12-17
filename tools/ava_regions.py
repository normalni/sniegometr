"""One-off: tag each resort with its EAWS avalanche micro-region.

Needs shapely and a checkout of https://gitlab.com/eaws/eaws-regions (CC0):
    python3 tools/ava_regions.py /path/to/eaws-regions resorts.json resorts-pcs.json
A resort inside a region gets its id; one within 5 km of a region gets the nearest;
otherwise "ava" is left out (no avalanche bulletin covers it).
"""
import datetime, glob, json, sys
from pathlib import Path
from shapely.geometry import shape, Point

def regions(repo):
    today = datetime.date.today().isoformat()
    out = []
    for f in glob.glob(str(Path(repo) / 'public/micro-regions/*_micro-regions.geojson.json')):
        for ft in json.loads(Path(f).read_text())['features']:
            p = ft['properties']
            if (p.get('start_date') or '0000') > today or (p.get('end_date') or '9999') < today:
                continue
            out.append((p['id'], shape(ft['geometry'])))
    return out

def main(repo, *files):
    regs = regions(repo)
    for f in files:
        resorts = json.loads(Path(f).read_text(encoding='utf-8'))
        n = 0
        for r in resorts:
            pt = Point(r['lon'], r['lat'])
            hit = next((i for i, g in regs if g.contains(pt)), None)
            if hit is None:
                i, g = min(regs, key=lambda x: x[1].distance(pt))
                if g.distance(pt) * 111 <= 5:
                    hit = i
            r.pop('ava', None)
            if hit:
                r['ava'] = hit; n += 1
        Path(f).write_text('[\n' + ',\n'.join(json.dumps(r, ensure_ascii=False, separators=(',', ':')) for r in resorts) + '\n]\n', encoding='utf-8')
        print(f'{f}: {n}/{len(resorts)} resorts in an avalanche region')

if __name__ == '__main__':
    main(*sys.argv[1:])
