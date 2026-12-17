// ===== calendar-rules-engine v1 (2026-12-16) =====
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
const CR_MIN_BUFFER_MIN = 5;      // a trimmed buffer shorter than this is skipped
const CR_SELF_EMAILS = ['alex@ahbadvisors.com'];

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
function crNormalizeRules(rows) {
  const rules = [];
  for (const r of (rows || [])) {
    if (!r || !crBool(r.active)) continue;
    const keywords = crSplitList(r.title_keywords);
    if (!keywords.length) continue;
    rules.push({
      id: String(r.rule_id || '').trim() || keywords[0],
      type: String(r.meeting_type || '').trim() || keywords[0],
      keywords,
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
  return rules;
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

function crClassify(ev, rules) {
  const title = String((ev && ev.summary) || '');
  const loc = String((ev && ev.location) || '');
  for (const r of rules) {
    if (!r.keywords.some(k => crKeywordMatch(title, k))) continue;
    if (r.locationKeywords.length && !r.locationKeywords.some(k => crKeywordMatch(loc, k) || crKeywordMatch(title, k))) continue;
    return r;
  }
  return null;
}

function crPriv(ev) { return (ev && ev.extendedProperties && ev.extendedProperties.private) || {}; }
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
  for (const a of (ev.attendees || [])) {
    const me = a && (a.self === true || CR_SELF_EMAILS.includes(String(a.email || '').toLowerCase()));
    if (me && a.responseStatus === 'declined') return false;
  }
  return true;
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

    const startMin = p.h * 60 + p.mi;
    if (r.earliest !== null && startMin < r.earliest) {
      add('TIME', m, null, r.type + ' starts at ' + crFmtTime(m.s) + ', before the earliest start of ' +
        crFmtTime(crMinToMs(m.s, r.earliest)) + '.', 'Start it at ' + crFmtTime(crMinToMs(m.s, r.earliest)) + ' or later.');
    }
    if (r.latest !== null && startMin > r.latest) {
      add('TIME', m, null, r.type + ' starts at ' + crFmtTime(m.s) + ', after the latest start of ' +
        crFmtTime(crMinToMs(m.s, r.latest)) + '.', 'Start it by ' + crFmtTime(crMinToMs(m.s, r.latest)) + '.');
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

// [C2] Desired buffers for one parent event. dayEvents: the calendar around it.
function crDesiredBuffers(parent, rules, dayEvents) {
  if (!parent || crIsBufferEvent(parent) || !crIsLive(parent) || crIsReclaimNoise(parent)) return [];
  if (Array.isArray(parent.recurrence) && parent.recurrence.length) return []; // series masters: v1 skips
  const rule = crClassify(parent, rules);
  if (!rule || !rule.createsBuffers || crYields(rule)) return [];
  const t = crEventMs(parent);
  const others = crMeetings(dayEvents, rules).filter(o => o.id !== parent.id && !crYields(o.rule) &&
    !(o.s < t.e && t.s < o.e));
  const out = [];
  if (rule.before > 0) {
    let s = t.s - rule.before * 60000;
    for (const o of others) if (o.e > s && o.s < t.s) s = Math.max(s, o.e);
    if (t.s - s >= CR_MIN_BUFFER_MIN * 60000) out.push({ side: 'before', s, e: t.s, full: rule.before });
  }
  if (rule.after > 0) {
    let e = t.e + rule.after * 60000;
    for (const o of others) if (o.s < e && o.e > t.e) e = Math.min(e, o.s);
    if (e - t.e >= CR_MIN_BUFFER_MIN * 60000) out.push({ side: 'after', s: t.e, e, full: rule.after });
  }
  const summary = 'Buffer: ' + (String(parent.summary || '').trim() || '(no title)');
  return out.map(b => ({ side: b.side, s: b.s, e: b.e, summary, ruleId: rule.id,
    trimmed: (b.e - b.s) < b.full * 60000 }));
}

// Tags C2 keeps on the meeting itself (extendedProperties.private), so all
// buffer state lives in the calendar and survives a failed n8n execution:
//   aosBufferMade_<side>        id of the buffer C2 made for that side ('' = none)
//   aosBufferSuppressed_<side>  '1' once a buffer C2 made was deleted by someone
//                               else; C2 never adds that side back.
const CR_SIDES = ['before', 'after'];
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
  const bySide = { before: [], after: [], other: [] };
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
    if (want && !have.length && !suppressed) {
      actions.push({ op: 'create', side, s: want.s, e: want.e, summary: want.summary });
    }
    if (want && have.length) {
      const h = have.find(b => b.id === madeNow) || have[0], t = span(h);
      if (t.s !== want.s || t.e !== want.e || String(h.summary || '').trim() !== want.summary) {
        actions.push({ op: 'move', side, bufferId: h.id, s: want.s, e: want.e, summary: want.summary, fromS: t.s, fromE: t.e });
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

function crBufferBody(parentId, a) {
  return {
    summary: a.summary,
    start: { dateTime: new Date(a.s).toISOString(), timeZone: CR_TZ },
    end: { dateTime: new Date(a.e).toISOString(), timeZone: CR_TZ },
    transparency: 'opaque',
    colorId: '8',
    description: 'Created by n8n [C2] Calendar Buffers. It moves and deletes with its meeting. Delete it if you do not want it.',
    reminders: { useDefault: false, overrides: [] },
    extendedProperties: { private: { aosBufferOwner: CR_BUFFER_OWNER, aosBufferParent: parentId, aosBufferSide: a.side } }
  };
}

function crActionLine(a) {
  const span = (s, e) => isFinite(s) && isFinite(e)
    ? crFmtTime(s) + '–' + crFmtTime(e) + ' (' + Math.round((e - s) / 60000) + ' min)' : '(time unknown)';
  if (a.op === 'create') return '• add ' + a.side + ' buffer ' + crFmtDay(a.s) + ' ' + span(a.s, a.e);
  if (a.op === 'move') return '• move ' + a.side + ' buffer to ' + crFmtDay(a.s) + ' ' + span(a.s, a.e) + ' (was ' + span(a.fromS, a.fromE) + ')';
  if (a.op === 'tag') return (a.notes || []).join('\n');
  return '• remove ' + a.side + ' buffer ' + (isFinite(a.s) ? crFmtDay(a.s) + ' ' : '') + span(a.s, a.e);
}
// ===== end calendar-rules-engine =====
