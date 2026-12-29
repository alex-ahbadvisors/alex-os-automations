#!/usr/bin/env python3
"""Build [C8] Calendar Sheet Mirror (n8n-workflows/c8-calendar-sheet-mirror.json).

Alex, 2026-12-28: Kendra edits one Google Sheet; the calendar workflows read only n8n
tables; a mirror copies the sheet into the tables once a day and on demand ("I just
don't think they'll change that much"). Code lives in n8n/code-nodes/c8-mirror-lib.js.
Run from the repo root. Rebuilds are idempotent (stable node ids).
"""
import json
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("bcw", os.path.join(HERE, "build-calendar-workflows.py"))
BCW = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BCW)

SHEET_ID = BCW.SETTINGS_SHEET_ID
GID = {"settings": 955719046, "rules": 1659318897, "conferences": 456841303, "away": 1469024209}
SHEETS_CRED = BCW.SHEETS_CRED
SLACK_CRED = BCW.SLACK_CRED
RULES_TABLE = BCW.RULES_TABLE
CONF_TABLE = BCW.CONFERENCES_TABLE
AWAY_TABLE = BCW.AWAY_TABLE
SETTINGS_TABLE = BCW.SETTINGS_TABLE
KENDRA = BCW.KENDRA_SLACK
S8 = "R13PnWNc00iTwmk7"
SEED_RULE_COLS = ["rule_id", "meeting_type", "title_keywords", "location_keywords", "buffer_before_min",
                  "buffer_after_min", "strict_buffers", "min_duration_min", "preferred_days", "allowed_days",
                  "earliest_start", "latest_start", "preferred_start", "day_group", "important",
                  "min_gap_important_min", "not_same_day_as", "creates_buffers", "priority", "active",
                  "exceptions", "source", "color_ids", "travel_included"]
SEED_CONF_COLS = ["name", "city", "venues", "start_date", "end_date", "timezone", "active"]


def nid(seed):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "aos-c8-mirror/" + seed))


def node(name, ntype, version, pos, params, **extra):
    n = {"parameters": params, "id": nid(name), "name": name, "type": ntype, "typeVersion": version, "position": pos}
    n.update(extra)
    return n


def lib():
    with open(os.path.join(REPO, "n8n", "code-nodes", "c8-mirror-lib.js"), encoding="utf-8") as fh:
        return fh.read().rstrip("\n") + "\n\n"


def table(name, pos, table_expr, continue_on_error=True):
    n = node(name, "n8n-nodes-base.dataTable", 1, pos, {
        "operation": "get",
        "dataTableId": {"__rl": True, "mode": "id", "value": table_expr},
        "returnAll": True,
    }, executeOnce=True, alwaysOutputData=True, retryOnFail=True, maxTries=3, waitBetweenTries=2000)
    if continue_on_error:
        n["onError"] = "continueRegularOutput"
    return n


def tab(name, pos, gid):
    return node(name, "n8n-nodes-base.googleSheets", 4.7, pos, {
        "documentId": {"__rl": True, "value": SHEET_ID, "mode": "id"},
        "sheetName": {"__rl": True, "value": gid, "mode": "id"},
        "options": {},
    }, credentials=SHEETS_CRED, executeOnce=True, alwaysOutputData=True, onError="continueRegularOutput",
        retryOnFail=True, maxTries=3, waitBetweenTries=2000)


def upsert(name, pos, table_expr, key):
    return node(name, "n8n-nodes-base.dataTable", 1, pos, {
        "operation": "upsert",
        "dataTableId": {"__rl": True, "mode": "id", "value": table_expr},
        "matchType": "allConditions",
        "filters": {"conditions": [{"keyName": key, "keyValue": "={{ $json.%s }}" % key}]},
        "columns": {"mappingMode": "autoMapInputData", "value": {}, "matchingColumns": [], "schema": [],
                    "attemptToConvertTypes": True, "convertFieldsToString": False},
        "options": {},
    }, retryOnFail=True, maxTries=3, waitBetweenTries=2000)


def code(name, pos, js):
    return node(name, "n8n-nodes-base.code", 2, pos, {"jsCode": js})


