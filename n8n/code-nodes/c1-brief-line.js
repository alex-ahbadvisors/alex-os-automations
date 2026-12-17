// [C1] Brief Line: one sentence for the 7:45 [8] Daily Brief.
// Checks every meeting in the next 7 days; never sends anything itself.
let rows = [];
try { rows = $('Get Calendar Rules (Brief)').all().map(i => i.json); } catch (e) {}
const rules = crNormalizeRules(rows);
const events = $input.all().map(i => i.json).filter(e => e && e.id);
if (!rules.length) {
  return [{ json: { line: 'Calendar: rule check unavailable (Calendar Rules table empty or unreadable).', ruleBreaks: null } }];
}
const vs = crCheck(events, rules, {});
const subjects = new Set(vs.map(v => v.subjectId + '|' + v.subjectStart));
return [{ json: { line: crBriefLine(vs), ruleBreaks: subjects.size, violations: vs.length } }];
