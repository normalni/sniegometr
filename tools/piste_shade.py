#!/usr/bin/env python3
"""Terrain shading under the piste maps.

    python3 tools/piste_shade.py maps/ [slug ...]

For each maps/<slug>.json (from piste_maps.py) render a hillshade from the open
AWS Terrain Tiles (terrarium PNG; Mapzen/Tilezen, see
https://github.com/tilezen/joerd/blob/master/docs/attribution.md) and write
maps/<slug>.webp plus "img":[x,y,w,h] (metres, map coordinates) into the json.
The image covers the map with a 3 % margin, widened to at least 2:1 so wide screens
see terrain beside a tall resort.
"""
import io, json, math, os, sys, urllib.request
import numpy as np
from PIL import Image

TILE = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'
CACHE = '/tmp/tiles'

def tile(z, x, y):
    fn = f'{CACHE}/{z}-{x}-{y}.png'
    if not os.path.exists(fn):
        os.makedirs(CACHE, exist_ok=True)
        with urllib.request.urlopen(TILE.format(z=z, x=x, y=y), timeout=60) as r:
            open(fn, 'wb').write(r.read())
    a = np.asarray(Image.open(fn).convert('RGB'), dtype=np.float64)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768

def dem(lon, lat, z):
    """bilinear elevation at arrays of lon/lat from terrarium tiles at zoom z"""
    n = 2 ** z
    px = (lon + 180) / 360 * n * 256
    py = (1 - np.log(np.tan(np.radians(lat)) + 1 / np.cos(np.radians(lat))) / math.pi) / 2 * n * 256
    x0, y0 = int(px.min() // 256), int(py.min() // 256)
    x1, y1 = int(px.max() // 256), int(py.max() // 256)
    big = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256))
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            big[(ty - y0) * 256:(ty - y0 + 1) * 256, (tx - x0) * 256:(tx - x0 + 1) * 256] = tile(z, tx, ty)
    fx, fy = px - x0 * 256 - .5, py - y0 * 256 - .5
    ix, iy = np.clip(fx.astype(int), 0, big.shape[1] - 2), np.clip(fy.astype(int), 0, big.shape[0] - 2)
    dx, dy = np.clip(fx - ix, 0, 1), np.clip(fy - iy, 0, 1)
    return (big[iy, ix] * (1 - dx) * (1 - dy) + big[iy, ix + 1] * dx * (1 - dy)
            + big[iy + 1, ix] * (1 - dx) * dy + big[iy + 1, ix + 1] * dx * dy)

def shade(m, out):
    lon0, lat0 = m['o']; w, h = m['w'], m['h']
    p = max(w, h) * .03
    x, y, W, H = -p, -p, w + 2 * p, h + 2 * p
    if W < 2 * H: x -= (2 * H - W) / 2; W = 2 * H
    res = max(6.0, max(W, H) / 2400)
    nx, ny = int(W / res), int(H / res)
    kx = math.cos(math.radians(lat0)) * 111320
    X, Y = np.meshgrid(x + (np.arange(nx) + .5) * res, y + (np.arange(ny) + .5) * res)
    z = 14 if res < 11 else 13
    E = dem(lon0 + X / kx, lat0 - Y / 110540, z)
    # soften DEM steps, then a multi-directional hillshade (mostly from the north-west)
    sg = max(1.0, 40 / res); r_ = int(3 * sg); g = np.exp(-np.arange(-r_, r_ + 1) ** 2 / (2 * sg ** 2)); g /= g.sum()
    E = np.pad(E, r_, mode='edge')
    E = np.apply_along_axis(lambda v: np.convolve(v, g, 'valid'), 1, E)
    E = np.apply_along_axis(lambda v: np.convolve(v, g, 'valid'), 0, E)
    gy, gx = np.gradient(E, res)
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)
    alt = math.radians(42)
    def hs(az):
        return np.clip(np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(math.radians(az) - math.pi / 2 - aspect), 0, 1)
    sh = .6 * hs(315) + .2 * hs(270) + .2 * hs(0)
    sh = sh / max(float(np.percentile(sh, 99)), .01)
    # colour: snow-white high up, green-grey valleys, soft blue-grey shadows
    t = np.clip((E - 1200) / 1000, 0, 1)[..., None]
    base = (1 - t) * np.array([226, 233, 226]) + t * np.array([246, 248, 252])
    shadow = np.array([104, 122, 162])
    k = np.clip(sh, 0, 1)[..., None] ** 1.3 * .85 + .15
    rgb = shadow + (base - shadow) * k
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8)).save(out, 'WEBP', quality=62, method=6)
    return [round(x), round(y), round(W), round(H)]

def main(d, *slugs):
    for f in sorted(os.listdir(d)):
        if not f.endswith('.json') or f == 'areas.json' or slugs and f[:-5] not in slugs: continue
        m = json.load(open(f'{d}/{f}', encoding='utf-8'))
        m['img'] = shade(m, f'{d}/{f[:-5]}.webp')
        open(f'{d}/{f}', 'w', encoding='utf-8').write(json.dumps(m, ensure_ascii=False, separators=(',', ':')))
        print(f, m['img'], os.path.getsize(f'{d}/{f[:-5]}.webp') // 1024, 'KB')

if __name__ == '__main__':
    main(*sys.argv[1:])
