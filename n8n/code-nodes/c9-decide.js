// [C9] Decide: which flights go on the calendar, which are already there, and whether
// to propose an Away row. Reads the calendar around the flights (Read Trip Window) and
// the sheet's Away tab (Read Away Tab).
const plan = c9First('Plan Flights');
const events = ((($input.first() || {}).json || {}).items || []).filter(e => e && e.status !== 'cancelled');
const store = c9Store();
const creates = [], skipped = [];
// Only a booking puts flights on the calendar; a change or cancellation is reported.
for (const f of (plan.kind === 'booking' ? (plan.flights || []) : [])) {
  const tag = (plan.key || '') + '|' + f.num;
  const re = c9FlightRe(f.num);
  const dup = events.find(e => {
    const priv = ((e.extendedProperties || {}).private) || {};
    if (priv.aosTravelMsg && priv.aosTravelMsg.split('|')[1] === f.num) {
      const st = new Date((e.start || {}).dateTime || (e.start || {}).date || 0).getTime();
      return Math.abs(st - f.s) < 36 * 3600000;
    }
    if (!re.test(String(e.summary || '') + ' ' + String(e.description || ''))) return false;
    const st = new Date((e.start || {}).dateTime || (e.start || {}).date || 0).getTime();
    return Math.abs(st - f.s) < 36 * 3600000;
  });
  if (dup) { skipped.push({ num: f.num, why: 'already on the calendar ("' + String(dup.summary || '').slice(0, 60) + '")' }); continue; }
  const desc = [((f.airline ? f.airline + ' ' : '') + f.num + (f.operatedBy ? ', operated by ' + f.operatedBy : '')) + '.',
    f.dep + (f.depTerminal ? ' Terminal ' + f.depTerminal : '') + ' ' + c9FmtLocal(f.s, f.depTz) + ' to ' +
      f.arr + (f.arrTerminal ? ' Terminal ' + f.arrTerminal : '') + ' ' + c9FmtLocal(f.e, f.arrTz) + ' (local times).',
    f.confirmation ? 'Confirmation ' + f.confirmation + '.' : '',
    'Added by [C9] from the email "' + String(plan.subject || '').slice(0, 120) + '".',
    'Read by: ' + (plan.readBy || 'AI') + '.'].filter(Boolean).join('\n');
  creates.push({ num: f.num, label: 'Flight to ' + c9City(f.arr) + ' (' + f.num + ')', s: f.s, e: f.e, dep: f.dep, arr: f.arr,
    depTz: f.depTz, arrTz: f.arrTz, unknownAirport: !f.knownDep || !f.knownArr,
    body: { summary: 'Flight to ' + c9City(f.arr) + ' (' + f.num + ')', location: c9Location(f.dep), description: desc,
      start: { dateTime: f.depLocal.slice(0, 16) + ':00', timeZone: f.depTz },
      end: { dateTime: f.arrLocal.slice(0, 16) + ':00', timeZone: f.arrTz },
      transparency: 'opaque', reminders: { useDefault: true },
      extendedProperties: { private: { aosTravelMsg: tag } } } });
}
// One Away row per trip, proposed unticked, unless the sheet (or this run) already has it.
let away = null, awayNote = '';
const t = plan.trip;
if (plan.kind === 'booking' && t && !t.home && (creates.length || skipped.length)) {
  const sheet = c9AwayRows((c9First('Read Away Tab') || {}).values);
  store.c9Proposed = store.c9Proposed || {};
  const tripKey = t.first + '|' + t.last + '|' + t.tz;
  const covered = c9Covered(sheet.rows, t.first, t.last);
  if (covered) awayNote = 'Away tab already covers ' + c9Md(t.first) + '–' + c9Md(t.last) + ' ("' + covered.name + '"), so no row proposed.';
  else if (store.c9Proposed[tripKey]) awayNote = 'An Away row for ' + c9Md(t.first) + '–' + c9Md(t.last) + ' was already proposed.';
  else {
    const recent = store.c9LastRow && Date.now() - (store.c9LastRow.at || 0) < 15 * 60000 ? store.c9LastRow.row + 1 : 0;
    const row = Math.max(sheet.nextRow, recent);
    const name = 'Trip: ' + t.city + ' ' + c9Md(t.first) + '–' + c9Md(t.last) + ' (from email)';
    const flights = (plan.flights || []).map(f => f.num + ' ' + f.dep + '-' + f.arr).join(', ');
    away = { row, tripKey, range: "'Away'!A" + row + ':J' + row,
      values: [name, t.first, t.last, 'working', t.tz, '', '', '', false,
        'Proposed by [C9] from ' + flights + (t.oneWay ? '; one-way, so set the end date' : '') +
        '. Tick active and set kind (off or working) and hours to use it.'] };
  }
}
const say = plan.kind !== 'other' || (plan.flights || []).length > 0 || (plan.unreadable || []).length > 0;
return [{ json: { kind: plan.kind, creates, skipped, unreadable: plan.unreadable || [], mentioned: plan.mentioned || [],
  away, awayNote, say, subject: plan.subject, url: plan.url, key: plan.key } }];
