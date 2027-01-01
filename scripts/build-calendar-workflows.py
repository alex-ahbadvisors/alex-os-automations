#!/usr/bin/env python3
"""build-calendar-workflows.py: assemble the calendar-rules n8n workflows.

Writes, under --out (default: this repo):
  n8n-workflows/c1-calendar-rule-check.json   new  [C1] Calendar Rule Check
  n8n-workflows/c2-calendar-buffers.json      new  [C2] Calendar Buffers (dry run)
  n8n-workflows/c3-meeting-type-sync.json     new  [C3] Meeting Type Sync (plan only), v2
  n8n-workflows/c6-scheduling-draft-assistant.json  patched (slot selection only)
  n8n-workflows/d1-daily-brief.json             patched (one brief line from C1)
  n8n-workflows/c7-detect-conflicting-events.json  patched (ignores C2 buffers)

The shared JavaScript lives in n8n/code-nodes/ (calendar-rules-engine.js plus one
wrapper per Code node). Every Code node is engine + wrapper, so the rules logic
exists once. Edit the .js files and re-run; never hand-edit the Code nodes.

R2c and 8 are patched from --base (default: this repo) by node NAME, so the
script is idempotent: re-running on already-patched files gives the same output.

No network, no n8n API. Python 3.9+.
"""
import argparse
import copy
import json
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

CAL_CRED = {"googleCalendarOAuth2Api": {"id": "NWVOUqg1ysw03vVr", "name": "AHB Advisors Calendar"}}
SLACK_CRED = {"slackApi": {"id": "DvovCyTPlCPUoL2k", "name": "Abel N8N Token"}}
CALENDAR_ID = "alex@ahbadvisors.com"
KENDRA_SLACK = "U09M2QMJACF"
# #calendar (2026-12-26): where every calendar workflow posts when the variable is unset.
CALENDAR_SLACK = "C0CVBCZTPJT"
RULES_TABLE = "={{ $vars.Calendar_Rules_Table_Id }}"
CONFERENCES_TABLE = "={{ $vars.Conferences_Table_Id }}"
# 2026-12-29: the sheet's Away tab (days off, and days Alex works from another zone).
AWAY_TABLE = "={{ $vars.Away_Table_Id }}"
UNTYPED_CRON = "0 8 * * 1-5"   # Kendra's morning list, 8:00 ET weekdays (workflow timezone)
# The Slack morning list was replaced on 2026-12-25 by [C3] Meeting Type Sync and a
# ClickUp saved view ("Needs a meeting type"). Its code stays in
# n8n/code-nodes/c1-untyped-list.js; set True to put path 3 back into C1.
INCLUDE_UNTYPED_DM = False
CLICKUP_CRED = {"clickUpOAuth2Api": {"id": "WiEsUqUCPM9Xds21", "name": "ClickUp Alex Oauth"}}
AGENDA_LIST = "901107582941"   # [R2a] Calendar -> ClickUp Agenda tasks
C1_WORKFLOW_VAR = "={{ $vars.Calendar_Rules_C1_Workflow_Id }}"
# Calendar Settings (2026-12-28, Alex: every setting Kendra may tune lives where she can
# edit it, not in code). She edits the Google Sheet; [C8] mirrors it into n8n tables,
# and the calendar workflows read only the tables. Google Sheet "2026-12-28 Calendar Settings", owned by
# alex@ahbadvisors.com and read with the Sheets credential D1 and S1 already use.
SETTINGS_SHEET_ID = "1xFC_kU6jsMLvgtJSzGyh3wZNEqKQc_8KEHTyq88CB1I"
SETTINGS_SHEET_GID = 955719046
SHEETS_CRED = {"googleSheetsOAuth2Api": {"id": "80VJb4L9NWLlKxVM", "name": "Google Sheets account"}}
SETTINGS_NODE = "Get Calendar Settings"
SETTINGS_TABLE = "={{ $vars.Calendar_Settings_Table_Id }}"
SETTINGS_MARK = "Calendar Settings 2026-12-28"
REPO_SRC = [None]   # set by main(): the code-nodes folder
# The 2026-12-28 attendance block as #39 shipped it; replaced by the sheet version.
OLD_ATTEND_BLOCK = "function kwList(name, dflt) {\n  let s = dflt;\n  try { if ($vars[name]) s = String($vars[name]); } catch (x) {}\n  return s.split(',').map(k => k.trim().toLowerCase()).filter(Boolean);\n}\nconst DROPIN_KW = kwList('R2d_Dropin_Keywords',\n  'party,parties,happy hour,reception,mixer,meet & greet,meet and greet,meet-and-greet,cocktail party,cocktail hour,' +\n  'after-party,afterparty,open house,lounge,vip,activation,booth,soiree,soirée,celebration,🎉,🥂,🍸');\nconst SESSION_KW = kwList('R2d_Session_Keywords', 'keynote,panel,session,talk,fireside,masterclass,workshop,showcase');\nlet MIN_STAY = 30;\ntry { const v = Number($vars.R2d_Dropin_Min_Stay_Min); if (v > 0) MIN_STAY = v; } catch (x) {}\n"
# Channels, not DMs (Alex, 2026-12-26/28): the sheet's slack_channel, else #calendar.
# The old variable is not read: when blank, C1-C3 fell back to Kendra's DMs.
SLACK_CHANNEL_EXPR = ("={{ (() => { try { if (!$('" + SETTINGS_NODE + "').isExecuted) return ''; "
                      "const r = $('" + SETTINGS_NODE + "').all().map(i => i.json || {}).find(x => "
                      "String(x.Key || x.key || '').trim().toLowerCase() === 'slack_channel'); "
                      "const v = String((r && (r.Value || r.value)) || '').trim(); "
                      "return /^[CG][A-Z0-9]{8,}$/.test(v) ? v : ''; } catch (e) { return ''; } })() || '"
                      + CALENDAR_SLACK + "' }}")


def nid(seed):
    """Stable node id from a seed, so rebuilds do not churn the JSON."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "aos-calendar-rules/" + seed))


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def code(src_dir, wrapper):
    settings = read(os.path.join(src_dir, "calendar-settings.js"))
    engine = read(os.path.join(src_dir, "calendar-rules-engine.js"))
    body = read(os.path.join(src_dir, wrapper))
    return settings.rstrip("\n") + "\n\n" + engine.rstrip("\n") + "\n\n" + body


def node(name, ntype, version, pos, params, **extra):
    n = {"parameters": params, "id": nid(name + "|" + extra.pop("seed", "")), "name": name,
         "type": ntype, "typeVersion": version, "position": pos}
    n.update(extra)
    return n


def cal_trigger(name, trigger_on, pos):
    return node(name, "n8n-nodes-base.googleCalendarTrigger", 1, pos, {
        "pollTimes": {"item": [{"mode": "everyMinute"}]},
        "calendarId": {"__rl": True, "mode": "list", "value": CALENDAR_ID, "cachedResultName": CALENDAR_ID},
        "triggerOn": trigger_on,
        "options": {},
    }, credentials=CAL_CRED)


def rules_table(name, pos):
    return node(name, "n8n-nodes-base.dataTable", 1, pos, {
        "operation": "get",
        "dataTableId": {"__rl": True, "mode": "id", "value": RULES_TABLE},
        "returnAll": True,
    }, executeOnce=True, alwaysOutputData=True, retryOnFail=True, maxTries=3, waitBetweenTries=2000)


def conferences_table(name, pos):
    """v2: the Conferences Data Table. Optional: until Conferences_Table_Id is set
    (or if the read fails) the node continues with no rows, and the engine treats
    that as no conference windows."""
    n = rules_table(name, pos)
    n["parameters"]["dataTableId"]["value"] = CONFERENCES_TABLE
    n["onError"] = "continueRegularOutput"
    n["id"] = nid(name + "|conferences")
    return n


def cal_get_all(name, pos, time_min, time_max):
    return node(name, "n8n-nodes-base.googleCalendar", 1.3, pos, {
        "operation": "getAll",
        "calendar": {"__rl": True, "mode": "id", "value": CALENDAR_ID, "cachedResultName": CALENDAR_ID},
        "returnAll": True,
        "timeMin": time_min,
        "timeMax": time_max,
        "options": {"recurringEventHandling": "expand",
                    "timeZone": {"__rl": True, "mode": "list", "value": "America/New_York"}},
    }, credentials=CAL_CRED, executeOnce=True, alwaysOutputData=True, retryOnFail=True, maxTries=3,
        waitBetweenTries=2000)


def slack_dm(name, pos, text_expr):
    return node(name, "n8n-nodes-base.slack", 2.3, pos, {
        # Target is the n8n variable Calendar_Rules_Slack_Target: a channel id (C...)
        # or a person's user id (U..., posts as a DM from the bot). Unset: #calendar.
        "select": "channel",
        "channelId": {"__rl": True, "mode": "id",
                      "value": "={{ $vars.Calendar_Rules_Slack_Target || '%s' }}" % CALENDAR_SLACK},
        "text": text_expr,
        "otherOptions": {"includeLinkToWorkflow": False, "mrkdwn": True},
    }, credentials=SLACK_CRED, webhookId=nid(name + "|webhook"))


def if_true(name, pos, expr):
    return node(name, "n8n-nodes-base.if", 2.2, pos, {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
            "conditions": [{"id": nid(name + "|cond"), "leftValue": expr, "rightValue": True,
                            "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
            "combinator": "and"},
        "options": {}})


def code_node(name, pos, js, **extra):
    return node(name, "n8n-nodes-base.code", 2, pos, {"jsCode": js}, **extra)


def link(conns, src, dst, out=0, inp=0):
    outs = conns.setdefault(src, {"main": []})["main"]
    while len(outs) <= out:
        outs.append([])
    outs[out].append({"node": dst, "type": "main", "index": inp})


def note(name, pos, text, w=520, h=300):
    return node(name, "n8n-nodes-base.stickyNote", 1, pos, {"content": text, "width": w, "height": h})


# --------------------------------------------------------------------- C1
def away_table(name, pos):
    """2026-12-29: the Away Data Table. Optional like Conferences: until
    Away_Table_Id is set, or if the read fails, the node continues with no rows,
    and every day counts as a normal working day in Eastern."""
    n = rules_table(name, pos)
    n["parameters"]["dataTableId"]["value"] = AWAY_TABLE
    n["onError"] = "continueRegularOutput"
    n["id"] = nid(name + "|away")
    return n


def add_away(wf, after, name="Get Away"):
    """Put an Away read right after `after` (idempotent)."""
    wf = copy.deepcopy(wf)
    by = {n["name"]: n for n in wf["nodes"]}
    if after not in by:
        sys.exit("%s has no node %r to put %r after; refusing to patch" % (wf.get("name"), after, name))
    if name not in by:
        x, y = by[after]["position"]
        wf["nodes"].append(away_table(name, [x + 40, y + 200]))
    first = ((wf["connections"].get(after, {}).get("main") or [[]])[0] or [{}])[0].get("node")
    if first != name:
        splice_after(wf, after, [name])
    return wf


def build_c1(src):
    N, C = [], {}
    N.append(note("About C1", [-460, -120],
        "## [C1] Calendar Rule Check\nRead-only. Never edits the calendar.\n\n"
        "**Path 1** (top): a new or changed event on Alex's calendar is checked against the "
        "n8n Data Table **Calendar Rules** (days, buffers, important-meeting gaps, client vs BD days, "
        "lunch vs Alex Time). New breaks go to Kendra as one Slack DM per event. Double-bookings are "
        "[R2d]'s job, so they are not repeated here.\n\n"
        "**Path 2** (bottom): [8] Daily Brief calls this workflow at 7:45 and gets one line back, "
        "e.g. \"Calendar: 2 rule breaks in the next 7 days (...)\".\n\n"
        "Meeting types are set by Kendra in ClickUp and copied onto the event by [C3] Meeting Type Sync.\n\n"
        "Logic: `n8n/code-nodes/` in alex-os-automations (build script, do not edit here).", 560, 400))
    N.append(cal_trigger("Event Created", "eventCreated", [0, 0]))
    N.append(cal_trigger("Event Updated", "eventUpdated", [0, 200]))
    N.append(code_node("Normalize Trigger", [240, 100], code(src, "c1-normalize-trigger.js")))
    N.append(if_true("Anything To Check?", [460, 100], "={{ $json.process }}"))
    N.append(rules_table("Get Calendar Rules", [680, 80]))
    N.append(cal_get_all("Get Day Events", [900, 80],
                         "={{ $('Normalize Trigger').first().json.timeMin }}",
                         "={{ $('Normalize Trigger').first().json.timeMax }}"))
    N.append(code_node("Check Rules", [1120, 80], code(src, "c1-check-rules.js")))
    N.append(slack_dm("DM Kendra", [1340, 80], "={{ $json.text }}"))
    N.append(node("Nothing To Check", "n8n-nodes-base.noOp", 1, [680, 260], {}))
    link(C, "Event Created", "Normalize Trigger")
    link(C, "Event Updated", "Normalize Trigger")
    link(C, "Normalize Trigger", "Anything To Check?")
    link(C, "Anything To Check?", "Get Calendar Rules", 0)
    link(C, "Anything To Check?", "Nothing To Check", 1)
    link(C, "Get Calendar Rules", "Get Day Events")
    link(C, "Get Day Events", "Check Rules")
    link(C, "Check Rules", "DM Kendra")

    N.append(node("Brief Line Request", "n8n-nodes-base.executeWorkflowTrigger", 1.1, [0, 520],
                  {"inputSource": "passthrough"}))
    N.append(rules_table("Get Calendar Rules (Brief)", [240, 520]))
    N.append(cal_get_all("Get Next 7 Days", [460, 520], "={{ $now.toISO() }}",
                         "={{ $now.plus({ days: 7 }).toISO() }}"))
    N.append(code_node("Brief Line", [680, 520], code(src, "c1-brief-line.js")))
    link(C, "Brief Line Request", "Get Calendar Rules (Brief)")
    link(C, "Get Calendar Rules (Brief)", "Get Next 7 Days")
    link(C, "Get Next 7 Days", "Brief Line")

    if INCLUDE_UNTYPED_DM:
        build_c1_untyped(src, N, C)
    return {"name": "[C1] Calendar Rule Check", "nodes": N, "connections": C, "active": False,
            "settings": {"executionOrder": "v1", "timezone": "America/New_York",
                         "callerPolicy": "workflowsFromSameOwner", "saveDataSuccessExecution": "none"},
            "tags": [], "pinData": {}, "meta": {"templateCredsSetupCompleted": True}}


def build_c1_untyped(src, N, C):
    """Path 3 (off; see INCLUDE_UNTYPED_DM): Kendra's Slack morning list of untyped meetings."""
    N.append(node("Morning Untyped List", "n8n-nodes-base.scheduleTrigger", 1.3, [0, 760],
                  {"rule": {"interval": [{"field": "cronExpression", "expression": UNTYPED_CRON}]}}))
    N.append(rules_table("Get Calendar Rules (Untyped)", [240, 760]))
    N.append(conferences_table("Get Conferences (Untyped)", [460, 760]))
    N.append(cal_get_all("Get Upcoming Events", [680, 760], "={{ $now.toISO() }}",
                         "={{ $now.plus({ days: 60 }).toISO() }}"))
    N.append(code_node("Untyped List", [900, 760], code(src, "c1-untyped-list.js")))
    N.append(slack_dm("DM Kendra (Untyped)", [1120, 760], "={{ $json.text }}"))
    link(C, "Morning Untyped List", "Get Calendar Rules (Untyped)")
    link(C, "Get Calendar Rules (Untyped)", "Get Conferences (Untyped)")
    link(C, "Get Conferences (Untyped)", "Get Upcoming Events")
    link(C, "Get Upcoming Events", "Untyped List")
    link(C, "Untyped List", "DM Kendra (Untyped)")


