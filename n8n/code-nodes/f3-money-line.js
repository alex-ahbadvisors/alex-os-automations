// [F3] Money Line (2026-12-29, Alex): one line for the Monday daily brief.
// Open AR (invoices AHB sent, filed by [F2]) by age, and AP waiting (invoices to
// pay, filed by [F1]) with what falls due in the next 7 days. Deterministic, no
// AI. Reads the ClickUp task pages from 'Get AR Tasks' and 'Get AP Tasks'; a list
// that can't be read is named, never guessed.
const F3_TZ = 'America/New_York';
const F3_AR_AMOUNT = '70137b89-8b56-46d1-a356-75db21fb8d1b';     // Amount Due (currency)
const F3_AR_DUE = '2471a30f-cba5-4db7-b223-d9e36889ee91';        // Due Date (date)
const F3_AR_STATUS = 'e510392e-ddba-4b16-ac65-3a7fb4b76f26';     // Invoice Status (drop-down)
const F3_AR_SETTLED = ['b16d9b0e-7381-4934-b70c-795aafbe65d9', '6ecdc899-c406-49ec-a01b-929ce495e470'];  // Payment Received, Write-off
const F3_AR_SETTLED_NAMES = ['payment received', 'write-off'];
const F3_AP_EXPENSE = 'cab63c89-4cdd-4f13-88f2-af9afceb079e';    // Expense (currency), when someone fills it
// [F1]'s task name: "[YYYY-MM-DD] Vendor – 123.45  USD"
const F3_AP_NAME_RE = /^\[\d{4}-\d{2}-\d{2}\]\s.+\s[–-]\s*([\d,]+(?:\.\d+)?)\s+([A-Z]{3})\s*$/;

