// ===== calendar-rules-engine v2 (2026-12-25) =====
// Shared by [C1] Calendar Rule Check, [C2] Calendar Buffers and [R2c] Slot Engine.
// Source of truth: n8n/code-nodes/calendar-rules-engine.js in alex-os-automations.
// scripts/build-calendar-workflows.py pastes this file into each Code node; edit
// here and rebuild, never in the n8n UI (the test checks the copies match).
// Pure JavaScript: no n8n globals, no Luxon. Time-zone math uses Intl only.
// The rules themselves live in the n8n Data Table "Calendar Rules".

const CR_TZ = 'America/New_York';
const CR_DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const CR_BUFFER_OWNER = 'c2-calendar-buffers';
const CR_YIELD_PRIORITY = 6;      // priority 6 or higher = a block that gives way
const CR_DEFAULT_PRIORITY = 4;    // unclassified meetings
// 2026-12-30: Alex's own holds (the settings sheet's hold_title_prefixes, or an
// agent-made block) get no buffers, even with Kendra invited. C7 uses the same list.
const CR_HOLD_PREFIXES = (typeof csList === 'function')
  ? csList('hold_title_prefixes', null, 'A:,Content:,W: Work Block,Work Block,ALEX TIME,Buffer:')
  : ['a:', 'content:', 'w: work block', 'work block', 'alex time', 'buffer:'];
const CR_MIN_BUFFER_MIN = (typeof csNum === 'function') ? csNum('min_buffer_min', null, 5, 0, 240) : 5;      // a trimmed buffer shorter than this is skipped
// v2 (2026-12-25): every address Alex is invited under counts as Alex, never
// as a guest (alexander.brownstein@mastercard.com: the MCM client invites).
const CR_ALEX_EMAILS = ['alex@ahbadvisors.com', 'ahbrownstein@gmail.com', 'abrownstein@3cventures.com',
  'alexander.brownstein@mastercard.com'];
const CR_SELF_EMAILS = CR_ALEX_EMAILS;
const CR_AHB_DOMAIN = 'ahbadvisors.com';
// Special rows in the Calendar Rules table. They are found by rule_id, never by title:
//   DEFAULT  the type of a real meeting nothing else matched (0 before / 10 after)
//   FLIGHT   flights, found by crFlightInfo; buffer_after_min = after landing
//   TRAVEL   not a type: its minutes are added on top of the type's buffer when
//            the event's location is a street address or venue (crIsInPerson)
//   CONFERENCE  also given to a meeting inside an active Conferences window
const CR_DEFAULT_ID = 'DEFAULT', CR_FLIGHT_ID = 'FLIGHT', CR_TRAVEL_ID = 'TRAVEL', CR_CONFERENCE_ID = 'CONFERENCE';
const CR_SPECIAL_IDS = [CR_DEFAULT_ID, CR_FLIGHT_ID, CR_TRAVEL_ID, CR_CONFERENCE_ID];
// Deliberate choice (review, 2026-12-25): buffers, title/color types and travel
// need a real meeting (someone besides Alex invited). A solo "Lunch" or "Dentist @
// 123 Main St" gets none. FLIGHT is the exception. Set false if Alex later wants
// travel for his own appointments.
const CR_BUFFERS_NEED_GUEST = true;
// Required columns and rows of the Calendar Rules table (table check). A missing
// row is replaced by its seed values below and Kendra is told once a day.
const CR_REQUIRED_COLUMNS = ['color_ids', 'travel_included'];
const CR_SEED_DEFAULTS = {
  STEERCO: { rule_id: 'STEERCO', meeting_type: 'Steerco', title_keywords: 'steerco, steering committee, steer co',
    buffer_before_min: '30', buffer_after_min: '60', strict_buffers: 'true', day_group: 'client', important: 'true',
    min_gap_important_min: '60', creates_buffers: 'true', priority: '3', active: 'true' },
  FLIGHT: { rule_id: 'FLIGHT', meeting_type: 'Flight', buffer_after_min: '60', strict_buffers: 'false',
    creates_buffers: 'true', priority: '2', active: 'true', travel_included: 'true' },
  TRAVEL: { rule_id: 'TRAVEL', meeting_type: 'Travel (in person)', buffer_before_min: '30', buffer_after_min: '30',
    strict_buffers: 'false', creates_buffers: 'true', priority: '4', active: 'true' },
  DEFAULT: { rule_id: 'DEFAULT', meeting_type: 'Meeting (no type)', buffer_before_min: '0', buffer_after_min: '10',
    strict_buffers: 'false', creates_buffers: 'true', priority: '4', active: 'true' }
};
// Flight minutes (Alex, 2026-12-25). Travel to the departure airport, then time
// at the airport (domestic or international, by the arrival airport).
const CR_AIRPORT_TRAVEL = (typeof csNumMap === 'function') ? csNumMap('airport_travel_min', { JFK: 75, EWR: 75, LGA: 30 }) : { JFK: 75, EWR: 75, LGA: 30 };
const CR_AIRPORT_TRAVEL_OTHER = (typeof csNum === 'function') ? csNum('airport_travel_other_min', null, 45, 0, 600) : 45;
const CR_AIRPORT_TRAVEL_UNKNOWN = (typeof csNum === 'function') ? csNum('airport_travel_unknown_min', null, 75, 0, 600) : 75;
const CR_AT_AIRPORT = (typeof csNum === 'function')
  ? { domestic: csNum('at_airport_domestic_min', null, 90, 0, 600), international: csNum('at_airport_international_min', null, 150, 0, 600) }
  : { domestic: 90, international: 150 };
// US airports (top ~60 plus every NYC-area field). An arrival code not on this
// list is international; an arrival that cannot be read at all counts as domestic.
const CR_US_AIRPORTS = ('ATL DFW DEN ORD LAX JFK CLT LAS MCO MIA PHX SEA SFO EWR IAH BOS FLL MSP LGA DTW ' +
  'PHL SLC BWI DCA SAN IAD TPA BNA AUS MDW HNL DAL PDX STL RDU HOU SMF MSY SJC SNA MCI OAK SAT RSW ' +
  'CLE IND PIT CVG CMH PBI JAX OGG BDL ANC BUR ONT ABQ OMA MKE RIC CHS SAV BUF ALB SYR PVD MEM BOI ' +
  'TUS ELP OKC SDF PSP SRQ MYR PWM BTV ACK MVY EGE ASE KOA LIH HPN ISP SWF TEB FRG').split(' ');
// Airport or city names that may stand in for a code ("Flight to San Antonio",
// location "Kennedy Intl JFK"). Only used when no code is found.
const CR_AIRPORT_NAMES = [
  ['kennedy', 'JFK'], ['laguardia', 'LGA'], ['la guardia', 'LGA'], ['newark', 'EWR'], ['new york', 'JFK'],
  ['las vegas', 'LAS'], ['vegas', 'LAS'], ['los angeles', 'LAX'], ['san francisco', 'SFO'], ['chicago', 'ORD'],
  ['boston', 'BOS'], ['miami', 'MIA'], ['fort lauderdale', 'FLL'], ['orlando', 'MCO'], ['atlanta', 'ATL'],
  ['dallas', 'DFW'], ['houston', 'IAH'], ['austin', 'AUS'], ['san antonio', 'SAT'], ['denver', 'DEN'],
  ['seattle', 'SEA'], ['washington', 'DCA'], ['philadelphia', 'PHL'], ['phoenix', 'PHX'], ['san diego', 'SAN'],
  ['nashville', 'BNA'], ['charlotte', 'CLT'], ['detroit', 'DTW'], ['minneapolis', 'MSP'], ['tampa', 'TPA'],
  ['new orleans', 'MSY'], ['salt lake', 'SLC'], ['portland', 'PDX'], ['baltimore', 'BWI'], ['honolulu', 'HNL'],
  ['palm beach', 'PBI'], ['nantucket', 'ACK'], ["martha's vineyard", 'MVY'], ['westchester', 'HPN'],
  ['white plains', 'HPN'], ['aspen', 'ASE'], ['palm springs', 'PSP']
];

const crFmtParts = new Intl.DateTimeFormat('en-US', {
  timeZone: CR_TZ, year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', weekday: 'short', hourCycle: 'h23'
});

function crParts(ms) {
  const out = {};
  for (const p of crFmtParts.formatToParts(new Date(ms))) out[p.type] = p.value;
  const h = parseInt(out.hour, 10) % 24;
  const wdName = out.weekday;
  return {
    y: parseInt(out.year, 10), mo: parseInt(out.month, 10), d: parseInt(out.day, 10),
    h, mi: parseInt(out.minute, 10), wdName, wd: CR_DAY_NAMES.indexOf(wdName) + 1
  };
}

function crPad(n) { return String(n).padStart(2, '0'); }
function crDayKey(ms) { const p = crParts(ms); return p.y + '-' + crPad(p.mo) + '-' + crPad(p.d); }
function crMinOfDay(ms) { const p = crParts(ms); return p.h * 60 + p.mi; }

// ET wall-clock time -> epoch ms (DST-correct; a few passes settle the offset).
function crWallToMs(y, mo, d, h, mi) {
  const asUtc = Date.UTC(y, mo - 1, d, h, mi || 0);
  let guess = asUtc;
  for (let i = 0; i < 3; i++) {
    const p = crParts(guess);
    const shown = Date.UTC(p.y, p.mo - 1, p.d, p.h, p.mi);
    const next = guess + (asUtc - shown);
    if (next === guess) break;
    guess = next;
  }
  return guess;
}
function crMinToMs(dayMs, minOfDay) {
  const p = crParts(dayMs);
  return crWallToMs(p.y, p.mo, p.d, Math.floor(minOfDay / 60), minOfDay % 60);
}

function crFmtTime(ms) {
  const p = crParts(ms);
  const h12 = p.h % 12 === 0 ? 12 : p.h % 12;
  return h12 + ':' + crPad(p.mi) + ' ' + (p.h < 12 ? 'AM' : 'PM');
}
function crFmtDay(ms) { const p = crParts(ms); return p.wdName + ' ' + p.mo + '/' + p.d; }

