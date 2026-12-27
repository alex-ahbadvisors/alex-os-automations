# n8n Failure Patterns — Living Knowledge Base

> This file is read by `validate-n8n.py` and updated after every workflow import.
> Each pattern has: ID, name, description, detection logic, fix, and history of when it was caught/missed.
> Add new patterns at the bottom. Never delete — mark as `status: retired` if no longer relevant.

---

## P001: Missing alwaysOutputData on branch nodes

- **Status**: active
- **Severity**: high
- **Category**: convergence
- **Description**: When multiple parallel branches converge on a single downstream node, any branch that produces no output will cause `$('Node Name')` references to throw "hasn't been executed" errors. Every node in a parallel branch needs `alwaysOutputData: true`.
- **Detection**: Find nodes that have 2+ inputs (convergence points). Trace upstream branches. Flag any node in those branches missing `"alwaysOutputData": true` in its options or top-level properties.
- **Not flagged (2026-10-26)**: sources on mutually exclusive branches (opposite outputs of one IF/Switch, or separate triggers), and a source that every path to its sibling runs through (if it emits nothing, the sibling never runs either). **Never add `alwaysOutputData` to an IF or Switch node**: when nothing goes to output 0, n8n injects an empty item there and fires that branch.
- **Fix**: Add `"alwaysOutputData": true` to node options for every node in parallel branches.
- **Discovered**: 2026-03-05, Daily Brief [8] debugging
- **Times caught**: 0
- **Times missed**: 0

---

## P002: ClickUp node defaults to "create" operation

- **Status**: active
- **Severity**: medium
- **Category**: node-defaults
- **Description**: The ClickUp node (v1 and v2) defaults `operation` to `"create"`. If you intend to update a task, you must explicitly set `"operation": "update"`. Forgetting this creates duplicate tasks instead of updating existing ones.
- **Detection**: Find all ClickUp nodes. If the node name or context suggests an update (contains "update", "edit", "modify", or is wired after a "get" node for the same resource), flag if `operation` is `"create"` or missing.
- **Fix**: Set `"operation": "update"` explicitly in node parameters.
- **Discovered**: 2026-03-03, E2 Meeting Agenda Builder
- **Times caught**: 0
- **Times missed**: 0

---

## P003: Parallel execution into single downstream node

- **Status**: active
- **Severity**: high
- **Category**: wiring
- **Description**: n8n fires a downstream node once per arriving input, not after all inputs arrive. Wiring 2+ nodes into the same input causes race conditions and "hasn't been executed" errors. Must wire sequentially or use a Merge/Wait node.
- **Detection**: Find nodes that receive connections from 2+ different source nodes on the same input index. Flag as parallel convergence risk.
- **Not flagged (2026-10-26)**: sources on mutually exclusive branches feeding a per-item node, separate triggers, and loop-back edges (a retry `Wait` wired back into an earlier node). These fire one at a time by design; a Wait-for-All Merge there never completes. Still flagged when the target aggregates across items (Aggregate, Summarize, all-items Code, Limit, Sort and similar): an IF that splits a batch runs both branches in one execution, so the target runs once per branch.
- **Fix**: Wire sequentially, or use a Merge node (mode: "Wait for All") before the downstream node.
- **Discovered**: 2026-03-03, E2 Meeting Agenda Builder
- **Times caught**: 0
- **Times missed**: 0

---

## P004: Paired-item reference on synthetic empty items

- **Status**: active
- **Severity**: medium
- **Category**: data-threading
- **Description**: `$('Node').item.json` fails when the upstream node is a DataTable that returned zero rows (synthetic empty item). Use `.first().json` with a null check or `.all()` with index matching instead.
- **Detection**: Find Code nodes that contain `$('`.  If any referenced node is a DataTable or could return empty results, flag usage of `.item.json` (should be `.first()?.json` or `.all()`).
- **Fix**: Replace `.item.json` with `.first()?.json ?? {}` or use `.all()` with explicit index handling.
- **Discovered**: 2026-03-03, E2 Meeting Agenda Builder
- **Times caught**: 0
- **Times missed**: 0

---

## P005: DataTable field name case sensitivity

