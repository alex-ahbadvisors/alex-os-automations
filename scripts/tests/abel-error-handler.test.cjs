// Abel Error Handler: deterministic Format Error Report (2026-12-25).
// Run: node scripts/tests/abel-error-handler.test.cjs
const path = require('path');
const w = require(path.join(__dirname, '..', '..', 'n8n-workflows', 'abel-error-handler.json'));
const js = w.nodes.find(n => n.name === 'Format Error Report').parameters.jsCode;
const run = (payload) => new Function('$', js)((name) => {
  if (name !== 'Error Trigger') throw new Error('unexpected ref ' + name);
  return { item: { json: payload } };
})[0].json;
let fail = 0; const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) fail++; };

const tok = 'pk_120026283_ABCDEFGHIJKLMNOPQRSTUVWXYZ012345';
const a = run({ workflow: { id: 'wf1', name: '[2] Notify of Email To-Dos' },
  execution: { id: '91234', mode: 'trigger', url: 'https://x/execution/91234', lastNodeExecuted: 'Create Task',
    error: { message: 'Authorization failed - please check your credentials', description: 'Header Authorization: Bearer ' + tok + ' rejected',
      httpCode: '401', timestamp: 1766700000000, node: { name: 'Create Task', type: 'n8n-nodes-base.clickUp' } } } });
ok(a.output.includes('**[2] Notify of Email To-Dos**') && a.output.includes('**Create Task**'), 'summary names workflow and step');
ok(a.output.includes('Authentication/Authorization'), 'type classified');
ok(a.output.includes('ClickUp'), 'app from node type');
ok(!a.output.includes(tok) && !a.slack.includes(tok) && a.output.includes('pk_•••'), 'token masked everywhere');
ok(a.slack.startsWith('*[2] Notify of Email To-Dos* failed at *Create Task*'), 'Slack line names the workflow (old version printed undefined)');
ok(a.subject.length <= 80 && a.subject.startsWith('Authorization failed'), 'subject from message');
ok(!/https?:\/\//.test(a.output), 'no links in body (email adds the execution link)');

const b = run({ workflow: { id: 'wf2', name: 'Capture Email -> Contacts' }, trigger: { mode: 'trigger', error: { message: 'Request timed out after 300000ms' } } });
ok(b.output.includes('Timeout') && b.output.includes('Capture Email -> Contacts'), 'trigger-level error handled');

const c = run({});
ok(c.output.includes('Not available') && c.subject === 'No error message was recorded', 'empty payload does not throw (old Email Header threw on a missing message)');

const long = run({ workflow: { name: 'W' }, execution: { error: { message: 'x'.repeat(1000) } } });
ok(long.output.split('\n').every(l => l.length < 400), 'long message clipped to 240');
ok(run({ workflow: { name: 'W' }, execution: { error: { message: 'Slack said: invalid_auth token=xoxb-1234567890-abcdef' } } }).output.indexOf('xoxb-1234567890') < 0, 'slack token masked');
console.log(fail ? fail + ' FAILED' : 'ALL PASS'); process.exitCode = fail ? 1 : 0;
