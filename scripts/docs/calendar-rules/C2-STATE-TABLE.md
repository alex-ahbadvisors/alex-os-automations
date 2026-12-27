# [C2] Calendar Buffers: state table

Written in fix rounds 6 and 7 of the calendar-rules build (2026-12-17) and shipped with C2. Rows S46–S54 were added with v2 (2026-12-25: meeting types from colour, a saved type or a conference window; DEFAULT; travel; flights). v2 changes only what a meeting's buffers should be; how C2 finds, tags, moves and deletes them is unchanged, so S01–S45 still hold. Exceptions, from the 12/25 review round: S29 and S33 now use the Mastercard daily (strict 0/0) as the "type without buffers", because a Check-in with a guest now gets the DEFAULT; S43 no longer writes a before-buffer that is already over; L4 is closed by S57. Rows S55–S61 come from that round. The writers are now eleven (**Nudge Neighbour** added), each with its own failure DM. This is one adversarial pass over the C2 state machine: `n8n/code-nodes/c2-*.js`, the buffer functions in `calendar-rules-engine.js`, and the wiring in `n8n-workflows/c2-calendar-buffers.json`. Each row names the test that proves it. The tests are in `scripts/tests/test_calendar_rules.py`: `test_c2_state_table` checks start with the row id, and the other functions are named in the row. The suite runs the shipped Code-node JavaScript against a simulated Google Calendar. In that simulation, Google assigns ids, PATCH merges private properties, and the meeting's trigger copy and re-read are taken in the workflow's order.

## State

All buffer state is in the calendar. In live mode n8n keeps only two guards per meeting: the newest `updated` time it acted on, and a loop counter. Losing either (a failed execution) loses no state. Dry run keeps only its preview memory.

**What C2 plans from.** It plans from the meeting re-read after the buffer query (**Get Meeting**): its time, title, type and whether it is deleted. It never plans from the trigger's copy, which is used only as the "before the query" read of the meeting's tags. C2 skips a meeting when:

- the re-read fails;
- the re-read is older than one C2 already acted on;
- a live trigger gets a 404.

A cancel trigger that gets a 404 or 410 means the meeting is purged: its buffers are deleted with no meeting writes. The nearby-events window (**Plan Window**) also comes from the re-read.

**Every write chain ends with a write to the meeting.** Create is followed by Mark, Retire starts with Unmark, and Tag is itself a meeting write. Move and duplicate Delete are followed by a timestamp tag (`aosBufferSync`), written by **Stamp After Move** and **Stamp After Delete**. That update triggers one more C2 run, which re-plans from the meeting as it is then. If two runs overlapped and the older plan wrote last, that run corrects it. A loop breaker stops a meeting after four changing runs within ten minutes and DMs Kendra once.

| Where | Key | Meaning |
|---|---|---|
| Buffer | `aosBufferOwner` = `c2-calendar-buffers`, `aosBufferParent` = meeting id, `aosBufferSide` = before / after | How C2 finds a meeting's buffers (`privateExtendedProperty` query). Anything without these tags for this meeting is refused. |
| Meeting | `aosBufferMade_<side>` | Id of the buffer C2 made for that side. Written after a create (**Mark Buffer Made**), cleared before C2 deletes that side (**Unmark Buffer Made**), repaired by **Tag Meeting** when it names no live buffer. |
| Meeting | `aosBufferSuppressed_<side>` = `1` | A buffer C2 made was deleted by someone else. C2 never creates that side again for this meeting. |
| Meeting | `aosBufferSync` | Time of C2's last move or duplicate delete on this meeting. Its only job is to trigger the check run. |

**Hand-delete rule.** A side is newly suppressed only when all three hold:

- the trigger's copy of the meeting names Made buffer X for that side;
- a re-read of the meeting taken after the buffer query (**Get Meeting**) names the same X;
- the query finds no buffer on that side.

**Write order and failure.** A retire clears Made before it deletes, and a create sets Made after the buffer exists. Every write retries three times and then continues on error:

- the step that depends on a failed write is skipped (Mark after Create, Delete Retired after Unmark);
- the failure is sent to Kendra as a DM (each of the ten writers has its own **DM Kendra (<writer> Failed)** node).

## Invariants

