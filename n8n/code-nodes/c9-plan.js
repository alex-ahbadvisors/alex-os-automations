// [C9] Plan Flights: check what the extractor read, deterministically. Anything that
// does not hold together goes to Kendra as "could not read", never onto the calendar.
const input = c9First('Build Extraction Input');
// Two exclusive inputs: the code parsers (Parse Known Formats) or the AI fallback.
const known = c9First('Parse Known Formats');
let x = known.parsed ? known : ((($input.first() || {}).json || {}).output || {});
if (typeof x === 'string') { try { x = JSON.parse(x); } catch (e) { x = {}; } }
const readBy = known.parsed ? known.readBy : 'AI';
const kind = ['booking', 'change', 'cancellation'].includes(String(x.email_kind || '').toLowerCase())
  ? String(x.email_kind).toLowerCase() : 'other';
const plan = c9PlanFlights(x.flights);
const trip = kind === 'booking' ? c9Trip(plan.flights) : null;
const st = c9PlanStays(x.stays);
// Hard rule: a receipt or refund never proposes a stay, whatever the reader said. A receipt
// that records a cancellation is a cancellation.
let stayKind = kind;
const subj = String(input.subject || ''), body = String(input.text || '');
if (/refund/i.test(subj)) stayKind = 'other';
else if (/receipt/i.test(subj)) stayKind = /cancell?ation/i.test(subj + ' ' + body) ? 'cancellation' : 'other';
const ss = plan.flights.map(f => f.s), es = plan.flights.map(f => f.e);
const now = Date.now();
const wMin = ss.length ? Math.min(...ss) - 36 * 3600000 : now;
const wMax = es.length ? Math.max(...es) + 36 * 3600000 : now + 60000;
// Runs once per item with Execute Once on (two exclusive inputs), so it returns one item.
return { json: {
  kind, flights: plan.flights, unreadable: plan.unreadable.concat(stayKind === 'booking' ? st.unreadable : []), trip,
  stays: st.stays, stayKind, modified: !!x.modified,
  mentioned: (Array.isArray(x.flights) ? x.flights : []).map(f => c9NormFlight(f && f.flight_number)).filter(Boolean),
  windowMin: new Date(wMin).toISOString(), windowMax: new Date(wMax).toISOString(),
  key: input.key, messageId: input.messageId, subject: input.subject, url: input.url, readBy
} };
