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

## First run

1. Archive the inactive legacy workflow `Ak0pw7lVp36SbUQf` before enabling [7]. Its manual 14-day deletion has been retired in the repository.
2. Bind the existing n8n API, AHB Advisors Google Drive and Abel Slack credentials. n8n requires read access to both table definitions and their rows. Apply additionally needs row update and delete access. Keep `Retention_Apply` unset or set it to `false`. Execute the whole workflow manually.
3. Read the single summary in Abel’s errors channel. Check both table counts, unknown ages, estimated bytes and proposed slim/delete totals. A stopped table can have partial scan counts. The only dry-run side effect is the summary.
4. Create or select a restricted Drive folder named exactly `@ n8n retention exports`. Put its folder ID in `Retention_ExportFolderId`. Only the exact string `true` in `Retention_Apply` enables mutation. Run once, inspect both CSV sets and confirmed results, then publish the daily schedule with the desired apply setting.

## Backup, recovery and reporting

Every apply with candidates backs up the entire affected table. Each scan fixes its highest row ID and pages at most 25 rows at a time. Each dated Drive folder holds one CSV per scanned page, including all columns and unchanged rows. File names include the n8n execution ID and part number. All successful tables finish exporting before the first write. Drive must acknowledge the expected file name, folder, MIME type and byte count for every part. Use all parts from the same execution when restoring. Quoted fields preserve commas, quotes and newlines. Null fields are unquoted blanks and empty strings are quoted blanks.

A schema, count or export failure blocks the affected table. A shared folder failure blocks both. Mutations match the saved row ID and `updatedAt`. A changed or missing row is counted separately. A failed write response stops that table and leaves the outcome of that request unconfirmed. After fixing the cause, rerun the entire workflow. It rescans and backs up the new snapshot. Set `Retention_Apply=false` to return to counting immediately on the next run. To restore payloads, match the saved IDs and review the current row before restoring the selected columns. A reinsert after deletion can receive a new n8n row ID.

Slack shows planned and confirmed row counts. Byte estimates use UTF-8 payload size for slimming and serialized row size for deletions. Check the n8n storage meter for actual usage. Fatal workflow errors route to `Ka01FqAuhDXin0Kn`. Saved success, error payloads and manual execution history are disabled for this workflow.

**Capture Missive Emails model audit.** In `BZpys9OcMz0suz0Y`, OpenAI Chat Model1 feeds Email To-Do Agent with `gpt-5.2`. OpenAI Chat Model2 feeds Meeting Overview with `gpt-5-nano`. Both are `lmChatOpenAi` version `1.2`. The second node has the retirement exposure described in the build brief. The audit inspected the repository export only.

Run the pre-import check with `python3 scripts/validate-n8n.py n8n-workflows/7-data-table-retention.json`. Run the offline fixtures with `node --test scripts/tests/data-table-retention.test.cjs` in an environment with Luxon 3 on the Node module path.
