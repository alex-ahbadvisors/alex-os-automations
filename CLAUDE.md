# alex-os-automations

This repo contains n8n workflow JSON files and automation artifacts for Alex Brownstein's operating system.

## Context

- **Owner**: Alex Brownstein (AHB Advisors / 3CV)
- **Parent system**: [alex-os](https://github.com/alex-ahbadvisors/alex-os) — the full operating system with agents, skills, client context, and documentation
- **n8n instance**: ahbadvisors.app.n8n.cloud (cloud-hosted)
- **This repo**: Executable automation artifacts only. Documentation, skills, and agent definitions live in alex-os.

## Key References (in alex-os)

When working on automations, you'll often need context from alex-os. Use `--add-dir ~/alex-os` or ask Alex to provide context.

- `workflows.md` — registry of all automations, statuses, and dependencies
- `skills/n8n-copilot/` — n8n building/debugging skill with Missive API docs, JSON debugging patterns, message formatting
- `tech-stack.md` — tool profiles, ClickUp list IDs, Missive label IDs, all integration details
- `plans/*.md` — build specs for planned automations
- `agents/chief-of-staff/soul.md` — COS agent (owns morning brief logic)

## Working with n8n JSON

- Each `.json` file is a complete n8n workflow export (importable via n8n UI)
- Naming convention: `[number]-workflow-name.json` for numbered workflows, `tool-name.json` for sub-workflows
- After editing JSON here, import into n8n Cloud to test
- After editing in n8n Cloud, export and commit back here to keep in sync

## n8n build rules

- **Native nodes first.** Use the n8n node built for the service (Data Table, Google Drive, Slack, ClickUp and so on) before an HTTP Request node.
- **n8n's own REST API (`/api/v1/...`, the `n8nApi` credential) only when no native node can do the job.** Write the reason in the workflow's doc. An n8n API key can read and change every workflow, variable and execution; a workflow that only needs its data tables must not hold one. [7] Data table retention called `/api/v1/data-tables` and got `HTTP 404` on its first run (2026-12-18); the native Data Table node replaced it.
- **Node versions.** Use only a node `typeVersion` that another workflow in this repo already uses, or one listed in `scripts/n8n-version-overrides.txt` after it was confirmed on the instance. The instance rejected httpRequest 4.5, set 3.5, switch 3.5, slack 2.7, scheduleTrigger 1.4 and convertToFile 1.2 on 2026-12-18; import showed them as unknown nodes and dropped their connections. `scripts/validate-n8n.py` check P019 enforces this (HIGH above the repo's highest version; MEDIUM for a node type no other workflow uses).
- **Validate before handing off:** `python3 scripts/validate-n8n.py n8n-workflows/<file>.json`, then log the import in `scripts/import-log.md`.

## Communication Style

Same as alex-os: pyramid principle, no filler, executive-level fluency. See alex-os/CLAUDE.md for full rules.
