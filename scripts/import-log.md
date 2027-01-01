# n8n Import Log

> Append-only record of every workflow validation + import.
> After each import: log what the validator caught, what it missed, and any new patterns discovered.
> This feeds back into `n8n-failure-patterns.md` to make the system smarter.

---

<!-- Template for new entries:

## [Workflow Name] — [Date]

- **JSON file**: `n8n-workflows/filename.json`
- **Validator version**: X patterns checked
- **Issues caught by validator**:
  - [P00X] Description of what was flagged
- **Issues missed by validator (found during testing)**:
  - Description → Added as P00X to failure-patterns.md
- **New patterns discovered**:
  - [P00X] Brief description
- **Debug rounds**: X (before validator) / X (after validator)
- **Notes**:

-->

## Capture Email → Contacts (normalized rebuild + attachments) — 2026-06-04

- **JSON file**: `~/alex-os-inbox/Capture Email Contacts CORRECTED.json` (n8n id `Yu2LOoEaI8ozTrgo`). Spec: `alex-os/plans/2026-06-04-crm-normalized-interactions-attachments.md`.
- **Validator version**: 13 patterns (P001–P013).
- **Issues caught by validator** (before any test — saved rounds):
  - [P003] `Build Junction Rows` convergence fired once per arriving branch (`If` + `Create Contacts`) → fixed with a Merge + `alwaysOutputData`.
  - [P001] `If`/`Create Contacts` and later `Save to Drive`/`Extract from File` feeding a Merge lacked `alwaysOutputData` → added.
  - [P011] (medium) cross-ref past the `Match Contact` HTTP node — assessed as false positive (uses `.all()`/`.first()`, not `.item`).
- **Issues MISSED by validator (found during live testing — ~3 debug rounds)**:
  - Binary dropped: `Save to Drive` chained after `Extract from File` → "no binary field 'data'". → **new P014**.
  - `$('Extract from File').item` on a sibling branch → "No path back to referenced node". Fixed with a `.all()` index-zip Code node (`Assemble Attachment Rows`). → **new P015**.
  - Missive attachment MIME split (`media_type`=`application`, `sub_type`=`pdf`) → `media_type==='application/pdf'` matched 0 of 4 PDFs. → **added to P006**.
  - Contactless-email dedup gap: the old `(contact_id, email_message_id)` unique index never fires once `contact_id` is NULL (NULLs distinct) → duplicate interactions. Fixed with `uniq_missive_email` on `(metadata->>'email_message_id')`. *(schema, not an n8n-node pattern — noted in the canonical spec DDL.)*
  - n8n Cloud Code-node **task-runner timeout** ("not matched to a runner") — transient infra, cleared on retry. Not a workflow defect.
