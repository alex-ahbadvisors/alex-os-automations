# Calendar rules: import and test plan

For Alex, after the automations PR merges. About 40 minutes. Everything here is done in the n8n web app and Google Calendar; there is nothing to run in a terminal.

**The real decisions** are marked ⚠️: importing into live n8n and writing test events to your calendar. Everything else is reversible setup.

## Part A: set up (once)

**Step 1. Create the rules table.** In n8n: **Overview → Data tables → Create data table**, name it exactly `Calendar Rules`, choose **Import CSV** and pick `n8n/calendar-rules/calendar-rules-seed.csv` from the alex-os-automations repo. Create every column as **text**; the workflows read `true`, `false` and numbers from text.
Success: 19 rows, first one `MC-DAILY`, last one `DEFAULT`, and 24 columns ending `color_ids`, `travel_included`. If the CSV import is not offered, create the 24 columns by hand in the CSV's header order and paste the rows.
If you already created the table from the 13-row v1 file, the simplest fix is to delete it and import the new CSV (no workflow has used it yet). Otherwise add the two text columns `color_ids` and `travel_included`, change READOUT's `buffer_after_min` to `60`, set `travel_included` = `true` on LUNCH, COFFEE and COFFEE-GOTHAM, add the six new rows (STEERCO, CONFERENCE, BRADFORD, FLIGHT, TRAVEL, DEFAULT) from the CSV, and copy MC-DAILY's new `title_keywords`.

**Step 1b. Create the Conferences table.** Same way: name it exactly `Conferences`, **Import CSV** with `n8n/calendar-rules/conferences-seed.csv`, every column **text**.
Success: 1 row, `CES 2027`, `Las Vegas`, the venues list, `2027-01-05`, `2027-01-08`, `true` (6 columns). Copy its ID the same way as Step 2.

**Step 2. Copy the table's ID.** Open the table; the ID is the last part of the address bar after `/datatables/`.

**Step 3. Add three n8n variables.** **Overview → Variables → Add variable**, once for each key below (copy each key exactly).

First key; its value is the table ID from Step 2:

```
Calendar_Rules_Table_Id
```

Second key; its value is the Conferences table ID from Step 1b (optional: without it, no meeting is a conference by date):

```
Conferences_Table_Id
```

Third key; put `pending` as the value for now and replace it at Step 5 (until then the brief prints "rule check unavailable", which is expected):

```
Calendar_Rules_C1_Workflow_Id
```

**Step 4. ⚠️ Import C1 as a new workflow.** **Workflows → Add workflow → ⋯ → Import from File**: `n8n-workflows/c1-calendar-rule-check.json`. It arrives switched off. Open each Google Calendar and Slack node and confirm the credential shows **AHB Advisors Calendar** and **Abel N8N Token**.

**Step 5. Copy C1's workflow ID.** With C1 open, the ID is the part of the address after `/workflow/`. Put it into `Calendar_Rules_C1_Workflow_Id`.

**Step 6. ⚠️ Import R2c and [8] into their existing workflows.** Open `[R2c] Scheduling Draft Assistant` → ⋯ → **Import from File** → `n8n-workflows/r2c-scheduling-draft-assistant.json`. Then the same for `[8] Daily Brief` with `n8n-workflows/8-daily-brief.json`.
Check after import (the 12/15 lesson): R2c's **Missive Webhook Connection** path must still be `d3f7a9c2-6b1e-4a80-9d54-scheduling2c01`. If it changed, put that value back before saving.

**Step 7. Activate C1.** Toggle it to **Active**.

## Part B: tests

**Test C1, the rule check (⚠️ writes one test event).**
1. In Google Calendar, create **"TEST Readout"** on next **Monday** 1:00–2:00 PM, and **"TEST prep"** 12:00–1:00 PM the same day.
2. Wait two minutes.
Success: Kendra gets **one** Slack DM: "Calendar rule break: TEST Readout…", with `[READOUT] Readout on a Mon` and `Readout needs 30 min clear before`, each with a Fix line.
3. Edit the readout's description (no time change). No second DM should arrive.
4. Delete both test events.
If no DM arrives: open C1 → **Executions**. A red run shows the failing node; a green run with no output from **Check Rules** means the title or table did not match (check `Calendar_Rules_Table_Id`).

**Test R2c, rule-aware times.**
1. From an address that has never emailed you, send to alex@ahbadvisors.com: "Hi Alex, I saw your LinkedIn post and would love 30 minutes to show you our platform." Apply the Missive scheduling label so R2c fires.
Success: the Missive draft offers **three Friday times**, and the R2c execution's **Slot Engine (Code)** output says `Type: Intro (rule INTRO; days Fri) … treated as unknown inbound`.
2. Discard the draft.

**Test [8], the brief line.** Next weekday after 7:45 AM, open the day's brief. Under **Today's Capacity** the last line starts with `Calendar:`. If it says "rule check unavailable", `Calendar_Rules_C1_Workflow_Id` is missing or wrong.

## Part C: add `[C2] Calendar Buffers` (after Parts A and B pass)