| Id | Invariant | Test |
|---|---|---|
| I1 | A Made tag never names a buffer that C2 deleted. | `S21 … no Made tag names a deleted buffer`. This is checked after every failing write of every multi-write plan, under both failure models and in both orders. |
| I2 | A side is suppressed only after a hand delete. | `c2_ok(... nothing suppressed)` in S01–S10, S18, S21–S24, S32 and S33, plus the race checks in `test_preclose_round4` |
| I3 | At most one buffer per side after one clean-up pass. | S15, S16 and S18 |
| I4 | C2 never moves or deletes an event that lacks its tags for this meeting. | S20 |
| I5 | Dry run writes nothing, and anything but the exact word `false` stays dry. | S27 |
| I6 | Buffers follow the meeting as it is now, whatever order triggers arrive in. | S34–S38 |

## Transitions

"Before" and "after" are the two buffer sides. *Retire* means: clear Made, then delete.

| Id | Situation | C2 writes, in order | End state | Test |
|---|---|---|---|---|
| S01 | New meeting of a buffered type, room on both sides | Create ×2, then Mark ×2 | One buffer per side, Made names each | `S01 …` |
| S02 | Re-trigger with no change, including the update C2's own tag write causes | none | unchanged | `S02 …` |
| S03 | Meeting moved; there is room at the new time | Move ×2 | Buffers at the new time | `S03 …` |
| S04 | Meeting renamed | Move ×2 (title only) | Buffers retitled "Buffer: <new title>" | `S04 …` |
| S05 | Another meeting cuts into a buffer window | Create, trimmed to the free gap | Shortened buffer | `S05 …` |
| S06 | Gap on one side shrinks below 5 min | Retire on that side | That side empty, Made cleared; other side kept | `S06 …` |
| S07 | That gap reopens | Create and Mark on that side | Both sides back, nothing suppressed | `S07 …` |
| S08 | Meeting deleted | Retire ×2 (tags cleared on the cancelled meeting) | No buffers, no Made tags | `S08 …` |
| S09 | Deleted meeting restored (**round-5 blocker**) | Create ×2, then Mark ×2 | Both buffers back, nothing suppressed | `S09 …` (fails on the round-5 patch) |
| S10 | Deleted meeting restored at a new time | Create ×2, then Mark ×2 | Buffers at the new time | `S10 …` |
| S11 | Kendra deletes a buffer by hand | Tag Meeting (Suppressed). Live mode sends no DM for it (Kendra made the delete); the dry-run DM says "deleted by hand" | That side stays empty | `S11 …`; `test_preclose_round4` "a hand-deleted buffer is suppressed" |
| S12 | S11, then the meeting moves | Move (kept side only) | Suppressed side stays off | `S12 …` |
| S13 | S11, then the meeting is deleted and restored | Retire (kept side), then Create (that side only) | Suppressed side stays off; the other side is back | `S13 …` |
| S14 | Hand delete while that side's gap is closing, then the gap reopens | Tag Meeting (Suppressed) | Side stays off: Kendra's delete is honoured | `S14 …` |
| S15 | Two runs race (both query before either creates) | Both create, then one clean-up run deletes the extras | One buffer per side: the one Made names | `test_preclose_round4` "one dedupe pass removes the extra buffers, nothing else", "dedupe keeps the buffers the meeting's Made tags name" |
| S16 | A run queries before a racing create and re-reads after its Mark | Creates (no suppression), then one clean-up pass | One buffer per side | `test_preclose_round4` "a run that misses a racing create does not suppress", "interleaved race needs one dedupe pass" |
| S17 | A run triggered before C2's own retire queries after it | Creates (no suppression) | Buffers back | `test_preclose_round4` "C2's own retire never reads as a hand delete" |
| S18 | Duplicate buffers, and Made names neither of them | Tag Meeting (Made = survivor), Delete the extra | One buffer, Made repaired | `S18 …` |
| S19 | Tagged buffer with an unknown side | Delete | Removed | `S19 …` |
| S20 | Event with the right title but no tag, or a buffer of another meeting | none (listed as refused) | Untouched | `test_c2_live_never_touches_foreign_events` "live mode moves only its own marked buffer", "foreign events are refused, not touched" |
| S21 | A write fails in any multi-write plan: create, move, shrink, cancel, restore, or clean-up plus tag. Failure models: the execution stops at write *k*, or only write *k* fails and its dependent step is skipped. Orders: n8n node order and per-item order | Kendra DM for the failed write | I1 holds right after the failure; the meeting's next change converges in ≤ 2 runs to the right buffers with nothing suppressed | `S21 <plan>, write <k> fails (<model>, <order>) …` (about 500 checks), plus wiring checks `S21 <node> reports a failed write to Kendra` |
| S22 | Create succeeds, Mark fails | Next run: Tag Meeting (Made repaired), no new create | One buffer per side | `S22 …` |
| S23 | Meeting deleted, Unmark fails on one side | That buffer is kept (no Delete Retired), Kendra is DM'd | On restore, the kept buffer is reused and nothing is suppressed | `S23 …` |
| S24 | Meeting deleted, Delete Retired fails after Unmark | Buffer is kept with Made cleared, Kendra is DM'd | On restore, the kept buffer is reused (no duplicate) | `S24 …` |
| S25 | Buffer query fails or returns no `items` | The meeting is skipped; live, Kendra gets one "could not read" notice. Find Existing Buffers continues on error, so the other meetings in the poll still run | Unchanged; its next change re-plans | `test_preclose_round4` "a failed buffer query skips the meeting (S25) and tells Kendra once"; wiring check "S25 Find Existing Buffers continues on error" |
| S26 | The meeting re-read fails | The meeting is skipped (no plan from the trigger copy); live, Kendra gets one "could not read" notice, except on a 404/410 (deleted since; its cancel trigger handles it) | Unchanged; its next change re-plans | `test_preclose_round4` "no plan without the meeting re-read" |
| S27 | Dry run | DM only | Nothing written | `test_c2_dry_run_lunch` "only exactly 'false' goes live …"; `test_structure` "C2 dry-run branch only DMs"; `test_preclose_round4` "dry run keeps only its preview memory" |
| S28 | Two meetings in one poll, one of them deleted | Each meeting gets only its own actions | Paired correctly | `S28 …` |
| S29 | A strict 0/0 type (the Mastercard daily), a recurring-series master, or a Reclaim block | none | No buffers | `S29 …` |
| S30 | Trigger fired by a C2 buffer | none | No loop | `test_c2_trims_and_skips` "C2 ignores triggers from its own buffers" |
| S32 | Kendra moves a buffer by hand | On the meeting's next change: Move it back | Buffer at the computed time, not suppressed | `S32 …` |
| S33 | Meeting retitled to a type without buffers (strict 0/0), then back | Retire ×2, then Create ×2 | Buffers back, nothing suppressed | `S33 …` |
| S34 | An old move trigger is processed after a newer move | none: the plan comes from the re-read | Buffers stay at the newer time | `S34 …` (fails when planning from the trigger copy) |
| S35 | An old delete trigger is processed after the restore, whether or not C2 handled the delete first | none | The restored meeting keeps its buffers | `S35 …` ×2 (fails when planning from the trigger copy) |
| S36 | An old update trigger is processed after a newer delete | none | No buffers created for a deleted meeting | `S36 …` (fails when planning from the trigger copy) |
| S37 | The re-read is older than one C2 already acted on (replica lag) | The meeting is skipped | Unchanged | `S37 …` |
| S38 | Two runs overlap: A read the meeting before a move, B after. B writes first, A's stale moves land last | A's stamp triggers a check run, which moves the buffers again | Buffers at the current time | `S38 …` |
| S39 | Cancel trigger, and the meeting is purged (404/410) | Purge ×2 (plain deletes, no meeting writes); a 404 on a live trigger is skipped | No buffers | `S39 …` |
| S40 | Meeting moved to another day; the trigger copy shows the old day | The nearby window is read around the new day | Trimmed against the right day | `S40 …` |
| S41 | A meeting whose buffers change on every run (Kendra and C2 fighting, or a flapping sync) | Four changing runs, then one Kendra notice, then nothing for ten minutes | Stops | `S41 …` |
| S43 | A meeting that has already ended is updated (an RSVP, notes or an attachment added afterwards), or C2 goes live and an old meeting is touched | none if it has no buffers (skipped, "meeting already over"); a meeting with buffers is planned as usual, so a deleted one still retires them; a meeting in progress is planned as usual, except that a side whose buffer is already over is not created (v2) | No buffers in the past | `S43 …` (fails on the carried round-7 code); `7 a before-buffer that is already over is not written` |
| S46 | (v2) A meeting with no type and someone besides Alex invited | Create (after side only), then Mark | One 10-min "Buffer: <meeting>" after it (DEFAULT) | `S46 …` |
| S47 | (v2) No guest, Alex declined, Alex Time or a work block, the Mastercard daily (strict 0/0), or an all-day event | none | No default buffer | `S47 …` ×5 |
| S48 | (v2) The meeting's location is a street address or venue | Create ×2: one buffer per side, travel + type minutes, titled "Buffer: <meeting> (30 travel + 60)". A row with `travel_included` (lunch, coffee, conference) gets its own minutes only | One buffer per side; the same Made / Suppressed tags as before | `S48 …` |
| S49 | (v2) An address is added to a meeting that already has buffers | Move (the existing side grows and is retitled), Create (a side that was not wanted before) | Same buffer ids kept; nothing suppressed | `S49 …` |
| S50 | (v2) The meeting's colour changes to a type with other buffers | Move and Create, as for a type change by title | Buffers of the new type | `S50 …` |
| S51 | (v2) [C3] writes `aosMeetingType` on the meeting (Kendra picked a type in ClickUp) | That write triggers C2, which re-plans: Move / Retire as needed. The saved type beats colour and title | Buffers of the saved type | `S51 …` |
| S52 | (v2) A flight | Create ×2: before = travel to the departure airport + time there, after = 60 min. If an airport cannot be read: domestic and 75 min, and the DM carries a ⚠️ line | Two buffers | `S52 …` |
| S53 | (v2) The location is a video link, "Zoom" or a phone number | No travel; only the type's minutes | As for a meeting with no location | `S53 …` |
| S54 | (v2) A meeting with an outside guest inside an active Conferences window, at that city | Create ×2 of 30 min (CONFERENCE, travel included). With the Conferences table missing it is DEFAULT plus travel | Two buffers | `S54 …` ×2, and the wiring check |
| S55 | (review) Alex's own event (no guest besides him, rooms and his other addresses) | In person: Create ×2 of 30 min ("Buffer: X (travel)"). Otherwise none. BRADFORD keeps 0/30 with no travel. A solo "Lunch" gets no lunch buffer | Travel only | `2 …`, `b …` in `test_v2_review_fixes` |
| S56 | (review) Two meetings close together, each wanting buffers | The gap is split: the later meeting's before-buffer takes min(its size, gap), the earlier one's after-buffer the rest; both meetings compute the same split | Buffers meet, never overlap | `4 a 45-min gap is split …`, `4 a gap smaller …` |
| S57 | (review, closes L4) A meeting is created, moved, retyped or deleted next to meetings with buffers | Nudge Neighbour: a timestamp tag on the nearest meeting before and after (same day or within 2 h, at the old and new place), which triggers their own C2 run. Only when the meeting's place, deletion or buffer minutes changed since C2 last planned it, so a nudged neighbour does not nudge back | Neighbours re-planned from the calendar | `5 …` |
| S58 | (review) A double-booking over the start or end of the meeting | That side gets no buffer | No buffer overlaps a meeting | `4 a double-booking …` |
| S59 | (review) Connecting flights | The layover is shared as in S56, the next departure first | No overlap in the layover | `4 connecting flights …` |
| S60 | (review) A Vimcal mirror copy (same title, start and end as another live event) | The copy with guests, else the oldest, gets buffers; the others none (an existing buffer on a copy is retired) | One set of buffers per meeting | `6 …` |
| S61 | (review) The Calendar Rules table lacks a required row or column, or has a bad colour number; a Conferences row cannot be read | Seed values fill the gap; Kendra gets one DM a day (C1 and C2) | Unchanged behaviour | `15 …`, `16 …`, `9 a Conferences row …` |

