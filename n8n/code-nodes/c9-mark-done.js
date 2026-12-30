// [C9] Mark Done: remember this email (and any proposed Away rows) so it is handled once.
const store = c9Store();
const d = c9First('Decide');
const now = Date.now();
store.c9Done = store.c9Done || {};
store.c9DoneMsgs = store.c9DoneMsgs || {};
if (d.key) store.c9Done[d.key] = now;
const msgId = c9First('Build Extraction Input').messageId;
if (msgId) store.c9DoneMsgs[msgId] = now;
for (const memo of [store.c9Done, store.c9DoneMsgs]) {
  for (const k of Object.keys(memo)) if (now - memo[k] > C9_KEEP_DAYS * 86400000) delete memo[k];
}
const writes = Array.isArray(d.away) ? d.away : (d.away ? [d.away] : []);
if (writes.length) {
  store.c9Proposed = store.c9Proposed || {};
  for (const w of writes) store.c9Proposed[w.tripKey] = now;
  store.c9LastRow = { row: Math.max(...writes.filter(w => !w.extend).map(w => w.row), (store.c9LastRow || {}).row || 0), at: now };
}
return { json: { done: d.key || '' } };