# --------------------------------------------------------------------- C2
def gcal_http(name, pos, method, url, body_expr=None, **extra):
    params = {"method": method, "url": url, "authentication": "predefinedCredentialType",
              "nodeCredentialType": "googleCalendarOAuth2Api", "options": {}}
    if body_expr:
        params.update({"sendBody": True, "specifyBody": "json", "jsonBody": body_expr})
    return node(name, "n8n-nodes-base.httpRequest", 4.3, pos, params, credentials=CAL_CRED,
                retryOnFail=True, maxTries=3, waitBetweenTries=2000, **extra)


WRITERS = ("Tag Meeting", "Create Buffer", "Mark Buffer Made", "Move Buffer", "Stamp After Move", "Delete Buffer",
           "Stamp After Delete", "Unmark Buffer Made", "Delete Retired Buffer", "Delete Orphan Buffer",
           "Nudge Neighbour")


def fail_dm(writer):
    return "DM Kendra (" + writer + " Failed)"


def build_c2(src):
    N, C = [], {}
    base = "https://www.googleapis.com/calendar/v3/calendars/" + CALENDAR_ID.replace("@", "%40") + "/events"
    N.append(note("About C2", [-460, -160],
        "## [C2] Calendar Buffers: DRY RUN until Alex flips it\n"
        "Replaces Reclaim's Decompress and Travel blocks. When a meeting of a buffered type "
        "(Calendar Rules column `creates_buffers` = true) is created, moved or deleted, C2 works out its "
        "buffers before and after: 🚌 Travel, ✈️ Airport, 🛬 Landing, 📝 Prep or 😎 Decompress (the meeting is named in the description).\n\n"
        "**Dry run** (default): n8n variable `Calendar_Buffers_Dry_Run` is anything but `false`. "
        "Nothing is written; Kendra gets a DM with the changes it would make.\n\n"
        "**Live**: set the variable to `false`. Buffers are created busy and tagged in "
        "`extendedProperties.private` (aosBufferOwner = c2-calendar-buffers, aosBufferParent = meeting id, "
        "aosBufferSide = before/after); Google assigns their ids. C2 finds a meeting's buffers by those tags "
        "and only ever moves or deletes events carrying them for that meeting.\n\n"
        "The meeting itself carries `aosBufferMade_<side>` (the buffer C2 made) and "
        "`aosBufferSuppressed_<side>` (set when that buffer was deleted by hand; C2 never adds it back). "
        "No buffer state is kept in n8n, so a failed run loses nothing: the next run re-plans from the calendar. "
        "A write that fails after retries skips only the step that needs it and DMs Kendra. "
        "C2 plans from the meeting as re-read now (Get Meeting), never from the trigger's copy; every write "
        "chain ends with a write to the meeting, so one more run checks the result.\n\n"
        "Kill switch: deactivate this workflow, or set the variable back to `true`.\n\n"
        "v1 limits: recurring-series masters get no buffers; a buffer is re-planned only when its own "
        "meeting changes, not when a neighbour moves.", 600, 420))
    N.append(cal_trigger("Event Created", "eventCreated", [0, 0]))
    N.append(cal_trigger("Event Updated", "eventUpdated", [0, 180]))
    N.append(cal_trigger("Event Cancelled", "eventCancelled", [0, 360]))
    N.append(code_node("Normalize Trigger", [240, 180], code(src, "c2-normalize-trigger.js")))
    N.append(rules_table("Get Calendar Rules", [680, 180]))
    N.append(conferences_table("Get Conferences", [790, 340]))
    N.append(gcal_http("Find Existing Buffers", [460, 180], "GET",
        "=" + base + "?privateExtendedProperty=aosBufferOwner%3Dc2-calendar-buffers"
        "&privateExtendedProperty=aosBufferParent%3D{{ encodeURIComponent($('Normalize Trigger').item.json.parentId) }}"
        "&showDeleted=false&maxResults=50", alwaysOutputData=True,
        onError="continueRegularOutput"))  # a failed query skips only its meeting (S25)
    # Read the meeting again after the buffer query: Plan Buffers compares its
    # Made tag with the trigger's copy to tell a hand delete from C2's own work.
    N.append(gcal_http("Get Meeting", [570, 340], "GET",
        "=" + base + "/{{ encodeURIComponent($('Normalize Trigger').item.json.parentId) }}",
        alwaysOutputData=True, onError="continueRegularOutput"))
    N.append(code_node("Plan Window", [680, 340], code(src, "c2-plan-window.js")))
    N.append(cal_get_all("Get Nearby Events", [900, 180],
                         "={{ $('Plan Window').first().json.timeMin }}",
                         "={{ $('Plan Window').first().json.timeMax }}"))
    N.append(code_node("Plan Buffers", [1120, 180], code(src, "c2-plan-buffers.js")))
    N.append(if_true("Any Changes?", [1340, 180], "={{ $json.anyChanges }}"))
    N.append(if_true("Dry Run?", [1560, 160], "={{ $json.dryRun }}"))
    N.append(slack_dm("DM Kendra (Dry Run)", [1780, 60], "={{ $json.dmText }}"))
    N.append(node("Split Actions", "n8n-nodes-base.splitOut", 1, [1780, 280],
                  {"fieldToSplitOut": "actions", "options": {}}))
    N.append(node("Route Action", "n8n-nodes-base.switch", 3.2, [2000, 280], {
        "rules": {"values": [
            {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
                            "conditions": [{"id": nid("route|" + op), "leftValue": "={{ $json.op }}", "rightValue": op,
                                            "operator": {"type": "string", "operation": "equals"}}],
                            "combinator": "and"},
             "renameOutput": True, "outputKey": op}
            for op in ("create", "move", "delete", "retire", "tag", "purge", "notify", "nudge")]},
        "options": {}}))
    parent_url = "=" + base + "/{{ encodeURIComponent($json.parentId) }}"
    N.append(gcal_http("Tag Meeting", [2240, 20], "PATCH", parent_url, "={{ JSON.stringify($json.body) }}"))
    N.append(gcal_http("Create Buffer", [2240, 160], "POST", base, "={{ JSON.stringify($json.body) }}"))
    # The created buffer's id (assigned by Google) is recorded on its meeting.
    N.append(gcal_http("Mark Buffer Made", [2460, 160], "PATCH",
        "=" + base + "/{{ encodeURIComponent($json.extendedProperties.private.aosBufferParent) }}",
        "={{ JSON.stringify({ extendedProperties: { private: Object.fromEntries([['aosBufferMade_' + "
        "$json.extendedProperties.private.aosBufferSide, $json.id]]) } }) }}"))
    N.append(gcal_http("Move Buffer", [2240, 300], "PATCH",
                       "=" + base + "/{{ encodeURIComponent($json.bufferId) }}",
                       "={{ JSON.stringify($json.body) }}"))
    N.append(gcal_http("Delete Buffer", [2240, 440], "DELETE",
                       "=" + base + "/{{ encodeURIComponent($json.bufferId) }}"))
    # Retire: clear the meeting's Made tag first, then delete. If the delete
    # fails the buffer is still there and the next run deletes it again; the
    # order never leaves a Made tag pointing at a buffer C2 deleted.
    N.append(gcal_http("Unmark Buffer Made", [2240, 580], "PATCH", parent_url,
                       "={{ JSON.stringify($json.unmarkBody) }}"))
    # Every write continues on error: a write that still fails after retries
    # skips only the step that needs it (Mark after Create, Delete after
    # Unmark, so a Made tag never names a buffer C2 deleted) and tells Kendra.
    # The calendar stays consistent; C2 tries again on the meeting's next change.
    N.append(gcal_http("Delete Retired Buffer", [2460, 580], "DELETE",
                       "=" + base + "/{{ encodeURIComponent($('Split Actions').item.json.bufferId) }}"))
    # Move and dedupe Delete end with a write to the meeting (Create, Retire and
    # Tag already write it). That update triggers one more C2 run, which
    # re-plans from the meeting as it is then: if the meeting changed while this
    # run was writing, that run puts the buffers right.
    stamp = ("=" + base + "/{{ encodeURIComponent($('Split Actions').item.json.parentId) }}",
             "={{ JSON.stringify($('Split Actions').item.json.stampBody) }}")
    N.append(gcal_http("Stamp After Move", [2460, 300], "PATCH", *stamp))
    N.append(gcal_http("Stamp After Delete", [2460, 440], "PATCH", *stamp))
    # A meeting Google no longer has at all: its buffers go, nothing to stamp.
    N.append(gcal_http("Delete Orphan Buffer", [2240, 880], "DELETE",
                       "=" + base + "/{{ encodeURIComponent($json.bufferId) }}"))
    N.append(slack_dm("DM Kendra (C2 Notice)", [2240, 1020], "={{ $json.line }}"))
    # v2: a timestamp tag on the nearest meeting before / after one that moved,
    # was retyped or deleted. That update triggers C2 for the neighbour, which
    # re-plans its buffers from the calendar (v1 limit L4).
    N.append(gcal_http("Nudge Neighbour", [2240, 1160], "PATCH", parent_url, "={{ JSON.stringify($json.stampBody) }}"))
    # Records the moved meeting's span only once its nudges succeeded (retry otherwise).
    N.append(code_node("Remember Span", [2460, 1160], code(src, "c2-remember-span.js")))
    # v2 table check (missing rows or columns, bad color numbers), once a day.
    N.append(if_true("Table Problems?", [1340, 400], "={{ $json.anyTableDm }}"))
    N.append(slack_dm("DM Kendra (Table Check)", [1560, 500], "={{ $json.tableDm }}"))
    # One DM node per writer (no convergence point; each fires once per failed item).
    pos = {n["name"]: n["position"] for n in N}
    for w in WRITERS:
        N.append(slack_dm(fail_dm(w), [pos[w][0] + 110, pos[w][1] + 90],
            "={{ ':warning: *[C2] Calendar Buffers* could not finish this change (" + w + "):\\n' + "
            "($('Split Actions').item.json.line || '• update the meeting\\'s buffer tags') + "
            "'\\nC2 tries again the next time the meeting changes. If the meeting was deleted and a "
            "Buffer event is still there, delete it by hand.' }}"))
    N.append(node("No Buffer Changes", "n8n-nodes-base.noOp", 1, [1560, 360], {}))
    for t in ("Event Created", "Event Updated", "Event Cancelled"):
        link(C, t, "Normalize Trigger")
    # Find Existing Buffers and Get Meeting run once per changed meeting,
    # straight after Normalize, so their items stay index-aligned with the
    # meetings (query first, then the meeting re-read; Plan Buffers relies on
    # that order). The rules and nearby-events reads then run once each
    # (executeOnce).
    link(C, "Normalize Trigger", "Find Existing Buffers")
    link(C, "Find Existing Buffers", "Get Meeting")
    link(C, "Get Meeting", "Plan Window")
    link(C, "Plan Window", "Get Calendar Rules")
    link(C, "Get Calendar Rules", "Get Conferences")
    link(C, "Get Conferences", "Get Nearby Events")
    link(C, "Get Nearby Events", "Plan Buffers")
    link(C, "Plan Buffers", "Any Changes?")
    link(C, "Any Changes?", "Dry Run?", 0)
    link(C, "Any Changes?", "No Buffer Changes", 1)
    link(C, "Dry Run?", "DM Kendra (Dry Run)", 0)
    link(C, "Dry Run?", "Split Actions", 1)
    link(C, "Split Actions", "Route Action")
    link(C, "Route Action", "Create Buffer", 0)
    link(C, "Route Action", "Move Buffer", 1)
    link(C, "Route Action", "Delete Buffer", 2)
    link(C, "Route Action", "Unmark Buffer Made", 3)
    link(C, "Route Action", "Tag Meeting", 4)
    link(C, "Route Action", "Delete Orphan Buffer", 5)
    link(C, "Route Action", "DM Kendra (C2 Notice)", 6)
    link(C, "Route Action", "Nudge Neighbour", 7)
    link(C, "Nudge Neighbour", "Remember Span", 0)
    link(C, "Plan Buffers", "Table Problems?")
    link(C, "Table Problems?", "DM Kendra (Table Check)", 0)
    link(C, "Move Buffer", "Stamp After Move")
    link(C, "Delete Buffer", "Stamp After Delete")
    link(C, "Create Buffer", "Mark Buffer Made")
    link(C, "Unmark Buffer Made", "Delete Retired Buffer", 0)
    for w in WRITERS:
        link(C, w, fail_dm(w), 1)
    for n in N:
        if n["name"] in WRITERS:
            n["onError"] = "continueErrorOutput"
    return {"name": "[C2] Calendar Buffers", "nodes": N, "connections": C, "active": False,
            "settings": {"executionOrder": "v1", "timezone": "America/New_York",
                         "saveDataSuccessExecution": "none"},
            "tags": [], "pinData": {}, "meta": {"templateCredsSetupCompleted": True}}