- **Status**: active
- **Severity**: medium
- **Category**: data-threading
- **Description**: n8n DataTable column names are case-sensitive. `ClickUp_LIst_ID` is not `clickup_list_id`. Mismatched casing causes silent undefined values, not errors.
- **Detection**: Extract all DataTable field references in Code nodes. Cross-reference against actual DataTable column names if available in the workflow JSON. Flag case mismatches.
- **Fix**: Use exact column names. Consider a helper function that checks multiple casing variants.
- **Discovered**: 2026-03-03, E2 Meeting Agenda Builder
- **Times caught**: 0
- **Times missed**: 0

---

## P006: Missive API field gotchas

- **Status**: active
- **Severity**: medium
- **Category**: api-mismatch
- **Description**: Missive API has several underdocumented behaviors: (1) `subject` field is always null — use `latest_message_subject`, (2) `modified_after` param doesn't exist, (3) web URLs differ from API response URLs — use `web_url` field, (4) POST /v1/posts requires BOTH `notification: {title, body}` AND `text`/`markdown` — neither alone is sufficient. (5) **Attachment MIME is SPLIT across two fields**: `messages.attachments[]` items carry `media_type` = top type only (`"application"`, `"image"`) and `sub_type` = subtype (`"pdf"`, `"png"`). So `a.media_type === 'application/pdf'` is ALWAYS false. Match `(media_type==='application' && sub_type==='pdf')`, or rebuild `media_type + '/' + sub_type`; a `filename.endsWith('.pdf')` fallback is the robust superset. Each item also has `id, filename, url, size`.
- **Detection**: Find HTTP Request nodes targeting `missiveapp.com`. Flag if: referencing `.subject` without `latest_message_subject`, using `modified_after` param, constructing URLs manually instead of using `web_url`, POST to `/posts` missing either `notification` or `text/markdown`, or comparing an attachment `media_type` to a full `type/subtype` string.
- **Fix**: See `alex-os/skills/n8n-copilot/references/missive-api.md` for correct field mappings.
- **Discovered**: 2026-03-03, 3CV Email Classifier + E2 Meeting Agenda Builder; MIME split 2026-06-04 (Capture Email attachments)
- **Times caught**: 0
- **Times missed**: 1

---

## P007: ClickUp date filter excludes tasks with no due date

- **Status**: active
- **Severity**: medium
- **Category**: api-mismatch
- **Description**: ClickUp API's `due_date_lt` filter excludes tasks that have no due date — it doesn't treat "no due date" as "due anytime." If most tasks lack due dates, the filter returns empty results.
- **Detection**: Find ClickUp API calls or ClickUp nodes using `due_date_lt` or `due_date_gt` filters. Flag with warning that tasks without due dates will be excluded.
- **Fix**: Remove date filter from API call. Do date bucketing in a downstream Code node instead (overdue/today/upcoming/noDueDate).
- **Discovered**: 2026-03-05, Daily Brief [8] debugging
- **Times caught**: 0
- **Times missed**: 0

---

## P008: Data threading gaps across sub-workflows

- **Status**: active
- **Severity**: high
- **Category**: data-threading
- **Description**: When a downstream sub-workflow (e.g., 7b) needs data from an upstream workflow (7a), every intermediate node must explicitly pass required fields through. One missing passthrough = silent failure where the field is undefined downstream.
- **Detection**: Find Execute Sub-Workflow nodes. Check if the data passed to the sub-workflow includes all fields that the sub-workflow's nodes reference. Flag gaps.
- **Fix**: Ensure every intermediate node explicitly includes required fields in its output. Use a Set node before sub-workflow calls to consolidate needed fields.
- **Discovered**: 2026-03-03, E2 Meeting Agenda Builder
- **Times caught**: 0
- **Times missed**: 0

---

## P009: Missing try-catch on $() references in convergence nodes

- **Status**: active
- **Severity**: high
- **Category**: convergence
- **Description**: Even with `alwaysOutputData: true` on all branch nodes, `$('Node Name')` can still throw if a branch errored or has timing issues. Every `$()` reference in a convergence Code node needs a try-catch wrapper (safeFirst/safeAll pattern).
- **Detection**: Find Code nodes that reference 3+ other nodes via `$('...')`. If the node is a convergence point (receives from multiple branches), flag any `$()` call not wrapped in try-catch.
- **Fix**: Wrap every `$()` call: `function safeFirst(name) { try { return $('name').first().json; } catch { return {}; } }`
- **Discovered**: 2026-03-05, Daily Brief [8] debugging
- **Times caught**: 0
- **Times missed**: 0

