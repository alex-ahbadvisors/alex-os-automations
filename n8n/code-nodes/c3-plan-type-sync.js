// [C3] Plan Type Sync (2026-12-25). Read-only.
// Reads the [R2a] agenda tasks (ClickUp list 901107582941, due from two days ago;
// [R2a] always sets the due date to the meeting's start minus 24 h, on create and
// on reschedule) and plans one write per task whose "Meeting type" dropdown
// changed: the private extended property aosMeetingType = <rule_id> on the Google
// event named by the task's gCal ID field, or '' (removed) when the dropdown was
// cleared. A task with a problem carries `problem` and is never written:
//   - an option with no rule_id, or a rule_id that is not active in Calendar Rules
//   - no gCal ID on the task
//   - two agenda tasks naming the same event (neither is written)
// Variables:
//   ClickUp_Meeting_Type_Field_Id  id of the "Meeting type" dropdown (required;
//                                  without it C3 does nothing)
//   Meeting_Type_Option_Map        optional JSON {"<option id or name>": "<rule_id>"};
//                                  option names below are the default map
// Workflow static data: c3Seen (the last type seen per task, so a cleared field
// can be noticed) and c3Done (confirmed on the event: not read again until the
// task changes).
const GCAL_ID_FIELD = 'f776c228-cef3-4405-aad5-0b279e2dcb8f';   // [R2a] "gCal ID"
const DEFAULT_MAP = { 'steerco': 'STEERCO', 'readout': 'READOUT', 'kickoff': 'KICKOFF',
  'working session': 'WORKING', 'conference': 'CONFERENCE', 'regular': 'DEFAULT' };
const DAY = 86400000;

let fieldId = '';
try { fieldId = String($vars.ClickUp_Meeting_Type_Field_Id || '').trim(); } catch (e) { fieldId = ''; }
if (!fieldId || fieldId === 'pending') return [];
let custom = {};
try {
  const raw = String($vars.Meeting_Type_Option_Map || '').trim();
  if (raw) custom = JSON.parse(raw);
} catch (e) { custom = {}; }
const map = {};
for (const k of Object.keys(DEFAULT_MAP)) map[k] = DEFAULT_MAP[k];
for (const k of Object.keys(custom || {})) map[String(k).trim().toLowerCase()] = String(custom[k] || '').trim().toUpperCase();
// 2026-12-28: extra pairs from the Calendar Settings sheet (meeting_type_map) win over both.
const sheetMap = (typeof csPairs === 'function') ? csPairs('meeting_type_map') : {};
for (const k of Object.keys(sheetMap)) map[k] = sheetMap[k];

// Active rule ids from the Calendar Rules table: a value C2 would not recognize is never written.
let ruleRows = [];
try { ruleRows = $('Get Calendar Rules').all().map(i => i.json); } catch (e) {}
const isTrue = v => ['true', 'yes', 'y', '1'].includes(String(v == null ? '' : v).trim().toLowerCase());
const activeIds = new Set(ruleRows.filter(r => r && !r.error && isTrue(r.active))
  .map(r => String(r.rule_id || '').trim().toUpperCase()).filter(Boolean));
if (!activeIds.size) {
  return [{ json: { taskId: '(rules)', taskName: 'Calendar Rules table', gcalId: '', ruleId: '',
    problem: 'the Calendar Rules table could not be read, so no meeting type was synced' } }];
}

let store = {};
try { store = $getWorkflowStaticData('global'); } catch (e) {}
store.c3Done = store.c3Done || {};
store.c3Seen = store.c3Seen || {};
store.c3Probed = store.c3Probed || {};
const now = Date.now();
for (const k of Object.keys(store.c3Probed)) if ((store.c3Probed[k].x || 0) < now) delete store.c3Probed[k];
for (const k of Object.keys(store.c3Done)) if ((store.c3Done[k].x || 0) < now) delete store.c3Done[k];
for (const k of Object.keys(store.c3Seen)) if ((store.c3Seen[k].x || 0) < now) delete store.c3Seen[k];

// Every page of the HTTP request arrives as its own item: { tasks: [...] }.
let pages = [];
try { pages = $('Get Agenda Tasks').all().map(i => i.json); } catch (e) {}
const tasks = [];
const seenIds = {};
for (const body of pages) {
  for (const t of (Array.isArray((body || {}).tasks) ? body.tasks : [])) {
    if (t && t.id && !seenIds[t.id]) { seenIds[t.id] = true; tasks.push(t); }
  }
}

