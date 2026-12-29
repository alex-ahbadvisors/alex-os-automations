// [C1] Brief Line: one sentence for the 7:45 [8] Daily Brief.
// Checks every meeting in the next 7 days; never sends anything itself.
let rows = [];
try { rows = $('Get Calendar Rules (Brief)').all().map(i => i.json); } catch (e) {}
const rules = crNormalizeRules(rows);
// 2026-12-29: away days (off days are flagged; working-away days read windows in that zone).
let awayRows = [];
try { awayRows = $('Get Away (Brief)').all().map(i => i.json); } catch (e) {}
crWithAway(rules, awayRows);
const events = $input.all().map(i => i.json).filter(e => e && e.id);
if (!rules.length) {
  return [{ json: { line: 'Calendar: rule check unavailable (Calendar Rules table empty or unreadable).', ruleBreaks: null } }];
}
const vs = crCheck(events, rules, {});
const subjects = new Set(vs.map(v => v.subjectId + '|' + v.subjectStart));
// Flights whose airport is not in the list: C2 already gives them the longest
// buffers; the brief names them so the list gets fixed (process: scripts/docs/calendar-rules/HOW-TO-EDIT-A-RULE.md, "Unknown airport").
const unknown = events.filter(e => { const f = crFlightInfo(e); return f && !f.dep && !f.arr && f.scope === 'international' &&
  f.flags.some(x => x.indexOf('airport not recognized') === 0); });
let line = crBriefLine(vs);
if (unknown.length) line += ' Unknown airport on ' + unknown.length + ' flight' + (unknown.length === 1 ? '' : 's') +
  ' (' + unknown.slice(0, 2).map(e => String(e.summary || '').slice(0, 60)).join('; ') + '): longest buffers used; ask n8n-ops to add it.';
return [{ json: { line, ruleBreaks: subjects.size, violations: vs.length, unknownAirports: unknown.length } }];
