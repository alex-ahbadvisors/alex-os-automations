// [8] Daily Brief: ClickUp paging + Source Health relay gaps (2026-12-25).
// Run: NODE_PATH=<dir with luxon 3> node scripts/tests/daily-brief-paging-health.test.cjs

const { DateTime } = require('luxon');
const w = require(process.argv[2] || require('path').join(__dirname, '..', '..', 'n8n-workflows', 'd1-daily-brief.json'));
const by = Object.fromEntries(w.nodes.map(n => [n.name, n]));
const run = (name, input, refs = {}) => {
  const $input = { all: () => input, first: () => input[0] };
  const $ = (n) => { if (!(n in refs)) throw new Error('no ' + n); const v = refs[n]; return { all: () => v, first: () => v[0] }; };
  return new Function('$input', '$', 'DateTime', by[name].parameters.jsCode)($input, $, DateTime);
};
const today = DateTime.now().setZone('America/New_York');
const d = (n) => today.minus({ days: n }).toFormat('yyyy-MM-dd');
let fail = 0; const ok = (c, m) => { console.log((c ? 'PASS ' : 'FAIL ') + m); if (!c) fail++; };

// 1. Paging: 3 pages (100,100,37) with one duplicate across pages
const mk = (i, dueDaysAgo) => ({ id: 't' + i, name: 'Task ' + i, due_date: String(today.minus({ days: dueDaysAgo }).toMillis()), list: { id: 'x', name: 'L' } });
const p1 = Array.from({ length: 100 }, (_, i) => mk(i, 5));
const p2 = Array.from({ length: 100 }, (_, i) => mk(i + 100, 5));
const p3 = Array.from({ length: 37 }, (_, i) => mk(i + 199, 5)); // t199 duplicates last of p2
const cat = run('Categorize My Tasks', [{ json: { tasks: p1, last_page: false } }, { json: { tasks: p2, last_page: false } }, { json: { tasks: p3, last_page: true } }])[0].json;
ok(cat.myTasks.overdue.length === 236, '237 fetched rows, 1 duplicate -> 236 overdue (was capped at 100): ' + cat.myTasks.overdue.length);
ok(cat.fetch.pages === 3 && !cat.fetch.truncated, 'fetch meta: 3 pages, not truncated');
const full = Array.from({ length: 20 }, (_, k) => ({ json: { tasks: Array.from({ length: 100 }, (_, i) => mk(k * 100 + i, 2)), last_page: false } }));
ok(run('Categorize My Tasks', full)[0].json.fetch.truncated === true, '20 full pages without last_page -> truncated flag');
ok(run('Categorize My Tasks', [{ json: {} }])[0].json.myTasks.overdue.length === 0, 'empty response -> zero tasks, no throw');

// 2. Drive format nodes
const doc = (date, kind) => ({ json: { id: 'id' + date, name: '[' + date + '] ' + kind } });
const newsHit = run('Format News Doc', [doc(d(1), 'Daily News Brief'), doc(d(0), 'Daily News Brief')])[0].json;
ok(newsHit.newsBriefDoc && newsHit.newsBriefDoc.name.includes(d(0)), 'news: today\'s doc picked from the 30-day list');
const newsGap = run('Format News Doc', [doc(d(5), 'Daily News Brief'), doc(d(3), 'Daily News Brief')])[0].json;
ok(!newsGap.newsBriefDoc && newsGap.feed.lastWorked === d(3) && newsGap.feed.daysSince === 3, 'news gap: last worked ' + newsGap.feed.lastWorked + ', 3 days');
const newsNone = run('Format News Doc', [{ json: {} }])[0].json;
ok(!newsNone.newsBriefDoc && newsNone.feed.lastWorked === null, 'news: nothing in 30 days handled');
const notifGap = run('Format Notif Doc', [doc(d(4), 'Daily Notification summary')])[0].json;
ok(!notifGap.notificationDoc && notifGap.feed.expected === d(1) && notifGap.feed.daysSince === 3, 'notif gap: expected yesterday, last worked 3 days before');

// 3. Assembly end to end
const refs = {
  'Format Calendar': [], 'Format Agendas': [{ json: { agendas: [] } }],
  'Categorize My Tasks': [{ json: cat }], 'Parse Weekly Goals': [{ json: {} }],
  'Format Kendra': [{ json: {} }], 'Format Jay': [{ json: {} }], 'Filter to Others': [{ json: {} }],
  'Format Notif Doc': [{ json: notifGap }], 'Format News Doc': [{ json: newsNone }],
  'Filter & Format Emails': [{ json: {} }],
};
const asm = w.nodes.find(n => (n.parameters.jsCode || '').includes('DETERMINISTIC ASSEMBLY')).name;
const md = run(asm, [], refs)[0].json.briefMarkdown;
const lines = md.split('\n').filter(l => /Notification|News brief|News Brief|My tasks/.test(l));
lines.forEach(l => console.log('   | ' + l));
ok(!md.includes('Not available'), 'no bare "Not available" left');
ok(md.includes("Notification summary relay did not write yesterday's doc (" + d(1) + '); last worked ' + d(4)), 'notif line names relay + last worked date');
ok(md.includes('no doc in the last 30 days'), 'news line handles no history');
ok(/236 open, 3 pages/.test(md), 'source health shows true task count and pages');
const md2 = run(asm, [], Object.assign({}, refs, { 'Format News Doc': [{ json: newsHit }], 'Format Notif Doc': [{ json: run('Format Notif Doc', [doc(d(1), 'Daily Notification summary')])[0].json }] }))[0].json.briefMarkdown;
ok(/✅ \*\*News brief \(Drive\)\*\* — \[/.test(md2) && /✅ \*\*Notification brief/.test(md2), 'happy path stays green with doc name');
delete refs['Format News Doc']; const md3 = run(asm, [], refs)[0].json.briefMarkdown; ok(md3.includes('FEED DID NOT RUN'), 'node never ran -> red, unchanged');
console.log(fail ? fail + ' FAILED' : 'ALL PASS'); process.exitCode = fail ? 1 : 0;
