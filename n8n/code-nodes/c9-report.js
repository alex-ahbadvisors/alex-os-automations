// [C9] Report: Kendra's #calendar post. Runs once per item with Execute Once on (two
// exclusive inputs meet here), so it returns one item.
const d = c9First('Decide');
let made = [];
try { if ($('Create Flight Event').isExecuted) made = $('Create Flight Event').all().map(i => i.json || {}); } catch (e) { made = []; }
const link = (c, i) => {
  const ev = made[i] || {};
  return ev.htmlLink ? '<' + ev.htmlLink + '|' + c.label + '>' : c.label;
};
const body = [];
if ((d.kind === 'change' || d.kind === 'cancellation') && (d.mentioned || []).length) {
  const which = d.mentioned.join(', ');
  body.push((d.kind === 'cancellation' ? 'The airline says ' + which + ' was cancelled.' : 'The airline says ' + which + ' changed.') +
    ' C9 never edits or deletes an event, so please check the calendar and update it by hand.');
}
(d.creates || []).forEach((c, i) => {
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
