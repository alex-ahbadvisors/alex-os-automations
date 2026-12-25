// [C3] Plan Type Sync (2026-12-25). Read-only.
// Reads the [R2a] agenda tasks (ClickUp list 901107582941) and, for each task
// whose "Meeting type" dropdown is set, plans one write: the private extended
// property aosMeetingType = <rule_id> on the Google event named by the task's
// gCal ID field. One item per task to check; a task with a problem (no gCal ID,
// an option with no rule_id) carries `problem` and is never written.
// Variables:
//   ClickUp_Meeting_Type_Field_Id  id of the "Meeting type" dropdown (required;
//                                  without it C3 does nothing)
//   Meeting_Type_Option_Map        optional JSON {"<option id or name>": "<rule_id>"};
//                                  option names below are the default map
// A task already confirmed for the same value and the same task version is
// skipped (workflow static data), so a quiet run reads no events.
const GCAL_ID_FIELD = 'f776c228-cef3-4405-aad5-0b279e2dcb8f';   // [R2a] "gCal ID"
const DEFAULT_MAP = { 'steerco': 'STEERCO', 'readout': 'READOUT', 'kickoff': 'KICKOFF',
  'working session': 'WORKING', 'conference': 'CONFERENCE', 'regular': 'DEFAULT' };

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

let store = {};
try { store = $getWorkflowStaticData('global'); } catch (e) {}
store.c3Done = store.c3Done || {};
const now = Date.now();
for (const k of Object.keys(store.c3Done)) if ((store.c3Done[k].x || 0) < now) delete store.c3Done[k];

// Every page of the HTTP request arrives as its own item: { tasks: [...] }.
const tasks = [];
const seen = {};
for (const it of $input.all()) {
  const body = it.json || {};
  for (const t of (Array.isArray(body.tasks) ? body.tasks : [])) {
    if (t && t.id && !seen[t.id]) { seen[t.id] = true; tasks.push(t); }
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

const out = [];
for (const t of tasks) {
  try {
    const fields = Array.isArray(t.custom_fields) ? t.custom_fields : [];
    const typeField = fields.find(f => f && f.id === fieldId);
    if (!typeField) continue;
    const opt = optionOf(typeField);
    if (!opt) continue;                                   // field empty: nothing to sync
    const gcal = fields.find(f => f && f.id === GCAL_ID_FIELD);
    const gcalId = String((gcal && gcal.value) || '').trim();
    const ruleId = map[String(opt.id).toLowerCase()] || map[String(opt.name || '').trim().toLowerCase()] || '';
    const base = { taskId: t.id, taskName: String(t.name || ''), taskUrl: String(t.url || ''),
      option: String(opt.name || opt.id), gcalId, ruleId, version: String(t.date_updated || '') };
    if (!ruleId || !/^[A-Z0-9][A-Z0-9_-]*$/.test(ruleId)) { out.push(Object.assign(base, { problem: 'unknown option' })); continue; }
    if (!gcalId) { out.push(Object.assign(base, { problem: 'no gCal ID on the task' })); continue; }
    const done = store.c3Done[t.id];
    if (done && done.v === ruleId && done.u === base.version && done.g === gcalId) continue;
    out.push(base);
  } catch (e) {
    out.push({ taskId: String((t && t.id) || ''), taskName: String((t && t.name) || ''), gcalId: '', ruleId: '',
      problem: 'task could not be read' });
  }
}
return out.map(j => ({ json: j }));