C2 shipped in its own PR (added 2026-12-17). It uses the same rules table: every row with `creates_buffers` = `true` gets "Buffer: <meeting>" events. It arrives in **dry run**: for the first week it only DMs Kendra what it would do. About 15 minutes.

**Step C1. Add the dry-run switch.** **Overview → Variables → Add variable**. Key (copy exactly), value `true`:

```
Calendar_Buffers_Dry_Run
```

Success: the variable list shows `Calendar_Buffers_Dry_Run` = `true`. Any value except the exact word `false` keeps C2 dry, and so does a missing variable.

**Step C2. ⚠️ Import R2d into its existing workflow.** Open `[R2d] Detect Conflicting Events` → ⋯ → **Import from File** → `n8n-workflows/r2d-detect-conflicting-events.json`. The only change: R2d ignores C2's buffers, so a buffer never raises a "Scheduling conflict" task. Import it now, before C2 ever goes live.
Success: R2d keeps its Active state, and both Google Calendar triggers still show **AHB Advisors Calendar**.

**Step C3. ⚠️ Import C2 as a new workflow.** **Workflows → Add workflow → ⋯ → Import from File**: `n8n-workflows/c2-calendar-buffers.json`. It arrives switched off. Open the three Google Calendar trigger nodes, **Get Nearby Events** and each HTTP node (Find Existing Buffers, Get Meeting, and the eleven write nodes, including **Nudge Neighbour**), and confirm each one shows the **AHB Advisors Calendar** credential. Then check that every Slack node shows **Abel N8N Token**. In **Get Calendar Rules**, confirm the table is `Calendar Rules` (pick it from the list if the expression is not accepted, as for C1).

**Step C4. Activate C2.** Toggle it to **Active**. It stays in dry run because the variable says `true`.

**Test C2, buffers in dry run (⚠️ writes one test event).**
1. Create **"TEST Lunch"** on any weekday 12:30–1:30 PM, with nothing an hour either side.
2. Wait two minutes.
Success: Kendra gets **one** DM headed "[C2] Calendar Buffers, dry run. Nothing was written". It lists **add before buffer … 12:00 PM–12:30 PM (30 min)** and **add after buffer … 1:30 PM–2:15 PM (45 min)**. Your calendar shows **no** Buffer events.
3. Delete "TEST Lunch". Wait two minutes.
Success: a second DM lists **remove before buffer** and **remove after buffer**.
Note: dry-run memory works only while C2 is **active**. A manual "Execute workflow" run does not remember, so run this test with C2 switched on.
If no DM arrives, open C2 → **Executions**. A red run shows the failing node. A green run that stops at **Any Changes?** means the title did not match a `creates_buffers` row: check `Calendar_Rules_Table_Id`.

Leave C2 in dry run for a week. Kendra forwards any DM that looks wrong.

## Part D: go live (a week later)

**Step D1. ⚠️ Turn the dry run off.** Set `Calendar_Buffers_Dry_Run` to `false`: exactly that word, lower case. Check first that the R2d import from Step C2 is in place.
From then on, buffers appear as busy "Buffer: <meeting>" events and follow their meeting. To stop C2 at any time, set the variable back to `true` or deactivate the workflow. Buffers it already made stay; to remove them, search the calendar for "Buffer:".

**Step D2. First live check (⚠️ writes test events, about 20 minutes).** Do it straight after D1. Three Google Calendar behaviours were simulated in testing but never checked live, so each step below proves one of them:
- the tag search C2 uses to find its own buffers (the `privateExtendedProperty` query);
- that writing one tag on a meeting keeps the meeting's other tags (PATCH merges private properties);
- that a deleted meeting can still be tagged (PATCH on a cancelled event).

1. Create **"Test Lunch"** for a free weekday 12:30–1:30 PM. Wait two minutes.
   Success: two busy events, **"Buffer: Test Lunch"** 12:00–12:30 and 1:30–2:15.
2. Wait three more minutes and look again.
   Success: still exactly **two** Buffer events, and Kendra has no loop notice ("stopped changing the buffers"). *Proves the tag search.* If it were broken, every run would add another pair until the loop breaker stopped it.
3. Delete the 12:00 buffer by hand. Then move the lunch to 1:00–2:00 PM. Wait two minutes.
   Success: the before buffer does **not** come back, and the after buffer moves to 2:00–2:45. *Proves the merge.* C2 writes the before and after tags separately. If the second write had wiped the first, C2 could not recognise your delete and would put the buffer back.
4. Delete "Test Lunch". Wait two minutes.
   Success: the after buffer disappears, and Kendra gets **no** "could not finish" DM. *Proves tagging a deleted meeting.* If Google refused it, C2 keeps the buffer and Kendra gets a "could not finish" DM naming **Unmark Buffer Made**.
5. Restore the lunch from Calendar's Trash (**Settings → Trash**). Wait two minutes.
   Success: a new after buffer appears at 2:00–2:45, and the before buffer stays off (you deleted it by hand). *Also proves the tag clear in step 4 was kept:* if it had been dropped, C2 would read both buffers as deleted by hand and add neither.