function f3DayKey(ms) {
  return new Intl.DateTimeFormat('en-CA', { timeZone: F3_TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(ms));
}
function f3DayNum(key) { const [y, m, d] = key.split('-').map(Number); return Date.UTC(y, m - 1, d) / 86400000; }
const F3_USD = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
function f3Money(n) { return '$' + F3_USD.format(Math.round(n)); }
function f3Field(t, id) { return ((t && t.custom_fields) || []).find(f => f && f.id === id) || null; }
function f3Num(v) {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(String(v).replace(/[$,\s]/g, ''));
  return Number.isFinite(n) ? n : null;
}
function f3MsKey(v) { const n = f3Num(v); return n !== null && n > 0 ? f3DayKey(n) : ''; }
function f3IsClosed(t) {
  const type = String(((t && t.status) || {}).type || '').toLowerCase();
  return type === 'closed' || type === 'done';
}
// A drop-down value arrives as an option id, an orderindex, or an object.
function f3OptionId(f) {
  if (!f) return '';
  const v = f.value;
  if (v && typeof v === 'object') return String(v.id || '');
  const opts = ((f.type_config || {}).options) || [];
  const byIndex = opts.find(o => String(o.orderindex) === String(v));
  if (byIndex) return String(byIndex.id);
  return v === null || v === undefined ? '' : String(v);
}
function f3OptionName(f) {
  if (!f) return '';
  if (f.value && typeof f.value === 'object') return String(f.value.name || '');
  const id = f3OptionId(f);
  const o = (((f.type_config || {}).options) || []).find(x => String(x.id) === id);
  return o ? String(o.name || '') : '';
}

// Every task from a node's pages, de-duplicated, or null when the list could not be read.
function f3Tasks(pages) {
  if (!Array.isArray(pages) || !pages.length) return null;
  const seen = {}, out = [];
  let read = false;
  for (const p of pages) {
    if (!p || p.error || !Array.isArray(p.tasks)) continue;
    read = true;
    for (const t of p.tasks) if (t && t.id && !seen[t.id]) { seen[t.id] = true; out.push(t); }
  }
  return read ? out : null;
}

function f3Ar(tasks, todayKey) {
  const today = f3DayNum(todayKey);
  const r = { n: 0, total: 0, noAmount: 0, buckets: [0, 0, 0, 0], bucketN: [0, 0, 0, 0], over60: 0, over60N: 0,
    dueWeek: 0, dueWeekN: 0, pastDue: 0, pastDueN: 0, oldest: 0 };
  for (const t of tasks) {
    if (f3IsClosed(t)) continue;
    const st = f3Field(t, F3_AR_STATUS);
    if (F3_AR_SETTLED.includes(f3OptionId(st)) || F3_AR_SETTLED_NAMES.includes(f3OptionName(st).toLowerCase())) continue;
    r.n++;
    const amt = f3Num((f3Field(t, F3_AR_AMOUNT) || {}).value);
    if (amt === null) r.noAmount++; else r.total += amt;
    const m = String(t.name || '').match(/^\[(\d{4}-\d{2}-\d{2})\]/);
    const issued = m ? m[1] : f3MsKey(t.date_created);
    if (issued) {
      const age = Math.max(0, today - f3DayNum(issued));
      r.oldest = Math.max(r.oldest, age);
      const b = age <= 30 ? 0 : age <= 60 ? 1 : age <= 90 ? 2 : 3;
      r.bucketN[b]++; if (amt !== null) r.buckets[b] += amt;
      if (age > 60) { r.over60N++; if (amt !== null) r.over60 += amt; }
    }
    const due = f3MsKey((f3Field(t, F3_AR_DUE) || {}).value) || f3MsKey(t.due_date);
    if (due && f3DayNum(due) < today) { r.pastDueN++; if (amt !== null) r.pastDue += amt; }
    else if (due && f3DayNum(due) <= today + 6) { r.dueWeekN++; if (amt !== null) r.dueWeek += amt; }
  }
  return r;
}

function f3Ap(tasks, todayKey) {
  const today = f3DayNum(todayKey);
  const r = { n: 0, total: 0, noAmount: 0, other: {}, dueWeek: 0, dueWeekN: 0, overdueN: 0 };
  for (const t of tasks) {
    if (f3IsClosed(t)) continue;
    const name = String(t.name || '').trim();
    const nm = name.match(F3_AP_NAME_RE);
    const exp = f3Num((f3Field(t, F3_AP_EXPENSE) || {}).value);
    if (!nm && exp === null) continue;                 // a to-do on the list, not an invoice
    r.n++;
    const cur = nm ? nm[2] : 'USD';
    const amt = exp !== null ? exp : f3Num(nm[1]);
    const due = f3MsKey(t.due_date);
    const soon = due && f3DayNum(due) <= today + 6;
    if (due && f3DayNum(due) < today) r.overdueN++;
    if (amt === null) { r.noAmount++; if (soon) r.dueWeekN++; continue; }
    if (cur !== 'USD') { r.other[cur] = (r.other[cur] || 0) + 1; if (soon) r.dueWeekN++; continue; }
    r.total += amt;
    if (soon) { r.dueWeekN++; r.dueWeek += amt; }
  }
  return r;
}

function f3Line(arPages, apPages, nowMs) {
  const todayKey = f3DayKey(nowMs);
  const arT = f3Tasks(arPages), apT = f3Tasks(apPages);
  if (!arT && !apT) return { line: 'Money: unavailable (AR and AP lists unreadable).', details: [], todayKey };
  const parts = [], details = [];
  if (!arT) parts.push('AR unavailable (list unreadable)');
  else {
    const a = f3Ar(arT, todayKey);
    if (!a.n) parts.push('AR nothing open');
    else {
      let s = 'AR ' + f3Money(a.total) + ' open (' + a.n + ')';
      if (a.over60N) s += ', ' + f3Money(a.over60) + ' over 60 days (' + a.over60N + ')';
      if (a.pastDueN) s += ', ' + f3Money(a.pastDue) + ' past due (' + a.pastDueN + ')';
      if (a.dueWeekN) s += ', ' + f3Money(a.dueWeek) + ' due this week (' + a.dueWeekN + ')';
      parts.push(s);
      const lbl = ['0–30', '31–60', '61–90', '90+'];
      details.push('AR by age: ' + lbl.map((l, i) => l + ' ' + f3Money(a.buckets[i]) + ' (' + a.bucketN[i] + ')').join(' · ') +
        '; oldest ' + a.oldest + ' days' + (a.noAmount ? '; ' + a.noAmount + ' without an amount' : '') + '.');
    }
  }
  if (!apT) parts.push('AP unavailable (list unreadable)');
  else {
    const p = f3Ap(apT, todayKey);
    if (!p.n) parts.push('AP nothing waiting');
    else {
      let s = 'AP ' + f3Money(p.total) + ' waiting (' + p.n + ')';
      if (p.dueWeekN) s += ', ' + f3Money(p.dueWeek) + ' due in 7 days (' + p.dueWeekN + ')';
      parts.push(s);
      const extra = [];
      if (p.overdueN) extra.push(p.overdueN + ' past due');
      if (p.noAmount) extra.push(p.noAmount + ' without an amount');
      for (const c of Object.keys(p.other).sort()) extra.push(p.other[c] + ' in ' + c + ' (not in the total)');
      if (extra.length) details.push('AP: ' + extra.join('; ') + '.');
    }
  }
  return { line: 'Money: ' + parts.join('; ') + '.', details, todayKey };
}

function f3Pages(node) { try { return $(node).all().map(i => i.json); } catch (e) { return []; } }
const f3 = f3Line(f3Pages('Get AR Tasks'), f3Pages('Get AP Tasks'), Date.now());
return [{ json: { line: f3.line, details: f3.details, asOf: f3.todayKey } }];
