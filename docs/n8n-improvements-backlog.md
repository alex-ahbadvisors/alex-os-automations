# n8n improvements backlog

Not urgent. Each item names what it fixes and the first step. Started 2026-12-27; move an item to `scripts/import-log.md` when it ships.

## 1. Hard-coded models onto variables

Every model node should read `$vars.Model_Agent`, `$vars.Model_Classify` or `$vars.Model_Draft`, so a model change is one Variables edit. Values on 2026-12-27: Model_Agent `gpt-6.1-sol` (global), Model_Classify `gpt-6-luna`, Model_Draft `claude-opus-5-5`. The node type must match the variable's provider.

Still hard-coded on 2026-12-27:
- A1: two gpt-5.2 nodes (→ Model_Agent) and one gpt-4.1-mini node (→ Model_Classify).
- E4: two gpt-5.1 nodes. The drafter should become an Anthropic node on Model_Draft.
- Tool | A Draft an Email in Missive: one gpt-5.1 node (→ Anthropic node on Model_Draft; drop the OpenAI-only reasoning setting).
- M4: Anthropic Chat Model1 on claude-sonnet-4-5-20250929.
- M5: gpt-5-mini (→ Model_Classify) and gpt-5 (→ Model_Agent).
- C5: two claude-haiku-4-5 nodes. C6: two haiku nodes plus claude-sonnet-4-6 (writer → Model_Draft).
- S1 Generate Description: an Anthropic message node on claude-haiku-4-5-20251001.
- S7: gpt-4.1-mini (skip; S7 is being retired).
- Tool | C Assemble Agenda: gpt-4o (skip while unused).

The Claude classify nodes (C5, C6, S1) have no matching variable because Model_Classify is an OpenAI model. Item 2 settles that.

Also add a housekeeping check to S1 that flags any model node with a literal model ID.

## 2. Model-agnostic agents

Goal: switch a role to another provider by changing the variable only.
- **Model Selector node** (built in; [n8n docs](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.modelselector)). Attach an OpenAI and an Anthropic chat model to each agent and pick one with a rule such as `{{ $vars.Model_Draft.startsWith('claude') }}`. No third party sees the data. It costs two sub-nodes per agent. Recommended for the drafting agents and A1.
- **OpenRouter chat model.** One node type for every provider, with the model as a string like `anthropic/claude-opus-5-5`. This is simpler, but every email and transcript passes through one more company, adds a fee, and adds one more thing that can go down. Not recommended while client email flows through these workflows.

## 3. Web tools for agents

On n8n Cloud these install from the nodes panel as verified community nodes: Firecrawl (`@mendable/n8n-nodes-firecrawl`), Apify (`@apify/n8n-nodes-apify`) and Brave Search (`@brave/n8n-nodes-brave-search`). The MCP Client Tool node connects an agent to any MCP server; for example, Firecrawl's server is at `https://mcp.firecrawl.dev/v2/mcp`. Source: [awesome-n8n list](https://github.com/restyler/awesome-n8n), [n8n verified-node help](https://support.n8n.io/article/how-to-access-and-install-verified-community-nodes-in-n8n-cloud-ikdliw666osnehztowktx0hb).

Use them only where a step needs outside facts:
- **A1 Abel answers.** Questions that need the web today.
- **P1/P2 CRM.** Company enrichment for new contacts.
- **D1 Daily Brief.** A news section.

Keep them out of the classify and task steps, and out of any agent that can draft email or create tasks. Web pages can carry hidden instructions. A web-reading step should hand plain facts to the next step, not tools.

## 4. Smaller items

- **Move S1's Slack summary out of #cos.** It has always posted there. Pick the channel, then change one Slack node.
- **Clean up the global variable `message_id`.** It has no value. Find what reads it, then delete or fill it.
- **Remove two stale repo files.** These are `export-workflow-draft.json` (an old manual-sync copy with no workflow ID) and `maint-prune-email-triage-to-do-14-day-retention.json`.
- **Drop Dex from Prompt 1 in ClickUp SOP 868ehnmmh.** Dex is retired.
- **Check the 103 failed production runs on the n8n Overview (5.4%).** Group them by workflow and fix the top causes.

## 5. Calendar settings out of the code (after CES)

Asked by Alex 2026-12-28: every setting he or Kendra might tune should live somewhere they can both edit, not inside a Code node. Today only buffers, keywords and colors per meeting type do (the Calendar Rules table). The rest is spread over n8n variables, which only Alex edits, and constants in the code.

**Where they go (recommended):** a new n8n Data Table, **Calendar Settings**, next to Calendar Rules and Conferences. It has one row per setting: `key`, `value`, `what it does`, `example`. Kendra already edits the other two tables, rows need no Publish, and a typed table needs no parsing. A ClickUp SOP task explains each row and links to the table, so ClickUp stays where she starts.

Why not have the workflows read ClickUp directly: C7 runs on every calendar change. Reading a ClickUp doc each time adds an API call per event, depends on headings staying word for word (the E1/E4 pattern), and a ClickUp outage would stop conflict checks. The table avoids all three.

**Moves to Calendar Settings:**
- C7: drop-in keywords, session keywords (today defaults in `c7-attendance.js`), minimum stay `R2d_Dropin_Min_Stay_Min` (30), hold title prefixes `R2d_Hold_Title_Prefixes`.
- C6: day start and latest end (10:00 and 18:00 ET), lead time (120 min), slot step (30 min), default pad around unclassified events (15 min). All are constants in `r2c-slot-engine.js`.
- C1: shortest untyped meeting to list (45 min) and maximum lines (25), in `c1-untyped-list.js`.
- C2: airport travel times (JFK/EWR 75, LGA 30, other 45, unknown 75) and time at the airport (domestic 90, international 150), in `calendar-rules-engine.js`.
- C3: `Meeting_Type_Option_Map`.
- C1, C2, C3, C7: `Calendar_Rules_Slack_Target`.

**Stays with Alex:**
- The safety switches `Calendar_Buffers_Dry_Run` and `Meeting_Type_Sync_Apply`.
- Table and field IDs.
- The lists of Alex's and the team's addresses: they decide whose calendar counts, so a typo would change every workflow.
- Regular expressions and stop words.

**How each workflow reads it:** one Data Table node, Get Calendar Settings, ahead of the Code node, as C1 and C2 already do for Calendar Rules. The code keeps today's values as defaults, so a missing or blank row changes nothing, and it names any row it ignored in the Slack post, so a typo doesn't fail silently.

**First step:** build the table and the reader in `scripts/build-calendar-workflows.py` with tests, behind the defaults above. Then change C7 first, because it has the fewest settings.