# --------------------------------------------------------------------- C3
def build_c3(src):
    """[C3] Meeting Type Sync: ClickUp "Meeting type" dropdown -> aosMeetingType on the event."""
    N, C = [], {}
    base = "https://www.googleapis.com/calendar/v3/calendars/" + CALENDAR_ID.replace("@", "%40") + "/events"
    plain = lambda f: read(os.path.join(src, f))   # C3 needs no rules engine
    N.append(note("About C3", [-460, -160],
        "## [C3] Meeting Type Sync: PLAN ONLY until Alex flips it\n"
        "Every 15 minutes it reads the [R2a] agenda tasks (ClickUp list " + AGENDA_LIST + ") and copies "
        "each task's **Meeting type** dropdown onto the Google event named by the task's "
        "gCal ID: the private extended property `aosMeetingType` = the rule_id (Steerco = STEERCO, "
        "Readout = READOUT, Kickoff = KICKOFF, Working session = WORKING, Conference = CONFERENCE, "
        "Regular = DEFAULT); clearing the dropdown removes it. Only that key is written, only when it "
        "differs, and only for an active Calendar Rules id. Two tasks naming one event: neither is written. "
        "The title is never touched. "
        "The write fires C2's update trigger, which re-plans the buffers.\n\n"
        "**Plan only** (default): n8n variable `Meeting_Type_Sync_Apply` is anything but `true`. Kendra gets "
        "a DM with what it would write. **Apply**: set it to `true`.\n\n"
        "Needs `ClickUp_Meeting_Type_Field_Id` (the dropdown's field id); without it C3 does nothing. "
        "Optional `Meeting_Type_Option_Map` (JSON, option id or name -> rule_id).\n\n"
        "Logic: `n8n/code-nodes/c3-*.js` in alex-os-automations (build script, do not edit here).", 600, 380))
    N.append(node("Every 15 Minutes", "n8n-nodes-base.scheduleTrigger", 1.3, [0, 0],
                  {"rule": {"interval": [{"field": "minutes", "minutesInterval": 15}]}}))
    N.append(if_true("Field Id Set?", [220, 0],
        "={{ !!$vars.ClickUp_Meeting_Type_Field_Id && $vars.ClickUp_Meeting_Type_Field_Id !== 'pending' }}"))
    N.append(node("Not Set Up Yet", "n8n-nodes-base.noOp", 1, [440, 160], {}))
    N.append(node("Get Agenda Tasks", "n8n-nodes-base.httpRequest", 4.2, [440, 0], {
        "url": "https://api.clickup.com/api/v2/list/" + AGENDA_LIST + "/task",
        "authentication": "predefinedCredentialType", "nodeCredentialType": "clickUpOAuth2Api",
        "sendQuery": True,
        "queryParameters": {"parameters": [
            {"name": "include_closed", "value": "true"},
            {"name": "subtasks", "value": "false"},
            # [R2a] sets every agenda task's due date (meeting start minus 24 h) on
            # create and on reschedule, so the due date bounds the window. Tasks
            # with the field empty are read too, so a cleared type can be removed.
            {"name": "due_date_gt", "value": "={{ $now.minus({ days: 2 }).toMillis() }}"}]},
        "options": {"pagination": {"pagination": {
            "parameters": {"parameters": [{"type": "qs", "name": "page", "value": "={{ $pageCount }}"}]},
            "paginationCompleteWhen": "other",
            "completeExpression": "={{ $response.body.last_page === true || (($response.body.tasks || []).length < 100) }}",
            "limitPagesFetched": True, "maxRequests": 20, "requestInterval": 250}}}},
        credentials=CLICKUP_CRED, retryOnFail=True, maxTries=3, waitBetweenTries=2000, executeOnce=True))
    # The values C3 may write: the active rule_ids of Calendar Rules.
    N.append(rules_table("Get Calendar Rules", [550, 160]))
    # 2026-12-28: Plan Type Sync reads meeting_type_map from the Calendar Settings sheet.
    settings_js = read(os.path.join(src, "calendar-settings.js")).rstrip("\n") + "\n\n"
    N.append(code_node("Plan Type Sync", [660, 0], settings_js + plain("c3-plan-type-sync.js")))
    # One read per planned task, index-aligned with Plan Type Sync. A deleted or
    # missing event continues, so one bad task never stops the run.
    N.append(gcal_http("Get Event", [880, 0], "GET",
        "=" + base + "/{{ encodeURIComponent($json.gcalId || 'none') }}",
        alwaysOutputData=True, onError="continueRegularOutput"))
    N.append(code_node("Decide Type Writes", [1100, 0], plain("c3-decide-type-writes.js")))
    N.append(if_true("Anything To Tell?", [1320, -120], "={{ $json.anyDm }}"))
    N.append(slack_dm("DM Kendra (C3)", [1540, -120], "={{ $json.dmText }}"))
    N.append(if_true("Apply Writes?", [1320, 120], "={{ $json.anyWrites }}"))
    N.append(node("Split Writes", "n8n-nodes-base.splitOut", 1, [1540, 120],
                  {"fieldToSplitOut": "writes", "options": {}}))
    N.append(gcal_http("Set Meeting Type", [1760, 120], "PATCH",
        "=" + base + "/{{ encodeURIComponent($json.gcalId) }}", "={{ JSON.stringify($json.body) }}",
        onError="continueErrorOutput"))
    N.append(code_node("Remember Writes", [1980, 60], plain("c3-remember-writes.js")))
    N.append(slack_dm("DM Kendra (Set Meeting Type Failed)", [1980, 240],
        "={{ ':warning: *[C3] Meeting Type Sync* could not set the meeting type:\\n' + "
        "($('Split Writes').item.json.line || '') + '\\nIt tries again in 15 minutes.' }}"))
    link(C, "Every 15 Minutes", "Field Id Set?")
    link(C, "Field Id Set?", "Get Agenda Tasks", 0)
    link(C, "Field Id Set?", "Not Set Up Yet", 1)
    link(C, "Get Agenda Tasks", "Get Calendar Rules")
    link(C, "Get Calendar Rules", "Plan Type Sync")
    link(C, "Plan Type Sync", "Get Event")
    link(C, "Get Event", "Decide Type Writes")
    link(C, "Decide Type Writes", "Anything To Tell?")
    link(C, "Decide Type Writes", "Apply Writes?")
    link(C, "Anything To Tell?", "DM Kendra (C3)", 0)
    link(C, "Apply Writes?", "Split Writes", 0)
    link(C, "Split Writes", "Set Meeting Type")
    link(C, "Set Meeting Type", "Remember Writes", 0)
    link(C, "Set Meeting Type", "DM Kendra (Set Meeting Type Failed)", 1)
    return {"name": "[C3] Meeting Type Sync", "nodes": N, "connections": C, "active": False,
            "settings": {"executionOrder": "v1", "timezone": "America/New_York",
                         "saveDataSuccessExecution": "none"},
            "tags": [], "pinData": {}, "meta": {"templateCredsSetupCompleted": True}}


# --------------------------------------------------------------------- R2c
EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "Suggested meeting duration (minutes)": {"type": "integer", "description": "Meeting duration in minutes; assume 30 if not stated"},
        "Time slot search start date": {"type": "string", "description": "ISO date YYYY-MM-DD for the start of the search window"},
        "Time slot search end date": {"type": "string", "description": "ISO date YYYY-MM-DD for the end of the search window"},
        "Meeting type": {"type": "string",
                         "enum": ["readout", "steerco", "kickoff", "lunch", "coffee", "working session", "check-in", "bd", "intro",
                                  "conference", "other"],
                         "description": "One word for the kind of meeting; see the system message"},
        "Counterpart in Europe": {"type": "boolean", "description": "true if the person Alex would meet is based in Europe (or the UK)"},
        # 2026-12-29: the other person's zone, so the reply reads in their time.
        "Counterpart time zone": {"type": "string", "description": "IANA time zone (e.g. America/Los_Angeles) of the person Alex is replying to, only when the thread shows it; empty otherwise"},
        "Time zone evidence": {"type": "string", "description": "The words in the thread that show that time zone, quoted, at most 15 words; empty when there is no time zone"},
        # 2026-12-29: the working hours they state, their own clock.
        "Counterpart work start": {"type": "string", "description": "The time their working day starts, like 8:00 AM, only if they state it; empty otherwise"},
        "Counterpart work end": {"type": "string", "description": "The time their working day ends, like 6:00 PM, only if they state it; empty otherwise"},
    },
    "required": [],
}
EXTRACT_ADDENDUM = (
    "\n\nALSO RETURN \"Meeting type\", one of:\n"
    "- readout: Alex presents findings or results to a client\n"
    "- steerco: a steering committee meeting with a client's leadership\n"
    "- kickoff: the first working meeting of a new client project\n"
    "- lunch / coffee: an in-person lunch or coffee\n"
    "- working session: an hour-long working meeting with a current client\n"
    "- check-in: a short recurring progress call with a current client\n"
    "- bd: business development or networking with someone Alex already knows\n"
    "- intro: unsolicited inbound from someone Alex does not know (cold email, LinkedIn, a Calendly link, a salesperson or vendor pitch)\n"
    "- conference: a meeting at a conference or trade show (e.g. a CES 1:1)\n"
    "- other: none of these\n"
    "And \"Counterpart in Europe\": true only if the thread shows the person is based in Europe or the UK.\n"
    "And \"Counterpart time zone\": the IANA time zone name (America/Los_Angeles, America/Chicago, Europe/London, "
    "Asia/Singapore) of the person Alex is replying to (the latest sender who is not Alex or Kendra). Fill it ONLY "
    "from what the thread shows: a time zone they write (\"2pm Pacific\", \"London time\"), where they say they are "
    "or will be (\"I'm in Austin next week\"), or the city in their email signature. NEVER guess from a name, a "
    "company, an email domain or a phone number. If the thread doesn't show it, return an empty string. When you "
    "fill it, put the words that show it, quoted from the thread, in \"Time zone evidence\".\n"
    "And \"Counterpart work start\" / \"Counterpart work end\": only when that person states their working hours "
    "(\"I work 8:00am to 6:00pm\"), the two times on their own clock, like 8:00 AM and 6:00 PM. Otherwise empty."
)
EXTRACT_MARK = "ALSO RETURN \"Meeting type\""


