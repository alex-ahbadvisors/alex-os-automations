// Offline tests for the exported workflow. Use Luxon 3 on NODE_PATH (as in n8n).
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { DateTime } = require('luxon');
const load = name => require('../../n8n-workflows/' + name + '.json');
const workflow = load('7-data-table-retention');
const nodes = Object.fromEntries(workflow.nodes.map(n => [n.name, n]));
const meetingId = 'gbUMm2ADZughCW2a', emailId = '6BIIWj3nPZH1pjQw';
const folderType = 'application/vnd.google-apps.folder';
const now = DateTime.fromISO('2026-11-03T03:30', { zone: 'America/New_York' });
const daysAgo = n => now.minus({ days: n }).toUTC().toISO();
const schemas = {};
for (const [id, file, name] of [
  [meetingId, '1-capture-transcript', 'Upsert Meeting Note'],
  [emailId, '5-handle-not-to-do-email', 'Mark as Not To-Do'],
]) {
  schemas[id] = load(file).nodes.find(n => n.name === name).parameters.columns.schema.map(c => c.id);
}
function row(table, id, age, fields = {}) {
  const defaults = Object.fromEntries(schemas[table].map(c => [c, null]));
  return { ...defaults, id, createdAt: daysAgo(365), updatedAt: daysAgo(1), date: daysAgo(age),
    notes: 'keep "this", including\nnewlines', ...(table === meetingId ? { transcript: 'é' } : { messages_body: 'mail' }), ...fields };
}
const copy = structuredClone;
const sameInstant = (a, b) => new Date(a).getTime() === new Date(b).getTime();
// The Data Table node's filter: keyName defaults to id, condition to eq; updatedAt compares as a date.
function matches(r, p, expression) {
  assert.equal(p.matchType, 'allConditions');
  return p.filters.conditions.every(c => {
    const key = c.keyName ?? 'id', op = c.condition ?? 'eq', value = expression(c.keyValue);
    if (key === 'updatedAt') { assert.equal(op, 'eq'); return sameInstant(r.updatedAt, value); }
    return { eq: r[key] === value, gt: r[key] > value, lte: r[key] <= value }[op];
  });
}

