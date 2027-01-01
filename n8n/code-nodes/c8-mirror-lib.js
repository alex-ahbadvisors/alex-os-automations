// [C8] Calendar Sheet Mirror (2026-12-28). Kendra and Alex edit the Google Sheet
// "Calendar Settings"; the calendar workflows read only n8n tables. This copies the
// sheet's Settings, Calendar Rules and Conferences tabs into the n8n tables Calendar
// Settings, Calendar Rules and Conferences: once a day and when someone clicks Sync now.
// It adds and updates rows, matched on the key column (key / rule_id / name), and
// never deletes one: a rule is retired by setting active to false. A row it can't
// read is skipped and named, and the n8n row keeps its old value.
const SYS = ['id', 'createdAt', 'updatedAt', 'row_number'];
function mRaw(node) { try { return $(node).all().map(i => i.json || {}); } catch (e) { return []; } }
function mFailed(node) { return mRaw(node).some(r => r && r.error); }
function mRows(node) {
  return mRaw(node).filter(r => r && !r.error && Object.keys(r).some(k => !SYS.includes(k) && !mBlank(r[k]) && r[k] !== false && String(r[k]).trim().toUpperCase() !== 'FALSE'));
}
function mBlank(v) { return v === null || v === undefined || String(v).trim() === ''; }
function mIsDateCol(c) { return /(^|_)date$/.test(c); }
function mIsTimeCol(c) { return /_start$/.test(c); }
function mNormDate(v) {
  if (typeof v === 'number' && v > 20000 && v < 80000) {
    return new Date(Date.UTC(1899, 11, 30) + v * 86400000).toISOString().slice(0, 10);
  }
  const s = String(v).trim();
  if (/^\d{4}-\d{2}-\d{2}T/.test(s)) return s.slice(0, 10);
  const m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  if (m) return m[3] + '-' + m[1].padStart(2, '0') + '-' + m[2].padStart(2, '0');
  return s;
}
function mNormTime(v) {
  if (typeof v === 'number' && v >= 0 && v < 1) {
    const t = Math.round(v * 1440);
    return String(Math.floor(t / 60)).padStart(2, '0') + ':' + String(t % 60).padStart(2, '0');
  }
  const s = String(v).trim().toLowerCase();
  const m = s.match(/^(\d{1,2}):(\d{2})(?::\d{2})?\s*(am|pm)?$/);
  if (!m) return String(v).trim();
  let h = Number(m[1]);
  if (m[3] === 'pm' && h < 12) h += 12;
  if (m[3] === 'am' && h === 12) h = 0;
  return String(h).padStart(2, '0') + ':' + m[2];
}
function mNorm(col, v) {
  if (mBlank(v)) return '';
  if (mIsDateCol(col)) return mNormDate(v);
  if (mIsTimeCol(col)) return mNormTime(v);
  return v;
}
function mTypeOf(rows, col) {
  for (const r of rows) {
    const v = r[col];
    if (v === null || v === undefined || v === '') continue;
    return typeof v;
  }
  return 'string';
}
// Sheet value -> the type the n8n column already holds.
function mConvert(col, v, type) {
  if (mBlank(v)) return { ok: true, v: type === 'string' ? '' : null };
  if (type === 'number') {
    const n = Number(String(v).replace(/,/g, '').trim());
    return isFinite(n) ? { ok: true, v: n } : { ok: false };
  }
  if (type === 'boolean') {
    const s = String(v).trim().toLowerCase();
    if (['true', 'yes', 'y', '1'].includes(s)) return { ok: true, v: true };
    if (['false', 'no', 'n', '0'].includes(s)) return { ok: true, v: false };
    return { ok: false };
  }
  return { ok: true, v: String(mNorm(col, v)).trim() };
}
function mSame(col, a, b) {
  if (mBlank(a) && mBlank(b)) return true;
  return String(mNorm(col, a)).trim().toLowerCase() === String(mNorm(col, b)).trim().toLowerCase();
}
function mShow(v) { return mBlank(v) ? '(blank)' : String(v); }
// One tab against one table.
//   fixedCols: the table's columns when it may start empty (Calendar Settings);
//   rename: sheet header -> table column (Settings: Key -> key, Value -> value).
function mPlan(sheetNode, tableNode, keyCol, label, fixedCols, rename, allowEmpty) {
  const out = { label, updates: [], changes: [], problems: [], skipped: '' };
  if (mFailed(tableNode)) { out.skipped = 'the n8n table ' + label + ' could not be read, so nothing was copied to it'; return out; }
  const table = mRows(tableNode);
  const ren = rename || {};
  const sheet = mRows(sheetNode).map(r => {
    const o = {};
    for (const k of Object.keys(r)) o[ren[k] || k] = r[k];
    return o;
  }).filter(r => Object.keys(r).some(k => k !== 'row_number' && !SYS.includes(k) && !mBlank(r[k]) && r[k] !== false && String(r[k]).trim().toLowerCase() !== 'false')); // pre-formatted blank rows (only an unticked checkbox) are not data
  // A tab that may be empty (Away: no trips yet) is fine when it was read.
  if (!sheet.length && allowEmpty && !mFailed(sheetNode)) {
    const left = {};
    for (const r of table) { const k = String(r[keyCol] == null ? '' : r[keyCol]).trim(); if (k) left[k] = r; }
    mMissingAway(out, left, new Set(), label);
    return out;
  }
  if (!sheet.length) { out.skipped = 'the ' + label + ' tab is empty or could not be read, so nothing was copied'; return out; }
  if (!fixedCols && !table.length) { out.skipped = 'the n8n table ' + label + ' is empty, so nothing was copied (run the one-time seed first)'; return out; }
  const cols = fixedCols ? fixedCols.slice() : [];
  if (!fixedCols) for (const r of table) for (const k of Object.keys(r)) if (!SYS.includes(k) && !cols.includes(k)) cols.push(k);
  const types = {};
  for (const c of cols) types[c] = fixedCols ? 'string' : mTypeOf(table, c);
  const byKey = {};
  for (const r of table) { const k = String(r[keyCol] == null ? '' : r[keyCol]).trim(); if (k) byKey[k] = r; }
  const sheetCols = new Set();
  for (const r of sheet) for (const k of Object.keys(r)) if (!SYS.includes(k)) sheetCols.add(k);
  if (!sheetCols.has(keyCol)) { out.skipped = 'the ' + label + ' tab has no ' + keyCol + ' column, so nothing was copied'; return out; }
  if (!fixedCols) {
    for (const c of sheetCols) {
      if (!cols.includes(c)) out.problems.push('the ' + label + ' tab has a column "' + c + '" that the n8n table doesn\'t, so it isn\'t copied (ask Alex)');
    }
  }
  const seen = new Set();
  sheet.forEach((r, i) => {
    const rowNo = r.row_number || (i + 2);
    const key = String(r[keyCol] == null ? '' : r[keyCol]).trim();
    const filled = cols.some(c => !mBlank(r[c]));
    if (!key) { if (filled) out.problems.push(label + ' row ' + rowNo + ' has no ' + keyCol + ', so it was skipped'); return; }
    if (seen.has(key)) { out.problems.push(label + ': ' + key + ' is on the tab twice; only the first row was copied'); return; }
    seen.add(key);
    const old = byKey[key];
    const row = {};
    const bad = [];
    for (const c of cols) {
      if (!sheetCols.has(c)) { if (old) row[c] = old[c]; continue; }
      const cv = mConvert(c, r[c], types[c]);
      if (!cv.ok) bad.push(c); else row[c] = cv.v;
    }
    row[keyCol] = key;
    if (bad.length) { out.problems.push(label + ': ' + key + ' has ' + bad.join(', ') + ' in a form the table can\'t take, so the row wasn\'t copied'); return; }
    const diff = old ? cols.filter(c => !mSame(c, old[c], row[c])) : cols.filter(c => !mBlank(row[c]));
    if (!diff.length) return;
    out.updates.push(row);
    out.changes.push(old
      ? key + ' (' + diff.map(c => c + ' ' + mShow(old[c]) + ' → ' + mShow(row[c])).join('; ') + ')'
      : key + ' (new)');
  });
  if (!fixedCols) {
    for (const k of Object.keys(byKey)) {
      if (!seen.has(k)) out.problems.push(label + ': ' + k + ' is in n8n but not on the tab, so it was left as it is (set active to false on the tab to retire it)');
    }
  }
  // 2026-12-30: the Away tab gets new rows by hand, so a row deleted or renamed there used
  // to keep running in n8n with no word. Only an active row whose dates are not over counts.
  if (fixedCols && allowEmpty) mMissingAway(out, byKey, seen, label);
  return out;
}
function mMissingAway(out, byKey, seen, label) {
  const today = new Date(Date.now()).toISOString().slice(0, 10);
  for (const k of Object.keys(byKey)) {
    if (seen.has(k)) continue;
    const r = byKey[k];
    if (!['true', 'yes', 'y', '1'].includes(String(r.active == null ? '' : r.active).trim().toLowerCase())) continue;
    const end = mNormDate(r.end_date || r.start_date || '');
    if (end && end < today) continue;
    out.problems.push(label + ': *' + k + '* (' + mShow(r.start_date) + ' to ' + mShow(r.end_date) + ') is no longer on the tab, but n8n still uses it. ' +
      'If it was deleted or renamed, add a row with that exact name and active unticked, then Sync now');
  }
}
const RULES_PLAN = () => mPlan('Read Rules Tab', 'Get Calendar Rules', 'rule_id', 'Calendar Rules');
const CONF_PLAN = () => mPlan('Read Conferences Tab', 'Get Conferences', 'name', 'Conferences');
// 2026-12-29: the Away tab (days off, days Alex works from another zone). Fixed
// columns, so it copies into an empty table; every value is text.
const AWAY_COLS = ['name', 'start_date', 'end_date', 'kind', 'timezone', 'work_start', 'work_end', 'hours_in', 'active', 'notes'];
const AWAY_PLAN = () => mPlan('Read Away Tab', 'Get Away', 'name', 'Away', AWAY_COLS, null, true);
const SETTINGS_PLAN = () => mPlan('Read Settings Tab', 'Get Calendar Settings', 'key', 'Calendar Settings',
  ['key', 'value'], { Key: 'key', Value: 'value' });
// ===== end c8-mirror-lib =====