- **New patterns discovered**: P014 (binary-consuming node drops binary in series), P015 (`.item` across branches / post-transform → no path back; use `.all()` zip).
- **Debug rounds**: ~3 (all in the attachment binary/zip area the validator didn't cover). The validator prevented the convergence rounds entirely.
- **Notes**: Verified end-to-end — 4-PDF email → 1 contactless interaction + 4 `attachments` rows (Drive links + 3K–98K chars extracted). TODO: teach `validate-n8n.py` P014 (binary-consumer-in-series) + P015 (sibling-branch `.item`) so the next file build catches them pre-test. Lessons also in memory `reference_n8n_migration_patterns`.

---

## [8] Daily Brief — strip in-flow AI synthesis (the hybrid cutover) — 2026-08-06

- **JSON file**: `relay-migration/8-daily-brief-MODIFIED.json` (n8n `[8] Daily Brief`). Spec: `alex-os/plans/dated/2026-08-05-daily-brief-augmentation-prd.md` (owner-approved improve task `95b4ddf9`).
- **Change**: the flow now runs **no LLM at all**. It gathers deterministically, assembles, and distributes; the judgment layer moved to Athena's `executive-brief` job, which augments the committed `briefs/YYYY-MM-DD/cos-brief.md` locally at ~7:55 ET (flat-rate Max, full alex-os context) instead of n8n paying the metered Anthropic API for a blinder second opinion.
- **Nodes removed (15)**: `AI Agent`, `Anthropic Chat Model` (`claude-opus-4-6`, 2048 max tokens — the metered call), `Daily Brief Prompt` (ClickUp doc `868hqzpqw`), `Structure Agent Input`, `Merge GitHub "Context"with Deterministic Data`, `Convert base64 to text`, `Merge GitHub Files`, and the seven GitHub context fetches (`CLAUDE.md`, `COS-soul.md`, `patterns.md`, `goals.md`, `mission+vision+values.md`, `Sprint`, `Sprint Week Code`, `morning brief skill`). Every one existed only to build the agent's prompt or consume its output — leaving them would have meant 8 orphaned API calls per weekday feeding nothing.
- **Nodes kept, unchanged**: the whole deterministic gather (GCal, ClickUp ×5, Missive ×3, GDrive ×2, weekly goals), `Wait for All Data`, and all five outputs (Missive email, ClickUp task `901113252145`, GDrive doc, GSheet row, `Commit brief to alex-wiki` → `briefs/{{date}}/cos-brief.md`).
- **Nodes edited (2)**:
  - `Deterministic Assembly` — retargeted the two AI-Agent references (placeholder comment + the Monday week-ahead line, which now names Athena), and added a **Source Health** footer: one deterministic line per feed, computed from data already in scope, zero extra API calls. Green means the upstream node *resolved* (zero rows is a legitimate answer on a clear day); red means the branch never produced output. With no LLM left to narrate a missing source in prose, this is what makes the 6/29-class silent break visible.
  - `Build Metadata` — kept as the splice point, but swaps `[COS_ASSESSMENT]` for a pending-judgment notice plus the `<!-- ATHENA_JUDGMENT_LAYER_PENDING -->` marker that `alex-os/scripts/brief-augment.py` keys on. The notice tells the reader, in the brief itself, that the data is complete and unenriched — a raw base can never be mistaken for a finished brief.
- **Rewiring**: `Deterministic Assembly → Build Metadata` directly (was: → Merge GitHub "Context" → Structure Agent Input → Daily Brief Prompt → AI Agent → Build Metadata).
- **Validator**: 13 patterns. **Before: 9 high, 4 medium. After: 0 high, 4 medium.** All 9 high-severity [P001] findings were missing `alwaysOutputData` on feeders into the two AI-context Merge nodes — removing the subtree removed the findings with it, rather than papering over them. The 4 medium are pre-existing and unchanged by this edit: three [P011] cross-reference warnings (assessed as false positives — the Code nodes use `.first()`, not `.item`) and one [P013] Drive-upload retry note (single-item upload, not a bulk path).
- **Testing before handoff** (no n8n import yet — that's Alex's manual step): both edited Code nodes were extracted and executed under Node with stub `$()`/`DateTime` shims, across three fixtures — all feeds healthy, all feeds dead (every branch throws), and all feeds resolving but empty. Confirmed in each: the node runs, `[COS_ASSESSMENT]` is always spliced (no placeholder can ship raw), the Source Health block renders the right colour, and an empty-but-working feed reads green rather than crying wolf.
- **Debug rounds**: 0 (not yet imported).
- **Notes**: rollback is one step — re-add the `AI Agent` + `Anthropic Chat Model` nodes and restore the old two-line `Build Metadata` replace() from git history. The deterministic base is unchanged throughout, so rollback is never a data migration. The retired prompt lives at `alex-os/agents/chief-of-staff/cos-assessment-prompt.md` (banner-marked) and ClickUp doc `868hqzpqw` is no longer fetched and can be archived.

## [8] Daily Brief — legibility pass: HTML email + markdown structure — 2026-08-06

- **JSON file**: `relay-migration/8-daily-brief-MODIFIED.json`. Follows the hybrid cutover entry above, same import.
- **Root cause of the bad email**: `Missive: Email Brief` shipped `briefMarkdown` straight into `drafts.body`. Missive's body is **HTML**, so `**bold**` rendered as literal asterisks, `[label](url)` as literal brackets, and every newline collapsed into one wall of text. Identical to the bug fixed in `2c` on 2026-08-05 ("Body shipped raw markdown (Missive renders literal ** and -)") — `[8]` never got the same treatment.
- **Node added (1)**: `Render Email HTML`, a Code node between `Collect Artifact URLs` and `Missive: Email Brief`. Converts the markdown to email-safe HTML — h1/h2/h3, bullets (with indented continuation lines folded into the same `<li>`), blockquotes, tables, rules, bold/italic/code, links. No npm (Code nodes have none), no layout tables, and **no background or body-text colours** so the reader's own light/dark handling wins; only structure, spacing and link colour are inline-styled. Escapes first, then applies inline rules, so brief content can never inject markup. Also builds the subject.
- **Node edited — `Missive: Email Brief`**: body is now `$json.briefHtml`; subject is `$json.emailSubject` (`Daily Brief — Mon August 10 · 2 meetings (1.5h) · 8.5h free · 2 overdue`), capped at the three load-bearing counts so mail clients don't truncate it.
- **Node edited — `Deterministic Assembly`**: markdown structure, which improves ClickUp/Obsidian/Drive at the same time, not just email.
  - An **at-a-glance line** under the title (meetings, hours free, overdue, due today, needs reply, goal %) — also the email preview text, so it earns its place twice. Emitted as a placeholder and filled at the end, since the counts don't exist until every section has been built.
  - Bold-paragraph pseudo-headings (`**Due Today:**`) became real `###` headings — nine of them. Bold paragraphs give no outline in Obsidian, no hierarchy in the HTML, and no anchors in ClickUp.
  - Bare `None` became italic, specific empty states (`*Nothing overdue.*`).
  - Calendar rows: `10:00–11:00 AM · Title` (one meridiem when both ends share it), attendees on a muted second line, agenda link on a third — instead of everything crammed into one parenthesised run-on.
- **Node edited — `Build Metadata`**: forwards `atAGlance` so the renderer can build the subject.
- **Validator**: 0 high, 4 medium — unchanged by this pass (the 4 medium are the same pre-existing ones).
- **Testing**: the three-node chain (`Deterministic Assembly` → `Build Metadata` → `Render Email HTML`) executed under Node with stub shims across a full day, an all-feeds-dead day, and a table-bearing input. The output HTML was parsed for well-formedness (124 tags, zero unclosed, zero mismatched) and asserted to contain **no** surviving markdown — no `**`, no `](http`, no `^#`, no HTML comments. 13 anchors, 9 h2, 9 h3, 27 li.
- **Notes**: markdown stays canonical everywhere; the HTML is a rendering built at the last step and used only for the email. Anything writing into the brief writes markdown, never HTML.

## [8] Daily Brief — capacity math rebuilt (three live wrong-number bugs) — 2026-08-06

- **JSON file**: `relay-migration/8-daily-brief-MODIFIED.json`. Same import as the two entries above.
- **Trigger**: Alex read "98 hours free" on a preview. I had called that a test-fixture artifact. It was not — the same class of number ships in production. Reproduced by running the pre-fix `Deterministic Assembly` under `TZ=UTC` (what n8n Cloud runs) against his real 2026-08-06 calendar.
- **Bug 1 — timezone.** The work window was built as `new Date(); setHours(8,0,0,0)` — the **n8n server's** local time. This workflow pins no timezone and n8n Cloud runs UTC, so the window was really **04:00–14:00 ET** while every printed time is ET. On a clear day the old code printed `Largest free block: 4:00 AM – 2:00 PM`. On Alex's 8/6 calendar it printed `Largest free block: 4:30 PM – 9:45 PM (5.3 hours)` — a block that runs past the window's end and straight through the evening.
- **Bug 2 — out-of-window meetings charged to the in-window budget.** `freeHours = 10 − TOTAL meeting hours`. Alex's recurring 9:45–11:00 PM block was subtracted from the 8–6 budget it was never inside: 4.5h free reported where the truth was 6h.
- **Bug 3 — nothing clamped an event to today.** Google Calendar returns events that merely **overlap** the requested range, so a multi-day timed event (a trip, a conference) arrives with a `startTime` days earlier. Old code, two events, one of them a week-long trip: `2 meetings (178 hours)`. That is the "98 hours" Alex saw.
- **Also fixed — double-counted overlaps.** Two meetings sharing a slot (his 10:30–11:15 and 11:00–12:00 on 8/6) were counted twice. Spans are now merged before measuring: a double-booked hour is one hour of his day.
- **Fix**: all arithmetic moved to Luxon in `America/New_York` (`DateTime` is already available in n8n Code nodes; `today` was already zoned). Every event is intersected with today's window before it can influence a number; the window is walked once for merged busy time and the largest true gap; out-of-window meetings and multi-day events are reported on their own lines instead of silently distorting the totals; a multi-day event's row renders as `Multi-day` rather than a plausible-looking time of day belonging to another date.
- **Verified**: the three-node chain executed under **both** `TZ=UTC` and `TZ=America/New_York` with **real Luxon** (not a stub) across Alex's actual 2026-08-06 calendar shape, a multi-day-event day, and a clear day. Output is byte-identical across the two server timezones — the class of bug is structurally gone, not just papered over for one zone. Before/after on his real calendar: free 4.5h → 6h; largest block `4:30 PM–9:45 PM` → `12:00 PM–2:30 PM`; multi-day day `178 hours` → `24h today, 1 multi-day event flagged`.
- **Validator**: 0 high, 4 medium — unchanged.
- **Lesson for the next Code node**: `new Date()` in an n8n Code node is **server-local**, not workflow-local. Anything date-arithmetic-shaped must use `DateTime` (Luxon) with an explicit zone. Adding to `n8n-failure-patterns.md` as a candidate pattern.

## CRM capture identity + legacy reverse retirement — 2026-09-14 (prepared, not imported)

- **Files**: `n8n-workflows/capture-email-contacts.json`, `n8n-workflows/clickup-contact-review-supabase-reverse.json`; read-only lookup, synthetic tests/fixture and `scripts/docs/crm-capture-identity-primer.md` complete the separate seven-file build.
- **Behavior**: preserve known/rejected/merged identities; hold ambiguity; one create attempt with explicit HTTP/transport handling and fresh lookup; defer named exceptions until successful links and attachment work finish. The old reverse source is inactive with all nine nodes retained. Weekly reconciler remains the review writer.
- **Validation**: actual JavaScript/expression tests plus pinned offline PostgreSQL role/RLS, identity-path, whitespace, scalar owner completeness and concurrent INSERT checks. Both workflow validators report zero HIGH findings. Four capture P011 advisories remain: two existing attachment references are untouched; Resolve uses the complete Participants collection keyed by email, and Build Junction Rows uses the one Create Interaction ID. They do not depend on transformed item pairing.
- **New pattern**: PostgreSQL `E'\v'` means letter v, not vertical tab. The lookup uses the exact JavaScript whitespace character set; synthetic fixtures include leading/trailing v, actual VT, NBSP and BOM. Conditional Merge waiting was removed: the retained Merge Participants name is a Code gate on an explicitly ordered v1 branch.
- **Limits**: no full local n8n engine test, live import, deactivation, new SQL/guard deployment, live synthetic write or historical apply. Supervised engine/error-visibility smoke and human merge/deployment gates remain; see the primer.
- **Receipts**: exact candidate/test/review/merge/deployment hashes and results belong in `~/alex-os-outbox/build-runs/357-2026-09-06-01a074b6/crm-recovery-coordination-2026-09-13/n8n-approved-20260914/`. A later review verdict is not asserted here and does not require editing the reviewed candidate to record it.

- **Consolidated review repair**: locally hold invalid/oversized/control/Unicode and >1,000 overflow participants; exclude them from both RPC batches while preserving valid links and indexed exceptions. The read-only lookup now rejects non-BYPASSRLS/non-superuser callers before silent RLS filtering; SQL privileges remain invoker-bound. Capture ships active:false, and edited/new node positions are distinct. Added mixed-input/boundary/overflow and unsupported junction-receipt tests. The primer now gates activation on actual credential visibility, active-state and junction shape/readback, distinguishes the unmodified-base preflight from the candidate, and states preserved BCC exclusion plus the fatal-attachment diagnostic limit. Guard sentinel and committed operational constants remain unchanged; parent-only review abstractions are never import artifacts. A second independent verdict is still recorded outside source.

## Abel meeting pipeline — [1] Capture Transcript, [2] Notify of Meeting Tasks, [5] Draft Follow-Up Email — 2026-10-26 (prepared, not imported)

- **JSON files**: `n8n-workflows/1-capture-transcript.json`, `n8n-workflows/2-notify-of-meeting-tasks.json`, `n8n-workflows/5-draft-follow-up-email.json`. ClickUp card `868kwvxfy`; bug list `alex-os/logs/abel-prompts-refresh/AUTOMATION-BUGS.md`.
- **Validator version**: 16 patterns, with P001/P003 now branch-aware (see below).
- **Bug 1 — [1] Categorization Agent had no client list.** The `<LIST OF CLIENTS & PROSPECTS>` block held a placeholder sentence. Added two nodes between `Meeting Types` and `Categorization Agent`: `BD Pipeline` (ClickUp getAll, list `901113925326`, returnAll, closed included; existing ClickUp credential; retries, then continues on error) and `Client List` (Code: one block grouped by the 🏷️ Category label, one line per record with its 🎢 Stage, "record closed" when closed; rows with no Category dropped; descriptions never read). The prompt block now renders `{{ $json.client_list }}`. Source choice: BD Pipeline is the only ClickUp list carrying relationship category and stage, and it is current. The `Clickup Clients` data table (from `index-clickup-clients`, source CRM Company `901107881838`) was rejected: no stage, 3CV hand-offs still listed as clients, current pipeline absent, and its ClickUp getAll has no returnAll, so it caps at 50 of the list's 59 rows.
- **Bug 2 — [5] Get Template.** `link.split('/t/').last()` → regex extract `(?<![a-z0-9])868[a-z0-9]{6}(?![a-z0-9])`. Handles a bare URL, a URL with the workspace segment, a markdown link and a code span; returns `''` on null.
- **Bug 3 — [5] Decider.** The system message said `hitl_needed` is `"yes"`/`"no"`; the parser requires a boolean, and `If HITL?` tests it for truthiness, so a string `"no"` would have opened the HITL path. Prompt and parser description now say `true`/`false`.
- **Bug 4 — validator [P001]/[P003].** Baseline 16 / 4 / 14 high (27 P001 + 7 P003). Most were false positives: sources on opposite outputs of one IF/Switch, separate triggers, or a retry loop. The validator's literal fixes would have broken two flows (`alwaysOutputData` on `If HITL?` and `HasCalendarEventUid` injects an empty item on output 0 and fires the true branch; a Wait-for-All Merge on exclusive branches never completes). Changed `validate-n8n.py` so P001/P003 skip exclusive branches, loop-backs, and a source that dominates its sibling; P003 still fires when the target aggregates across items. `alwaysOutputData: true` added to the 11 remaining genuine merge sources: [1] `Create Meeting Note`, `Update Meeting Note`, `Edit Fields`; [2] `Tasks`, `Send a message`, `with Slack Buttons`, `List Accessory`; [5] `Merge1`, `Remove form`, `Capture HITL Response`, `Set Organized By Alex`. Each always emits at least one item when it runs, so the flag only acts as a safety net.
- **Result**: all three exit 0 with zero high. [5] keeps two pre-existing medium findings (P004 `Add Missive Button`, P006 Missive post body), out of this card's scope. Fleet-wide, the validator change alters only P001/P003 counts; every other pattern is identical across all workflows, and the one genuine P003 elsewhere (`3-create-crm-insights` → `Aggregate`) is still caught.
- **Tests**: `scripts/tests/test_abel_meeting_pipeline.py` (15 tests, hermetic: shipped expression and Code node run under `node`; synthetic graphs for the validator).
- **Rollback**: re-import the pre-change JSON from git (`git show <parent-of-merge>:n8n-workflows/<file>.json`); revert `scripts/validate-n8n.py` in the same commit range.
- **Data issues found, not fixed (ClickUp, owner's call)**: BD Pipeline has MCM as Closed with Stage Proposal (should be Won and open while live), Tequila Syndicate still labeled Client, and no rows for SyncWords or Bauer Media. The classifier sees exactly what the list says.
- **Debug rounds**: not imported yet. After the first live meeting, check the `Categorization Agent` input shows the list and the bucket is right.

## [3] Create Tasks from Slack Email To-Do, [4] Create Tasks from Slack — verbatim titles — 2026-10-29 (prepared, not imported)

- **Bug**: a Slack-approved "Waiting on Pete Crofut: …" was created in ClickUp as "Follow up with Pete … (Kendra Fidlin)" (868mpmaaz). Two causes: the `Create Task` name expression appended ` (assignee)`, and the Task Generator Agent's rule only said "use Abel's title if present", so the model paraphrased it. Athena's waiting-on pass keys on the `Waiting on ` prefix.
- **Fix (both workflows)**: name expression is now `{{ String($json.task.name ?? '').trim() }}`; owner stays in `assignees` only. Generator rule: copy the approved title verbatim (Abel's, or a human's replacement from the thread), keep prefixes, never rephrase into "Follow up with …", never add the owner; generate a title only when none exists.
- **Validator**: 9 high on each file before and after (pre-existing P001/P003 findings, unchanged by this edit; not in scope).
- **Tests**: `scripts/tests/test_abel_task_titles.py` (shipped expression under `node`; prompt rule present in both).
- **Rollback**: re-import the pre-change JSON from git.
- **After import**: approve one Abel task list in Slack containing a `Waiting on …` item; confirm the ClickUp title matches the Slack text exactly and the owner shows only as assignee.

## [5] Draft Follow-Up Email — Kendra reviews every Abel draft — 2026-11-02 (prepared, not imported)

- **Ask (Alex)**: Kendra reads Abel's drafts before Alex does, and at least has visibility. Missive's API has no @mention for integration posts, so the route is assignment.
- **Change**: `Draft in Missive` now sends `add_users` + `add_assignees` = Kendra (`2bb2e9c3-4618-4a70-8d41-b7b5b50cd489`, `docs/tech-stack-profiles.md` in alex-os). Access lets her open drafts on Alex's from-address; assignment puts each draft in her Inbox with a notification.
- **Not changed**: Abel's Slack confirmation and Missive notification post still reach Alex at once. Holding them until Kendra signs off is a separate change.
- **Validator**: 0 high, 2 medium (pre-existing P004, P006).
- **Tests**: `scripts/tests/test_abel_meeting_pipeline.py` `DraftReviewedByKendra` (body renders to valid JSON, Kendra in both fields).
- **Rollback**: re-import the pre-change JSON from git.
- **After import**: on the next Abel draft, Kendra sees it in her Missive Inbox, assigned to her; the draft opens for her.

## [5] Draft Follow-Up Email — template-first drafting + Draft Check + one redraft — 2026-11-02 (prepared, not imported)

- **Problem (Alex)**: the first post-fix draft (Brian Ring, Networking Thank You) read as AI: 126 words, restated Alex's positioning, "sounding board", "I really like", "feels like". The template (868kwth55) was right; the drafting prompt pulled against it ("polished client-facing", "professional, and warm", "enough context… key decisions and next steps", "Do not ask follow-up questions") and nothing enforced the HARD RULES.
- **Prompt (Follow Email Draft Agent)**: HARD RULES are limits that override every other instruction; write plain and short, match the examples' length; never restate Alex's positioning or summarize unless the template asks; filler/effusive words banned; if the template needs a moment the notes lack, leave a bracketed note for Alex instead of inventing one; 3CV sender address removed.
- **New nodes**: `Draft Check` (Code: template sentence limit, ≤18 words per allowed sentence, no sentence over 30 words, dashes, semicolons, template + scrub-list banned phrases, placeholders) → `Redraft?` → `Redraft Agent` (same prompt + previous draft + violations; own model and parser nodes) → `Draft Check 2` → `Split Internal & External Recipients`. Clean drafts skip the redraft.
- **Missive note**: Abel's note now ends with "Passed the template check (N words)" or "⚠️ Needs a human pass (after N drafts): …".
- **Offline proof** (Claude Sonnet as a proxy for gpt-5.1, Brian's notes): new prompt → 84 words, 2 violations ("just", one long sentence) → redraft → 65 words, 0 violations. The old live draft fails the check on 6 counts; the template's own example passes.
- **Validator**: 0 high, 2 medium (pre-existing P004, P006).
- **Tests**: `scripts/tests/test_abel_meeting_pipeline.py` `DraftVoiceCheck` (shipped check code under `node`).
- **Rollback**: re-import the pre-change JSON from git.
- **After import**: next follow-up draft, read Abel's Missive note for the check line; open the n8n run to see whether `Redraft Agent` ran.

## Abel + model routing batch — 2026-11-25 (imported by Alex, 11/25 evening)

- **Files**: `~/alex-os-inbox/2026-11-25-n8n-rebased/` (README §5–7, MODEL-INVENTORY.md); rebased on the 11/25 live exports in `~/alex-os-inbox/2026-11-25-n8n-live-exports/` (these are the rollback files). Generator: `~/alex-os-outbox/build-prompts/abel-clickup-dedupe/rebase-2026-11-25/`.
- **Index Clickup Lists**: allowlist version (Code node "Allowed Sources": Current Clients, Referrals, Content Writing, Business Development 901114096353, AHB Support | Vendors & Partners, Conferences, Reactive Task Pipeline + Shit to Buy, Improve Task Pipeline; sub-folders and archived lists excluded; prune of rows not seen, guarded). File: `~/alex-os-inbox/2026-11-25-index-clickup-lists-allowlist/`. Rollback: `ROLLBACK-original-2026-11-24.json`.
- **[tool] Abel Find Existing ClickUp Task** (new; native OpenAI nodes on `$vars.Model_Classify`), **[2] Notify of Meeting Tasks**, **[2] Notify of Email To-Dos**, **[4] Create Tasks from Slack**, **[3] Create Tasks from Slack (EMAIL TO DO)**: Abel duplicate check (ships OFF: `Abel_Dedupe_Enabled=false`); Kendra (U09M2QMJACF) counted with Alex as approver; owners limited to Alex / Kendra / Jay / AHB-Agents / FYI-no-owner (no silent default); priority and due date from the transcript, shown at the list step; `skip N` thread reply; failed check posts to #meeting-flups; classifier models on `$vars.Model_Classify`.
- **[5] Draft Follow Up Email**: drafting nodes swapped to Anthropic (`Claude Draft Model`, `Claude Redraft Model`, `$vars.Model_Draft` = claude-opus-5-5, credential `2026.11.25-anthropic-api-key`); Decider on `$vars.Model_Classify`. Route Guard (11/10) was already live. 13 pre-existing validator highs unchanged.
- **Abel Dedupe weekly count**: new, active.
- **Variables added**: `Abel_Dedupe_Enabled`, `Abel_Dedupe_CrossOwner`, `Abel_Dedupe_Approver_Slack_IDs`, `Model_Classify`, `Model_Draft`. Data table: `Abel Dedupe Log`. People tables: Jay (87474712), AHB-Agents (87493089).
- **Validator**: 0 high on all but [5] (13 pre-existing).
- **Live check pending**: first real meeting (list-picker shows meeting name; Due lines; owners; Claude draft in Missive).

## [7] Data table retention — 2026-12-12

- **Pre-import validator PASS.** `python3 scripts/validate-n8n.py n8n-workflows/7-data-table-retention.json` checked 29 nodes, including 13 Code nodes, against 16 patterns plus general checks. Zero findings.
- **Offline checks.** Six fixture groups passed against the exported graph with simulated n8n, Drive and Slack responses. They cover the 14/30/180-day thresholds around DST, unknown ages, empty payloads, 60/90-day rows, backup and schema failures, partial apply, retries, concurrent edits, and 2,501 rows across 101 reads.
- **Import pending.** Alex imports inactive, archives the 14-day email pruner, and reviews the first whole-workflow dry run. Cloud credentials, Drive permissions and actual storage savings await that run and the first apply.
- **Capture Missive Emails.** Model1 uses `gpt-5.2` and Model2 uses `gpt-5-nano` for Meeting Overview. Both Chat Model nodes are version 1.2. Model2 needs separate retirement review.
- [Retention policy, backup and recovery](docs/data-table-retention.md)

## Calendar rules: [C1] Calendar Rule Check, [R2c] slot selection, [8] brief line — 2026-12-16 (prepared, not imported)

- **Ask**: move Alex's calendar rules (agreed 12/16, Circleback `4vRzXDq5DS84d1qZzQCGI`) into n8n so Reclaim can be cancelled and Kendra can edit the rules. Plan: `~/alex-os-outbox/2026-12-16-kendra-calendar/2026-12-16-CALENDAR-AUTOMATION-PLAN.md`. Brief: `~/alex-os-outbox/build-prompts/n8n-calendar-rules/BUILD-PROMPT.md`. This is the first of two PRs; `[C2] Calendar Buffers` (and the `[R2d]` change it needs) follows, so Reclaim stays until then.
- **Files**: new `n8n-workflows/c1-calendar-rule-check.json` (ships inactive); patched `r2c-scheduling-draft-assistant.json` (Extract Parser + one prompt paragraph, new `Get Calendar Rules` node, `Slot Engine (Code)`) and `8-daily-brief.json` (new `Calendar Rule Line` node between `Format Calendar` and `Wait for All Data`, one line in `Deterministic Assembly`). Rules seed `n8n/calendar-rules/calendar-rules-seed.csv`. Shared logic `n8n/code-nodes/calendar-rules-engine.js` (whole, including the buffer planner C2 will use, so C1 and R2c need no re-import when C2 lands) + wrappers, generated by `scripts/build-calendar-workflows.py` (builds C2 and patches R2d only when C2's files are present). Docs `scripts/docs/calendar-rules/` (README, Kendra's HOW-TO-EDIT-A-RULE, TEST-PLAN).
- **Before import, create**: Data Table `Calendar Rules` from the seed; variables `Calendar_Rules_Table_Id`, `Calendar_Rules_C1_Workflow_Id` (after C1 is imported). Credentials referenced: `AHB Advisors Calendar`, `Abel N8N Token`. No model nodes added.
- **Validator**: C1 PASS (0 high, 0 medium). R2c 0 high, 2 medium (P006, pre-existing). [8] 0 high, 3 medium (P011, pre-existing).
- **Tests**: `scripts/tests/test_calendar_rules.py` (C2 and R2d checks skip themselves without C2's files), hermetic (shipped Code-node JavaScript under `node`, mocked n8n globals). Covers the three acceptance tests, the real 12/16–12/17 calendar (Prodege readout passes; lunch + Alex Time flagged), dedupe, a C1/R2c parity sweep across every seed type, the review fixes (exact Reclaim strings, 15-min default pad, no Intro default without a thread, rules-read fallback), R2c Friday-first for unknown inbound, Europe 8:30 around the Mastercard daily, DST, rebuild-in-sync.
- **Webhook check after import**: R2c's `Missive Webhook Connection` path must stay `d3f7a9c2-6b1e-4a80-9d54-scheduling2c01`.
- **Rollback**: deactivate C1; re-import the pre-change R2c and [8] JSON from git.
- **After import**: run `scripts/docs/calendar-rules/TEST-PLAN.md`.

## Calendar rules, part 2: [C2] Calendar Buffers (dry run), [R2d] buffer skip — 2026-12-17 (prepared, not imported)

- **Ask**: the second of the two calendar-rules PRs. C2 keeps "Buffer: <meeting>" events before and after every meeting whose type has `creates_buffers` = `true` in the `Calendar Rules` Data Table, so Reclaim's Decompress and Travel blocks can go and Reclaim can be cancelled. Brief: `~/alex-os-outbox/build-prompts/n8n-calendar-buffers-c2/BUILD-PROMPT.md`. The code is the carried round-7 design from the first PR's pre-close (six review rounds), split out on 12/17.
- **Files**: new `n8n-workflows/c2-calendar-buffers.json` (ships inactive, dry run) and Code-node wrappers `n8n/code-nodes/c2-normalize-trigger.js`, `c2-plan-window.js`, `c2-plan-buffers.js`; patched `r2d-detect-conflicting-events.json` (two inserts so a C2 buffer never raises a conflict task). The engine already shipped with part 1 and is unchanged. Two small changes from this build's review: the generator makes `Find Existing Buffers` continue on error (a failed query skips only its meeting), and `c2-plan-buffers.js` skips ended meetings without buffers and DMs Kendra when a meeting or its buffers cannot be read (state-table rows S43, S25, S26). The tests gained those rows and a fixed clock. With C2's files present the generator writes 5 workflows. C1, R2c and [8] JSON are byte-identical to part 1, so nothing already imported is re-imported. Docs: C2 sections in `scripts/docs/calendar-rules/` README, TEST-PLAN (Parts C and D) and HOW-TO-EDIT-A-RULE; new `C2-STATE-TABLE.md`.
- **Before import, create**: variable `Calendar_Buffers_Dry_Run` = `true`. Credentials referenced: `AHB Advisors Calendar`, `Abel N8N Token`. No model nodes added.
- **Validator**: C2 0 high, 3 medium (P011 on `Plan Window` and `Plan Buffers` cross-referencing `Normalize Trigger` / `Find Existing Buffers` through the per-meeting HTTP nodes: intended; both run once per meeting, so the lists stay index-aligned, and the re-read meeting's id is checked). R2d 0 high, 1 medium (pre-existing). C1 PASS.
- **Tests**: `scripts/tests/test_calendar_rules.py`, 961 checks, hermetic. The C2 part runs the shipped Code nodes against a simulated Google Calendar: dry-run add/move/remove, live-mode refusal of untagged events, a write failing at every step, racing runs, a hand-deleted buffer staying deleted, delete then restore, out-of-order triggers, the loop breaker, and every row of `C2-STATE-TABLE.md`; plus the R2d buffer skip and rebuild-in-sync.
- **C2 buffer state**: Google assigns buffer ids; C2 finds buffers by `privateExtendedProperty` tag query and keeps `aosBufferMade_<side>` / `aosBufferSuppressed_<side>` on the meeting. No buffer state is kept in n8n; static data holds only two guards per meeting (newest `updated` acted on, loop counter). Every C2 calendar write continues on error into its own Kendra DM node; the dependent step (Mark after Create, Delete after Unmark) is skipped. C2 plans from the meeting re-read after the buffer query (`Get Meeting`), never the trigger copy, and skips unreadable or older re-reads; every write chain ends with a meeting write (moves and duplicate deletes add an `aosBufferSync` stamp) so one more run checks the result; loop breaker after four changing runs in ten minutes.
- **Unverified until the first live check** (TEST-PLAN Part D, Step D2, one step each): the `privateExtendedProperty` query; that a PATCH to private properties merges keys; PATCH on a cancelled (deleted) meeting.
- **Rollback**: set `Calendar_Buffers_Dry_Run` = `true` or deactivate C2; re-import the pre-change R2d JSON from git (keeping it is harmless).
- **After import**: run TEST-PLAN Parts C and D. C2 stays dry run until Alex sets `Calendar_Buffers_Dry_Run` = `false` after a week of DMs.

## [7] Data table retention on native Data Table nodes — 2026-12-18 (prepared, not imported)

- **Why**: the first manual dry run of [7] (#21, fixed #24/#25) stopped on both tables with `schema: HTTP 404` from `/api/v1/data-tables`. Alex: rebuild on the native Data Table node and drop the n8n API credential.
- **Change**: every n8n REST call (Read schema, Read highest ID, Read row page, Blank heavy fields, Delete expired row) is now an `n8n-nodes-base.dataTable` v1 node, one per table and operation (get, update, deleteRows, the operations already proven in [1], [4] and index-clickup-lists), each followed by an Aggregate v1 node. No `n8nApi` credential and no `/api/v1` URL remain. Drive and Slack nodes unchanged. The schema call is gone: columns come from the rows. The native get has no proven sort, so the scan probes for the highest ID and reads ID windows of at most 25 rows (detail in `docs/data-table-retention.md`). Safety properties kept: dry run unless `Retention_Apply` is exactly `true`, full CSV backup before any write, fixed scan ceiling, at most 25 rows per page, writes match ID and `updatedAt`, one Slack summary. 33 nodes (was 29).
- **Validator**: 0 high, 1 medium (P019: Convert to File 1.1 is the repo's only Convert to File; confirmed when this import loads it). New check P019 (node versions) and pattern P020 (n8n REST API from a workflow) added; `scripts/n8n-version-overrides.txt` starts empty.
- **Tests**: `node --test scripts/tests/data-table-retention.test.cjs` (Luxon 3 on `NODE_PATH`), 9 tests against a simulated Data Table node: ascending, descending and shuffled row order give identical results; sparse IDs; a full wide window re-read; 2,501 rows in 101 pages; read, column and upload failures; partial apply; concurrent edit. `python3 scripts/tests/test_validate_node_versions.py`, 11 tests.
- **Before import**: none. Credentials referenced: `AHB Advisors Google Drive`, `Abel N8N Token`. No model nodes.
- **Import**: into a new blank workflow, inactive. Success = one Slack summary with non-zero scanned counts for both tables.
- **Unverified until the first apply**: whether the `updatedAt` equality filter matches on this instance. If it does not, every candidate reports changed/gone and nothing is written.
- **Rollback**: deactivate [7]; nothing else depends on it.

## [8] Daily Brief: ClickUp paging + Source Health names the failed relay — 2026-12-25 (prepared, not imported)

- **Why**: studio-orch brief inventory, 12/24. (1) `CU: My Tasks (Alex)` fetched one 100-task page with no paging, so the brief always read "100 overdue". (2) When the News Brief or Notification summary relay missed a day, the brief said only "Not available", and Source Health showed it green ("no doc found for today").
- **Change** (base: auto-export 5eec83e, the live version as of 12/16):
  - `CU: My Tasks (Alex)`: HTTP Request pagination, `page` = `$pageCount`, stops on `last_page` or a short page, 20 pages max (2,000 tasks), 250 ms between calls.
  - `Categorize My Tasks`: reads every page, removes duplicate ids, returns `fetch` = pages, tasks and truncated.
  - `GDrive: Get Today's News Brief` / `GDrive: Get Yesterday Notifications`: Advanced Search over the last 30 days (`name contains … and modifiedTime > …`), return all, always output data.
  - `Format News Doc` / `Format Notif Doc`: pick the expected day's doc by its `[YYYY-MM-DD]` title, and return `feed` with the relay name, the expected date and the last date it worked.
  - `Deterministic Assembly`: the News section names the relay, the missing date and the last date it worked, with a link to that last doc. Source Health has a third state: amber for a feed that ran but has a gap (a missing doc, or task paging stopped at 20 pages). Red stays "FEED DID NOT RUN".
  - Workflow setting `timezone` = `America/New_York` restored. #19 set it, but the live export has none, so the 07:45 cron runs in the instance's zone.
- **Validator**: 0 high, 3 medium. The 3 mediums are the same P011 findings already present on main (`Filter & Format Emails`, `Collect Artifact URLs`), so this change adds none.
- **Tests**: `NODE_PATH=<luxon 3> node scripts/tests/daily-brief-paging-health.test.cjs`, 15 checks, all pass. Covers 3 pages with a duplicate (236 tasks, not 100), truncation at 20 pages, an empty response, today's doc found among 30 days, a 3-day gap, no history, the end-to-end Markdown for each state, and an unchanged red for a node that never ran. `python3 scripts/tests/test_daily_brief_contract.py` passes; it failed on main only because the timezone was missing.
- **C1 interaction**: the #22 `Calendar Rule Line` patch is not in the live export. `scripts/build-calendar-workflows.py` still finds its anchor exactly once in this file, so C1 can be re-applied on top later.
- **Expect after import**: the overdue count goes up to the true number (more than 100), not down. Every overdue task is still listed in the brief.
- **Unverified until the first run**: that Drive v3 Advanced Search applies the folder filter alongside the raw query, and that ClickUp returns `last_page` on `/team/{id}/task`. If `last_page` is missing, the short-page rule still stops it.
- **Rollback**: re-import `git show 5eec83e:n8n-workflows/8-daily-brief.json` into [8], then Publish.
## [R2b] / [R2c] classifier input + [6] export loop — 2026-12-25 (prepared, not imported)

- **Why**: Alex's error screenshots of executions 98356, 98348 and 98136, taken 12/25.
- **R2b and R2c: the AI step read the wrong input.**
  - A duplicate-marker check sits between `Flatten Messages` and `Classify with AI`: `Check Avails Marker` / `Avails Already Checked?` in R2b, and `Check Existing Draft Marker` / `Already Drafted?` in R2c. It was first seen in the 8/9 auto-export.
  - The classifier prompt still read `$json.messagesText`, and `$json` there is the marker's Missive comments response. Every new conversation therefore reached the model with an empty thread.
  - The model then replied in prose ("I don't see any email content"), and the structured parser failed with "Model output doesn't fit required format".
  - Inferred: every new invitation and scheduling email has failed since about 8/9, without alerting anyone, because neither workflow had an error workflow. To confirm from the execution history once the API loader lands.
- **R2b and R2c change**: the prompt now reads `$('Flatten Messages').first().json.messagesText`. Nothing else changed.
- **[6] Export Meeting Notes: a re-export loop.**
  - `Update row(s)` stamps `exportedToSheetAt = $now`. The Data Table then sets `updatedAt` a moment later.
  - So the `Filter` test "exported before updated" was true for every exported row, and all of them were re-sent on every run. That is up to 50 per branch, given the Data Table get's default limit.
  - The result was hitting the Sheets quota ("Write requests per minute").
- **[6] change**:
  - `Filter` now compares against `updatedAt` minus 2 minutes, so a row edited within 2 minutes of export is not re-sent until its next edit.
  - The Sheets write retries 3 times, 5 seconds apart.
- **Error workflow**: the R2b and [6] files now carry `settings.errorWorkflow = R13PnWNc00iTwmk7` (Abel Error Handler v2 (trial)), so importing them keeps Alex's 12/25 trial setting. R2c is left without one; it joins the batched rollout for the 18 workflows that have none.
- **Files**:
  - `n8n-workflows/r2b-check-avails-for-invitations.json`: the live version plus the fix.
  - `n8n-workflows/6-export-meeting-notes-to-google-sheets.json`: the live version plus the fix.
  - `imports/2026-12-25-r2c-scheduling-draft-assistant-IMPORT.json`: the live export e0c9482 plus the fix only.
  - `n8n-workflows/r2c-scheduling-draft-assistant.json`: the repo copy, which also carries the unimported C1 calendar-rules patch (#22). It gets the same one-line fix, so the later C1 import keeps it.
- **Validator**: every finding is the same as on main. R2b has 3 medium (2× P006, P016); R2c has 2 medium (P006). [6] has 2 high (P001 on `Filter` and `Get row(s)` feeding `Merge`). P001 is a false positive here: an empty Filter output is now the normal case, and adding Always Output Data would push a blank row into the Sheet.
- **Tests**: `node scripts/tests/r2-classify-and-6-export.test.cjs`, 10 checks, all pass.
- **After import**:
  - R2b's webhook path must still be `b2c9e4f1-7a3d-4e58-9c21-avails2b0001`, and R2c's `d3f7a9c2-6b1e-4a80-9d54-scheduling2c01`.
  - R2b, R2c: the next invitation or scheduling email produces a successful execution that passes `Classify with AI`.
  - [6]: the next 6-hourly run sends only new or edited rows.
- **Behavior note**: fixing R2b and R2c turns their downstream actions back on after about 4.5 months. That means calendar checks, the Missive "_Checked" comment and R2c's Missive reply drafts. All of these are drafts and comments, never sends, and no backlog is replayed.
- **Rollback**: re-import `git show ec7091a:n8n-workflows/r2b-check-avails-for-invitations.json`, `git show e0c9482:n8n-workflows/r2c-scheduling-draft-assistant.json` and `git show 8f1b0c2:n8n-workflows/6-export-meeting-notes-to-google-sheets.json`.
- **Imported 2026-12-25 ~17:20 ET** (Alex). The R2b, R2c and [6] versions are published.
  - On import, n8n replaced both webhook paths with random IDs, although the file carried the right ones. R2b got `c7a226dd-…` and R2c got `bb1b5342-…`.
  - Alex caught it from screenshots. Missive rule 930 posts to `…avails2b0001` and rule 931 to `…scheduling2c01`, confirmed with Missive search_rules.
  - Alex restored both paths and republished ("restore Missive webhook path"). The webhook was dead from roughly 17:20 to 17:35 ET.
  - From now on, the step order for importing into an existing webhook workflow is: import, fix the path, then Publish.

## Calendar rules v2: meeting types, travel, flights, Conferences, [C3] Meeting Type Sync — 2026-12-25 (prepared, not imported)

- **Why**: Alex's 12/25 buffer decisions (reclaim-retirement plan, last two sections) and two n8n-ops design changes the same day (types are set in ClickUp, not Slack; a Conferences table). Branch `feat/calendar-rules-v2-types`.
- **What changed**:
  - Engine (`n8n/code-nodes/calendar-rules-engine.js`, v2): the type comes from `aosMeetingType` (private property, exact rule_id), then the Google colour (`color_ids`), then a flight, then title keywords, then an active Conferences window, then DEFAULT. New `crBufferNeeds` gives one buffer per side = type minutes + 30 travel when the location is a street address or venue (`crIsInPerson`, conservative), or a flight's airport time (`crFlightInfo`). DEFAULT (0/10) only for real meetings with someone besides Alex.
  - Rules seed: 18 rows, 24 columns. New columns `color_ids`, `travel_included`. New rows STEERCO 30/60, CONFERENCE 30/30, FLIGHT (60 after landing), TRAVEL 30/30, DEFAULT 0/10. READOUT is 30/60 (was 30/15). `travel_included` = true on LUNCH, COFFEE, COFFEE-GOTHAM, CONFERENCE, FLIGHT (builder assumption: those buffers already cover getting there).
  - New `n8n/calendar-rules/conferences-seed.csv` (name, city, start_date, end_date, active): CES 2027, Las Vegas, 1/5–1/8.
  - C2: reads Conferences (`Get Conferences`, between the rules and the nearby events); buffer titles carry the breakdown ("Buffer: X (30 travel + 60)"); the DM flags an unreadable flight airport. Dry run, idempotency, tags and every C2-STATE-TABLE row unchanged; rows S46–S54 added.
  - R2c: pads every busy event by at least its full C2 buffer; reads Conferences; the extract knows `steerco` and `conference` (the addendum is replaced, not stacked). The 12/25 `Classify with AI` fix (`$('Flatten Messages').first()`) survives regeneration.
  - C1: what it flags is unchanged. The Slack morning list was built and then switched off (generator flag `INCLUDE_UNTYPED_DM = False`; code kept in `c1-untyped-list.js`, importance filter behind `ONLY_LIKELY_IMPORTANT = false`).
  - New `[C3] Meeting Type Sync` (`n8n-workflows/c3-meeting-type-sync.json`): every 15 min, reads the [R2a] agenda tasks (list 901107582941) whose "Meeting type" dropdown is set, and PATCHes only `aosMeetingType` on the event named by the task's gCal ID field (`f776c228-…`), only when it differs. Plan only (DM Kendra) until `Meeting_Type_Sync_Apply` = `true`. Options map by name: Steerco→STEERCO, Readout→READOUT, Kickoff→KICKOFF, Working session→WORKING, Conference→CONFERENCE, Regular→DEFAULT; `Meeting_Type_Option_Map` (JSON) adds or overrides by option id or name.
  - [8]: rebuilt from the paging/Source Health version; gains only the `Calendar Rule Line` node and the one brief line (checked: no node removed, paging kept, timezone kept).
  - Tests: the date-dependent "C1 does not repeat the same flag" now runs on a fixed clock (2026-12-14), plus a check that the memory is pruned after two days.
- **Validator** (17 patterns): 0 high on all six files. Medium: C1 none; C2 3× P011 and [8] 3× P011, R2c 2× P006, R2d 1× P016, all identical on main. C3 2× P011 (`Decide Type Writes` reads `Plan Type Sync` across `Get Event`; `Remember Writes` reads `Split Writes` across the PATCH): by design, both zip with `.all()` (by index, as C2 does; Remember matches by event id), never `.item`.
- **Tests**: `test_calendar_rules.py` 1529 passed, 0 failed (was 957/4). `test_daily_brief_contract.py` OK, `daily-brief-paging-health.test.cjs` 15 PASS (Luxon 3), `r2-classify-and-6-export.test.cjs` ALL PASS, `test_validate_node_versions.py` OK.
- **Data tables and variables**:
  - `Calendar Rules`: if not created yet, import the new CSV (18 rows, 24 text columns). If created from v1: add text columns `color_ids` and `travel_included`, READOUT after = 60, travel_included = true on LUNCH/COFFEE/COFFEE-GOTHAM, add the 5 new rows (or delete and re-import).
  - New table `Conferences` from `conferences-seed.csv` (5 text columns).
  - Variables: `Calendar_Rules_Table_Id`, `Conferences_Table_Id` (new; optional: missing = no conference windows, the read continues on error), `Calendar_Rules_C1_Workflow_Id`, `Calendar_Buffers_Dry_Run` = `true`, `Meeting_Type_Sync_Apply` = `false` (new), `ClickUp_Meeting_Type_Field_Id` = `pending` until the field exists (new; C3 ends at "Not Set Up Yet" until then), optional `Meeting_Type_Option_Map` (new).
  - ClickUp: create the "Meeting type" dropdown on list 901107582941 and the "Needs a meeting type" view (every agenda task due in the next 14 days with the field empty). Steps in HOW-TO-EDIT-A-RULE.
- **Import order**: (1) the two tables and the variables; (2) C1, new, then put its id in `Calendar_Rules_C1_Workflow_Id`; (3) [8], existing, no webhook; (4) R2d, existing (skips C2's buffers), before C2; (5) C2, new, dry run; (6) C3, new, plan only; (7) R2c, existing, last, with Kendra watching (1/4 in the plan). R2b is not regenerated and not part of this import.
- **Webhook check**: R2c's `Missive Webhook Connection` path in the file is `d3f7a9c2-6b1e-4a80-9d54-scheduling2c01`. n8n resets it on import into the existing workflow (P-webhook pattern): import, set the path back to that value, then Publish. C1, C2, C3, [8] and R2d have no webhooks.
- **Unverified until live**:
  - That the n8n Google Calendar node (`getAll`: C1's reads, C2's Get Nearby Events, R2c's busy events) returns `colorId` and `extendedProperties.private`. The HTTP reads and the triggers return the raw API event and do. TEST-PLAN Part E step 5 proves it.
  - That ClickUp's list-tasks endpoint honours `custom_fields=[{field_id, operator: "IS NOT NULL"}]` and returns a dropdown's `value` as the option's orderindex or id (C3 accepts both).
  - That a PATCH of `aosMeetingType` keeps C2's tags (the same merge as C2's own tag writes).
  - The real colour numbers: `color_ids` ships blank; Kendra fills it on 1/4 (Flamingo 4 is already used for flights, Banana 5 for "Business Development / New People").
- **Follow-ups**: write the type from Slack (buttons) instead of ClickUp; C1 flag for a meeting booked into another's travel time; the "conference" keyword also matches "conference call" (Kendra sets the type in ClickUp for those); R2c adds no travel for a proposal (it cannot know the address).
- **Rollback**: `Calendar_Buffers_Dry_Run` = `true` and `Meeting_Type_Sync_Apply` = `false` are instant. Workflows: re-import the previous JSON from git (`git show eb8b4b7:n8n-workflows/<file>.json`); deactivate or delete C3.
- **Review round, same day** (adversarial review BLOCK, edge-case review pass with notes; plus two decisions from Alex). Fixed on the same branch, one regression check group per item in `test_v2_review_fixes` / `test_c3_review_fixes`:
  1. CONFERENCE has no title keyword ("Conference call with Bob" is DEFAULT); it comes from a saved type, a colour or the Conferences table.
  2. Buffers need a real meeting (`CR_BUFFERS_NEED_GUEST`, one place: `crBufferNeeds`). Alex's own in-person events get travel only (Alex). Solo types: FLIGHT and the new BRADFORD row (0/30, travel included; real title "P: Bradford Training", keyword "Bradford" only, "training" is not safe).
  3. Rows that write no buffer (Check-in, Europe) fall back to DEFAULT; only strict 0/0 suppresses it.
  4. Buffers never overlap a meeting (double-bookings included) or another buffer; the gap is split, the next meeting's before-buffer first; connecting flights share the layover.
  5. Neighbours re-planned (closes L4): the new 11th writer **Nudge Neighbour** stamps the nearest meeting on each side when a meeting's place, deletion or buffer minutes change; keyed on that, so no ping-pong. Loop breaker unchanged.
  6. Vimcal mirror copies get no buffers (the copy with guests, else the oldest, wins).
  7. Flights: international if either end is outside the US; ~120 US codes incl. NYC/WAS/CHI and territories; city map; airline codes and names, case-insensitive route; planning-word veto; same-airport and unknown departure flagged; no buffer written that is already over.
  8. Title qualifiers veto keyword types (prep, dry run, internal, pre-read, rehearsal; virtual for Lunch/Coffee).
  9. Conferences: `venues` column (seed CSV now 6 columns), whole-word match, event's own time zone, virtual never counts, bad rows DM'd.
  10. `location_keywords` match the location only.
  11. MC-DAILY keywords: "P+ Daily Connect, Daily Connect, Mastercard daily" (real title read from the calendar; organizer elyse.bunbury@mastercard.com). Alex is also invited as alexander.brownstein@mastercard.com, now in `CR_ALEX_EMAILS`.
  12. In-person: non-US street-first forms, "15 Hudson Yards", "1 World Trade Center", corners ("Park Ave & 59th"), named venues.
  13. C3: values checked against active Calendar Rules ids (new `Get Calendar Rules` node); a cleared dropdown removes `aosMeetingType` (no `IS NOT NULL` filter any more: every agenda task in the window is read); two tasks on one event write neither; plan-only DMs once per distinct change. [R2a] sets `dueDate` on create and on update (checked in its JSON), so `due_date_gt` finds every agenda task (P007 does not bite).
  14. "Declined" checks every Alex address (declined under one and accepted under none).
  15. Table check (C1 and C2, new `Table Problems?` + `DM Kendra (Table Check)` in C2): missing required columns or rows DM Kendra once a day; seed values fill missing rows.
  16. Invalid `color_ids` tokens are listed in that DM; HOW-TO lists the colours already in use (4 flights, 5 BD / New People, 8 buffers, 9 Family / Personal, 11 Client).
  - Not done, deliberately: C1 still does not flag a meeting booked into another's travel time; R2c adds no travel for the proposal itself; `CR_SOLO_TYPES` is a code constant, not a column (a new solo type needs the builder).
  - After the round: `test_calendar_rules.py` 1613 passed, 0 failed. Validator 0 high on all six files; mediums as before. The generator is idempotent, [8] is unchanged in this round, and R2c keeps the Flatten Messages fix and its webhook path.
  - Import changes: the seed CSV is 19 rows (BRADFORD added, CONFERENCE keyword removed, MC-DAILY keywords), the Conferences CSV gains `venues`; C2 has a new writer (**Nudge Neighbour**, AHB Advisors Calendar credential) and a table-check DM; C3 has a `Get Calendar Rules` node (pick the table if the expression is not accepted). Import order unchanged.
- **Last round** (re-review of fd29158: PASS-WITH-NOTES):
  1. First sight: a meeting C2 has never seen (every meeting on the first live run, 1/11) is only recorded in `c2Span`; neighbours are nudged only when a known span changes. No go-live cascade.
  2. Dry run: "would re-check" lines count in `anyChanges`, so the DM is sent.
  3. A changed span is recorded only after all its nudges succeed (new Code node **Remember Span** on Nudge Neighbour's success output); a failed nudge still DMs Kendra and is retried on the next run. New medium P011 on Remember Span: it matches responses to `$('Split Actions').all()` by event id, never `.item`.
  4. BRADFORD keyword is "Bradford Training" only.
  5. C3: an empty-field task C3 has no record of (re-import: static data empty) is probed once per task version; if its event still carries `aosMeetingType`, it is removed (apply) or listed (plan only), and logged in Kendra's DM.
  - `test_calendar_rules.py` 1625 passed, 0 failed. Validator 0 high on all six; C2 4 medium (3 as before + Remember Span). Generator idempotent; [8] and R2c unchanged in this round.

## Repo file renames to match the new n8n names — 2026-12-27

- **What**: 37 files under `n8n-workflows/` moved with `git mv` (content unchanged) so each file name matches the Sunday export's name for the renamed workflow, e.g. `8-daily-brief.json` → `d1-daily-brief.json`, `r6-ap-invoices-reimbursable-non-reimbursable-personal.json` → `f1-ap-invoices-clickup.json`. Full map (workflow id, old file, new file, new name): `scripts/docs/2026-12-27-n8n-rename-map.tsv`.
- **Why**: Alex renamed every live workflow to the `[E1]` / `[Tool | S]` scheme on 12/27. Without the move, the Sunday 1/3 export would write a second copy under the new name and leave the old file behind.
- **References**: scripts, tests and docs now point at the new names. History entries above keep the names as they were. `test-crm-capture-identity.py` keeps the old paths where it reads an older commit.
- **No import.** Nothing changes in n8n.
- **Checks**: same results as main before the move. Pass: calendar rules, CRM identity, AP dedup, AR parse, AR nodes, R2/6 export, node versions. These fail on main too, unchanged: abel meeting pipeline (1 failure, 2 errors), abel task titles, daily brief contract (`timezone`), two `.cjs` tests that need `luxon`. Validator: the same 10 files with high findings as main.

## Merged prompt repoint: E1, E2, E4 — 2026-12-27

- E1 reads 868ehnmmh "Prompt 1:" (new Code node Pick Prompt 1 after Fetch Email Shell Prompt; Tool | S Fetch Prompt unchanged).
- E2 reads 868ehnmmh "Prompt 2:" (new Code node Pick Prompt 2). E4 reads 868g137j8 minus "Short EA emails" (new Code node Pick Ack Rules).
- S1 catalog lists both merged SOPs. Validator: 0 high on all four files. Test: scripts/tests/test-merged-prompt-sections.js (6/6).
- Applied in n8n by hand (no import): pending.

## E1 prompt ID moved onto the item — 2026-12-27

- Tool | S Fetch Prompt has a passthrough trigger, so n8n ignores the clickup_id typed into E1's Fetch Email Shell Prompt call (the field is hidden in the editor) and sends the incoming item instead. That item (Existing Meeting Note) has no clickup_id, so the prompt E1 has been receiving needs checking in a recent run.
- New Set node Set Prompt ID (clickup_id = 868ehnmmh, only that field, execute once) between Existing Meeting Note and Fetch Email Shell Prompt.
- Applied in n8n by hand: pending.

## [C7] Detect Conflicting Events — drop-ins, sessions, unaccepted invites, local times — 2026-12-28

- **JSON file**: `n8n-workflows/c7-detect-conflicting-events.json` (n8n id `uNIjdqx6h0673jzU`). Built by `scripts/build-calendar-workflows.py` (`patch_r2d`, mark "R2d attendance 2026-12-28"); logic in `n8n/code-nodes/c7-attendance.js`.
- **Why**: Alex, 12/28. Four of the six CES conflict posts from 12/24 to 12/28 were false alarms: a reservation beside its own lunch, a 1:1 inside a 2.5-hour meet & greet, an invite Alex hadn't accepted, and a VIP party. Times printed in UTC.
- **Decisions (Alex)**: a drop-in conflicts only when less than 30 min of it is left free; unaccepted invites never block time, conferences or not.
- **Validator**: 0 high, 1 medium (P016 on the fallback `toLocaleString`; both calls pass a timeZone, so it's a false positive).
- **Tests**: `scripts/tests/test_calendar_rules.py`, new `test_r2d_attendance` (15 checks, synthetic copies of the six flags). Same pre-existing failures as main, minus one (C7 rebuild sync now passes). The remaining 27 are drift between live exports and the build script in C1, C2, C3, C6 and D1, and aren't part of this change.
- **Go-live**: paste the two Code nodes by hand (Normalize Trigger, Compute Conflicts); steps at the tailnet page `2026-12-28-c7-attendance/`. No new nodes, no wiring.
## [C6] Scheduling Draft Assistant — rules-aware slots live, CES time zone, duplicate check, busy-event cap — 2026-12-28

- **JSON file**: `n8n-workflows/c6-scheduling-draft-assistant.json` (n8n id `ZsYVxY8HOgBgKD7I`). Built by `scripts/build-calendar-workflows.py` (`patch_r2c`); slot logic in `n8n/code-nodes/r2c-slot-engine.js`.
- **Why**: Alex, 12/28: "fix C6 before CES". The rules-aware slot engine from #28 was never imported. Live C6 still offered times from the flat 10–6 ET grid and read neither table. The course write-up surfaced this.
- **Changes**:
  1. The #28 build goes in as designed: `Get Calendar Rules` and `Get Conferences` between Aggregate Busy Events and Slot Engine, the rules-aware engine, and the extract that knows meeting types.
  2. Conference days: on a day inside an active Conferences row with a timezone, the 10–6 window (or the type's start window) is read in that zone, and each time prints as "1:00 PM PT (4:00 PM ET)". Before this, a CES reply would have offered 7 AM–3 PM Las Vegas time. A conference in Eastern time prints one zone.
  3. Find Busy Events reads every event (Return All). The 100-event cap could miss the busiest CES days.
  4. Duplicate check reads `GET /v1/conversations/:id/posts`, where `Post Draft-Created Marker` writes. It used to read `/comments` (Missive docs, Endpoints: "List conversation posts"), so it never saw its own marker. Old comment markers still count.
  5. Writer: proposes the times found (`slotCount`). Fewer than three means only those; none means it asks for their availability. It copies each time with its zone.
  6. Kendra's Slack ping adds the engine's summary (count, rule, "widen the window" when short). Channel unchanged (#scheduling).
- **Not changed** (after CES): the webhook still has no signature check; slots read only the AHB calendar.
- **Validator**: 0 high, 2 medium (P006 on the two Missive posts, the same as main).
- **Tests**: `test_calendar_rules.py` 1653 passed, 21 failed. Main is 1191 passed, 28 failed: the six slot-engine tests that crashed on main now run and pass, C6 rebuild sync passes, and there are no new failures. The new `test_c6_before_ces` adds 21 checks with synthetic events: CES days stay inside 10–6 PT and print PT with ET; there's no PT outside conferences; an Eastern-time conference prints one zone; fully booked days offer nothing; there's no event cap; the duplicate check sees post and comment markers; the writer and ping wording.
- **Go-live**: import into the existing workflow (Alex's yes, 12/28, "fix C6"). Steps are on the tailnet page `2026-12-28-c6-before-ces/`. After import, set the webhook path back to `d3f7a9c2-6b1e-4a80-9d54-scheduling2c01`, check Settings → Error workflow = [S8], then Save and Publish. `Calendar_Rules_Table_Id` and `Conferences_Table_Id` already exist (C1 and C2 use them).
## [C1] [C2] [C3] [C6] [C7] Calendar Settings sheet; every calendar post to #calendar — 2026-12-28

- **JSON files**: `n8n-workflows/c1-calendar-rule-check.json`, `c2-calendar-buffers.json`, `c3-meeting-type-sync.json`, `c6-scheduling-draft-assistant.json`, `c7-detect-conflicting-events.json`. Built by `scripts/build-calendar-workflows.py`; reader in `n8n/code-nodes/calendar-settings.js`; seed rows in `n8n/calendar-rules/calendar-settings-seed.csv`.
- **Why**: Alex, 12/28: Kendra "shouldn't have to dig through code", and every setting should be editable by her, in a Google Sheet linked from ClickUp. Also Alex: calendar workflows post to channels, not DMs, and #scheduling moves to #calendar.
- **The sheet**: Google Sheet `2026-12-28 Calendar Settings` (`1xFC_kU6jsMLvgtJSzGyh3wZNEqKQc_8KEHTyq88CB1I`, tab gid `955719046`), owned by alex@ahbadvisors.com, read with the existing `Google Sheets account` credential (D1 and S1 use it). Tabs: **Read me** (what the sheet is, how to edit, links to the SOP `1gayd844w68` and the workflows) and **Settings**. Settings columns: Key, Setting, Value, Default, How to write it, Last changed, Changed by, then one checkbox column per workflow C1–C7 (a tick means that workflow reads the row; filter on). Only Key and Value are read. 17 rows, each starting at today's value. Key column and header row carry a warning-only protection.
- **Changes**:
  1. One `Get Calendar Settings` node per workflow (Google Sheets read, once per run, continues on error): C1 and C3 after `Get Calendar Rules`, C2 and C6 after `Get Conferences`, C7 after `Merge Triggers` followed by `Restore Trigger Items` (hands the trigger items on unchanged).
  2. Every value: the sheet, else the old n8n variable, else the default in code. A bad value keeps the default; C6's summary for Kendra and C7's Slack post name it.
  3. Moved to the sheet: C7 drop-in words, session words, minimum stay and hold prefixes; C6 day start and end, lead time, slot spacing, gap around untyped events; C1/C2/C6 shortest buffer and airport times; C3 extra meeting-type pairs; the alerts channel.
  4. Every Slack post in the five workflows goes to the sheet's `slack_channel`, default #calendar (`C0CVBCZTPJT`). Before: C1–C3 fell back to Kendra's DMs when `Calendar_Rules_Slack_Target` was blank, and C6's ping went to #scheduling.
  5. C6 fix carried from #40: the Slot Engine names its pairing (`pairedItem` 0). With several Conferences rows (and now the sheet rows) in front of it, n8n could not match `$('Flatten Messages').item` in the writer, the draft, the marker and Kendra's ping.
  6. C1–C3 are now patched from the live export (S1's backup) instead of rebuilt: the builders generate the Code nodes, which are copied in, and everything else n8n holds (settings, error workflow, ids) is kept. `--fresh` still builds them from scratch.
- **Validator**: 0 high on all five. Medium: P011 on the new node (only `.all()`/`.first()` cross it; the one `.item` chain, C6, is fixed by change 5), P006 on C6 and P016 on C7, the same as main.
- **Tests**: `test_calendar_rules.py` 1736 passed, 1 failed (D1 rebuild sync, already failing on main; not touched here). Main after #40 was 20 failed. New: `test_calendar_settings` (reader, seed keys match the code, wiring, channel, C6 and C7 behaviour driven by sheet rows) and `test_fresh_build_inactive`.
- **Go-live**: import all five (steps on the tailnet page `2026-12-28-calendar-settings/`), check Error workflow = [S8] and C6's webhook path, Save, Publish. This replaces the C6 import from `2026-12-28-c6-before-ces/`.
## [C8] Calendar Sheet Mirror (new); C1 C2 C3 C6 C7 read Calendar Settings from an n8n table — 2026-12-28

- **JSON files**: `n8n-workflows/c8-calendar-sheet-mirror.json` (new; built by `scripts/build-calendar-mirror.py`, code in `n8n/code-nodes/c8-mirror-lib.js`). C1, C2, C3, C6, C7 rebuilt by `scripts/build-calendar-workflows.py`.
- **Why**: Alex, 12/28: rules and buffers belong in the same Google Sheet as the settings, mirrored to the n8n tables, with the workflows reading only n8n tables; daily is enough ("I just don't think they'll change that much"), plus an update on demand.
- **Changes**:
  1. `Get Calendar Settings` in C1–C7 is now an n8n Data Table read (`$vars.Calendar_Settings_Table_Id`, columns `key`, `value`) instead of a Google Sheets read. The patch also replaces the Sheets node in an export that already has one (C1 was imported with it). A missing table or variable continues with no rows: every setting keeps its default.
  2. New [C8]: every day at 6:00 AM ET, and from its **Sync Now Form** link, reads the sheet's Settings, Calendar Rules and Conferences tabs and upserts into the Calendar Settings, Calendar Rules and Conferences tables, matched on `key`, `rule_id` and `name`. Never deletes. Values take the type the table column already holds; dates normalize to YYYY-MM-DD and `*_start` times to HH:MM. A row it can't read is skipped and named in #calendar (each problem posted once); a table that can't be read, or an empty tab, is left alone. Sync now always posts a result.
  3. One-time seed branch (manual): copies the live Calendar Rules and Conferences tables into the empty tabs; refuses if either tab has rows.
- **Sheet**: tabs Calendar Rules (gid `1659318897`) and Conferences (gid `456841303`) added, empty until the seed.
- **Validator**: C8 0 high, 1 medium (P019: first form trigger in the repo; check the form fields show after import).
- **Tests**: `test_calendar_mirror.py` 36 passed. `test_calendar_rules.py` 1733 passed, 1 failed (D1 rebuild sync, already failing on main).
- **Go-live** (Alex): create the Calendar Settings table (`key`, `value`, both text) and the variable `Calendar_Settings_Table_Id`; import C8, run the seed once, publish C8 and run Sync now; then import C1–C7 (C1 again). Steps on the tailnet page `2026-12-28-calendar-settings/`.

## [C7] Detect Conflicting Events: times where Alex is, full ClickUp link; rebuild checks ignore S1's backup fields — 2026-12-29

- **JSON files**: `n8n-workflows/c7-detect-conflicting-events.json`, built by `scripts/build-calendar-workflows.py` (`patch_r2d`, `add_c7_conferences`).
- **Why**: Alex, 12/28. The #calendar post's "Open conflict task in ClickUp" link used the short `/t/<id>` form, which doesn't open for him. Times printed in each event's own zone, so a 2:45 PM PT CES meeting made from a European invite read "11:45 PM GMT+1".
- **Changes**:
  1. New `Get Conferences` node (Data Table read of `$vars.Conferences_Table_Id`, once per run, continues on error) between `Get Calendar Settings` and `Restore Trigger Items`.
  2. Compute Conflicts: every time (task name, task description, Slack post) prints in the zone of an active Conferences row whose dates hold that day, else Eastern. The event's own zone is no longer used. An unreadable table, an inactive row or a bad zone name means Eastern.
  3. Notify Slack: the link is `https://app.clickup.com/9011763462/t/<id>`.
  4. Tests: the "committed file matches a fresh rebuild" checks (calendar and C8) compare nodes, parameters, credentials, wiring and the error workflow, ignoring what S1's backup adds (published flag, ids, positions, editor-filled column lists, `columns.value` in map-automatically mode, which n8n's DataTable `addRow.ts` never reads, the default form response mode, trailing newline). The C8 test now builds into a temp folder instead of overwriting the committed export.
- **Validator**: C7 0 high, 1 medium (P016, the same as main).
- **Tests**: `test_calendar_rules.py` 1740 passed, 0 failed (the D1 rebuild failure is gone with the new comparison). `test_calendar_mirror.py` 37 passed, 0 failed.
- **Go-live** (Alex): import C7 over the existing workflow, check Error workflow = [S8], Publish. Nothing else changes.

## [C6] Scheduling Draft Assistant: replies read in the other person's time zone — 2026-12-29

- **JSON files**: `n8n-workflows/c6-scheduling-draft-assistant.json`, built by `scripts/build-calendar-workflows.py` (`patch_r2c`); engine `n8n/code-nodes/r2c-slot-engine.js`; two new rows in `n8n/calendar-rules/calendar-settings-seed.csv` and on the sheet's Settings tab.
- **Why**: Alex, 12/28: "can it ascertain from the email what time zone we need to be talking about as we're scheduling?" C6 printed every time in ET (or the conference zone), so someone in San Francisco or London had to convert.
- **Changes**:
  1. Extract with AI returns two more fields: `Counterpart time zone` (IANA name) and `Time zone evidence` (the words quoted from the thread). It fills them only from a stated zone, a stated location or the signature city; never from a name, company, domain or phone number.
  2. Slot Engine: the zone is used only with evidence and a real region/city zone name. Times read in their zone first, then Alex's zone that day and ET, each once: "9:00 AM PT (12:00 PM ET)"; on a CES day "4:00 PM ET (1:00 PM PT)". US zones print as ET/CT/MT/PT, others by city ("2:00 PM London time"). The date line is their date.
  3. Times inside their working day (`counterpart_day_start` / `counterpart_day_end`, default 9:00 AM to 6:00 PM their time, weekdays) are offered first. Alex's rules still decide which times exist; when nothing fits their day, Alex's times are offered and the summary says how many fall outside. A European zone also picks the EUROPE window, as the Europe flag does.
  4. Kendra's #calendar summary names the zone and the evidence ("Times shown in PT for them: "based in SF" (signature)."), or says a zone could not be used.
  5. Writer: a time with two or three zones is copied exactly; the first is the recipient's.
- **Validator**: C6 0 high, 2 medium (P006, the same as main).
- **Tests**: `test_calendar_rules.py` 1765 passed, 0 failed (new `test_c6_counterpart_zone`, synthetic threads). `test_calendar_mirror.py` 37 passed.
- **Go-live** (Alex): import C6 over the existing workflow, check Error workflow = [S8] and the webhook path `d3f7a9c2-6b1e-4a80-9d54-scheduling2c01`, Publish. Then Sync now, so the two new Settings rows reach n8n (until then the defaults apply).

## [C1] [C2] [C6] [C7] [C8] Away days, and C6 times that fit far-away people — 2026-12-29

- **JSON files**: `n8n-workflows/c1-calendar-rule-check.json`, `c2-calendar-buffers.json`, `c6-scheduling-draft-assistant.json`, `c7-detect-conflicting-events.json` (built by `scripts/build-calendar-workflows.py`), `c8-calendar-sheet-mirror.json` (`scripts/build-calendar-mirror.py`). Engine `n8n/code-nodes/calendar-rules-engine.js`, `r2c-slot-engine.js`, `c1-check-rules.js`, `c1-brief-line.js`, `c8-mirror-lib.js`. New sheet tab **Away** (gid 1469024209) and two Settings rows.
- **Why**: Alex, 12/29: "can we add vacation time zones too? like when i work from france before canes", "should be non-working days, and if i'm working from a different time zone, what hours in that time zone (or in eastern time but that should be clear)". And the 12/29 C6 draft to a Dubai contact offered 10:00 PM and 1:30 AM their time; Athena's hand-written 5:00 PM Dubai (8:00 AM ET) was right.
- **Changes**:
  1. Away tab (`name, start_date, end_date, kind, timezone, work_start, work_end, hours_in, active, notes`), copied by C8 into a new n8n table **Away** (variable `Away_Table_Id`). `kind` off = not working; working = Alex works from `timezone`, with `work_start`/`work_end` on the clock `hours_in` names (local, the default, or ET); blank hours = `day_start`/`day_end` read locally. Dates are ET days, both included. A conference day wins. An empty Away tab is not a sync problem.
  2. Not Conferences: C1 and C2 type every meeting inside a conference window as CONFERENCE, so a trip row there would give Paris calls conference buffers.
  3. C6: no times on off days (Kendra's ping: "Alex is off 6/7–6/13 (…), so no times then."); on working-away days his hours are read in that zone and times show there with ET alongside ("9:00 AM Paris time (3:00 AM ET)"). An unreadable Away row is ignored and named in the ping.
  4. C6 stretch: when the thread shows a zone and none of Alex's usual hours land inside their working day, start times may stretch to `counterpart_stretch_start` / `counterpart_stretch_end` (Settings, default 8:00 AM / 8:00 PM, Alex's clock) before falling back to their night. A meeting type's own start window never stretches. Order: usual hours inside their day, stretched hours inside their day, usual hours outside it.
  5. C6: working hours the person states ("I work 8:00am to 6:00pm") override the Settings day (two new extract fields). The date line shows Alex's date too when it differs: "Wednesday, January 13 (Tuesday, January 12 ET)". Writer: no em or en dashes.
  6. C1: a meeting booked on an off day is flagged; on a working-away day, start windows and the away hours are checked on that clock and the message says so ("… Paris time").
  7. C7: on a working-away day (no conference), times print in the away zone.
  8. C2: Code nodes only (the shared engine); behavior unchanged.
  9. C8 build keeps the live node ids, positions and webhook ids (`graft_live`), so the Sync now form keeps its address (`67fef0ab-…`).
- **Validator**: C1 and C8 pass; C2 0 high/4 medium, C6 0 high/2 medium, C7 0 high/1 medium, the same as main. `formTrigger 2.2` added to `scripts/n8n-version-overrides.txt` (live in C8).
- **Tests**: `test_calendar_rules.py` 1797 passed, 0 failed (new `test_away_days`: off days, Paris local and ET hours, bad zone, conference wins, Dubai stretch, stated hours, both dates, C1 off-day and away-hours flags, C7 away zone, prompts). `test_calendar_mirror.py` 42 passed (Away copy, unchanged row, empty tab, unreadable tab).
- **Go-live** (Alex): create the n8n table **Away** (ten text columns as above) and the variable `Away_Table_Id`; import C8, check the Sync now form URL is unchanged, Publish; import C1, C2, C6 (webhook path back to `d3f7a9c2-6b1e-4a80-9d54-scheduling2c01`), C7; Error workflow = [S8] on each; Publish each; Sync now.

## [C7] every event in a batch, [C2] times where Alex is, [C8] Alex's lane layout — 2026-12-29

- **JSON files**: `n8n-workflows/c7-detect-conflicting-events.json`, `c2-calendar-buffers.json`, `c1-calendar-rule-check.json` and `c6-scheduling-draft-assistant.json` (shared engine only), built by `scripts/build-calendar-workflows.py`; `c8-calendar-sheet-mirror.json`, refreshed by `scripts/build-calendar-mirror.py`. Code: `calendar-rules-engine.js`, `c2-plan-buffers.js`, `c8-mirror-lib.js`.
- **Why**:
  1. C7: the 12/29 flight test. Both flights were created four seconds apart, landed in one trigger poll, and C7 checked only the first (Normalize Trigger runs once for all items and returned one item). Touching the return flight alone made C7 post its real conflict with the 6/30 MCM sync at 13:13 ET. Any batch (Kendra adding several events at once) had the same gap.
  2. C2: its dry-run post printed the Paris end of a flight in ET ("Fri 6/11 12:55 AM"). Alex: show times where he is.
  3. C8: Alex rebuilt C8 with the n8n AI as one lane per tab joined by a Merge before the report, which waits for every lane by wiring. Checked here and adopted; supersedes #48 (report kept below the lanes by position).
- **Changes**:
  1. C7: new node **Each New Event** (Loop Over Items, `splitInBatches` v3, batch 1, the version S1 runs) between Restore Trigger Items and Normalize Trigger; every branch end (Skip Trigger Event, No Conflicts, Notify Slack, Merge Write Branches) returns to it; its done output goes to **All Events Checked**. Normalize Trigger reads `$input.first()` (the event it is handed).
  2. Engine `crWhereTz(rules, ms)`: a conference day in its zone, then an Away row that names a zone (working, or off with a zone filled in), else Eastern. C2 reads the Away table (new **Get Away** after Get Calendar Settings) and prints each time there with ET alongside: "Wed 1/6 6:30 AM–7:00 AM PT (30 min; 9:30 AM–10:00 AM ET)". US zones print as ET/CT/MT/PT, others as "<City> time". An off Away row may now carry a time zone for display.
  3. C8: the committed export is Alex's lanes build (`njqlkhNX1XTpBSKL`, executions 99789–99792), with the live Sync now address (`67fef0ab-…`), alwaysOutputData on the four Upserts and four Done nodes (validator P001: a lane must always reach All Tabs Done), and an end-of-library marker in each Code node. `build-calendar-mirror.py` now only refreshes the shared library part of each Code node from `c8-mirror-lib.js` (which gains the blank-row filter) and refuses if the form's address changes. Posts a no-change line on every run (Alex's choice). The seed never writes Settings. `merge 3.3` added to `scripts/n8n-version-overrides.txt` (ran on the instance).
- **Validator**: C1 and C8 pass; C2 0 high/4 medium, C6 0 high/2 medium, C7 0 high/1 medium, as on main.
- **Tests**: `test_calendar_rules.py` 1800 passed, 0 failed (C7 loop wiring, which fails on main; Normalize reads its input; C2 CES post in PT with ET). `test_calendar_mirror.py` 55 passed (four lanes, merge inputs, always-output, live form address, placeholder per lane, blank rows, no-change line, still-open problems, seed without Settings, refresh matches the committed export).
- **Go-live** (Alex): import C8 (Drive "lanes, final"), check the Sync Now Form address, Publish, Sync now; import C1, C2, C6 (webhook path back to `d3f7a9c2-6b1e-4a80-9d54-scheduling2c01`), C7; Error workflow = [S8] on each; Publish each. Archive the C8 copy `njqlkhNX1XTpBSKL` and the unused "One-off: write France Away row" (`H7M9Y9q46nKtE1Gv`).

- **Live 12/29 13:5x ET**: C8 imported into `meln5oc640YvAO9l` and published. The import gave the form a new webhookId (`8d7641fe-…`); Alex set **Form Path** = `67fef0ab-a213-4aea-8221-53e1243596e9` before publishing, so the Sync now address held (Sync now 13:56 ET: "no changes"). The committed file now carries that Form Path, and the builder checks it instead of the webhookId.

## [F3] Money Line, and the Monday money line in [8] Daily Brief — 2026-12-29

- **JSON files**: `n8n-workflows/f3-money-line.json` (new, built by `scripts/build-money-line.py`; code `n8n/code-nodes/f3-money-line.js`), `n8n-workflows/d1-daily-brief.json` (patched by `scripts/build-calendar-workflows.py` `patch_brief`).
- **Why**: Alex, 12/29: a weekly money line from the AR and AP tasks [F2] and [F1] already file; nothing summed them.
- **Changes**:
  1. F3 (called by D1): pages through the open tasks on Accounts Receivable (`901112285837`) and AP Accounts Payable (`901107582230`), 100 per page, up to 20 pages, read-only. One Code node returns a line plus up to two sub-lines.
  2. AR: open = status not closed or done, and Invoice Status (`e510392e…`) not Payment Received or Write-off. Amount = Amount Due (`70137b89…`); issue date = the `[YYYY-MM-DD]` the task name starts with, else date created; due = Due Date (`2471a30f…`), else the task due date. Ages 0–30, 31–60, 61–90, 90+ by ET day; over 60 days; past due; due this week (today to today+6); oldest age; a task without an amount still counts and is noted.
  3. AP: only invoice tasks ([F1]'s name `[date] Vendor – amount CUR`, or the Expense field filled); other to-dos on the list are left out. Amount from Expense, else the name. Only USD goes in the total; other currencies are noted. Due in 7 days uses the task due date; past due is noted.
  4. A list that can't be read is named ("AR unavailable (list unreadable)"); the brief never fails because of F3.
  5. D1: new node **Money Line** (Execute Workflow, `$vars.Money_Line_F3_Workflow_Id`, continue on error) between Calendar Rule Line and Wait for All Data; the Assembly prints the line on Mondays in ET only, or "Money: unavailable ([F3] did not answer)." D1 decides the day, so a missing F3 still gives an honest Monday line.
  6. Example (synthetic): "Money: AR $27,900 open (4), $2,400 over 60 days (1), $9,000 past due (1); AP $4,600 waiting (2), $3,400 due in 7 days (1)." then "AR by age: 0–30 $16,500 (2) · 31–60 $9,000 (1) · 61–90 $0 (0) · 90+ $2,400 (1); oldest 120 days; 1 without an amount."
- **Validator**: F3 passes; D1 0 high, 3 medium (P011, the same three as main).
- **Tests**: `test_money_line.py` 29 passed, 0 failed (empty and unreadable lists, paging with a repeated task, bucket edges 30/31/60/61/90/91, missing amount and dates, closed/paid/written-off left out, past due vs due this week edges, AP currencies and to-dos, rounding, ET day at Monday 9 PM ET, D1 Monday-only, no-answer line, Sunday evening ET). `test_calendar_rules.py` 1800/0, `test_calendar_mirror.py` 55/0. `test_daily_brief_contract.py` and the daily-brief `.cjs` test fail as on main (D1 export has no `timezone`; `.cjs` needs luxon).
- **Go-live** (Alex): import F3 as a new workflow ("[F3] Money Line"); check Error workflow = [S8] and the ClickUp credential on both reads; Publish; copy its workflow ID into a new variable `Money_Line_F3_Workflow_Id`; then import D1 over [8] Daily Brief and Publish. The line appears in Monday's brief.

## [C9] Travel Emails → Calendar (new) — 2026-12-29

- **JSON file**: `n8n-workflows/c9-travel-emails-to-calendar.json`, built by `scripts/build-travel-emails.py`; logic `n8n/code-nodes/c9-*.js` (`c9-travel-lib.js` is prepended to every Code node). Tests `scripts/tests/test_travel_emails.py`.
- **Why**: Alex, 12/29: travel confirmations to alex@ahbadvisors.com never reach the calendar (Google's events from Gmail is on but Workspace smart features are off, so no AHB flight has appeared since June). The Paris trip (Delta via Amex Travel) was entered by hand that day. Alex: flights "put straight on", in the format Google uses for his personal Gmail ("Flight to San Antonio (DL 1166)", location "Kennedy Intl JFK").
- **Trigger (choice)**: a 30-minute schedule that asks Missive's API for conversations involving each airline or travel-agency domain (`/v1/conversations?all=true&domain=…`), using the existing **Missive** bearer credential that F1 uses. No new Missive rule (that would need Alex's yes), and there is no Gmail credential for the AHB mailbox in n8n (only personal and 3CV). A conversation counts when it was active in the last 3 days and its subject looks like a booking or change; it is handled once per last-activity time (workflow static data, kept 120 days), so a later schedule change in the same thread is handled again.
- **Read by code first (revision, Alex approved 12/29: "do we need the AI step?")**: neither real format carries schema.org markup, so two parsers read the flattened text. **Amex Travel** itineraries (from `americanexpress.com`: a day header with year, the airline line, From/To with IATA, terminal and a time, `+N Day(s)` on the arrival, Flight Number, Operated by, Airline Confirmation) and **Delta "Trip Details"** (from `delta.com`, subject `Your XXX > YYY Trip Details`, about 3 days before travel, so also a safety net for flights missed at booking: route `XXX→YYY`, `CONFIRMATION #`, then per leg `Flight n of m`, the flight number, a boarding time that is ignored, departure, duration, the arrival date and time, `XXX-` … `YYY`; no year is printed, so it is the email's year, or the next one for a month before the email's). The **AI extractor is a fallback only**, for other airlines, agencies and forwarded itineraries, and for changes and cancellations (a subject with cancel or change skips the parsers so the AI classifies it). Both outputs go through the same checks. Each event's description ends `Read by: Amex parser | Delta parser | AI`.
- **Second revision (Alex, 12/29: "find chase travel, airbnb and marriott... and sohohouse")**: more senders, and stays.
  - **Read by code**: Amex Travel flights (`americanexpress.com`), Chase Travel flights (`donotreply@chasetravel.com`, subject `Travel Reservation Center Trip ID # …`: `Depart:` and `Return:` blocks with the date, lower-case am/pm times each followed by the airport code, the airline, `DL 7981 | <aircraft>`, `operated by …`, one `Airline confirmation:`), Delta "Trip Details", Marriott stays of any brand (`reservations@res-marriott.com`, `Reservation Confirmation #… for <hotel>` and `Reservation Cancellation #… for <hotel>`: `Check-In: | <long date> | <time>`, `Check-Out:`, the address line before Check-In, `Confirmation Number:`) and Soho House stays (`bedrooms@sohohouse.com`, `Your <House> Booking Confirmation`: `Booking confirmation for <house>`, `Check in | <long date> …`, `Check out | …`, `Reservation number | …`, `Address` then the address, phone stripped).
  - **Read by the AI fallback**: Airbnb (`automated@` and `express@airbnb.com` only; no booking confirmation was in the inbox to model), Chase Travel hotels, other airlines and agencies, and every flight change or cancellation.
  - **Never read**: Marriott Bonvoy promotions (`email-marriott.com`, not searched, and a sender filter), other `airbnb.com` and `sohohouse.com` senders, Soho "Up Coming Stay" reminders (sent from each house's own domain, not searched; the sohohouse.com subject rule also requires "Booking Confirmation"). Per-sender subject rules filter Missive results before any message is read.
  - **Stays get an Away row, not a calendar event**: Google already makes hotel events where smart features are on, and C1 and C6 treat all-day events as banners, so an all-day hotel event would add nothing. A stay proposes `Stay: <hotel> <m/d>–<m/d> (from email)`, active unticked, kind working, zone from a city table, else the US state in the address, else the country (unknown: listed for Kendra as could not read). A stay overlapping the email's flight trip in the same zone is folded into one row. A later stay overlapping a still-unticked row C9 proposed extends that row's dates (name and notes updated); a ticked or hand-made row is never edited, and Kendra is told it overlaps. Stays in the Eastern zone propose nothing.
  - **Receipts and refunds never propose a stay** (hard rule in code, whatever the reader returns). A receipt that records a cancellation, and Marriott's cancellation email, are cancellations: the sheet is never edited, and Kendra is told which Away row may no longer apply (matched by the confirmation number in its notes, else by dates and zone).
- **Path**: Every 30 Min → Get Calendar Settings → Travel Senders → Missive Search (one call per domain) → Read Away Tab (sheet, once) → Pick New Messages → **Each Travel Email** (loop, batch 1) → Missive Get Messages → Build Extraction Input → **Parse Known Formats** → Read By Code? → (no) **Extract Flights** (AI agent, `$vars.Model_Classify`, structured parser) → Plan Flights (deterministic checks; per item, Execute Once) → Read Trip Window (calendar, ±36 h) → Decide → Anything To Create? → Flights To Create → Create Flight Event → Report → Away Row? → Away Writes → Write Away Row (one per row) → Anything To Say? → Post to #calendar → Mark Done → loop.
- **Rules**:
  1. Only a booking adds flights. A change or cancellation is reported to Kendra ("the airline says DL 9101 was cancelled … check the calendar"); C9 never edits or deletes an event.
  2. Each leg is checked: a flight number, 3-letter airports, a zone (from C9's airport table, else the extractor's), times that parse, arrival after departure, under 30 hours. Anything else is listed as "could not read", never added.
  3. Skip a flight already on the calendar within 36 hours of its departure: any event whose title or description has the flight number (Google's own copies, Reclaim copies, hand-made ones), or one C9 made before (private property `aosTravelMsg`).
  4. The event: title `Flight to <city> (<number>)`, location `<airport> <code>` (Google's format, so C2's flight reader applies: tested), start on the departure airport's clock, end on the arrival airport's, busy, no guests, no notifications, description with terminals and the confirmation code. Never tagged `aosAgent` or `aosBufferOwner`.
  5. One Away-tab row per trip, written to the first row after the last named one, **active unticked**, kind working, zone of the first airport abroad, dates on Alex's ET calendar (arrival day to the day the flight home leaves; one-way trips say to set the end). Skipped inside the Eastern zone, when a row already covers the dates, or when this trip was already proposed (before C8 copies the sheet).
  6. Kendra is told in #calendar (the Calendar Settings channel, default #calendar), with links to the new events, what was skipped, the proposed row and anything unreadable. A non-flight email posts nothing.
- **Validator**: PASS (Report and Mark Done run once per item with Execute Once, because two exclusive IF branches meet there).
- **Tests**: `test_travel_emails.py` 86 passed, 0 failed (second revision adds: Chase one-way and round trip and a Chase hotel sent to the AI; Marriott confirmation, multi-night, cancellation, Bonvoy promo and per-sender filtering; Soho House confirmation and a house reminder ignored; Airbnb confirmation through the AI path, a cancellation receipt and a refund proposing nothing, another Airbnb sender ignored; a stay merged with its flight trip, a later stay extending C9's unticked row, a ticked row left alone, a stay in New York) (synthetic flights only; the parser fixtures mimic both layouts with made-up flights and codes: Amex round trip and one-way, `+1 Day(s)`, Operated by, terminals; Delta single and two-leg, the `&rarr;` arrow, boarding time ignored, a January flight in a December email; the AI node not reached when a parser matches, other airlines and cancellations sent to the AI, its output validated the same way; round trip, one-way, connection, red-eye, Eastern-only trip, unknown airport with and without a zone, unparseable legs, duplicates on the calendar and from C9, a same-number flight on another day, an Away row already covering the dates, a repeat proposal, two proposals in one run, change, cancellation, a non-flight email, the sender and subject filter, processed-once, a later message in the same thread, memory pruning, HTML to text, C2 reading C9's events). `test_calendar_rules.py` 1800/0 and `test_calendar_mirror.py` 55/0 unchanged.
- **Formats assumed** (second revision): Chase return flights repeat the block under `Return:`; Chase times are each followed by the airport code; a Chase arrival on the next day would carry a `+1 day` marker (none seen). Marriott's address is the last line before Check-In that has a digit and a comma or country. Soho's address is the line after `Address`. Stay dates are the hotel's local dates, used as Away days directly.
- **Formats assumed** (from the coordinator's read of one real email of each, not checked against more): Amex legs each start with a full weekday date with year; Delta multi-leg emails repeat the `Flight n of m` block with the arrival date before the arrival time, and a leg's departure date is the last date before its departure time, else the previous leg's arrival date.
- **Not verified here**: Missive's `domain` filter on `/v1/conversations` returning airline mail as expected (check the first run's Missive Search output); the credential IDs, which are the ones C1–C8 and F1 use (Missive `naMGpImlvunQE8Zi`, OpenAI `FPFFI1NvOtGMoh30`, Calendar `NWVOUqg1ysw03vVr`, Sheets `80VJb4L9NWLlKxVM`, Slack `DvovCyTPlCPUoL2k`).
- **Go-live** (Alex): import as a new workflow; confirm each credential loads; Error workflow = [S8]; run it once by hand (Execute workflow) and read Missive Search, Pick New Messages and, if an email is picked, Decide, before Publish. The first run only looks back 3 days, so older bookings are not added.

## [C9] starts from a Missive rule, with one catch-up search a day — 2026-12-29

- **JSON file**: `n8n-workflows/c9-travel-emails-to-calendar.json`, built by `scripts/build-travel-emails.py`; code `c9-pick-new.js`, `c9-build-input.js`, `c9-parse-known.js`, `c9-mark-done.js`, `c9-decide.js`, `c9-report.js`, `c9-travel-lib.js`.
- **Why**: Alex, 12/29: "can it use missive labels that i already have? or at least be triggered by one of my missive rules so it's not constantly pinging missive?", then "you can have it alternatively trigger once a day ... if it misses anything". The 30-minute schedule searched 17 domains each time, about 816 Missive requests a day. The first version was imported as a draft (`gLW1bPw3Ts5WyFHU`) and never published.
- **Why not labels**: Travel - Delta goes on everything from delta.com (rule 128) and Travel - Lodging on Marriott promotions (rule 270), while the Marriott, Airbnb and Amex trip rules match only the personal Gmail.
- **Changes**:
  1. New webhook **Missive Travel Rule** (path `c9b7e2d4-5a16-4f83-8d0c-travelemails01`), called by Missive rule "040 [HOOK] Travel bookings → n8n C9". It was created as 127 and renumbered 040 the same night (127 was taken). It sits before rule 128 because later travel rules end in "stop"; it has no "stop" itself, so labels and notifications are unchanged. A rule run reads only the conversation it was sent.
  2. **Daily Catch-Up 6:30 AM** (ET) replaces Every 30 Min and is the only path that searches Missive: 17 requests a day. The 3-day lookback is unchanged, so a missed morning is covered.
  3. **From Missive Rule?** chooses the path. Pick New Messages applies the same subject and sender checks to both, and a rule run needs a known sender domain and a plain conversation id.
  4. Handled messages are remembered by message id as well as conversation activity, so the catch-up never repeats an email the rule handled.
  5. Overlapping runs: two emails for one flight arriving together (Amex and Delta) now run side by side. Each flight's event id comes from its number, airport and day, so Google refuses the second (409) and C9 reports it as skipped. Any other calendar error stops the run: S8 alerts, the email is not marked done and the catch-up retries it.
  6. Changes (Alex, 12/29: "What happens if the flight changes or gets canceled by an airline?"). C9 still never edits an event; Kendra is told.
     - A flight on the calendar at another time (5 minutes or more, start or end) is flagged with both times, whether the email calls itself a booking or a change. Before, it was reported as "already on the calendar".
     - A change or cancellation that names no flight still posts, with the email link. A change to a flight not on the calendar says so and is not added.
     - Subject words added: travel, delay, update, rebook, advisory.
     - Amex Travel change notices (`noreply@myamextravel.americanexpress.com`) are read by code. They print the old time then the new one; the printed duration confirms which is new, and anything that does not fit goes to the AI. Checked against the text of three real notices (10/24 twice, 11/21).
     - "Modification confirmed" itineraries add their flights and say the old ones were not removed.
     - Amex is read only from `welcome.` and `myamextravel.`, and only for trip, flight or itinerary subjects. Card mail and promotions are dropped, in the rule and in C9.
- **Known limits**: two different trips arriving within seconds could propose the same Away row number, and the later one would win. If an event C9 made is deleted by hand, C9 can't add that same flight again and says so.
- **Validator**: PASS. **Tests**: `test_travel_emails.py` 127/0, `test_calendar_rules.py` 1800/0, `test_calendar_mirror.py` 55/0.
- **Not verified here**: the Amex change notice's raw HTML (only its text was read, so a different layout would fall back to the AI), the live Missive payload for this rule (field names are those C6, F1 and H1 read, plus `latest_message`, with a fallback to the conversation), and Google's 409 text through the HTTP node.
- **Go-live** (Alex): import over the draft `gLW1bPw3Ts5WyFHU`; check the webhook Path above; Error workflow = [S8]; Publish; then switch on rule 040 in Missive.

## Calendar go-live fixes: [C1], [C2], [C3], [C5], [C6], [C7], [C8], [C9] — 2026-12-30

- **Why**: Alex, 12/30: "would love to have calendar sooner". The new C2 was run on this Mac over the real calendar for 1/1 to 1/22: 47 buffers on 38 meetings (63 before these fixes).
- **[C2]** `c2-calendar-buffers.json`: holds (`hold_title_prefixes`) get no buffer; a block of Alex's own no longer shortens airport time; meetings that start or end together share one buffer. New form **Check Upcoming Meetings** (path `90dc137f-ae2a-4b9d-9c6d-2571b1e46dcd`, see below): in dry run it posts the full list to approve, live it adds the buffers existing meetings lack. Ten requests a second.
- **[C3]**: two tasks on one event are counted over every task read, so an already-synced type is never overwritten or cleared.
- **[C5], [C6]**: the "not an invite" / "not scheduling" post removes the label and moves the thread to AHB Whole Team. The two calls to `/labels` and `/team` (404, runs 99121 and 100110) are removed. C5 looks for its `_Checked` note among posts, where it writes it.
- **[C7]**: Reclaim Travel blocks, all-day events and "P: ALEX TIME" never conflict; both Code nodes read the hold words from the sheet.
- **[C1], [C7]** skip a meeting only touched by C2's form run (`aosBufferBulk`, 10 minutes).
- **[C8]** reports an active Away row missing from the tab. **[C9]**: an unread Away tab writes nothing and says so; a C2 buffer is not the flight; a connection within 24 hours is not the destination.
- C2 and C3 posts that need a person now mention Kendra.
- **Tests**: `test_calendar_rules.py`, `test_calendar_mirror.py` 58/0, `test_travel_emails.py` 133/0. The new calendar checks were also run against main's workflows: 24 of 34 failed there. `test_validate_node_versions.py` has two failures that main has too.
- **Not verified here**: the Missive post against a live thread, and the form run inside n8n.
- **Go-live** (Alex): import C1, C7, C9, C8, C3, C5, C6, then C2, each over its live workflow; Error workflow = [S8]; Publish. C2 stays in dry run until the list is approved, then `Calendar_Buffers_Dry_Run` = `false` and the form once more.
- **Live 12/31 22:13 to 22:22 ET**: all eight imported and published. The import changed two form addresses, because those forms' webhookId equalled their Form Path: C2's form is now `90dc137f-...` (kept), and C8's Sync now moved to `ab55d09d-...`, so every Sync now link gave a 404 until Form Path goes back to `67fef0ab-a213-4aea-8221-53e1243596e9`. C5, C6 and C9 kept their Missive addresses. The builders now keep the two values different, and `test_calendar_mirror.py` checks it on every C workflow.

## Full emails for [C5], [C6] and [C9] — 2026-12-31

- **Why**: Missive's `GET /conversations/:id/messages` returns a preview of about 140 characters and no body (only Get a Message returns it). C5 and C6 judged previews; C6 run 100415 stopped on a client email because the AI said the text was cut off.
- **[C5], [C6]**: new steps Get Full Emails (`/v1/messages/id,id,...`) and Read Full Emails (`n8n/code-nodes/missive-full-emails.js`: plain text, newest 8,000 characters, older 2,000). Both AI steps try twice, then post to #calendar for Kendra with the email link (two messages: could not tell, could not read the dates).
- **[C6]** addressed its draft to the oldest outside sender in the thread, because Missive lists newest first. Now the newest, and never Kendra.
- **[C9]**: same full-email step. Also, a Missive rule sends `message`, not `latest_message`, and `authors` is empty on a new thread (run 100133), so rule 040 mail was skipped at Pick New Messages. C9 had not read any email yet.
- **Same preview call, not changed**: F1 and F2 (they also read the PDF), H1.
- **Tests**: `test_calendar_rules.py` 1864/0, `test_travel_emails.py` 136/0, `test_calendar_mirror.py` 63/0. Validator: no high findings. `test_daily_brief_contract.py` (no timezone in D1's settings) and `test_validate_node_versions.py` fail on main too.
- **Not verified here**: the new steps against live Missive.

## [C2] live, and slower calendar writes — 2026-12-31

- **Live 12/31 23:07 ET**: `Calendar_Buffers_Dry_Run` = `false`, form run 100687. All 43 buffers on the approved list were created. 10 of 43 Mark Buffer Made writes, and 1 Tag Meeting write in run 100689, were refused by Google ("Rate Limit Exceeded") at ten writes a second. The buffers are right; only the note on the meeting is missing, so a hand-deleted buffer there could come back. C2 writes the note on its next run over that meeting.
- **Fix**: Create Buffer, Mark Buffer Made and Tag Meeting now send two a second. Not imported yet; normal runs touch one or two meetings and are not affected.
- **Tests**: `test_calendar_rules.py` 1864/0.

## [C2] Buffer titles — 2026-12-31

- **Why**: Alex, 12/31: different titles for travel and decompress, "I liked the emoji that Reclaim did".
- **Titles**: 🚌 Travel (any travel in it), ✈️ Airport, 🛬 Landing, 📝 Prep, 😎 Decompress. All stay graphite, as Reclaim's were. The meeting name and minutes are in the description ("For: ...") and in `aosBufferFor`; a renamed meeting updates both.
- **Flights** (Alex, 12/31): two events before a flight, 🚌 Travel (the trip) then ✈️ Airport, with their own side (`aosBufferSide` = `travel`), so each can be deleted alone. If another meeting cuts the time short, the airport time is kept first.
- **After import**: the form renames the buffers already made, in place (same id and time). C1 and C7 skip those writes (`aosBufferBulk`).
- C1 and C6 JSON changed only through the shared engine; they do not build titles, so neither needs an import.
- Includes the two-a-second writes above, now also on Move Buffer and Stamp After Move.
- **Tests**: `test_calendar_rules.py` 1878/0, `test_travel_emails.py` 136/0, `test_calendar_mirror.py` 63/0. Validator: C2 0 high, 4 medium, as on main.

## [C2] One write at a time, and meetings that start together — 2026-12-31

- **Live 12/31 23:38 ET**: titles version published (`fd29eec8-...`), form run 100719: 44 buffers moved or renamed, two airport trips created.
- **Correction**: the "Rate Limit Exceeded" errors are not only about speed. All 8 in run 100719 were one of two writes to the same meeting, sent together (its before and after buffers). Two a second, as above, did not help. All calendar writes now go one at a time, 0.3 seconds apart. Without this, any new meeting with two buffers could trigger the warning.
- **Same start**: when two meetings start together and only one needs time before, C2 looked at whichever Google listed first, so Wed 1/6 6:30-7:00 PM ET got two Travel blocks. The larger need now counts. Checked on a copy of the real calendar in both orders: same 50 buffers.
- **After import**: run the form once; C2 removes the extra block after "2:45pm PT Meeting Alex & Christian" itself.
- **Tests**: `test_calendar_rules.py` 1879/0, `test_travel_emails.py` 136/0, `test_calendar_mirror.py` 63/0.

## [C2] Travel to, with the address — 2026-12-31

- **Why**: Alex, 12/31: "travel to [event name] and then have the address so it's easy to click", and special conference buffers.
- **Titles**: "🚌 Travel to <event>" with the event's address as the location; "🚌 Travel from <event>" without one; "🚌 Travel to JFK" and "✈️ Airport" at "JFK Airport". Emoji, "AHB |", "P:" and "Reservation at" are dropped from the name; long names are cut at 60 characters.
- **Conference**: 🎪 replaces 🚌 for events on a conference's days in its city or at a venue (Conferences tab), guests or not. Minutes are unchanged. This reading of "special conference buffers" is an assumption.
- `aosBufferPlace` holds the address written, so a changed address updates the buffer once.
- **Order**: Reclaim's Travel Time adds travel around busy events that have a location, so it must be off before C2 writes addresses.
- Not imported separately: this file includes the one-write-at-a-time and same-start fixes above.
- **Tests**: `test_calendar_rules.py` 1884/0, `test_travel_emails.py` 136/0, `test_calendar_mirror.py` 63/0.
