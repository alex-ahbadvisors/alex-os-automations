// ===== c9-travel-lib (2026-12-29) =====
// [C9] Travel Emails -> Calendar. Shared by every Code node in C9.
// A flight confirmation that reaches alex@ahbadvisors.com becomes a calendar event in
// Google's own "events from Gmail" format, so C2 reads it as a flight (airport buffers):
//   title    "Flight to Paris (DL 8741)"
//   location "Kennedy Intl JFK"
// and one Away-tab row per trip is proposed, active unticked, for Kendra to confirm.
// Never edits or deletes an event; a change or cancellation is reported to Kendra.

const C9_TZ = 'America/New_York';
const C9_CALENDAR = 'alex@ahbadvisors.com';
// Airport -> [short name as Google prints it, city, IANA zone]. Unknown airports still
// work: the extractor's zone is used and the location is the bare code.
const C9_AIRPORTS = {
  JFK: ['Kennedy Intl', 'New York', 'America/New_York'], EWR: ['Newark Liberty Intl', 'Newark', 'America/New_York'],
  LGA: ['LaGuardia', 'New York', 'America/New_York'], BOS: ['Logan Intl', 'Boston', 'America/New_York'],
  DCA: ['Reagan National', 'Washington', 'America/New_York'], IAD: ['Dulles Intl', 'Washington', 'America/New_York'],
  ATL: ['Hartsfield-Jackson Atlanta Intl', 'Atlanta', 'America/New_York'], MIA: ['Miami Intl', 'Miami', 'America/New_York'],
  ORD: ["O'Hare Intl", 'Chicago', 'America/Chicago'], AUS: ['Austin-Bergstrom Intl', 'Austin', 'America/Chicago'],
  SAT: ['San Antonio Intl', 'San Antonio', 'America/Chicago'], DFW: ['Dallas/Fort Worth Intl', 'Dallas', 'America/Chicago'],
  DEN: ['Denver Intl', 'Denver', 'America/Denver'], PHX: ['Sky Harbor Intl', 'Phoenix', 'America/Phoenix'],
  LAS: ['Harry Reid Intl', 'Las Vegas', 'America/Los_Angeles'], LAX: ['Los Angeles Intl', 'Los Angeles', 'America/Los_Angeles'],
  SFO: ['San Francisco Intl', 'San Francisco', 'America/Los_Angeles'], SEA: ['Seattle-Tacoma Intl', 'Seattle', 'America/Los_Angeles'],
  CDG: ['Charles de Gaulle', 'Paris', 'Europe/Paris'], ORY: ['Orly', 'Paris', 'Europe/Paris'], NCE: ["Nice Cote d'Azur", 'Nice', 'Europe/Paris'],
  LHR: ['Heathrow', 'London', 'Europe/London'], LGW: ['Gatwick', 'London', 'Europe/London'], DUB: ['Dublin', 'Dublin', 'Europe/Dublin'],
  MAD: ['Madrid-Barajas', 'Madrid', 'Europe/Madrid'], BCN: ['Barcelona-El Prat', 'Barcelona', 'Europe/Madrid'],
  FCO: ['Rome Fiumicino', 'Rome', 'Europe/Rome'], MXP: ['Milan Malpensa', 'Milan', 'Europe/Rome'],
  AMS: ['Amsterdam Schiphol', 'Amsterdam', 'Europe/Amsterdam'], FRA: ['Frankfurt', 'Frankfurt', 'Europe/Berlin'],
  MUC: ['Munich', 'Munich', 'Europe/Berlin'], ZRH: ['Zurich', 'Zurich', 'Europe/Zurich'], LIS: ['Lisbon', 'Lisbon', 'Europe/Lisbon'],
  MEX: ['Mexico City Intl', 'Mexico City', 'America/Mexico_City'], GDL: ['Guadalajara Intl', 'Guadalajara', 'America/Mexico_City'],
  CUN: ['Cancun Intl', 'Cancun', 'America/Cancun'], SJD: ['Los Cabos Intl', 'Los Cabos', 'America/Mazatlan'],
  SCL: ['Santiago Intl', 'Santiago', 'America/Santiago'], PUQ: ['Punta Arenas', 'Punta Arenas', 'America/Punta_Arenas'],
  GRU: ['Sao Paulo Guarulhos', 'Sao Paulo', 'America/Sao_Paulo'], EZE: ['Ezeiza Intl', 'Buenos Aires', 'America/Argentina/Buenos_Aires'],
  DXB: ['Dubai Intl', 'Dubai', 'Asia/Dubai'], SIN: ['Singapore Changi', 'Singapore', 'Asia/Singapore'],
  HND: ['Tokyo Haneda', 'Tokyo', 'Asia/Tokyo'], NRT: ['Tokyo Narita', 'Tokyo', 'Asia/Tokyo'], HKG: ['Hong Kong Intl', 'Hong Kong', 'Asia/Hong_Kong']
};
// Senders read. The Missive rule "040 [HOOK] Travel bookings" lists the same domains (keep both in
// step); the daily catch-up searches each one (Missive "conversations with this domain").
const C9_DOMAINS = ['delta.com', 'united.com', 'aa.com', 'jetblue.com', 'alaskaair.com', 'airfrance.com', 'airfrance.fr',
  'ba.com', 'britishairways.com', 'latam.com', 'americanexpress.com', 'expedia.com', 'navan.com',
  'chasetravel.com', 'res-marriott.com', 'sohohouse.com', 'airbnb.com'];
