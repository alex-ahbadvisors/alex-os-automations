# Calendar rules in n8n (replaces Reclaim)

Built 2026-12-16 from the rulebook agreed in "AHB | Calendar Management" (Circleback `4vRzXDq5DS84d1qZzQCGI`); plan: `~/alex-os-outbox/2026-12-16-kendra-calendar/2026-12-16-CALENDAR-AUTOMATION-PLAN.md`.

## What is where

| Piece | File | Writes to the calendar? |
|---|---|---|
| Rules table seed (13 rows, 22 columns, 3 KB) | `n8n/calendar-rules/calendar-rules-seed.csv` | no |
| `[C1] Calendar Rule Check` | `n8n-workflows/c1-calendar-rule-check.json` | no, read-only |
| `[C2] Calendar Buffers` | `n8n-workflows/c2-calendar-buffers.json` | only when `Calendar_Buffers_Dry_Run` = `false`, and only its own tagged events |
| `[R2c]` slot selection | `n8n-workflows/r2c-scheduling-draft-assistant.json` | no |
| `[8]` brief line | `n8n-workflows/8-daily-brief.json` | no |
| `[R2d]` ignores C2 buffers | `n8n-workflows/r2d-detect-conflicting-events.json` (two inserts) | no |
| C2 state table (every transition, with its test) | `scripts/docs/calendar-rules/C2-STATE-TABLE.md` | — |
| Shared logic (one copy) | `n8n/code-nodes/calendar-rules-engine.js` + one wrapper per Code node | — |
| Generator | `scripts/build-calendar-workflows.py` | — |
| Tests (961 checks, hermetic) | `scripts/tests/test_calendar_rules.py` | — |
| Kendra's note / Alex's test plan | `HOW-TO-EDIT-A-RULE.md`, `TEST-PLAN.md` here | — |

Edit the `.js` files, run `python3 scripts/build-calendar-workflows.py`, then `python3 scripts/tests/test_calendar_rules.py`. Never edit the Code nodes in n8n; the test fails if the JSON and the `.js` drift.

## Design decisions

