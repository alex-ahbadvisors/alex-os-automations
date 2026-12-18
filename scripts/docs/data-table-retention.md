# Abel data table retention

Import `n8n-workflows/7-data-table-retention.json` inactive. Alex owns the first manual dry run and activation. Both triggers use the same policy. After publication the schedule runs daily at 03:30 America/New_York.

| Row age by its `date` | Action |
|---|---|
| Unknown, invalid or future | Keep. Missing and invalid dates increment “unknown age.” |
| At least 14 days, handled | Blank the heavy fields. |
| At least 30 days | Blank the heavy fields regardless of status. |
| Strictly older than 180 days | Delete the row, including its index. |

A calendar day follows New York local time. The workflow fixes its cutoffs at the start of each run. It preserves an already-empty payload until the row qualifies for deletion. At 60 and 90 days the 30-day rule still applies.

**Meeting Notes.** Slimming clears `transcript`. The Slack task workflow records completion in `createdTasksAt`. That timestamp plus a `followupDraftId` or the `Personal` bucket establishes handling. A posted thread ID or an in-progress timestamp alone leaves the row active. The Route Guard in [5] explicitly exempts Personal after trimming whitespace and folding case. All other buckets need a draft for early slimming. Meetings remain in Supabase and the Drive transcript archive.

**Email Triage - To-Do.** Slimming clears `messages_body` (the captured body/Markdown) and the raw `messages_from_field`, `messages_to_fields`, `messages_cc_fields` and `messages_bcc_fields` envelopes. It preserves normalized names and addresses, subject, notes, overview, draft ID, Slack thread ID, Missive URL and all other index fields. [5] writes `status=not_todo` and [3] stamps `createdTasksAt`. Retention also accepts the literal terminal statuses `task_created`, `tasks_created`, `ack_sent` and `ack_dismissed` when present. The inspected exports do not show writers for these latter four values. Intake already creates a task shell, and an acknowledgment draft ID alone gives no evidence of sending or dismissal. Missive holds the emails and Capture Email → Contacts writes Supabase interaction notes.

## How it reads and writes the tables

The workflow uses n8n's native Data Table node (typeVersion 1) and holds no n8n API key. The first version called n8n's own REST API (`/api/v1/data-tables`) with an n8n API credential. Its first dry run on 2026-12-18 stopped on both tables with `HTTP 404`. An n8n API key can also read and change workflows, variables and executions, which a retention job should not hold. Each table has three Data Table nodes, one per operation already proven on this instance: **get** (as in [1] "Existing Meeting Note"), **update** (as in [4] "Save Followup Draft Id") and **deleteRows** (as in index-clickup-lists "Delete Row"). Their filters add the `condition` field (`gt`, `lte`) to the proven shape. An Aggregate node after each one hands the Code node a single item.

The native get has no proven sort and no cursor, so the scan does not depend on row order:

- **Ceiling.** One-row probes ask "is there any row with an ID in this range?" The probe range doubles until a probe comes back empty, then halves until it pins the highest ID that exists. That ID is fixed for the run; rows inserted later are left for tomorrow. A 2,501-row table takes at most 24 probes.
- **Pages.** Each read asks for the rows with IDs in a window of consecutive IDs, at most 25 rows. A 25-ID window holds at most 25 rows, so the page is complete whatever order the node returns. Windows that come back at most half full double in width (up to 3,200 IDs), so stretches emptied by earlier deletions cost few reads. A wide window that comes back full may be truncated: it is discarded, counts nothing, and is re-read at 25 IDs.
- **Columns.** The schema call is gone. The first non-empty page sets the column list from the rows themselves and must contain every index, evidence and heavy column; every later row must match it. Column types are no longer checked against metadata. Payload values that are not text stop the table, and an unparseable date counts as unknown age, as before.
- **Writes.** Update and delete match the saved row ID **and** `updatedAt`, so a row edited since the scan matches nothing and counts as changed/gone. Each node returns the rows it changed; the receipt must name the expected row, and a slimmed row must come back with empty payload fields. Writes are not retried, since a retried write that already succeeded would be miscounted.

