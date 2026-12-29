// [C9] Report: Kendra's #calendar post, and the Away row to write.
const d = c9First('Decide');
let made = [];
try { if ($('Create Flight Event').isExecuted) made = $('Create Flight Event').all().map(i => i.json || {}); } catch (e) { made = []; }
const link = (c, i) => {
  const ev = made[i] || {};
  return ev.htmlLink ? '<' + ev.htmlLink + '|' + c.label + '>' : c.label;
};
const lines = [];
const head = '<@U09M2QMJACF> :airplane: *[C9] Travel email:* <' + (d.url || '') + '|' + String(d.subject || '(no subject)').slice(0, 90) + '>';
if (d.kind === 'change' || d.kind === 'cancellation') {
  const which = (d.mentioned || []).join(', ') || 'a flight';
  lines.push(head, (d.kind === 'cancellation' ? 'The airline says ' + which + ' was cancelled.' : 'The airline says ' + which + ' changed.') +
    ' C9 never edits or deletes an event, so please check the calendar and update it by hand.');
} else {
  lines.push(head);
  (d.creates || []).forEach((c, i) => {
    lines.push('• added ' + link(c, i) + ': ' + c9FmtLocal(c.s, c.depTz) + ' ' + c.dep + ' → ' + c9FmtLocal(c.e, c.arrTz) + ' ' + c.arr +
      (c.unknownAirport ? ' (airport not in C9\'s list: check the time zone)' : ''));
  });
  for (const s of (d.skipped || [])) lines.push('• skipped ' + s.num + ': ' + s.why);
  if (d.away) lines.push('• proposed Away row ' + d.away.row + ': *' + d.away.values[0] + '* (' + d.away.values[4] + '), active unticked. ' +
    'Tick it and set kind and hours: <https://docs.google.com/spreadsheets/d/1xFC_kU6jsMLvgtJSzGyh3wZNEqKQc_8KEHTyq88CB1I/edit#gid=1469024209|Away tab>');
  else if (d.awayNote) lines.push('• ' + d.awayNote);
}
for (const u of (d.unreadable || [])) lines.push('• could not read ' + u.flight + ' (' + u.why + '), so it was not added. Please add it by hand.');
if (d.kind === 'other' && !(d.creates || []).length && !(d.unreadable || []).length) lines.push('No flights found in it.');
// Runs once per item with Execute Once on, so it returns one item.
return { json: { say: !!d.say, text: lines.join('\n'), away: d.away || null } };
