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
  SCL: ['Santiago Intl', 'Santiago', 'America/Santiago'], PUQ: ['Punta Arenas', 'Punta Arenas', 'America/Punta_Arenas'],
  GRU: ['Sao Paulo Guarulhos', 'Sao Paulo', 'America/Sao_Paulo'], EZE: ['Ezeiza Intl', 'Buenos Aires', 'America/Argentina/Buenos_Aires'],
  DXB: ['Dubai Intl', 'Dubai', 'Asia/Dubai'], SIN: ['Singapore Changi', 'Singapore', 'Asia/Singapore'],
  HND: ['Tokyo Haneda', 'Tokyo', 'Asia/Tokyo'], NRT: ['Tokyo Narita', 'Tokyo', 'Asia/Tokyo'], HKG: ['Hong Kong Intl', 'Hong Kong', 'Asia/Hong_Kong']
};
// Senders searched every run (Missive "conversations with this domain").
const C9_DOMAINS = ['delta.com', 'united.com', 'aa.com', 'jetblue.com', 'alaskaair.com', 'airfrance.com', 'airfrance.fr',
  'ba.com', 'britishairways.com', 'latam.com', 'americanexpress.com', 'expedia.com', 'navan.com'];
// A conversation is a candidate only when its subject looks like a booking or a change.
const C9_SUBJECT_RE = /\b(itinerary|confirm(ed|ation)?|e-?ticket|ticket|trip|booking|reservation|receipt|flight|cancel(led|ed|lation)?|schedule change|changed?)\b/i;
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
    .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&#39;/g, "'").replace(/&quot;/g, '"')
    .replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
}
function c9Store() { try { return $getWorkflowStaticData('global'); } catch (e) { return {}; } }
function c9Safe(node) { try { return $(node).all().map(i => i.json || {}); } catch (e) { return []; } }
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
  const leg = flights.find(f => f.arrTz !== C9_TZ) || outbound;
  const back = flights.filter(f => f.s > leg.s && f.arrTz === C9_TZ).pop();
  const first = c9Day(leg.e, C9_TZ);
  const last = back ? c9Day(back.s, C9_TZ) : first;
  return { home: false, city: c9City(leg.arr), tz: leg.arrTz, first, last, oneWay: !back };
}
// Away rows from the sheet (values API: header row first).
function c9AwayRows(values) {
  const rows = Array.isArray(values) ? values : [];
  if (!rows.length) return { rows: [], nextRow: 2 };
  const head = rows[0].map(h => String(h || '').trim());
  const at = k => head.indexOf(k);
  const out = [];
  let lastFilled = 1;
  rows.slice(1).forEach((r, i) => {
    const name = String(r[at('name')] || '').trim();
    if (name) lastFilled = i + 2;
    out.push({ row: i + 2, name, start: String(r[at('start_date')] || '').trim(), end: String(r[at('end_date')] || '').trim() });
  });
  return { rows: out, nextRow: lastFilled + 1 };
}
function c9Covered(rows, first, last) {
  const iso = s => { const m = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(s); return m ? m[3] + '-' + m[1].padStart(2, '0') + '-' + m[2].padStart(2, '0') : s.slice(0, 10); };
  return rows.find(r => r.name && iso(r.start) <= first && iso(r.end) >= last) || null;
}
// ===== end c9-travel-lib =====
