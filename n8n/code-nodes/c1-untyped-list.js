// [C1] Untyped List: Kendra's morning list (v2, 2026-12-25). Read-only.
// Upcoming meetings created or changed since the last weekday run that have no
// type (they resolved to DEFAULT, the 10-minute decompress), so Kendra can set
// the Google colour for their type in Vimcal. Every untyped meeting is listed
// (Alex, 2026-12-25). ONLY_LIKELY_IMPORTANT = true would list only meetings with
// someone from outside ahbadvisors.com, 45 minutes or longer and not recurring,
// and count the rest on the last line. This whole list is off in C1: [C3] and the
// ClickUp view "Needs a meeting type" replaced it.
// Each meeting is listed once (remembered in workflow static data until it ends).
// Returns no item when there is nothing to list, so no DM is sent.
// v1 has no buttons; writing aosMeetingType from Slack is a follow-up.
const COLOR_NAMES = { '1': 'Lavender', '2': 'Sage', '3': 'Grape', '4': 'Flamingo', '5': 'Banana', '6': 'Tangerine',
  '7': 'Peacock', '8': 'Graphite', '9': 'Blueberry', '10': 'Basil', '11': 'Tomato' };
const ONLY_LIKELY_IMPORTANT = false;
const MIN_LISTED_MIN = 45;
const MAX_LINES = 25;

let rows = [];
try { rows = $('Get Calendar Rules (Untyped)').all().map(i => i.json); } catch (e) {}
const rules = crNormalizeRules(rows);
let confRows = [];
try { confRows = $('Get Conferences (Untyped)').all().map(i => i.json); } catch (e) {}
crWithConferences(rules, confRows);
if (!rules.length) return [];

const now = Date.now();
// Monday looks back to Friday's run; every other weekday to yesterday's.
const lookbackH = crParts(now).wd === 1 ? 72 : 24;
const cutoff = now - lookbackH * 3600000;

let store = {};
try { store = $getWorkflowStaticData('global'); } catch (e) {}
store.c1Untyped = store.c1Untyped || {};
for (const k of Object.keys(store.c1Untyped)) if (store.c1Untyped[k] < now) delete store.c1Untyped[k];

const listed = [];
let others = 0;
const skipped = [];
for (const it of $input.all()) {
  const ev = it.json || {};
  try {
    if (!ev.id || crIsBufferEvent(ev) || crIsReclaimNoise(ev) || !crIsLive(ev)) continue;
    if (Array.isArray(ev.recurrence) && ev.recurrence.length) continue;
    const t = crEventMs(ev);
    if (t.s < now) continue;
    const touched = Math.max(Date.parse(ev.updated || '') || 0, Date.parse(ev.created || '') || 0);
    if (touched < cutoff) continue;
    if (String(crPriv(ev).aosMeetingType || '').trim()) continue;   // a type was saved on purpose
    const rule = crClassify(ev, rules);
    const untyped = rule ? rule.id.toUpperCase() === CR_DEFAULT_ID : crIsRealMeeting(ev);
    if (!untyped) continue;
    const important = !ONLY_LIKELY_IMPORTANT || crGuests(ev).some(crIsOutside) && (t.e - t.s) >= MIN_LISTED_MIN * 60000 && !ev.recurringEventId;
    if (!important) { others++; continue; }
    if (store.c1Untyped[ev.id]) continue;
    listed.push({ ev, t });
  } catch (e) {
    skipped.push(String(ev.id || '(no id)'));   // a bad event is skipped and counted, never fatal
  }
}
if (!listed.length) return [];

listed.sort((a, b) => a.t.s - b.t.s);
const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const lines = listed.slice(0, MAX_LINES).map(({ ev, t }) => {
  const n = ((ev.attendees || []).filter(a => a && !a.resource)).length;
  const title = esc(String(ev.summary || '(no title)').trim() || '(no title)');
  return '• ' + crFmtDay(t.s) + ' ' + crFmtTime(t.s) + '  ' + (ev.htmlLink ? '<' + ev.htmlLink + '|' + title + '>' : title) +
    ' (' + n + ' attendee' + (n === 1 ? '' : 's') + ')';
});
if (listed.length > MAX_LINES) lines.push('• +' + (listed.length - MAX_LINES) + ' more');
for (const { ev, t } of listed) store.c1Untyped[ev.id] = t.e + 2 * 86400000;

// The colour key, built from the Calendar Rules table (color_ids column).
const key = rules.filter(r => r.colorIds.length && ![CR_DEFAULT_ID, CR_TRAVEL_ID].includes(r.id.toUpperCase()))
  .map(r => r.type + ' = ' + r.colorIds.map(c => COLOR_NAMES[c] || c).join('/'));
const how = key.length
  ? 'Set the Google colour for its type in Vimcal (' + key.join(', ') + ').'
  : 'Set the Google colour for its type in Vimcal (no colours are set yet: fill the color_ids column of the Calendar Rules table).';
const dflt = crSpecial(rules, CR_DEFAULT_ID);
const dfltAfter = dflt ? dflt.after : 10;

const text = [':label: *Meetings with no type* (new or changed since ' + (lookbackH === 72 ? 'Friday' : 'yesterday') + ')',
  how + ' Leave it if it really has no type.']
  .concat(lines)
  .concat(ONLY_LIKELY_IMPORTANT ? [others + ' other meeting' + (others === 1 ? '' : 's') + ' got the default ' + dfltAfter + '-minute buffer.'] : [])
  .concat(skipped.length ? ['_' + skipped.length + ' event(s) could not be read and were skipped._'] : [])
  .join('\n');
return [{ json: { text, count: listed.length, others, skipped } }];