REPORT_JS = """const plans = [SETTINGS_PLAN(), RULES_PLAN(), CONF_PLAN(), AWAY_PLAN()];
let manual = false;
try { manual = $('Sync Now Form').isExecuted; } catch (e) { manual = false; }
const changed = [];
for (const p of plans) if (p.changes.length) changed.push('*' + p.label + '*: ' + p.changes.join(', '));
const problems = [];
for (const p of plans) { if (p.skipped) problems.push(p.skipped); for (const x of p.problems) problems.push(x); }
// A problem is posted once, not every day: only when the list of problems changes.
let store = {};
try { store = $getWorkflowStaticData('global'); } catch (e) { store = {}; }
const sig = problems.join('|');
const freshProblems = problems.length > 0 && sig !== (store.c8LastProblems || '');
store.c8LastProblems = sig;
if (!manual && !changed.length && !freshProblems) return [];
const lines = [':arrows_counterclockwise: Calendar sheet copied to n8n' + (manual ? ' (Sync now)' : '') + '.'];
if (changed.length) { lines.push('Updated:'); for (const c of changed) lines.push('\\u2022 ' + c); }
else lines.push('Nothing changed.');
if (problems.length) {
  lines.push('<@%s> please fix on the sheet (the n8n rows keep their old values until then):');
  for (const x of problems.slice(0, 15)) lines.push('\\u2022 ' + x);
  if (problems.length > 15) lines.push('\\u2022 \\u2026 and ' + (problems.length - 15) + ' more');
}
lines.push('<https://docs.google.com/spreadsheets/d/%s/edit|Open the Calendar Settings sheet>');
return [{ json: { text: lines.join('\\n') } }];
""" % (KENDRA, SHEET_ID)

SEED_JS = """// One-time seed (Alex runs it by hand): copy the live Calendar Rules and Conferences
// tables into their empty sheet tabs, so the sheet starts from what is running, not
// from an old copy. Refuses if either tab already has rows.
const RULE_COLS = %s;
const CONF_COLS = %s;
const has = mRows('Read Rules Tab (Seed)').length + mRows('Read Conferences Tab (Seed)').length;
if (has) return [{ json: { refuse: true, reason: 'The Calendar Rules or Conferences tab already has rows. Seeding again would overwrite edits, so nothing was written. Clear both tabs first only if you mean to start over.' } }];
function grid(node, first) {
  const rows = mRows(node);
  const cols = [];
  for (const k of first) if (rows.some(r => k in r)) cols.push(k);
  for (const r of rows) for (const k of Object.keys(r)) if (!SYS.includes(k) && !cols.includes(k)) cols.push(k);
  return { n: rows.length, values: [cols].concat(rows.map(r => cols.map(c => mBlank(r[c]) ? '' : mNorm(c, r[c])))) };
}
const rules = grid('Get Calendar Rules (Seed)', RULE_COLS);
const conf = grid('Get Conferences (Seed)', CONF_COLS);
if (!rules.n) return [{ json: { refuse: true, reason: 'The n8n Calendar Rules table could not be read or is empty, so nothing was written.' } }];
return [{ json: { refuse: false, rules: rules.values, conferences: conf.values, ruleRows: rules.n, conferenceRows: conf.n } }];
""" % (json.dumps(SEED_RULE_COLS), json.dumps(SEED_CONF_COLS))


def put_tab(name, pos, tab_title, expr):
    rng = "%27" + tab_title.replace(" ", "%20") + "%27!A1"
    return node(name, "n8n-nodes-base.httpRequest", 4.2, pos, {
        "method": "PUT",
        "url": "https://sheets.googleapis.com/v4/spreadsheets/%s/values/%s?valueInputOption=RAW" % (SHEET_ID, rng),
        "authentication": "predefinedCredentialType",
        "nodeCredentialType": "googleSheetsOAuth2Api",
        "sendBody": True,
        "specifyBody": "json",
        "jsonBody": "={{ JSON.stringify({ values: %s }) }}" % expr,
        "options": {},
    }, credentials=SHEETS_CRED)


def link(conns, a, b, out=0):
    conns.setdefault(a, {"main": []})
    while len(conns[a]["main"]) <= out:
        conns[a]["main"].append([])
    conns[a]["main"][out].append({"node": b, "type": "main", "index": 0})


