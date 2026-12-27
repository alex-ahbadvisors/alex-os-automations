# ClickUp prompt catalog

Every ClickUp task that an n8n workflow reads as a prompt, SOP or email template. All live in AHB Operations › Toolbox › Equipment Database (list 901109653624). Editing one of these tasks changes what the workflow does on its next run.

The Sunday backup ([S1], `n8n-workflows/export-n8n-workflows.json`, node Build Summary) checks this list every week. It flags any ClickUp task a workflow reads that is not here, and every entry marked stale. When you add, retire or replace a prompt, update this file and the `PROMPT_CATALOG` block in that node together.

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
| 868gvgnzd | [MERGED] How to create to-do shell from emails | E1 Capture Missive Emails | Tool: Fetch Prompt (clickup_id) | **stale**: merged 2026-10-22 into 868ehnmmh |
| 868gvk32u | [MERGED] How to extract tasks from an email | E2 Post Email To-Dos | ClickUp get (Email To-Dos Prompt) | **stale**: merged 2026-10-22 into 868ehnmmh |
| 868gvpep5 | [MERGED] How to draft an acknowledgement email | E4 Draft Ack Email | ClickUp get (Get Template) | **stale**: merged 2026-10-22 into 868g137j8 |
| 868hqgk20 | Catalog 3CV Emails Prompt | Classify 3CV (archived) | Tool: Fetch Prompt (clickup_id) | ok; drop when Classify 3CV loses its export tag |
| 868g3w3y5 | not found in ClickUp | S7 Error Alerts (old) | link in the agent's system message | **stale**: task missing or no access; goes away when S7 is retired |

## Open fix: the three merged email prompts

E1, E2 and E4 still read the pre-merge copies. Those copies now open with "Merged on 2026-10-22 into … Use that SOP; this copy is kept for reference only," and that line goes to the AI with the prompt. Edits made to the merged SOPs (868ehnmmh How to Turn an Email into ClickUp Tasks; 868g137j8 How to Acknowledge an Email) never reach the workflows. Pointing E1 and E2 at 868ehnmmh is a behavior change (one combined SOP replaces two separate prompts), so it needs its own PR and a check of the output format each step expects.

## Not covered yet

Workflows without the `export` tag are not in the repo, so the Sunday check can't see what they read. As of 2026-12-27 that includes Tool: Fetch Prompt itself and Tool: Find Calendar Events. Tag every tool `export` to close the gap.
