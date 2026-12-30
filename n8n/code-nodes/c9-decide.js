// [C9] Decide: which flights go on the calendar, which are already there, and whether
// to propose an Away row. Reads the calendar around the flights (Read Trip Window) and
// the sheet's Away tab (Read Away Tab).
const plan = c9First('Plan Flights');
const events = ((($input.first() || {}).json || {}).items || []).filter(e => e && e.status !== 'cancelled');
const store = c9Store();
const creates = [], skipped = [], moved = [], notOn = [];
const C9_SAME_MS = 5 * 60000;          // calendar and email agree within 5 minutes
const when = (s, e, f) => c9FmtLocal(s, f.depTz) + ' ' + f.dep + ' → ' + c9FmtLocal(e, f.arrTz) + ' ' + f.arr;
// Only a booking puts flights on the calendar. A change is compared with the calendar and
// reported; a cancellation is reported.
for (const f of (plan.kind === 'booking' || plan.kind === 'change' ? (plan.flights || []) : [])) {
  const tag = (plan.key || '') + '|' + f.num;
  const re = c9FlightRe(f.num);
  const dups = events.filter(e => {
    const priv = ((e.extendedProperties || {}).private) || {};
    // 2026-12-30: C2's buffer carries the flight's title; it is not the flight.
    if (priv.aosBufferOwner || /^\s*buffer:/i.test(String(e.summary || ''))) return false;
    if (priv.aosTravelMsg && priv.aosTravelMsg.split('|')[1] === f.num) {
      const st = new Date((e.start || {}).dateTime || (e.start || {}).date || 0).getTime();
      return Math.abs(st - f.s) < 36 * 3600000;
    }
    if (!re.test(String(e.summary || '') + ' ' + String(e.description || ''))) return false;
    const st = new Date((e.start || {}).dateTime || (e.start || {}).date || 0).getTime();
    return Math.abs(st - f.s) < 36 * 3600000;
  });
  if (dups.length) {
    // An event with no clock time (all-day) can't be compared.
    const timed = dups.filter(e => (e.start || {}).dateTime && (e.end || {}).dateTime)
      .map(e => ({ s: new Date(e.start.dateTime).getTime(), e: new Date(e.end.dateTime).getTime() }));
    const agrees = !timed.length || timed.some(t => Math.abs(t.s - f.s) < C9_SAME_MS && Math.abs(t.e - f.e) < C9_SAME_MS);
    if (agrees) skipped.push({ num: f.num, why: 'already on the calendar ("' + String(dups[0].summary || '').slice(0, 60) + '")' + (plan.kind === 'change' ? (timed.length ? ', with the time this email gives: ' : ', all day, so check the time: ') + when(f.s, f.e, f) : '') });
    else moved.push({ num: f.num, calendar: when(timed[0].s, timed[0].e, f), email: when(f.s, f.e, f) });
    continue;
  }
  if (plan.kind === 'change') { notOn.push({ num: f.num, email: when(f.s, f.e, f) }); continue; }
  const desc = [((f.airline ? f.airline + ' ' : '') + f.num + (f.operatedBy ? ', operated by ' + f.operatedBy : '')) + '.',
    f.dep + (f.depTerminal ? ' Terminal ' + f.depTerminal : '') + ' ' + c9FmtLocal(f.s, f.depTz) + ' to ' +
      f.arr + (f.arrTerminal ? ' Terminal ' + f.arrTerminal : '') + ' ' + c9FmtLocal(f.e, f.arrTz) + ' (local times).',
    f.confirmation ? 'Confirmation ' + f.confirmation + '.' : '',
    'Added by [C9] from the email "' + String(plan.subject || '').slice(0, 120) + '".',
    'Read by: ' + (plan.readBy || 'AI') + '.'].filter(Boolean).join('\n');
  creates.push({ num: f.num, label: 'Flight to ' + c9City(f.arr) + ' (' + f.num + ')', s: f.s, e: f.e, dep: f.dep, arr: f.arr,
    depTz: f.depTz, arrTz: f.arrTz, unknownAirport: !f.knownDep || !f.knownArr,
    body: { id: c9EventId(f.num, f.dep, f.depLocal), summary: 'Flight to ' + c9City(f.arr) + ' (' + f.num + ')', location: c9Location(f.dep), description: desc,
      start: { dateTime: f.depLocal.slice(0, 16) + ':00', timeZone: f.depTz },
      end: { dateTime: f.arrLocal.slice(0, 16) + ':00', timeZone: f.arrTz },
      transparency: 'opaque', reminders: { useDefault: true },
      extendedProperties: { private: { aosTravelMsg: tag } } } });
}
// Away rows: one per trip or stay, proposed unticked. A stay that overlaps the flight trip
// in the same zone is folded into it. An existing row that covers the dates wins; a row C9
// proposed that is still unticked is extended; any other overlapping row is left alone and
// Kendra is told.
const sheet = c9AwayRows((c9First('Read Away Tab') || {}).values);
store.c9Proposed = store.c9Proposed || {};
const writes = [], awayNotes = [];
const props = [];
const t = plan.trip;
if (plan.kind === 'booking' && t && !t.home && (creates.length || skipped.length || moved.length)) {
  props.push({ label: 'Trip', place: t.city, first: t.first, last: t.last, tz: t.tz, oneWay: t.oneWay,
    detail: 'from ' + (plan.flights || []).map(f => f.num + ' ' + f.dep + '-' + f.arr).join(', ') });
}
if (plan.stayKind === 'booking') {
  for (const s of (plan.stays || [])) {
    if (s.tz === C9_TZ) { awayNotes.push(s.hotel + ' is in the Eastern zone, so no Away row.'); continue; }
    const same = props.find(p => c9Overlaps(p, s));
    const det = s.hotel + (s.address ? ', ' + s.address : '') + (s.confirmation ? ', confirmation ' + s.confirmation : '');
    if (same) { same.first = same.first < s.first ? same.first : s.first; same.last = same.last > s.last ? same.last : s.last; same.detail += '; stay ' + det; same.oneWay = false; continue; }
    props.push({ label: 'Stay', place: s.hotel, first: s.first, last: s.last, tz: s.tz, detail: 'stay ' + det });
  }
}
if (!sheet.ok && props.length) {
  awayNotes.push('C9 could not read the Away tab, so it proposed no row for ' +
    props.map(p => p.place + ' ' + c9Md(p.first) + '–' + c9Md(p.last)).join(', ') + '. Please add it by hand.');
  props.length = 0;
}
let nextRow = Math.max(sheet.nextRow, store.c9LastRow && Date.now() - (store.c9LastRow.at || 0) < 15 * 60000 ? store.c9LastRow.row + 1 : 0);
const span = p => c9Md(p.first) + '–' + c9Md(p.last);
for (const p of props) {
  const tripKey = p.first + '|' + p.last + '|' + p.tz;
  const covered = sheet.rows.find(r => r.name && r.start <= p.first && r.end >= p.last && (!r.tz || r.tz === p.tz));
  if (covered) { awayNotes.push('Away tab already covers ' + span(p) + ' ("' + covered.name + '"), so no row proposed.'); continue; }
  if (store.c9Proposed[tripKey]) { awayNotes.push('An Away row for ' + span(p) + ' was already proposed.'); continue; }
  const near = sheet.rows.find(r => r.name && r.start && r.end && c9Overlaps({ tz: r.tz || p.tz, first: r.start, last: r.end }, p));
  if (near && !near.active && /\(from email\)\s*$/.test(near.name)) {
    const first = near.start < p.first ? near.start : p.first, last = near.end > p.last ? near.end : p.last;
    const v = near.values.slice(0, 10);
    while (v.length < 10) v.push('');
    v[0] = near.name.replace(/\d{1,2}\/\d{1,2}–\d{1,2}\/\d{1,2}/, c9Md(first) + '–' + c9Md(last));
    v[1] = first; v[2] = last; v[8] = false;
    v[9] = (String(v[9] || '') + ' Extended by [C9]: ' + p.detail + '.').trim();
    writes.push({ row: near.row, tripKey: first + '|' + last + '|' + p.tz, range: "'Away'!A" + near.row + ':J' + near.row, values: v, extend: true, name: v[0] });
    continue;
  }
  if (near) { awayNotes.push('Away row ' + near.row + ' ("' + near.name + '") overlaps ' + span(p) + '; left as it is, so check its dates.'); continue; }
  const name = p.label + ': ' + p.place + ' ' + span(p) + ' (from email)';
  writes.push({ row: nextRow, tripKey, range: "'Away'!A" + nextRow + ':J' + nextRow, name,
    values: [name, p.first, p.last, 'working', p.tz, '', '', '', false,
      'Proposed by [C9] ' + p.detail + (p.oneWay ? '; one-way, so set the end date' : '') + '. Tick active and set kind (off or working) and hours to use it.'] });
  nextRow += 1;
}
// A cancelled stay never edits the sheet: Kendra is told which row may no longer apply.
if (plan.stayKind === 'cancellation') {
  for (const s of (plan.stays || [])) {
    const r = sheet.rows.find(x => x.name && ((s.confirmation && x.notes.includes(s.confirmation)) || c9Overlaps({ tz: x.tz || s.tz, first: x.start, last: x.end }, s)));
    awayNotes.push((s.hotel || 'A stay') + ' ' + c9Md(s.first) + '–' + c9Md(s.last) + ' was cancelled.' +
      (r ? ' Away row ' + r.row + ' ("' + r.name + '") may no longer apply; C9 left it as it is.' : ' No Away row matches it.'));
  }
}
const away = writes.length ? writes : null, awayNote = awayNotes.join(' ');
const say = plan.kind !== 'other' || (plan.flights || []).length > 0 || (plan.unreadable || []).length > 0 ||
  plan.stayKind === 'cancellation' || writes.length > 0 || awayNotes.length > 0;
return [{ json: { kind: plan.kind, creates, skipped, moved, notOn, modified: !!plan.modified, unreadable: plan.unreadable || [], mentioned: plan.mentioned || [],
  away, awayNote, say, stayKind: plan.stayKind, stays: plan.stays || [], subject: plan.subject, url: plan.url, key: plan.key } }];