def build():
    L = lib()
    N, C = [], {}
    N.append(node("Every Day 6 AM", "n8n-nodes-base.scheduleTrigger", 1.2, [0, 0],
                  {"rule": {"interval": [{"field": "cronExpression", "expression": "0 6 * * *"}]}}))
    N.append(node("Sync Now Form", "n8n-nodes-base.formTrigger", 2.2, [0, 200], {
        "formTitle": "Sync the calendar sheet now",
        "formDescription": "Copies the Calendar Settings sheet into n8n now instead of at 6 AM. The result posts in #calendar within a minute.",
        "formFields": {"values": [{"fieldLabel": "Note (optional)"}]},
        "responseMode": "onReceived",
        "options": {"buttonLabel": "Sync now", "appendAttribution": False,
                    "respondWithOptions": {"values": {"formSubmittedText": "Syncing. The result posts in #calendar within a minute."}}},
    }, webhookId=nid("form-webhook")))
    N.append(table("Get Calendar Settings", [240, 100], SETTINGS_TABLE))
    N.append(tab("Read Settings Tab", [460, 100], GID["settings"]))
    N.append(tab("Read Rules Tab", [680, 100], GID["rules"]))
    N.append(tab("Read Conferences Tab", [900, 100], GID["conferences"]))
    N.append(table("Get Calendar Rules", [1120, 100], RULES_TABLE))
    N.append(table("Get Conferences", [1340, 100], CONF_TABLE))
    N.append(tab("Read Away Tab", [1340, -100], GID["away"]))
    N.append(table("Get Away", [1340, 300], AWAY_TABLE))
    N.append(code("Plan Settings", [1580, -200], L + "return SETTINGS_PLAN().updates.map(r => ({ json: r }));\n"))
    N.append(upsert("Upsert Calendar Settings", [1800, -200], SETTINGS_TABLE, "key"))
    N.append(code("Plan Rules", [1580, 0], L + "return RULES_PLAN().updates.map(r => ({ json: r }));\n"))
    N.append(upsert("Upsert Calendar Rules", [1800, 0], RULES_TABLE, "rule_id"))
    N.append(code("Plan Conferences", [1580, 200], L + "return CONF_PLAN().updates.map(r => ({ json: r }));\n"))
    N.append(upsert("Upsert Conferences", [1800, 200], CONF_TABLE, "name"))
    N.append(code("Plan Away", [1580, 300], L + "return AWAY_PLAN().updates.map(r => ({ json: r }));\n"))
    N.append(upsert("Upsert Away", [1800, 300], AWAY_TABLE, "name"))
    N.append(code("Mirror Report", [1580, 500], L + REPORT_JS))
    N.append(node("Post to #calendar", "n8n-nodes-base.slack", 2.3, [1800, 500], {
        "select": "channel",
        "channelId": {"__rl": True, "mode": "id", "value": BCW.SLACK_CHANNEL_EXPR},
        "text": "={{ $json.text }}",
        "otherOptions": {"includeLinkToWorkflow": False, "mrkdwn": True},
    }, credentials=SLACK_CRED, webhookId=nid("slack-webhook")))
    for t in ("Every Day 6 AM", "Sync Now Form"):
        link(C, t, "Get Calendar Settings")
    for a, b in (("Get Calendar Settings", "Read Settings Tab"), ("Read Settings Tab", "Read Rules Tab"),
                 ("Read Rules Tab", "Read Conferences Tab"), ("Read Conferences Tab", "Get Calendar Rules"),
                 ("Get Calendar Rules", "Get Conferences"), ("Get Conferences", "Read Away Tab"),
                 ("Read Away Tab", "Get Away")):
        link(C, a, b)
    for b in ("Plan Settings", "Plan Rules", "Plan Conferences", "Plan Away", "Mirror Report"):
        link(C, "Get Away", b)
    link(C, "Plan Settings", "Upsert Calendar Settings")
    link(C, "Plan Rules", "Upsert Calendar Rules")
    link(C, "Plan Conferences", "Upsert Conferences")
    link(C, "Plan Away", "Upsert Away")
    link(C, "Mirror Report", "Post to #calendar")
    # One-time seed: tables -> empty tabs.
    N.append(node("Seed Sheet From Tables (run once)", "n8n-nodes-base.manualTrigger", 1, [0, 700], {}))
    N.append(table("Get Calendar Rules (Seed)", [240, 700], RULES_TABLE, continue_on_error=False))
    N.append(table("Get Conferences (Seed)", [460, 700], CONF_TABLE, continue_on_error=False))
    N.append(tab("Read Rules Tab (Seed)", [680, 700], GID["rules"]))
    N.append(tab("Read Conferences Tab (Seed)", [900, 700], GID["conferences"]))
    N.append(code("Build Seed", [1120, 700], L + SEED_JS))
    N.append(node("Tabs Empty?", "n8n-nodes-base.if", 2.2, [1340, 700], {
        "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                       "conditions": [{"id": nid("seed-if"), "leftValue": "={{ $json.refuse }}", "rightValue": False,
                                       "operator": {"type": "boolean", "operation": "false", "singleValue": True}}],
                       "combinator": "and"}, "options": {}}))
    N.append(put_tab("Write Rules Tab", [1580, 620], "Calendar Rules", "$('Build Seed').first().json.rules"))
    N.append(put_tab("Write Conferences Tab", [1800, 620], "Conferences", "$('Build Seed').first().json.conferences"))
    N.append(node("Seed Refused (see Build Seed output)", "n8n-nodes-base.noOp", 1, [1580, 800], {}))
    for a, b in (("Seed Sheet From Tables (run once)", "Get Calendar Rules (Seed)"),
                 ("Get Calendar Rules (Seed)", "Get Conferences (Seed)"),
                 ("Get Conferences (Seed)", "Read Rules Tab (Seed)"),
                 ("Read Rules Tab (Seed)", "Read Conferences Tab (Seed)"),
                 ("Read Conferences Tab (Seed)", "Build Seed"), ("Build Seed", "Tabs Empty?"),
                 ("Write Rules Tab", "Write Conferences Tab")):
        link(C, a, b)
    link(C, "Tabs Empty?", "Write Rules Tab", 0)
    link(C, "Tabs Empty?", "Seed Refused (see Build Seed output)", 1)
    N.append(node("About this workflow", "n8n-nodes-base.stickyNote", 1, [-40, -320], {
        "content": "## [C8] Calendar Sheet Mirror\nKendra edits the Google Sheet **Calendar Settings**. This copies its Settings, Calendar Rules and Conferences tabs into the n8n tables C1–C7 read: every day at 6 AM, and when someone uses the **Sync Now Form** link. Adds and updates only; never deletes. Results and problems post to #calendar.\n\nThe seed branch (bottom) runs once, by hand, to fill the two empty tabs from the live tables.",
        "height": 260, "width": 560}))
    return {
        "name": "[C8] Calendar Sheet Mirror",
        "nodes": N,
        "connections": C,
        "active": False,
        "settings": {"executionOrder": "v1", "timezone": "America/New_York", "errorWorkflow": S8,
                     "callerPolicy": "workflowsFromSameOwner"},
        "pinData": {},
    }


