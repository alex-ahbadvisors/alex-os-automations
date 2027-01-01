// [C2] Plan Buffers: decide which buffers each changed meeting should have and
// what to create, move or delete. DRY RUN unless the n8n variable
// Calendar_Buffers_Dry_Run is exactly "false" (lower case, no spaces): then nothing is written, Kendra
// gets the would-be changes, and what C2 *would* have created is remembered in
// workflow static data so later moves and deletes show up correctly.
// Live, buffer state is kept in the calendar, not n8n: buffers are found by
// their tags (Find Existing Buffers), Google assigns their ids, and the
// meeting's own Made / Suppressed tags say which buffer is C2's and whether a
// side was deleted by hand.
// The plan comes from the meeting as read *now* (Get Meeting, after the buffer
// query), never from the trigger's copy: a delayed or out-of-order trigger can
// only cause a re-plan of the current meeting. A meeting is skipped when that
// read fails or is older than one C2 already acted on. Every write chain ends
// with a write to the meeting, which triggers one more C2 run; that run re-plans
// from the current meeting, so a run that acted on a meeting changed under it
// is corrected. A loop breaker stops a meeting that keeps changing.
let dryRun = true;
try { dryRun = String($vars.Calendar_Buffers_Dry_Run) !== 'false'; } catch (e) { dryRun = true; }

// 2026-12-30: the form "Check upcoming meetings" plans every meeting of the next days
// in one go. In dry run it posts the whole list (what an earlier dry run "made" is
// ignored); live it adds what is missing and posts what it did.
let fromForm = false;
try { fromForm = !!$('Check Upcoming Meetings').isExecuted; } catch (e) { fromForm = false; }

let rows = [];
try { rows = $('Get Calendar Rules').all().map(i => i.json); } catch (e) {}
const rules = crNormalizeRules(rows);
// v2: meetings inside an active Conferences window are CONFERENCE. A missing or
// unreadable Conferences table (no Conferences_Table_Id yet) means no windows.
let confRows = [];
try { confRows = $('Get Conferences').all().map(i => i.json); } catch (e) {}
crWithConferences(rules, confRows);
// 2026-12-29: the Away tab, so the post prints times where Alex is.
let awayRows = [];
try { awayRows = $('Get Away').all().map(i => i.json); } catch (e) {}
crWithAway(rules, awayRows);
let parents = [];
try { parents = $('Normalize Trigger').all().map(i => i.json); } catch (e) {}
let existingResponses = [];
try { existingResponses = $('Find Existing Buffers').all().map(i => i.json); } catch (e) {}
let freshReads = [];
try { freshReads = $('Get Meeting').all().map(i => i.json); } catch (e) {}
const nearby = $input.all().map(i => i.json).filter(e => e && e.id);

let store = {};
try { store = $getWorkflowStaticData('global'); } catch (e) {}
store.c2DryRun = store.c2DryRun || {};
// Live only: meeting id -> { u: newest 'updated' acted on, x: expiry } and
// meeting id -> { n: runs with changes in a row, t: last }.
const seenStore = dryRun ? {} : (store.c2Seen = store.c2Seen || {});
const loopStore = dryRun ? {} : (store.c2Loop = store.c2Loop || {});
const now = Date.now();
for (const k of Object.keys(store.c2DryRun)) if ((store.c2DryRun[k].expires || 0) < now) delete store.c2DryRun[k];
for (const k of Object.keys(seenStore)) if ((seenStore[k].x || 0) < now) delete seenStore[k];
const LOOP_WINDOW_MS = 10 * 60000, LOOP_MAX = 4;
for (const k of Object.keys(loopStore)) if ((loopStore[k].t || 0) + LOOP_WINDOW_MS < now) delete loopStore[k];
const stamp = new Date(now).toISOString();
// From the form, C1 and C7 are told that the change is C2's own (aosBufferBulk).
const tagStamp = { extendedProperties: { private: { aosBufferSync: stamp, ...(fromForm ? { aosBufferBulk: stamp } : {}) } } };
// v2 table check: missing columns or rows, bad color numbers, unreadable
// Conferences rows. Kendra is told at most once a day; seed values fill the gaps.
const tableDm = crTableDm(rules, store, now, '[C2] Calendar Buffers');
// v2 neighbours: what each meeting looked like when C2 last planned it (span,
// deleted or not, buffer minutes). When that changes, the nearest meetings before
// and after it (at its old and new place) are re-planned too. Dry run keeps its
// own copy and only names them in the DM.
const spanStore = dryRun ? (store.c2DrySpan = store.c2DrySpan || {}) : (store.c2Span = store.c2Span || {});
for (const k of Object.keys(spanStore)) if ((spanStore[k].x || 0) < now) delete spanStore[k];

if (!rules.length) {
  return [{ json: { dryRun, actions: [], anyChanges: false, dmText: '', tableDm, anyTableDm: !!tableDm,
    note: 'Calendar Rules table empty or unreadable; no buffers planned.' } }];
}