---

## P010: Gmail node `simple: false` field structure mismatch

- **Status**: active
- **Severity**: high
- **Category**: api-mismatch
- **Description**: The n8n Gmail node returns completely different data structures depending on the `simple` setting. With `simple: true`: headers are top-level **capitalized** strings (`From`, `To`, `Subject`, `Cc`), date is `internalDate` (millisecond timestamp). With `simple: false`: `from`, `to`, `cc` are **objects** with `.text` (formatted string) and `.value` (array of `{address, name}`). `subject` is a plain lowercase string. `date` is an ISO string (e.g., `"2024-08-30T19:43:47.000Z"`). There is NO `payload.headers` array and NO `internalDate`. Field names are all **lowercase**.
- **Detection**: Find Code nodes downstream of Gmail nodes. Check which `simple` setting the Gmail node uses. If `simple: false`, flag any reference to capitalized headers (`From`, `To`, `Subject`), `internalDate`, or `payload.headers`. If `simple: true`, flag any reference to lowercase `from`, `to` objects or ISO `date` string.
- **Fix**: For `simple: false` — access `from.text`, `to.text`, `cc.text` (objects), `subject` (string), `date` (ISO string). For `simple: true` — access `From`, `To`, `Subject`, `Cc` (strings), `internalDate` (ms timestamp). Always use `typeof` check: `(typeof item.json.from === 'object') ? item.json.from.text : String(item.json.from)`.
- **Discovered**: 2026-03-13, Download 3CV Email Attachments — caused empty Date/From/To/Subject/CC in output for 4+ debugging rounds
- **Times caught**: 0
- **Times missed**: 4 (same session)

---

## P011: Cross-referencing nodes after transform nodes

- **Status**: active
- **Severity**: medium
- **Category**: data-threading
- **Description**: Using `$('NodeA').all()` in a Code node to retrieve data from an earlier node after an intermediate node that transforms items (e.g., Google Drive upload, HTTP Request) produces unreliable results. The transform node replaces `json` with its own response, and item pairing by index only works if every item succeeds and order is preserved. If any item fails or the transform changes item count, index matching breaks silently.
- **Detection**: Find Code nodes that use `$('NodeName').all()` or `$('NodeName').item`. Check if there is a transform node (Google Drive, HTTP Request, any API call) between the referenced node and the current node. Flag as unreliable pairing.
- **Fix**: (1) Branch the flow so both consumers read directly from the source node (parallel outputs), or (2) if sequential is required, verify item counts match and add fallback handling. Prefer branching for reliability.
- **Discovered**: 2026-03-14, Download 3CV Email Attachments — metadata fields empty in sheet after Drive upload replaced json
- **Times caught**: 0
- **Times missed**: 1

---

## P012: Gmail node field types require defensive access

- **Status**: active
- **Severity**: medium
- **Category**: api-mismatch
- **Description**: Gmail node fields can be strings, objects, arrays, or numbers depending on context and `simple` setting. Calling string methods (`.match()`, `.split()`, `.substring()`) on an object produces `[object Object]` or throws "is not a function." Always wrap with `String()` before string operations, and use `typeof` checks for fields that might be objects (especially `from`, `to`, `cc` with `simple: false`).
- **Detection**: Find Code nodes downstream of Gmail nodes. Flag any `.match()`, `.split()`, `.indexOf()`, or `.substring()` call on a Gmail field not preceded by a `String()` wrapper or `typeof` check.
- **Fix**: `var fromRaw = (typeof item.json.from === 'object') ? String(item.json.from.text || '') : String(item.json.from || '');`
- **Discovered**: 2026-03-13, Download 3CV Email Attachments — `fromRaw.match is not a function` error, `[object Object]` in filenames
- **Times caught**: 0
- **Times missed**: 2

---

## P013: Google Drive 503 rate limit on bulk uploads