function crParseHHMM(s) {
  const m = /^\s*(\d{1,2}):(\d{2})\s*$/.exec(String(s == null ? '' : s));
  if (!m) return null;
  const h = parseInt(m[1], 10), mi = parseInt(m[2], 10);
  if (h > 23 || mi > 59) return null;
  return h * 60 + mi;
}
function crSplitList(s) {
  return String(s == null ? '' : s).split(/[,;|]/).map(x => x.trim().toLowerCase()).filter(Boolean);
}
function crBool(v) {
  if (v === true || v === 1) return true;
  return ['true', 'yes', 'y', '1'].includes(String(v == null ? '' : v).trim().toLowerCase());
}
function crNum(v, dflt) {
  if (v === null || v === undefined || String(v).trim() === '') return dflt;
  const n = Number(v);
  return isFinite(n) ? n : dflt;
}
function crDayList(s) {
  const out = [];
  for (const x of crSplitList(s)) {
    const name = x.slice(0, 3);
    const idx = CR_DAY_NAMES.findIndex(d => d.toLowerCase() === name);
    if (idx >= 0 && !out.includes(CR_DAY_NAMES[idx])) out.push(CR_DAY_NAMES[idx]);
  }
  return out;
}

// Data Table rows -> active, normalized rules. Location-specific rows first, so
// "Coffee at Gotham" beats plain "Coffee"; then priority (lower wins), then id.
// v2: a row also counts when it has only colors (color_ids) or is one of the
// special rows (DEFAULT, FLIGHT, TRAVEL), which match by rule_id, not by title.
// Table check (v2): rules.tableProblems lists what Kendra should fix; missing
// required rows are filled from CR_SEED_DEFAULTS. An empty or unreadable table
// still gives no rules (callers stop, as in v1).
function crNormalizeRules(rows) {
  const rules = [];
  const problems = [];
  const real = (rows || []).filter(r => r && !r.error && String(r.rule_id || '').trim());
  if (real.length) {
    const cols = new Set();
    for (const r of real) for (const k of Object.keys(r)) cols.add(k);
    const missingCols = CR_REQUIRED_COLUMNS.filter(c => !cols.has(c));
    if (missingCols.length) problems.push('Calendar Rules is missing the column(s) ' + missingCols.join(', ') + '.');
    const ids = new Set(real.map(r => String(r.rule_id).trim().toUpperCase()));
    rows = (rows || []).slice();
    for (const id of Object.keys(CR_SEED_DEFAULTS)) {
      if (ids.has(id)) continue;
      problems.push('Calendar Rules has no ' + id + ' row; the built-in values are used until it is added.');
      rows.push(CR_SEED_DEFAULTS[id]);
    }
  }
  for (const r of (rows || [])) {
    if (!r || !crBool(r.active)) continue;
    const keywords = crSplitList(r.title_keywords);
    const colorTokens = crSplitList(r.color_ids);
    const colorIds = colorTokens.filter(c => /^(?:[1-9]|1[01])$/.test(c));
    const badColors = colorTokens.filter(c => colorIds.indexOf(c) < 0);
    const rid = String(r.rule_id || '').trim();
    if (badColors.length) problems.push('Calendar Rules row ' + (rid || '?') + ': color_ids "' + badColors.join(', ') +
      '" is not a Google color number (1 to 11, no leading zero); it is ignored.');
    const special = CR_SPECIAL_IDS.includes(rid.toUpperCase());
    if (!keywords.length && !colorIds.length && !special) continue;
    rules.push({
      id: rid || keywords[0] || ('COLOR-' + colorIds.join('-')),
      type: String(r.meeting_type || '').trim() || rid || keywords[0] || 'Meeting',
      keywords,
      colorIds,
      travelIncluded: crBool(r.travel_included),
      locationKeywords: crSplitList(r.location_keywords),
      before: Math.max(0, crNum(r.buffer_before_min, 0)),
      after: Math.max(0, crNum(r.buffer_after_min, 0)),
      strict: crBool(r.strict_buffers),
      minDuration: crNum(r.min_duration_min, 0),
      preferredDays: crDayList(r.preferred_days),
      allowedDays: crDayList(r.allowed_days),
      earliest: crParseHHMM(r.earliest_start),
      latest: crParseHHMM(r.latest_start),
      preferredStart: crParseHHMM(r.preferred_start),
      dayGroup: String(r.day_group || '').trim().toLowerCase(),
      important: crBool(r.important),
      minGapImportant: crNum(r.min_gap_important_min, 0),
      notSameDayAs: crSplitList(r.not_same_day_as),
      createsBuffers: crBool(r.creates_buffers),
      priority: crNum(r.priority, CR_DEFAULT_PRIORITY),
      exceptions: String(r.exceptions || '').trim()
    });
  }
  rules.sort((a, b) =>
    (b.locationKeywords.length > 0) - (a.locationKeywords.length > 0) ||
    a.priority - b.priority || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  rules.tableProblems = problems;
  return rules;
}

// Kendra's table-check DM, at most once per ET day (store: workflow static data).
function crTableDm(rules, store, now, who) {
  const probs = ((rules && rules.tableProblems) || []).concat((rules && rules.conferenceProblems) || [],
    (rules && rules.awayProblems) || []);
  if (!probs.length || !store) return '';
  const day = crDayKey(now);
  if (store.crTableDay === day) return '';
  store.crTableDay = day;
  return ':warning: *' + who + '*: the rules tables need a fix (shown once a day):\n' +
    probs.map(p => '• ' + p).join('\n');
}

function crEscape(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }
// Whole-word match, optional plural "s": "readout" matches "Readouts (Alex | Todd)",
// "bd" does not match "bdx".
function crKeywordMatch(text, kw) {
  const re = new RegExp('(^|[^a-z0-9])' + crEscape(kw) + 's?(?=$|[^a-z0-9])', 'i');
  return re.test(String(text || ''));
}

function crRuleByType(rules, type) {
  const t = String(type || '').trim().toLowerCase();
  if (!t) return null;
  return rules.find(r => r.type.toLowerCase() === t || r.id.toLowerCase() === t) || null;
}

function crPriv(ev) { return (ev && ev.extendedProperties && ev.extendedProperties.private) || {}; }

function crSpecial(rules, id) { return (rules || []).find(r => r.id.toUpperCase() === id) || null; }

// People on the invite other than Alex (rooms and other resources do not count).
function crGuests(ev) {
  return ((ev && ev.attendees) || []).filter(a => a && !a.resource && a.self !== true &&
    !CR_ALEX_EMAILS.includes(String(a.email || '').toLowerCase()));
}
function crIsOutside(a) {
  const e = String((a && a.email) || '').toLowerCase();
  return !!e && !e.endsWith('@' + CR_AHB_DOMAIN);
}
// Google event types that are never meetings (Out of office, Focus time, ...).
function crIsSpecialEventType(ev) {
  return ['outOfOffice', 'focusTime', 'workingLocation', 'birthday'].includes(String((ev && ev.eventType) || ''));
}
// A real meeting: someone besides Alex is invited and it is a normal event.
// (Timed, busy and not declined by Alex are checked by crIsLive.)
function crIsRealMeeting(ev) {
  return !!ev && !crIsSpecialEventType(ev) && crGuests(ev).length > 0;
}

// ---- In person? (v2) -------------------------------------------------------
// Conservative: true only for a street address or a named kind of venue, and
// never when the location also looks like a video link, phone number or URL.
const CR_VIRTUAL_RE = /(https?:\/\/|www\.|zoom|meet\.google|google meet|hangouts?\b|\bteams\b|webex|gotomeeting|go to meeting|bluejeans|whereby|skype|facetime|\bslack\b|huddle|discord|riverside|streamyard|\bphone\b|\bcall\b|\bdial|\btel:|\bvirtual\b|\bonline\b|\bremote\b|\bvideo\b|\btbd\b|\btba\b)/i;
const CR_URLISH_RE = /\b[a-z0-9-]+\.(?:com|io|net|org|us|co|ai|app|me|ly)(?:\/|\b)/i;
const CR_STREET_SUFFIX = '(?:st|street|ave|avenue|av|blvd|boulevard|rd|road|dr|drive|ln|lane|pl|place|way|sq|square|ct|court|pkwy|parkway|hwy|highway|plaza|ter|terrace|row|broadway|bowery|yards|cent(?:er|re)|circle|wharf|pier|loop)';
const CR_STREET_RE = new RegExp('\\b\\d{1,6}[a-z]?\\s+(?:(?:[nsew]|north|south|east|west)\\.?\\s+)?(?:[a-z0-9\'.&-]+\\s+){0,4}' + CR_STREET_SUFFIX + '\\b', 'i');
const CR_ORDINAL_STREET_RE = /\b\d{1,3}(?:st|nd|rd|th)\s+(?:st|street|ave|avenue)\b/i;
// "Park Ave & 59th", "5th Ave and 42nd St"
const CR_CORNER_RE = /\b(?:ave|avenue|st|street|blvd|broadway)\b\.?\s*(?:&|and|@)\s*(?:\d{1,3}(?:st|nd|rd|th)|[a-z]+\s+(?:ave|avenue|st|street))\b/i;
// Non-US forms with the street word first: "Av. Apoquindo 4700", "Calle de Alcalá 42", "Rue de Rivoli 10"
const CR_STREET_FIRST_RE = /(?:^|[\s,])(?:av|avda|avenida|calle|carrer|rua|rue|via|viale|piazza|plaza|paseo|boulevard|bd|quai|allée|allee)\.?\s+(?:(?:de|del|de la|de los|du|des|di|da|do)\s+)?[A-Za-zÀ-ÿ'.-]+(?:\s+[A-Za-zÀ-ÿ'.-]+){0,3}\s+\d{1,5}\b/i;
const CR_GERMAN_STREET_RE = /\b[A-Za-zÀ-ÿ-]+(?:straße|strasse|str\.|gasse|platz|weg)\s*\d{1,5}\b/i;
const CR_ZIP_RE = /\b[A-Z]{2}\s+\d{5}(?:-\d{4})?\b/;
const CR_UK_POSTCODE_RE = /\b[A-Z]{1,2}\d[A-Z\d]?\s+\d[A-Z]{2}\b/;
const CR_VENUE_RE = /\b(?:restaurant|hotel|caf[eé]|coffee shop|bistro|brasserie|trattoria|tavern|bar|pub|club|clubhouse|resort|casino|convention cent(?:er|re)|expo|venue|hq|headquarters|studio|gym|clinic|hospital|museum|theat(?:er|re)|gallery|arena|stadium)\b/i;
// Named places Alex goes to (Grand Central, Hudson Yards, the Las Vegas hotels).
const CR_NAMED_VENUE_RE = /\b(?:grand central|hudson yards|world trade cent(?:er|re)|rockefeller cent(?:er|re)|lvcc|las vegas convention cent(?:er|re)|aria|wynn|encore|venetian|palazzo|bellagio|cosmopolitan|fontainebleau|resorts world|caesars palace|mandalay bay|mgm grand)\b/i;
function crIsVirtual(location) {
  const loc = String(location == null ? '' : location);
  if (CR_VIRTUAL_RE.test(loc) || CR_URLISH_RE.test(loc)) return true;
  const digitRuns = loc.match(/[+(]?\d[\d\s().-]{6,}\d/g) || [];
  return digitRuns.some(r => r.replace(/\D/g, '').length >= 10);   // a phone number
}
function crIsInPerson(location) {
  const loc = String(location == null ? '' : location).trim();
  if (!loc || crIsVirtual(loc)) return false;
  return CR_STREET_RE.test(loc) || CR_ORDINAL_STREET_RE.test(loc) || CR_CORNER_RE.test(loc) ||
    CR_STREET_FIRST_RE.test(loc) || CR_GERMAN_STREET_RE.test(loc) || CR_ZIP_RE.test(loc) ||
    CR_UK_POSTCODE_RE.test(loc) || CR_VENUE_RE.test(loc) || CR_NAMED_VENUE_RE.test(loc);
}

// ---- Flights (v2) ----------------------------------------------------------
// Recognizes Vimcal titles ("✈️ Flight DL 607 | JFK to LAS", "✈️ Flight | JFK to
// SCL | LA0533") and Gmail-style titles ("Flight to San Antonio (DL 1166)", with
// the departure airport in the location, e.g. "Kennedy Intl JFK"). A flight needs
// a flight number, a ✈ or a "Flight to / Flight: / Flight |" lead, AND a known
// airport or city; a planning word (review, plan, risk, prep, call) vetoes it.
const CR_NON_US_AIRPORTS = ('SCL PUQ LHR LGW STN LCY CDG ORY AMS FRA MUC ZRH GVA MAD BCN LIS FCO MXP DUB ' +
  'CPH ARN OSL HEL BRU VIE IST DXB DOH AUH TLV CAI JNB CPT NBO HKG NRT HND ICN PEK PVG SIN BKK SYD MEL ' +
  'AKL DEL BOM YYZ YUL YVR YYC MEX CUN SJD GRU GIG EZE LIM BOG MDE UIO PTY SJO LIR NAS MBJ PUJ SXM ' +
  'AUA BGI KIN GCM BDA HAV EDI MAN ATH BER NCE').split(' ');
const CR_INTL_CITIES = [['santiago', 'SCL'], ['punta arenas', 'PUQ'], ['london', 'LHR'], ['paris', 'CDG'],
  ['amsterdam', 'AMS'], ['frankfurt', 'FRA'], ['munich', 'MUC'], ['zurich', 'ZRH'], ['geneva', 'GVA'],
  ['madrid', 'MAD'], ['barcelona', 'BCN'], ['lisbon', 'LIS'], ['rome', 'FCO'], ['milan', 'MXP'], ['dublin', 'DUB'],
  ['copenhagen', 'CPH'], ['stockholm', 'ARN'], ['brussels', 'BRU'], ['vienna', 'VIE'], ['istanbul', 'IST'],
  ['dubai', 'DXB'], ['tel aviv', 'TLV'], ['hong kong', 'HKG'], ['tokyo', 'NRT'], ['seoul', 'ICN'],
  ['singapore', 'SIN'], ['sydney', 'SYD'], ['toronto', 'YYZ'], ['montreal', 'YUL'], ['vancouver', 'YVR'],
  ['mexico city', 'MEX'], ['cancun', 'CUN'], ['cabo', 'SJD'], ['sao paulo', 'GRU'], ['são paulo', 'GRU'],
  ['buenos aires', 'EZE'], ['lima', 'LIM'], ['bogota', 'BOG'], ['edinburgh', 'EDI'], ['athens', 'ATH'],
  ['berlin', 'BER'], ['nice', 'NCE'], ['cannes', 'NCE'],
  ['abu dhabi', 'AUH'], ['doha', 'DOH'], ['qatar', 'DOH']];
const CR_US_EXTRA = ('NYC WAS CHI SJU BQN PSE STT STX GUM SPN PPG HPN ISP SWF FRG TEB MMU ' +
  'DSM LIT TUL ICT GSP GSO CAE BHM HSV JAN LEX TYS CHA XNA SGF FAT RNO GEG SBA MRY LGB PSC BIL BZN JAC MSN GRR FNT ' +
  'ROC ORF PHF ILM AVL MHT ECP PNS VPS TLH DAB MLB GNV HHH').split(' ');
const CR_US_SET = CR_US_AIRPORTS.concat(CR_US_EXTRA);
const CR_ALL_AIRPORTS = CR_US_SET.concat(CR_NON_US_AIRPORTS);
const CR_CITY_MAP = CR_AIRPORT_NAMES.concat([['la', 'LAX'], ['l.a.', 'LAX'], ['dc', 'DCA'], ['nyc', 'JFK'],
  ['san juan', 'SJU'], ['st. thomas', 'STT'], ['st thomas', 'STT']]).concat(CR_INTL_CITIES);
const CR_AIRLINE_NAMES = 'united|delta|american|jetblue|jet blue|alaska|southwest|spirit|frontier|hawaiian|sun country|' +
  'latam|lan|british airways|virgin atlantic|air france|klm|lufthansa|iberia|emirates|qatar|aer lingus|swiss|' +
  'air canada|aeromexico|avianca|copa|tap|turkish|etihad|cathay|singapore airlines|ana|jal|qantas';
// Airline codes (IATA), so "Lunch at 3" or "Q1 2027" never read as a flight number.
const CR_AIRLINE_CODES = 'DL|UA|AA|B6|AS|WN|NK|F9|HA|SY|G4|MX|XP|LA|BA|VS|AF|KL|LH|IB|EK|QR|EI|LX|AC|AM|AV|CM|TP|TK|EY|CX|SQ|NH|JL|QF|LY|AZ|SK|AY|OS|SN|JJ|AR|UX|VY|FR|U2|WS';
const CR_FLIGHT_NUM_RE = new RegExp('\\b(?:(?:' + CR_AIRLINE_CODES + ')\\s?\\d{1,4}|(?:' + CR_AIRLINE_NAMES + ')\\s+\\d{1,4})\\b', 'i');
const CR_ROUTE_RE = /\b([a-z]{3})\s*(?:to|-|–|—|→|>|\/)\s*([a-z]{3})\b/i;
const CR_FLIGHT_LEAD_RE = /\bflight\s*(?:to\b|:|\|)/i;
const CR_TO_PLACE_RE = /\bflight\s+to\s+([^()|,\[\]]+)/i;
const CR_FLIGHT_VETO_RE = /\b(?:review|plan|planning|risk|prep|call)\b/i;
function crCityIn(text) {
  const low = ' ' + String(text || '').toLowerCase().replace(/[^a-zà-ÿ.' ]+/g, ' ') + ' ';
  let best = '', bestLen = 0;
  for (const [name, code] of CR_CITY_MAP) {
    if (low.includes(' ' + name + ' ') && name.length > bestLen) { best = code; bestLen = name.length; }
  }
  return best;
}
function crAirportCode(text) {
  const t = String(text || '');
  const upper = (t.match(/\b[A-Z]{3}\b/g) || []).filter(c => CR_ALL_AIRPORTS.includes(c));
  if (upper.length) return upper[upper.length - 1];
  return crCityIn(t);   // lower-case codes are not read: "the" would be Athens
}
function crIsUS(code) { return CR_US_SET.includes(code); }
function crFlightInfo(ev) {
  if (!ev) return null;
  const title = String(ev.summary || ''), loc = String(ev.location || '');
  if (CR_FLIGHT_VETO_RE.test(title)) return null;
  const lead = /✈/.test(title) || CR_FLIGHT_LEAD_RE.test(title) || CR_FLIGHT_NUM_RE.test(title);
  if (!lead) return null;
  let route = CR_ROUTE_RE.exec(title);
  if (route && !(CR_ALL_AIRPORTS.includes(route[1].toUpperCase()) && CR_ALL_AIRPORTS.includes(route[2].toUpperCase()))) route = null;
  const toPlace = CR_TO_PLACE_RE.exec(title);
  const known = route || crAirportCode(title) || crAirportCode(loc);
  // An airport we don't know: a ✈ or a flight number still makes it a flight, planned
  // the long way (75 min to the airport, international time there) and flagged.
  const strong = /✈/.test(title) || CR_FLIGHT_NUM_RE.test(title);
  if (!known && !strong) return null;
  if (!known) return { dep: '', arr: '', scope: 'international', toAirport: CR_AIRPORT_TRAVEL_UNKNOWN,
    atAirport: CR_AT_AIRPORT.international, flags: ['airport not recognized, so the longest buffers are used ' +
    '(' + CR_AIRPORT_TRAVEL_UNKNOWN + ' min to the airport, ' + CR_AT_AIRPORT.international + ' min there); add it to the airport list'] };
  let dep = route ? route[1].toUpperCase() : crAirportCode(loc);
  let arr = route ? route[2].toUpperCase() : (toPlace ? crAirportCode(toPlace[1]) : '');
  const flags = [];
  if (dep && arr && dep === arr) { flags.push('departure and arrival read as the same airport (' + dep + ')'); dep = ''; }
  let toAirport;
  if (!dep) { toAirport = CR_AIRPORT_TRAVEL_UNKNOWN; flags.push('departure airport not found, so ' + toAirport + ' min to the airport is assumed'); }
  else toAirport = CR_AIRPORT_TRAVEL[dep] || CR_AIRPORT_TRAVEL_OTHER;
  let scope;
  if ((dep && !crIsUS(dep)) || (arr && !crIsUS(arr))) scope = 'international';
  else if (!arr) { scope = 'domestic'; flags.push('arrival airport not found, so a domestic flight is assumed'); }
  else scope = 'domestic';
  return { dep, arr, scope, toAirport, atAirport: CR_AT_AIRPORT[scope], flags };
}

// ---- Conferences (v2) ------------------------------------------------------
// Rows of the n8n Data Table "Conferences" (name, city, venues, start_date,
// end_date, timezone, active). timezone is an IANA name (America/Chicago); the
// dates are days in that zone. A row that cannot be read is listed in
// rules.conferenceProblems.
function crNormalizeConferences(rows, problems) {
  const out = [];
  const isDay = s => /^\d{4}-\d{2}-\d{2}$/.test(s);
  for (const r of (rows || [])) {
    if (!r || r.error || !crBool(r.active)) continue;
    const start = String(r.start_date || '').trim().slice(0, 10), end = String(r.end_date || '').trim().slice(0, 10);
    const name = String(r.name || '').trim();
    if (!isDay(start) || !isDay(end) || end < start || (!String(r.city || '').trim() && !String(r.venues || '').trim())) {
      if (problems) problems.push('Conferences row "' + (name || '?') + '" could not be read (dates must be YYYY-MM-DD, ' +
        'end on or after start, and it needs a city or venues); it is ignored.');
      continue;
    }
    let timezone = String(r.timezone || '').trim();
    if (timezone) {
      try { new Intl.DateTimeFormat('en-CA', { timeZone: timezone }); } catch (e) {
        if (problems) problems.push('Conferences row "' + name + '" has timezone "' + timezone + '", which is not a ' +
          'time zone name (use one like America/Chicago); the event\'s own time zone is used instead.');
        timezone = '';
      }
    }
    out.push({ name, city: String(r.city || '').trim().toLowerCase(), venues: crSplitList(r.venues), start, end, timezone });
  }
  return out;
}
// Attach the Conferences rows to the normalized rules, so every caller of
// crClassify sees them without a new argument.
function crWithConferences(rules, rows) {
  rules.conferenceProblems = [];
  rules.conferences = crNormalizeConferences(rows, rules.conferenceProblems);
  return rules;
}
// ---- Away days (2026-12-29) ------------------------------------------------
// Rows of the n8n Data Table "Away" (the sheet's Away tab): name, start_date,
// end_date, kind (off | working), timezone, work_start, work_end, hours_in
// (local | ET), active. Dates are days on Alex's calendar (ET), both included.
//   off      Alex isn't working: C6 offers nothing, C1 flags meetings booked then.
//   working  Alex works from timezone: C6 reads his hours there, C7 shows times
//            there, C1 reads start windows there. Types and buffers are unchanged.
// work_start/work_end are optional (blank = the usual day_start/day_end, read in
// the away zone); hours_in says which clock they are written in (default local).
// A conference day wins over an away row. Unreadable rows go to rules.awayProblems.
function crParseClock(v) {
  const s = String(v == null ? '' : v).trim().toLowerCase().replace(/\./g, '');
  if (!s) return null;
  const m = s.match(/^(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*(am|pm)?$/);
  if (!m) return NaN;
  let h = Number(m[1]); const mi = Number(m[2] || 0);
  if (m[3] === 'pm' && h < 12) h += 12;
  if (m[3] === 'am' && h === 12) h = 0;
  return h <= 24 && mi < 60 && h * 60 + mi <= 1440 ? h * 60 + mi : NaN;
}
function crNormalizeAway(rows, problems) {
  const out = [];
  const isDay = s => /^\d{4}-\d{2}-\d{2}$/.test(s);
  for (const r of (rows || [])) {
    if (!r || r.error || !crBool(r.active)) continue;
    const name = String(r.name || '').trim() || '?';
    const start = String(r.start_date || '').trim().slice(0, 10), end = String(r.end_date || '').trim().slice(0, 10);
    const kind = String(r.kind || '').trim().toLowerCase();
    const bad = why => { if (problems) problems.push('Away row "' + name + '" ' + why + '; it is ignored.'); };
    if (!isDay(start) || !isDay(end) || end < start) { bad('has dates that are not YYYY-MM-DD with the end on or after the start'); continue; }
    if (kind !== 'off' && kind !== 'working') { bad('has kind "' + String(r.kind || '') + '" (use off or working)'); continue; }
    const row = { name, start, end, kind, timezone: '', workStart: null, workEnd: null, hoursIn: 'local' };
    // An off row may name where Alex is (display only, e.g. a travel day abroad).
    if (kind === 'off' && String(r.timezone || '').trim()) {
      const tz = String(r.timezone || '').trim();
      try { new Intl.DateTimeFormat('en-US', { timeZone: tz }); row.timezone = tz; } catch (e) {
        bad('has timezone "' + tz + '", which is not a time zone name (use one like Europe/Paris)'); continue;
      }
    }
    if (kind === 'working') {
      const tz = String(r.timezone || '').trim();
      try { if (!tz) throw new Error('blank'); new Intl.DateTimeFormat('en-US', { timeZone: tz }); } catch (e) {
        bad('needs a time zone name like Europe/Paris (it has "' + tz + '")'); continue;
      }
      row.timezone = tz;
      const hi = String(r.hours_in || '').trim().toLowerCase();
      if (hi && hi !== 'local' && hi !== 'et') { bad('has hours_in "' + r.hours_in + '" (use local or ET)'); continue; }
      row.hoursIn = hi === 'et' ? 'ET' : 'local';
      const ws = crParseClock(r.work_start), we = crParseClock(r.work_end);
      if (Number.isNaN(ws) || Number.isNaN(we) || (ws !== null) !== (we !== null) || (ws !== null && we <= ws)) {
        bad('has work hours that cannot be read (fill both, like 9:00 AM and 5:00 PM, or leave both blank)'); continue;
      }
      row.workStart = ws; row.workEnd = we;
    }
    out.push(row);
  }
  return out;
}
function crWithAway(rules, rows) {
  rules.awayProblems = [];
  rules.away = crNormalizeAway(rows, rules.awayProblems);
  return rules;
}
// The away row for an ET day key, or null. When rows overlap, off wins, then the first.
function crAwayForDay(rules, dayKey) {
  const rows = ((rules && rules.away) || []).filter(a => dayKey >= a.start && dayKey <= a.end);
  return rows.find(a => a.kind === 'off') || rows[0] || null;
}
// Minutes after local midnight, and the weekday, of ms in a time zone.
function crLocalClock(ms, tz) {
  const o = {};
  for (const q of new Intl.DateTimeFormat('en-US', { timeZone: tz, weekday: 'short', hour: '2-digit', minute: '2-digit',
    hourCycle: 'h23' }).formatToParts(new Date(ms))) o[q.type] = q.value;
  return { min: (parseInt(o.hour, 10) % 24) * 60 + parseInt(o.minute, 10), wd: o.weekday };
}
function crFmtTimeIn(ms, tz) {
  return new Intl.DateTimeFormat('en-US', { timeZone: tz, hour: 'numeric', minute: '2-digit', hour12: true }).format(new Date(ms));
}
function crZoneCity(tz) { return String(tz || '').split('/').pop().replace(/_/g, ' '); }
// 2026-12-29: where Alex is at ms, for display. A conference day (Conferences row
// with a time zone, judged on that zone's calendar) wins; then an Away row that
// names a time zone (working, or off with one filled in); else '' (Eastern).
function crWhereTz(rules, ms) {
  if (!isFinite(ms)) return '';
  const dayIn = tz => { try { return new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(ms)); } catch (e) { return ''; } };
  const c = ((rules && rules.conferences) || []).find(x => x.timezone && dayIn(x.timezone) >= x.start && dayIn(x.timezone) <= x.end);
  if (c) return c.timezone;
  const dk = crDayKey(ms);
  const a = ((rules && rules.away) || []).filter(x => x.timezone && dk >= x.start && dk <= x.end);
  return a.length ? a[0].timezone : '';
}
// "Fri 6/11 6:55 AM" on Alex's clock; tz '' means Eastern.
function crFmtDayIn(ms, tz) {
  if (!tz) return crFmtDay(ms);
  return new Intl.DateTimeFormat('en-US', { timeZone: tz, weekday: 'short', month: 'numeric', day: 'numeric' }).format(new Date(ms)).replace(',', '');
}
// US zones print as ET/CT/MT/PT (as C6 does), others as "<City> time".
function crZoneLabel(ms, tz) {
  const z = (new Intl.DateTimeFormat('en-US', { timeZone: tz, timeZoneName: 'short' }).formatToParts(new Date(ms))
    .find(q => q.type === 'timeZoneName') || {}).value || '';
  if ((tz.startsWith('America/') || tz === 'Pacific/Honolulu') && /^[A-Z]{2,4}$/.test(z)) return z.replace(/^([A-Z])[SD]T$/, '$1T');
  return crZoneCity(tz) + ' time';
}
function crFmtWhen(ms, rules) {
  const tz = crWhereTz(rules, ms);
  return crFmtDayIn(ms, tz) + ' ' + (tz ? crFmtTimeIn(ms, tz) + ' ' + crZoneLabel(ms, tz) : crFmtTime(ms));
}

function crWholeWord(text, phrase) {
  if (!phrase) return false;
  return new RegExp('(^|[^a-z0-9])' + crEscape(String(phrase).toLowerCase()) + '(?=$|[^a-z0-9])').test(String(text || '').toLowerCase());
}
// The day of an event in the conference's time zone when the row gives one,
// else the event's own time zone (a CES meeting is judged in Vegas time).
function crLocalDay(ev, ms, zone) {
  const tz = zone || (ev && ev.start && ev.start.timeZone) || CR_TZ;
  try {
    const f = new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' });
    return f.format(new Date(ms));
  } catch (e) { return crDayKey(ms); }
}
function crConferenceFor(ev, rules) {
  const confs = (rules && rules.conferences) || [];
  if (!confs.length) return null;
  const t = crEventMs(ev);
  if (!t || !crGuests(ev).some(crIsOutside)) return null;
  const loc = String(ev.location || '');
  if (!loc.trim() || crIsVirtual(loc)) return null;
  return confs.find(c => {
    const day = crLocalDay(ev, t.s, c.timezone);
    return day >= c.start && day <= c.end &&
      (crWholeWord(loc, c.city) || crWholeWord(loc, c.name) || c.venues.some(v => crWholeWord(loc, v)));
  }) || null;
}

// Title words that mean "not the meeting itself": a prep, a dry run, an internal
// pre-meeting. They veto title-keyword types only; a saved type or color wins.
const CR_KEYWORD_VETO_RE = /\b(?:prep|dry[\s-]run|internal|pre-read|rehearsal)\b/i;
const CR_IN_PERSON_TYPES = ['LUNCH', 'COFFEE', 'COFFEE-GOTHAM'];   // "virtual" vetoes these too
// Types that apply to Alex's own (solo) events. Every other type needs a guest.
const CR_SOLO_TYPES = ['BRADFORD', CR_FLIGHT_ID];

// Meeting type, most specific first (v2, Alex 2026-12-25):
//   1. the private property aosMeetingType (an exact rule_id)
//   2. the event's Google color (color_ids)
//   3. a flight (crFlightInfo), when the FLIGHT row is active
//   4. title keywords (location-specific rows first, then priority), unless a
//      qualifier (prep, dry run, internal, pre-read, rehearsal) vetoes them
//   5. inside an active Conferences window -> CONFERENCE
//   6. DEFAULT, for a real meeting nothing else matched
// TRAVEL is never a type. location_keywords match the location field only.
function crClassify(ev, rules) {
  if (!ev) return null;
  rules = rules || [];
  const title = String(ev.summary || '');
  const loc = String(ev.location || '');
  const typed = rules.filter(r => r.id.toUpperCase() !== CR_TRAVEL_ID);
  const locOk = r => !r.locationKeywords.length || r.locationKeywords.some(k => crKeywordMatch(loc, k));
  const saved = String(crPriv(ev).aosMeetingType || '').trim().toLowerCase();
  if (saved) {
    const r = typed.find(x => x.id.toLowerCase() === saved);
    if (r) return r;
  }
  const color = String(ev.colorId == null ? '' : ev.colorId).trim();
  if (color) {
    const r = typed.find(x => x.colorIds.includes(color) && locOk(x));
    if (r) return r;
  }
  const flight = crSpecial(rules, CR_FLIGHT_ID);
  if (flight && crFlightInfo(ev)) return flight;
  const veto = CR_KEYWORD_VETO_RE.test(title);
  const virtual = /\bvirtual\b/i.test(title) || crIsVirtual(loc);
  for (const r of typed) {
    if (veto || !r.keywords.length || !r.keywords.some(k => crKeywordMatch(title, k))) continue;
    if (!locOk(r)) continue;
    if (virtual && CR_IN_PERSON_TYPES.includes(r.id.toUpperCase())) continue;
    return r;
  }
  const conf = crSpecial(rules, CR_CONFERENCE_ID);
  if (conf && crConferenceFor(ev, rules)) return conf;
  const dflt = crSpecial(rules, CR_DEFAULT_ID);
  if (dflt && crIsRealMeeting(ev)) return dflt;
  return null;
}
function crIsBufferEvent(ev) { return crPriv(ev).aosBufferOwner === CR_BUFFER_OWNER; }

// Reclaim's own Decompress/Travel blocks are buffers already, never intruders.
// Exact strings, as in R2c/R2d before this build: a real meeting that merely
// mentions Reclaim (e.g. booked through a Reclaim link) must stay busy.
const CR_RECLAIM_MARKS = ['This AI-powered event was created by Reclaim.ai', 'This event was created by Reclaim'];
function crIsReclaimNoise(ev) {
  const title = String((ev && ev.summary) || '').toLowerCase();
  const bare = title.replace(/[^a-z ]/g, ' ').trim();
  const desc = String((ev && ev.description) || '');
  return title.includes('decompress') || bare === 'travel' ||
    CR_RECLAIM_MARKS.some(m => desc.includes(m)) || String((ev && ev.id) || '').startsWith('reclaim0') ||
    desc.includes(CR_TASK_DETAIL);
}
// Reclaim task blocks ("Only you can see this Task's event details."): placeholders,
// not meetings. C1 and the R2c slot engine both ignore them, so they agree.
const CR_TASK_DETAIL = "Only you can see this Task's event details.";

function crEventMs(ev) {
  if (!ev || !ev.start || !ev.end || !ev.start.dateTime || !ev.end.dateTime) return null;
  const s = new Date(ev.start.dateTime).getTime();
  const e = new Date(ev.end.dateTime).getTime();
  if (!isFinite(s) || !isFinite(e) || e <= s) return null;
  return { s, e };
}

// A real, timed, busy, not-declined event on Alex's calendar.
function crIsLive(ev) {
  if (!ev || ev.status === 'cancelled' || ev.transparency === 'transparent') return false;
  if (!crEventMs(ev)) return false;
  // Alex can be invited under several addresses: declined only when one of
  // them declined and none of them accepted.
  const mine = (ev.attendees || []).filter(a => a && (a.self === true ||
    CR_ALEX_EMAILS.includes(String(a.email || '').toLowerCase())));
  if (mine.some(a => a.responseStatus === 'declined') && !mine.some(a => a.responseStatus === 'accepted')) return false;
  return true;
}

// 2026-12-30: C2's form "Check upcoming meetings" writes to many meetings at once. The
// meeting carries the time of that run (aosBufferBulk); an update within 10 minutes of
// it is C2's own, so C1 and C7 do not treat the meeting as changed.
function crBulkTouched(ev) {
  const b = Date.parse(crPriv(ev || {}).aosBufferBulk || ''), u = Date.parse((ev && ev.updated) || '');
  return isFinite(b) && isFinite(u) && u >= b && u - b < 10 * 60000;
}

// A hold: tagged by an agent, or its title starts with a hold prefix, with or
// without a one-letter lead ("P: ALEX TIME"). A type picked by hand wins.
function crIsHold(ev) {
  const p = crPriv(ev || {});
  if (p.aosMeetingType) return false;
  if (p.aosAgent) return true;
  const t = String((ev && ev.summary) || '').trim().toLowerCase();
  const bare = t.replace(/^[a-z]:\s*/, '');
  return CR_HOLD_PREFIXES.some(x => t.startsWith(x) || bare.startsWith(x));
}

function crYields(rule) { return !!rule && rule.priority >= CR_YIELD_PRIORITY; }

// Events that matter to the rules: live, not ours, not Reclaim's, one copy each.
function crMeetings(events, rules) {
  const seen = {};
  const out = [];
  for (const ev of (events || [])) {
    if (!crIsLive(ev) || crIsBufferEvent(ev) || crIsReclaimNoise(ev)) continue;
    const t = crEventMs(ev);
    const dupKey = String(ev.summary || '') + '|' + t.s + '|' + t.e;
    if (seen[dupKey]) continue;
    seen[dupKey] = true;
    const rule = crClassify(ev, rules);
    out.push({ ev, id: ev.id || dupKey, title: ev.summary || '(no title)', s: t.s, e: t.e,
      rule, priority: rule ? rule.priority : CR_DEFAULT_PRIORITY, day: crDayKey(t.s) });
  }
  out.sort((a, b) => a.s - b.s);
  return out;
}

function crLabel(m) { return (m.rule ? m.rule.type : 'Meeting') + ' "' + m.title + '"'; }

// Check every meeting in `events`. Overlaps (double-bookings) are left to
// [R2d] Detect Conflicting Events so Kendra is not told twice.
// opts.focusId: keep only violations that involve this event.
function crCheck(events, rules, opts) {
  opts = opts || {};
  const ms = crMeetings(events, rules);
  const v = [];
  const add = (code, subj, other, text, fix) => {
    v.push({
      key: [code, subj.rule ? subj.rule.id : '', subj.id, subj.s, other ? other.id : '', other ? other.s : ''].join('|'),
      code, ruleId: subj.rule ? subj.rule.id : '', subjectId: subj.id, subjectTitle: subj.title,
      subjectType: subj.rule ? subj.rule.type : '', subjectStart: subj.s, subjectEnd: subj.e,
      subjectLink: subj.ev.htmlLink || '', otherId: other ? other.id : '', otherTitle: other ? other.title : '',
      day: subj.day, text, fix, exception: subj.rule ? subj.rule.exceptions : '',
      involves: [subj.id].concat(other ? [other.id] : [])
    });
  };
  const overlaps = (a, b) => a.s < b.e && b.s < a.e;

  for (const m of ms) {
    const r = m.rule;
    if (!r || crYields(r)) continue;
    const p = crParts(m.s);

    if (r.allowedDays.length && !r.allowedDays.includes(p.wdName)) {
      const pref = r.preferredDays.length ? r.preferredDays : r.allowedDays;
      const extra = r.allowedDays.filter(d => !pref.includes(d));
      add('DAY', m, null,
        r.type + ' on a ' + p.wdName + '. Rule: ' + r.allowedDays.join('/') + ' only.',
        'Move it to ' + pref.join('/') + (extra.length ? ' (' + extra.join('/') + ' if none of those work)' : '') + '.');
    }

    // 2026-12-29: away days. Off: any meeting booked then is flagged. Working from
    // another zone: the start window (and the away hours, if the row has them) is
    // read on that zone's clock, and the times in the message say which clock.
    const away = crAwayForDay(rules, m.day || crDayKey(m.s));
    if (away && away.kind === 'off') {
      add('AWAY', m, null, r.type + ' is booked on ' + crFmtDay(m.s) + ', a day off (' + away.name + ').',
        'Move it to a working day, or check with Alex.');
    }
    const awayTz = away && away.kind === 'working' ? away.timezone : '';
    const startMin = awayTz ? crLocalClock(m.s, awayTz).min : p.h * 60 + p.mi;
    const tIn = ms => awayTz ? crFmtTimeIn(ms, awayTz) + ' ' + crZoneCity(awayTz) + ' time' : crFmtTime(ms);
    const atMin = mins => m.s + (mins - startMin) * 60000;      // that clock time on the meeting's day
    if (r.earliest !== null && startMin < r.earliest) {
      add('TIME', m, null, r.type + ' starts at ' + tIn(m.s) + ', before the earliest start of ' +
        tIn(atMin(r.earliest)) + '.', 'Start it at ' + tIn(atMin(r.earliest)) + ' or later.');
    }
    if (r.latest !== null && startMin > r.latest) {
      add('TIME', m, null, r.type + ' starts at ' + tIn(m.s) + ', after the latest start of ' +
        tIn(atMin(r.latest)) + '.', 'Start it by ' + tIn(atMin(r.latest)) + '.');
    }
    if (awayTz && away.workStart !== null && crGuests(m.ev).some(crIsOutside)) {
      const ws = away.hoursIn === 'ET' ? crMinToMs(m.s, away.workStart) : atMin(away.workStart);
      const we = away.hoursIn === 'ET' ? crMinToMs(m.s, away.workEnd) : atMin(away.workEnd);
      if (m.s < ws || m.e > we) {
        add('AWAY', m, null, r.type + ' runs ' + tIn(m.s) + ' to ' + tIn(m.e) + ', outside Alex\'s hours while away (' +
          tIn(ws) + ' to ' + tIn(we) + ', ' + away.name + ').', 'Move it inside those hours, or check with Alex.');
      }
    }

    const durMin = Math.round((m.e - m.s) / 60000);
    if (r.minDuration > 0 && durMin < r.minDuration) {
      add('DURATION', m, null, r.type + ' is booked for ' + durMin + ' min; the rule is ' + r.minDuration + ' min.',
        'Extend it to end at ' + crFmtTime(m.s + r.minDuration * 60000) + '.');
    }

    if (r.strict) {
      const others = ms.filter(o => o !== m && o.day === m.day && !crYields(o.rule) && !overlaps(o, m));
      if (r.before > 0) {
        const winS = m.s - r.before * 60000;
        const hit = others.filter(o => o.e > winS && o.s < m.s).sort((a, b) => b.e - a.e)[0];
        if (hit) {
          const clear = Math.max(0, Math.round((m.s - hit.e) / 60000));
          add('BUFFER_BEFORE', m, hit,
            r.type + ' needs ' + r.before + ' min clear before. ' + crLabel(hit) + ' ends ' + crFmtTime(hit.e) +
            ' (' + clear + ' min clear).',
            hit.priority < m.priority
              ? 'Move the ' + r.type.toLowerCase() + ' to start ' + crFmtTime(hit.e + r.before * 60000) + ' or later ("' + hit.title + '" takes precedence).'
              : 'Move "' + hit.title + '" to end by ' + crFmtTime(winS) + ', or move the ' + r.type.toLowerCase() + '.');
        }
      }
      if (r.after > 0) {
        const winE = m.e + r.after * 60000;
        const hit = others.filter(o => o.s < winE && o.e > m.e).sort((a, b) => a.s - b.s)[0];
        if (hit) {
          const clear = Math.max(0, Math.round((hit.s - m.e) / 60000));
          add('BUFFER_AFTER', m, hit,
            r.type + ' needs ' + r.after + ' min clear after. ' + crLabel(hit) + ' starts ' + crFmtTime(hit.s) +
            ' (' + clear + ' min clear).',
            hit.priority < m.priority
              ? 'Move the ' + r.type.toLowerCase() + ' earlier so it ends by ' + crFmtTime(hit.s - r.after * 60000) + ' ("' + hit.title + '" takes precedence).'
              : 'Move "' + hit.title + '" to ' + crFmtTime(winE) + ' or later.');
        }
      }
    }

    for (const kw of r.notSameDayAs) {
      const clash = ms.find(o => o !== m && o.day === m.day && crKeywordMatch(o.title, kw));
      if (clash) {
        add('SAME_DAY', m, clash, r.type + ' and "' + clash.title + '" on the same day is too much.',
          'Keep one: move "' + clash.title + '" or the ' + r.type.toLowerCase() + ' to another day.');
      }
    }

    if (r.important && r.minGapImportant > 0) {
      for (const o of ms) {
        if (o === m || o.day !== m.day || !o.rule || !o.rule.important || o.s < m.e) continue;
        const gap = Math.round((o.s - m.e) / 60000);
        if (gap < r.minGapImportant) {
          add('IMPORTANT_GAP', m, o, crLabel(m) + ' and ' + crLabel(o) + ' are ' + gap + ' min apart; the rule is ' +
            r.minGapImportant + ' min between important meetings.',
            'Move "' + o.title + '" to ' + crFmtTime(m.e + r.minGapImportant * 60000) + ' or later, or to another day.');
        }
      }
    }
  }

  // Client days and BD days stay apart (D4). One flag per day, on the BD meeting.
  const byDay = {};
  for (const m of ms) {
    if (!m.rule || !['client', 'bd'].includes(m.rule.dayGroup)) continue;
    byDay[m.day] = byDay[m.day] || { client: [], bd: [] };
    byDay[m.day][m.rule.dayGroup].push(m);
  }
  for (const day of Object.keys(byDay)) {
    const g = byDay[day];
    if (g.client.length && g.bd.length) {
      const bd = g.bd[0], cl = g.client[0];
      const pref = bd.rule.preferredDays.length ? bd.rule.preferredDays : bd.rule.allowedDays;
      add('MIXED_DAY', bd, cl, crFmtDay(bd.s) + ' mixes client work (' + crLabel(cl) + ') and BD (' + crLabel(bd) + ').',
        'Move "' + bd.title + '" to another ' + (pref.length ? pref.join('/') : 'BD') + ' day.');
    }
  }

  if (opts.focusId) return v.filter(x => x.involves.includes(opts.focusId));
  return v;
}

// Slack text for one event's violations (C1 DM to Kendra).
function crSlackMessage(vs) {
  if (!vs.length) return '';
  const first = vs[0];
  const lines = [':warning: *Calendar rule break*: ' +
    (first.subjectLink ? '<' + first.subjectLink + '|' + first.subjectTitle + '>' : '"' + first.subjectTitle + '"') +
    ', ' + crFmtDay(first.subjectStart) + ' ' + crFmtTime(first.subjectStart)];
  for (const x of vs) {
    lines.push('• ' + (x.ruleId ? '[' + x.ruleId + '] ' : '') + x.text);
    lines.push('   Fix: ' + x.fix);
    if (x.exception) lines.push('   Exception: ' + x.exception);
  }
  lines.push('_Rules: n8n Data Table "Calendar Rules". This flag will not repeat unless the calendar changes._');
  return lines.join('\n');
}

// One line for the 7:45 daily brief.
function crBriefLine(vs) {
  const events = {};
  for (const x of vs) {
    const k = x.subjectId + '|' + x.subjectStart;
    (events[k] = events[k] || []).push(x);
  }
  const keys = Object.keys(events).sort((a, b) => events[a][0].subjectStart - events[b][0].subjectStart);
  if (!keys.length) return 'Calendar: no rule breaks in the next 7 days.';
  const n = keys.length;
  const detail = keys.slice(0, 2).map(k => {
    const x = events[k][0];
    return crFmtDay(x.subjectStart) + ' ' + (x.subjectType || 'meeting').toLowerCase() + ': ' +
      x.text.split('. ')[0].replace(/\.$/, '');
  });
  return 'Calendar: ' + n + ' rule break' + (n === 1 ? '' : 's') + ' in the next 7 days (' + detail.join('; ') +
    (n > 2 ? '; +' + (n - 2) + ' more' : '') + ').';
}

// [C2] Full buffer minutes per side for one event, before any trimming (v2).
// One buffer per side; its length is the type's minutes plus travel:
//   type     buffer_before_min / buffer_after_min of its row, when creates_buffers
//            is true. A row that writes no buffer (creates_buffers false, or 0/0)
//            falls back to DEFAULT (0 / 10); only a strict 0/0 row (the
//            Mastercard daily) means "no buffer at all"
//   travel   the TRAVEL row's minutes, when the location is a street address or
//            venue and the type's row does not say travel_included
//   flight   before = travel to the departure airport + time at the airport;
//            after = the FLIGHT row's buffer_after_min (60)
// The one place that decides who gets buffers (CR_BUFFERS_NEED_GUEST):
//   - a real meeting (someone besides Alex invited): type (or DEFAULT) + travel;
//   - Alex's own event (no guest; rooms and Alex's other addresses do not count):
//     travel only, and only when it is in person (Alex, 12/25: "my own
//     appointments get travel and nothing else"), except the solo types
//     (BRADFORD, FLIGHT), which keep their own minutes.
// Nothing for blocks that give way (work blocks, Alex Time), strict 0/0 rows,
// Google's special event types, all-day, declined, free and C2's own buffers.
// Returns { rule, kind, before: { min, label }, after: { min, label }, notes }.
function crBufferNeeds(ev, rules) {
  const none = { rule: null, kind: 'none', before: { min: 0, label: '' }, after: { min: 0, label: '' }, notes: [] };
  if (!ev || crIsBufferEvent(ev) || crIsReclaimNoise(ev) || crIsHold(ev) || !crIsLive(ev) || crIsSpecialEventType(ev)) return none;
  const rule = crClassify(ev, rules);
  if (rule && crYields(rule)) return Object.assign(none, { rule });
  if (rule && rule.strict && rule.before === 0 && rule.after === 0) return Object.assign(none, { rule });
  const rid = rule ? rule.id.toUpperCase() : '';
  if (rid === CR_FLIGHT_ID) {
    const f = crFlightInfo(ev) || { toAirport: CR_AIRPORT_TRAVEL_UNKNOWN, atAirport: CR_AT_AIRPORT.domestic,
      dep: '', scope: 'domestic', flags: ['flight type set by hand, so ' + CR_AIRPORT_TRAVEL_UNKNOWN +
      ' min to the airport and a domestic flight are assumed'] };
    return { rule, kind: 'flight',
      before: { min: f.toAirport + f.atAirport,
        label: f.toAirport + ' to ' + (f.dep || 'airport') + ' + ' + f.atAirport + ' at airport' +
          (f.flags.length ? ', check airports' : '') },
      // Two events on the calendar (Alex, 2026-12-31): the trip there, then the airport.
      split: { airport: f.atAirport,
        travelLabel: f.toAirport + ' to ' + (f.dep || 'airport') + (f.flags.length ? ', check airports' : ''),
        airportLabel: f.atAirport + ' at airport' + (f.flags.length ? ', check airports' : '') },
      after: { min: rule.after, label: rule.after ? 'after landing' : '' },
      notes: f.flags.map(x => 'flight: ' + x) };
  }
  const real = crIsRealMeeting(ev);
  const solo = CR_SOLO_TYPES.includes(rid);
  const typeOk = real || solo || !CR_BUFFERS_NEED_GUEST;
  let typeRule = typeOk ? rule : null;
  // A row that writes no buffer falls back to DEFAULT (Check-in, Europe).
  if (typeRule && (!typeRule.createsBuffers || (typeRule.before === 0 && typeRule.after === 0)) && real) {
    typeRule = crSpecial(rules, CR_DEFAULT_ID);
  }
  const tb = typeRule && typeRule.createsBuffers ? typeRule.before : 0;
  const ta = typeRule && typeRule.createsBuffers ? typeRule.after : 0;
  const travel = crSpecial(rules, CR_TRAVEL_ID);
  const travelIncluded = !!(typeRule && typeRule.travelIncluded);
  const inPerson = !!travel && !travelIncluded && crIsInPerson(ev.location);
  const xb = inPerson ? travel.before : 0, xa = inPerson ? travel.after : 0;
  const label = (x, t) => x && t ? x + ' travel + ' + t : (x ? 'travel' : '');
  return { rule, kind: inPerson ? 'travel' : (typeRule ? 'type' : 'none'),
    before: { min: tb + xb, label: label(xb, tb) }, after: { min: ta + xa, label: label(xa, ta) }, notes: [] };
}

// Vimcal Business copies events between Alex's calendars. Of a set of live
// events with the same title, start and end, only one is the meeting: the one
// with guests, then the earliest created, then the lowest id. The others are
// mirror copies and get no buffers.
function crTwins(ev, events) {
  const t = crEventMs(ev);
  if (!t) return [];
  const title = String(ev.summary || '').trim();
  return (events || []).filter(o => o && o.id !== ev.id && crIsLive(o) && !crIsBufferEvent(o) &&
    String(o.summary || '').trim() === title && (() => { const x = crEventMs(o); return x && x.s === t.s && x.e === t.e; })());
}
function crIsMirrorCopy(ev, events) {
  const twins = crTwins(ev, events);
  if (!twins.length) return false;
  const rank = x => [crGuests(x).length > 0 ? 0 : 1, Date.parse(x.created || '') || Infinity, String(x.id)];
  const cmp = (a, b) => { const ra = rank(a), rb = rank(b); return ra[0] - rb[0] || (ra[1] - rb[1]) || (ra[2] < rb[2] ? -1 : ra[2] > rb[2] ? 1 : 0); };
  return twins.some(o => cmp(o, ev) < 0);
}

// [C2] What a buffer is called on the calendar (Alex, 2026-12-31: short, with an emoji, as
// Reclaim did). The meeting's name and the minutes are in the description. Any buffer with
// travel in it reads Travel; Bradford's minutes are recovery, not a trip.
// Travel names the place to go and carries its address (Alex, 2026-12-31); during a conference
// it has its own emoji.
function crShortName(title) {
  const s = String(title || '').replace(/^[^\p{L}\p{N}\[(]+/u, '').replace(/^(?:AHB|P|A)\s*[|:]\s*/i, '').replace(/^Reservation at\s+/i, '').trim() || 'the meeting';
  const c = Array.from(s);
  return c.length <= 60 ? s : c.slice(0, 59).join('').replace(/\s+\S*$/, '') + '…';
}
function crPlaceOf(ev) {
  const loc = String((ev && ev.location) || '').replace(/\s+/g, ' ').trim();
  return loc && !crIsVirtual(loc) ? loc.slice(0, 300) : '';
}
// In the city or a venue of an active conference, on its days. Unlike the CONFERENCE type it
// needs no guest and covers dinners, coffees and reservations too.
function crAtConference(ev, rules) {
  const t = crEventMs(ev), loc = crPlaceOf(ev);
  if (!t || !loc) return false;
  return ((rules && rules.conferences) || []).some(c => {
    const day = crLocalDay(ev, t.s, c.timezone);
    return day >= c.start && day <= c.end && (crWholeWord(loc, c.city) || crWholeWord(loc, c.name) || c.venues.some(v => crWholeWord(loc, v)));
  });
}
// Where a buffer leads: the airport, or the meeting's address. Nothing on the way back.
function crBufferPlace(side, need, ev) {
  if (need.kind === 'flight') {
    const dep = (crFlightInfo(ev) || {}).dep;
    return side !== 'after' && dep ? dep + ' Airport' : '';
  }
  return side === 'before' ? crPlaceOf(ev) : '';
}
function crBufferTitle(side, need, ev, rules) {
  if (side === 'travel') return '🚌 Travel to ' + ((crFlightInfo(ev) || {}).dep || 'the airport');
  if (need.kind === 'flight') return side === 'before' ? '✈️ Airport' : '🛬 Landing';
  const r = need.rule;
  const travel = /travel/.test((need[side] || {}).label || '') || !!(r && r.travelIncluded && r.id.toUpperCase() !== 'BRADFORD');
  if (travel) return (crAtConference(ev, rules) ? '🎪' : '🚌') + ' Travel ' + (side === 'before' ? 'to ' : 'from ') + crShortName(ev && ev.summary);
  return side === 'before' ? '📝 Prep' : '😎 Decompress';
}

// [C2] Desired buffers for one parent event. dayEvents: the calendar around it.
// Trimming (v2): a buffer never overlaps another live meeting (double-bookings
// included) or another meeting's buffer. Between two meetings the gap is split:
// the next meeting's before-buffer takes what it needs first, this meeting's
// after-buffer gets the rest. Both meetings compute the same split, so their
// buffers meet without overlapping (connecting flights included).
function crDesiredBuffers(parent, rules, dayEvents) {
  if (!parent || crIsBufferEvent(parent) || !crIsLive(parent) || crIsReclaimNoise(parent)) return [];
  if (Array.isArray(parent.recurrence) && parent.recurrence.length) return []; // series masters: v1 skips
  if (crIsMirrorCopy(parent, dayEvents)) return [];
  const need = crBufferNeeds(parent, rules);
  if (!need.before.min && !need.after.min) return [];
  const t = crEventMs(parent);
  const title = String(parent.summary || '').trim();
  const all = crMeetings(dayEvents, rules).filter(o => o.id !== parent.id && !crYields(o.rule) &&
    !(o.s === t.s && o.e === t.e && String(o.ev.summary || '').trim() === title));   // not its own mirror copy
  // 2026-12-30: airport time is not cut short by a block of Alex's own that needs
  // no travel ("Course Work" had cut DL 795's 150 minutes to 25).
  const others = need.kind !== 'flight' ? all
    : all.filter(o => crIsRealMeeting(o.ev) || crIsInPerson(o.ev.location) || crFlightInfo(o.ev));
  // 2026-12-30: two meetings that start (or end) together, such as a dinner and its
  // reservation, share one buffer: the one that needs more minutes keeps it, then
  // the one with guests, then the lower id. Both sides reach the same answer.
  const rankOf = (ev, min) => [-min, crIsRealMeeting(ev) ? 0 : 1, String(ev.id)];
  const beats = (a, b) => { for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] < b[i]; return false; };
  const shared = side => all.some(o => {
    if (side === 'before' ? o.s !== t.s : o.e !== t.e) return false;
    if ((Array.isArray(o.ev.recurrence) && o.ev.recurrence.length) || crIsMirrorCopy(o.ev, dayEvents)) return false;
    const m = crBufferNeeds(o.ev, rules)[side].min;
    return m > 0 && beats(rankOf(o.ev, m), rankOf(parent, need[side].min));
  });
  const out = [];
  if (need.before.min > 0 && !shared('before')) {
    let s = t.s - need.before.min * 60000;
    for (const o of others) if (o.e > s && o.s < t.s) s = Math.max(s, o.e);
    if (t.s - s >= CR_MIN_BUFFER_MIN * 60000) {
      // A flight's time splits in two. When another meeting cuts it short, the time at
      // the airport is kept first and the trip takes what is left.
      const sp = need.split, mid = sp ? Math.max(s, t.s - sp.airport * 60000) : s;
      const trip = sp && mid - s >= CR_MIN_BUFFER_MIN * 60000;
      if (trip) out.push({ side: 'travel', s, e: mid, full: need.before.min - sp.airport, label: sp.travelLabel });
      out.push({ side: 'before', s: trip ? mid : s, e: t.s, full: sp && trip ? sp.airport : need.before.min,
        label: sp ? sp.airportLabel : need.before.label });
    }
  }
  if (need.after.min > 0 && !shared('after')) {
    let e = t.e + need.after.min * 60000;
    for (const o of others) if (o.s < e && o.e > t.e) e = Math.min(e, o.s);
    // The next meeting's before-buffer is served first.
    const next = others.filter(o => o.s >= t.e).sort((a, b) => a.s - b.s)[0];
    if (next) {
      const gap = next.s - t.e;
      // Several meetings can start together: the one that needs most time counts, so the
      // answer does not depend on the order Google lists them (Wed 1/6, 2026-12-31).
      const most = Math.max(...others.filter(o => o.s === next.s).map(o => crBufferNeeds(o.ev, rules).before.min));
      const nb = Math.min(most * 60000, gap);
      e = Math.min(e, next.s - nb);
    }
    if (e - t.e >= CR_MIN_BUFFER_MIN * 60000) out.push({ side: 'after', s: t.e, e, full: need.after.min, label: need.after.label });
  }
  return out.map((b, i) => ({ side: b.side, s: b.s, e: b.e, summary: crBufferTitle(b.side, need, parent, rules), place: crBufferPlace(b.side, need, parent),
    forTitle: ((title || '(no title)') + (b.label ? ' (' + b.label + ')' : '')).slice(0, 300),
    ruleId: need.rule ? need.rule.id : '', kind: need.kind,
    trimmed: (b.e - b.s) < b.full * 60000, notes: i === 0 ? need.notes : [] }));
}

// [C2] The nearest meeting before and after a span (same ET day, or within two
// hours), that could have buffers: C2 re-plans them when this meeting is
// created, moved, retyped or deleted, so their trims follow (v1 limit L4).
const CR_NEIGHBOUR_WINDOW_MS = 2 * 3600000;
function crNeighbours(span, events, rules, excludeId) {
  if (!span || !isFinite(span.s) || !isFinite(span.e)) return [];
  const day = crDayKey(span.s), dayE = crDayKey(span.e - 1);
  const near = (o, gapMs) => gapMs <= CR_NEIGHBOUR_WINDOW_MS || o.day === day || o.day === dayE;
  const ms = crMeetings(events, rules).filter(o => o.id !== excludeId && !crYields(o.rule) &&
    !crIsMirrorCopy(o.ev, events) && !(Array.isArray(o.ev.recurrence) && o.ev.recurrence.length));
  const withNeed = o => { const n = crBufferNeeds(o.ev, rules); return n.before.min > 0 || n.after.min > 0; };
  const before = ms.filter(o => o.e <= span.s && near(o, span.s - o.e) && withNeed(o)).sort((a, b) => b.e - a.e)[0];
  const after = ms.filter(o => o.s >= span.e && near(o, o.s - span.e) && withNeed(o)).sort((a, b) => a.s - b.s)[0];
  // 2026-12-30: also the meetings that share this span's start or end, since one of
  // the pair holds the buffer for both.
  const paired = ms.filter(o => (o.s === span.s || o.e === span.e) && withNeed(o));
  const ids = {};
  return [before, after].concat(paired).filter(o => o && !ids[o.id] && (ids[o.id] = true)).map(o => ({ id: o.id, title: o.title }));
}

// Tags C2 keeps on the meeting itself (extendedProperties.private), so all
// buffer state lives in the calendar and survives a failed n8n execution:
//   aosBufferMade_<side>        id of the buffer C2 made for that side ('' = none)
//   aosBufferSuppressed_<side>  '1' once a buffer C2 made was deleted by someone
//                               else; C2 never adds that side back.
const CR_SIDES = ['travel', 'before', 'after'];   // travel: a flight's trip to the airport
function crBufferTags(ev) {
  const p = crPriv(ev || {});
  const made = {}, suppressed = {};
  for (const side of CR_SIDES) {
    made[side] = String(p['aosBufferMade_' + side] || '');
    suppressed[side] = String(p['aosBufferSuppressed_' + side] || '') === '1';
  }
  return { made, suppressed };
}

// Compare desired with existing buffers -> actions. Only events carrying C2's
// marker for this parent are ever moved or deleted; anything else passed in is
// listed as refused and left alone. Google assigns buffer ids.
//   create  add a buffer (then the workflow records its id on the meeting)
//   move    change a buffer's time or title
//   delete  remove a duplicate on a kept side (its Made tag names the survivor)
//   retire  remove a side's buffer, also for a deleted meeting (which may be
//           restored): the workflow clears the meeting's Made tag first, then
//           deletes; if the tag write fails the buffer is kept, so a Made tag
//           never names a buffer C2 deleted
//   tag     write Made / Suppressed tags on the meeting
// o.snap: the meeting as the trigger saw it (read before the buffer query);
// used only for its tags. o.fresh: the meeting read again after the buffer
// query; the wrapper plans from it (desired buffers, cancellation), never from
// the trigger copy, so a delayed or out-of-order trigger cannot undo a newer change. A side is
// newly suppressed only when both reads name the same Made buffer and the query
// no longer finds it: a C2 retire clears the tag before deleting, and a C2
// create lands its tag after the trigger read, so neither looks like a hand delete.
function crPlanBuffers(parentId, desired, existing, o) {
  o = o || {};
  const actions = [];
  const mine = (existing || []).filter(b => crIsBufferEvent(b) && crPriv(b).aosBufferParent === parentId && b.id);
  const refused = (existing || []).filter(b => mine.indexOf(b) < 0).map(b => (b && b.id) || '(no id)');
  const bySide = { travel: [], before: [], after: [], other: [] };
  for (const b of mine) (bySide[crPriv(b).aosBufferSide] || bySide.other).push(b);
  const span = h => crEventMs(h) || { s: NaN, e: NaN };
  const snapT = crBufferTags(o.snap), freshT = o.fresh ? crBufferTags(o.fresh) : null;
  const tagSet = {};
  const notes = [];
  for (const side of CR_SIDES) {
    const want = o.cancelled ? null : (desired || []).find(d => d.side === side);
    const have = bySide[side];
    const madeNow = freshT ? freshT.made[side] : snapT.made[side];
    let suppressed = snapT.suppressed[side] || (freshT && freshT.suppressed[side]);
    if (o.live && !have.length && !suppressed && freshT && snapT.made[side] &&
        snapT.made[side] === freshT.made[side]) {
      suppressed = true;
      tagSet['aosBufferSuppressed_' + side] = '1';
      notes.push('• ' + side + ' buffer was deleted by hand; C2 will not add it back');
    }
    // v2: never write a buffer that is already over (an old meeting touched
    // later, a flight's before-buffer after check-in started).
    if (want && !have.length && !suppressed && !(isFinite(o.now) && want.e <= o.now)) {
      actions.push({ op: 'create', side, s: want.s, e: want.e, summary: want.summary, forTitle: want.forTitle, place: want.place });
    }
    if (want && have.length) {
      const h = have.find(b => b.id === madeNow) || have[0], t = span(h);
      // aosBufferFor: the meeting's name as it was when the buffer was written.
      if (t.s !== want.s || t.e !== want.e || String(h.summary || '').trim() !== want.summary ||
          (want.forTitle && crPriv(h).aosBufferFor !== want.forTitle) || String(crPriv(h).aosBufferPlace || '') !== (want.place || '')) {
        actions.push({ op: 'move', side, bufferId: h.id, s: want.s, e: want.e, summary: want.summary, forTitle: want.forTitle, place: want.place, fromS: t.s, fromE: t.e });
      }
      if (o.live && madeNow !== h.id) tagSet['aosBufferMade_' + side] = h.id;
      for (const x of have) {
        if (x === h) continue;
        const tx = span(x);
        actions.push({ op: 'delete', side, bufferId: x.id, s: tx.s, e: tx.e, summary: x.summary });
      }
    }
    if (!want) {
      for (const x of have) {
        const tx = span(x);
        // A meeting Google no longer has at all (o.gone) has no tags to clear.
        actions.push({ op: o.gone ? 'delete' : 'retire', side, bufferId: x.id, s: tx.s, e: tx.e, summary: x.summary });
      }
    }
  }
  for (const h of bySide.other) {
    const t = span(h);
    actions.push({ op: 'delete', side: 'unknown', bufferId: h.id, s: t.s, e: t.e, summary: h.summary });
  }
  if (Object.keys(tagSet).length) {
    actions.unshift({ op: 'tag', side: '', tags: tagSet, notes });
  }
  return { actions, refused };
}

// Meeting tag write (PATCH merges private keys; untouched keys stay).
function crTagBody(tags) { return { extendedProperties: { private: tags } }; }

// bulk: the time of a "Check upcoming meetings" run; C1 and C7 skip meetings it touched.
function crBufferBody(parentId, a, bulk) {
  return {
    summary: a.summary,
    start: { dateTime: new Date(a.s).toISOString(), timeZone: CR_TZ },
    end: { dateTime: new Date(a.e).toISOString(), timeZone: CR_TZ },
    transparency: 'opaque',
    location: a.place || '',
    colorId: '8',
    description: (a.forTitle ? 'For: ' + a.forTitle.replace(/</g, '‹').replace(/>/g, '›') + '\n\n' : '') + 'Created by n8n [C2] Calendar Buffers. It moves and deletes with its meeting. Delete it if you do not want it.',
    reminders: { useDefault: false, overrides: [] },
    extendedProperties: { private: { aosBufferOwner: CR_BUFFER_OWNER, aosBufferParent: parentId, aosBufferSide: a.side, ...(a.forTitle ? { aosBufferFor: a.forTitle, aosBufferPlace: a.place || '' } : {}), ...(bulk ? { aosBufferBulk: bulk } : {}) } }
  };
}

// rules (optional, 2026-12-29): print times where Alex is (crWhereTz), with ET alongside.
function crActionLine(a, rules) {
  const tz = isFinite(a.s) ? crWhereTz(rules, a.s) : '';
  const t = ms => tz ? crFmtTimeIn(ms, tz) : crFmtTime(ms);
  const span = (s, e) => isFinite(s) && isFinite(e)
    ? t(s) + '–' + t(e) + (tz ? ' ' + crZoneLabel(s, tz) : '') + ' (' + Math.round((e - s) / 60000) + ' min' +
      (tz ? '; ' + crFmtTime(s) + '–' + crFmtTime(e) + ' ET' : '') + ')' : '(time unknown)';
  const day = ms => crFmtDayIn(ms, tz);
  if (a.side === 'travel' && a.op !== 'tag') return crActionLine(Object.assign({}, a, { side: 'airport travel' }), rules);
  if (a.op === 'create') return '• add ' + a.side + ' buffer ' + day(a.s) + ' ' + span(a.s, a.e);
  if (a.op === 'move' && a.s === a.fromS && a.e === a.fromE) return '• rename ' + a.side + ' buffer: ' + a.summary;
  if (a.op === 'move') return '• move ' + a.side + ' buffer to ' + day(a.s) + ' ' + span(a.s, a.e) + ' (was ' + span(a.fromS, a.fromE) + ')';
  if (a.op === 'tag') return (a.notes || []).join('\n');
  return '• remove ' + a.side + ' buffer ' + (isFinite(a.s) ? day(a.s) + ' ' : '') + span(a.s, a.e);
}
// ===== end calendar-rules-engine =====