## Known limits (accepted, documented)

| Id | Limit | Why it is accepted | Test |
|---|---|---|---|
| S31 | If Mark fails after a create and Kendra deletes that buffer before the meeting changes again, the buffer comes back. Its Made tag never landed, so C2 cannot tell her delete apart. | It needs two failures in a row, the outcome is one extra buffer she can delete again, and Kendra is DM'd about the failed Mark. | `S31 …` |
| L1 | A failed write is retried only on the meeting's next change. Nothing re-triggers a deleted meeting that stays deleted. | Kendra is DM'd with the buffer to delete by hand. The calendar stays consistent (I1). | S21, S23 and S24 wiring checks |
| L2 | A suppressed side returns only if the meeting is re-created. | This is intended: Kendra deleted the buffer. | S11–S14 |
| L3 | Each tag write updates the meeting, so C1, C2 and R2d each run once more on it. | C2 then plans nothing (S02) and C1 does not repeat a flag. R2d updates its existing task and may post its Slack note again for a meeting already in conflict. | S02 |
| S42 | A delayed trigger whose copy predates the Made tag can't see a hand delete, so that buffer comes back. | It needs a delayed trigger and a hand delete in the same minute. The cost is one extra buffer. | `S42 …` |
| L4 | Closed in v2 by S57 for the nearest neighbour on each side (same day or within 2 h). A meeting moved more than three days away does not re-plan the neighbours at its old place. | The old neighbours' buffers keep their old trim until they change; they never overlap a meeting (S58). | `5 a moved meeting re-plans …` |
| L7 | (v2) The split in S56 reserves the next meeting's before-buffer even if Kendra deleted it by hand (suppressed). | The earlier meeting's after-buffer is shorter than it could be; nothing overlaps. | (documented) |
| S44 | If Google's Duplicate copies a meeting's private properties, the copy carries the original's Made tags. They name buffers the copy's query cannot find, so both sides of the copy read as hand-deleted and stay off. | Whether Duplicate copies private properties is unverified. The live check (Part D, Step D2, step 6) tests it, and a fix (tags that name their own meeting) follows only if it does. The cost is a copy without buffers. | `S44 …` |
| S45 | Two runs deleting the same buffer get a 410 on the second DELETE, which DMs Kendra a false "could not finish". Example: a meeting created and edited within one poll fires both the Created and Updated triggers, the two runs each create buffers (S15), and both clean-up runs delete the same extra. | n8n's Updated trigger skips events whose created and updated times match, and deletes reach only the Cancelled trigger, so this needs a create and an edit in the same minute. The calendar stays right (I1); the DM is noise. | S15 race tests; S21 wiring checks |
| L5 | A failed **Get Calendar Rules** or **Get Nearby Events** read (after three tries) stops that execution. Every meeting in that poll is re-planned only on its next change, and Kendra is not told: the failure shows only in C2's Executions list. | No write has happened at that point, so the calendar stays consistent. Both reads run once per poll, not per meeting. | (wiring: neither node continues on error) |
| L6 | Rescheduling a whole recurring series can give its instances new ids. The old instances' buffers are then left with no live parent, and nothing cleans them up. | Series masters get no buffers (S29) and readouts, lunches and coffees are almost always one-offs. Kendra deletes stray buffers by searching "Buffer:". | (documented) |

