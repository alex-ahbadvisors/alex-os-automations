// [C2] Plan Window: the nearby-events window around each meeting as re-read
// now (Get Meeting), so buffers are trimmed against the meeting's current day,
// not the day a delayed trigger saw. Falls back to the trigger copy only for a
// meeting that could not be re-read (Plan Buffers then skips it).
let parents = [];
try { parents = $('Normalize Trigger').all().map(i => i.json); } catch (e) {}
const reads = $input.all().map(i => i.json);
// v2: also the meeting's previous place (when C2 last planned it, within three
// days), so the neighbours it left behind are re-planned too.
let spans = {};
try {
  const st = $getWorkflowStaticData('global');
  const dry = String($vars.Calendar_Buffers_Dry_Run) !== 'false';
  spans = (dry ? st.c2DrySpan : st.c2Span) || {};
} catch (e) { spans = {}; }
let minS = Infinity, maxE = -Infinity;
parents.forEach((p, idx) => {
  const f = reads[idx];
  const ev = f && f.id === p.parentId ? f : p.parent;
  const t = ev && crEventMs(ev);
  if (t) {
    minS = Math.min(minS, t.s); maxE = Math.max(maxE, t.e);
    const old = spans[p.parentId];
    if (old && isFinite(old.s) && Math.abs(old.s - t.s) <= 3 * 86400000) {
      minS = Math.min(minS, old.s); maxE = Math.max(maxE, old.e);
    }
  }
});
const win = isFinite(minS)
  ? { timeMin: new Date(minS - 4 * 3600000).toISOString(), timeMax: new Date(maxE + 4 * 3600000).toISOString() }
  : { timeMin: new Date().toISOString(), timeMax: new Date(Date.now() + 3600000).toISOString() };
return [{ json: win }];
