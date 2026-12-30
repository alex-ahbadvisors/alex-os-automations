// [C1] Normalize Trigger: one item describing what to check.
// Skips C2's own buffer events, cancelled, all-day, transparent and recurring-series
// masters. The window covers every day the trigger events touch (ET).
const triggerEvents = [];
for (const it of $input.all()) {
  const ev = it.json || {};
  if (!ev.id || crIsBufferEvent(ev) || crIsReclaimNoise(ev) || !crIsLive(ev)) continue;
  if (Array.isArray(ev.recurrence) && ev.recurrence.length) continue;
  if (crBulkTouched(ev)) continue;   // C2's "Check upcoming meetings" run touched it, nobody changed it
  triggerEvents.push(ev);
}
let minS = Infinity, maxE = -Infinity;
for (const ev of triggerEvents) {
  const t = crEventMs(ev);
  minS = Math.min(minS, t.s); maxE = Math.max(maxE, t.e);
}
let timeMin = '', timeMax = '';
if (triggerEvents.length) {
  const a = crParts(minS), b = crParts(maxE);
  timeMin = new Date(crWallToMs(a.y, a.mo, a.d, 0, 0)).toISOString();
  timeMax = new Date(crWallToMs(b.y, b.mo, b.d + 1, 0, 0)).toISOString();
}
return [{ json: {
  process: triggerEvents.length > 0,
  focusIds: triggerEvents.map(e => e.id),
  triggerEvents, timeMin, timeMax
} }];