## Unverified until the live check

- The `privateExtendedProperty` query.
- That a PATCH to an event's private properties merges keys rather than replacing them.
- That a PATCH is accepted on a **deleted** (cancelled) meeting. Google documents that deleted events keep their details so they can be restored, and patching deleted events is reported to work. If the PATCH is refused, S23 applies: the buffer is kept and Kendra is DM'd.
- That clearing a Made tag by writing an empty string (`""`, not `null`) persists on a deleted meeting. If Google accepted the PATCH but dropped the change, restoring the meeting would suppress both sides. Step 5 of the live check (restore from Trash) shows exactly this: the after buffer must come back.
- (v2) That the n8n Google Calendar node (**Get Nearby Events**, and C1's reads) returns each event's `colorId` and `extendedProperties.private`. The HTTP reads (**Get Meeting**, the triggers' raw events) are the Google API's own format and do. If the node drops them, a colour or a saved type is still seen on the meeting itself, but a neighbour typed only by colour is classified by title when buffers are trimmed against it.
- (v2) That a PATCH writing `aosMeetingType` ([C3]) leaves C2's Made / Suppressed tags in place (the same merge as above).

`TEST-PLAN.md` Part D, Step D2 ("First live check") proves each one in its own step: the tag search (step 2), the merge (step 3) and the PATCH on a deleted meeting, including the empty-string clear (step 4, then restore from Trash in step 5). Step 6 settles S44.
