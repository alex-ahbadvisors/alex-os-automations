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
  const columns = load(file).nodes.find(n => n.name === name).parameters.columns.schema;
  schemas[id] = columns.map(({ id: name, type }) => ({ name, type: type === 'dateTime' ? 'date' : type }));
}
function row(table, id, age, fields = {}) {
  const defaults = Object.fromEntries(schemas[table].map(c => [c.name, null]));
  return { ...defaults, id, createdAt: daysAgo(365), updatedAt: daysAgo(1), date: daysAgo(age),
    notes: 'keep "this", including\nnewlines', ...(table === meetingId ? { transcript: 'é' } : { messages_body: 'mail' }), ...fields };
}
const copy = structuredClone;

// Walk the actual connection graph and evaluate its Code nodes and request parameters.
// Replace the network, the clock, and the binary store. All writes target these fixture arrays.
function execute(tables, options = {}) {
  const vars = { Retention_ExportFolderId: 'root', ...options.vars };
  const history = {}, log = [], backups = [];
  let name = 'Manual dry run or apply', item = { json: {} }, summary;
  const ref = key => {
    const series = history[key] || [];
    return { first: (_, run) => series.at(run ?? -1), last: (_, run) => series.at(run ?? -1), item: series.at(-1) };
  };
  const evalJs = (script, index) => Function('$json','$','$vars','$now','$runIndex','$execution','DateTime',script)(
    item.json, ref, vars, now, index, { id: 'fixture' }, DateTime);
  const expression = s => typeof s === 'string' && s.startsWith('={{')
    ? evalJs('return (' + s.slice(3,-2) + ')') : s;
  for (let step = 0; step < 10000; step++) {
    const n = nodes[name], p = n.parameters, index = (history[name] || []).length;
    const request = history['Plan next request']?.at(-1)?.json;
    const t = request?.state.tables[request.state.index], table = tables[t?.id];
    let output = {}, port = 0;
    if (n.type.endsWith('.code')) {
      output = evalJs(p.jsCode, index).json;
    } else if (n.type.endsWith('.switch')) {
      port = expression(p.output);
      output = item.json;
    } else if (n.type.endsWith('.set')) {
      output = expression(p.jsonOutput);
    } else if (n.type.endsWith('.convertToFile')) {
      assert.equal(p.operation, 'toBinary');
      backups.push(Buffer.from(item.json[p.sourceProperty], 'base64'));
    } else if (n.type.endsWith('.googleDrive')) {
      const content = backups.at(-1);
      assert.equal(expression(p.folderId.value), 'dated');
      assert.equal(p.options.simplifyOutput, false);
      assert.equal(nodes['Backup receipt fields'].parameters.options.stripBinary, false);
      output = { id: 'csv', name: expression(p.name), size: String(content.length), mimeType: 'text/csv', parents: ['dated'] };
    } else if (n.type.endsWith('.httpRequest')) {
      const query = Object.fromEntries((p.queryParameters?.parameters || []).map(k => [k.name, expression(k.value)]));
      let body;
      if (name === 'Read schema') body = { id: t.id, name: t.name, columns: schemas[t.id] };
      else if (name === 'Read highest ID') {
        assert.equal(query.sortBy, 'id:desc');
        body = { data: table.slice(-1), nextCursor: table.length > 1 ? 'more' : null };
      } else if (name === 'Read row page') {
        assert.equal(query.sortBy, 'id:asc');
        const bounds = JSON.parse(query.filter);
        assert.deepEqual(bounds.filters.map(f => [f.columnName,f.condition]), [['id','gt'],['id','lte']]);
        const [lo,hi] = bounds.filters.map(f => f.value);
        const rows = table.filter(r => r.id > lo && r.id <= hi);
        assert.equal(Number(query.limit), 25);
        body = { data: rows.slice(0,25), nextCursor: rows.length > 25 ? 'more' : null };
      } else if (name === 'Check export root') body = { id: 'root', name: '@ n8n retention exports', mimeType: folderType };
      else if (name === 'Find dated folder') {
        assert.ok(query.q.includes("'root' in parents") && query.q.includes(now.toISODate()));
        body = { files: [] };
      } else if (name === 'Create dated folder') body = { id: 'dated', ...expression(p.jsonBody) };
      else {
        const patch = p.method === 'PATCH';
        assert.equal(p.method, patch ? 'PATCH' : 'DELETE');
        const payload = patch ? expression(p.jsonBody) : {};
        const filter = patch ? payload.filter : JSON.parse(query.filter);
        assert.equal(filter.type, 'and');
        assert.deepEqual(filter.filters.map(f => [f.columnName,f.condition]), [['id','eq'],['updatedAt','eq']]);
        const [id,revision] = filter.filters.map(f => f.value);
        options.beforeWrite?.(t, table, id);
        const i = table.findIndex(r => r.id === id && r.updatedAt === revision);
        body = [];
        if (i >= 0) {
          if (patch) Object.assign(table[i], payload.data, { updatedAt: now.toISO() });
          body = patch ? [table[i]] : table.splice(i,1);
        }
      }
      output = { statusCode: 200, body: copy(body) };
    } else if (n.type.endsWith('.slack')) {
      summary = expression(p.text);
      assert.equal(p.channelId.value, 'C0AJQH5NFPS');
    }
    output = options.response?.(name, index, t, output) ?? output;
    item = { json: copy(output) };
    (history[name] ||= []).push(item);
    log.push([name,t?.id]);
    const next = workflow.connections[name]?.main[port];
    if (!next) {
      assert.ok(summary);
      return { summary, log, backups, state: ref('Plan next request').item.json.state };
    }
    assert.equal(next.length, 1);
    name = next[0].node;
  }
  assert.fail('workflow did not terminate');
}
const apply = { Retention_Apply: 'true' };
const data = (meetings = [], emails = []) => ({ [meetingId]: meetings, [emailId]: emails });
const writes = x => x.log.filter(([n]) => ['Blank heavy fields','Delete expired row'].includes(n));

