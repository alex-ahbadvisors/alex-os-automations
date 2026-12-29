// [R2c] Slot Engine (rules-aware, 2026-12-16; v2 buffers 2026-12-25). Deterministic; no LLM.
// Replaces the flat "any weekday 10-6, 15-min buffer" engine. The first three
// times offered now follow the Calendar Rules table:
//   - meeting type comes from 'Extract with AI' (one new field); an inbound
//     from someone with no prior message from Alex or Kendra in the thread,
//     and no clear type, is treated as an Intro (unknown inbound -> Friday);
//   - allowed / preferred days, earliest / latest start and per-type buffers
//     come from the type's row; Europe counterparts use the EUROPE row's window
//     (8:30 start, 9:00 preferred) and may take work-block time;
//   - blocks that give way (priority 6+: work blocks, Alex Time) are avoided
//     first and used only if fewer than three clean times exist;
//   - every rule [C1] Calendar Rule Check enforces is a hard filter here (days,
//     start window, length, buffers, important-meeting gap, not-same-day,
//     client vs BD days), so C1 never flags a time R2c offered. If fewer than
//     three times survive, the EA summary says so instead of breaking a rule.
// Output contract is unchanged for 'Write Email Draft' (proposedTimesText etc.).
// 2026-12-28: on a day inside an active Conferences row that has a timezone,
// Alex is there, so the day's window (10-6, or the type's start window) is read
// in that zone and the time is shown there, with ET alongside.

function safeFirst(nodeName) { try { return $(nodeName).first().json || {}; } catch (e) { return {}; } }
function safeAll(nodeName) { try { return $(nodeName).all().map(i => i.json); } catch (e) { return []; } }