6. Right-click "Test Lunch" → **Duplicate**, and save the copy on another free day at 12:30–1:30 PM. Wait two minutes.
   Success: the copy gets its own two buffers. If it gets **none**, Google copied C2's hidden tags along with the event (known limit S44). Nothing is broken, but tell the builder: duplicated meetings will need a follow-up fix.
7. Delete both lunches and their buffers.

If any step fails: set `Calendar_Buffers_Dry_Run` back to `true`, open C2's last execution, and read the write nodes (**Create Buffer**, **Mark Buffer Made**, **Unmark Buffer Made**) for the error. Then send the execution link to the builder.

**Step D3. Retire Reclaim's buffers** (after a clean week live). Turn off Reclaim's Decompress and Travel blocks. Reclaim can then be cancelled: buffers were the last thing it did.

## Part E: v2 types, travel, flights and [C3] (2026-12-25)

Do Parts A to C with the v2 files; they already carry v2. Then:

**Step E1. Add the C3 variables.** **Overview → Variables → Add variable**, one per key. First, value `false` (C3 only plans until this is the exact word `true`):

```
Meeting_Type_Sync_Apply
```

Second, value `pending` until the ClickUp field exists (HOW-TO-EDIT-A-RULE, "Create the field"), then the field's ID:

```
ClickUp_Meeting_Type_Field_Id
```

**Step E2. ⚠️ Import C3 as a new workflow.** **Workflows → Add workflow → ⋯ → Import from File**: `n8n-workflows/c3-meeting-type-sync.json`. It arrives switched off. Confirm **Get Agenda Tasks** shows **ClickUp Alex Oauth**, **Get Event** and **Set Meeting Type** show **AHB Advisors Calendar**, and both Slack nodes show **Abel N8N Token**. Activate it. With the field ID still `pending` it does nothing (every run ends at **Not Set Up Yet**).

**Test v2 in C2's dry run (⚠️ writes test events, about 15 minutes).** C2 must be active and in dry run.
1. Create **"TEST steerco"** on a free weekday 1:00–2:00 PM with location `14 E 60th St, New York, NY 10022` and invite any outside address of yours (buffers need a guest). Wait two minutes.
   Success: Kendra's dry-run DM lists **add before buffer 12:00 PM–1:00 PM (60 min)** and **add after buffer 2:00 PM–3:30 PM (90 min)** (30 travel + the steerco's 30 / 60).
2. Change the location to `Zoom`. Success: the next DM moves them to 12:30–1:00 and 2:00–3:00.
3. Create **"TEST catch-up"** (no type word) with an outside guest. Success: one **after** buffer of 10 minutes.
   Then create **"TEST dentist"** with no guests at `123 Main St, New York, NY 10001`. Success: 30-minute "(travel)" buffers on both sides and nothing else.
4. Create **"✈️ Flight DL 1 | JFK to LAS"** 3:00–6:00 PM on a free day. Success: **before 12:15 PM–3:00 PM (165 min)**, **after 6:00 PM–7:00 PM (60 min)**.
5. Give "TEST catch-up" a colour you mapped in `color_ids` (once Kendra has filled it). Success: the DM moves its buffers to that type's minutes. *Proves the n8n Google Calendar node passes `colorId` through.* If nothing changes, tell the builder (README, v2 unverified items).
6. Delete the test events.

**Test C3 (plan only, after the ClickUp field exists).**
1. Open the agenda task of a real upcoming meeting in **Meeting Agendas** and set **Meeting type** to **Readout**. Wait 15 minutes.
   Success: Kendra gets one DM headed "[C3] Meeting Type Sync, plan only" naming the meeting and `READOUT`. Nothing changes on the calendar.
2. Set the field back to empty. No further DM.
If no DM arrives: open C3 → **Executions**. A run ending at **Not Set Up Yet** means `ClickUp_Meeting_Type_Field_Id` is still `pending`. A run where **Plan Type Sync** outputs nothing means the field ID is wrong, or ClickUp ignored the `IS NOT NULL` filter (send the execution to the builder).

**Step E3. ⚠️ Turn C3 on** (with C2 live, Part D). Set `Meeting_Type_Sync_Apply` to `true`. Repeat the C3 test: within 15 minutes C2 re-plans that meeting's buffers as a readout (30 / 60).

## Roll back

- C2: set `Calendar_Buffers_Dry_Run` to `true` (instant), or deactivate. Buffers already on the calendar stay until deleted by hand (search "Buffer:").
- R2d: re-import the previous JSON from git. The change only skips C2's buffers, so keeping it is harmless.
- C1: deactivate, or delete the workflow. It changes nothing else.
- C3: set `Meeting_Type_Sync_Apply` back to `false` (instant), or deactivate. Types it already wrote stay on the events; they only steer buffers, and setting the ClickUp field to Regular resets one.
- R2c, [8]: re-import the previous JSON from git (`git show <commit-before-merge>:n8n-workflows/<file>.json`), or use n8n's workflow history to restore the prior version.
