// [C3] Remember Writes: after a successful PATCH, remember the task's value and
// version so the next run does not read the event again. Items arrive from
// Set Meeting Type's success output; each is matched to its write by event id.
let writes = [];
try { writes = $('Split Writes').all().map(i => i.json); } catch (e) {}
let store = {};
try { store = $getWorkflowStaticData('global'); } catch (e) {}
store.c3Done = store.c3Done || {};
store.c3Seen = store.c3Seen || {};
const now = Date.now();
const done = [];
for (const it of $input.all()) {
  const ev = it.json || {};
  const w = writes.find(x => x.gcalId === ev.id);
  if (!w) continue;
  if (String((((ev.extendedProperties || {}).private) || {}).aosMeetingType || '') !== w.ruleId) continue;
  store.c3Done[w.taskId] = { v: w.ruleId, u: w.version, g: w.gcalId, x: now + 60 * 86400000 };
  if (w.clear) delete store.c3Seen[w.taskId];
  done.push(w.taskId);
}
return [{ json: { remembered: done.length } }];