function optionOf(field) {
  const opts = ((field.type_config || {}).options) || [];
  const v = field.value;
  if (v === null || v === undefined || v === '') return null;
  // ClickUp returns a dropdown value as the option's orderindex (number) or its id.
  const byIdx = opts.find(o => String(o.orderindex) === String(v));
  const byId = opts.find(o => String(o.id) === String(v));
  return byId || byIdx || { id: String(v), name: '' };
}

// 2026-12-30: which tasks name each event, counted over every task read. Counting only
// the planned ones missed a pair whose first task was already synced (skipped below as
// done), and the second task then overwrote or cleared the type.
const tasksPerEvent = {}, typedPerEvent = {};
for (const t of tasks) {
  const f = (Array.isArray((t || {}).custom_fields) ? t.custom_fields : []).find(x => x && x.id === GCAL_ID_FIELD);
  const g = String((f && f.value) || '').trim();
  if (!g) continue;
  tasksPerEvent[g] = (tasksPerEvent[g] || 0) + 1;
  const ty = t.custom_fields.find(x => x && x.id === fieldId);
  if (ty && optionOf(ty)) typedPerEvent[g] = true;
}

const out = [];
for (const t of tasks) {
  try {
    const fields = Array.isArray(t.custom_fields) ? t.custom_fields : [];
    const typeField = fields.find(f => f && f.id === fieldId);
    const gcal = fields.find(f => f && f.id === GCAL_ID_FIELD);
    const gcalId = String((gcal && gcal.value) || '').trim();
    const base = { taskId: t.id, taskName: String(t.name || ''), taskUrl: String(t.url || ''), gcalId,
      version: String(t.date_updated || '') };
    const opt = typeField ? optionOf(typeField) : null;
    if (!opt) {
      // Cleared: remove the saved type. A task C3 has no record of (after a
      // re-import, static data starts empty) is probed once per task version:
      // if its event still carries aosMeetingType, that is removed too.
      const seen = store.c3Seen[t.id];
      if (!seen || !seen.v) {
        if (!gcalId) continue;
        const pr = store.c3Probed[t.id];
        if (pr && pr.u === base.version && pr.g === gcalId) continue;
        out.push(Object.assign(base, { ruleId: '', option: '(empty)', clear: true, probe: true }));
        continue;
      }
      const done = store.c3Done[t.id];
      const g = gcalId || seen.g;
      if (done && done.v === '' && done.u === base.version && done.g === g) continue;
      out.push(Object.assign(base, { gcalId: g, ruleId: '', option: '(cleared)', clear: true }));
      continue;
    }
    const ruleId = map[String(opt.id).toLowerCase()] || map[String(opt.name || '').trim().toLowerCase()] || '';
    Object.assign(base, { option: String(opt.name || opt.id), ruleId });
    if (!ruleId || !/^[A-Z0-9][A-Z0-9_-]*$/.test(ruleId)) { out.push(Object.assign(base, { problem: 'unknown option' })); continue; }
    if (!activeIds.has(ruleId)) {
      out.push(Object.assign(base, { problem: 'maps to ' + ruleId + ', which is not an active row of Calendar Rules' })); continue;
    }
    if (!gcalId) { out.push(Object.assign(base, { problem: 'no gCal ID on the task' })); continue; }
    store.c3Seen[t.id] = { v: ruleId, g: gcalId, x: now + 60 * DAY };
    const done = store.c3Done[t.id];
    if (done && done.v === ruleId && done.u === base.version && done.g === gcalId) continue;
    out.push(base);
  } catch (e) {
    out.push({ taskId: String((t && t.id) || ''), taskName: String((t && t.name) || ''), gcalId: '', ruleId: '',
      problem: 'task could not be read' });
  }
}
// Two agenda tasks naming one event: write neither, tell Kendra.
// When the type is empty on all of them they agree, so the first one stands for the rest.
const emptyPair = {};
const plan = out.filter(x => {
  if (x.problem || !x.gcalId || (tasksPerEvent[x.gcalId] || 0) < 2) return true;
  if (!typedPerEvent[x.gcalId]) {
    if (emptyPair[x.gcalId]) return false;
    emptyPair[x.gcalId] = true;
    return true;
  }
  x.problem = 'two agenda tasks point at the same calendar event'; x.ruleId = '';
  return true;
});
return plan.map(j => ({ json: j }));
