#!/usr/bin/env python3
"""Build small per-resort piste maps from OpenSkiData (OpenStreetMap, ODbL).

    curl -O https://tiles.openskimap.org/geojson/{ski_areas,runs,lifts}.geojson
    python3 tools/piste_maps.py /path/to/geojson-dir maps/areas.json maps/

maps/areas.json maps a resort name (as in resorts.json / regions/pcs/resorts.txt) to one
or more OpenSkiData ski area ids. For each resort the script writes maps/<slug>.json:
  {"o":[lon,lat of the north-west corner],"w":width_m,"h":height_m,"lo":min elevation,"hi":max elevation,"lifts":{type:count},
   "r":[[difficulty,name,length_m,[x,y,x,y...]]...], "a":[[difficulty,name,[ring]]...],
   "l":[[lift type,name,[x,y,...]]...]}
coordinates are metres from the north-west corner (x east, y south), simplified to ~6 m.
"""
import json, math, re, sys, unicodedata
from shapely.geometry import LineString

def slug(n):
    n = re.sub('[\u0300-\u036f]', '', unicodedata.normalize('NFD', n)).lower()
    return re.sub('[^a-z0-9]+', '-', n).strip('-')

def feats(path):
    for line in open(path, encoding='utf-8'):
        line = line.strip().rstrip(',')
        if line.startswith('{"geometry'):
            yield json.loads(line)

DIFF = {'novice': 'b', 'easy': 'b', 'intermediate': 'r', 'advanced': 'k', 'expert': 'k',
        'freeride': 'f', 'extreme': 'f'}

def main(src, areas_path, out):
    areas = json.load(open(areas_path, encoding='utf-8'))
    want = {i: n for n, ids in areas.items() for i in (ids if isinstance(ids, list) else [ids])}
    got = {n: {'r': [], 'a': [], 'l': []} for n in areas}
    def ids(p): return [a['properties']['id'] for a in p.get('skiAreas') or [] if a['properties']['id'] in want]
    for f in feats(f'{src}/runs.geojson'):
        p = f['properties']
        if 'downhill' not in (p.get('uses') or []) or p.get('status') not in (None, 'operating'): continue
        for i in ids(p)[:1]:
            got[want[i]]['r'].append(f)
    for f in feats(f'{src}/lifts.geojson'):
        p = f['properties']
        if p.get('status') not in (None, 'operating'): continue
        for i in ids(p)[:1]:
            got[want[i]]['l'].append(f)
    for name, g in got.items():
        pts = [c for f in g['r'] + g['l'] for c in coords(f['geometry'])]
        if not pts: print('no data for', name); continue
        lon0, lat0 = min(c[0] for c in pts), max(c[1] for c in pts)
        kx = math.cos(math.radians(lat0)) * 111320
        P = lambda c: ((c[0] - lon0) * kx, (lat0 - c[1]) * 110540)
        def line(cs):
            l = LineString([P(c) for c in cs]).simplify(6)
            return [round(v) for xy in l.coords for v in xy], l.length
        o = {'r': [], 'a': [], 'l': []}; els = []
        for f in g['r']:
            p, geo = f['properties'], f['geometry']; d = DIFF.get(p.get('difficulty'), 'u')
            nm = p.get('name') or (p.get('ref') and '#' + str(p['ref'])) or ''
            if geo['type'] in ('Polygon', 'MultiPolygon'):
                for ring in rings(geo): o['a'].append([d, nm, line(ring)[0]])
                continue
            for cs in lines(geo):
                xy, ln = line(cs); o['r'].append([d, nm, round(ln), xy])
                els += [c[2] for c in cs if len(c) > 2]
        lt = {}
        for f in g['l']:
            p = f['properties']; t = p.get('liftType') or 'lift'; lt[t] = lt.get(t, 0) + 1
            for cs in lines(f['geometry']):
                o['l'].append([t, p.get('name') or '', line(cs)[0]])
                els += [c[2] for c in cs if len(c) > 2]
        xs = [v for k in ('r', 'a', 'l') for e in o[k] for v in e[-1][0::2]]
        ys = [v for k in ('r', 'a', 'l') for e in o[k] for v in e[-1][1::2]]
        o.update(o=[round(lon0, 6), round(lat0, 6)], w=max(xs), h=max(ys), lifts=lt, lo=round(min(els)) if els else None, hi=round(max(els)) if els else None)
        o['r'].sort(key=lambda e: 'urbkf'.index(e[0]) if e[0] in 'urbkf' else 0)
        s = json.dumps(o, ensure_ascii=False, separators=(',', ':'))
        open(f'{out}/{slug(name)}.json', 'w', encoding='utf-8').write(s)
        print(f'{name}: {len(o["r"])} runs, {len(o["a"])} areas, {len(o["l"])} lifts, {len(s)//1024} KB')

def coords(g):
    t, c = g['type'], g['coordinates']
    if t == 'LineString': return c
    if t in ('MultiLineString', 'Polygon'): return [p for l in c for p in l]
    if t == 'MultiPolygon': return [p for poly in c for l in poly for p in l]
    return []
def lines(g):
    return [g['coordinates']] if g['type'] == 'LineString' else g['coordinates'] if g['type'] == 'MultiLineString' else []
def rings(g):
    return [g['coordinates'][0]] if g['type'] == 'Polygon' else [p[0] for p in g['coordinates']]

if __name__ == '__main__':
    main(*sys.argv[1:4])