- **Deterministic, no model nodes in C1 or C2.** R2c keeps its existing extract model and gains one output field (meeting type, Europe yes/no), because the day rules need a type. No new model node was added anywhere, so `$vars.Model_Classify` is not used.
- **Precedence is the `priority` column, lower wins** (plan Q2): 1 client commitments (Mastercard daily) · 3 readouts and kickoffs · 4 regular meetings · 5 BD, intros, Europe · 6 blocks that give way (work blocks, Alex Time). C1 never treats a priority-6 block as a buffer break; R2c avoids them first and uses them only if fewer than three clean times exist, except for Europe, where Alex gives up work blocks outright.
- **R2c never offers a time C1 would flag.** The slot engine applies every rule C1 checks as a hard filter: allowed days, the type's start window, minimum length, strict buffers (each side cleared by the larger of the two meetings' requirements, never their sum), the important-meeting gap, not-same-day pairs and client vs BD days. If fewer than three times survive, the EA summary says so; R2c no longer fills up with off-rule days. Kendra books an exception by hand (a client's only available time). Both C1 and R2c ignore Reclaim task blocks ("Only you can see this Task's event details."). `test_preclose_round3` in the test suite checks this parity across every seed type.
- **Double-bookings stay with `[R2d]`.** C1 skips overlaps so Kendra is not told twice.
- **No logs in Data Tables** (n8n storage is near its cap). C1's "already told Kendra" memory and C2's dry-run memory live in workflow static data and are pruned two days after each event.
- **C2 safety.** It only moves or deletes events whose `extendedProperties.private` carry `aosBufferOwner = c2-calendar-buffers` and `aosBufferParent = <the meeting's id>`; anything else is listed as refused. Both C1 and C2 ignore triggers from buffer events, so buffers never loop. Dry run is the default: any value of `Calendar_Buffers_Dry_Run` other than the word `false`, or a missing variable, keeps it dry.
- **Buffer state lives in the calendar, not in n8n.** Google assigns buffer ids. C2 finds a meeting's buffers with a `privateExtendedProperty` query on their tags (owner, meeting id, side) and makes a create safe to repeat by querying before it creates; if two runs race, the extra buffer is deleted on the next run (one clean-up pass). The meeting carries two tags per side: `aosBufferMade_<side>`, the id of the buffer C2 made, and `aosBufferSuppressed_<side>`, set to `1` when that buffer is found deleted by someone else. A suppressed side is never added back, which is what Kendra wants when she deletes a buffer. To tell her delete from C2's own, C2 clears the Made tag before it deletes a buffer it no longer wants (a closed gap, a type change or a deleted meeting, which may later be restored), and treats a buffer as hand-deleted only when the meeting's Made tag, read both before and after the buffer query, names a buffer the query no longer finds. Every calendar write continues on error: a write that fails after three tries skips only the step that depends on it (no Made tag after a failed create; no delete after a failed tag clear, so the buffer is kept) and DMs Kendra. A failed or half-finished run therefore loses nothing: the meeting's next change re-plans from the calendar. C2 plans only from the meeting as it reads it again after the buffer query, never from the trigger's copy, so a delayed or out-of-order trigger (an old move, an old delete processed after a restore) cannot undo a newer change; it skips a meeting it cannot re-read, or whose re-read is older than one it already acted on. Every write chain ends with a write to the meeting (moves and duplicate deletes add a timestamp tag), which triggers one more C2 run that re-plans from the current meeting; if two runs overlapped and the older plan wrote last, that run puts the buffers right. A loop breaker stops after four changing runs on one meeting within ten minutes and DMs Kendra once. A suppressed side comes back only if the meeting is re-created. The full state table, with a test per row, is [`C2-STATE-TABLE.md`](C2-STATE-TABLE.md) in this folder. Writing a tag updates the meeting, so C1, C2 and R2d each run once more on it; C1 does not repeat a flag, C2 finds nothing to do, and R2d updates its existing conflict task (it may post its Slack note again for a meeting that already conflicts).
- **R2d skips C2's buffers** (patched here), or every buffer would raise a "Scheduling Conflicts" task once C2 is live.
- **Reclaim filter** uses the same exact strings R2c and R2d used before ("This AI-powered event was created by Reclaim.ai", "This event was created by Reclaim", titles containing "decompress", and the bare title "Travel"). A real meeting that only mentions Reclaim stays busy.
- **R2c padding**: rows marked `strict_buffers` = `true` set their own clear time (Mastercard daily 0/0, readout 30/15); every other busy event keeps the old 15 minutes either side. If the rules table can't be read, R2c falls back to the old weekday 10–6 grid instead of failing.
- **Classification** is by whole-word title keyword (plural allowed), location-specific rows first (Coffee at Gotham beats Coffee), then priority. One type per event.

## Known limits (v1)

- A buffer is re-planned only when its own meeting changes. If a neighbour is later booked into the buffer window, C1 flags it; the buffer is not trimmed until the meeting itself moves.
- C2 adds no buffers to a meeting that has already ended (an RSVP or notes added afterwards would otherwise put buffers in the past); a meeting that already has buffers still takes them along. If C2 cannot read a meeting or its buffers, it skips that meeting and DMs Kendra once; if it cannot read the rules table or the nearby events, that run stops and shows red in C2's Executions (state table L5).
- Recurring-series masters are skipped by C1 and C2; individual instances are handled. Readouts, lunches and coffees are almost always one-offs.
- B4 ("the meeting before an important one should need little prep") and the E1–E4 exceptions are judgment calls. They appear as exception text in the flag, not as automated checks.
- Rules not yet decided by Alex use the plan's defaults and say so in the `exceptions` column: Q3 (BD/intro 15 after), Q4 (BD on Mondays), Q5 (Gotham coffee 15/15).
- Data Table nodes reference the table through `$vars.Calendar_Rules_Table_Id`. If the n8n version does not accept an expression there, open each of the four "Get Calendar Rules" nodes and pick the table from the list.

## Vimcal MCP: not added to R2c

Asked: can n8n's MCP Client node reach `https://mcp.vimcal.com/mcp` (OAuth), and if so add an optional "Generate Slots link" step to R2c.

Finding, 2026-12-16: **probably yes, but not proven, so the step is left out.**
- n8n side: n8n Cloud's MCP Client and MCP Client Tool nodes support OAuth2 with automatic client registration (DCR) since n8n 1.119 ([n8n MCP credentials](https://docs.n8n.io/integrations/builtin/credentials/mcp), [MCP Client node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.mcpclient)). The standalone MCP Client node calls a tool without an AI agent, so a Slots step can stay deterministic.
- Vimcal side: Vimcal documents "set up a custom connection to Vimcal with this URL" for any MCP client ([Vimcal MCP](https://docs.vimcal.com/advanced-features/mcp)), which implies standard MCP OAuth. It does not document its tool names or arguments.
- Not verified: the connection needs Alex's interactive Vimcal sign-in, which a build pane cannot do; the pane's network guard also blocks direct calls to `mcp.vimcal.com`. Known n8n DCR failure modes (redirect-URI mismatch, n8n issue 21791; PKCE servers, issue 22103) could bite.
- Shipping a node with guessed tool arguments would be a fabrication, so there is none.

**10-minute check for Alex** (no workflow changes): in n8n, add an **MCP Client** node to a scratch workflow, endpoint `https://mcp.vimcal.com/mcp`, authentication **MCP OAuth2**, create a credential with **Register Client Automatically** on, click **Connect my account** and sign in to Vimcal. If it connects, the node lists Vimcal's tools; send the list to a build pane and the Slots step becomes a small follow-up. If it fails, note the error. Either way, delete the scratch workflow.

## Follow-up PR (Reclaim references, not edited here)

After Reclaim is cancelled, these still name it. None breaks anything:
1. `n8n-workflows/8-daily-brief.json`: node **Reclaim Block Titles** (list should become `W: Work Block, P: ALEX TIME, Buffer:`), the `Format Calendar` fallback list and `isReclaim` flag, and the "Work blocks (Reclaim)" label in **Deterministic Assembly**.
2. alex-os `agents/chief-of-staff/jobs/executive-brief.md`: the "Capacity realism" paragraph says "Reclaim work blocks".
3. alex-os `docs/tech-stack-profiles.md`: the "Reclaim ↔ ClickUp Sync" section (says "Active"), the Google Calendar profile ("Reclaim is the scheduler"; "managed through Vimcal (UI) and Reclaim"), the Reclaim.ai profile ("actively managing"), and the Kendra triage and Alex view lines that mention Reclaim.
4. R2b, R2c, R2d filter Reclaim event text. Harmless after the cancellation; the new R2c engine already ignores C2 buffers by marker.