// Walk the actual connection graph and evaluate its Code nodes and node parameters.
// Replace the data tables, Drive, the clock and the binary store. All writes target these fixture arrays.
function execute(tables, options = {}) {
  const vars = { Retention_ExportFolderId: 'root', ...options.vars };
  const order = options.order || 'asc';
  const history = {}, log = [], backups = [], reads = [];
  let name = 'Manual dry run or apply', items = [{ json: {} }], summary;
  const ref = key => {
    const series = history[key] || [];
    return { first: (_, run) => series.at(run ?? -1)[0], last: (_, run) => series.at(run ?? -1).at(-1),
      all: (_, run) => series.at(run ?? -1), item: series.at(-1)?.[0] };
  };
  const evalJs = (script, index, json) => Function('$json','$input','$','$vars','$now','$runIndex','$execution','DateTime',script)(
    json, { all: () => items }, ref, vars, now, index, { id: 'fixture' }, DateTime);
  for (let step = 0; step < 20000; step++) {
    const n = nodes[name], p = n.parameters, index = (history[name] || []).length;
    const json = items[0].json;
    const expression = s => typeof s === 'string' && s.startsWith('={{') ? evalJs('return (' + s.slice(3,-2) + ')', index, json) : s;
    const request = history['Plan next request']?.at(-1)?.[0].json;
    const t = request?.state.tables[request.state.index];
    let output = [{ json: {} }], port = 0;
    if (n.type.endsWith('.code')) {
      if (p.mode === 'runOnceForEachItem') assert.equal(items.length, 1);
      output = [evalJs(p.jsCode, index, json)];
    } else if (n.type.endsWith('.switch')) {
      port = expression(p.output);
      assert.ok(port >= 0, 'unknown step ' + json.step);
      output = items;
    } else if (n.type.endsWith('.aggregate')) {
      assert.equal(p.aggregate, 'aggregateAllItemData');
      output = [{ json: { [p.destinationFieldName]: items.map(i => i.json) } }];
    } else if (n.type.endsWith('.dataTable')) {
      assert.equal(n.typeVersion, 1);
      const id = p.dataTableId.value, table = tables[id];
      assert.equal(id, t.id);
      let rows;
      if (p.operation === 'get') {
        rows = table.filter(r => matches(r, p, expression));
        if (order === 'desc') rows.reverse();
        if (order === 'shuffle') rows.sort((a, b) => ((a.id * 7919) % 101) - ((b.id * 7919) % 101));
        rows = rows.slice(0, expression(p.limit));
        reads.push({ table: id, phase: json.read.phase, count: rows.length, width: json.read.through - json.read.after });
        options.onRead?.(json.read, t, table);
      } else {
        options.beforeWrite?.(t, table, json.candidate.id);
        rows = table.filter(r => matches(r, p, expression));
        assert.ok(rows.length <= 1);
        if (p.operation === 'update') {
          for (const r of rows) Object.assign(r, p.columns.value, { updatedAt: now.toISO() });
        } else {
          assert.equal(p.operation, 'deleteRows');
          for (const r of rows) table.splice(table.indexOf(r), 1);
        }
      }
      output = rows.map(r => ({ json: copy(r) }));
      if (!output.length && n.alwaysOutputData) output = [{ json: {} }];
    } else if (n.type.endsWith('.set')) {
      output = [{ json: { ...json, ...expression(p.jsonOutput) } }];
    } else if (n.type.endsWith('.convertToFile')) {
      assert.equal(p.operation, 'toBinary');
      backups.push(Buffer.from(json[p.sourceProperty], 'base64'));
      output = items;
    } else if (n.type.endsWith('.googleDrive')) {
      const content = backups.at(-1);
      assert.equal(expression(p.folderId.value), 'dated');
      assert.equal(p.options.simplifyOutput, false);
      assert.equal(nodes['Backup receipt fields'].parameters.options.stripBinary, false);
      output = [{ json: { id: 'csv', name: expression(p.name), size: String(content.length), mimeType: 'text/csv', parents: ['dated'] } }];
    } else if (n.type.endsWith('.httpRequest')) {
      const query = Object.fromEntries((p.queryParameters?.parameters || []).map(k => [k.name, expression(k.value)]));
      assert.match(expression(p.url), /^https:\/\/www\.googleapis\.com\/drive\/v3\/files/);
      let body;
      if (name === 'Check export root') body = { id: 'root', name: '@ n8n retention exports', mimeType: folderType };
      else if (name === 'Find dated folder') {
        assert.ok(query.q.includes("'root' in parents") && query.q.includes(now.toISODate()));
        body = { files: [] };
      } else if (name === 'Create dated folder') body = { id: 'dated', ...expression(p.jsonBody) };
      else assert.fail('unexpected HTTP node ' + name);
      output = [{ json: { statusCode: 200, body } }];
    } else if (n.type.endsWith('.slack')) {
      summary = expression(p.text);
      assert.equal(p.channelId.value, 'C0AJQH5NFPS');
    }
    output = options.response?.(name, index, t, output) ?? output;
    items = copy(output);
    (history[name] ||= []).push(items);
    log.push([name, t?.id]);
    const next = workflow.connections[name]?.main[port];
    if (!next) {
      assert.ok(summary);
      return { summary, log, backups, reads, state: ref('Plan next request').item.json.state };
    }
    assert.equal(next.length, 1);
    name = next[0].node;
  }
  assert.fail('workflow did not terminate');
}
const apply = { Retention_Apply: 'true' };
const data = (meetings = [], emails = []) => ({ [meetingId]: meetings, [emailId]: emails });
const writeNodes = workflow.nodes.filter(n => n.type.endsWith('.dataTable') && n.parameters.operation !== 'get').map(n => n.name);
const writes = x => x.log.filter(([n]) => writeNodes.includes(n));
const csvRows = buffer => buffer.toString().split('\r\n').length - 2;

test('native Data Table nodes only; no n8n API credential or REST URL', () => {
  const text = JSON.stringify(workflow);
  assert.ok(!text.includes('n8nApi'));
  assert.ok(!text.includes('/api/v1'));
  const tables = workflow.nodes.filter(n => n.type === 'n8n-nodes-base.dataTable');
  assert.equal(tables.length, 6);
  for (const n of tables) {
    assert.equal(n.typeVersion, 1);
    assert.ok(['get', 'update', 'deleteRows'].includes(n.parameters.operation));
    assert.ok([meetingId, emailId].includes(n.parameters.dataTableId.value));
    assert.equal(n.onError, 'continueRegularOutput');
    assert.equal(n.alwaysOutputData, true);
    // A retried write could succeed twice and report the second as "changed/gone".
    if (n.parameters.operation !== 'get') assert.equal(n.retryOnFail, undefined);
  }
});

test('explicit apply only; empty tables and exact daily timezone configuration', () => {
  assert.equal(workflow.active, false);
  assert.equal(workflow.settings.timezone, 'America/New_York');
  assert.equal(workflow.settings.errorWorkflow, 'Ka01FqAuhDXin0Kn');
  assert.equal(nodes['Daily 03.30 New York'].parameters.rule.interval[0].expression,'30 3 * * *');
  assert.match(execute(data()).summary, /0 scanned/);
  for (const flag of [undefined, 'false', 'TRUE', '1', true]) {
    const run = execute(data([row(meetingId,1,181)]), {vars:{Retention_Apply:flag}});
    assert.match(run.summary, /DRY RUN/);
    assert.match(run.summary, /Meeting Notes: 1 scanned/);
    assert.deepEqual(writes(run), []);
    assert.equal(run.backups.length, 0);
    assert.ok(!run.log.some(([n]) => n === 'Check export root'));
  }
});