# 2026-12-28: the writer proposes however many times the engine found.
WRITER_TEXT = ("=The times to propose ({{ $json.slotCount }} found; DO NOT CHANGE THESE, copy each one exactly, "
               "time zone included):\n{{ $json.proposedTimesText || '(none found)' }}\n\n"
               "Original email thread (for recipient name, tone, and to detect if it was addressed to Alex):\n---\n"
               "{{ $('Flatten Messages').item.json.messagesText }}\n---")
WRITER_FIXES = [
    ("proposing EXACTLY the three times from the prior phase. DO NOT CHANGE THE TIMES.",
     "proposing exactly the times from the prior phase (normally three). DO NOT CHANGE THE TIMES. "
     "If fewer than three are given, propose only those. If none are given, propose no times and ask "
     "which two or three times work for them."),
    ("- Propose exactly the 3 given times as a bulleted list.",
     "- Propose exactly the given times as a bulleted list, each copied word for word, time zone included "
     "(on conference days a time reads like \"1:00 PM PT (4:00 PM ET)\")."),
    ("- The three times in a <ul>, each as <li><strong>...</strong></li>.",
     "- The times in a <ul>, each as <li><strong>...</strong></li>."),
    # 2026-12-29: a time can read in the recipient's zone first.
    ("- NEVER include a subject line in the body (this is a reply).",
     "- A time can show two or three zones, like \"11:00 AM PT (2:00 PM ET)\": the first is the recipient's own "
     "time. Copy every zone exactly; never convert or drop one.\n"
     "- NEVER include a subject line in the body (this is a reply)."),
    # 2026-12-29 (Alex): no dashes in his voice; inserted above the zone line, which stays intact.
    ("- A time can show two or three zones,",
     "- NEVER use an em dash or an en dash; use a comma, a colon or a full stop.\n"
     "- A date can show the recipient's date and then Alex's in brackets, like \"Wednesday, January 13 "
     "(Tuesday, January 12 ET)\". Copy it exactly.\n"
     "- A time can show two or three zones,"),
]


def writer_system(msg):
    for old, new in WRITER_FIXES:
        if new in msg:
            continue
        if msg.count(old) != 1:
            sys.exit("R2c writer anchor not found exactly once: %r" % old[:50])
        msg = msg.replace(old, new)
    return msg


PING_TEXT = ("=<@U09M2QMJACF> - This note was drafted with alex's calendar -- please review and check it did his "
             "calendar prior to sending. \n\n{{ $('Slot Engine (Code)').item.json.summaryForEA }}\n\n"
             "{{ $('Flatten Messages').item.json.conversationWebUrl }}")


def patch_r2c(wf, src):
    wf = copy.deepcopy(wf)
    by = {n["name"]: n for n in wf["nodes"]}
    for need in ("Extract Parser", "Extract with AI", "Aggregate Busy Events", "Slot Engine (Code)"):
        if need not in by:
            sys.exit("R2c is missing node %r; refusing to patch" % need)
    by["Extract Parser"]["parameters"]["inputSchema"] = json.dumps(EXTRACT_SCHEMA, indent=2)
    opts = by["Extract with AI"]["parameters"].setdefault("options", {})
    sysmsg = opts.get("systemMessage", "=")
    # The addendum always sits at the end; an older copy is replaced, so a changed
    # addendum (v2 added steerco and conference) lands once and rebuilds stay idempotent.
    if EXTRACT_MARK in sysmsg:
        sysmsg = sysmsg[:sysmsg.index("\n\n" + EXTRACT_MARK)]
    opts["systemMessage"] = sysmsg.rstrip() + EXTRACT_ADDENDUM
    agg = by["Aggregate Busy Events"]
    if "Get Calendar Rules" not in by:
        x, y = agg["position"]
        rules = rules_table("Get Calendar Rules", [x + 112, y + 200])
        rules["id"] = nid("r2c|Get Calendar Rules")
        wf["nodes"].append(rules)
    if "Get Conferences" not in {n["name"] for n in wf["nodes"]}:
        x, y = agg["position"]
        conf = conferences_table("Get Conferences", [x + 224, y + 200])
        conf["id"] = nid("r2c|Get Conferences")
        wf["nodes"].append(conf)
    by_now = {n["name"]: n for n in wf["nodes"]}
    by_now["Get Calendar Rules"]["onError"] = "continueRegularOutput"  # table down -> default grid
    wf["connections"]["Aggregate Busy Events"] = {"main": [[{"node": "Get Calendar Rules", "type": "main", "index": 0}]]}
    wf["connections"]["Get Calendar Rules"] = {"main": [[{"node": "Get Conferences", "type": "main", "index": 0}]]}
    wf["connections"]["Get Conferences"] = {"main": [[{"node": "Slot Engine (Code)", "type": "main", "index": 0}]]}
    by["Slot Engine (Code)"]["parameters"]["jsCode"] = code(src, "r2c-slot-engine.js")
    # ---- 2026-12-28 pre-CES fixes (Alex: "fix C6 before CES") ----
    # 1. Read every busy event in the window. The old 100-event cap could drop the
    #    busiest days (CES week) and offer times that are taken.
    fbe = by["Find Busy Events"]["parameters"]
    fbe.pop("limit", None)
    fbe["returnAll"] = True
    # 2. The duplicate check read /comments but the marker is written as a post
    #    (POST /v1/posts), so it never saw it. Read /posts (Missive: GET
    #    /v1/conversations/:id/posts, newest first, max 10) and keep /comments as a
    #    fallback field so an older marker still counts.
    chk = by["Check Existing Draft Marker"]["parameters"]
    chk["url"] = "=https://public.missiveapp.com/v1/conversations/{{ $json.conversationId }}/posts?limit=10"
    cond = by["Already Drafted?"]["parameters"]["conditions"]["conditions"][0]
    cond["leftValue"] = ("={{ ([].concat($json.posts || [], $json.comments || []).some(p => "
                         "String(p.markdown || p.text || p.body || '').includes('[auto-scheduling-draft-created]'))) ? 'dup' : 'new' }}")
    # 3. The writer was told "exactly three" even when the engine found fewer.
    wr = by["Write Email Draft"]["parameters"]
    wr["text"] = WRITER_TEXT
    opts_w = wr.setdefault("options", {})
    opts_w["systemMessage"] = writer_system(opts_w.get("systemMessage", "="))
    # 4. Kendra's ping carries the engine's summary (how many times, which rule,
    #    "widen the window" when short) and keeps its channel.
    ping = by["Slack Ping Kendra"]["parameters"]
    ping["text"] = PING_TEXT
    return wf


# ----------------------------------------------------------------------- 8
BRIEF_SNIPPET_MARK = "// --- Calendar rule line (from [C1]) ---"
BRIEF_SNIPPET = (
    BRIEF_SNIPPET_MARK + "\n"
    "// [C1] Calendar Rule Check returns one line. 'Calendar Rule Line' runs in\n"
    "// series before the merge, so it has always executed by now; a failed call\n"
    "// prints an honest 'unavailable' rather than breaking the brief.\n"
    "var calendarRuleLine = '';\n"
    "try { calendarRuleLine = ($('Calendar Rule Line').first().json || {}).line || ''; } catch (e) { calendarRuleLine = ''; }\n"
    "md += '- ' + (calendarRuleLine || 'Calendar: rule check unavailable ([C1] did not answer).') + '\\n';\n"
)
BRIEF_ANCHOR = "md += '\\n';\n\n// --- My Action Items ---"
# 2026-12-29 (Alex): Monday money line from [F3] Money Line (scripts/build-money-line.py).
# D1 decides the day (Monday in ET), so a missing or failed F3 still prints an
# honest line on Mondays and nothing on other days.
F3_WORKFLOW_VAR = "={{ $vars.Money_Line_F3_Workflow_Id }}"
MONEY_SNIPPET_MARK = "// --- Money line (from [F3], Mondays) ---"
MONEY_SNIPPET = (
    MONEY_SNIPPET_MARK + "\n"
    "var f3Monday = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', weekday: 'short' }).format(new Date()) === 'Mon';\n"
    "if (f3Monday) {\n"
    "  var f3 = {};\n"
    "  try { f3 = $('Money Line').first().json || {}; } catch (e) { f3 = {}; }\n"
    "  md += '- ' + (f3.line || 'Money: unavailable ([F3] did not answer).') + '\\n';\n"
    "  var f3d = Array.isArray(f3.details) ? f3.details.slice(0, 2) : [];\n"
    "  for (var f3i = 0; f3i < f3d.length; f3i++) md += '  - ' + f3d[f3i] + '\\n';\n"
    "}\n"
)


def patch_brief(wf):
    wf = copy.deepcopy(wf)
    by = {n["name"]: n for n in wf["nodes"]}
    for need in ("Format Calendar", "Wait for All Data", "Deterministic Assembly"):
        if need not in by:
            sys.exit("[8] is missing node %r; refusing to patch" % need)
    asm = by["Deterministic Assembly"]["parameters"]
    if BRIEF_SNIPPET_MARK not in asm["jsCode"]:
        if asm["jsCode"].count(BRIEF_ANCHOR) != 1:
            sys.exit("[8] Deterministic Assembly anchor not found exactly once; refusing to patch")
        asm["jsCode"] = asm["jsCode"].replace(BRIEF_ANCHOR, BRIEF_SNIPPET + BRIEF_ANCHOR)
    if MONEY_SNIPPET_MARK not in asm["jsCode"]:
        if asm["jsCode"].count(BRIEF_ANCHOR) != 1:
            sys.exit("[8] Deterministic Assembly anchor not found exactly once; refusing to add the money line")
        asm["jsCode"] = asm["jsCode"].replace(BRIEF_ANCHOR, MONEY_SNIPPET + BRIEF_ANCHOR)
    fc = by["Format Calendar"]
    if "Calendar Rule Line" not in by:
        x, y = fc["position"]
        wf["nodes"].append(node("Calendar Rule Line", "n8n-nodes-base.executeWorkflow", 1.3, [x + 112, y - 176], {
            "workflowId": {"__rl": True, "mode": "id", "value": C1_WORKFLOW_VAR},
            "workflowInputs": {"mappingMode": "defineBelow", "value": {}, "matchingColumns": [], "schema": [],
                               "attemptToConvertTypes": False, "convertFieldsToString": True},
            "options": {"waitForSubWorkflow": True}},
            seed="brief", executeOnce=True, alwaysOutputData=True, onError="continueRegularOutput"))
    if "Money Line" not in {n["name"] for n in wf["nodes"]}:
        x, y = fc["position"]
        wf["nodes"].append(node("Money Line", "n8n-nodes-base.executeWorkflow", 1.3, [x + 336, y - 176], {
            "workflowId": {"__rl": True, "mode": "id", "value": F3_WORKFLOW_VAR},
            "workflowInputs": {"mappingMode": "defineBelow", "value": {}, "matchingColumns": [], "schema": [],
                               "attemptToConvertTypes": False, "convertFieldsToString": True},
            "options": {"waitForSubWorkflow": True}},
            seed="money", executeOnce=True, alwaysOutputData=True, onError="continueRegularOutput"))
    # Format Calendar -> Calendar Rule Line -> Money Line -> Wait for All Data (input 0).
    # Assembly reads $('Format Calendar').all() directly, so the merge input only gates order;
    # both sub-workflow calls have always run (or failed softly) by the time it assembles.
    wf["connections"]["Format Calendar"] = {"main": [[{"node": "Calendar Rule Line", "type": "main", "index": 0}]]}
    wf["connections"]["Calendar Rule Line"] = {"main": [[{"node": "Money Line", "type": "main", "index": 0}]]}
    wf["connections"]["Money Line"] = {"main": [[{"node": "Wait for All Data", "type": "main", "index": 0}]]}
    # 2026-12-26 (Alex): the wiki copy links to the day's ClickUp task and Drive file,
    # so the commit runs after both exist: Build Metadata -> Upload -> Create a task
    # -> Collect Artifact URLs -> [Flatten Metrics, Commit brief to alex-wiki].
    for need in ("Build Metadata", "Upload COS brief markdown", "Collect Artifact URLs", "Commit brief to alex-wiki", "Flatten Metrics"):
        if need not in by:
            sys.exit("[8] is missing node %r; refusing to patch" % need)
    wf["connections"]["Build Metadata"] = {"main": [[{"node": "Upload COS brief markdown", "type": "main", "index": 0}]]}
    wf["connections"]["Collect Artifact URLs"] = {"main": [[{"node": "Flatten Metrics", "type": "main", "index": 0},
                                                            {"node": "Commit brief to alex-wiki", "type": "main", "index": 0}]]}
    commit = by["Commit brief to alex-wiki"]
    commit["parameters"]["fileContent"] = BRIEF_COMMIT_CONTENT
    cx, cy = by["Collect Artifact URLs"]["position"]
    commit["position"] = [cx + 224, cy + 192]
    return wf


