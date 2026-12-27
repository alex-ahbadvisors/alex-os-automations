// Tests the AP conversation dedup node. Synthetic data only.
// Run: node scripts/tests/test-ap-dedup.js
const fs = require('fs');
const path = require('path');
const assert = require('assert');
const wf = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'n8n-workflows',
  'r6-ap-invoices-reimbursable-non-reimbursable-personal.json'), 'utf8'));
const byName = Object.fromEntries(wf.nodes.map(n => [n.name, n]));
let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log('ok  ' + name); };
const run = (js, $json, conv) => new Function('$json', '$', js)($json,
  () => ({ item: { json: { conversationId: conv } } }));
const js = byName['Already Tracked?'].parameters.jsCode;
const LINK = 'Missive link: https://mail.missiveapp.com/#inbox/conversations/';

t('a repeat message in a tracked conversation is skipped', () => {
  const r = run(js, { tasks: [{ id: 'a', description: LINK + 'conv-1' }] }, 'conv-1').json;
  assert.strictEqual(r.alreadyTracked, true);
  assert.strictEqual(r.existingTaskId, 'a');
});
t('a new conversation goes through', () => {
  assert.strictEqual(run(js, { tasks: [{ id: 'a', description: LINK + 'conv-1' }] }, 'conv-2').json.alreadyTracked, false);
});
t('text_content and markdown_description also count', () => {
  assert.strictEqual(run(js, { tasks: [{ id: 'b', text_content: LINK + 'conv-3' }] }, 'conv-3').json.alreadyTracked, true);
  assert.strictEqual(run(js, { tasks: [{ id: 'c', markdown_description: LINK + 'conv-4' }] }, 'conv-4').json.alreadyTracked, true);
});
t('an empty conversation id never matches', () => {
  assert.strictEqual(run(js, { tasks: [{ id: 'a', description: 'anything' }] }, '').json.alreadyTracked, false);
});
t('an empty list goes through', () => {
  assert.strictEqual(run(js, {}, 'conv-1').json.alreadyTracked, false);
});
t('wiring: the check sits between the trigger context and the Missive fetch', () => {
  const c = wf.connections;
  assert.strictEqual(c['Set Trigger Context'].main[0][0].node, 'Lookup AP Tasks');
  assert.strictEqual(c['New Conversation?'].main[0][0].node, 'Missive Get Messages');
  assert.strictEqual(c['New Conversation?'].main[1][0].node, 'Skip: Already Tracked');
});
t('the task description still carries the Missive link the check depends on', () => {
  assert.ok(/Missive link.*Set Trigger Context.*conversationUrl/s.test(byName['Create AP Task'].parameters.additionalFields.content));
});
t('the extraction model comes from $vars.Model_Classify, like every other classify node', () => {
  const m = byName['OpenAI Chat Model'];
  assert.strictEqual(m.type, '@n8n/n8n-nodes-langchain.lmChatOpenAi');
  assert.strictEqual(m.parameters.model.value, '={{ $vars.Model_Classify }}');
  assert.ok(!JSON.stringify(wf).includes('claude-haiku-4-5'));
  assert.ok(!JSON.stringify(wf).includes('Model_Classify_Claude'));
});
t('attachment upload goes through the ClickUp API from the downloaded file', () => {
  const n = byName['Attach File To Task'];
  assert.strictEqual(n.type, 'n8n-nodes-base.httpRequest');
  assert.ok(n.parameters.url.includes("$('Create AP Task').first().json.id") && n.parameters.url.endsWith('/attachment'));
  assert.strictEqual(n.parameters.bodyParameters.parameters[0].inputDataFieldName, 'data');
  const fromDownload = wf.connections['Download Attachment'].main[0].map(x => x.node);
  assert.deepStrictEqual(fromDownload.sort(), ['Attach File To Task', 'Upload To Drive']);
  assert.ok(!wf.connections['Upload To Drive']);
  assert.strictEqual(wf.connections['Attach File To Task'].main[0][0].node, 'Apply AP Label');
  assert.strictEqual(byName['Apply AP Label'].executeOnce, true);
});
t('Apply AP Label authenticates to Missive like the other Missive calls', () => {
  const n = byName['Apply AP Label'];
  assert.strictEqual(n.parameters.authentication, 'genericCredentialType');
  assert.strictEqual(n.parameters.genericAuthType, 'httpBearerAuth');
  assert.strictEqual(n.credentials.httpBearerAuth.name, 'Missive');
});
console.log(pass + ' checks passed, 0 failed');
