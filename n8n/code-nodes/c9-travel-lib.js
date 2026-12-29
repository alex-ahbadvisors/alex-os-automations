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
    .replace(/&nbsp;/g, ' ').replace(/&rarr;|&#8594;|&#x2192;/gi, '\u2192').replace(/&amp;/g, '&').replace(/&#39;/g, "'").replace(/&quot;/g, '"')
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
// Try the code parsers in order; null means "let the AI read it".
function c9ParseKnown(text, subject, from, sentIso) {
  if (/cancel|schedule change|has changed|changed/i.test(String(subject || ''))) return null;
  const f = String(from || '').toLowerCase();
  if (/americanexpress\.com$/.test(f) || /American Express Travel/i.test(text)) { const a = c9ParseAmex(text); if (a) return a; }
  if (/delta\.com$/.test(f) || /Trip Details/i.test(String(subject || ''))) { const d = c9ParseDelta(text, subject, sentIso); if (d) return d; }
  return null;
}
// ===== end c9-travel-lib =====
