// Abel Error Handler: deterministic Format Error Report (2026-12-25), hardened
// after an adversarial review and an edge-case hunt.
// Run: node scripts/tests/abel-error-handler.test.cjs
const path = require('path');
const w = require(path.join(__dirname, '..', '..', 'n8n-workflows', 'abel-error-handler.json'));
const by = Object.fromEntries(w.nodes.map(n => [n.name, n]));
const js = by['Format Error Report'].parameters.jsCode;
// Stub exposes only first()/all(), like an all-items Code node; `.item` is undefined, so using it fails the test.
const run = (payload) => new Function('$', js)((name) => {
  if (name !== 'Error Trigger') throw new Error('unexpected ref ' + name);
  return { first: () => ({ json: payload }), all: () => [{ json: payload }] };
})[0].json;
let fail = 0; const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) fail++; };
const allText = (r) => r.output + '\n' + r.slack + '\n' + r.subject + '\n' + r.workflow_name;

// --- basics ---
const a = run({ workflow: { id: 'wf1', name: '[2] Notify of Email To-Dos' },
  execution: { id: '91234', mode: 'trigger', url: 'https://x.app.n8n.cloud/workflow/wf1/executions/91234', lastNodeExecuted: 'Create Task',
    error: { message: 'Authorization failed - please check your credentials', description: 'Bearer pk_120026283_ABCDEFGHIJKLMNOPQRSTUV rejected',
      httpCode: '401', timestamp: 1766700000000, node: { name: 'Create Task', type: 'n8n-nodes-base.clickUp' } } } });