# The committed wiki copy = the brief + one links line. The augmenter (brief-augment.py)
# splices only the pending-notice region, so a trailing line is safe.
BRIEF_COMMIT_CONTENT = (
    "={{ $('Collect Artifact URLs').first().json.briefMarkdown }}\n\n---\n"
    "Links: {{ $('Collect Artifact URLs').first().json.clickupUrl ? '[ClickUp task](' + "
    "$('Collect Artifact URLs').first().json.clickupUrl + ')' : 'ClickUp task not created' }} · "
    "{{ $('Collect Artifact URLs').first().json.gdriveUrl ? '[Google Drive](' + "
    "$('Collect Artifact URLs').first().json.gdriveUrl + ')' : 'Drive file not created' }}\n"
)


# ---------------------------------------------------------------------- R2d
R2D_MARK = "aosBufferOwner === 'c2-calendar-buffers'"
R2D_NOISE_MARK = "R2d noise fix 2026-12-25"
R2D_HOLD_MARK = "R2d hold skip 2026-12-25"
R2D_QUIET_MARK = "R2d fewer false conflicts 2026-12-30"
R2D_ATTEND_MARK = "R2d attendance 2026-12-28"
R2D_TZ_MARK = "R2d display zone 2026-12-29"
R2D_AWAY_MARK = "R2d away zone 2026-12-29"
CLICKUP_WORKSPACE = "9011763462"