// Per-sender subject rules (2026-12-29): only bookings, changes, cancellations and
// receipts; never promotions. Marriott Bonvoy promos come from email-marriott.com,
// which is not searched; Soho House reminders come from each house's own domain.
const C9_DOMAIN_SUBJECT = {
  // Card mail comes from here too: only trip and flight emails are read.
  'americanexpress.com': /\b(trip|flight|itinerary)\b/i,
  'res-marriott.com': /Reservation (Confirmation|Cancellation)/i,
  'sohohouse.com': /Booking Confirmation/i,
  'airbnb.com': /Reservation (confirmed|cancel|change|altered)|receipt|refund/i,
  'chasetravel.com': /Trip ID|Reservation|Itinerary|Cancel/i
};
// Senders whose mail is read; anything else from these domains is ignored.
function c9SenderOk(address) {
  const a = String(address || '').toLowerCase();
  if (/@email-marriott\.com$|marriottbonvoy@/.test(a)) return false;
  // Amex Travel writes from two addresses; member. and email. are promotions.
  if (/americanexpress\.com$/.test(a)) return /@(welcome|myamextravel)\.americanexpress\.com$/.test(a);
  if (/airbnb\.com$/.test(a)) return /^(automated|express)@airbnb\.com$/.test(a);
  if (/sohohouse\.com$/.test(a)) return /^bedrooms@sohohouse\.com$/.test(a);
  if (/marriott\.com$/.test(a)) return /@res-marriott\.com$/.test(a);
  return true;
}
// A conversation is a candidate only when its subject looks like a booking or a change.
const C9_SUBJECT_RE = /\b(itinerary|confirm(ed|ation)?|e-?ticket|ticket|trip|booking|reservation|receipt|refund|flight|cancel(led|ed|lation)?|schedule change|changed?|travel|delay(s|ed)?|updated?|rebook(ed|ing)?|advisory)\b/i;
const C9_LOOKBACK_DAYS = 3;          // only conversations active in the last 3 days
const C9_KEEP_DAYS = 120;            // processed-message memory

