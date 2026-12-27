// Tests the weekly housekeeping block in the export workflow's Build Summary node.
// Synthetic data only. Run: node scripts/tests/test-export-housekeeping.js
const fs = require('fs');
const path = require('path');
const assert = require('assert');
// Find S1 by workflow id, so the test survives file renames.
const dir = path.join(__dirname, '..', '..', 'n8n-workflows');
const wf = fs.readdirSync(dir).filter(f => f.endsWith('.json'))
  .map(f => JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8')))
  .find(w => w.id === 'DKrAVjDY2QDLr72W');
if (!wf) throw new Error('S1 (DKrAVjDY2QDLr72W) not found in n8n-workflows/');
const js = wf.nodes.find(n => n.name === 'Build Summary').parameters.jsCode;
let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log('ok  ' + name); };
const run = (workflows) => {
  const data = { 'Apply Description': workflows, 'Filter Changed Only': [], 'Get Export Workflows': workflows };
  const $ = n => ({ all: () => (data[n] || []).map(json => ({ json })) });
  return new Function('$', js)($)[0].json.slackMessage;
};
const call = id => ({ type: 'n8n-nodes-base.executeWorkflow', parameters: { workflowId: { __rl: true, value: id } } });
const agentTool = id => ({ type: '@n8n/n8n-nodes-langchain.toolWorkflow', parameters: { workflowId: { value: id } } });

t('clean set reports all clear', () => {
  const m = run([
    { id: 'T1', name: '[Tool | S] Do Thing (used by E1, M2)', nodes: [] },
    { id: 'W1', name: '[E1] Email', nodes: [call('T1')] },
    { id: 'W2', name: '[M2] Meeting', nodes: [agentTool('T1')] },
  ]);
  assert.ok(/Housekeeping:\* names, tool callers and ClickUp prompts all check out/.test(m), m);
});
t('a tool with a stale used-by list is flagged', () => {
  const m = run([
    { id: 'T1', name: '[Tool | S] Do Thing (used by E1)', nodes: [] },
    { id: 'W1', name: '[E1] Email', nodes: [call('T1')] },
    { id: 'W2', name: '[A1] Abel', nodes: [call('T1')] },
  ]);
  assert.ok(m.includes('name says E1; actually called by A1, E1'), m);
});
t('an unused tool with a caller is flagged; an unused tool without one is not', () => {
  const m = run([
    { id: 'T1', name: '[Tool | M] Agenda (unused; kept for revival)', nodes: [] },
    { id: 'T2', name: '[Tool | M] Other (unused)', nodes: [] },
    { id: 'W1', name: '[M4] Prep', nodes: [call('T1')] },
  ]);
  assert.ok(m.includes('Agenda (unused; kept for revival): name says unused; actually called by M4'), m);
  assert.ok(!m.includes('Other (unused):'), m);
});
t('names without a prefix are flagged', () => {
  const m = run([{ id: 'X', name: 'Fetch Prompt (Sub-Workflow)', nodes: [] }]);
  assert.ok(m.includes('Names without a [X1] or [Tool | X] prefix: Fetch Prompt (Sub-Workflow)'), m);
});
t('archived workflows are ignored', () => {
  const m = run([{ id: 'X', name: 'old thing', isArchived: true, nodes: [] }]);
  assert.ok(m.includes('all check out'), m);
});
t('an uncatalogued ClickUp task is flagged with its reader', () => {
  const m = run([{ id: 'W', name: '[M1] Capture', nodes: [{ type: 'n8n-nodes-base.clickUp', parameters: { operation: 'get', id: '868zzzz99' } }] }]);
  assert.ok(m.includes('ClickUp task 868zzzz99 read by M1 is not in the prompt catalog'), m);
});
t('a catalogued stale prompt is flagged; a good one is not', () => {
  const m = run([{ id: 'W', name: '[E1] Email', nodes: [
    { type: 'n8n-nodes-base.executeWorkflow', parameters: { workflowInputs: { value: { clickup_id: '868gvgnzd' } } } },
    { type: 'n8n-nodes-base.clickUp', parameters: { id: '868fjh16h' } }] }]);
  assert.ok(m.includes('868gvgnzd ([MERGED] How to create to-do shell from emails) read by E1: merged into 868ehnmmh'), m);
  assert.ok(!m.includes('868fjh16h'), m);
});
t('numeric IDs (lists, teams) are not mistaken for tasks', () => {
  const m = run([{ id: 'W', name: '[E1] Email', nodes: [{ type: 'x', parameters: { list: '861234567' } }] }]);
  assert.ok(m.includes('all check out'), m);
});
t('the export summary lines are unchanged', () => {
  const m = run([{ id: 'W', name: '[E1] Email', nodes: [] }]);
  assert.ok(m.startsWith('*n8n Workflow Export Complete*\n1 workflows tracked | 0 pushed to GitHub'), m);
});
t('the export workflow does not flag its own catalog', () => {
  const m = run([{ id: 'S', name: '[S1] Backup', nodes: [{ type: 'n8n-nodes-base.code', parameters: { jsCode: wf.nodes.find(n => n.name === 'Build Summary').parameters.jsCode } }] }]);
  assert.ok(m.includes('all check out'), m);
});
console.log(pass + ' checks passed, 0 failed');
