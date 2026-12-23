#!/usr/bin/env node
/* Collect station snow data and the resort model into data.json.
   Alps (default): SLF Switzerland, GeoSphere Austria, resorts.json; resort model data adds MeteoSwiss ICON-CH1.
   --region pcs: ČHMÚ Czechia, SHMÚ Slovakia, resorts-pcs.json (Poland has no open live snow feed).
   Node.js 18+, no packages.
     node collect_snow.mjs --check                       fetch and report, write nothing
     node collect_snow.mjs --out /var/www/site/data.json
     node collect_snow.mjs --region pcs --out /var/www/site/data-pcs.json
   new24_kind: "modelled" = SLF SNOWPACK model; "estimated" = rise in measured depth over 24 h
   (tends to read low because snow settles; wind drift can move it either way).
   Avalanche danger: EAWS daily summary via avalanche.report, mapped by each resort's "ava" micro-region
   (tools/ava_regions.py, regions CC0 from gitlab.com/eaws/eaws-regions).
   All station sources are CC BY 4.0 (ČHMÚ: open data under its terms of use): the site must show the credits listed under "sources". */
import { readFile, writeFile, rename } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { pathToFileURL } from 'node:url';

const SLF = 'https://measurement-api.slf.ch/public/api/imis/';
const GEO = 'https://dataset.api.hub.geosphere.at/v1/station/';
const HOUR = 36e5, MAX_CM = 1000, STALE_HOURS = 12;
const sleep = ms => new Promise(r => setTimeout(r, ms));

// "Too many requests" (429): wait as long as the server asks (Retry-After), or a minute, then try again.
// Other errors: short pauses (5 s, 10 s).
const RATE_LIMIT_WAIT = 60000, RATE_LIMIT_TRIES = 3;