const gone = f => /\b(404|410)\b/.test(JSON.stringify((f && f.error) || ''));
const actions = [];
const dm = [];
const refusedAll = [];
const skipped = [];
// Live only: a read that failed for another reason than the meeting being gone
// skips the meeting and tells Kendra, so a missed check is never silent.
const readFailed = (p, why) => {
  skipped.push({ id: p.parentId, why });
  if (dryRun) return;
  actions.push({ op: 'notify', parentId: p.parentId, side: '', bufferId: '', body: null, unmarkBody: null,
    stampBody: null, line: ':warning: *[C2] Calendar Buffers* could not read *' +
    String((p.parent && p.parent.summary) || '(no title)') + '* (' + why + '), so its buffers were not checked. ' +
    'They update the next time the meeting changes; check them by hand if it is soon.' });
};
parents.forEach((p, idx) => {
  const snap = p.parent || {};
  const f = freshReads[idx];
  let meeting;
  let isGone = false;
  if (f && f.id === p.parentId) {
    meeting = f;
  } else if (p.cancelled && gone(f)) {
    meeting = snap; isGone = true;        // purged after a delete: nothing left to restore
  } else if (gone(f)) {
    skipped.push({ id: p.parentId, why: 'meeting could not be re-read' }); return;   // deleted since: its cancel trigger handles it
  } else {
    readFailed(p, 'meeting could not be re-read'); return;
  }
  const u = Date.parse(meeting.updated || '');
  const seen = seenStore[p.parentId];
  if (!isGone && isFinite(u) && seen && u < seen.u) {
    skipped.push({ id: p.parentId, why: 'meeting read is older than one already acted on' }); return;
  }
  const cancelled = isGone || meeting.status === 'cancelled';
  const desired = cancelled ? [] : crDesiredBuffers(meeting, rules, nearby);
  let existing;
  if (dryRun) {
    existing = fromForm ? [] : (store.c2DryRun[p.parentId] && store.c2DryRun[p.parentId].buffers) || [];
  } else {
    const resp = existingResponses[idx] || {};
    // A failed or malformed query must never read as "no buffers": that would
    // add duplicates or mistake C2's own buffer for a hand-deleted one.
    if (!Array.isArray(resp.items)) { readFailed(p, 'buffer query failed'); return; }
    existing = resp.items;
  }
  // A meeting that has already ended gets no new buffers (an RSVP, notes or an
  // attachment can update it afterwards); one that has buffers still takes them along.
  const tm = crEventMs(meeting);
  if (tm && tm.e <= now && !existing.length) {
    skipped.push({ id: p.parentId, why: 'meeting already over' }); return;
  }
  const plan = crPlanBuffers(p.parentId, desired, existing,
    { snap, fresh: isGone ? null : meeting, live: !dryRun, cancelled, gone: isGone, now });
  // Neighbours (v2): re-plan the nearest meetings before and after when this
  // one's place, deletion or buffer minutes changed since C2 last planned it.
  // A meeting C2 has never seen (every meeting on the first live run) is only
  // recorded: nudging on first sight would set off a chain of writes across the
  // day. Live, a changed span is recorded only after its nudges succeed (Remember
  // Span), so a failed nudge is retried on the next run.
  let nudges = [];
  let spanUpdate = null;
  try {
    const tn = crEventMs(meeting) || crEventMs(snap);
    const nd = cancelled ? { before: { min: 0 }, after: { min: 0 } } : crBufferNeeds(meeting, rules);
    const mirror = !cancelled && crIsMirrorCopy(meeting, nearby);
    if (tn && !mirror) {
      const key = [tn.s, tn.e, cancelled ? 'x' : '', nd.before.min, nd.after.min].join('|');
      const prev = spanStore[p.parentId];
      spanUpdate = { id: p.parentId, k: key, s: tn.s, e: tn.e, x: tn.e + 30 * 86400000 };
      if (prev && prev.k !== key) {
        const seen = {};
        for (const sp of [tn, { s: prev.s, e: prev.e }]) {
          if (!isFinite(sp.s)) continue;
          for (const nb of crNeighbours(sp, nearby, rules, p.parentId)) if (!seen[nb.id]) { seen[nb.id] = true; nudges.push(nb); }
        }
      }
      if (dryRun || !nudges.length) spanStore[p.parentId] = { k: key, s: tn.s, e: tn.e, x: spanUpdate.x };
    }
  } catch (e) { nudges = []; }
  const nudgeActions = nudges.map(nb => ({ op: 'nudge', parentId: nb.id, side: '', bufferId: '', body: null,
    unmarkBody: null, stampBody: tagStamp, spanUpdate, nudgeCount: nudges.length,
    line: '• re-check the buffers of the next meeting: *' + nb.title + '*' }));
  if (!dryRun) actions.push(...nudgeActions);
  refusedAll.push(...plan.refused);
  if (!dryRun && isFinite(u)) {
    seenStore[p.parentId] = { u: Math.max(u, (seen && seen.u) || 0), x: now + 30 * 86400000 };
  }
  if (dryRun) {
    if (desired.length) {
      store.c2DryRun[p.parentId] = { expires: desired[desired.length - 1].e + 2 * 86400000, buffers: desired.map(d => ({
        id: 'dryrun-' + p.parentId + '-' + d.side, summary: d.summary,
        start: { dateTime: new Date(d.s).toISOString() }, end: { dateTime: new Date(d.e).toISOString() },
        extendedProperties: { private: { aosBufferOwner: CR_BUFFER_OWNER, aosBufferParent: p.parentId, aosBufferSide: d.side, aosBufferFor: d.forTitle, aosBufferPlace: d.place || '' } }
      })) };
    } else {
      delete store.c2DryRun[p.parentId];
    }
  }
  if (!plan.actions.length) {
    delete loopStore[p.parentId];
    if (dryRun && nudges.length) dm.push('*' + String(meeting.summary || '(no title)') + '*\n' +
      nudges.map(nb => '• would re-check the buffers of *' + nb.title + '*').join('\n'));
    return;
  }
  const title = meeting.summary || (existing[0] && String(crPriv(existing[0]).aosBufferFor || existing[0].summary || '').replace(/^Buffer: /, '')) || '(deleted meeting)';
  const t = crEventMs(meeting);
  if (!dryRun) {
    const l = loopStore[p.parentId];
    const n = l && now - l.t < LOOP_WINDOW_MS ? l.n + 1 : 1;
    loopStore[p.parentId] = { n, t: now };
    if (n > LOOP_MAX) {
      if (n === LOOP_MAX + 1) {
        actions.push({ op: 'notify', parentId: p.parentId, side: '', bufferId: '', body: null, unmarkBody: null,
          stampBody: null, line: ':warning: *[C2] Calendar Buffers* stopped changing the buffers of *' + title +
          '*: they changed ' + LOOP_MAX + ' times in 10 minutes, so they may now be at the wrong time. ' +
          'It tries again after the next change in 10 minutes or more. ' +
          'Check the meeting and its Buffer events.' });
      }
      skipped.push({ id: p.parentId, why: 'loop breaker' });
      return;
    }
  }
  const lines = plan.actions.map(a => crActionLine(a, rules)).filter(Boolean);
  if (lines.length) {
    dm.push('*' + title + '*' + (t ? ', ' + crFmtWhen(t.s, rules) : '') +
      (cancelled ? ' (meeting deleted)' : '') + '\n' + lines.join('\n') +
      (desired.some(d => d.trimmed) ? '\n   (shortened to avoid another meeting)' : '') +
      desired.reduce((acc, d) => acc.concat(d.notes || []), []).map(n => '\n   :warning: ' + n).join('') +
      (dryRun && nudges.length ? '\n' + nudges.map(nb => '• would re-check the buffers of *' + nb.title + '*').join('\n') : ''));
  }
  for (const a of plan.actions) {
    let body = null;
    if (a.op === 'tag') body = crTagBody(a.tags);
    else if (a.op === 'create' || a.op === 'move') body = crBufferBody(p.parentId, a, fromForm ? stamp : '');
    const op = isGone && a.op === 'delete' ? 'purge' : a.op;   // purge: no meeting left to stamp
    actions.push({ op, parentId: p.parentId, side: a.side, bufferId: a.bufferId || '',
      line: crActionLine(a, rules), body,
      // retire: cleared on the meeting before the delete runs.
      unmarkBody: a.op === 'retire' ? crTagBody({ ['aosBufferMade_' + a.side]: '' }) : null,
      // move / delete: a meeting write afterwards, so C2 runs once more on the
      // current meeting (gone meetings have nothing to write to).
      stampBody: op === 'move' || op === 'delete' ? tagStamp : null });
  }
});