test('calendar cutoffs, DST, empty and unparseable ages, preservation of the index', () => {
  const handled = { createdTasksAt: daysAgo(1), followupDraftId:'draft' };
  const rows = [
    row(meetingId,1,14,handled), row(meetingId,2,14,{slackNotificationThreadId:'posted',followupDraftId:'draft'}),
    row(meetingId,3,30), row(meetingId,4,60,{transcript:''}), row(meetingId,5,90),
    row(meetingId,6,180), row(meetingId,7,181), row(meetingId,8,365,{date:'2026-02-30'}),
    row(meetingId,9,365,{date:null}), row(meetingId,10,14,{createdTasksAt:daysAgo(1),bucket:' Personal '}),
    row(meetingId,11,15,{createdTasksAt:daysAgo(1),bucket:'Other'}), row(meetingId,12,365),
    row(meetingId,13,14,{...handled,date:now.minus({days:14}).plus({milliseconds:1}).toISO()}),
    row(meetingId,14,30,{ date:now.minus({days:30}).plus({milliseconds:1}).toISO() }),
    row(meetingId,15,180,{ date:now.minus({days:180}).minus({milliseconds:1}).toISO() }),
    row(meetingId,16,90,{date:'2026-09-04'}), row(meetingId,17,60,{date:'2026-08-05T23:30:00-04:00'}),
  ];
  delete rows[11].date;
  const emails = ['open','not_todo','ack_sent','ack_dismissed','tasks_created'].map((status,i) =>
    row(emailId,i+1,14,{status,taskId:'initial shell',ackDraftId:'pending',messages_bcc_fields:'raw'}));
  emails.push(row(emailId,6,14,{createdTasksAt:daysAgo(1),messages_from_field_name:'Alex'}));
  const run = execute(data(rows,emails),{vars:apply});
  const [m,e] = run.state.tables;
  assert.equal(m.error,undefined); assert.equal(e.error,undefined);
  assert.equal(m.unknown,3); assert.equal(m.confirmedDelete,2); assert.equal(m.confirmedSlim,7);
  assert.equal(e.confirmedSlim,5); assert.equal(emails[0].messages_body,'mail');
  assert.equal(emails[1].messages_bcc_fields,''); assert.equal(emails[5].messages_from_field_name,'Alex');
  assert.equal(rows.find(r=>r.id===1).followupDraftId,'draft'); assert.equal(rows.find(r=>r.id===2).transcript,'é');
  assert.equal(rows.find(r=>r.id===13).transcript,'é'); assert.equal(rows.find(r=>r.id===14).transcript,'é');
  assert.equal(m.exported,17); assert.equal(e.exported,6);
  assert.match(run.backups[0].toString(), /"keep ""this"", including\nnewlines"/);
  assert.ok(!run.summary.includes('newlines'));
  const again = execute(data(rows,emails),{vars:apply});
  assert.equal(writes(again).length,0); assert.equal(again.backups.length,0);
});

test('read, column and last-page export failures isolate one table', () => {
  for (const bad of ['read','column','upload']) {
    const rows = Array.from({length:80},(_,i) => row(meetingId,i+1,i===79 ? 181 : 2));
    if (bad === 'column') for (const r of rows) delete r.transcript;
    let uploads = 0;
    const run = execute(data(rows,[row(emailId,1,181)]),{vars:apply,response:(name,index,t,out)=>{
      if (t?.id !== meetingId) return;
      if (bad === 'read' && name === 'Read Meeting Notes' && out.length === 25 && out[0].json.id === 51)
        return [{json:{error:{message:'timeout'}}}];
      if (bad === 'upload' && name === 'Upload CSV page' && ++uploads === 4) return [{json:{...out[0].json,size:'0'}}];
    }});
    assert.equal(rows.length,80, bad); assert.match(run.summary,/Meeting Notes.*\n.*\n  STOPPED/, bad);
    assert.deepEqual(writes(run),[['Delete Email To-Do',emailId]], bad);
    assert.equal(run.state.tables[1].confirmedDelete,1);
  }
});

