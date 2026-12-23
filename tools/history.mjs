#!/usr/bin/env node
/* Rolling snow history per resort, kept across deploys like data.json.

     node tools/history.mjs --data site/data.json --out site/history.json [--resorts resorts.json] [--seed] [--now ISO]

   The workflow downloads the published history.json first, then this script folds in the run's data.json:
     snow  - modelled snowfall per resort and UTC day (cm). Each run rewrites the last 7 complete days from
             data.json's om.ps, so a day settles once it is a week old.
     depth - modelled snow depth at the summit (cm), the last value of each UTC day.
   Missing value: null. Days are oldest first and kept for 400 days.

   Seeding: while history.json has no "seeded" date, a run before 06:00 UTC (or with --seed) asks Open-Meteo
   once for daily snowfall since the start of the season (1 November), so season totals work from day one.
   It is about 1,500 weighted API calls for both regions, so it waits for the first runs of a UTC day, when
   the daily quota still has room. A failed seed is simply tried again on a later run.

   Node.js 18+, no packages. */
import { readFile, writeFile, rename } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';

const OM_URL = 'https://api.open-meteo.com/v1/forecast';
const KEEP_DAYS = 400, SEED_BEFORE_UTC_HOUR = 6;
const round = v => (typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 1000 ? Math.round(v * 10) / 10 : null);
const isoDay = d => d.toISOString().slice(0, 10);
const sleep = ms => new Promise(r => setTimeout(r, ms));

export function seasonStart(now) {
  const y = now.getUTCMonth() >= 7 ? now.getUTCFullYear() : now.getUTCFullYear() - 1;   // from August: this winter
  return `${y}-11-01`;
}

// history with its resort columns in the order of `names` (renamed or new resorts get nulls)
export function align(hist, names) {
  const old = hist?.names ?? [], idx = new Map(old.map((n, i) => [n, i]));
  const pick = a => names.map(n => (idx.has(n) && a ? a[idx.get(n)] ?? null : null));
  return {
    version: 1,
    ...(hist?.seeded ? { seeded: hist.seeded } : {}),
    names,
    days: (hist?.days ?? []).map(d => ({ date: d.date, snow: pick(d.snow), depth: pick(d.depth) })),
  };
}

function day(h, date) {
  let d = h.days.find(x => x.date === date);
  if (!d) {
    d = { date, snow: h.names.map(() => null), depth: h.names.map(() => null) };
    h.days.push(d);
    h.days.sort((a, b) => (a.date < b.date ? -1 : 1));
  }
  return d;
}

// fold one data.json into the history; returns how many day/resort values were written
export function fold(h, data, now) {
  const om = data?.om;
  if (!om || !Array.isArray(om.v) || !om.names || om.v.length !== om.names.length) return 0;
  if (om.source !== 'open-meteo' || !['fresh', 'stale'].includes(om.kind)) return 0;
  const col = new Map(h.names.map((n, i) => [n, i]));
  let n = 0;
  (om.ptime ?? []).forEach((date, k) => {
    if (date >= isoDay(now)) return;                     // only complete days
    const d = day(h, date);
    om.v.forEach((x, i) => {
      const c = col.get(om.names[i]), v = round(x?.ps?.[k]);
      if (c != null && v != null) { d.snow[c] = v; n++; }
    });
  });
  if (om.kind === 'fresh' && om.generated) {
    const d = day(h, isoDay(new Date(om.generated)));
    om.v.forEach((x, i) => {
      const c = col.get(om.names[i]), v = round(x?.depth);
      if (c != null && v != null) { d.depth[c] = v; n++; }
    });
  }
  return n;
}

export function trim(h, now) {
  const first = isoDay(new Date(now.getTime() - KEEP_DAYS * 864e5));
  h.days = h.days.filter(d => d.date >= first);
}

// one request per 100 resorts: daily snowfall from the season start to yesterday; fills only empty days
export async function seed(h, resorts, now, get) {
  const start = seasonStart(now), end = isoDay(new Date(now.getTime() - 864e5));
  if (start > end) return 0;
  const col = new Map(h.names.map((n, i) => [n, i]));
  let n = 0;
  for (let i = 0; i < resorts.length; i += 100) {
    const part = resorts.slice(i, i + 100), j = k => part.map(r => r[k]).join(',');
    const body = [].concat(await get(`${OM_URL}?latitude=${j('lat')}&longitude=${j('lon')}&elevation=${j('top')}&daily=snowfall_sum&start_date=${start}&end_date=${end}&timezone=GMT`));
    if (body.length !== part.length) throw new Error('Open-Meteo: incomplete answer');
    body.forEach((b, k) => {
      const c = col.get(part[k].name);
      if (c == null) return;
      b.daily.time.forEach((date, t) => {
        const d = day(h, date), v = round(b.daily.snowfall_sum[t]);
        if (d.snow[c] == null && v != null) { d.snow[c] = v; n++; }
      });
    });
    await sleep(1000);
  }
  h.seeded = start;
  return n;
}

async function getJson(url) {
  for (let a = 1; ; a++) {
    const res = await fetch(url, { headers: { 'User-Agent': 'sniegometr-collector/1.0', Accept: 'application/json' }, signal: AbortSignal.timeout(120000) });
    if (res.ok) return res.json();
    if (a >= 3 || (res.status < 500 && res.status !== 429)) throw new Error(`HTTP ${res.status} for ${url.slice(0, 80)}`);
    await sleep(a * 10000);
  }
}

async function readJson(path) {
  try { return JSON.parse(await readFile(path, 'utf8')); }
  catch (e) { if (e.code === 'ENOENT') return null; throw e; }  // a broken file stops the run rather than starting over
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const args = process.argv.slice(2), arg = k => (args.includes(k) ? args[args.indexOf(k) + 1] : null);
  const out = arg('--out'), now = arg('--now') ? new Date(arg('--now')) : new Date();
  if (!arg('--data') || !out) { console.error('usage: history.mjs --data data.json --out history.json [--resorts resorts.json] [--seed]'); process.exit(2); }
  const data = await readJson(arg('--data')), old = await readJson(out);
  if (old && (!Array.isArray(old.days) || !Array.isArray(old.names))) throw new Error(out + ' is not a history file');
  const names = data?.om?.names ?? old?.names;
  if (!names) { console.log('history: no resort list in data or history, nothing written'); process.exit(0); }
  const h = align(old, names);
  const added = fold(h, data, now);
  let seeded = '';
  const resorts = arg('--resorts') ? await readJson(arg('--resorts')) : null;
  if (!h.seeded && resorts && (args.includes('--seed') || now.getUTCHours() < SEED_BEFORE_UTC_HOUR)) {
    try { seeded = `, seeded ${await seed(h, resorts, now, getJson)} values since ${h.seeded}`; }
    catch (e) { seeded = `, seed failed (${e.message}); will retry`; }
  }
  trim(h, now);
  h.updated = now.toISOString();
  await writeFile(out + '.tmp', JSON.stringify(h));
  await rename(out + '.tmp', out);
  const first = h.days[0]?.date ?? '-', last = h.days.at(-1)?.date ?? '-';
  console.log(`history: ${out} ${h.names.length} resorts, ${h.days.length} days (${first} to ${last}), ${added} values from this run${seeded}${h.seeded ? '' : ', not seeded yet'}`);
}
