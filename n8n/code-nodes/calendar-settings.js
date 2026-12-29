// [Calendar Settings] 2026-12-28 (Alex: "she shouldn't have to dig through code").
// Every number and word list Alex or Kendra may tune is one row of the Settings tab
// in the Google Sheet "Calendar Settings". [C8] Calendar Sheet Mirror copies that tab
// into the n8n table Calendar Settings (columns key, value) once a day and on demand,
// and the node 'Get Calendar Settings' reads the table. For each setting: the table's
// value, else the old n8n variable (if one existed), else the default written here.
// A value that can't be read keeps the default and its key goes into CS_IGNORED, so
// the workflow can say so instead of failing silently.
const CS_NODE = 'Get Calendar Settings';
const CS_IGNORED = [];
const CS_VALUES = (function () {
  const out = {};
  let rows = [];
  try { rows = $(CS_NODE).all().map(i => i.json || {}); } catch (e) { rows = []; }
  const field = (r, name) => {
    for (const k of Object.keys(r || {})) if (String(k).trim().toLowerCase() === name) return r[k];
    return undefined;
  };
  for (const r of rows) {
    const k = String(field(r, 'key') == null ? '' : field(r, 'key')).trim().toLowerCase();
    const v = field(r, 'value');
    if (k && v !== undefined && v !== null && String(v).trim() !== '') out[k] = String(v).trim();
  }
  return out;
})();
function csRaw(key, varName) {
  if (Object.prototype.hasOwnProperty.call(CS_VALUES, key)) return CS_VALUES[key];
  if (varName) { try { const v = $vars[varName]; if (v != null && String(v).trim() !== '') return String(v).trim(); } catch (e) {} }
  return null;
}
function csBad(key) { if (!CS_IGNORED.includes(key)) CS_IGNORED.push(key); }
// A number between lo and hi ("30", "30 min").
function csNum(key, varName, dflt, lo, hi) {
  const raw = csRaw(key, varName);
  if (raw === null) return dflt;
  const m = String(raw).replace(/,/g, '').match(/-?\d+(\.\d+)?/);
  const n = m ? Number(m[0]) : NaN;
  if (!isFinite(n) || n < lo || n > hi) { csBad(key); return dflt; }
  return n;
}
// Words separated by commas, lower-cased.
function csList(key, varName, dflt) {
  const split = s => String(s).split(',').map(x => x.trim().toLowerCase()).filter(Boolean);
  const raw = csRaw(key, varName);
  if (raw === null) return split(dflt);
  const out = split(raw);
  if (!out.length) { csBad(key); return split(dflt); }
  return out;
}
// A time of day as minutes after midnight: "10:00 AM", "9:30", "18:00", "6pm", or a
// Sheets time value (a fraction of a day).
function csTime(key, dfltMin) {
  const raw = csRaw(key, null);
  if (raw === null) return dfltMin;
  const s = String(raw).trim().toLowerCase();
  let min = NaN;
  if (/^0?\.\d+$/.test(s)) min = Math.round(Number(s) * 1440);
  else {
    const m = s.match(/^(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*(am|pm|a\.m\.|p\.m\.)?$/);
    if (m) {
      let h = Number(m[1]); const mm = Number(m[2] || 0); const ap = (m[3] || '').replace(/\./g, '');
      if (ap === 'pm' && h < 12) h += 12;
      if (ap === 'am' && h === 12) h = 0;
      if (h <= 24 && mm < 60) min = h * 60 + mm;
    }
  }
  if (!isFinite(min) || min < 0 || min > 1440) { csBad(key); return dfltMin; }
  return min;
}
// "JFK=75, EWR=75" -> { JFK: 75, EWR: 75 }. Any unreadable entry marks the key.
function csNumMap(key, dflt) {
  const raw = csRaw(key, null);
  if (raw === null) return Object.assign({}, dflt);
  const out = {};
  let bad = false;
  for (const part of String(raw).split(',').map(x => x.trim()).filter(Boolean)) {
    const m = part.match(/^([A-Za-z]{3})\s*[=:]\s*(\d+)\s*(min)?$/i);
    if (m) out[m[1].toUpperCase()] = Number(m[2]); else bad = true;
  }
  if (bad || !Object.keys(out).length) csBad(key);
  return Object.keys(out).length ? out : Object.assign({}, dflt);
}
// "Board meeting = STEERCO, Pitch = INTRO" -> { 'board meeting': 'STEERCO', pitch: 'INTRO' }.
function csPairs(key) {
  const raw = csRaw(key, null);
  if (raw === null) return {};
  const out = {};
  for (const part of String(raw).split(',').map(x => x.trim()).filter(Boolean)) {
    const i = part.indexOf('=');
    const k = i > 0 ? part.slice(0, i).trim().toLowerCase() : '';
    const v = i > 0 ? part.slice(i + 1).trim().toUpperCase() : '';
    if (k && /^[A-Z0-9-]+$/.test(v)) out[k] = v; else csBad(key);
  }
  return out;
}
// One line for a Slack post or EA summary; empty when every setting was read.
function csIgnoredNote() {
  return CS_IGNORED.length
    ? 'Calendar Settings: could not read ' + CS_IGNORED.join(', ') + ', so the default was used.'
    : '';
}
