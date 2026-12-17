# Calendar rules: import and test plan

For Alex, after the automations PR merges. About 40 minutes. Everything here is done in the n8n web app and Google Calendar; there is nothing to run in a terminal.

**The real decisions** are marked ⚠️: importing into live n8n and writing test events to your calendar. Everything else is reversible setup.

## Part A: set up (once)

**Step 1. Create the rules table.** In n8n: **Overview → Data tables → Create data table**, name it exactly `Calendar Rules`, choose **Import CSV** and pick `n8n/calendar-rules/calendar-rules-seed.csv` from the alex-os-automations repo. Create every column as **text**; the workflows read `true`, `false` and numbers from text.
Success: 13 rows, first one `MC-DAILY`. If the CSV import is not offered, create the 22 columns by hand in the CSV's header order and paste the rows.

**Step 2. Copy the table's ID.** Open the table; the ID is the last part of the address bar after `/datatables/`.

**Step 3. Add two n8n variables.** **Overview → Variables → Add variable**, once for each key below (copy each key exactly).

First key; its value is the table ID from Step 2:

```
Calendar_Rules_Table_Id
```

Second key; put `pending` as the value for now and replace it at Step 5 (until then the brief prints "rule check unavailable", which is expected):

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

## Roll back

- C1: deactivate, or delete the workflow. It changes nothing else.
- R2c, [8]: re-import the previous JSON from git (`git show <commit-before-merge>:n8n-workflows/<file>.json`), or use n8n's workflow history to restore the prior version.