test('partial apply and uncertain write response; a retry skips completed rows', () => {
  const tables = data([1,2,3].map(id => row(meetingId,id,90)));
  const partial = execute(tables,{vars:apply,response:(name,index) =>
    name==='Blank Meeting Notes payload' && index===1 ? [{json:{error:{message:'connection lost'}}}] : undefined});
  assert.equal(partial.state.tables[0].confirmedSlim,1);
  assert.match(partial.summary,/apply slim \(outcome unconfirmed\): write failed: connection lost/);
  const again = execute(tables,{vars:apply});
  assert.equal(again.state.tables[0].confirmedSlim,1);
  assert.equal(execute(tables,{vars:apply}).backups.length,0);
});

test('shared backup errors block both tables; concurrent edit matches no revision', () => {
  const tables=data([row(meetingId,1,181)],[row(emailId,1,181)]);
  const bad=execute(tables,{vars:apply,response:name=>name==='Find dated folder'?[{json:{statusCode:403}}]:undefined});
  assert.equal(writes(bad).length,0);
  const run=execute(tables,{vars:apply,beforeWrite:(_t,rows)=>{rows[0].updatedAt=now.toISO();}});
  assert.equal(run.state.tables[0].stale,1); assert.equal(run.state.tables[1].stale,1);
  assert.equal(run.state.tables[0].confirmedDelete,0);
  assert.equal(tables[meetingId].length,1);
  const firstWrite=run.log.findIndex(([n])=>writeNodes.includes(n));
  const lastBackup=run.log.findLastIndex(([n])=>n==='Verify CSV receipt');
  assert.ok(lastBackup < firstWrite && lastBackup>=0);
});

test('2,501-row table scans in 101 bounded pages and excludes later inserts', () => {
  const rows = Array.from({ length: 2501 }, (_,i) => row(meetingId,i+1,29));
  const run = execute(data(rows),{onRead:(read,t,table)=>{
    if (read.phase==='page' && t.id===meetingId && read.after===0) table.push(row(meetingId,2502,365));
  }});
  const m = run.state.tables[0];
  assert.equal(m.scanned,2501); assert.equal(m.ceiling,2501);
  assert.equal(m.delete,0);
  const pages = run.reads.filter(r => r.table===meetingId && r.phase==='page');
  assert.equal(pages.length,101);
  assert.ok(pages.every(r => r.count <= 25 && r.width <= 25));
  assert.ok(run.reads.filter(r => r.table===meetingId && r.phase==='ceiling').length <= 2 * Math.ceil(Math.log2(2502)) + 2);
  assert.deepEqual(writes(run),[]);
});

test('row order from the node does not change the outcome', () => {
  const build = () => data(
    Array.from({length:60},(_,i) => row(meetingId,i+1,[2,20,40,200][i%4],i%4===1?{createdTasksAt:daysAgo(1),followupDraftId:'d'}:{})),
    Array.from({length:30},(_,i) => row(emailId,i+1,[2,40,200][i%3])));
  const results = ['asc','desc','shuffle'].map(order => {
    const tables = build();
    const run = execute(tables,{vars:apply,order});
    return { counts: run.state.tables.map(({scanned,slim,delete:d,confirmedSlim,confirmedDelete,exported,ceiling,error}) =>
      ({scanned,slim,d,confirmedSlim,confirmedDelete,exported,ceiling,error})), left: tables[meetingId].map(r=>r.id),
      csv: run.backups.map(b => b.toString()) };
  });
  assert.deepEqual(results[1], results[0]);
  assert.deepEqual(results[2], results[0]);
  assert.deepEqual(results[0].counts[0], {scanned:60,slim:30,d:15,confirmedSlim:30,confirmedDelete:15,exported:60,ceiling:60,error:undefined});
});

test('sparse IDs widen the window; a full wide window is re-read at 25 IDs', () => {
  // IDs 1-3, a gap left by earlier deletions, then 400 dense IDs.
  const ids = [1,2,3, ...Array.from({length:400},(_,i) => 5001+i)];
  for (const order of ['asc','shuffle']) {
    const rows = ids.map(id => row(meetingId,id,id%2 ? 200 : 2));
    const run = execute(data(rows),{vars:apply,order});
    const m = run.state.tables[0];
    assert.equal(m.error,undefined);
    assert.equal(m.scanned,403); assert.equal(m.exported,403); assert.equal(m.ceiling,5400);
    assert.equal(m.confirmedDelete,ids.filter(id => id%2).length);
    const pages = run.reads.filter(r => r.phase==='page');
    assert.ok(pages.some(r => r.width > 25 && r.count === 25), 'a full wide window was read');
    assert.ok(pages.every(r => r.count <= 25));
    assert.ok(pages.length < 5400/25, 'gap scanned in wide windows: ' + pages.length);
    assert.ok(run.backups.every(b => csvRows(b) >= 1 && csvRows(b) <= 25));
    assert.equal(run.backups.reduce((n,b) => n + csvRows(b), 0), 403);
  }
});
