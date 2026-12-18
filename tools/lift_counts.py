#!/usr/bin/env python3
"""Lift counts per resort from OpenSkiData (OpenStreetMap, ODbL).

    curl -O https://tiles.openskimap.org/geojson/lifts.geojson
    python3 tools/lift_counts.py /path/to/lifts.geojson resorts.json > lifts.json

Each resort in resorts.json carries "osd": the OpenSkiData ski area id(s). Output is
{resort name: [gondolas and cable cars, chairlifts, drag lifts]}. Lifts are counted once
per name (OSM often splits one lift into sections); magic carpets are left out.
"""
import json, sys

KIND = {'gondola': 0, 'cable_car': 0, 'funicular': 0, 'mixed_lift': 0, 'chair_lift': 1,
        'drag_lift': 2, 't-bar': 2, 'j-bar': 2, 'platter': 2, 'rope_tow': 2}

def main(lifts, resorts):
    rs = json.load(open(resorts, encoding='utf-8'))
    area = {}
    for r in rs:
        for i in ([r['osd']] if isinstance(r.get('osd'), str) else r.get('osd') or []):
            area.setdefault(i, []).append(r['name'])
    seen = {r['name']: set() for r in rs}
    out = {r['name']: [0, 0, 0] for r in rs if r.get('osd')}
    for line in open(lifts, encoding='utf-8'):
        line = line.strip().rstrip(',')
        if not line.startswith('{"geometry'): continue
        p = json.loads(line)['properties']
        k = KIND.get(p.get('liftType'))
        if k is None or p.get('status') not in (None, 'operating'): continue
        names = {n for a in p.get('skiAreas') or [] for n in area.get(a['properties']['id'], [])}
        for n in names:
            key = (k, p.get('name') or p['id'])
            if key in seen[n]: continue
            seen[n].add(key); out[n][k] += 1
    json.dump(out, sys.stdout, ensure_ascii=False, indent=0)

if __name__ == '__main__':
    main(*sys.argv[1:3])