async function fetchJson(url, tries = 3, wait = sleep) {
  for (let attempt = 1, limited = 0; ; attempt++) {
    let retryAfter = null;
    try {
      const res = await fetch(url, { headers: { 'User-Agent': 'sniegometr-collector/1.0', Accept: 'application/json' }, signal: AbortSignal.timeout(60000) });
      if (res.status === 429) {
        const s = Number(res.headers.get('retry-after'));
        retryAfter = Number.isFinite(s) && s > 0 ? Math.min(s * 1000, 3 * RATE_LIMIT_WAIT) : RATE_LIMIT_WAIT;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return await res.json();
    } catch (error) {
      if (retryAfter != null) {
        if (++limited >= RATE_LIMIT_TRIES) throw error;
        console.log(`${new URL(url).host}: HTTP 429, waiting ${Math.round(retryAfter / 1000)} s`);
        await wait(retryAfter);
        attempt--;                                       // a rate-limit pause doesn't use up a normal retry
        continue;
      }
      if (attempt >= tries) throw error;
      await wait(5000 * attempt);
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

// ---- Czechia: ČHMÚ open data, automatic snow depth (SCEa) every 10 minutes ----
const CHMI = 'https://opendata.chmi.cz/meteorology/climate/';
const ymd = d => d.toISOString().slice(0, 10).replace(/-/g, '');

// only mountain stations inside the map: lon 12–19, lat 48.5–51.1, 600 m and up
async function chmiStations(now, get) {
  for (let back = 1; back <= 3; back++) {
    try {
      const m = await get(`${CHMI}recent/metadata/meta1-${ymd(new Date(now - back * 24 * HOUR))}.json`);
      const head = m.data.data.header.split(','), col = k => head.indexOf(k);
      return m.data.data.values.map(v => ({ id: v[col('WSI')], name: v[col('FULL_NAME')], lon: v[col('GEOGR1')], lat: v[col('GEOGR2')], elevation: v[col('ELEVATION')] }))
        .filter(s => s.elevation >= 600 && s.lon > 12 && s.lon < 19 && s.lat > 48.5 && s.lat < 51.1);
    } catch (e) { if (back === 3) throw e; }
  }
}

async function collectChmi(now, get, old) {
  const all = await chmiStations(now, get);
  // a full scan costs ~170 files; between the daily scans (06 UTC run) ask only stations that had a snow sensor last time
  const known = new Set((old?.stations ?? []).filter(s => s.source === 'chmi').map(s => s.id.slice(5)));
  const list = known.size >= 20 && now.getUTCHours() !== 6 ? all.filter(s => known.has(s.id)) : all;
  const out = [], days = [ymd(new Date(now - 24 * HOUR)), ymd(now)];
  for (let i = 0; i < list.length; i += 4) {
    await Promise.all(list.slice(i, i + 4).map(async s => {
      const series = [];
      for (const day of days) {
        let body; try { body = await get(`${CHMI}now/data/10m-${s.id}-${day}.json`, 1); } catch { continue; }
        for (const [, el, t, v] of body.data.data.values) if (el === 'SCEa' && cm(v) != null) series.push({ t: when(t), v });
      }
      // the 10-minute files are rewritten about once an hour: take the last hour of readings, if not older than 3 h
      const lastT = series.length ? Math.max(...series.map(x => +x.t)) : 0;
      if (now - lastT > 3 * HOUR) return;
      const recent = series.filter(x => lastT - x.t <= HOUR).map(x => x.v);
      const before = series.filter(x => lastT - x.t >= 23 * HOUR && lastT - x.t <= 25 * HOUR).map(x => x.v);
      const d = median(recent);
      out.push(station('chmi', s.id, s.name, s.lat, s.lon, s.elevation, 'CZ', d, series.at(-1).t,
        before.length ? Math.max(0, d - median(before)) : null, 'estimated'));
    }));
    await sleep(300);
  }
  return out;
}

// ---- Slovakia: SHMÚ open data, automatic stations every minute, a file every 5 minutes ----
const SHMU = 'https://opendata.shmu.sk/meteorology/climate/now/data/';
// SHMÚ publishes no station list; mountain stations (600 m+) from the curated table in
// github.com/vaind/ha-shmu (MIT), itself from shmu.sk and WMO OSCAR. [ind_kli, name, lat, lon, m]
const SHMU_STATIONS = [
  [11930, 'Lomnický štít', 49.1953, 20.215, 2635], [11916, 'Chopok', 48.9439, 19.5922, 2005],
  [11931, 'Skalnaté pleso', 49.189444, 20.234167, 1778], [11933, 'Štrbské Pleso', 49.1217, 20.0603, 1322],
  [11958, 'Kojšovská hoľa', 48.7833, 20.9833, 1244], [11910, 'Lom nad Rimavicou', 48.643889, 19.649167, 1017],
  [11894, 'Donovaly', 48.8794, 19.2264, 992], [11876, 'Podbanské', 49.140056, 19.909004, 972],
  [11938, 'Telgárt', 48.8486, 20.1892, 901], [11935, 'Tatranská Lomnica', 49.166389, 20.285278, 835],
  [11868, 'Oravská Lesná', 49.367867, 19.182453, 781], [11879, 'Kremnické Bane', 48.734789, 18.908094, 764],
  [11890, 'Oravské Veselé', 49.471175, 19.383519, 757], [11952, 'Gánovce', 49.0333, 20.3167, 703],
  [11934, 'Poprad', 49.0689, 20.2456, 694], [11918, 'Liesek', 49.3694, 19.6794, 692],
  [11869, 'Rabča', 49.478717, 19.483603, 645], [11874, 'Liptovský Hrádok', 49.04033, 19.717285, 638],
  [11908, 'Liptovská Osada', 48.950556, 19.272222, 618],
];

async function fetchText(url) {
  const res = await fetch(url, { headers: { 'User-Agent': 'sniegometr-collector/1.0' }, signal: AbortSignal.timeout(60000) });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.text();
}

async function collectShmu(now, get, old, text = fetchText) {
  // directory listings: one folder per day, files "aws1min - YYYY-MM-DD HH-MM-SS.json"
  const files = async day => [...(await text(`${SHMU}${day}/`)).matchAll(/href="(aws1min[^"]+\.json)"/g)].map(m => `${SHMU}${day}/${m[1]}`);
  const today = await files(ymd(now)).catch(() => []), yday = await files(ymd(new Date(now - 24 * HOUR))).catch(() => []);
  const all = [...yday, ...today].sort();
  if (!all.length) throw new Error('no files listed');
  const stamp = f => { const [, d, h, mi, se] = decodeURIComponent(f).match(/(\d{4}-\d\d-\d\d) (\d\d)-(\d\d)-(\d\d)/); return Date.parse(`${d}T${h}:${mi}:${se}Z`); };
  const last = all.at(-1), target = stamp(last) - 24 * HOUR;
  const prev = all.reduce((b, f) => Math.abs(stamp(f) - target) < Math.abs(stamp(b) - target) ? f : b, all[0]);
  const read = async f => { const m = new Map(); for (const r of (await get(f)).data) if (cm(r.sneh_pokr) != null) (m.get(r.ind_kli) ?? m.set(r.ind_kli, []).get(r.ind_kli)).push({ t: when(r.minuta), v: r.sneh_pokr }); return m; };
  const cur = await read(last), before = Math.abs(stamp(prev) - target) <= HOUR ? await read(prev) : new Map();
  const out = [];
  for (const [id, name, lat, lon, elevation] of SHMU_STATIONS) {
    const rows = cur.get(id);
    if (!rows?.length || now - rows.at(-1).t > 1.5 * HOUR) continue;
    const d = median(rows.map(x => x.v)), b = before.get(id);
    out.push(station('shmu', id, name, lat, lon, elevation, 'SK', d, rows.at(-1).t,
      b?.length ? Math.max(0, d - median(b.map(x => x.v))) : null, 'estimated'));
  }
  return out;
}

// ---- resort forecast model: Open-Meteo first, MET Norway as a forecast-only backup ----
const OM_URL = 'https://api.open-meteo.com/v1/forecast';
const MET_URL = 'https://api.met.no/weatherapi/locationforecast/2.0/complete';
const MODEL_STALE_HOURS = 4;
const num = (v, max) => typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= max ? v : null;
const sum = a => a.reduce((x, y) => x + y, 0);

async function modelOpenMeteo(now, get, resorts) {
  const v = [];
  let ptime = null;                                       // dates of the past days in ps
  for (let i = 0; i < resorts.length; i += 100) {
    const part = resorts.slice(i, i + 100), j = k => part.map(r => r[k]).join(',');
    const url = `${OM_URL}?latitude=${j('lat')}&longitude=${j('lon')}&elevation=${j('top')}&hourly=snowfall&past_hours=24&forecast_hours=1&daily=snowfall_sum,weather_code,temperature_2m_max,temperature_2m_min&forecast_days=7&past_days=7&current=temperature_2m,snow_depth&timezone=GMT`;
    const body = [].concat(await get(url));
    if (body.length !== part.length) throw new Error('Open-Meteo: incomplete answer');
    for (const d of body) {
      const hourly = d.hourly.time.map((t, h) => { const ts = Date.parse(t + 'Z'); return ts <= now && now - ts < 24 * HOUR ? d.hourly.snowfall[h] : 0; });
      // past_days=7: the first days of the daily arrays are the last week, then today and 6 days ahead
      const P = Math.max(0, d.daily.time.length - 7), cut = a => a.slice(P);
      const daily = cut(d.daily.snowfall_sum);
      ptime ??= d.daily.time.slice(0, P);
      v.push({
        s: num(Math.round(sum(hourly.map(x => x ?? 0)) * 10) / 10, 300),
        depth: d.current.snow_depth == null ? null : num(Math.round(d.current.snow_depth * 1000) / 10, 1000),
        temp: typeof d.current.temperature_2m === 'number' ? d.current.temperature_2m : null,
        next: round(sum(daily.slice(1, 4).map(x => x ?? 0))),
        week: P ? round(sum(d.daily.snowfall_sum.slice(0, P).map(x => x ?? 0))) : null,
        ps: d.daily.snowfall_sum.slice(0, P).map(x => (typeof x === 'number' ? round(x) : null)),   // past days, for history.json
        fc: { time: cut(d.daily.time), code: cut(d.daily.weather_code), tmax: cut(d.daily.temperature_2m_max), tmin: cut(d.daily.temperature_2m_min), snow: daily },
      });
    }
    await sleep(1000);
  }
  if (!v.some(x => x.s != null)) throw new Error('Open-Meteo: no usable values');
  v.ptime = ptime;
  return v;
}

// High-resolution pass (Alps): MeteoSwiss ICON-CH1, 1 km, run every 3 h. Its domain covers the Alps
// (about 1-16.5°E, 44-50.5°N); outside it Open-Meteo returns nulls and the default blend stays.
// Only the last 24 h of snowfall and the current snow depth come from it: the model reaches 33 h ahead,
// so the 7-day forecast stays on the default blend. One extra light request per resort and run.
export const HIRES_MODEL = 'meteoswiss_icon_ch1';
async function hiResOpenMeteo(now, get, resorts, v) {
  let n = 0;
  for (let i = 0; i < resorts.length; i += 100) {
    const part = resorts.slice(i, i + 100), j = k => part.map(r => r[k]).join(',');
    const body = [].concat(await get(`${OM_URL}?latitude=${j('lat')}&longitude=${j('lon')}&elevation=${j('top')}&hourly=snowfall&past_hours=24&forecast_hours=1&current=snow_depth&models=${HIRES_MODEL}&timezone=GMT`));
    if (body.length !== part.length) throw new Error('ICON-CH1: incomplete answer');
    body.forEach((d, k) => {
      const x = v[i + k], vals = d.hourly.time.map((t, h) => { const ts = Date.parse(t + 'Z'); return ts <= now && now - ts < 24 * HOUR ? d.hourly.snowfall[h] : undefined; }).filter(a => a !== undefined);
      if (!x || !vals.length || vals.some(a => a == null)) return;                 // outside the domain or a gap: keep the blend
      const s = num(Math.round(sum(vals) * 10) / 10, 300);
      if (s == null) return;
      x.s = s; x.m = 'ch1'; n++;
      const dep = d.current?.snow_depth;
      if (typeof dep === 'number') x.depth = num(Math.round(dep * 1000) / 10, 1000);
    });
    await sleep(1000);
  }
  return n;
}

// MET Norway has no past data and no snowfall field: precipitation + temperature give an estimate of the forecast only.
const snowRatio = t => (t <= 0 ? 1 : t < 2 ? 0.5 : 0);
const symbolCode = s => !s ? 3 : /snow/.test(s) ? 73 : /sleet/.test(s) ? 68 : /rain|shower/.test(s) ? 61 : /fog/.test(s) ? 45 : /clearsky|fair/.test(s) ? 0 : 3;
async function metOne(get, r, now) {
  const body = await get(`${MET_URL}?lat=${r.lat}&lon=${r.lon}&altitude=${r.top}`);
  const days = new Map();
  for (const e of body.properties.timeseries) {
    const t = new Date(e.time), key = e.time.slice(0, 10), d = e.data, temp = d.instant?.details?.air_temperature;
    if (typeof temp !== 'number') continue;
    const step = d.next_1_hours ?? d.next_6_hours, mm = step?.details?.precipitation_amount;
    const day = days.get(key) ?? { tmax: -99, tmin: 99, snow: 0, sym: null, symDist: 99 };
    day.tmax = Math.max(day.tmax, temp); day.tmin = Math.min(day.tmin, temp);
    if (typeof mm === 'number' && mm >= 0) day.snow += mm * snowRatio(temp);
    const sym = (d.next_6_hours ?? d.next_12_hours ?? d.next_1_hours)?.summary?.symbol_code, dist = Math.abs(t.getUTCHours() - 12);
    if (sym && dist < day.symDist) { day.sym = sym; day.symDist = dist; }
    days.set(key, day);
  }
  const keys = [...days.keys()].sort().filter(k => k >= now.toISOString().slice(0, 10)).slice(0, 7);
  if (keys.length < 7) throw new Error('MET Norway: short forecast');
  const first = body.properties.timeseries[0].data.instant.details.air_temperature;
  return {
    s: null, depth: null, temp: round(first),
    next: round(sum(keys.slice(1, 4).map(k => days.get(k).snow))),
    fc: { time: keys, code: keys.map(k => symbolCode(days.get(k).sym)), tmax: keys.map(k => round(days.get(k).tmax)), tmin: keys.map(k => round(days.get(k).tmin)), snow: keys.map(k => round(days.get(k).snow)) },
  };
}
async function modelMet(now, get, resorts) {
  const v = [];
  for (let i = 0; i < resorts.length; i += 5) {          // MET Norway allows 20 requests/s; stay far below
    v.push(...await Promise.all(resorts.slice(i, i + 5).map(r => metOne(get, r, now))));
    await sleep(300);
  }
  return v;
}

async function collectModel(now, get, resorts, old, hires = false) {
  const names = resorts.map(r => r.name), entry = { names };
  const same = old?.names?.length === names.length && old.names.every((n, i) => n === names[i]);
  const errors = [];
  try {
    const v = await modelOpenMeteo(now, get, resorts), out = { ...entry, generated: now.toISOString(), source: 'open-meteo', kind: 'fresh', ptime: v.ptime, v };
    if (hires) {
      try { out.hires = await hiResOpenMeteo(now, get, resorts, v); }
      catch (e) { out.hires = 0; out.errors = ['ICON-CH1: ' + String(e.message ?? e)]; }       // the blend alone is still fine
    }
    return out;
  }
  catch (e) { errors.push(String(e.message ?? e)); }
  if (same && old.v && now - when(old.generated) <= MODEL_STALE_HOURS * HOUR && old.kind !== 'forecast-only')
    return { ...entry, generated: old.generated, source: old.source, kind: 'stale', ptime: old.ptime, v: old.v, errors };   // last good snow readings, still recent
  try { return { ...entry, generated: now.toISOString(), source: 'met-no', kind: 'forecast-only', v: await modelMet(now, get, resorts), errors }; }
  catch (e) { errors.push(String(e.message ?? e)); }
  return { ...entry, generated: null, source: null, kind: 'failed', v: [], errors };
}

const SOURCES = [
  ['slf', collectSlf, 'WSL Institute for Snow and Avalanche Research SLF', 'https://www.slf.ch'],
  ['geosphere', collectGeosphere, 'GeoSphere Austria', 'https://data.hub.geosphere.at'],
];
export const SOURCES_PCS = [
  ['chmi', collectChmi, 'Czech Hydrometeorological Institute (ČHMÚ)', 'https://opendata.chmi.cz'],
  ['shmu', collectShmu, 'Slovak Hydrometeorological Institute (SHMÚ)', 'https://opendata.shmu.sk'],
];

// ---- avalanche danger: EAWS daily summary (max level per micro-region), aggregated by avalanche.report ----
// Bulletins for day D are published the afternoon before. Levels 1-5; 0 = region without a rating that day.
const AVA_URL = 'https://static.avalanche.report/eaws_bulletins';
const alpsDate = (d, add = 0) => new Date(d.getTime() + add * 864e5).toLocaleDateString('sv-SE', { timeZone: 'Europe/Vienna' });
export async function collectAvalanche(now, get, resorts, old) {
  const names = resorts.map(r => r.name), days = [], errors = [];
  if (!resorts.some(r => r.ava)) return null;
  for (const date of [alpsDate(now), alpsDate(now, 1)]) {
    let m = null;
    try { m = (await get(`${AVA_URL}/${date}/${date}.ratings.json`, 1))?.maxDangerRatings; }
    catch (e) { errors.push(`${date}: ${e.message ?? e}`); }
    if (!m) {                                            // keep what we had for that day
      const prev = old?.days?.find(d => d.date === date);
      if (prev && old.names?.length === names.length && old.names.every((n, i) => n === names[i])) days.push(prev);
      continue;
    }
    days.push({ date, v: resorts.map(r => r.ava ? (Number.isInteger(m[r.ava]) && m[r.ava] >= 0 && m[r.ava] <= 5 ? m[r.ava] : 0) : null) });
  }
  return { names, generated: now.toISOString(), days, ...(errors.length ? { errors } : {}) };
}

export async function run(outPath, now = new Date(), get = fetchJson, resorts = [], sourceList = SOURCES, opts = {}) {
  let old = { sources: [], stations: [] };
  try { old = JSON.parse(await readFile(outPath, 'utf8')); } catch {}
  const sources = [], stations = [];
  for (const [id, collect, name, url] of sourceList) {
    const entry = { id, name, url, licence: 'CC BY 4.0', ok: false, updated: old.sources.find(s => s.id === id)?.updated ?? null };
    let found;
    try {
      found = await collect(now, get, old);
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
  let om = null;
  if (resorts.length) {
    om = await collectModel(now, get, resorts, old.om, !!opts.hires);
    console.log(`${now.toISOString()} model: ${om.kind} (${om.source ?? 'none'}), ${om.v.length} resorts${om.hires != null ? ', ICON-CH1 for ' + om.hires : ''}${om.errors ? ', ' + om.errors.join('; ') : ''}`);
  }
  let ava = null;
  if (resorts.length) {
    ava = await collectAvalanche(now, get, resorts, old.ava);
    if (ava) console.log(`${now.toISOString()} avalanche: ${ava.days.map(d => d.date + ' ' + d.v.filter(x => x > 0).length + ' rated').join(', ') || 'none'}${ava.errors ? ', ' + ava.errors.join('; ') : ''}`);
  }
  return { generated: now.toISOString(), sources, stations, ...(om ? { om } : {}), ...(ava ? { ava } : {}) };
}

export async function write(path, data) {
  await writeFile(path + '.tmp', JSON.stringify(data));
  await rename(path + '.tmp', path);                     // readers never see a half-written file
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2), i = args.indexOf('--out'), pcs = args[args.indexOf('--region') + 1] === 'pcs' && args.includes('--region');
  const out = i >= 0 ? args[i + 1] : pcs ? 'data-pcs.json' : 'data.json', list = pcs ? 'resorts-pcs.json' : 'resorts.json';
  let resorts = [];
  try { resorts = JSON.parse(await readFile(join(dirname(fileURLToPath(import.meta.url)), list), 'utf8')); } catch (e) { console.log(list + ' not read: ' + e.message); }
  const data = await run(out, new Date(), fetchJson, resorts, pcs ? SOURCES_PCS : SOURCES, { hires: !pcs });
  if (args.includes('--check')) console.log([...data.stations.slice(0, 3), ...data.stations.slice(-3)]);
  else if (data.sources.some(s => s.ok) || data.om?.v.length) await write(out, data);
  process.exitCode = data.sources.every(s => s.ok) && (!data.om || data.om.kind === 'fresh') ? 0 : 1;
}
