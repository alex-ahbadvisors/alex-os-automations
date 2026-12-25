// [C3] Decide Type Writes. Pairs each planned task (Plan Type Sync) with the
// event read for it (Get Event, same order) and decides:
//   write    the event's aosMeetingType differs: PATCH only that key ('' removes it)
//   same     already right: nothing to do (remembered, so it is not read again)
//   skipped  the event is deleted or unreadable, or the task has a problem
// Plan only unless the n8n variable Meeting_Type_Sync_Apply is exactly "true":
// then the writes go out; otherwise Kendra gets one DM per distinct planned
// change (not repeated). Problems are DM'd once a day per task.
let apply = false;
try { apply = String($vars.Meeting_Type_Sync_Apply) === 'true'; } catch (e) { apply = false; }
let plans = [];
try { plans = $('Plan Type Sync').all().map(i => i.json); } catch (e) {}
const reads = $input.all().map(i => i.json || {});

let store = {};
try { store = $getWorkflowStaticData('global'); } catch (e) {}
store.c3Done = store.c3Done || {};
store.c3Seen = store.c3Seen || {};
store.c3Told = store.c3Told || {};
store.c3Probed = store.c3Probed || {};
const now = Date.now();
for (const k of Object.keys(store.c3Told)) if ((store.c3Told[k] || 0) < now) delete store.c3Told[k];
const DAY = 86400000;

const writes = [], lines = [], problems = [], notes = [];
plans.forEach((p, idx) => {
  try {
    const tell = (why) => {
      const k = p.taskId + '|' + why + '|' + (p.option || '');
      if (store.c3Told[k]) return;
      store.c3Told[k] = now + DAY;
      problems.push('• ' + (p.taskUrl ? '<' + p.taskUrl + '|' + p.taskName + '>' : p.taskName) + ': ' + why +
        (why === 'unknown option' ? ' ("' + p.option + '")' : ''));
    };
    if (p.problem) { tell(p.problem); return; }
    const ev = reads[idx] || {};
    const gone = /\b(404|410)\b/.test(JSON.stringify(ev.error || '')) || ev.status === 'cancelled';
    const probed = () => { store.c3Probed[p.taskId] = { u: p.version, g: p.gcalId, x: now + 60 * DAY }; };
    if (gone) {
      if (p.probe) { probed(); return; }
      if (p.clear) { delete store.c3Seen[p.taskId]; return; }   // nothing left to clear
      tell('the calendar event was deleted'); return;
    }
    if (ev.id !== p.gcalId) { tell('the calendar event could not be read'); return; }
    const have = String((((ev.extendedProperties || {}).private) || {}).aosMeetingType || '');
    if (p.probe) {
      probed();
      if (!have) return;                       // nothing stale on the event
      const nk = 'probe|' + p.gcalId + '|' + have;
      if (!store.c3Told[nk]) {
        store.c3Told[nk] = now + 60 * DAY;
        notes.push('• ' + String(ev.summary || p.taskName) + ': its ClickUp Meeting type is empty but the event still says ' +
          have + ' (no record of an earlier sync); ' + (apply ? 'removed.' : 'it would be removed.'));
      }
    }
    if (have === p.ruleId) {
      store.c3Done[p.taskId] = { v: p.ruleId, u: p.version, g: p.gcalId, x: now + 60 * DAY };
      if (p.clear) delete store.c3Seen[p.taskId];
      return;
    }
    const line = '• ' + String(ev.summary || p.taskName) + ': ' + (have || '(none)') + ' → ' + (p.ruleId || '(none)');
    if (apply) {
      writes.push({ gcalId: p.gcalId, taskId: p.taskId, ruleId: p.ruleId, version: p.version, clear: !!p.clear, line,
        body: { extendedProperties: { private: { aosMeetingType: p.ruleId } } } });
    } else {
      const k = 'plan|' + p.gcalId + '|' + have + '|' + p.ruleId;   // once per distinct change
      if (!store.c3Told[k]) { store.c3Told[k] = now + 60 * DAY; lines.push(line); }
    }
  } catch (e) {
    problems.push('• ' + String(p.taskName || p.taskId) + ': could not be checked');
  }
});

const parts = [];
if (lines.length) parts.push(':test_tube: *[C3] Meeting Type Sync, plan only.* Nothing was written. ' +
  'It would set these meeting types on the calendar:\n' + lines.join('\n'));
if (notes.length) parts.push(':broom: *[C3] Meeting Type Sync* found saved types with an empty ClickUp field:\n' + notes.join('\n'));
if (problems.length) parts.push(':warning: *[C3] Meeting Type Sync* skipped these agenda tasks:\n' + problems.join('\n'));
return [{ json: { apply, writes, anyWrites: writes.length > 0, dmText: parts.join('\n\n'), anyDm: parts.length > 0 } }];