def patch_r2d(wf):
    """[R2d] Detect Conflicting Events ignores C2's buffers: a buffer is not a
    meeting, and once C2 is live every buffer would otherwise raise a conflict
    task. Two inserts, both keyed on C2's private marker; nothing else changes."""
    wf = copy.deepcopy(wf)
    by = {n["name"]: n for n in wf["nodes"]}
    norm = by["Normalize Trigger"]["parameters"]
    if R2D_MARK not in norm["jsCode"]:
        old = "const processTrigger = !isAllDayTrigger"
        if norm["jsCode"].count(old) != 1:
            sys.exit("[R2d] Normalize Trigger anchor not found exactly once; refusing to patch")
        norm["jsCode"] = norm["jsCode"].replace(old,
            "// [C2] Calendar Buffers events are buffers, not meetings (2026-12-16).\n"
            "const isC2Buffer = (((trig.extendedProperties || {}).private) || {}).aosBufferOwner === 'c2-calendar-buffers';\n"
            "const processTrigger = !isC2Buffer && !isAllDayTrigger")
    comp = by["Compute Conflicts"]["parameters"]
    if R2D_MARK not in comp["jsCode"]:
        old = "for (const item of $input.all()) {\n  const ev = item.json || {};\n"
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old, old +
            "  // [C2] Calendar Buffers events never count as a conflict (2026-12-16).\n"
            "  if ((((ev.extendedProperties || {}).private) || {}).aosBufferOwner === 'c2-calendar-buffers') continue;\n")
    # 2026-12-25 noise fixes (#scheduling was mostly repeats): skip events that have
    # already ended, skip mirror copies of the trigger (same title, start and end),
    # and post to Slack only when a conflict task is first created.
    if R2D_NOISE_MARK not in norm["jsCode"]:
        old = "const processTrigger = !isC2Buffer && !isAllDayTrigger"
        if norm["jsCode"].count(old) != 1:
            sys.exit("[R2d] Normalize Trigger noise anchor not found exactly once; refusing to patch")
        norm["jsCode"] = norm["jsCode"].replace(old,
            "// " + R2D_NOISE_MARK + ": an event that has already ended raises nothing.\n"
            "const trigEndMs = new Date((trig.end && (trig.end.dateTime || trig.end.date)) || 0).getTime();\n"
            "const trigPast = trigEndMs > 0 && trigEndMs < Date.now();\n"
            "const processTrigger = !trigPast && !isC2Buffer && !isAllDayTrigger")
    if R2D_NOISE_MARK not in comp["jsCode"]:
        old = "  if (id && trigId && id === trigId) continue;\n"
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts noise anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old, old +
            "  // " + R2D_NOISE_MARK + ": a mirror copy (same title, start and end) is the same meeting.\n"
            "  if (title.trim().toLowerCase() === String(trigTitle).trim().toLowerCase() && evStart === trigStart && evEnd === trigEnd) continue;\n")
    # 2026-12-25: Alex's own holds (agent-made blocks such as "Content: ..." and
    # work blocks) are not meetings: they never raise or count as a conflict.
    # Matched by the private property aosAgent (any value) or a title prefix from
    # the n8n variable R2d_Hold_Title_Prefixes (comma-separated; default below).
    hold_fn = (
        "function isHold(e) {\n"
        "  try { if ((((e || {}).extendedProperties || {}).private || {}).aosAgent) return true; } catch (x) {}\n"
        "  let pre = 'A:,Content:,W: Work Block,Work Block,ALEX TIME,Buffer:';\n"
        "  try { if ($vars.R2d_Hold_Title_Prefixes) pre = String($vars.R2d_Hold_Title_Prefixes); } catch (x) {}\n"
        "  const t = String((e || {}).summary || '').trim().toLowerCase();\n"
        "  return pre.split(',').map(p => p.trim().toLowerCase()).filter(Boolean).some(p => t.startsWith(p));\n"
        "}\n")
    if R2D_HOLD_MARK not in norm["jsCode"]:
        old = "const processTrigger = !trigPast"
        if norm["jsCode"].count(old) != 1:
            sys.exit("[R2d] Normalize Trigger hold anchor not found exactly once; refusing to patch")
        norm["jsCode"] = norm["jsCode"].replace(old,
            "// " + R2D_HOLD_MARK + "\n" + hold_fn + "const trigHold = isHold(trig);\n"
            "const processTrigger = !trigHold && !trigPast")
    if R2D_HOLD_MARK not in comp["jsCode"]:
        old = "const conflicts = [];\n"
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts hold anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old, "// " + R2D_HOLD_MARK + "\n" + hold_fn + old)
        old2 = "  if (id && trigId && id === trigId) continue;\n"
        comp["jsCode"] = comp["jsCode"].replace(old2, old2 + "  if (isHold(ev)) continue;\n", 1)
    # Keep the default prefix list current in an already-patched file.
    for code in (norm, comp):
        code["jsCode"] = code["jsCode"].replace(
            "let pre = 'Content:,W: Work Block,Work Block,ALEX TIME,Buffer:';",
            "let pre = 'A:,Content:,W: Work Block,Work Block,ALEX TIME,Buffer:';")
    with open(os.path.join(REPO, "n8n", "code-nodes", "c7-attendance.js"), encoding="utf-8") as fh:
        ATTEND_JS = fh.read()
    # 2026-12-28 (Alex): conferences have three ways of attending. Fixed events (1:1s,
    # meals, calls) hold the whole span; sessions (keynotes, panels) too; drop-ins
    # (parties, receptions, happy hours, meet & greets, booths) are come-and-go and
    # conflict only when less than R2d_Dropin_Min_Stay_Min (default 30) of them is
    # left free. Invites Alex has not accepted never block time. A restaurant
    # reservation for the same meal is the same event. Times print in the event's
    # own time zone (n8n Cloud runs in UTC). Keyword lists: n8n variables
    # R2d_Dropin_Keywords / R2d_Session_Keywords (comma-separated).
    unaccepted_fn = (
        "const ALEX_ADDR = ['alex@ahbadvisors.com', 'ahbrownstein@gmail.com', 'abrownstein@3cventures.com',\n"
        "  'alexander.brownstein@mastercard.com'];\n"
        "// Alex is invited but has not answered (every Alex address on the invite says needsAction).\n"
        "function isUnaccepted(e) {\n"
        "  const atts = Array.isArray((e || {}).attendees) ? e.attendees : [];\n"
        "  const me = atts.filter(a => a && (a.self === true || ALEX_ADDR.includes(String(a.email || '').toLowerCase())));\n"
        "  return me.length > 0 && me.every(a => a.responseStatus === 'needsAction');\n"
        "}\n")
    if R2D_ATTEND_MARK not in norm["jsCode"]:
        old = "const processTrigger = !trigHold"
        if norm["jsCode"].count(old) != 1:
            sys.exit("[R2d] Normalize Trigger attendance anchor not found exactly once; refusing to patch")
        norm["jsCode"] = norm["jsCode"].replace(old,
            "// " + R2D_ATTEND_MARK + ": an invite Alex has not accepted never blocks time.\n" + unaccepted_fn +
            "const trigUnaccepted = isUnaccepted(trig);\n"
            "const processTrigger = !trigUnaccepted && !trigHold")
        old = "skipReason: isAllDayTrigger ?"
        if norm["jsCode"].count(old) != 1:
            sys.exit("[R2d] Normalize Trigger skipReason anchor not found exactly once; refusing to patch")
        norm["jsCode"] = norm["jsCode"].replace(old, "skipReason: trigUnaccepted ? 'not accepted' : isAllDayTrigger ?")
    if R2D_ATTEND_MARK not in comp["jsCode"]:
        old_fmt = (
            "function fmt(dt) {\n"
            "  try {\n"
            "    return new Date(dt).toLocaleString('en-US', {\n"
            "      weekday: 'short', month: 'short', day: 'numeric',\n"
            "      hour: 'numeric', minute: '2-digit', hour12: true\n"
            "    });\n"
            "  } catch (e) { return String(dt || ''); }\n"
            "}\n"
            "const trigStartFmt = fmt(trigStart);\n")
        if comp["jsCode"].count(old_fmt) != 1:
            sys.exit("[R2d] Compute Conflicts fmt anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old_fmt,
            "// " + R2D_ATTEND_MARK + ": n8n Cloud runs in UTC, so name the zone: the event's own\n"
            "// (Google's start.timeZone), else the trigger's, else Eastern.\n"
            "const DISPLAY_TZ = 'America/New_York';\n"
            "function fmt(dt, tz) {\n"
            "  const opts = { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit',\n"
            "    hour12: true, timeZone: tz || DISPLAY_TZ, timeZoneName: 'short' };\n"
            "  try { return new Date(dt).toLocaleString('en-US', opts); }\n"
            "  catch (e) {\n"
            "    try { return new Date(dt).toLocaleString('en-US', Object.assign(opts, { timeZone: DISPLAY_TZ })); }\n"
            "    catch (e2) { return String(dt || ''); }\n"
            "  }\n"
            "}\n"
            "function tzOf(e) { return ((e || {}).start || {}).timeZone || ''; }\n"
            "const trigEv = $input.all().map(i => i.json || {}).find(e => e.id && e.id === ctx.trigId) || {};\n"
            "const trigTz = tzOf(trigEv);\n"
            "const trigStartFmt = fmt(trigStart, trigTz);\n")
        old = "const conflicts = [];\n"
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts list anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old, old + "const cands = [];\n")
        old = "  if (evDeclined) continue;\n"
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts declined anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old, old +
            "  // " + R2D_ATTEND_MARK + ": an invite Alex has not accepted never blocks time.\n"
            "  if (isUnaccepted(ev)) continue;\n")
        old = ("  conflicts.push({\n"
               "    title,\n"
               "    start: (ev.start && (ev.start.dateTime || ev.start.date)) || '',\n"
               "    end: (ev.end && (ev.end.dateTime || ev.end.date)) || '',\n"
               "    startFmt: fmt((ev.start && (ev.start.dateTime || ev.start.date)) || ''),\n"
               "    endFmt: fmt((ev.end && (ev.end.dateTime || ev.end.date)) || ''),\n")
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts push anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old,
            "  cands.push({\n"
            "    ev, evStart, evEnd,\n"
            "    title,\n"
            "    start: (ev.start && (ev.start.dateTime || ev.start.date)) || '',\n"
            "    end: (ev.end && (ev.end.dateTime || ev.end.date)) || '',\n"
            "    startFmt: fmt((ev.start && (ev.start.dateTime || ev.start.date)) || '', tzOf(ev) || trigTz),\n"
            "    endFmt: fmt((ev.end && (ev.end.dateTime || ev.end.date)) || '', tzOf(ev) || trigTz),\n")
        old = "// Stable machine key embedded in the task NAME"
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts key anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old, ATTEND_JS + "\n" + old)
        old = "const conflicts = [];\n"
        comp["jsCode"] = comp["jsCode"].replace(old,
            "// " + R2D_ATTEND_MARK + "\n" + unaccepted_fn + old, 1)
        old = "const slackLines = conflicts.map(c => `\\u2022 ${c.title} (${c.startFmt} - ${c.endFmt})`);"
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts slack-lines anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old,
            "const slackLines = conflicts.map(c => `\\u2022 ${c.title} (${c.startFmt} - ${c.endFmt})${c.note ? ' \\u2014 ' + c.note : ''}`);")
        old = "  return `- ${c.title} [${c.startFmt} - ${c.endFmt}]${who}`;"
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts task-lines anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old,
            "  return `- ${c.title} [${c.startFmt} - ${c.endFmt}]${who}${c.note ? ' (' + c.note + ')' : ''}`;")
    conns = wf["connections"]
    conns["Merge Write Branches"] = {"main": [[]]}
    conns["Create Conflict Task"] = {"main": [[{"node": "Notify Slack", "type": "main", "index": 0}]]}
    # 2026-12-26: conflicts post where the other calendar workflows post
    # (Calendar_Rules_Slack_Target, else #calendar), not #scheduling.
    by["Notify Slack"]["parameters"]["channelId"] = {
        "__rl": True, "mode": "id",
        "value": "={{ $vars.Calendar_Rules_Slack_Target || '%s' }}" % CALENDAR_SLACK}
    # 2026-12-28 Calendar Settings: hold prefixes, drop-in and session words and the
    # minimum stay come from the sheet. patch_settings() adds the sheet read.
    settings_js = read(os.path.join(REPO_SRC[0], "calendar-settings.js")).rstrip("\n") + "\n\n"
    if SETTINGS_MARK not in norm["jsCode"]:
        old = ("  let pre = 'A:,Content:,W: Work Block,Work Block,ALEX TIME,Buffer:';\n"
               "  try { if ($vars.R2d_Hold_Title_Prefixes) pre = String($vars.R2d_Hold_Title_Prefixes); } catch (x) {}\n"
               "  const t = String((e || {}).summary || '').trim().toLowerCase();\n"
               "  return pre.split(',').map(p => p.trim().toLowerCase()).filter(Boolean).some(p => t.startsWith(p));\n")
        if norm["jsCode"].count(old) != 1:
            sys.exit("[R2d] Normalize Trigger hold-prefix anchor not found exactly once; refusing to patch")
        norm["jsCode"] = "// " + SETTINGS_MARK + "\n" + settings_js + norm["jsCode"].replace(old,
            "  const pre = csList('hold_title_prefixes', 'R2d_Hold_Title_Prefixes', 'A:,Content:,W: Work Block,Work Block,ALEX TIME,Buffer:');\n"
            "  const t = String((e || {}).summary || '').trim().toLowerCase();\n"
            "  return pre.some(p => t.startsWith(p));\n")
    if SETTINGS_MARK not in comp["jsCode"]:
        old_block = OLD_ATTEND_BLOCK
        if comp["jsCode"].count(old_block) != 1:
            sys.exit("[R2d] Compute Conflicts attendance-settings anchor not found exactly once; refusing to patch")
        new_src = read(os.path.join(REPO_SRC[0], "c7-attendance.js"))
        new_block = new_src[new_src.index("// 2026-12-28: the word lists"):new_src.index("function kwEsc(s)")]
        comp["jsCode"] = comp["jsCode"].replace(old_block, new_block)
        old = "  (slackLines.length ? slackLines.join('\\n') : '\\u2022 (none)');\n"
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts slack-summary anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old,
            "  (slackLines.length ? slackLines.join('\\n') : '\\u2022 (none)') +\n"
            "  (csIgnoredNote() ? '\\n_' + csIgnoredNote() + '_' : '');\n")
        comp["jsCode"] = "// " + SETTINGS_MARK + "\n" + settings_js + comp["jsCode"]
    # 2026-12-29 (Alex): print every time where Alex will be. On a day inside an active
    # Conferences row with a time zone, that zone (CES: Las Vegas); every other day,
    # Eastern. The event's own zone misled: an invite made in Europe printed a Las
    # Vegas meeting as "11:45 PM GMT+1". Add-conferences wiring: add_c7_conferences().
    if R2D_TZ_MARK not in comp["jsCode"]:
        old = "const trigStartFmt = fmt(trigStart, trigTz);\n"
        if comp["jsCode"].count(old) != 1:
            sys.exit("[R2d] Compute Conflicts display-zone anchor not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old,
            "// " + R2D_TZ_MARK + ": times print where Alex is. A day inside an active Conferences\n"
            "// row with a time zone prints in that zone; every other day prints Eastern.\n"
            "const C7_CONFS = (function () {\n"
            "  let rows = [];\n"
            "  try { rows = $('Get Conferences').all().map(i => i.json || {}); } catch (e) { rows = []; }\n"
            "  const on = v => v === true || v === 1 || ['true', 'yes', 'y', '1'].includes(String(v == null ? '' : v).trim().toLowerCase());\n"
            "  const isDay = s => /^\\d{4}-\\d{2}-\\d{2}$/.test(s);\n"
            "  const okTz = z => { try { new Intl.DateTimeFormat('en-CA', { timeZone: z }); return true; } catch (e) { return false; } };\n"
            "  return rows.filter(r => r && !r.error && on(r.active))\n"
            "    .map(r => ({ start: String(r.start_date || '').trim().slice(0, 10), end: String(r.end_date || '').trim().slice(0, 10),\n"
            "                 tz: String(r.timezone || '').trim() }))\n"
            "    .filter(c => c.tz && okTz(c.tz) && isDay(c.start) && isDay(c.end) && c.end >= c.start);\n"
            "})();\n"
            "function displayTz(dt) {\n"
            "  try {\n"
            "    const d = new Date(dt);\n"
            "    if (!(d.getTime() > 0)) return DISPLAY_TZ;\n"
            "    const dayIn = z => new Intl.DateTimeFormat('en-CA', { timeZone: z, year: 'numeric', month: '2-digit', day: '2-digit' }).format(d);\n"
            "    const c = C7_CONFS.find(c => { const k = dayIn(c.tz); return k >= c.start && k <= c.end; });\n"
            "    return c ? c.tz : DISPLAY_TZ;\n"
            "  } catch (e) { return DISPLAY_TZ; }\n"
            "}\n"
            "const trigStartFmt = fmt(trigStart, displayTz(trigStart));\n")
        for side in ("start", "end"):
            val = "(ev.%s && (ev.%s.dateTime || ev.%s.date)) || ''" % (side, side, side)
            old = "    %sFmt: fmt(%s, tzOf(ev) || trigTz),\n" % (side, val)
            if comp["jsCode"].count(old) != 1:
                sys.exit("[R2d] Compute Conflicts %s display-zone anchor not found exactly once; refusing to patch" % side)
            comp["jsCode"] = comp["jsCode"].replace(old, "    %sFmt: fmt(%s, displayTz(%s)),\n" % (side, val, val))
        comp["jsCode"] = comp["jsCode"].replace(
            "// " + R2D_ATTEND_MARK + ": n8n Cloud runs in UTC, so name the zone: the event's own\n"
            "// (Google's start.timeZone), else the trigger's, else Eastern.\n",
            "// " + R2D_ATTEND_MARK + ": n8n Cloud runs in UTC, so every time names its zone\n"
            "// (see " + R2D_TZ_MARK + " below for which zone).\n")
    # 2026-12-29 (Alex): on a day Alex works from another zone (Away tab, kind
    # working) and no conference, times print in that zone. A conference day wins.
    if R2D_AWAY_MARK not in comp["jsCode"]:
        old = "function displayTz(dt) {\n"
        ret = "    return c ? c.tz : DISPLAY_TZ;\n"
        if comp["jsCode"].count(old) != 1 or comp["jsCode"].count(ret) != 1:
            sys.exit("[R2d] Compute Conflicts away-zone anchors not found exactly once; refusing to patch")
        comp["jsCode"] = comp["jsCode"].replace(old,
            "// " + R2D_AWAY_MARK + ": a working-away day (Away tab) prints in Alex's away zone.\n"
            "const C7_AWAY = (function () {\n"
            "  let rows = [];\n"
            "  try { rows = $('Get Away').all().map(i => i.json || {}); } catch (e) { rows = []; }\n"
            "  const on = v => v === true || v === 1 || ['true', 'yes', 'y', '1'].includes(String(v == null ? '' : v).trim().toLowerCase());\n"
            "  const isDay = s => /^\\d{4}-\\d{2}-\\d{2}$/.test(s);\n"
            "  const okTz = z => { try { new Intl.DateTimeFormat('en-CA', { timeZone: z }); return true; } catch (e) { return false; } };\n"
            "  return rows.filter(r => r && !r.error && on(r.active) && String(r.kind || '').trim().toLowerCase() === 'working')\n"
            "    .map(r => ({ start: String(r.start_date || '').trim().slice(0, 10), end: String(r.end_date || '').trim().slice(0, 10),\n"
            "                 tz: String(r.timezone || '').trim() }))\n"
            "    .filter(a => a.tz && okTz(a.tz) && isDay(a.start) && isDay(a.end) && a.end >= a.start);\n"
            "})();\n" + old)
        comp["jsCode"] = comp["jsCode"].replace(ret,
            "    if (c) return c.tz;\n"
            "    const etDay = dayIn('America/New_York');\n"
            "    const a = C7_AWAY.find(a => etDay >= a.start && etDay <= a.end);\n"
            "    return a ? a.tz : DISPLAY_TZ;\n")
    # 2026-12-29: the short ClickUp link (/t/<id>) doesn't open for Alex; use the workspace form.
    sl = by["Notify Slack"]["parameters"]
    sl["text"] = sl["text"].replace("https://app.clickup.com/t/{{", "https://app.clickup.com/%s/t/{{" % CLICKUP_WORKSPACE)
    # 2026-12-30: fewer false conflicts. Reclaim's "Travel" blocks and all-day events
    # never count; "P: ALEX TIME" is a hold like "ALEX TIME"; both nodes read the hold
    # words from the sheet; a meeting only touched by C2's bulk run is not re-checked.
    if R2D_QUIET_MARK not in norm["jsCode"]:
        old_t = "  return pre.some(p => t.startsWith(p));\n"
        new_t = ("  const bare = t.replace(/^[a-z]:\\s*/, '');\n"
                 "  return pre.some(p => t.startsWith(p) || bare.startsWith(p));\n")
        travel = ("// " + R2D_QUIET_MARK + "\n"
                  "function isReclaimBlock(e) {\n"
                  "  const t = String((e || {}).summary || '').toLowerCase();\n"
                  "  return t.includes('decompress') || t.replace(/[^a-z ]/g, ' ').trim() === 'travel';\n"
                  "}\n")
        old_g = "const processTrigger = !trigUnaccepted && !trigHold"
        old_c = ("  let pre = 'A:,Content:,W: Work Block,Work Block,ALEX TIME,Buffer:';\n"
                 "  try { if ($vars.R2d_Hold_Title_Prefixes) pre = String($vars.R2d_Hold_Title_Prefixes); } catch (x) {}\n"
                 "  const t = String((e || {}).summary || '').trim().toLowerCase();\n"
                 "  return pre.split(',').map(p => p.trim().toLowerCase()).filter(Boolean).some(p => t.startsWith(p));\n")
        old_d = "  if (title.toLowerCase().includes('decompress')) continue;\n"
        for name, js, anchors in (("Normalize Trigger", norm["jsCode"], (old_t, old_g)),
                                  ("Compute Conflicts", comp["jsCode"], (old_c, old_d, "const conflicts = [];\n"))):
            for a in anchors:
                if js.count(a) != 1:
                    sys.exit("[R2d] %s noise anchor not found exactly once; refusing to patch: %r" % (name, a[:60]))
        norm["jsCode"] = norm["jsCode"].replace(old_t, new_t).replace(old_g,
            travel +
            "// C2's \"Check upcoming meetings\" run stamps the meetings it touches (aosBufferBulk): an\n"
            "// update within 10 minutes of that is C2's own, not a change to the meeting.\n"
            "const bulkAt = Date.parse((((trig.extendedProperties || {}).private) || {}).aosBufferBulk || '');\n"
            "const updatedAt = Date.parse(trig.updated || '');\n"
            "const bulkTouched = isFinite(bulkAt) && isFinite(updatedAt) && updatedAt >= bulkAt && updatedAt - bulkAt < 10 * 60000;\n"
            "const processTrigger = !isReclaimBlock(trig) && !bulkTouched && !trigUnaccepted && !trigHold")
        comp["jsCode"] = comp["jsCode"].replace(old_c,
            "  const pre = csList('hold_title_prefixes', 'R2d_Hold_Title_Prefixes', 'A:,Content:,W: Work Block,Work Block,ALEX TIME,Buffer:');\n"
            "  const t = String((e || {}).summary || '').trim().toLowerCase();\n" + new_t).replace(old_d,
            "  if (isReclaimBlock(ev)) continue;\n"
            "  // An all-day event (a hotel, a trip, \"Content Review Day\") never blocks a meeting.\n"
            "  if (ev.start && ev.start.date && !ev.start.dateTime) continue;\n").replace(
            "const conflicts = [];\n", travel + "const conflicts = [];\n")
    return wf