- **Status**: active
- **Severity**: medium
- **Category**: rate-limiting
- **Description**: Google Drive API returns 503 "Service unavailable — transient failure" when uploading many files sequentially without throttling. Typical threshold is ~100-200 uploads in quick succession, but varies by account and time of day. The error is transient and retryable.
- **Detection**: Find Google Drive upload nodes. If the workflow processes a variable or large number of items (connected to a loop, SplitInBatches, or a node that could produce 50+ items), flag as rate limit risk.
- **Fix**: (1) Set the Drive node's **Settings → On Error → Retry on Fail** (3 retries, 5000ms wait). (2) If retries still fail, add a SplitInBatches node (batch size 50) with a Wait node (5-10s) in the loop-back path.
- **Discovered**: 2026-03-15, Download 3CV Email Attachments — 503 after ~150 of 370 attachment uploads
- **Times caught**: 0
- **Times missed**: 1

---

## P014: Binary-consuming node drops the binary for chained downstream consumers

- **Status**: active
- **Severity**: high
- **Category**: data-threading
- **Description**: A node that *consumes* a binary field (Extract from File; and most nodes with an input-binary-field param) does NOT pass that binary through to its output. So a second node that also needs the same binary — e.g. Google Drive **upload** — placed *after* it in series fails with **"The item has no binary field 'data'"**. Bites whenever two nodes both need the same downloaded file (upload-to-Drive AND extract-text).
- **Detection**: Find chains where two binary-consuming nodes (extractFromFile, googleDrive upload, etc.) are in series after a single binary producer (HTTP Request `responseFormat=file`). Flag the second consumer.
- **Fix**: Branch both consumers off the producer in **PARALLEL** (each gets its own copy of the binary), then fan-in with a **Merge (append)** + a `.all()` index-zip Code node (see P015). Never chain two binary consumers.
- **Discovered**: 2026-06-04, Capture Email → Contacts attachments branch — `Save to Drive` chained after `Extract from File` → "no binary field 'data'"
- **Times caught**: 0
- **Times missed**: 1

---

## P015: `.item` across branches / after a transform → "No path back to referenced node"

- **Status**: active
- **Severity**: high
- **Category**: data-threading
- **Description**: `$('NodeA').item` only resolves along the *current* node's own ancestry (the paired-item chain). Referencing a node on a **sibling branch** via `.item` throws **"No path back to referenced node."** HTTP Request and Google Drive nodes also **break the paired-item chain**, so even a linear `.item` reaching back *through* one of them can fail the same way. (Hard-failure cousin of the soft P011 warning.)
- **Detection**: Find expressions/Code using `$('NodeName').item` where NodeName is on a **parallel branch** (not a linear ancestor), or where an HTTP/Drive node sits between it and the referencing node. Flag.
- **Fix**: Use a **`.all()` index-zip in a Code node** — gather `$('A').all()`, `$('B').all()` and zip by index `[i]` (no paired items needed), gated by a **Merge (append)** that waits for both branches, with `alwaysOutputData` on the branch nodes. Downstream, read `$json` (same item) or `$('ZipNode').item` (a linear ancestor — safe).
- **Discovered**: 2026-06-04, Capture Email → Contacts attachments branch — `Set Drive Description` referenced `$('Extract from File').item` on a sibling branch
- **Times caught**: 0
- **Times missed**: 1

---

# Adding New Patterns

When a new failure is discovered during import testing:

1. Assign the next P-number (P010, P011, etc.)
2. Fill in all fields: status, severity, category, description, detection, fix, discovered
3. Set "Times caught" and "Times missed" to 0
4. Update `validate-n8n.py` if the detection logic can be automated
5. Log the discovery in `import-log.md`

---

## P016: Date arithmetic in the server's timezone, not the workflow's

- **Status**: active
- **Severity**: high
- **Category**: correctness / silent
- **Description**: `new Date()` inside a Code node is the n8n **host's** clock. n8n Cloud runs UTC, so `new Date(); d.setHours(0,0,0,0)` is midnight UTC — 8:00 PM ET the previous day. Any day-boundary bucketing built that way is wrong for four hours of every 24, and because the output is usually rendered in ET elsewhere, nothing looks broken. Same failure applies to `toLocaleDateString`/`toLocaleTimeString` with no `timeZone` option: an evening-ET timestamp prints as the NEXT day.
- **Detection**: Code nodes containing `.setHours(` / `.setDate(`, or `toLocale*String` without a `timeZone` option. Automated as check P016 in `validate-n8n.py`.
- **Fix**: Use Luxon — `DateTime` is available in every Code node — with an explicit zone: `DateTime.now().setZone('America/New_York').startOf('day').toMillis()`, and `DateTime.fromMillis(ms).setZone(zone).toFormat(fmt)` for display. Verify by running the node under both `TZ=UTC` and `TZ=America/New_York`; the output must be identical.
- **Discovered**: 2026-08-06 and 2026-08-09, [8] Daily Brief. The capacity block offered "largest free block 4:00 AM – 2:00 PM"; a week-long calendar event produced "2 meetings (178 hours)"; and `Categorize My Tasks` filed a task due 9 PM ET last night as **due today** while showing tonight's 9 PM task as **upcoming** dated tomorrow. Also live in `7a-build-meeting-agendas` (agenda pass built on the wrong day).
- **Times caught**: 0
- **Times missed**: 3

