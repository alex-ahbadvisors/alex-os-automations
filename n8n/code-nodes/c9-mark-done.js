// [C9] Mark Done: remember this email (and a proposed Away row) so it is handled once.
const store = c9Store();
const d = c9First('Decide');
const now = Date.now();
store.c9Done = store.c9Done || {};
if (d.key) store.c9Done[d.key] = now;
for (const k of Object.keys(store.c9Done)) if (now - store.c9Done[k] > C9_KEEP_DAYS * 86400000) delete store.c9Done[k];
if (d.away) {
  store.c9Proposed = store.c9Proposed || {};
  store.c9Proposed[d.away.tripKey] = now;
  store.c9LastRow = { row: d.away.row, at: now };
}
return { json: { done: d.key || '' } };