ok(a.format_ok && a.output.includes('Notify of Email To-Dos**') && a.output.includes('**Create Task**'), 'summary names workflow and step');
ok(a.output.includes('Authentication/Authorization') && a.output.includes('ClickUp') && a.output.includes('**Severity:** error'), 'type, app, severity');
ok(a.execution_url.endsWith('/91234') && !/https?:\/\//.test(a.output), 'execution link returned for the email header, none in the body');
ok(a.slack.startsWith('*[2] Notify of Email To-Dos* failed\n\n') && a.slack.includes('*Error overview*'), 'Slack keeps the original shape: header + report');

// --- never throws ---
const weird = [{}, null, 'boom', { execution: 'x' }, { execution: { error: 'boom' } },
  { execution: { error: { message: { code: 'E1', text: 'structured' } } } },
  { execution: { error: { message: 'm', timestamp: 'garbage' } } }, { execution: { error: { message: 'm', timestamp: {} } } },
  { execution: { error: { message: 'm', timestamp: 1e20 } } }, { execution: { error: { message: 'm', timestamp: Infinity } } },
  { execution: { error: { message: { toString() { throw new Error('x'); } } } } },
  { workflow: { name: { toString() { throw new Error('x'); } } } },
  { trigger: { mode: 'trigger', error: { message: 'Request timed out' } }, workflow: { id: 'wf2', name: 'Capture Email -> Contacts' } }];
let threw = 0;
for (const p of weird) { try { const r = run(p); if (!r.output || !r.subject || !r.slack) threw++; } catch (e) { threw++; } }
ok(threw === 0, 'no payload makes the node throw or return empty fields (' + weird.length + ' shapes)');
ok(run({ execution: { error: 'boom' } }).output.includes('boom'), 'string error keeps its text');
ok(!run({ execution: { error: { message: { code: 'E1', text: 'structured' } } } }).output.includes('[object Object]'), 'object message is stringified, not [object Object]');
ok(run({ execution: { error: { message: 'm', node: 'Get Row' } } }).output.includes('Get Row'), 'string error.node is used');
ok(run({ execution: { error: { message: 'm', timestamp: 1766700000 } } }).output.includes('2025-12-25'), 'timestamp in seconds read as seconds');
ok(run({ execution: { error: { message: 'm', timestamp: 'garbage' } } }).output.includes('**Timestamp:** Not available'), 'garbage timestamp -> Not available');
const t = run({ trigger: { mode: 'trigger', error: { message: 'Request timed out' } }, workflow: { id: 'wf2', name: 'Capture Email -> Contacts' } });
ok(t.output.includes('Timeout') && t.execution_url === '', 'trigger-level error: report built, empty execution link');

// --- secrets ---
const secrets = ['eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N', 'https://admin:hunter2pass@db.example.com/x',
  'postgres://user:pgsecret99@host:5432/db', 'AKIAIOSFODNN7EXAMPLE', 'ya29.a0AfH6SMBxyz123456', 'xoxb-1234567890-abcdefABCDEF',
  'sk_live_51HxyzABCDEF123', 'sk-proj-abcdef1234567890XYZ', 'patAbCdEf123456789.0123456789abcdef', 'sbp_0123456789abcdef0123',
  'ghs_abcdefghij1234567890', 'Authorization: Basic dXNlcjpwYXNzd29yZA==', 'Cookie: session=abc123secretvalue', 'x-n8n-api-key: n8nkey_abcdef123456',
  'client_secret=CLIENTSECRET123', 'pk_120026283_ABCDEFGHIJKLMNOPQRSTUV'];
const leakWords = ['dozjgNryP4J3', 'hunter2pass', 'pgsecret99', 'IOSFODNN7EXAMPLE', 'AfH6SMBxyz', '1234567890-abcdef', '51HxyzABCDEF',
  'abcdef1234567890XYZ', 'Ef123456789.0123', '0123456789abcdef0123', 'abcdefghij1234567890', 'dXNlcjpwYXNzd29yZA', 'abc123secretvalue',
  'n8nkey_abcdef123456', 'CLIENTSECRET123', 'ABCDEFGHIJKLMNOPQRSTUV'];
secrets.forEach((sec, i) => {
  const r = run({ workflow: { name: 'WF ' + sec }, execution: { error: { message: 'failed: ' + sec, description: 'detail ' + sec, node: { name: 'N ' + sec } } } });
  ok(!allText(r).includes(leakWords[i]), 'masked everywhere (incl. names): ' + sec.slice(0, 18) + '...');
});
ok(run({ execution: { error: { message: 'Task sk-ill failed' } } }).output.includes('sk-ill'), 'ordinary words are not mangled');
// Design choice: any 40+ character mixed blob is masked, which includes long Drive/Sheets ids. Safety wins;
// the email's execution link still leads to the full id.
ok(run({ execution: { error: { message: 'File 1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms not found' } } }).output.includes('1Bxi\u2022\u2022\u2022'), '40+ char blob masked, 4-char prefix kept');
ok(run({ execution: { error: { message: 'Task 868myehez not found' } } }).output.includes('868myehez'), 'short ids (ClickUp) survive');

// --- injection ---
const inj = run({ workflow: { name: 'Bad *name* <!channel> [x](http://evil.example)' }, execution: { error: { message: '@here <script>alert(1)</script> see https://evil.example/p?q=1 snake_case_name' } } });
const rendered = inj.output.replace(/```[\s\S]*?```/g, '') + '\n' + inj.slack;   // fenced block is HTML-escaped by the Markdown node; subject is plain text
ok(!/@here|<!channel>|<script>|https?:\/\/evil/.test(rendered), 'no pings, raw HTML or links in the rendered email body or Slack');
ok(!/@here|<!channel>|https?:\/\/evil/.test(allText(inj)), 'no pings or links anywhere, including subject and raw block');
ok((inj.output.match(/```/g) || []).length === 2, 'raw block cannot be broken out of');
ok(inj.output.includes('snake\\_case\\_name'), 'underscores escaped so Markdown does not italicise');
ok(!/\*name\*/.test(inj.slack), 'workflow name cannot break Slack bold');

// --- classification ---
ok(run({ execution: { error: { message: 'The author field is missing' } } }).output.includes('Validation') === false &&
   !run({ execution: { error: { message: 'The author field is missing' } } }).output.includes('Authentication'), '"author" is not an auth error');
ok(run({ execution: { error: { message: 'connect ETIMEDOUT 1.2.3.4:443' } } }).output.includes('Timeout'), 'ETIMEDOUT -> Timeout');
ok(run({ execution: { error: { message: 'Bad gateway', httpCode: '502' } } }).output.includes('Server error'), '502 -> Server error');
ok(run({ execution: { error: { message: 'item 4012 failed' } } }).output.includes('**Type:** Unknown'), 'digits inside a message do not set the type');

// --- length / unicode ---
ok(run({ workflow: { name: 'W' }, execution: { error: { message: 'x'.repeat(1000000) } } }).output.split('\n').every(l => l.length < 800), '1 MB message clipped');
const emo = run({ execution: { error: { message: '😀'.repeat(200) } } });
ok(!/[\ud800-\udbff](?![\udc00-\udfff])/.test(emo.subject + emo.slack), 'clip never splits an emoji');

// --- second review: ReDoS bound, scheme false positives ---
let t0 = Date.now(); run({ execution: { error: { message: 'abcdefgh-'.repeat(40000), description: '1-'.repeat(150000) } } });
ok(Date.now() - t0 < 2000, '300 KB hyphenated runs format in under 2 s (' + (Date.now() - t0) + ' ms)');
ok(run({ execution: { error: { message: 'Token expired for user' } } }).output.includes('Token expired'), '"Token expired" is not masked');
ok(run({ execution: { error: { message: 'Basic validation failed' } } }).output.includes('Basic validation'), '"Basic validation" is not masked');

// --- wiring ---
const g = by['Send a message'];
ok(!JSON.stringify(g.parameters).includes("$('Error Trigger')") && g.onError === 'continueRegularOutput', 'Gmail reads only guarded values and cannot stop the Slack branch');
ok(by['Call Abel Slack Flow Handler'].onError === 'continueRegularOutput', 'Slack call cannot fail the run');
ok(!by['Error'] && w.connections['Error Trigger'].main[0][0].node === 'Format Error Report', 'vestigial Error node removed; trigger feeds the formatter');
ok(!/\.item\b/.test(js), 'Code node never uses .item');
ok(by['Send a message'].parameters.sendTo === 'alex@ahbadvisors.com' && by['Send a message'].parameters.options.ccList === 'c-ahb@projects.sayla.co', 'recipients unchanged');
console.log(fail ? fail + ' FAILED' : 'ALL PASS'); process.exitCode = fail ? 1 : 0;