Where the native node cannot do what the REST design did, the workflow skips rather than guesses. If the `updatedAt` match does not work on this instance, every candidate counts as changed/gone and nothing is written.

## First run

1. Archive the inactive legacy workflow `Ak0pw7lVp36SbUQf` before enabling [7]. Its manual 14-day deletion has been retired in the repository.
2. Import into a **new, blank** workflow (Workflows → Create → ⋯ → Import from file); do not paste over the 12/18 import, which still holds the n8n API nodes. Bind two credentials: **AHB Advisors Google Drive** and **Abel N8N Token** (Slack). The Data Table nodes need no credential. Check that each of the six Data Table nodes shows its table (Meeting Notes or Email Triage - To-Do) and that the canvas has no unknown nodes or missing connections. Keep `Retention_Apply` unset or set it to `false`. Execute the whole workflow manually.
3. Read the single summary in Abel’s errors channel. Success is non-zero “scanned” counts for both tables. Each line shows the highest ID scanned. Also check unknown ages, estimated bytes and proposed slim/delete totals. A stopped table can have partial scan counts. The only dry-run side effect is the summary.
4. Create or select a restricted Drive folder named exactly `@ n8n retention exports`. Put its folder ID in `Retention_ExportFolderId`. Only the exact string `true` in `Retention_Apply` enables mutation. Run once, inspect both CSV sets and confirmed results, then publish the daily schedule with the desired apply setting. If the confirmed line shows every candidate as changed/gone, the `updatedAt` match is not working on this instance: set `Retention_Apply=false` and report it; nothing was changed.
5. Delete the 12/18 import of [7] once the new one has run. Leave the n8n API credential `My n8n ahbadvisors` (`KqRF0URXttyyuyYz`) in place: `export-n8n-workflows` and `export-workflow-draft` still use it. [7] no longer references it.

## Backup, recovery and reporting

Every apply with candidates backs up the entire affected table. Each scan fixes its highest row ID and reads at most 25 rows at a time. Each dated Drive folder holds one CSV per non-empty page, including all columns and unchanged rows. File names include the n8n execution ID and part number. All successful tables finish exporting before the first write. Drive must acknowledge the expected file name, folder, MIME type and byte count for every part. Use all parts from the same execution when restoring. Quoted fields preserve commas, quotes and newlines. Null fields are unquoted blanks and empty strings are quoted blanks.

A read, column, count or export failure blocks the affected table. A shared folder failure blocks both. Mutations match the saved row ID and `updatedAt`. A changed or missing row is counted separately. A failed write response stops that table and leaves the outcome of that request unconfirmed. After fixing the cause, rerun the entire workflow. It rescans and backs up the new snapshot. Set `Retention_Apply=false` to return to counting immediately on the next run. To restore payloads, match the saved IDs and review the current row before restoring the selected columns. A reinsert after deletion can receive a new n8n row ID.

Slack shows planned and confirmed row counts. Byte estimates use UTF-8 payload size for slimming and serialized row size for deletions. Check the n8n storage meter for actual usage. Fatal workflow errors route to `Ka01FqAuhDXin0Kn`. Saved success, error payloads and manual execution history are disabled for this workflow.

**Capture Missive Emails model audit.** In `BZpys9OcMz0suz0Y`, OpenAI Chat Model1 feeds Email To-Do Agent with `gpt-5.2`. OpenAI Chat Model2 feeds Meeting Overview with `gpt-5-nano`. Both are `lmChatOpenAi` version `1.2`. The second node has the retirement exposure described in the build brief. The audit inspected the repository export only.

Run the pre-import check with `python3 scripts/validate-n8n.py n8n-workflows/7-data-table-retention.json`. Expect 0 high and one medium: P019 notes that no other workflow uses Convert to File, so its version 1.1 is unconfirmed until this import loads it. Run the offline fixtures with `node --test scripts/tests/data-table-retention.test.cjs` in an environment with Luxon 3 on the Node module path (`NODE_PATH`).