const win = safeFirst('Search Window Fields');
const extract = (safeFirst('Extract with AI').output) || {};
// 2026-12-29 (Alex): the other person's time zone, when the thread shows it ("2pm
// Pacific", "I'm in Austin", a signature city). Used only with quoted evidence and a
// real region/city zone name; otherwise times read in Alex's zone, as before. It
// changes how times read, never which times are offered: the hours stay Alex's.
const CP_TZ_RAW = String(extract['Counterpart time zone'] || '').trim();
const CP_WHY_RAW = String(extract['Time zone evidence'] || '').trim();
const CP_TZ = (function () {
  if (!CP_TZ_RAW || !CP_WHY_RAW || !/^[A-Za-z]+(\/[A-Za-z0-9_+\-]+)+$/.test(CP_TZ_RAW)) return '';
  try { new Intl.DateTimeFormat('en-US', { timeZone: CP_TZ_RAW }); return CP_TZ_RAW; } catch (e) { return ''; }
})();
// The evidence is quoted once: as the reader gave it when it starts with a quote, else wrapped.
const CP_WHY = CP_TZ ? (function (w) { return /^["\u201c]/.test(w) ? w : '"' + w + '"'; })(CP_WHY_RAW.replace(/\s+/g, ' ').slice(0, 160)) : '';
// Their working day (Calendar Settings rows; defaults 9:00 AM to 6:00 PM their time).
// Times inside it, on their weekday, are offered first; Alex's rules still decide
// which times exist at all.
// 2026-12-29: hours the person states in the thread ("I work 8:00am to 6:00pm") win.
const CP_SAID = (function () {
  const a = crParseClock(extract['Counterpart work start']), b = crParseClock(extract['Counterpart work end']);
  return CP_TZ && a !== null && b !== null && !Number.isNaN(a) && !Number.isNaN(b) && b > a ? { a, b } : null;
})();
const CP_START = CP_SAID ? CP_SAID.a : csTime('counterpart_day_start', 9 * 60);
const CP_END = CP_SAID ? CP_SAID.b : csTime('counterpart_day_end', 18 * 60);
// When nothing in Alex's usual hours lands inside their day (Dubai, Singapore),
// times may stretch to these, Alex's clock, before falling back to their night.
// A meeting type's own start window still holds (C1 checks it).
const STRETCH_START = csTime('counterpart_stretch_start', 8 * 60);
const STRETCH_END = csTime('counterpart_stretch_end', 20 * 60);
function cpLocal(ms) {
  const o = {};
  for (const q of new Intl.DateTimeFormat('en-US', { timeZone: CP_TZ, weekday: 'short', hour: '2-digit', minute: '2-digit',
    hourCycle: 'h23' }).formatToParts(new Date(ms))) o[q.type] = q.value;
  return { wd: o.weekday, min: (+o.hour % 24) * 60 + (+o.minute) };
}
function cpOutside(s, e) {
  if (!CP_TZ) return false;
  const a = cpLocal(s), b = cpLocal(e);
  return ['Sat', 'Sun'].includes(a.wd) || a.wd !== b.wd || a.min < CP_START || b.min > CP_END;
}
const rules = crNormalizeRules(safeAll('Get Calendar Rules'));
// v2: Conferences windows classify CONFERENCE meetings the way C2 does.
crWithConferences(rules, safeAll('Get Conferences'));
// 2026-12-29: the Away tab (days off; days Alex works from another zone).
crWithAway(rules, safeAll('Get Away'));

// 2026-12-28: these five come from the Calendar Settings sheet (defaults in brackets).
const DEFAULT_START_MIN = csTime('day_start', 10 * 60);            // [10:00 AM] ET, or the conference's zone
const DEFAULT_LATEST_END_MIN = csTime('day_end', 18 * 60);         // [6:00 PM]
const LEAD_MINUTES = csNum('lead_time_min', null, 120, 0, 10080);  // [120]
const DEFAULT_PAD = csNum('default_gap_min', null, 15, 0, 240);    // [15] around an unclassified busy event
const STEP = csNum('slot_step_min', null, 30, 5, 120);             // [30]

let durationMinutes = parseInt(win.durationMinutes, 10);
if (!durationMinutes || durationMinutes <= 0) durationMinutes = 30;

// ---- meeting type -> rule ----
const msgsRaw = safeFirst('Missive Get Conversation Messages').messages;
const msgsFound = Array.isArray(msgsRaw) && msgsRaw.length > 0;
const msgs = msgsFound ? msgsRaw : [];
const TEAM = ['alex@ahbadvisors.com', 'ahbrownstein@gmail.com', 'abrownstein@3cventures.com', 'kendra@ahbadvisors.com'];
const senderKnown = msgs.some(m => TEAM.includes(String((m.from_field && m.from_field.address) || '').toLowerCase()));
let meetingType = String(extract['Meeting type'] || '').trim().toLowerCase();
// Only call it unknown inbound when the thread was actually read; a missing
// thread must not quietly push every reply to Friday.
if (!meetingType || meetingType === 'other') meetingType = (msgsFound && !senderKnown) ? 'intro' : 'other';
const typeRule = crRuleByType(rules, meetingType);
// The rule's minimum length wins over a shorter ask (LUNCH: a full hour even
// when they asked for 30 min), before any slot boundary is computed.
const askedMinutes = durationMinutes;
if (typeRule && typeRule.minDuration > durationMinutes) durationMinutes = typeRule.minDuration;
const isEurope = extract['Counterpart in Europe'] === true || String(extract['Counterpart in Europe']).toLowerCase() === 'true' ||
  CP_TZ.startsWith('Europe/');
const europeRule = isEurope ? crRuleByType(rules, 'europe') : null;

const windowRule = europeRule || typeRule;
// Start window on Alex's clock that day. dayStart/dayEnd are day_start/day_end, or
// an away row's work hours. The type's own window is a hard limit (C1 checks it).
function startWindow(dayStart, dayEnd) {
  let e = windowRule && windowRule.earliest !== null ? windowRule.earliest : dayStart;
  let l = windowRule && windowRule.latest !== null ? windowRule.latest : dayEnd - durationMinutes;
  if (typeRule && typeRule.earliest !== null) e = Math.max(e, typeRule.earliest);
  if (typeRule && typeRule.latest !== null) l = Math.min(l, typeRule.latest);
  return { e, l };
}
const baseWindow = startWindow(DEFAULT_START_MIN, DEFAULT_LATEST_END_MIN);
const earliestMin = baseWindow.e;
// The stretched window: only the default hours stretch, never a rule's own limits.
const stretchOk = !!CP_TZ && !europeRule;
function stretchWindow(w, dayStart, dayEnd) {
  const ownE = windowRule && windowRule.earliest !== null, ownL = windowRule && windowRule.latest !== null;
  return {
    e: ownE ? w.e : Math.min(w.e, Math.min(dayStart, STRETCH_START)),
    l: ownL ? w.l : Math.max(w.l, Math.max(dayEnd, STRETCH_END) - durationMinutes)
  };
}
const preferredStartMin = windowRule ? windowRule.preferredStart : null;
const needBefore = typeRule && typeRule.strict ? typeRule.before : 0;
const needAfter = typeRule && typeRule.strict ? typeRule.after : 0;
const allowedDays = (typeRule && typeRule.allowedDays.length) ? typeRule.allowedDays : ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'];
const preferredDays = (typeRule && typeRule.preferredDays.length) ? typeRule.preferredDays : allowedDays;

// ---- search window (same repair logic as before) ----
const nowMs = Date.now();
const today = crParts(nowMs);
function validDate(s) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
  const [y, mo, d] = s.split('-').map(Number);
  return mo >= 1 && mo <= 12 && d >= 1 && d <= 31 && crDayKey(crWallToMs(y, mo, d, 12, 0)) === s;
}
function dayStartMs(iso) { const [y, mo, d] = iso.split('-').map(Number); return crWallToMs(y, mo, d, 0, 0); }
let startStr = String(win.searchStartDate || '').trim();
let endStr = String(win.searchEndDate || '').trim();
const todayStr = crDayKey(nowMs);
if (!validDate(startStr)) startStr = todayStr;
if (!validDate(endStr)) endStr = crDayKey(nowMs + 14 * 86400000);
if (startStr > endStr) { const t = startStr; startStr = endStr; endStr = t; }
if (startStr < todayStr) startStr = todayStr;
if ((dayStartMs(endStr) - dayStartMs(startStr)) / 86400000 < 4) endStr = crDayKey(dayStartMs(startStr) + 14 * 86400000 + 3600000);

// ---- busy intervals ----
let events = [];
try {
  const agg = safeFirst('Aggregate Busy Events');
  events = Array.isArray(agg.data) ? agg.data : [];
} catch (e) { events = []; }
// The same events C1 sees (crMeetings): live, not C2 buffers, not Reclaim noise.
const hard = [], soft = [], dayInfo = {};
for (const ev of events) {
  if (!crIsLive(ev) || crIsBufferEvent(ev) || crIsReclaimNoise(ev)) continue;
  const t = crEventMs(ev);
  const r = crClassify(ev, rules);
  const dk = crDayKey(t.s);
  const di = dayInfo[dk] = dayInfo[dk] || { titles: [], groups: {}, rules: [] };
  di.titles.push(String(ev.summary || ''));
  if (r) { di.rules.push(r); if (r.dayGroup) di.groups[r.dayGroup] = true; }
  if (crYields(r)) { soft.push({ s: t.s, e: t.e }); continue; }
  // Strict rows set their own clear time (MC daily 0/0, readout 30/60);
  // everything else keeps the old engine's 15 minutes either side. v2: never
  // less than the full buffer C2 puts on that event (type + travel, or a
  // flight's airport time), so an offered time never sits inside one.
  const need = crBufferNeeds(ev, rules);
  const padB = Math.max(r && r.strict ? r.before : DEFAULT_PAD, need.before.min);
  const padA = Math.max(r && r.strict ? r.after : DEFAULT_PAD, need.after.min);
  hard.push({ s: t.s, e: t.e, padB, padA, rule: r });
}
const clash = (list, s, e) => list.some(b => s < b.e && e > b.s);
// Each side of a proposal must be clear by the largest requirement that
// applies there, never their sum: the busy event's pad, the proposal's own
// buffer, and the important-meeting gap when both meetings are important
// (C1 applies the earlier meeting's gap).
const propImportant = !!(typeRule && typeRule.important);
const propGap = propImportant ? typeRule.minGapImportant : 0;
const hardClash = (s, e) => hard.some(b => {
  if (s < b.e && e > b.s) return true;
  const bothImportant = propImportant && b.rule && b.rule.important;
  if (b.e <= s) {
    const gapNeed = bothImportant ? b.rule.minGapImportant : 0;
    return s - b.e < Math.max(b.padA, needBefore, gapNeed) * 60000;
  }
  const gapNeed = bothImportant ? propGap : 0;
  return b.s - e < Math.max(b.padB, needAfter, gapNeed) * 60000;
});
// Day-level rules C1 checks: not-same-day pairs (either direction) and
// client vs BD days.
const OTHER_GROUP = { client: 'bd', bd: 'client' };
const propWords = typeRule ? [typeRule.type].concat(typeRule.keywords) : [];
const dayRefused = dayKey => {
  const di = dayInfo[dayKey];
  if (!di || !typeRule) return false;
  if (typeRule.notSameDayAs.some(kw => di.titles.some(t => crKeywordMatch(t, kw)))) return true;
  if (di.rules.some(r => r.notSameDayAs.some(kw => propWords.some(w => crKeywordMatch(w, kw))))) return true;
  const other = OTHER_GROUP[typeRule.dayGroup];
  return !!(other && di.groups[other]);
};

// ---- conference days (2026-12-28) ----
// Minutes the conference zone is behind ET at that moment (180 for Las Vegas).
function tzBehindEtMin(ms, tz) {
  const wall = z => {
    const o = {};
    for (const q of new Intl.DateTimeFormat('en-US', { timeZone: z, year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date(ms))) o[q.type] = q.value;
    return Date.UTC(+o.year, +o.month - 1, +o.day, +o.hour % 24, +o.minute);
  };
  return Math.round((wall(CR_TZ) - wall(tz)) / 60000);
}
const confDays = (rules.conferences || []).filter(c => c.timezone);
const confForDay = dayKey => confDays.find(c => dayKey >= c.start && dayKey <= c.end) || null;

// ---- candidates ----
const earliestStartMs = nowMs + LEAD_MINUTES * 60000;
const candidates = [];
const offSeen = {}, awaySeen = {};
for (let dayMs = dayStartMs(startStr); crDayKey(dayMs) <= endStr; dayMs = dayStartMs(crDayKey(dayMs + 26 * 3600000))) {
  const p = crParts(dayMs);
  const dk = crDayKey(dayMs);
  if (p.wd > 5) continue;
  // C1 flags a type booked outside its allowed days, so those are never offered.
  if (!allowedDays.includes(p.wdName)) continue;
  if (dayRefused(dk)) continue;
  // A conference day wins over an away row; an off day offers nothing.
  const conf = confForDay(dk);
  const away = conf ? null : crAwayForDay(rules, dk);
  if (away && away.kind === 'off') { offSeen[away.name] = offSeen[away.name] || [dk, dk]; offSeen[away.name][1] = dk; continue; }
  const zone = conf ? conf.timezone : (away ? away.timezone : '');
  const off = zone ? tzBehindEtMin(crMinToMs(dayMs, 12 * 60), zone) : 0;
  let dayStart = DEFAULT_START_MIN, dayEnd = DEFAULT_LATEST_END_MIN;
  if (away) {
    awaySeen[away.name] = awaySeen[away.name] || { tz: away.timezone, from: dk, to: dk };
    awaySeen[away.name].to = dk;
    // Work hours written on the ET clock are moved onto the away clock.
    if (away.workStart !== null) {
      dayStart = away.hoursIn === 'ET' ? away.workStart - off : away.workStart;
      dayEnd = away.hoursIn === 'ET' ? away.workEnd - off : away.workEnd;
    }
  }
  const w = away ? startWindow(dayStart, dayEnd) : baseWindow;
  const sw = stretchOk ? stretchWindow(w, dayStart, dayEnd) : w;
  for (let m = sw.e; m <= sw.l; m += STEP) {
    const stretched = m < w.e || m > w.l;
    const s = crMinToMs(dayMs, m + off);
    const e = s + durationMinutes * 60000;
    if (s < earliestStartMs) continue;
    if (hardClash(s, e)) continue;
    // Outside the other person's working day: offered only when nothing inside it is left.
    const cpOut = cpOutside(s, e);
    // A stretched time is only worth it when it lands inside their day.
    if (stretched && cpOut) continue;
    const onSoft = clash(soft, s, e);
    const preferred = preferredDays.includes(p.wdName);
    // tier: lower is offered first. Usual hours inside their day, then stretched
    // hours inside their day, then usual hours outside it.
    let tier = preferred ? 0 : 2;
    if (onSoft && !europeRule) tier += 1;
    if (stretched) tier += 4;
    if (cpOut) tier += 8;
    const prefStart = preferredStartMin !== null && m === preferredStartMin ? 0 : 1;
    candidates.push({ s, e, tier, prefStart, day: dk, am: m < 12 * 60, tz: zone && off ? zone : '', cpOut, stretched });
  }
}
candidates.sort((a, b) => a.tier - b.tier || a.s - b.s);

// ---- pick 3: best tier first, distinct days, then other part of day ----
const picked = [];
const has = c => picked.some(p => p.s === c.s);
const tiers = [...new Set(candidates.map(c => c.tier))].sort((a, b) => a - b);
for (const tier of tiers) {
  if (picked.length >= 3) break;
  const pool = candidates.filter(c => c.tier === tier)
    .sort((a, b) => a.day < b.day ? -1 : a.day > b.day ? 1 : (a.prefStart - b.prefStart) || (a.s - b.s));
  for (const c of pool) {                       // pass 1: one per day
    if (picked.length >= 3) break;
    if (!picked.some(p => p.day === c.day)) picked.push(c);
  }
  for (const c of pool) {                       // pass 2: same day, other half
    if (picked.length >= 3) break;
    if (!has(c) && !picked.some(p => p.day === c.day && p.am === c.am)) picked.push(c);
  }
  if (tier >= 2 && picked.length < 3) {         // pass 3 only once rule days are exhausted
    for (const c of pool) { if (picked.length >= 3) break; if (!has(c)) picked.push(c); }
  }
}
if (picked.length < 3) {
  for (const c of candidates) { if (picked.length >= 3) break; if (!has(c)) picked.push(c); }
}
picked.sort((a, b) => a.tier - b.tier || a.s - b.s);

// ---- format (contract unchanged) ----
const fmtLong = (ms, tz) => new Intl.DateTimeFormat('en-US', { timeZone: tz || CR_TZ, weekday: 'long', month: 'long', day: 'numeric' }).format(new Date(ms));
// A time reads in the other person's zone first (when the thread shows it), then
// Alex's zone that day (the conference's on a conference day) and ET, each once:
// "11:00 AM PT (2:00 PM ET)", "1:00 PM PT (4:00 PM ET)" on a CES day, "2:00 PM ET".
// US zones print as ET/CT/MT/PT; others by city ("3:00 PM London time").
function zoneLabel(ms, tz) {
  const zone = (new Intl.DateTimeFormat('en-US', { timeZone: tz, timeZoneName: 'short' }).formatToParts(new Date(ms))
    .find(q => q.type === 'timeZoneName') || {}).value || '';
  if ((tz.startsWith('America/') || tz === 'Pacific/Honolulu') && /^[A-Z]{2,4}$/.test(zone)) return zone.replace(/^([A-Z])[SD]T$/, '$1T');
  return tz.split('/').pop().replace(/_/g, ' ') + ' time';
}
function timeIn(ms, tz) {
  return new Intl.DateTimeFormat('en-US', { timeZone: tz, hour: 'numeric', minute: '2-digit', hour12: true }).format(new Date(ms)) +
    ' ' + zoneLabel(ms, tz);
}
function zonesFor(p) {
  const alexTz = p.tz || CR_TZ;
  return { first: CP_TZ || alexTz, rest: [alexTz, CR_TZ] };
}
function fmtAt(ms, z) {
  const main = timeIn(ms, z.first);
  const others = z.rest.map(t => timeIn(ms, t)).filter((s, i, a) => s !== main && a.indexOf(s) === i);
  return others.length ? main + ' (' + others.join(', ') + ')' : main;
}
// When their date differs from Alex's (Dubai past midnight), both dates are shown.
function dateLine(ms, z) {
  const theirs = fmtLong(ms, z.first), alexTz = z.rest[0];
  const his = fmtLong(ms, alexTz);
  return theirs === his ? theirs : theirs + ' (' + his + ' ' + zoneLabel(ms, alexTz).replace(/ time$/, '') + ')';
}
const slots = picked.slice(0, 3).map(p => {
  const z = zonesFor(p);
  return {
    Date: dateLine(p.s, z),
    Start: fmtAt(p.s, z),
    End: fmtAt(p.e, z),
    timeZone: z.first,
    alexTimeZone: p.tz || CR_TZ,
    startISO: new Date(p.s).toISOString(),
    endISO: new Date(p.e).toISOString(),
    ruleTier: p.tier
  };
});
const proposedTimesText = slots.map(s => `- ${s.Date}: ${s.Start} to ${s.End}`).join('\n');
const enoughSlots = slots.length >= 3;
const ruleNote = typeRule
  ? `Type: ${typeRule.type} (rule ${typeRule.id}; days ${preferredDays.join('/')}` +
    (allowedDays.join() !== preferredDays.join() ? `, then ${allowedDays.filter(d => !preferredDays.includes(d)).join('/')}` : '') +
    (needBefore || needAfter ? `; ${needBefore} min clear before, ${needAfter} after` : '') + ')' +
    (durationMinutes !== askedMinutes ? `; booked for ${durationMinutes} min (asked ${askedMinutes}; rule minimum)` : '') +
    (europeRule ? '; Europe window from ' + crFmtTime(crMinToMs(nowMs, earliestMin)) : '') +
    (meetingType === 'intro' && !String(extract['Meeting type'] || '').trim().match(/intro/i) ? '; treated as unknown inbound (no prior reply from Alex or Kendra)' : '')
  : `Type: ${meetingType || 'other'} (no rule row; any weekday 10-6)`;

// Kendra sees why a reply reads in another zone, so she can check it before sending.
const cpOutCount = picked.slice(0, 3).filter(p => p.cpOut).length;
const stretchCount = picked.slice(0, 3).filter(p => p.stretched).length;
const cpHours = crFmtTime(crMinToMs(nowMs, CP_START)) + ' to ' + crFmtTime(crMinToMs(nowMs, CP_END)) + ' their time' +
  (CP_SAID ? ', as they said' : '');
const tzNote = CP_TZ
  ? ' Times shown in ' + zoneLabel(nowMs, CP_TZ) + ' for them: ' + CP_WHY + '.' +
    (stretchCount ? ' ' + stretchCount + ' of them are outside Alex\'s usual hours, to fit their working day (' + cpHours +
      '); he can stretch to ' + crFmtTime(crMinToMs(nowMs, STRETCH_START)) + '\u2013' + crFmtTime(crMinToMs(nowMs, STRETCH_END)) + ' his time.' : '') +
    (cpOutCount ? ' ' + cpOutCount + ' of them fall outside their working day (' + cpHours + '); nothing inside it fits Alex\'s rules.' : '')
  : (CP_TZ_RAW ? ' Their time zone ("' + CP_TZ_RAW.slice(0, 40) + '") could not be used, so times read in Alex\'s zone.' : '');
// Kendra sees which days Alex is away and why no times were offered on them.
const shortDay = dk => { const [y, mo, d] = dk.split('-').map(Number); return mo + '/' + d; };
const span = (a, b) => a === b ? shortDay(a) : shortDay(a) + '\u2013' + shortDay(b);
const awayNote = Object.keys(offSeen).map(n => ' Alex is off ' + span(offSeen[n][0], offSeen[n][1]) + ' (' + n + '), so no times then.').join('') +
  Object.keys(awaySeen).map(n => ' Alex works in ' + zoneLabel(nowMs, awaySeen[n].tz) + ' ' + span(awaySeen[n].from, awaySeen[n].to) +
    ' (' + n + ').').join('') +
  (rules.awayProblems && rules.awayProblems.length ? ' ' + rules.awayProblems.join(' ') : '');

return [{
  json: {
    slots,
    counterpartTimeZone: CP_TZ,
    counterpartTimeZoneEvidence: CP_WHY,
    counterpartHours: { start: CP_START, end: CP_END, stated: !!CP_SAID },
    proposedTimesText,
    slotCount: slots.length,
    enoughSlots,
    durationMinutes,
    meetingType,
    threadRead: msgsFound,
    ruleId: typeRule ? typeRule.id : '',
    ruleNote,
    rulesLoaded: rules.length,
    searchStartResolved: startStr,
    searchEndResolved: endStr,
    summaryForEA: (enoughSlots
      ? `${slots.length} available ${durationMinutes}-min slots found between ${startStr} and ${endStr}.`
      : `Only ${slots.length} slot(s) found between ${startStr} and ${endStr}; widen the window or review manually.`) + ' ' + ruleNote + tzNote + awayNote + (csIgnoredNote() ? ' ' + csIgnoredNote() : ''),
    settingsIgnored: CS_IGNORED
  },
  // 2026-12-28: one result for the one email. The table and sheet reads before this node
  // hand over many rows, so name the pairing; later steps use $('Flatten Messages').item.
  pairedItem: { item: 0 }
}];