def add_c7_conferences(wf):
    """C7 reads the Conferences table after the sheet read, for the display zone
    (2026-12-29). Optional like everywhere else: a failed read means Eastern."""
    wf = copy.deepcopy(wf)
    by = {n["name"]: n for n in wf["nodes"]}
    if "Get Conferences" not in by:
        x, y = by["Restore Trigger Items"]["position"] if "Restore Trigger Items" in by else by[SETTINGS_NODE]["position"]
        wf["nodes"].append(conferences_table("Get Conferences", [x, y + 180]))
    first = ((wf["connections"].get(SETTINGS_NODE, {}).get("main") or [[]])[0] or [{}])[0].get("node")
    if first != "Get Conferences":
        splice_after(wf, SETTINGS_NODE, ["Get Conferences"])
    return wf


C7_LOOP = "Each New Event"
C7_LOOP_ENDS = ("Skip Trigger Event", "No Conflicts", "Notify Slack", "Merge Write Branches")
C7_TRIG_OLD = "try { trig = $input.item.json || {}; } catch (e) { trig = {}; }"
C7_TRIG_NEW = ("// 2026-12-29: one event per pass of Each New Event; read the item handed in. The\n"
               "// old $input.item read failed in this mode and fell back to the first trigger item,\n"
               "// so a batch (two events in one minute) only ever checked the first.\n"
               "try { trig = $input.first().json || {}; } catch (e) { trig = {}; }")


def add_c7_loop(wf):
    """2026-12-29: C7 checks every event in a trigger batch. The Google Calendar
    trigger hands over every event created (or changed) in the last minute; the
    path after it was written for one. Each New Event (Loop Over Items, batch 1)
    feeds them through one at a time, and every branch end returns to it."""
    wf = copy.deepcopy(wf)
    by = {n["name"]: n for n in wf["nodes"]}
    nt = by["Normalize Trigger"]["parameters"]
    if C7_TRIG_NEW not in nt["jsCode"]:
        if nt["jsCode"].count(C7_TRIG_OLD) != 1:
            sys.exit("[C7] Normalize Trigger input anchor not found exactly once; refusing to patch")
        nt["jsCode"] = nt["jsCode"].replace(C7_TRIG_OLD, C7_TRIG_NEW)
    if C7_LOOP not in by:
        x, y = by["Normalize Trigger"]["position"]
        wf["nodes"].append(node(C7_LOOP, "n8n-nodes-base.splitInBatches", 3, [x - 40, y - 200],
                                {"batchSize": 1, "options": {}}, seed="c7loop"))
        wf["nodes"].append(node("All Events Checked", "n8n-nodes-base.noOp", 1, [x + 200, y - 360], {}, seed="c7done"))
    conns = wf["connections"]
    feeder = [s for s, c in conns.items() if any(x.get("node") == "Normalize Trigger" for o in c.get("main", []) for x in o)]
    for s in feeder:
        if s == C7_LOOP:
            continue
        for o in conns[s]["main"]:
            for x in o:
                if x.get("node") == "Normalize Trigger":
                    x["node"] = C7_LOOP
    # splitInBatches v3: output 0 = done, output 1 = loop.
    conns[C7_LOOP] = {"main": [[{"node": "All Events Checked", "type": "main", "index": 0}],
                               [{"node": "Normalize Trigger", "type": "main", "index": 0}]]}
    for end in C7_LOOP_ENDS:
        conns[end] = {"main": [[{"node": C7_LOOP, "type": "main", "index": 0}]]}
    return wf


def settings_node(pos, seed):
    """Reads the Calendar Settings n8n table once per run (2026-12-28, Alex: the
    workflows read only n8n tables; [C8] Calendar Sheet Mirror copies the sheet's
    Settings tab into it). A failed read, or no table yet, continues with no rows,
    and every setting then keeps its default."""
    n = rules_table(SETTINGS_NODE, pos)
    n["parameters"]["dataTableId"]["value"] = SETTINGS_TABLE
    n["onError"] = "continueRegularOutput"
    n["id"] = nid(SETTINGS_NODE + "|" + seed)
    return n


def splice_after(wf, src, new_names):
    """Put new_names (a chain) between src and whatever src fed."""
    conns = wf["connections"]
    old = conns.get(src, {"main": [[]]})
    conns[src] = {"main": [[{"node": new_names[0], "type": "main", "index": 0}]]}
    for a, b in zip(new_names, new_names[1:]):
        conns[a] = {"main": [[{"node": b, "type": "main", "index": 0}]]}
    conns[new_names[-1]] = old


def patch_settings(wf, after, fresh=None, extra_slack=(), restore_from=None):
    """Calendar Settings: add the sheet read after `after`, point every calendar
    Slack node at the sheet's channel (default #calendar), and, when `fresh` (a
    rebuilt workflow) is given, take its Code nodes, which carry the settings
    reader. Idempotent; the rest of the live export is kept as it is."""
    wf = copy.deepcopy(wf)
    by = {n["name"]: n for n in wf["nodes"]}
    if fresh is not None:
        fb = {n["name"]: n for n in fresh["nodes"]}
        for name, n in by.items():
            if n["type"] == "n8n-nodes-base.code" and name in fb:
                n["parameters"]["jsCode"] = fb[name]["parameters"]["jsCode"]
    chain = [SETTINGS_NODE] + (["Restore Trigger Items"] if restore_from else [])
    x, y = by[after]["position"]
    if SETTINGS_NODE in by and by[SETTINGS_NODE]["type"] != "n8n-nodes-base.dataTable":
        pos = by[SETTINGS_NODE]["position"]
        wf["nodes"] = [n for n in wf["nodes"] if n["name"] != SETTINGS_NODE]
        wf["nodes"].append(settings_node(pos, wf.get("name", "")))
        by = {n["name"]: n for n in wf["nodes"]}
    if SETTINGS_NODE not in by:
        wf["nodes"].append(settings_node([x + 60, y + 180], wf.get("name", "")))
    if restore_from and "Restore Trigger Items" in by:
        wf["nodes"] = [n for n in wf["nodes"] if n["name"] != "Restore Trigger Items"]
        by = {n["name"]: n for n in wf["nodes"]}
    if restore_from and "Restore Trigger Items" not in by:
        # The sheet read replaces the items; hand the trigger items on unchanged.
        wf["nodes"].append(node("Restore Trigger Items", "n8n-nodes-base.code", 2, [x + 200, y + 180], {
            "jsCode": "// Calendar Settings 2026-12-28: pass the trigger items on unchanged after the sheet read.\n"
                      "return $('%s').all().map(it => ({ json: it.json, pairedItem: { item: 0 } }));\n" % restore_from}, seed="restore"))
    first = ((wf["connections"].get(after, {}).get("main") or [[]])[0] or [{}])[0].get("node")
    if first != SETTINGS_NODE:
        splice_after(wf, after, chain)
    for n in wf["nodes"]:
        if n["type"] == "n8n-nodes-base.slack" and (
                "Calendar_Rules_Slack_Target" in json.dumps(n["parameters"].get("channelId", "")) or n["name"] in extra_slack
                or SETTINGS_NODE in json.dumps(n["parameters"].get("channelId", ""))):
            n["parameters"]["channelId"] = {"__rl": True, "mode": "id", "value": SLACK_CHANNEL_EXPR}
    return wf


MISSIVE_ORG = "c7be17b4-c416-4d3a-b20d-62a89a261016"
MISSIVE_TEAM = "62883701-3030-4bdf-8968-d4565073d1e4"   # AHB Whole Team
MENTION = "<@" + KENDRA_SLACK + "> "


def patch_missive_label(wf, post, remover, label_id):
    """2026-12-30: C5 and C6 stopped with a 404 when an email needed no reply: Missive has
    no POST /v1/conversations/:id/labels or /team. A post can remove a shared label and
    move the conversation to a team inbox itself (Missive docs, "Managing conversations
    with posts"), so the comment that was already posted does both, in one request."""
    wf = copy.deepcopy(wf)
    by = {n["name"]: n for n in wf["nodes"]}
    body = by[post]["parameters"]["jsonBody"]
    if "remove_shared_labels" not in body:
        anchor = "    \"notification\": {"
        if body.count(anchor) != 1:
            sys.exit("%s: notification anchor not found exactly once; refusing to patch" % post)
        by[post]["parameters"]["jsonBody"] = body.replace(anchor,
            "    \"organization\": \"%s\",\n    \"team\": \"%s\",\n    \"add_to_team_inbox\": true,\n"
            "    \"remove_shared_labels\": [\"%s\"],\n" % (MISSIVE_ORG, MISSIVE_TEAM, label_id) + anchor)
    gone = (remover, "Move To Team Inbox")
    wf["nodes"] = [n for n in wf["nodes"] if n["name"] not in gone]
    for g in gone:
        wf["connections"].pop(g, None)
    wf["connections"].pop(post, None)
    return wf


def patch_c5(wf):
    wf = patch_missive_label(wf, "Post Not-An-Invite Comment", "Remove Confirm-Attendance Label",
                             "0e8d8577-ffa9-4972-849a-e55dc5c7da7b")
    by = {n["name"]: n for n in wf["nodes"]}
    # The "_Checked" note is written as a post, so it is looked for among posts (C6 had
    # the same mistake until 2026-12-28). /comments never held it.
    chk = by["Check Avails Marker"]["parameters"]
    chk["url"] = "=https://public.missiveapp.com/v1/conversations/{{ $json.conversationId }}/posts?limit=10"
    by["Avails Already Checked?"]["parameters"]["conditions"]["conditions"][0]["leftValue"] = (
        "={{ ([].concat($json.posts || [], $json.comments || []).some(p => "
        "String(p.markdown || p.text || p.body || '').includes('_Checked '))) ? 'dup' : 'new' }}")
    return wf


FULL_IDS = "={{ ($json.messages || []).map(m => m.id).join(',') }}"


UNSURE = {"Classify with AI": "Tell Kendra AI Was Unsure", "Extract with AI": "Tell Kendra Details Unclear"}


