// Tests the section pickers that feed E1, E2 and E4 one part of a merged ClickUp SOP.
// Synthetic SOPs only; they copy the heading layout of 868ehnmmh and 868g137j8, not their text.
// Run: node scripts/tests/test-merged-prompt-sections.js
const fs = require('fs');
const path = require('path');
const assert = require('assert');

const dir = path.join(__dirname, '..', '..', 'n8n-workflows');
const byId = Object.fromEntries(fs.readdirSync(dir).filter(f => f.endsWith('.json'))
  .map(f => JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'))).map(w => [w.id, w]));
const wf = id => { const w = byId[id]; if (!w) throw new Error(id + ' not found'); return w; };
const node = (w, name) => { const n = w.nodes.find(x => x.name === name); if (!n) throw new Error(name + ' missing in ' + w.name); return n; };
const TOOL = wf('DvSBQSUtfhIdjCVR'), E1 = wf('BZpys9OcMz0suz0Y'), E2 = wf('keaJKDb9Gjd6nMzg'), E4 = wf('1X3klrjtD144pc3E');

// Runs a Code node with $input and $('Node') stubs.
const run = (n, input, refs = {}) => new Function('$input', '$', n.parameters.jsCode)(
  { first: () => ({ json: input }) }, name => ({ first: () => ({ json: refs[name] }) }))[0].json;

const EMAIL_SOP = [
  '# Purpose', 'Manual and automated routes.', '## Part A: Manual', 'Step 1: do the thing.',
  '## Part B: Automated', 'The automation runs two prompts.', '',
  '**Prompt 1: task shell (one parent task per email)**', '', '```swift',
  'SHELL PROMPT BODY', '{ "task_title": "..." }', '```', '',
  '**Prompt 2: task extraction (a validated list of tasks)**', '', '```typescript',
  'EXTRACT PROMPT BODY', '{ "tasks": [] }', '```', '', '## Outputs:', '* Each email has a task.', '# FAQs', 'Q: Which space?',
].join('\n');
// ClickUp's text_content drops the markdown marks.
const EMAIL_SOP_PLAIN = EMAIL_SOP.replace(/\*\*|^#+ /gm, '');
const ACK_SOP = ['# Purpose', 'Ack fast.', '# Procedure', 'Step 5: draft the ack.', '# Approved language', '"Got it."',
  '# Short EA emails (asks, not acks)', 'ASK: confirm Thursday?', '# FAQs', 'Q: VIP off-hours?'].join('\n');

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log('ok  ' + name); };

t('tool: E1 gets only Prompt 1, without code fences', () => {
  const req = { clickup_id: '868ehnmmh', section: 'Prompt 1:', section_end: 'Prompt 2:' };
  for (const sop of [EMAIL_SOP, EMAIL_SOP_PLAIN]) {
    const r = run(node(TOOL, 'Pick Section (api)'), { clickup_id: '868ehnmmh', name: 'x', content: sop }, { 'Receive Prompt Request': req });
    assert.ok(r.content.includes('SHELL PROMPT BODY'));
    assert.ok(!r.content.includes('EXTRACT PROMPT BODY'));
    assert.ok(!r.content.includes('Step 1') && !r.content.includes('```'));
    assert.strictEqual(r.name, 'x');
  }
});
t('tool: no section means the whole task, as before', () => {
  const r = run(node(TOOL, 'Pick Section (api)'), { content: EMAIL_SOP }, { 'Receive Prompt Request': { clickup_id: 'abc' } });
  assert.strictEqual(r.content, EMAIL_SOP);
});
t('tool: a renamed heading fails the run instead of sending the whole SOP', () => {
  assert.throws(() => run(node(TOOL, 'Pick Section (api)'), { content: 'no prompts here' },
    { 'Receive Prompt Request': { section: 'Prompt 1:', section_end: 'Prompt 2:' } }), /not found/);
});
t('tool: both return branches feed Pick Section', () => {
  for (const src of ['Return Cached Prompt', 'Return API Prompt'])
    assert.strictEqual(TOOL.connections[src].main[0][0].node, src.includes('Cached') ? 'Pick Section (cache)' : 'Pick Section (api)');
  assert.strictEqual(node(TOOL, 'Pick Section (cache)').parameters.jsCode, node(TOOL, 'Pick Section (api)').parameters.jsCode);
});
t('E1 asks the tool for 868ehnmmh, Prompt 1', () => {
  const v = node(E1, 'Fetch Email Shell Prompt').parameters.workflowInputs.value;
  assert.deepStrictEqual(v, { clickup_id: '868ehnmmh', section: 'Prompt 1:', section_end: 'Prompt 2:' });
});
t('E2 reads 868ehnmmh and passes only Prompt 2 to the agent', () => {
  assert.strictEqual(node(E2, 'Email To-Dos Prompt').parameters.id, '868ehnmmh');
  assert.strictEqual(E2.connections['Email To-Dos Prompt'].main[0][0].node, 'Pick Prompt 2');
  assert.strictEqual(E2.connections['Pick Prompt 2'].main[0][0].node, 'Task Extractor Agent');
  const r = run(node(E2, 'Pick Prompt 2'), { id: '868ehnmmh', markdown_description: EMAIL_SOP });
  assert.ok(r.markdown_description.includes('EXTRACT PROMPT BODY'));
  assert.ok(!r.markdown_description.includes('SHELL PROMPT BODY') && !r.markdown_description.includes('Each email has a task'));
});
t('E4 reads 868g137j8 and drops the EA ask templates', () => {
  assert.strictEqual(node(E4, 'Get Template').parameters.id, '868g137j8');
  assert.strictEqual(E4.connections['Get Template'].main[0][0].node, 'Pick Ack Rules');
  assert.strictEqual(E4.connections['Pick Ack Rules'].main[0][0].node, 'Follow Email Draft Agent');
  const r = run(node(E4, 'Pick Ack Rules'), { id: '868g137j8', name: 'How to Acknowledge an Email', markdown_description: ACK_SOP });
  assert.ok(r.markdown_description.includes('Got it.') && !r.markdown_description.includes('ASK: confirm'));
  assert.strictEqual(r.name, 'How to Acknowledge an Email');
  assert.throws(() => run(node(E4, 'Pick Ack Rules'), { markdown_description: '# Purpose only' }), /not found/);
});
t('no live workflow still reads the pre-merge copies', () => {
  for (const w of [E1, E2, E4]) assert.ok(!/868gv(gnzd|k32u|pep5)/.test(JSON.stringify(w.nodes)), w.name);
});
console.log(pass + ' checks passed, 0 failed');
