// [C2] Normalize Trigger: one item per changed meeting. C2's own buffers are
// skipped, so moving or creating a buffer never re-triggers the planner.
const parents = [];
const seen = {};
for (const it of $input.all()) {
  const ev = it.json || {};
  if (!ev.id || seen[ev.id] || crIsBufferEvent(ev)) continue;
  seen[ev.id] = true;
  parents.push(ev);
}
let minS = Infinity, maxE = -Infinity;
for (const ev of parents) {
  const t = crEventMs(ev);
  if (t) { minS = Math.min(minS, t.s); maxE = Math.max(maxE, t.e); }
}
const span = isFinite(minS)
  ? { timeMin: new Date(minS - 4 * 3600000).toISOString(), timeMax: new Date(maxE + 4 * 3600000).toISOString() }
  : { timeMin: new Date().toISOString(), timeMax: new Date(Date.now() + 3600000).toISOString() };
return parents.map(ev => ({ json: {
  parentId: ev.id, parent: ev, cancelled: ev.status === 'cancelled',
  timeMin: span.timeMin, timeMax: span.timeMax
} }));