def graft_live(wf, live):
    """Copy the live workflow's identity onto a fresh build: the workflow id and,
    for every node that exists in both by name, its id, position and webhookId."""
    by = {n["name"]: n for n in live.get("nodes", [])}
    for n in wf["nodes"]:
        old = by.get(n["name"])
        if not old:
            continue
        n["id"] = old.get("id", n["id"])
        if "position" in old:
            n["position"] = old["position"]
        if old.get("webhookId"):
            n["webhookId"] = old["webhookId"]
    if live.get("id"):
        wf = dict({"id": live["id"]}, **wf)
    return report_last(wf)


def report_last(wf):
    """n8n (execution order v1) runs the branches of a fan top to bottom by canvas
    position. The report must run after every upsert, so a failed write stops the
    run before #calendar is told it worked: keep the report and its post below
    every Plan lane (2026-12-29, Alex asked why the fan isn't serial)."""
    by = {n["name"]: n for n in wf["nodes"]}
    lanes = [n for n in wf["nodes"] if n["name"].startswith(("Plan ", "Upsert "))]
    y = max(n["position"][1] for n in lanes) + 192
    by["Mirror Report"]["position"] = [by["Plan Settings"]["position"][0], y]
    by["Post to #calendar"]["position"] = [by["Upsert Calendar Settings"]["position"][0], y]
    return wf


def main():
    # An optional path writes elsewhere (the tests build into a temp folder, so a
    # test run never overwrites the committed export).
    committed = os.path.join(REPO, "n8n-workflows", "c8-calendar-sheet-mirror.json")
    out = sys.argv[1] if len(sys.argv) > 1 else committed
    wf = build()
    # 2026-12-29: keep what the live workflow already has (S1's export is the
    # committed file): node ids, positions and above all webhook ids. The Sync now
    # form's address is its webhookId, so a fresh one would break every Sync now link.
    if os.path.exists(committed):
        with open(committed, encoding="utf-8") as fh:
            live = json.load(fh)
        wf = graft_live(wf, live)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(wf, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("wrote", out)


if __name__ == "__main__":
    main()
