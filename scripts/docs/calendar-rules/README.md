# Calendar rules in n8n (replaces Reclaim)

Built 2026-12-16 from the rulebook agreed in "AHB | Calendar Management" (Circleback `4vRzXDq5DS84d1qZzQCGI`); plan: `~/alex-os-outbox/2026-12-16-kendra-calendar/2026-12-16-CALENDAR-AUTOMATION-PLAN.md`.

## What is where

| Piece | File | Writes to the calendar? |
|---|---|---|
| Rules table seed (18 rows, 24 columns, 5 KB) | `n8n/calendar-rules/calendar-rules-seed.csv` | no |
| Conferences table seed (v2) | `n8n/calendar-rules/conferences-seed.csv` | no |
| `[C3] Meeting Type Sync` (v2) | `n8n-workflows/c3-meeting-type-sync.json` | only when `Meeting_Type_Sync_Apply` = `true`, and only the private property `aosMeetingType` |
| `[C1] Calendar Rule Check` | `n8n-workflows/c1-calendar-rule-check.json` | no, read-only |
| `[C2] Calendar Buffers` | `n8n-workflows/c2-calendar-buffers.json` | only when `Calendar_Buffers_Dry_Run` = `false`, and only its own tagged events |
| `[R2c]` slot selection | `n8n-workflows/r2c-scheduling-draft-assistant.json` | no |
| `[8]` brief line | `n8n-workflows/8-daily-brief.json` | no |
| `[R2d]` ignores C2 buffers | `n8n-workflows/r2d-detect-conflicting-events.json` (two inserts) | no |
| C2 state table (every transition, with its test) | `scripts/docs/calendar-rules/C2-STATE-TABLE.md` | — |
| Shared logic (one copy) | `n8n/code-nodes/calendar-rules-engine.js` + one wrapper per Code node | — |
| Generator | `scripts/build-calendar-workflows.py` | — |
| Tests (1,529 checks, hermetic) | `scripts/tests/test_calendar_rules.py` | — |
| Kendra's note / Alex's test plan | `HOW-TO-EDIT-A-RULE.md`, `TEST-PLAN.md` here | — |

Edit the `.js` files, run `python3 scripts/build-calendar-workflows.py`, then `python3 scripts/tests/test_calendar_rules.py`. Never edit the Code nodes in n8n; the test fails if the JSON and the `.js` drift.

## v2 (2026-12-25): types without title words, travel, flights

Alex's 12/25 decisions (`~/alex-os-outbox/2026-12-25-reclaim-retirement/2026-12-25-reclaim-retirement-plan.md`, last two sections), plus two design changes from n8n-ops the same day (types are set in ClickUp, not Slack; a Conferences table).

- **Where the type comes from, most specific first:** the private property `aosMeetingType` (an exact rule_id, written by [C3] from the ClickUp agenda task's "Meeting type" field), the event's Google colour (`color_ids` column), a flight (recognised from the title), title keywords, an active Conferences window, then `DEFAULT`. One function, `crClassify`, so C1, C2 and R2c agree.
- **DEFAULT (0/10)** only for real meetings: someone besides Alex invited, timed, busy, not declined, not Out of office or Focus time. Alex's blocks, Reclaim blocks, C2's buffers and anything strict 0/0 never get it (they are typed, or filtered out first).
- **New and changed rows:** STEERCO 30/60 (new), READOUT 30/60 (was 30/15), CONFERENCE 30/30 (new), DEFAULT 0/10, FLIGHT (60 after landing), TRAVEL 30/30. The special rows DEFAULT, FLIGHT and TRAVEL are found by rule_id, so `active` = `false` switches each off.
- **Travel and type are one buffer per side** (`crBufferNeeds`): its length is the type's minutes plus travel, and its title says which ("Buffer: Acme steerco (30 travel + 60)"). This fits C2's model exactly: still two sides, the same Made / Suppressed tags, no new state. A hand-deleted side stays off, travel included. The alternative, separate travel events, would have doubled the sides and the state table for no gain Kendra can see.
- **`travel_included`** (new column): rows whose buffer already covers getting there get no extra travel. Set for Lunch, Coffee and Gotham coffee (the 12/16 rules: "Gotham: no travel time; 15/15" implies the 30/45 includes travel) and Conference (30/30 is the time between CES venues; stacking 30 travel on it would allow one meeting every two hours). This is a builder assumption; Kendra can flip it per row.
- **In person** (`crIsInPerson`): a street address, ordinal street ("48th Street"), state + ZIP, UK postcode or a named kind of venue; never with a video link, "Zoom/Meet/Teams/Webex", a phone number or a web address. When in doubt, not in person.
- **Flights** (`crFlightInfo`): "flight" or ✈ in the title plus a flight number, a route ("JFK to LAS"), "Flight to <place>" or an airport location; or a flight number plus a route. Formats checked against Alex's real January events (Vimcal: "✈️ Flight DL 607 | JFK to LAS", "✈️ Flight | JFK to SCL | LA0533"; Gmail/Reclaim sync: "Flight to San Antonio (DL 1166)" with location "Kennedy Intl JFK"). Departure airport from the route or the location; arrival from the route or the "to" place (codes, or names such as Kennedy, San Antonio, Vegas). An unreadable airport means domestic and 75 min, flagged in the buffer title and the DM.
- **Conferences table** (`Conferences_Table_Id`): a meeting inside an active window, with an attendee outside ahbadvisors.com, whose location names the city or the conference, is CONFERENCE. A saved type, a colour or a title keyword wins. The table is optional: a missing variable or failed read means no windows.
- **R2c pads every busy event by at least its full C2 buffer** (type + travel, or airport time), so it never offers a time inside a buffer C2 will write. A proposal's own buffer is still enforced only for strict types, as in v1 (C2 trims a non-strict buffer to the free gap; it never makes a clash). R2c cannot know a proposal's address, so it adds no travel for the proposal itself.
- **[C3] Meeting Type Sync** replaces the Slack morning list: every 15 minutes it copies the ClickUp agenda task's "Meeting type" onto its event as `aosMeetingType`, only when different, and only that key. Plan only until `Meeting_Type_Sync_Apply` = `true`. Kendra's ClickUp view "Needs a meeting type" lists every agenda task in the next 14 days with no type. The Slack list's code stays in `c1-untyped-list.js`, off (`INCLUDE_UNTYPED_DM` in the generator).
- **C1 is unchanged in what it flags.** DEFAULT, CONFERENCE, FLIGHT and TRAVEL have no day, window or strict buffer rules, so they add no flags; STEERCO and READOUT (strict) do. C1 does not flag a meeting booked into another meeting's travel time (follow-up if wanted).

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
- **R2c padding**: rows marked `strict_buffers` = `true` set their own clear time (Mastercard daily 0/0, readout 30/60); every other busy event keeps the old 15 minutes either side, and v2 raises either side to the event's full C2 buffer when that is longer. If the rules table can't be read, R2c falls back to the old weekday 10–6 grid instead of failing.
- **Classification** (v1) was by whole-word title keyword (plural allowed), location-specific rows first (Coffee at Gotham beats Coffee), then priority. One type per event. v2 puts the saved type, colour and flight checks before it (see above).

## Known limits (v1)

- (v2) Clearing the ClickUp "Meeting type" field leaves the last type on the event; pick Regular instead. Writing the type from Slack buttons is a follow-up.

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