// The list for approval, in calendar order, and one report of what a live run adds.
if (fromForm) {
  const n = dm.length;
  const intro = dryRun
    ? '<@U09M2QMJACF> :clipboard: *[C2] Calendar Buffers: the list to approve.* Nothing was written. Going live would give ' + n + ' meeting' + (n === 1 ? '' : 's') + ' these buffers:'
    : ':clipboard: *[C2] Calendar Buffers* checked the upcoming meetings and is making these changes to ' + n + ':';
  const text = n ? intro + '\n\n' + dm.join('\n\n') : ':clipboard: *[C2] Calendar Buffers* checked the upcoming meetings. Nothing to change.';
  if (!dryRun || !n) {
    actions.push({ op: 'notify', parentId: '', side: '', bufferId: '', body: null, unmarkBody: null, stampBody: null, line: text });
  }
  return [{ json: { dryRun, actions, anyChanges: true, refused: refusedAll, skipped, tableDm, anyTableDm: !!tableDm, dmText: text } }];
}

const head = dryRun
  ? ':test_tube: *[C2] Calendar Buffers, dry run.* Nothing was written. These are the changes it would make:'
  : ':calendar: *[C2] Calendar Buffers* made these changes:';
return [{ json: {
  // Dry run: a DM with only "would re-check" lines still counts as a change.
  dryRun, actions, anyChanges: actions.length > 0 || (dryRun && dm.length > 0), refused: refusedAll, skipped,
  tableDm, anyTableDm: !!tableDm,
  dmText: dm.length ? head + '\n\n' + dm.join('\n\n') : ''
} }];