test('explicit apply only; empty tables and exact daily timezone configuration', () => {
  assert.equal(workflow.active, false);
  assert.equal(workflow.settings.timezone, 'America/New_York');
  assert.equal(workflow.settings.errorWorkflow, 'Ka01FqAuhDXin0Kn');
  assert.equal(nodes['Daily 03.30 New York'].parameters.rule.interval[0].expression,'30 3 * * *');
  assert.match(execute(data()).summary, /0 scanned/);
  for (const flag of [undefined, 'false', 'TRUE', '1', true]) {
    const run = execute(data([row(meetingId,1,181)]), {vars:{Retention_Apply:flag}});
    assert.match(run.summary, /DRY RUN/);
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

test('paged scan; count, schema and last-page export failures isolate one table', () => {
  for (const bad of ['Read row page','Read schema','Upload CSV page']) {
    const rows = Array.from({length:80},(_,i) => row(meetingId,i+1,i===79 ? 181 : 2));
    const run = execute(data(rows,[row(emailId,1,181)]),{vars:apply,response:(name,index,t,out)=>{
      if (name !== bad || t.id !== meetingId) return;
      if (name==='Read schema') return {...out,body:{...out.body,columns:out.body.columns.filter(c=>c.name!=='transcript')}};
      if (index===3) return name==='Read row page' ? {statusCode:500} : {...out,size:'0'};
    }});
    assert.equal(rows.length,80); assert.match(run.summary,/STOPPED/);
    assert.deepEqual(writes(run),[['Delete expired row',emailId]]);
    assert.equal(run.state.tables[1].confirmedDelete,1);
  }
});

test('partial apply and uncertain write response; a retry skips completed rows', () => {
  const tables = data([1,2,3].map(id => row(meetingId,id,90)));
  const partial = execute(tables,{vars:apply,response:(name,index) =>
    name==='Blank heavy fields' && index===1 ? {error:'connection lost'} : undefined});
  assert.equal(partial.state.tables[0].confirmedSlim,1);
  assert.match(partial.summary,/outcome unconfirmed/);
  const again = execute(tables,{vars:apply});
  assert.equal(again.state.tables[0].confirmedSlim,1);
  assert.equal(execute(tables,{vars:apply}).backups.length,0);
});

test('shared backup errors block both tables; concurrent edit matches no revision', () => {
  const tables=data([row(meetingId,1,181)],[row(emailId,1,181)]);
  const bad=execute(tables,{vars:apply,response:name=>name==='Find dated folder'?{statusCode:403}:undefined});
  assert.equal(writes(bad).length,0);
  const run=execute(tables,{vars:apply,beforeWrite:(_t,rows)=>{rows[0].updatedAt=now.toISO();}});
  assert.equal(run.state.tables[0].stale,1); assert.equal(run.state.tables[1].stale,1);
  assert.equal(run.state.tables[0].confirmedDelete,0);
  const firstWrite=run.log.findIndex(([n])=>n==='Delete expired row');
  const lastBackup=run.log.findLastIndex(([n])=>n==='Verify CSV receipt');
  assert.ok(lastBackup < firstWrite && lastBackup>=0);
});

test('2,501-row table scans in 101 bounded reads and excludes later inserts', () => {
  const rows = Array.from({ length: 2501 }, (_,i) => row(meetingId,i+1,29));
  const run = execute(data(rows),{response:(name,index,table,out)=>{
    if (name==='Read highest ID' && table.id===meetingId) rows.push(row(meetingId,2502,365));
  }});
  assert.equal(run.state.tables[0].scanned,2501);
  assert.equal(run.state.tables[0].delete,0);
  assert.equal(run.log.filter(([name])=>name==='Read row page').length,101);
  assert.deepEqual(writes(run),[]);
});