function c9Valid(tz) { try { new Intl.DateTimeFormat('en-US', { timeZone: tz }); return !!tz; } catch (e) { return false; } }
// "YYYY-MM-DDTHH:MM" on a zone's wall clock -> epoch ms (DST-correct).
function c9WallToMs(local, tz) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(String(local || ''));
  if (!m || !c9Valid(tz)) return NaN;
  const asUtc = Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]);
  let guess = asUtc;
  for (let i = 0; i < 3; i++) {
    const o = {};
    for (const q of new Intl.DateTimeFormat('en-US', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date(guess))) o[q.type] = q.value;
    const shown = Date.UTC(+o.year, +o.month - 1, +o.day, +o.hour % 24, +o.minute);
    guess += asUtc - shown;
  }
  return guess;
}
function c9Day(ms, tz) {
  return new Intl.DateTimeFormat('en-CA', { timeZone: tz || C9_TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(ms));
}
function c9Md(day) { const p = String(day).split('-'); return (+p[1]) + '/' + (+p[2]); }
function c9FmtLocal(ms, tz) {
  return new Intl.DateTimeFormat('en-US', { timeZone: tz, weekday: 'short', month: 'numeric', day: 'numeric', hour: 'numeric',
    minute: '2-digit', hour12: true }).format(new Date(ms)).replace(',', '');
}
// "DL8741", "dl 8741", "DL 08741" -> "DL 8741"; anything else -> ''.
function c9NormFlight(s) {
  const m = /^\s*([A-Z0-9]{2})\s*0*(\d{1,4})\s*$/i.exec(String(s || ''));
  return m && /[A-Z]/i.test(m[1]) ? m[1].toUpperCase() + ' ' + m[2] : '';
}
function c9FlightRe(f) {
  const [code, num] = f.split(' ');
  return new RegExp('\\b' + code + '\\s?0*' + num + '\\b', 'i');
}
function c9Airport(code) { return C9_AIRPORTS[String(code || '').toUpperCase()] || null; }
function c9Location(code) { const a = c9Airport(code); return a ? a[0] + ' ' + code.toUpperCase() : code.toUpperCase(); }
function c9City(code, fallback) { const a = c9Airport(code); return a ? a[1] : (fallback || code.toUpperCase()); }
function c9StripHtml(html) {
  return String(html || '').replace(/<style[\s\S]*?<\/style>/gi, ' ').replace(/<script[\s\S]*?<\/script>/gi, ' ')
    .replace(/<br\s*\/?>/gi, '\n').replace(/<\/(p|div|tr|li|h\d)>/gi, '\n').replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ').replace(/&rarr;|&#8594;|&#x2192;/gi, '\u2192').replace(/&amp;/g, '&').replace(/&#39;/g, "'").replace(/&quot;/g, '"')
    .replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
}
function c9Store() { try { return $getWorkflowStaticData('global'); } catch (e) { return {}; } }
function c9Safe(node) { try { return $(node).all().map(i => i.json || {}); } catch (e) { return []; } }
// Which of C9_DOMAINS an address belongs to ('' when none).
function c9DomainOf(address) {
  const a = String(address || '').toLowerCase();
  return C9_DOMAINS.find(d => a.endsWith('@' + d) || a.endsWith('.' + d)) || '';
}
// A calendar event id made from the flight itself (number, airport, local day), so two runs
// that overlap cannot both add it: Google refuses the second (409). Hex is within the allowed a-v, 0-9.
function c9EventId(num, dep, depLocal) {
  const s = String(num) + '|' + String(dep) + '|' + String(depLocal).slice(0, 10);
  return 'c9' + Array.from(s.toLowerCase()).map(ch => ch.charCodeAt(0).toString(16).padStart(2, '0')).join('');
}
function c9First(node) { const a = c9Safe(node); return a.length ? a[0] : {}; }

// Validate the extractor's flights. Returns { flights, unreadable } with times as epoch ms.
function c9PlanFlights(raw) {
  const flights = [], unreadable = [];
  for (const f of (Array.isArray(raw) ? raw : [])) {
    const num = c9NormFlight(f && f.flight_number);
    const dep = String((f && f.dep_iata) || '').trim().toUpperCase(), arr = String((f && f.arr_iata) || '').trim().toUpperCase();
    const why = [];
    if (!num) why.push('flight number');
    if (!/^[A-Z]{3}$/.test(dep) || !/^[A-Z]{3}$/.test(arr)) why.push('airport codes');
    const depTz = (c9Airport(dep) || [])[2] || (c9Valid(f && f.dep_tz) ? f.dep_tz : '');
    const arrTz = (c9Airport(arr) || [])[2] || (c9Valid(f && f.arr_tz) ? f.arr_tz : '');
    if (!depTz || !arrTz) why.push('time zones');
    const s = c9WallToMs(f && f.dep_local, depTz), e = c9WallToMs(f && f.arr_local, arrTz);
    if (!isFinite(s) || !isFinite(e)) why.push('times');
    else if (e <= s) why.push('arrival not after departure');
    else if (e - s > 30 * 3600000) why.push('flight longer than 30 hours');
    if (why.length) { unreadable.push({ flight: num || String((f && f.flight_number) || '?'), why: why.join(', ') }); continue; }
    flights.push({ num, dep, arr, depTz, arrTz, s, e, depLocal: f.dep_local, arrLocal: f.arr_local,
      airline: String(f.airline || '').trim(), operatedBy: String(f.operated_by || '').trim(),
      confirmation: String(f.confirmation || '').trim().slice(0, 12), depTerminal: String(f.dep_terminal || '').trim(),
      arrTerminal: String(f.arr_terminal || '').trim(), knownDep: !!c9Airport(dep), knownArr: !!c9Airport(arr) });
  }
  flights.sort((a, b) => a.s - b.s);
  return { flights, unreadable };
}
// The trip: where Alex lands on the first leg out of the New York area, until the last
// leg home. Days are Alex's ET calendar days (the Away tab's convention).
function c9Trip(flights) {
  if (!flights.length) return null;
  const outbound = flights[0];
  const destTz = outbound.arrTz;
  if (destTz === C9_TZ) {
    const away = flights.find(f => f.arrTz !== C9_TZ);
    if (!away) return { home: true };
  }
  const first0 = flights.find(f => f.arrTz !== C9_TZ) || outbound;
  // 2026-12-30: a connection is not the destination. Follow flights that leave the airport
  // just reached within 24 hours, unless they head home.
  let leg = first0;
  for (;;) {
    const next = flights.find(f => f.dep === leg.arr && f.s >= leg.e && f.s - leg.e < 24 * 3600000 && f.arrTz !== C9_TZ);
    if (!next) break;
    leg = next;
  }
  const back = flights.filter(f => f.s > leg.s && f.arrTz === C9_TZ).pop();
  const first = c9Day(first0.e, C9_TZ);
  const last = back ? c9Day(back.s, C9_TZ) : first;
  return { home: false, city: c9City(leg.arr), tz: leg.arrTz, first, last, oneWay: !back };
}
// Validate stays: dates as YYYY-MM-DD, check-out on or after check-in, a known zone.
function c9PlanStays(raw) {
  const stays = [], unreadable = [];
  for (const s of (Array.isArray(raw) ? raw : [])) {
    const name = String((s && s.hotel) || '').trim() || 'a stay';
    const a = String((s && s.check_in) || '').slice(0, 10), b = String((s && s.check_out) || '').slice(0, 10);
    const ok = d => /^\d{4}-\d{2}-\d{2}$/.test(d);
    const tz = c9StayTz(s && s.city, s && s.country, s && s.address);
    const why = [];
    if (!ok(a) || !ok(b)) why.push('dates'); else if (b < a) why.push('check-out before check-in');
    if (!tz) why.push('time zone');
    if (why.length) { unreadable.push({ flight: name, why: why.join(', ') }); continue; }
    stays.push({ hotel: name, first: a, last: b, tz, city: c9StayCity(s.city, s.address) || name, address: String(s.address || '').trim(),
      confirmation: String(s.confirmation || '').trim().slice(0, 24) });
  }
  return { stays, unreadable };
}
// Away rows from the sheet (values API: header row first).
function c9AwayRows(values) {
  const rows = Array.isArray(values) ? values : [];
  // No header row means the sheet was not read (2026-12-30): nothing may be written then,
  // because the next free row is unknown and row 2 could hold a real trip.
  if (!rows.length || !rows[0].map(h => String(h || '').trim()).includes('name')) return { ok: false, rows: [], nextRow: 0 };
  const head = rows[0].map(h => String(h || '').trim());
  const at = k => head.indexOf(k);
  const out = [];
  let lastFilled = 1;
  rows.slice(1).forEach((r, i) => {
    const name = String(r[at('name')] || '').trim();
    if (name) lastFilled = i + 2;
    out.push({ row: i + 2, name, start: c9Iso(String(r[at('start_date')] || '').trim()), end: c9Iso(String(r[at('end_date')] || '').trim()),
      tz: String(r[at('timezone')] || '').trim(), active: /^true$/i.test(String(r[at('active')] || '').trim()), notes: String(r[at('notes')] || ''),
      values: head.map((_, j) => r[j] == null ? '' : r[j]) });
  });
  return { ok: true, rows: out, nextRow: lastFilled + 1 };
}
function c9Iso(s) { const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(s); return m ? m[3] + '-' + m[1].padStart(2, '0') + '-' + m[2].padStart(2, '0') : String(s || '').slice(0, 10); }
function c9Covered(rows, first, last) {
  return rows.find(r => r.name && r.start <= first && r.end >= last) || null;
}
// Same zone and overlapping or touching (within a day).
function c9Overlaps(a, b) { return a.tz === b.tz && a.first <= c9AddDays(b.last, 1) && b.first <= c9AddDays(a.last, 1); }

// ---- Known formats, read by code (2026-12-29). The AI extractor is only a fallback. ----
// Neither format carries schema.org markup, so both are read from the flattened text.
const C9_MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];
function c9MonthIdx(s) {
  const k = String(s || '').toLowerCase().slice(0, 3);
  return C9_MONTHS.findIndex(m => m.slice(0, 3) === k);
}
function c9Pad(n) { return String(n).padStart(2, '0'); }
function c9Clock(s) {
  const m = /(\d{1,2}):(\d{2})\s*([AP])\.?M/i.exec(String(s || ''));
  if (!m) return null;
  let h = +m[1] % 12; if (/p/i.test(m[3])) h += 12;
  return c9Pad(h) + ':' + m[2];
}
function c9AddDays(day, n) {
  const [y, mo, d] = day.split('-').map(Number);
  const t = new Date(Date.UTC(y, mo - 1, d + n));
  return t.getUTCFullYear() + '-' + c9Pad(t.getUTCMonth() + 1) + '-' + c9Pad(t.getUTCDate());
}
function c9TitleCase(s) { return String(s || '').toLowerCase().replace(/\b[a-z]/g, c => c.toUpperCase()).trim(); }
const C9_NOT_AIRPORT = ['TSA', 'PRE', 'MIN', 'GMT', 'EST', 'EDT', 'PST', 'PDT', 'CST', 'CDT', 'AND', 'THE', 'FOR', 'DAY', 'USA', 'SKY', 'PAY', 'APP'];

