# Calendar rules in n8n (replaces Reclaim)

Built 2026-12-16 from the rulebook agreed in "AHB | Calendar Management" (Circleback `4vRzXDq5DS84d1qZzQCGI`); plan: `~/alex-os-outbox/2026-12-16-kendra-calendar/2026-12-16-CALENDAR-AUTOMATION-PLAN.md`.

## What is where

| Piece | File | Writes to the calendar? |
|---|---|---|
| Rules table seed (13 rows, 22 columns, 3 KB) | `n8n/calendar-rules/calendar-rules-seed.csv` | no |
| `[C1] Calendar Rule Check` | `n8n-workflows/c1-calendar-rule-check.json` | no, read-only |
| `[R2c]` slot selection | `n8n-workflows/r2c-scheduling-draft-assistant.json` | no |
| `[8]` brief line | `n8n-workflows/8-daily-brief.json` | no |
| Shared logic (one copy) | `n8n/code-nodes/calendar-rules-engine.js` + one wrapper per Code node | — |
| Generator | `scripts/build-calendar-workflows.py` | — |
| Tests (123 checks, hermetic) | `scripts/tests/test_calendar_rules.py` | — |
| Kendra's note / Alex's test plan | `HOW-TO-EDIT-A-RULE.md`, `TEST-PLAN.md` here | — |

Edit the `.js` files, run `python3 scripts/build-calendar-workflows.py`, then `python3 scripts/tests/test_calendar_rules.py`. Never edit the Code nodes in n8n; the test fails if the JSON and the `.js` drift.

## Design decisions

- **Deterministic, no model nodes in C1.** R2c keeps its existing extract model and gains one output field (meeting type, Europe yes/no), because the day rules need a type. No new model node was added anywhere, so `$vars.Model_Classify` is not used.
- **Precedence is the `priority` column, lower wins** (plan Q2): 1 client commitments (Mastercard daily) · 3 readouts and kickoffs · 4 regular meetings · 5 BD, intros, Europe · 6 blocks that give way (work blocks, Alex Time). C1 never treats a priority-6 block as a buffer break; R2c avoids them first and uses them only if fewer than three clean times exist, except for Europe, where Alex gives up work blocks outright.
- **R2c never offers a time C1 would flag.** The slot engine applies every rule C1 checks as a hard filter: allowed days, the type's start window, minimum length, strict buffers (each side cleared by the larger of the two meetings' requirements, never their sum), the important-meeting gap, not-same-day pairs and client vs BD days. If fewer than three times survive, the EA summary says so; R2c no longer fills up with off-rule days. Kendra books an exception by hand (a client's only available time). Both C1 and R2c ignore Reclaim task blocks ("Only you can see this Task's event details."). `test_preclose_round3` in the test suite checks this parity across every seed type.
- **Double-bookings stay with `[R2d]`.** C1 skips overlaps so Kendra is not told twice.
- **No logs in Data Tables** (n8n storage is near its cap). C1's "already told Kendra" memory lives in workflow static data and is pruned two days after each event.
- **Reclaim filter** uses the same exact strings R2c and R2d used before ("This AI-powered event was created by Reclaim.ai", "This event was created by Reclaim", titles containing "decompress", and the bare title "Travel"). A real meeting that only mentions Reclaim stays busy.
- **R2c padding**: rows marked `strict_buffers` = `true` set their own clear time (Mastercard daily 0/0, readout 30/15); every other busy event keeps the old 15 minutes either side. If the rules table can't be read, R2c falls back to the old weekday 10–6 grid instead of failing.
- **Classification** is by whole-word title keyword (plural allowed), location-specific rows first (Coffee at Gotham beats Coffee), then priority. One type per event.

## Known limits (v1)

- `[C2] Calendar Buffers` (automatic "Buffer: <meeting>" events) ships in a follow-up PR. Until it is live, keep Reclaim's Decompress and Travel blocks; C1 and R2c already ignore them, C1 flags a meeting booked inside a buffer window, and R2c offers only times that leave the buffers clear.
- Recurring-series masters are skipped by C1; individual instances are handled. Readouts, lunches and coffees are almost always one-offs.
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
