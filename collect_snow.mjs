#!/usr/bin/env node
/* Collect Alpine station snow data (SLF Switzerland, GeoSphere Austria) into data.json.
   Node.js 18+, no packages.
     node collect_snow.mjs --check                       fetch and report, write nothing
     node collect_snow.mjs --out /var/www/site/data.json
   new24_kind: "modelled" = SLF SNOWPACK model; "estimated" = rise in measured depth over 24 h
   (tends to read low because snow settles; wind drift can move it either way).
   Both sources are CC BY 4.0: the site must show the credits listed under "sources". */
import { readFile, writeFile, rename } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';

const SLF = 'https://measurement-api.slf.ch/public/api/imis/';
const GEO = 'https://dataset.api.hub.geosphere.at/v1/station/';
const HOUR = 36e5, MAX_CM = 1000, STALE_HOURS = 12;
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function fetchJson(url, tries = 3) {
  for (let attempt = 1; ; attempt++) {
    try {
      const res = await fetch(url, { headers: { 'User-Agent': 'sniegometr-collector/1.0', Accept: 'application/json' }, signal: AbortSignal.timeout(60000) });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return await res.json();
    } catch (error) {
      if (attempt >= tries) throw error;
      await sleep(5000 * attempt);
    }
  }
}

// timestamps without a zone suffix are UTC
const when = text => new Date(/(Z|[+-]\d\d:?\d\d)$/.test(text) ? text : text + 'Z');
const cm = v => typeof v === 'number' && v >= 0 && v <= MAX_CM ? v : null;
const round = v => v == null ? null : Math.round(v * 10) / 10;
const median = a => { const s = [...a].sort((x, y) => x - y), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };

const station = (source, id, name, lat, lon, elevation, country, depth, time, new24, kind) => ({
  id: `${source}:${id}`, source, name, lat, lon, elevation, country,
  depth_cm: round(depth), depth_time: time ? time.toISOString() : null,
  new24_cm: round(new24), new24_kind: new24 == null ? null : kind,
});

async function collectSlf(now, get) {
  const meta = new Map((await get(SLF + 'stations')).filter(s => s.type === 'SNOW_FLAT').map(s => [s.code, s]));
  const depth = new Map(), fresh = new Map();
  for (const row of await get(SLF + 'measurements')) {   // all stations, last 24 h (a few MB)
    const value = cm(row.HS), t = when(row.measure_date), old = depth.get(row.station_code);
    if (meta.has(row.station_code) && value != null && now - t <= 3 * HOUR && (!old || t > old.t)) depth.set(row.station_code, { t, value });
  }
  for (const row of await get(SLF + 'daily-snow'))
    if (meta.has(row.station_code) && now - when(row.measure_date) <= 36 * HOUR) fresh.set(row.station_code, cm(row.HN_1D));
  const out = [];
  for (const [code, s] of meta) {
    const d = depth.get(code), n = fresh.get(code) ?? null;
    if (d || n != null) out.push(station('slf', code, s.label ?? code, s.lat, s.lon, s.elevation, s.country_code ?? 'CH', d?.value ?? null, d?.t, n, 'modelled'));
  }
  return out;
}

async function collectGeosphere(now, get) {
  const info = (await get(GEO + 'current/tawes-v1-10min/metadata')).stations;
  const meta = new Map(info.filter(s => s.is_active !== false).map(s => [String(s.id), s]));
  const ids = [...meta.keys()], out = [], stamp = d => d.toISOString().slice(0, 16);
  for (let i = 0; i < ids.length; i += 50) {
    const body = await get(`${GEO}historical/tawes-v1-10min?parameters=SCHNEE&station_ids=${ids.slice(i, i + 50).join(',')}&start=${stamp(new Date(now - 25 * HOUR))}&end=${stamp(now)}&output_format=geojson`);
    const times = body.timestamps.map(when);
    for (const { properties: p } of body.features) {
      const id = String(p.station), s = meta.get(id);
      const series = p.parameters.SCHNEE.data.map((v, j) => ({ t: times[j], v: cm(v) })).filter(x => x.v != null);
      const recent = series.filter(x => now - x.t <= 1.5 * HOUR).map(x => x.v);
      if (!s || !recent.length) continue;
      const before = series.filter(x => now - x.t >= 23 * HOUR && now - x.t <= 25 * HOUR).map(x => x.v);
      const d = median(recent);                          // median damps sensor spikes
      out.push(station('geosphere', id, s.name, s.lat, s.lon, s.altitude, 'AT', d, series.at(-1).t,
        before.length ? Math.max(0, d - median(before)) : null, 'estimated'));
    }
    await sleep(500);                                    // stay well inside the rate limit
  }
  return out;
}

const SOURCES = [
  ['slf', collectSlf, 'WSL Institute for Snow and Avalanche Research SLF', 'https://www.slf.ch'],
  ['geosphere', collectGeosphere, 'GeoSphere Austria', 'https://data.hub.geosphere.at'],
];

export async function run(outPath, now = new Date(), get = fetchJson) {
  let old = { sources: [], stations: [] };
  try { old = JSON.parse(await readFile(outPath, 'utf8')); } catch {}
  const sources = [], stations = [];
  for (const [id, collect, name, url] of SOURCES) {
    const entry = { id, name, url, licence: 'CC BY 4.0', ok: false, updated: old.sources.find(s => s.id === id)?.updated ?? null };
    let found;
    try {
      found = await collect(now, get);
      if (!found.length) throw new Error('no usable stations returned');
      entry.ok = true;
      entry.updated = now.toISOString();
    } catch (error) {
      entry.error = String(error.message ?? error);
      const recent = entry.updated && now - when(entry.updated) <= STALE_HOURS * HOUR;
      found = recent ? old.stations.filter(s => s.source === id).map(s => ({ ...s, stale: true })) : [];
    }
    entry.count = found.length;
    console.log(`${now.toISOString()} ${id}: ${entry.ok ? 'ok' : 'FAILED ' + entry.error}, ${found.length} stations`);
    sources.push(entry);
    stations.push(...found);
  }
  return { generated: now.toISOString(), sources, stations };
}

export async function write(path, data) {
  await writeFile(path + '.tmp', JSON.stringify(data));
  await rename(path + '.tmp', path);                     // readers never see a half-written file
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2), i = args.indexOf('--out');
  const out = i >= 0 ? args[i + 1] : 'data.json';
  const data = await run(out);
  if (args.includes('--check')) console.log([...data.stations.slice(0, 3), ...data.stations.slice(-3)]);
  else if (data.sources.some(s => s.ok)) await write(out, data);
  process.exitCode = data.sources.every(s => s.ok) ? 0 : 1;
}