// Amex Travel itinerary: per flight a day header "Thursday, June 10, 2027" and an airline
// line "DELTA AIR LINES - New York - Paris", then From: IATA ... 05:30 PM, To: IATA ...
// 06:55 AM +1 Day(s), Flight Number: DL 8741, Operated by ..., Airline Confirmation: CODE.
function c9ParseAmex(text) {
  const t = String(text || '');
  if (!/American\s*Express/i.test(t) || !/Flight Number:/i.test(t)) return null;
  const dayRe = /(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+([A-Z][a-z]+)\s+(\d{1,2}),?\s+(\d{4})/g;
  const heads = [];
  let m;
  while ((m = dayRe.exec(t))) heads.push({ at: m.index, end: dayRe.lastIndex, mo: c9MonthIdx(m[1]), d: +m[2], y: +m[3] });
  const flights = [];
  heads.forEach((h, i) => {
    const seg = t.slice(h.end, i + 1 < heads.length ? heads[i + 1].at : t.length);
    if (!/Flight Number:/i.test(seg) || h.mo < 0) return;
    const day = h.y + '-' + c9Pad(h.mo + 1) + '-' + c9Pad(h.d);
    const fromPart = (/From:([\s\S]*?)To:/i.exec(seg) || [])[1] || '';
    const toPart = (/To:([\s\S]*?)(?:Flight Number:|$)/i.exec(seg) || [])[1] || '';
    const dep = (/\b([A-Z]{3})\b/.exec(fromPart) || [])[1] || '';
    const arr = (/\b([A-Z]{3})\b/.exec(toPart) || [])[1] || '';
    const dt = c9Clock((/(\d{1,2}:\d{2}\s*[AP]\.?M)/i.exec(fromPart) || [])[1]);
    const atm = /(\d{1,2}:\d{2}\s*[AP]\.?M)(?:\s*\+\s*(\d+)\s*Day)?/i.exec(toPart);
    const at = atm ? c9Clock(atm[1]) : null;
    const plus = atm && atm[2] ? +atm[2] : 0;
    const airline = (/^\s*\**\s*([A-Z][A-Z .&'-]+?)\s+-\s+/m.exec(seg) || [])[1] || '';
    flights.push({
      airline: c9TitleCase(airline), flight_number: (/Flight Number:\s*\**\s*([A-Z0-9]{2}\s?\d{1,4})\b/i.exec(seg) || [])[1] || '',
      operated_by: c9TitleCase((/Operated by\s+([A-Za-z][A-Za-z .&'-]*?)(?=\s*(?:\n|\||\*|Airline|Duration|$))/i.exec(seg) || [])[1] || ''),
      dep_iata: dep, arr_iata: arr, dep_local: dt ? day + 'T' + dt : '', arr_local: at ? c9AddDays(day, plus) + 'T' + at : '',
      dep_terminal: (/Terminal\s+([A-Z0-9]{1,3})\b/i.exec(fromPart) || [])[1] || '',
      arr_terminal: (/Terminal\s+([A-Z0-9]{1,3})\b/i.exec(toPart) || [])[1] || '',
      confirmation: (/Airline Confirmation:\s*\**\s*([A-Z0-9]{5,8})\b/i.exec(seg) || [])[1] || ''
    });
  });
  return flights.length ? { email_kind: 'booking', flights, readBy: 'Amex parser' } : null;
}

// Amex Travel change notice (noreply@myamextravel.americanexpress.com, "Notification of Changes
// to Your 02/01/2027 Flight"): per leg "Delta Air Lines 1166", "MON, FEB 1, 2027", the two airport
// codes, "Departure Arrival", then times. A changed time is printed twice, the old one first; an
// unchanged one once. The printed duration belongs to the new times, so it decides which is which:
// when it does not fit, nothing is guessed and the AI reads the email (real notices, 10/24 and 11/21).
const C9_AIRLINE_CODES = { 'delta air lines': 'DL', 'united airlines': 'UA', 'american airlines': 'AA', 'jetblue airways': 'B6', 'jetblue': 'B6',
  'alaska airlines': 'AS', 'air france': 'AF', 'british airways': 'BA', 'latam airlines': 'LA', 'klm royal dutch airlines': 'KL', 'virgin atlantic': 'VS' };
function c9LocalIso(ms, tz) {
  const o = {};
  for (const q of new Intl.DateTimeFormat('en-US', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    hourCycle: 'h23' }).formatToParts(new Date(ms))) o[q.type] = q.value;
  return o.year + '-' + o.month + '-' + o.day + 'T' + o.hour + ':' + o.minute;
}
function c9ParseAmexChange(text) {
  const t = String(text || '');
  const headRe = /([A-Za-z][A-Za-z ]+?)[ \t]+(\d{1,4})\s+(?:MON|TUE|WED|THU|FRI|SAT|SUN),?\s+([A-Z]{3})\s+(\d{1,2}),?\s+(\d{4})/g;
  const heads = [];
  let m;
  while ((m = headRe.exec(t))) heads.push({ at: m.index, end: headRe.lastIndex, airline: m[1].trim(), num: m[2], day: m[5] + '-' + c9Pad(c9MonthIdx(m[3]) + 1) + '-' + c9Pad(+m[4]) });
  if (!heads.length) return null;
  const flights = [];
  for (let i = 0; i < heads.length; i++) {
    const h = heads[i], seg = t.slice(h.end, i + 1 < heads.length ? heads[i + 1].at : t.length);
    const code = C9_AIRLINE_CODES[h.airline.toLowerCase()];
    const ports = (seg.split(/Departure/)[0].match(/\b[A-Z]{3}\b/g) || []).filter(c9Airport);
    const dur = /Estimated Time:\s*(\d+)\s*hour\(?s?\)?(?:\s*and\s*(\d+)\s*minute)?/i.exec(seg);
    const span = /Departure\s*\|?\s*Arrival([\s\S]*?)(?:Status:|Estimated Time)/i.exec(seg);
    const times = span ? (span[1].match(/\d{1,2}:\d{2}\s*[AP]\.?M/gi) || []).map(c9Clock) : [];
    if (!code || ports.length < 2 || !dur || times.length < 2 || times.length > 4 || /Status:\s*\|?\s*(cancel|unconfirmed)/i.test(seg)) return null;
    const depTz = c9Airport(ports[0])[2], arrTz = c9Airport(ports[1])[2];
    const ms = (+dur[1] * 60 + +(dur[2] || 0)) * 60000;
    // [new departure, new arrival] for each way the printed times can be read.
    const ways = times.length === 2 ? [[times[0], times[1]]] : times.length === 4 ? [[times[1], times[3]]] : [[times[0], times[2]], [times[1], times[2]]];
    const fit = ways.map(w => ({ dep: h.day + 'T' + w[0], arr: c9LocalIso(c9WallToMs(h.day + 'T' + w[0], depTz) + ms, arrTz), clock: w[1] })).filter(x => x.arr.slice(11) === x.clock);
    if (fit.length !== 1) return null;
    flights.push({ airline: c9TitleCase(h.airline), flight_number: code + ' ' + h.num, operated_by: '', dep_iata: ports[0], arr_iata: ports[1],
      dep_local: fit[0].dep, arr_local: fit[0].arr, confirmation: (/Airline Booking Reference:\s*\|?\s*([A-Z0-9]{5,8})\b/i.exec(seg) || [])[1] || '' });
  }
  return { email_kind: 'change', flights, stays: [], readBy: 'Amex change parser' };
}

// Delta "Trip Details" (pre-trip email): "Sunday, September 27", "ORD→LGA",
// "CONFIRMATION # CODE", then per leg "Flight 1 of 2", "DL1390", "Boarding Closes 6:50 PM",
// departure "7:05 PM", a duration, "Sun, Sep 27", arrival "10:33 PM", "ORD- ... LGA".
// No year is printed: it is the email's year, or the next one for a month before the email's.
function c9ParseDelta(text, subject, sentIso) {
  const t = String(text || '');
  if (!/Trip Details/i.test(String(subject || '')) && !/Flight\s+\d+\s+of\s+\d+/i.test(t)) return null;
  if (!/Flight\s+\d+\s+of\s+\d+/i.test(t)) return null;
  const sent = new Date(sentIso || Date.now());
  const year = mo => sent.getUTCFullYear() + (mo < sent.getUTCMonth() ? 1 : 0);
  const dateRe = /(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,?\s+([A-Z][a-z]+)\s+(\d{1,2})\b(?!:)/g;
  const toDay = m => { const mo = c9MonthIdx(m[1]); return mo < 0 ? '' : year(mo) + '-' + c9Pad(mo + 1) + '-' + c9Pad(+m[2]); };
  const conf = (/CONFIRMATION\s*#\s*:?\s*([A-Z0-9]{5,8})\b/i.exec(t) || [])[1] || '';
  const route = /\b([A-Z]{3})\s*\u2192\s*([A-Z]{3})\b/.exec(t);
  const legRe = /Flight\s+(\d+)\s+of\s+(\d+)/gi;
  const starts = [];
  let m;
  while ((m = legRe.exec(t))) starts.push({ at: m.index, end: legRe.lastIndex, n: +m[1], of: +m[2] });
  if (!starts.length) return null;
  const firstDate = (() => { dateRe.lastIndex = 0; const d = dateRe.exec(t.slice(0, starts[0].at)); return d ? toDay(d) : ''; })();
  const flights = [];
  let lastDay = firstDate;
  starts.forEach((s, i) => {
    const chunk = t.slice(s.end, i + 1 < starts.length ? starts[i + 1].at : t.length);
    const num = (/\b([A-Z][A-Z0-9]|[A-Z0-9][A-Z])\s?(\d{1,4})\b/.exec(chunk.replace(/Boarding Closes[^\n]*?[AP]\.?M/gi, ' ')) || []);
    const clean = chunk.replace(/Boarding Closes\s*\d{1,2}:\d{2}\s*[AP]\.?M/gi, ' ');
    const tm = [];
    const tre = /(\d{1,2}:\d{2}\s*[AP]\.?M)/gi;
    let x;
    while ((x = tre.exec(clean))) tm.push({ at: x.index, v: c9Clock(x[1]) });
    const dates = [];
    dateRe.lastIndex = 0;
    while ((x = dateRe.exec(clean))) dates.push({ at: x.index, v: toDay(x) });
    const depT = tm[0], arrT = tm[1];
    const depDay = (dates.filter(d => depT && d.at < depT.at).pop() || {}).v || lastDay;
    const arrDay = (dates.filter(d => depT && arrT && d.at > depT.at && d.at < arrT.at).pop() || {}).v || depDay;
    const ap = /\b([A-Z]{3})\s*-/.exec(clean);
    let dep = ap ? ap[1] : '', arr = '';
    if (ap) {
      const after = clean.slice(ap.index + ap[0].length);
      const toks = after.match(/\b[A-Z]{3}\b/g) || [];
      arr = toks.find(k => k !== dep && !C9_NOT_AIRPORT.includes(k)) || '';
    }
    if ((!dep || !arr) && route && s.of === 1) { dep = route[1]; arr = route[2]; }
    flights.push({ airline: 'Delta', flight_number: num.length ? num[1] + ' ' + num[2] : '', operated_by: '',
      dep_iata: dep, arr_iata: arr, dep_local: depT && depDay ? depDay + 'T' + depT.v : '', arr_local: arrT && arrDay ? arrDay + 'T' + arrT.v : '',
      confirmation: conf });
    lastDay = arrDay || depDay;
  });
  return flights.length ? { email_kind: 'booking', flights, readBy: 'Delta parser' } : null;
}
// ---- Stays (hotels, houses, rentals): an Away row is proposed, never a calendar event ----
const C9_CITY_TZ = {
  'london': 'Europe/London', 'paris': 'Europe/Paris', 'cannes': 'Europe/Paris', 'nice': 'Europe/Paris', 'rome': 'Europe/Rome',
  'milan': 'Europe/Rome', 'madrid': 'Europe/Madrid', 'barcelona': 'Europe/Madrid', 'lisbon': 'Europe/Lisbon',
  'amsterdam': 'Europe/Amsterdam', 'berlin': 'Europe/Berlin', 'munich': 'Europe/Berlin', 'zurich': 'Europe/Zurich',
  'dublin': 'Europe/Dublin', 'los angeles': 'America/Los_Angeles', 'west hollywood': 'America/Los_Angeles',
  'san francisco': 'America/Los_Angeles', 'las vegas': 'America/Los_Angeles', 'miami': 'America/New_York',
  'miami beach': 'America/New_York', 'chicago': 'America/Chicago', 'austin': 'America/Chicago', 'san antonio': 'America/Chicago',
  'mexico city': 'America/Mexico_City', 'guadalajara': 'America/Mexico_City', 'tokyo': 'Asia/Tokyo', 'singapore': 'Asia/Singapore',
  'dubai': 'Asia/Dubai', 'new york': 'America/New_York', 'brooklyn': 'America/New_York'
};
const C9_COUNTRY_TZ = { 'united kingdom': 'Europe/London', 'uk': 'Europe/London', 'england': 'Europe/London', 'france': 'Europe/Paris',
  'italy': 'Europe/Rome', 'spain': 'Europe/Madrid', 'portugal': 'Europe/Lisbon', 'netherlands': 'Europe/Amsterdam',
  'germany': 'Europe/Berlin', 'switzerland': 'Europe/Zurich', 'ireland': 'Europe/Dublin', 'japan': 'Asia/Tokyo', 'singapore': 'Asia/Singapore',
  'united arab emirates': 'Asia/Dubai', 'uae': 'Asia/Dubai' };
const C9_STATE_TZ = { 'california': 'America/Los_Angeles', 'nevada': 'America/Los_Angeles', 'washington': 'America/Los_Angeles',
  'oregon': 'America/Los_Angeles', 'arizona': 'America/Phoenix', 'colorado': 'America/Denver', 'utah': 'America/Denver',
  'texas': 'America/Chicago', 'illinois': 'America/Chicago', 'tennessee': 'America/Chicago', 'louisiana': 'America/Chicago',
  'minnesota': 'America/Chicago', 'florida': 'America/New_York', 'new york': 'America/New_York', 'massachusetts': 'America/New_York',
  'georgia': 'America/New_York', 'district of columbia': 'America/New_York', 'pennsylvania': 'America/New_York',
  'new jersey': 'America/New_York', 'connecticut': 'America/New_York', 'north carolina': 'America/New_York' };
// Zone of a stay from its city, else the US state in its address, else the country; '' if unknown.
function c9StayTz(city, country, address) {
  const hay = ' ' + [city, address, country].map(s => String(s || '').toLowerCase()).join(' , ') + ' ';
  const cities = Object.keys(C9_CITY_TZ).sort((a, b) => b.length - a.length);
  const c = cities.find(k => new RegExp('[^a-z]' + k.replace(/ /g, '\\s+') + '[^a-z]').test(hay));
  if (c) return C9_CITY_TZ[c];
  const states = Object.keys(C9_STATE_TZ).sort((a, b) => b.length - a.length);
  const st = states.find(k => new RegExp(',\\s*' + k.replace(/ /g, '\\s+') + '\\b').test(hay));
  if (st) return C9_STATE_TZ[st];
  const co = Object.keys(C9_COUNTRY_TZ).sort((a, b) => b.length - a.length).find(k => new RegExp('[^a-z]' + k + '[^a-z]').test(hay));
  return co ? C9_COUNTRY_TZ[co] : '';
}
function c9StayCity(city, address) {
  const hay = ' ' + String(city || '') + ' ' + String(address || '') + ' ';
  const k = Object.keys(C9_CITY_TZ).sort((a, b) => b.length - a.length).find(x => new RegExp('[^a-z]' + x.replace(/ /g, '\\s+') + '[^a-z]', 'i').test(hay));
  return k ? c9TitleCase(k) : String(city || '').trim();
}
const C9_DATE_LONG = /(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+([A-Z][a-z]+)\s+(\d{1,2}),?\s+(\d{4})/;
function c9LongDay(s) {
  const m = C9_DATE_LONG.exec(String(s || ''));
  if (!m) return '';
  const mo = c9MonthIdx(m[1]);
  return mo < 0 ? '' : m[3] + '-' + c9Pad(mo + 1) + '-' + c9Pad(+m[2]);
}

// Chase Travel flight: "Depart:" (and "Return:") blocks with the date "Sun, Mar 01, 2026",
// then "07:37 am" GDL, "09:57 am" SFO, a duration, the airline, "DL 7981 | Boeing ...",
// "operated by AEROMEXICO". "Airline confirmation: CODE" once. Hotels have no known layout.
function c9ParseChase(text) {
  const t = String(text || '');
  if (!/(Depart|Return):/i.test(t)) return null;
  const conf = (/Airline confirmation:\s*([A-Z0-9]{5,8})\b/i.exec(t) || [])[1] || '';
  const re = /(Depart|Return):/gi;
  const marks = [];
  let m;
  while ((m = re.exec(t))) marks.push({ at: m.index, end: re.lastIndex });
  const flights = [];
  marks.forEach((k, i) => {
    const seg = t.slice(k.end, i + 1 < marks.length ? marks[i + 1].at : t.length);
    const d = /(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,?\s+([A-Z][a-z]+)\s+(\d{1,2}),?\s+(\d{4})/.exec(seg);
    if (!d) return;
    const day = d[3] + '-' + c9Pad(c9MonthIdx(d[1]) + 1) + '-' + c9Pad(+d[2]);
    const after = seg.slice(d.index + d[0].length);
    const legs = [];
    const tre = /(\d{1,2}:\d{2}\s*[ap]\.?m\.?)\s*\|?\s*([A-Z]{3})\b/gi;
    let x;
    while ((x = tre.exec(after)) && legs.length < 2) legs.push({ t: c9Clock(x[1]), code: x[2].toUpperCase() });
    if (legs.length < 2) return;
    const num = /\b([A-Z][A-Z0-9]|[A-Z0-9][A-Z])\s?(\d{1,4})\s*\|/.exec(after);
    const plus = /\+\s*(\d)\s*day/i.exec(after.slice(0, 200));
    // An arrival clock earlier than the departure clock on a short hop means the next day.
    const next = plus ? +plus[1] : 0;
    flights.push({ airline: ((/\b([A-Z][a-z]+(?:\s[A-Z][a-z]+)*\s(?:Air\s?Lines|Airlines|Airways|Air))\b/.exec(after) || [])[1] || ''),
      flight_number: num ? num[1] + ' ' + num[2] : '', operated_by: c9TitleCase((/operated by\s+([A-Za-z][A-Za-z .&'-]*?)(?=\s*(?:\n|\||$))/i.exec(after) || [])[1] || ''),
      dep_iata: legs[0].code, arr_iata: legs[1].code, dep_local: day + 'T' + legs[0].t, arr_local: c9AddDays(day, next) + 'T' + legs[1].t,
      confirmation: conf });
  });
  return flights.length ? { email_kind: 'booking', flights, stays: [], readBy: 'Chase Travel parser' } : null;
}

// Marriott (any brand): subject "Reservation Confirmation #n for <Hotel>" or
// "Reservation Cancellation #n for <Hotel>"; "Check-In: | Tuesday, November 19, 2024 | 04:00 PM";
// "Check-Out: | ..."; the address line before Check-In; "Confirmation Number: n".
function c9ParseMarriott(text, subject) {
  const s = String(subject || ''), t = String(text || '');
  const sm = /Reservation (Confirmation|Cancellation)\s*#?\s*([A-Z0-9]+)?\s*for\s+(.+)$/i.exec(s);
  if (!sm) return null;
  const inDay = c9LongDay((/Check-?In:\s*\|?\s*([^|\n]+)/i.exec(t) || [])[1]);
  const outDay = c9LongDay((/Check-?Out:\s*\|?\s*([^|\n]+)/i.exec(t) || [])[1]);
  const before = t.slice(0, Math.max(0, t.search(/Check-?In:/i))).split('\n').map(x => x.trim()).filter(Boolean);
  const address = (before.reverse().find(x => /\d/.test(x) && /(USA|United States|United Kingdom|France|Italy|Spain|Mexico|Japan|,)/.test(x)) || '').replace(/\|/g, ' ').trim();
  const conf = (/Confirmation Number:\s*\|?\s*([A-Z0-9]+)/i.exec(t) || [])[1] || sm[2] || '';
  const stay = { hotel: sm[3].trim(), check_in: inDay, check_out: outDay, city: '', country: '', address, confirmation: conf };
  return { email_kind: /cancel/i.test(sm[1]) ? 'cancellation' : 'booking', flights: [], stays: [stay], readBy: 'Marriott parser' };
}

// Soho House (bedrooms@sohohouse.com): "Booking confirmation for <House>";
// "Check in | Saturday, October 10, 2026 after 15:00"; "Check out | ...";
// "Reservation number | CODE"; "Address" then the address line.
function c9ParseSoho(text) {
  const t = String(text || '');
  const h = /Booking confirmation for\s+([^\n|]+)/i.exec(t);
  if (!h) return null;
  const inDay = c9LongDay((/Check in\s*\|?\s*([^\n]+)/i.exec(t) || [])[1]);
  const outDay = c9LongDay((/Check out\s*\|?\s*([^\n]+)/i.exec(t) || [])[1]);
  const address = ((/\bAddress\b\s*\|?\s*\n?\s*([^\n]+)/.exec(t) || [])[1] || '').replace(/\+\d[\d\s()-]{6,}.*$/, '').trim();
  const conf = (/Reservation number\s*\|?\s*([A-Z0-9-]+)/i.exec(t) || [])[1] || '';
  return { email_kind: 'booking', flights: [], stays: [{ hotel: h[1].trim(), check_in: inDay, check_out: outDay, city: '', country: '',
    address, confirmation: conf }], readBy: 'Soho House parser' };
}

// Try the code parsers in order; null means "let the AI read it".
function c9ParseKnown(text, subject, from, sentIso) {
  const f = String(from || '').toLowerCase();
  // Marriott's own cancellation subject is a known layout; read it before the change/cancel guard.
  if (/@res-marriott\.com$/.test(f)) { const mm = c9ParseMarriott(text, subject); if (mm) return mm; }
  if (/@myamextravel\.americanexpress\.com$/.test(f)) return c9ParseAmexChange(text);
  if (/cancel|schedule change|change[ds]?\b|delay|update|rebook|advisory/i.test(String(subject || ''))) return null;
  if (/^bedrooms@sohohouse\.com$/.test(f)) { const so = c9ParseSoho(text); if (so) return so; }
  if (/chasetravel\.com$/.test(f)) { const ch = c9ParseChase(text); if (ch) return ch; }
  if (/americanexpress\.com$/.test(f) || /American Express Travel/i.test(text)) { const a = c9ParseAmex(text); if (a) return Object.assign({ stays: [], modified: /modif/i.test(String(subject || '')) }, a); }
  if (/delta\.com$/.test(f) || /Trip Details/i.test(String(subject || ''))) { const d = c9ParseDelta(text, subject, sentIso); if (d) return Object.assign({ stays: [] }, d); }
  return null;
}
// ===== end c9-travel-lib =====