def patch_full_emails(wf, src, alerts, channel):
    """2026-12-31: C5 and C6 judged a ~140-character preview (Missive's list call has no body),
    and C6 stopped on a client email the AI said was cut off. They now fetch the full emails.
    When the AI gives no usable answer twice, Kendra is told in #calendar."""
    wf = copy.deepcopy(wf)
    by = {n["name"]: n for n in wf["nodes"]}
    lst, flat = by["Missive Get Conversation Messages"], by["Flatten Messages"]
    C = wf["connections"]
    if "Get Full Emails" not in by:
        x, y = lst["position"]
        for n in wf["nodes"]:
            if n["position"][0] > x:
                n["position"] = [n["position"][0] + 448, n["position"][1]]
        get = copy.deepcopy(lst)
        get.update(id=nid("Get Full Emails|" + wf["name"]), name="Get Full Emails", position=[x + 224, y],
                   retryOnFail=True, maxTries=3, waitBetweenTries=2000)
        wf["nodes"].append(get)
        wf["nodes"].append(node("Read Full Emails", "n8n-nodes-base.code", 2, [x + 448, y], {"jsCode": ""}, seed=wf["name"]))
        for ai, tell in UNSURE.items():
            ax, ay = by[ai]["position"]
            wf["nodes"].append(node(tell, "n8n-nodes-base.slack", 2.3, [ax + 352, ay + 416], {}, seed=wf["name"],
                                    credentials=SLACK_CRED, webhookId=nid(wf["name"] + "|" + tell)))
        by = {n["name"]: n for n in wf["nodes"]}
    by["Get Full Emails"]["parameters"]["url"] = "=https://public.missiveapp.com/v1/messages/" + FULL_IDS[1:]
    with open(os.path.join(src, "missive-full-emails.js"), encoding="utf-8") as fh:
        by["Read Full Emails"]["parameters"]["jsCode"] = fh.read()
    for tell, alert in zip(UNSURE.values(), alerts):
        by[tell]["parameters"] = {
            "select": "channel", "channelId": {"__rl": True, "mode": "id", "value": channel},
            "text": "=" + MENTION + alert + " {{ $('Flatten Messages').first().json.conversationWebUrl }}",
            "otherOptions": {"includeLinkToWorkflow": False, "mrkdwn": True}}
    one = lambda n: {"node": n, "type": "main", "index": 0}
    C["Missive Get Conversation Messages"] = {"main": [[one("Get Full Emails")]]}
    C["Get Full Emails"] = {"main": [[one("Read Full Emails")]]}
    C["Read Full Emails"] = {"main": [[one("Flatten Messages")]]}
    for ai, tell in UNSURE.items():
        by[ai].update(retryOnFail=True, maxTries=2, onError="continueErrorOutput")
        C[ai]["main"] = [C[ai]["main"][0], [one(tell)]]
    # Missive lists newest first, so the last item was the oldest sender in the thread.
    for a in flat["parameters"]["assignments"]["assignments"]:
        if a["name"] == "senderEmail":
            a["value"] = a["value"].replace(".slice(-1)[0]", "[0]")
            if "kendra@ahbadvisors.com" not in a["value"]:
                a["value"] = a["value"].replace("['alex@ahbadvisors.com',", "['alex@ahbadvisors.com','kendra@ahbadvisors.com',")
    return wf


def mention(wf, names):
    """Kendra is @-mentioned in posts that need a person (2026-12-30)."""
    for n in wf["nodes"]:
        if n["name"] in names:
            t = n["parameters"]["text"]
            if MENTION not in t:
                assert t.startswith("={{ ") and t.endswith(" }}"), n["name"]
                n["parameters"]["text"] = "={{ '" + MENTION + "' + (" + t[4:-3] + ") }}"
    return wf


UPCOMING_FORM = "Check Upcoming Meetings"
UPCOMING_PATH = "90dc137f-ae2a-4b9d-9c6d-2571b1e46dcd"  # the live address since the 2026-12-31 import
# Must differ from the path, or n8n changes the form's address on every import.
UPCOMING_WEBHOOK_ID = "3a7d5c20-94be-4f16-8c1d-2b6e0f9a4c02"


def add_c2_upcoming(wf):
    """2026-12-30: a form that runs C2 over every meeting of the next days. In dry run it
    posts the list to approve before going live; live, it adds the buffers that existing
    meetings lack (without it only meetings that change get one)."""
    wf = copy.deepcopy(wf)
    by = {n["name"]: n for n in wf["nodes"]}
    x, y = by["Event Created"]["position"]
    if UPCOMING_FORM not in by:
        wf["nodes"].append(node(UPCOMING_FORM, "n8n-nodes-base.formTrigger", 2.2, [x - 220, y - 200], {
            "formTitle": "Check upcoming meetings for buffers",
            "formDescription": "Runs the buffer check over every meeting in the next days. In dry run it posts the "
                               "list in #calendar and changes nothing. Live, it adds the missing buffers.",
            "formFields": {"values": [{"fieldLabel": "Days ahead", "fieldType": "number", "placeholder": "14"}]},
            "options": {"appendAttribution": False, "buttonLabel": "Check",
                        "respondWithOptions": {"values": {
                            "formSubmittedText": "Checking. The result posts in #calendar in a minute or two."}},
                        "path": UPCOMING_PATH}}, webhookId=UPCOMING_WEBHOOK_ID))
        wf["nodes"].append(cal_get_all("Get Upcoming Events", [x, y - 200], "={{ $now.toISO() }}",
            "={{ $now.plus({ days: Math.min(31, Math.max(1, Number($json['Days ahead']) || 14)) }).toISO() }}"))
        wf["connections"][UPCOMING_FORM] = {"main": [[{"node": "Get Upcoming Events", "type": "main", "index": 0}]]}
        wf["connections"]["Get Upcoming Events"] = {"main": [[{"node": "Normalize Trigger", "type": "main", "index": 0}]]}
        by = {n["name"]: n for n in wf["nodes"]}
    by[UPCOMING_FORM]["parameters"]["options"]["path"] = UPCOMING_PATH
    by[UPCOMING_FORM]["webhookId"] = UPCOMING_WEBHOOK_ID
    # Many meetings at once. Reads: ten a second. Writes: one at a time, because Google answers
    # "Rate Limit Exceeded" when two writes reach the same meeting together, as its before and
    # after buffers do (runs 100687 and 100719, 2026-12-31).
    for name, size in (("Find Existing Buffers", 10), ("Get Meeting", 10), ("Create Buffer", 1), ("Mark Buffer Made", 1),
                       ("Tag Meeting", 1), ("Move Buffer", 1), ("Stamp After Move", 1), ("Stamp After Delete", 1),
                       ("Unmark Buffer Made", 1), ("Nudge Neighbour", 1)):
        by[name]["parameters"].setdefault("options", {})["batching"] = {"batch": {"batchSize": size, "batchInterval": 1000 if size > 1 else 300}}
    by["Mark Buffer Made"]["parameters"]["jsonBody"] = (
        "={{ JSON.stringify({ extendedProperties: { private: Object.assign("
        "Object.fromEntries([['aosBufferMade_' + $json.extendedProperties.private.aosBufferSide, $json.id]]), "
        "$json.extendedProperties.private.aosBufferBulk ? { aosBufferBulk: $json.extendedProperties.private.aosBufferBulk } : {}) } }) }}")
    about = by["About C2"]["parameters"]
    about["content"] = about["content"].replace("its \"Buffer: <meeting>\" events before and after.",
        "the buffers before and after: 🚌 Travel to or from the meeting with its address (🎪 during a conference), ✈️ Airport, 🛬 Landing, 📝 Prep or 😎 Decompress.")
    about["content"] = about["content"].replace("the buffers before and after: 🚌 Travel, ✈️ Airport, 🛬 Landing, 📝 Prep or 😎 Decompress (the meeting is named in the description).",
        "the buffers before and after: 🚌 Travel to or from the meeting with its address (🎪 during a conference), ✈️ Airport, 🛬 Landing, 📝 Prep or 😎 Decompress.")
    if "Check upcoming meetings" not in about["content"]:
        about["content"] = about["content"].replace("Kill switch:",
            "**Check upcoming meetings** (the form): runs the check over every meeting in the next 14 days, or the "
            "number you type. In dry run it posts the full list to #calendar for approval. Live, it adds the buffers "
            "that existing meetings lack. Use it once after going live.\n\nKill switch:")
        about["height"] = max(520, about.get("height", 0))
    return mention(wf, ["DM Kendra (C2 Notice)"] + [fail_dm(w) for w in WRITERS])


def dump(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--src", default=REPO, help="root holding n8n/code-nodes/ (default: this repo)")
    ap.add_argument("--base", default=REPO, help="root holding the R2c and [8] JSON to patch")
    ap.add_argument("--out", default=REPO, help="root to write n8n-workflows/ into")
    ap.add_argument("--fresh", action="store_true", help="build C1-C3 from scratch instead of patching the live export")
    a = ap.parse_args()
    src = os.path.join(a.src, "n8n", "code-nodes")
    wfdir = os.path.join(a.out, "n8n-workflows")
    # C2 (and the R2d patch it needs) is built only when its Code-node files are
    # present, so C2 can ship as its own PR (build folder SPLIT-C2.md).
    REPO_SRC[0] = src
    has_c2 = os.path.exists(os.path.join(src, "c2-plan-buffers.js"))
    has_c3 = os.path.exists(os.path.join(src, "c3-plan-type-sync.js"))

    def live(fname):
        return json.loads(read(os.path.join(a.base, "n8n-workflows", fname)))

    # 2026-12-28: C1-C3 are patched from the live export (S1's backup), as C6 and C7
    # always were. The builders still generate their Code nodes, which are copied in;
    # the rest of what runs in n8n (settings, fallbacks, ids) is kept. --fresh builds
    # them from scratch instead (a new n8n instance).
    fresh_mode = a.fresh
    c1 = build_c1(src)
    c1 = c1 if fresh_mode else patch_settings(live("c1-calendar-rule-check.json"), "Get Calendar Rules", fresh=c1)
    c1 = add_away(c1, SETTINGS_NODE if any(n["name"] == SETTINGS_NODE for n in c1["nodes"]) else "Get Calendar Rules")
    c1 = add_away(c1, "Get Calendar Rules (Brief)", "Get Away (Brief)")
    dump(c1, os.path.join(wfdir, "c1-calendar-rule-check.json"))
    if has_c3:
        c3 = build_c3(src)
        c3 = c3 if fresh_mode else patch_settings(live("c3-meeting-type-sync.json"), "Get Calendar Rules", fresh=c3)
        dump(mention(c3, ("DM Kendra (C3)", "DM Kendra (Set Meeting Type Failed)")),
             os.path.join(wfdir, "c3-meeting-type-sync.json"))
    if has_c2:
        c2 = build_c2(src)
        c2 = c2 if fresh_mode else patch_settings(live("c2-calendar-buffers.json"), "Get Conferences", fresh=c2)
        c2 = add_c2_upcoming(c2)
        c2 = add_away(c2, SETTINGS_NODE if any(n["name"] == SETTINGS_NODE for n in c2["nodes"]) else "Get Conferences")
        dump(c2, os.path.join(wfdir, "c2-calendar-buffers.json"))
    dump(patch_full_emails(patch_c5(live("c5-check-availability-for-invitations.json")), src,
                           ("[C5] The AI could not tell if this email is an invitation, so Alex's calendar was not checked. Please read it:",
                            "[C5] The AI could not read the date and time of this invitation, so Alex's calendar was not checked. Please check it:"),
                           CALENDAR_SLACK),
         os.path.join(wfdir, "c5-check-availability-for-invitations.json"))
    r2c = patch_r2c(live("c6-scheduling-draft-assistant.json"), src)
    r2c = patch_missive_label(r2c, "Post Not-Scheduling Comment", "Remove Scheduling Label",
                              "dcb38c89-f619-41c8-962c-07fec6852644")
    r2c = patch_full_emails(r2c, src, ("[C6] The AI could not tell if this email needs times from Alex, so no reply was drafted. Please read it:",
                                       "[C6] This email asks for times, but the AI could not work out the dates, so no reply was drafted. Please answer it:"),
                            SLACK_CHANNEL_EXPR)
    dump(add_away(patch_settings(r2c, "Get Conferences", extra_slack=("Slack Ping Kendra",)), SETTINGS_NODE),
         os.path.join(wfdir, "c6-scheduling-draft-assistant.json"))
    dump(patch_brief(live("d1-daily-brief.json")), os.path.join(wfdir, "d1-daily-brief.json"))
    if has_c2:
        r2d = patch_r2d(live("c7-detect-conflicting-events.json"))
        dump(add_c7_loop(add_away(add_c7_conferences(patch_settings(r2d, "Merge Triggers", restore_from="Merge Triggers")), "Get Conferences")),
             os.path.join(wfdir, "c7-detect-conflicting-events.json"))
    print("wrote %d workflows to" % ((6 if has_c2 else 4) + (1 if has_c3 else 0)), wfdir)


if __name__ == "__main__":
    main()