---

## P017: Google Sheets node that looks like a write but is wired as a read

- **Status**: active
- **Severity**: high
- **Category**: silent no-op
- **Description**: In the Sheets v4 node the default `operation` is **read**. A node named "Append Row" with no `operation` set and no `columns` mapping performs a read, writes nothing, and reports success. There is no error, no empty-result warning, and the execution is green.
- **Detection**: Google Sheets nodes whose name implies a write (append/write/log/upsert/record/add/insert/track) but whose `operation` is absent or `read`; or an append/update operation with no `columns` mapping. Automated as check P017 in `validate-n8n.py`.
- **Fix**: Set `operation: appendOrUpdate` **and** configure the columns mapping — that is the shape every working Sheets writer in this repo uses. If the node really is a read, rename it so the name stops lying.
- **Discovered**: 2026-08-09, [8] Daily Brief. `GSheet: Append Row` had been performing a read every weekday for roughly 125 runs; the "! Daily COS Brief Tracker" sheet held its header row and zero data rows. Replaced with a Supabase upsert into `cos_brief_metrics`.
- **Times caught**: 0
- **Times missed**: 1

---

## P018: Code node whose JavaScript does not parse

- **Status**: active
- **Severity**: high
- **Category**: silent-until-runtime
- **Description**: n8n accepts any string as `jsCode`. A syntax error surfaces only when that node executes — for a node deep in a scheduled flow, that means the next morning, in production, with no earlier signal.
- **Detection**: `node --check` on every Code node's body, wrapped in an async IIFE so top-level `await` still parses. Automated as check P018 in `validate-n8n.py`. Skips silently when `node` is not on PATH.
- **Fix**: fix the syntax. By far the most common cause is a `//` comment placed **inside** an expression — a ternary, an object literal, an argument list — where it swallows the rest of the line. Put the comment on its own line above.
- **Discovered**: 2026-08-09, [8] Daily Brief. A comment written inside a ternary — `dueDateFormatted: t.due_date ? fmt(...)  // a comment : 'No date',` — ate the `: 'No date',`, so the object literal never closed and the next line failed with `Unexpected identifier 'list'`. It was introduced by an automated edit, passed every other validator check, and was only found when Alex clicked Execute step in the n8n editor.
- **Times caught**: 0
- **Times missed**: 1

---

## P019: Node typeVersion the instance does not have

