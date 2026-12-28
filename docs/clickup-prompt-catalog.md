# ClickUp prompt catalog

Every ClickUp task that an n8n workflow reads as a prompt, SOP or email template. All live in AHB Operations › Toolbox › Equipment Database (list 901109653624). Editing one of these tasks changes what the workflow does on its next run.

The Sunday backup ([S1], workflow id `DKrAVjDY2QDLr72W`, node Build Summary) checks this list every week. It flags any ClickUp task a workflow reads that is not here, and every entry marked stale. When you add, retire or replace a prompt, update this file and the `PROMPT_CATALOG` block in that node together.

Workflow codes are the post-rename names (2026-12-27 checklist). Last checked against ClickUp: 2026-12-27.

| ClickUp task | Name | Read by | How | State |
|---|---|---|---|---|
| 868fjh16h | Definitions of meeting types | M1 Capture Transcript | ClickUp get (Meeting Types) | ok |
| 868fk8wwz | Create Meeting Notes from Transcript & Metadata | M1 Capture Transcript | ClickUp get (Meeting Notes Prompt) | ok |
| 868g3hcc1 | Create Tasks from Meeting Notes | M2, E3, M3 | ClickUp get (Tasks Prompt) | ok |
| 868fkyv39 | How to Decide Whether to Draft a Meeting Follow-Up Email | M4 Draft Meeting Follow-Up Email | ClickUp get (Follow Up Email SOP) | ok |
| 868fkyjfj | Internal Email Template | M4 | AI picks a template link; ClickUp get (Get Template) | ok |
| 868fkypqb | Client Email Template | M4 | same | ok |
| 868fkyrja | Vendor / Partner Email Template | M4 | same | ok |
| 868kwth55 | Networking Thank You | M4 | same | ok |
| 868kwthkm | Prospect Discovery Recap Email Template | M4 | same | ok |
| 868kwthvd | Intro & Referral Email Template | M4 | same | ok |
| 868ehnmmh | How to Turn an Email into ClickUp Tasks | E1 (section "Prompt 1:" to "Prompt 2:"), E2 ("Prompt 2:" to "Outputs:") | E1: Tool: Fetch Prompt (clickup_id, section, section_end); E2: ClickUp get (Email To-Dos Prompt) → Pick Prompt 2 | ok; keep the **Prompt 1:**, **Prompt 2:** and **Outputs:** headings, or E1/E2 stop with an error |
| 868g137j8 | How to Acknowledge an Email | E4 Draft Ack Email | ClickUp get (Get Template) → Pick Ack Rules (everything before "Short EA emails") | ok; keep the **Short EA emails** heading, or E4 stops with an error |
| 868gvgnzd | [MERGED] How to create to-do shell from emails | nothing (E1 moved to 868ehnmmh, 2026-12-27) | | stale; flagged again if anything reads it |
| 868gvk32u | [MERGED] How to extract tasks from an email | nothing (E2 moved to 868ehnmmh, 2026-12-27) | | stale; flagged again if anything reads it |
| 868gvpep5 | [MERGED] How to draft an acknowledgement email | nothing (E4 moved to 868g137j8, 2026-12-27) | | stale; flagged again if anything reads it |
| 868hqgk20 | Catalog 3CV Emails Prompt | Classify 3CV (archived) | Tool: Fetch Prompt (clickup_id) | ok; drop when Classify 3CV loses its export tag |
| 868g3w3y5 | not found in ClickUp | S7 Error Alerts (old) | link in the agent's system message | **stale**: task missing or no access; goes away when S7 is retired |

## Merged SOPs: one section per step (2026-12-27)

The merged SOPs are written for people, so each workflow step cuts out only its own part before the AI sees it. A Code node finds the part by its heading; if the heading is renamed or removed, the run stops with "SOP section … not found" instead of sending the whole document. Rename a heading in ClickUp only together with the section names in E1, E2 or E4. Test: `scripts/tests/test-merged-prompt-sections.js`.

Prompt 1 in 868ehnmmh still mentions Dex, which is retired. That is a content edit in ClickUp, for Alex.

## Not covered yet

Workflows without the `export` tag are not in the repo, so the Sunday check can't see what they read. As of 2026-12-27 that includes Tool: Fetch Prompt itself and Tool: Find Calendar Events. Tag every tool `export` to close the gap.
