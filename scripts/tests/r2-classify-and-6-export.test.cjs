// [R2b]/[R2c] Classify input + [6] export loop (2026-12-25).
// Run: node scripts/tests/r2-classify-and-6-export.test.cjs
const path = require('path');
const load = (f) => require(path.join(__dirname, '..', '..', f));
let fail = 0; const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) fail++; };
const expr = (s) => s.replace(/^=/, '').match(/\{\{([\s\S]*?)\}\}/)[1];

// R2b/R2c: the classifier must read the email text from Flatten Messages, not from the marker check's reply.
for (const f of ['n8n-workflows/c5-check-availability-for-invitations.json', 'n8n-workflows/c6-scheduling-draft-assistant.json',
                 'imports/2026-12-25-r2c-scheduling-draft-assistant-IMPORT.json']) {
  const w = load(f);
  const text = w.nodes.find(n => n.name === 'Classify with AI').parameters.text;
  const flatten = { json: { messagesText: 'From: A <a@x.com>\nSubject: Coffee Tuesday?\n\nAre you free at 3?' } };
  const markerReply = { comments: [] };                     // what $json is at Classify: the marker HTTP response
  const v = new Function('$', '$json', 'return (' + expr(text) + ')')((n) => { if (n !== 'Flatten Messages') throw new Error(n); return { first: () => flatten }; }, markerReply);
  ok(v.includes('Coffee Tuesday?'), f.split('/').pop() + ': classifier now sees the email');
  ok(!/\$json\.messagesText/.test(text), f.split('/').pop() + ': no $json.messagesText left in the prompt');
}

// [6]: a row stamped as exported must not count as "changed since export" just because the stamp write bumped updatedAt.
const w6 = load('n8n-workflows/m6-export-meeting-notes-to-google-sheets.json');
const rv = w6.nodes.find(n => n.name === 'Filter').parameters.conditions.conditions[0].rightValue;
const before = (row) => new Date(row.exportedToSheetAt) < new Date(new Function('$json', 'return (' + expr(rv) + ')')(row));
ok(!before({ exportedToSheetAt: '2026-12-23T05:00:51.517Z', updatedAt: '2026-12-23T05:00:51.902Z' }), 'just-exported row (updatedAt 0.4 s later) is NOT re-sent');
ok(!before({ exportedToSheetAt: '2026-12-23T05:00:51.517Z', updatedAt: '2026-12-23T05:01:40.000Z' }), 'updatedAt 49 s after export is NOT re-sent');
ok(before({ exportedToSheetAt: '2026-12-23T05:00:51.517Z', updatedAt: '2026-12-23T09:12:00.000Z' }), 'row edited 4 h after export IS re-sent');
const s = w6.nodes.find(n => n.name === 'Append or update row in sheet');
ok(s.retryOnFail === true && s.maxTries === 3 && s.waitBetweenTries === 5000, 'Sheets write retries 3x, 5 s apart');
console.log(fail ? fail + ' FAILED' : 'ALL PASS'); process.exitCode = fail ? 1 : 0;
