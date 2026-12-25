// [C2] Remember Span (v2): after Nudge Neighbour succeeded, record the span of
// the meeting that caused the nudges, so the next run does not nudge again. A
// meeting is recorded only when every one of its nudges succeeded; otherwise
// its next run retries them (the failed one has already DM'd Kendra).
let acts = [];
try { acts = $('Split Actions').all().map(i => i.json).filter(a => a && a.op === 'nudge' && a.spanUpdate); } catch (e) {}
let store = {};
try { store = $getWorkflowStaticData('global'); } catch (e) {}
store.c2Span = store.c2Span || {};
const ok = {};
for (const it of $input.all()) {
  const id = (it.json || {}).id;
  for (const a of acts) if (a.parentId === id) (ok[a.spanUpdate.id] = ok[a.spanUpdate.id] || new Set()).add(id);
}
const recorded = [];
for (const a of acts) {
  const u = a.spanUpdate;
  if (recorded.includes(u.id) || !ok[u.id] || ok[u.id].size < a.nudgeCount) continue;
  store.c2Span[u.id] = { k: u.k, s: u.s, e: u.e, x: u.x };
  recorded.push(u.id);
}
return [{ json: { recorded } }];
