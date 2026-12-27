// Runs each Code node of the built AR workflow with stubbed n8n globals.
// Synthetic data only. Run after build: node scripts/tests/test-ar-workflow-nodes.js
const fs = require('fs');
const path = require('path');
const assert = require('assert');
const wf = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', 'n8n-workflows', 'f2-ar-quickbooks-invoice-clickup.json'), 'utf8'));
const byName = Object.fromEntries(wf.nodes.map(n => [n.name, n]));
let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log('ok  ' + name); };

function run(nodeName, $json, refs) {
  const $ = (n) => ({ item: { json: refs[n] }, first: () => ({ json: refs[n] }) });
  const fn = new Function('$json', '$', 'DateTime', byName[nodeName].parameters.jsCode);
  return fn($json, $, null);
}

const MSG = {
  subject: 'New payment request from AHB Advisors LLC - invoice 9001',
  from_field: { address: 'alex@ahbadvisors.com', name: 'AHB Advisors LLC via QuickBooks' },
  delivered_at: 1796000000,
  body: '<p>Total $2,000.00</p><p>BALANCE DUE$2,000.00</p><p>Dear Example Co,</p><p>routing number 000000000</p>',
  attachments: [
    { filename: 'AHB Advisors - Incoming Wiring Instructions.pdf', url: 'https://files.example/wire.pdf' },
    { filename: 'Invoice_9001_from_AHB_Advisors_LLC.pdf', url: 'https://files.example/inv.pdf' },
  ],
};

t('backfill emits one item per conversation', () => {
  const out = run('Backfill List', {}, {});
  assert.ok(out.length >= 6);
  assert.ok(out.every(o => o.json.conversationId && o.json.source === 'backfill'));
});

t('normalize reads a Missive rule payload', () => {
  const out = run('Normalize Trigger', { body: { conversation: { id: 'conv-1' } } }, {});
  assert.strictEqual(out.json.conversationId, 'conv-1');
});

t('pick skips the wiring PDF and takes the invoice PDF', () => {
  const out = run('Pick Invoice Message', { messages: [MSG] }, { 'Normalize Trigger': { conversationId: 'conv-1' } });
  assert.strictEqual(out.json.ok, true);
  assert.strictEqual(out.json.pdfName, 'Invoice_9001_from_AHB_Advisors_LLC.pdf');
});

t('pick ignores a client reply', () => {
  const reply = Object.assign({}, MSG, { subject: 'Re: ' + MSG.subject, from_field: { address: 'billing@example.com' } });
  const out = run('Pick Invoice Message', { messages: [reply] }, { 'Normalize Trigger': { conversationId: 'conv-1' } });
  assert.strictEqual(out.json.ok, false);
});

t('parse yields fields and drops the body', () => {
  const picked = run('Pick Invoice Message', { messages: [MSG] }, { 'Normalize Trigger': { conversationId: 'conv-1' } }).json;
  const out = run('Parse Invoice', { text: 'BILL TO\nExample Co\nDATE 12/01/2026\nDUE DATE 12/31/2026' }, { 'Pick Invoice Message': picked }).json;
  assert.strictEqual(out.invoiceNumber, '9001');
  assert.strictEqual(out.amount, 2000);
  assert.strictEqual(out.dueDate, '2026-12-31');
  assert.ok(!JSON.stringify(out).includes('000000000'), 'bank details leaked');
  assert.ok(!('bodyHtml' in out));
});

t('decide matches the invoice number exactly', () => {
  const p = { invoiceNumber: '9001' };
  const FIELD = '67f8b013-6462-401f-aea7-27ff36d0ff3b';
  const near = { id: 'a', custom_fields: [{ id: FIELD, value: '90011' }] };
  const hit = { id: 'b', custom_fields: [{ id: FIELD, value: '9001' }] };
  assert.strictEqual(run('Decide', { tasks: [near] }, { 'Parse Invoice': p }).json.exists, false);
  const r = run('Decide', { tasks: [near, hit] }, { 'Parse Invoice': p }).json;
  assert.strictEqual(r.exists, true);
  assert.strictEqual(r.existingTaskId, 'b');
});

t('no node outputs the email body field downstream of Parse', () => {
  const s = JSON.stringify(byName['Create AR Task'].parameters);
  assert.ok(!/bodyHtml/.test(s));
});

t('PDF upload uses the ClickUp attachment API with the created task id', () => {
  const n = byName['Attach PDF to Task'];
  assert.strictEqual(n.type, 'n8n-nodes-base.httpRequest');
  assert.strictEqual(n.parameters.method, 'POST');
  assert.ok(n.parameters.url.includes("$('Create AR Task').item.json.id") && n.parameters.url.endsWith('/attachment'));
  assert.strictEqual(n.parameters.contentType, 'multipart-form-data');
  const bp = n.parameters.bodyParameters.parameters[0];
  assert.deepStrictEqual([bp.parameterType, bp.name, bp.inputDataFieldName], ['formBinaryData', 'attachment', 'data']);
  assert.ok(n.credentials.clickUpOAuth2Api);
});
t('no ClickUp node uses the unsupported taskAttachment resource', () => {
  assert.ok(!wf.nodes.some(n => n.type === 'n8n-nodes-base.clickUp' && n.parameters.resource === 'taskAttachment'));
});
console.log(pass + ' checks passed, 0 failed');
