// [C9] Report: Kendra's #calendar post. Runs once per item with Execute Once on (two
// exclusive inputs meet here), so it returns one item.
const d = c9First('Decide');
let made = [];
try { if ($('Create Flight Event').isExecuted) made = $('Create Flight Event').all().map(i => i.json || {}); } catch (e) { made = []; }
// Create Flight Event continues on error so a refused duplicate (409: another run added this
// flight seconds ago) can be told apart. Any other failure stops here: S8 alerts, the email is
// not marked done, and the daily catch-up tries it again.
const clash = i => {
  const err = (made[i] || {}).error;
  if (!err) return false;
  const s = typeof err === 'string' ? err : JSON.stringify(err) + ' ' + String(err.message || '');
  if (/\b409\b|already exists|duplicate/i.test(s)) return true;
  throw new Error('[C9] could not add ' + d.creates[i].num + ' to the calendar: ' + s.slice(0, 300));
};
const link = (c, i) => {
  const ev = made[i] || {};
  return ev.htmlLink ? '<' + ev.htmlLink + '|' + c.label + '>' : c.label;
};
const body = [];
if (d.kind === 'change' || d.kind === 'cancellation') {
  const which = [...new Set(d.mentioned || [])].join(', ');
  const hand = ' C9 never edits or deletes an event, so please check the calendar and update it by hand.';
  if (which) body.push((d.kind === 'cancellation' ? 'The airline says ' + which + ' was cancelled.' : 'The airline reports a change, delay or warning for ' + which + '.') + hand);
  // No flight named: say so rather than stay silent. A cancelled stay has its own line below.
  else if (!(d.stayKind === 'cancellation' && (d.stays || []).length)) {
    body.push((d.kind === 'cancellation' ? 'This email reports a cancellation' : 'This email reports a change, delay or warning') +
      ', but C9 could not tell for which flight or booking. Please open the email.' + hand);
  }
}
if (d.modified) body.push('• :warning: This itinerary replaces an earlier one. C9 did not remove the old flights: please delete any that no longer apply.');
for (const m of (d.moved || [])) {
  body.push('• :warning: *different time for ' + m.num + '*: the calendar says ' + m.calendar + ', this email says ' + m.email + '. C9 did not change it. Please check which is right.');
}
for (const n of (d.notOn || [])) body.push('• ' + n.num + ' is not on the calendar: ' + n.email + '. If this is the new flight, please add it by hand.');
(d.creates || []).forEach((c, i) => {
  if (clash(i)) {
    body.push('• skipped ' + c.num + ': C9 already added it once. If it is not on the calendar (deleted by hand), please add it by hand.');
    return;
  }
  body.push('• added ' + link(c, i) + ': ' + c9FmtLocal(c.s, c.depTz) + ' ' + c.dep + ' → ' + c9FmtLocal(c.e, c.arrTz) + ' ' + c.arr +
    (c.unknownAirport ? ' (airport not in C9\'s list: check the time zone)' : ''));
});
for (const s of (d.skipped || [])) body.push('• skipped ' + s.num + ': ' + s.why);
const sheetLink = '<https://docs.google.com/spreadsheets/d/1xFC_kU6jsMLvgtJSzGyh3wZNEqKQc_8KEHTyq88CB1I/edit#gid=1469024209|Away tab>';
for (const w of (d.away || [])) {
  body.push(w.extend
    ? '• extended Away row ' + w.row + ' to *' + w.name + '* (still unticked). ' + sheetLink
    : '• proposed Away row ' + w.row + ': *' + w.name + '* (' + w.values[4] + '), active unticked. Tick it and set kind and hours: ' + sheetLink);
}
if (d.awayNote) body.push('• ' + d.awayNote);
for (const u of (d.unreadable || [])) body.push('• could not read ' + u.flight + ' (' + u.why + '), so it was not added. Please add it by hand.');
const head = '<@U09M2QMJACF> :airplane: *[C9] Travel email:* <' + (d.url || '') + '|' + String(d.subject || '(no subject)').slice(0, 90) + '>';
return { json: { say: body.length > 0, text: [head].concat(body).join('\n'), away: d.away || null } };
