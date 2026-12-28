// R2d attendance 2026-12-28: which overlaps are real conflicts.
//   fixed    1:1s, meals, calls, anything untyped: there for the whole span
//   session  keynotes, panels, talks: also the whole span
//   drop-in  parties, receptions, happy hours, meet & greets, booths: come and go
// Two fixed/session events that overlap conflict. Two drop-ins never do. A drop-in
// against a fixed/session event conflicts only when less than MIN_STAY minutes of
// the drop-in is left free of Alex's fixed/session events in the window C7 reads.
function kwList(name, dflt) {
  let s = dflt;
  try { if ($vars[name]) s = String($vars[name]); } catch (x) {}
  return s.split(',').map(k => k.trim().toLowerCase()).filter(Boolean);
}
const DROPIN_KW = kwList('R2d_Dropin_Keywords',
  'party,parties,happy hour,reception,mixer,meet & greet,meet and greet,meet-and-greet,cocktail party,cocktail hour,' +
  'after-party,afterparty,open house,lounge,vip,activation,booth,soiree,soirée,celebration,🎉,🥂,🍸');
const SESSION_KW = kwList('R2d_Session_Keywords', 'keynote,panel,session,talk,fireside,masterclass,workshop,showcase');
let MIN_STAY = 30;
try { const v = Number($vars.R2d_Dropin_Min_Stay_Min); if (v > 0) MIN_STAY = v; } catch (x) {}
function kwEsc(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }
function hasKw(text, kws) {
  const t = String(text || '').toLowerCase();
  return kws.some(k => /^[a-z0-9]/.test(k)
    ? new RegExp('(^|[^a-z0-9])' + kwEsc(k) + 's?(?=$|[^a-z0-9])').test(t)
    : t.includes(k));
}
function attendance(e) {
  const t = String((e || {}).summary || '');
  // A meeting Kendra typed (C3 copies the type onto the event) or a 1:1 is fixed.
  if ((((e || {}).extendedProperties || {}).private || {}).aosMeetingType) return 'fixed';
  if (/(^|[^0-9])1\s*[:\-–]\s*1([^0-9]|$)|one[\s-]on[\s-]one/i.test(t)) return 'fixed';
  if (hasKw(t, DROPIN_KW)) return 'dropin';
  if (hasKw(t, SESSION_KW)) return 'session';
  return 'fixed';
}
// "Reservation at Golden Dumpling" next to "Lunch at Golden Dumpling" is one meal.
const RES_STOP = ['the', 'and', 'for', 'restaurant', 'bar', 'grill', 'kitchen', 'cafe', 'las', 'vegas', 'new', 'york',
  'nyc', 'modern', 'table', 'party', 'people', 'guests', 'reservation', 'confirmed', 'dinner', 'lunch', 'breakfast', 'brunch'];
function sameMeal(r, rStart, o, oStart) {
  const t = String((r || {}).summary || '');
  if (!/\breservation\b/i.test(t) || r === o) return false;
  if (!(Math.abs(rStart - oStart) <= 30 * 60000)) return false;
  const m = t.match(/\breservation\b[^a-z0-9]*(?:for\s+\d+\s+)?(?:at|@|for|-|:)?\s*(.+)$/i);
  const toks = (m ? m[1] : t).toLowerCase().split(/[^a-z0-9]+/).filter(w => w.length >= 3 && !RES_STOP.includes(w));
  const other = (String((o || {}).summary || '') + ' ' + String((o || {}).location || '')).toLowerCase();
  return toks.length > 0 && toks.some(w => other.includes(w));
}
const trigObj = Object.assign({}, trigEv, { summary: trigEv.summary || trigTitle });
const trigIsDupe = cands.some(o => sameMeal(trigObj, trigStart, o.ev, o.evStart));
const pool = [{ ev: trigObj, evStart: trigStart }].concat(cands);
const live = trigIsDupe ? [] : cands.filter(c => !pool.some(o => o !== c && sameMeal(c.ev, c.evStart, o.ev, o.evStart)));
const trigClass = attendance(trigObj);
const spans = [{ s: trigStart, e: trigEnd, cls: trigClass }].concat(
  live.map(c => ({ s: c.evStart, e: c.evEnd, cls: attendance(c.ev) })));
function freeMin(d) {
  const iv = spans.filter(x => x !== d && x.cls !== 'dropin')
    .map(x => [Math.max(d.s, x.s), Math.min(d.e, x.e)]).filter(x => x[0] < x[1]).sort((a, b) => a[0] - b[0]);
  let covered = 0, cur = d.s;
  for (const [a, b] of iv) { const a2 = Math.max(a, cur); if (b > a2) { covered += b - a2; cur = b; } }
  return Math.max(0, Math.round((d.e - d.s - covered) / 60000));
}
live.forEach((c, i) => {
  const span = spans[i + 1];
  if (trigClass === 'dropin' && span.cls === 'dropin') return;
  let note = '';
  if (trigClass === 'dropin' || span.cls === 'dropin') {
    const d = trigClass === 'dropin' ? spans[0] : span;
    const free = freeMin(d);
    if (free >= MIN_STAY) return;
    note = 'drop-in, only ' + free + ' min free';
  }
  const out = Object.assign({}, c);
  delete out.ev; delete out.evStart; delete out.evEnd;
  if (note) out.note = note;
  conflicts.push(out);
});
