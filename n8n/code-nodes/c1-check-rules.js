// [C1] Check Rules: test the trigger events against the Calendar Rules table.
// Read-only. One Slack message per event with NEW violations; a violation already
// sent is not sent again (remembered in workflow static data, pruned after the day).
let trig = { focusIds: [], triggerEvents: [] };
try { trig = $('Normalize Trigger').first().json; } catch (e) {}
let rows = [];
try { rows = $('Get Calendar Rules').all().map(i => i.json); } catch (e) {}
const rules = crNormalizeRules(rows);
// 2026-12-29: away days (off days are flagged; working-away days read windows in that zone).
let awayRows = [];
try { awayRows = $('Get Away').all().map(i => i.json); } catch (e) {}
crWithAway(rules, awayRows);
const events = $input.all().map(i => i.json).filter(e => e && e.id);
for (const ev of (trig.triggerEvents || [])) {
  if (!events.some(e => e.id === ev.id)) events.push(ev);   // the list can lag the trigger
}

let found = [];
for (const id of (trig.focusIds || [])) found = found.concat(crCheck(events, rules, { focusId: id }));
const uniq = {};
for (const v of found) uniq[v.key] = v;
found = Object.values(uniq);

let store = { c1Sent: {} };
try { store = $getWorkflowStaticData('global'); } catch (e) {}
store.c1Sent = store.c1Sent || {};
const now = Date.now();
for (const k of Object.keys(store.c1Sent)) if (store.c1Sent[k] < now) delete store.c1Sent[k];

const fresh = found.filter(v => !store.c1Sent[v.key]);
const bySubject = {};
for (const v of fresh) {
  (bySubject[v.subjectId + '|' + v.subjectStart] = bySubject[v.subjectId + '|' + v.subjectStart] || []).push(v);
  store.c1Sent[v.key] = v.subjectEnd + 2 * 86400000;
}
const out = Object.values(bySubject).map(vs => ({ json: {
  text: crSlackMessage(vs), subjectTitle: vs[0].subjectTitle, count: vs.length,
  codes: vs.map(v => v.code), rulesLoaded: rules.length
} }));
// v2 table check: a missing column or row, or a bad color number, once a day.
const tableDm = crTableDm(rules, store, now, '[C1] Calendar Rule Check');
if (tableDm) out.push({ json: { text: tableDm, subjectTitle: '(rules table)', count: 0, codes: ['TABLE'], rulesLoaded: rules.length } });
return out;