- **Status**: active
- **Severity**: high
- **Category**: import-time / silent
- **Description**: A workflow JSON written against newer n8n docs or another instance can carry node `typeVersion`s the cloud instance does not have. Import does not fail: the editor shows the nodes as unknown ("?" icons) and drops their connections, so the workflow looks wired until someone reads the canvas or runs it.
- **Detection**: Automated as check P019 in `validate-n8n.py`. The baseline is the highest `typeVersion` of each node type across the **other** workflows in `n8n-workflows/` (the file being validated is excluded), raised by `scripts/n8n-version-overrides.txt` (starts empty; one `<node type> <typeVersion>` per line, added only after the version is confirmed on the instance). Above the baseline is HIGH. A node type no other workflow uses has no baseline and is MEDIUM: confirm it in the editor first. Known gap: a version that only one workflow carries counts as unconfirmed when that workflow itself is validated (on 2026-12-18 this flags If 2.3 in `p1-capture-email-contacts-crm.json`; add it to the override list if that workflow runs live).
- **Fix**: use the baseline version, or confirm the newer one on the instance (add the node in the editor and read its version) and add it to the override list.
- **Discovered**: 2026-12-18, [7] Data table retention (#21). The instance rejected httpRequest 4.5, set 3.5, switch 3.5, slack 2.7, scheduleTrigger 1.4 and convertToFile 1.2; the import showed unknown nodes and dropped 25 connections. Fixed by hand in #24 and #25.
- **Times caught**: 0
- **Times missed**: 1

---

## P020: Calling n8n's own REST API from inside a workflow

- **Status**: active
- **Severity**: high
- **Category**: security / availability
- **Description**: An HTTP Request node with the `n8nApi` credential and an `https://<instance>/api/v1/...` URL. The key behind that credential can read and change every workflow, variable and execution, far beyond what a data job needs, and the public API does not cover everything the editor does: `/api/v1/data-tables` returned `HTTP 404` on this instance.
- **Detection**: manual. Search the JSON for `n8nApi` or `/api/v1`.
- **Fix**: use the native node (here, the Data Table node: get, update, deleteRows, already proven in [1], [4] and index-clickup-lists). Keep the REST API only when no native node can do the job, and write the reason in the workflow's doc. Example of a legitimate use: `export-n8n-workflows` backs up workflow definitions, which only the API exposes (the built-in n8n node uses the same API key).
- **Discovered**: 2026-12-18, [7] Data table retention. The first manual dry run stopped on both tables with `schema: HTTP 404`. Rebuilt on native Data Table nodes the same day.
- **Times caught**: 0
- **Times missed**: 1

## Webhook path reset on import into an existing workflow (seen 2026-12-16 and 2026-12-25)
- **Description**: n8n replaces a Webhook node's `path` with a random UUID when you Import from File into an existing workflow that already listens on that path. This happens even though the file carries the correct path. The caller (for example a Missive rule) then posts to a path nothing listens on, and the workflow stops running without any error.
- **Detection**: after any import into a workflow that has a Webhook trigger, compare the node's Path with the caller's URL. For Missive, use `search_rules` with the query "webhook n8n".
- **Fix**: import, set the Path back to the caller's value, and only then Publish. Every import step for a webhook workflow lists the path to check before Publish.

---

## P021: `$now.format()` in a Code node

- **Status**: active
- **Severity**: high
- **Category**: runtime
- **Description**: `format()` is an n8n expression helper. In a Code node, `$now` and `$today` are plain Luxon DateTimes with no `format` method, so the node throws `$now.format is not a function` on every run.
- **Detection**: Automated as check P021 in `validate-n8n.py` (Code and Function nodes; comments ignored).
- **Fix**: `.toFormat(fmt)`, Luxon's own method. It works in Code nodes and in expressions.
- **Discovered**: 2026-12-26, [R6] AP Invoices, node Split Attachments (last failed 2026-12-15). Fixed on branch fix/r6-ap-format-and-package-limit.
- **Times caught**: 0
- **Times missed**: 1

---

## P022: ClickUp node "taskAttachment" resource

- **Status**: active
- **Severity**: high
- **Category**: runtime
- **Description**: The n8n ClickUp node has no attachment resource. On import, n8n drops the unknown settings and keeps only `authentication` and `resource`, so the node uploads nothing and fails.
- **Detection**: Automated as check P022 in `validate-n8n.py`.
- **Fix**: An HTTP Request node: `POST https://api.clickup.com/api/v2/task/<id>/attachment`, ClickUp OAuth credential, `multipart-form-data` with a `formBinaryData` field named `attachment` reading the binary property `data`. Take the task ID from the node that created the task, not `$json.id`.
- **Discovered**: 2026-12-27, [F2] AR (caught by the n8n AI Assistant before the backfill) and [R6] AP Invoices.
- **Times caught**: 1
- **Times missed**: 1

---

## P023: Missive or ClickUp API call with no credential

- **Status**: active
- **Severity**: high
- **Category**: runtime
- **Description**: An HTTP Request node calls `public.missiveapp.com` or `api.clickup.com` with Authentication set to None. The API answers 401, usually on the last step, after the earlier steps have already written.
- **Detection**: Automated as check P023 in `validate-n8n.py`. Pre-signed file downloads (URL is an expression) are exempt.
- **Fix**: Missive: Generic credential › Bearer › "Missive". ClickUp: Predefined › ClickUp OAuth.
- **Discovered**: 2026-12-27, [R6] AP Invoices, node Apply AP Label (caught by the n8n AI Assistant).
- **Times caught**: 1
- **Times missed**: 1
