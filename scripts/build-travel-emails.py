#!/usr/bin/env python3
"""Build [C9] Travel Emails -> Calendar (2026-12-29).

A Missive rule ("040 [HOOK] Travel bookings -> n8n C9") sends C9 each booking email as it
arrives. Once a day C9 also searches Missive for anything the rule missed. It reads each
confirmation by code, or with an AI extractor when no parser fits, checks the result, and puts each flight on Alex's AHB calendar in Google's own format
("Flight to Paris (DL 8741)", location "Kennedy Intl JFK"), so [C2] reads it as a
flight. It proposes one Away-tab row per trip (active unticked) and tells Kendra in
#calendar. It never edits or deletes an event; changes and cancellations are reported.

Run from the repo root. Optional argument: write to another path (the tests do).
Logic: n8n/code-nodes/c9-*.js (c9-travel-lib.js is prepended to every Code node).
"""
import importlib.util
import json
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
_spec = importlib.util.spec_from_file_location("bcw", os.path.join(HERE, "build-calendar-workflows.py"))
BCW = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BCW)

OUT = os.path.join(REPO, "n8n-workflows", "c9-travel-emails-to-calendar.json")
SRC = os.path.join(REPO, "n8n", "code-nodes")
MISSIVE_CRED = {"httpBearerAuth": {"id": "naMGpImlvunQE8Zi", "name": "Missive"}}
OPENAI_CRED = {"openAiApi": {"id": "FPFFI1NvOtGMoh30", "name": "OpenAi account 3"}}
S8 = "R13PnWNc00iTwmk7"
WEBHOOK_PATH = "c9b7e2d4-5a16-4f83-8d0c-travelemails01"  # the Missive rule posts here
CAL_ID = "alex%40ahbadvisors.com"
SHEET_ID = BCW.SETTINGS_SHEET_ID
EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "email_kind": {"type": "string", "enum": ["booking", "change", "cancellation", "other"],
                       "description": "booking: a new or confirmed itinerary; change: a new time, date, flight number or airport for flights already booked, a delay, or a warning they may be affected; cancellation: flights cancelled; other: anything else (marketing, statements, check-in reminders, seat, gate, meal or upgrade notices)"},
        "flights": {"type": "array", "items": {"type": "object", "properties": {
            "airline": {"type": "string"},
            "flight_number": {"type": "string", "description": "Marketing carrier code and number, e.g. DL 8741"},
            "operated_by": {"type": "string"},
            "dep_iata": {"type": "string", "description": "3-letter departure airport code"},
            "arr_iata": {"type": "string", "description": "3-letter arrival airport code"},
            "dep_local": {"type": "string", "description": "Departure date and time on the departure airport's clock, YYYY-MM-DDTHH:MM"},
            "arr_local": {"type": "string", "description": "Arrival date and time on the arrival airport's clock, YYYY-MM-DDTHH:MM (the next day for red-eyes)"},
            "dep_tz": {"type": "string", "description": "IANA zone of the departure airport"},
            "arr_tz": {"type": "string", "description": "IANA zone of the arrival airport"},
            "dep_terminal": {"type": "string"}, "arr_terminal": {"type": "string"},
            "confirmation": {"type": "string", "description": "Airline confirmation or record locator"}}}},
        "stays": {"type": "array", "items": {"type": "object", "properties": {
            "hotel": {"type": "string", "description": "Hotel, house or rental name"},
            "check_in": {"type": "string", "description": "YYYY-MM-DD"}, "check_out": {"type": "string", "description": "YYYY-MM-DD"},
            "city": {"type": "string"}, "country": {"type": "string"}, "address": {"type": "string"},
            "confirmation": {"type": "string"}}}},
    },
    "required": ["email_kind", "flights"],
}
EXTRACT_PROMPT = (
    "=Read this travel email (only emails the code parsers could not read reach you) and return its flights.\n"
    "- email_kind: booking (a new or confirmed itinerary or e-ticket), change (a new time, date, flight number or airport for flights already booked, "
    "a delay, or a travel advisory saying they may be affected), "
    "cancellation (flights cancelled), or other (marketing, card statements, check-in reminders, seat, gate, meal or upgrade notices, receipts without flights).\n"
    "- For a change, give the new times, not the old ones. When two times are printed for one departure or arrival, the first is the old one and the second is the new one.\n"
    "- flights: every flight leg in this email, in order, one entry per leg (a connection is two legs). Use the times "
    "exactly as printed, which are local to each airport. A red-eye arrives on the next day: give that date.\n"
    "- Use the marketing flight number (e.g. DL 8741) even when another airline operates it; put the operator in operated_by.\n"
    "- stays: every hotel, house or rental stay in this email (check-in and check-out dates, city, country, address, "
    "confirmation). A receipt or refund is not a new stay: give its email_kind as other, or cancellation if it records one.\n"
    "- Never invent a flight, time or airport. If a field is not in the email, leave it empty.\n\n"
    "Email:\n---\n{{ $json.text }}\n---")


def nid(seed):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "aos-c9-travel/" + seed))


def node(name, ntype, version, pos, params, **extra):
    n = {"parameters": params, "id": nid(name), "name": name, "type": ntype, "typeVersion": version, "position": pos}
    n.update(extra)
    return n


def read(name):
    with open(os.path.join(SRC, name), encoding="utf-8") as fh:
        return fh.read().rstrip("\n") + "\n"


def code(name, pos, fname, each=False, **extra):
    p = {"jsCode": read("c9-travel-lib.js") + "\n" + read(fname)}
    if each:
        # Two exclusive IF branches meet here; per-item mode with Execute Once runs it once.
        p = {"mode": "runOnceForEachItem", "jsCode": p["jsCode"]}
    return node(name, "n8n-nodes-base.code", 2, pos, p, **extra)


def http(name, pos, method, url, cred_type, cred, body=None, **extra):
    p = {"method": method, "url": url, "authentication": "predefinedCredentialType" if cred_type != "httpBearerAuth" else "genericCredentialType",
         "options": {}}
    if cred_type == "httpBearerAuth":
        p["genericAuthType"] = "httpBearerAuth"
    else:
        p["nodeCredentialType"] = cred_type
    if body:
        p.update({"sendBody": True, "specifyBody": "json", "jsonBody": body})
    return node(name, "n8n-nodes-base.httpRequest", 4.3, pos, p, credentials=cred,
                retryOnFail=True, maxTries=3, waitBetweenTries=2000, **extra)


def if_node(name, pos, expr):
    return node(name, "n8n-nodes-base.if", 2.2, pos, {
        "conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                       "conditions": [{"id": nid(name + "|cond"), "leftValue": expr, "rightValue": True,
                                       "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                       "combinator": "and"}, "options": {}})


def link(C, a, b, out=0, inp=0, kind="main"):
    outs = C.setdefault(a, {}).setdefault(kind, [])
    while len(outs) <= out:
        outs.append([])
    outs[out].append({"node": b, "type": kind, "index": inp})


def build():
    N, C = [], {}
    N.append(node("About C9", "n8n-nodes-base.stickyNote", 1, [-60, -560], {
        "content": "## About this workflow\n**[C9] Travel Emails → Calendar**\n\n**When it runs:** when a booking email arrives (Missive rule 040), and once a day at "
                   "6:30 AM ET to catch anything the rule missed.\n\nFlight and stay confirmations (Amex Travel, Chase Travel and Delta flights, Marriott and Soho House stays read by code; anything "
                   "else, Airbnb included, by the AI fallback) become calendar events in Google's format (\"Flight to Paris (DL 8741)\", location "
                   "\"Kennedy Intl JFK\"), so [C2] adds airport buffers. One Away-tab row per trip or stay (merged when they overlap) is proposed, active "
                   "unticked, for Kendra to confirm. Kendra is told in #calendar.\n\nNever edits or deletes an event: "
                   "changes, delays and cancellations are reported. A flight already on the calendar (any source) is skipped, and a different time is flagged.\n\n"
                   "Logic: `scripts/build-travel-emails.py`, `n8n/code-nodes/c9-*.js` in alex-os-automations.",
        "height": 440, "width": 560}))
    N.append(node("Missive Travel Rule", "n8n-nodes-base.webhook", 2.1, [-440, -100],
                  {"httpMethod": "POST", "path": WEBHOOK_PATH, "options": {}}, webhookId=nid("missive-webhook")))
    N.append(node("Daily Catch-Up 6:30 AM", "n8n-nodes-base.scheduleTrigger", 1.2, [-440, 100],
                  {"rule": {"interval": [{"field": "cronExpression", "expression": "30 6 * * *"}]}}))
    N.append(BCW.settings_node([-220, 0], "c9"))
    N.append(if_node("From Missive Rule?", [0, 0], "={{ $('Missive Travel Rule').isExecuted }}"))
    N.append(code("Travel Senders", [220, 120], "c9-senders.js"))
    N.append(http("Missive Search", [440, 120], "GET",
                  "=https://public.missiveapp.com/v1/conversations?all=true&limit=10&domain={{ encodeURIComponent($json.domain) }}",
                  "httpBearerAuth", MISSIVE_CRED, onError="continueRegularOutput"))
    N.append(http("Read Away Tab", [880, 0], "GET",
                  "https://sheets.googleapis.com/v4/spreadsheets/%s/values/Away!A1:J300" % SHEET_ID,
                  "googleSheetsOAuth2Api", BCW.SHEETS_CRED, executeOnce=True, alwaysOutputData=True, onError="continueRegularOutput"))
    N.append(code("Pick New Messages", [1100, 0], "c9-pick-new.js"))
    N.append(node("Each Travel Email", "n8n-nodes-base.splitInBatches", 3, [1320, 0], {"batchSize": 1, "options": {}}))
    N.append(node("All Emails Checked", "n8n-nodes-base.noOp", 1, [1540, -200], {}))
    N.append(http("Missive Get Messages", [1540, 0], "GET",
                  "=https://public.missiveapp.com/v1/conversations/{{ $json.conversationId }}/messages?limit=10",
                  "httpBearerAuth", MISSIVE_CRED))
    # The list above has only a short preview of each email; this call returns the full body.
    N.append(http("Missive Get Full Emails", [1760, 0], "GET",
                  "=https://public.missiveapp.com/v1/messages/{{ ($json.messages || []).map(m => m.id).join(',') }}",
                  "httpBearerAuth", MISSIVE_CRED))
    N.append(code("Build Extraction Input", [1760, 0], "c9-build-input.js"))
    N.append(code("Parse Known Formats", [1980, -200], "c9-parse-known.js"))
    N.append(if_node("Read By Code?", [2200, -200], "={{ $json.parsed === true }}"))
    N.append(node("Extract Flights", "@n8n/n8n-langchain.agent".replace("n8n-langchain", "n8n-nodes-langchain"), 2.2, [1980, 0],
                  {"promptType": "define", "text": EXTRACT_PROMPT, "hasOutputParser": True, "options": {}},
                  retryOnFail=True, maxTries=2))
    N.append(node("Extract Model", "@n8n/n8n-nodes-langchain.lmChatOpenAi", 1.2, [1940, 220],
                  {"model": {"__rl": True, "value": "={{ $vars.Model_Classify }}", "mode": "id"}, "options": {"timeout": 120000}},
                  credentials=OPENAI_CRED))
    N.append(node("Flights Parser", "@n8n/n8n-nodes-langchain.outputParserStructured", 1.2, [2100, 220],
                  {"schemaType": "manual", "inputSchema": json.dumps(EXTRACT_SCHEMA, indent=2)}))
    N.append(code("Plan Flights", [2420, -200], "c9-plan.js", each=True, executeOnce=True))
    N.append(http("Read Trip Window", [2420, 0], "GET",
                  "=https://www.googleapis.com/calendar/v3/calendars/%s/events?singleEvents=true&maxResults=250"
                  "&timeMin={{ encodeURIComponent($json.windowMin) }}&timeMax={{ encodeURIComponent($json.windowMax) }}" % CAL_ID,
                  "googleCalendarOAuth2Api", BCW.CAL_CRED, alwaysOutputData=True))
    N.append(code("Decide", [2640, 0], "c9-decide.js"))
    N.append(if_node("Anything To Create?", [2860, 0], "={{ ($json.creates || []).length > 0 }}"))
    N.append(code("Flights To Create", [3080, -120], "c9-to-create.js"))
    N.append(http("Create Flight Event", [3300, -120], "POST",
                  "https://www.googleapis.com/calendar/v3/calendars/%s/events?sendUpdates=none" % CAL_ID,
                  "googleCalendarOAuth2Api", BCW.CAL_CRED, body="={{ JSON.stringify($json.body) }}", onError="continueRegularOutput"))
    N.append(code("Report", [3520, 0], "c9-report.js", each=True, executeOnce=True))
    N.append(if_node("Away Row?", [3740, 0], "={{ !!$json.away }}"))
    N.append(code("Away Writes", [3960, -120], "c9-away-writes.js"))
    N.append(http("Write Away Row", [4180, -120], "PUT",
                  "=https://sheets.googleapis.com/v4/spreadsheets/%s/values/{{ encodeURIComponent($json.range) }}?valueInputOption=RAW" % SHEET_ID,
                  "googleSheetsOAuth2Api", BCW.SHEETS_CRED,
                  body="={{ JSON.stringify({ range: $json.range, majorDimension: 'ROWS', values: [$json.values] }) }}"))
    N.append(if_node("Anything To Say?", [4400, 0], "={{ $('Report').first().json.say }}"))
    N.append(node("Post to #calendar", "n8n-nodes-base.slack", 2.3, [4620, -120], {
        "select": "channel",
        "channelId": {"__rl": True, "mode": "id", "value": BCW.SLACK_CHANNEL_EXPR},
        "text": "={{ $('Report').first().json.text }}",
        "otherOptions": {"includeLinkToWorkflow": False, "mrkdwn": True},
    }, credentials=BCW.SLACK_CRED, webhookId=nid("slack-webhook"), executeOnce=True))
    N.append(code("Mark Done", [4840, 0], "c9-mark-done.js", each=True, executeOnce=True))
    for n in N[[n["name"] for n in N].index("Build Extraction Input"):]:
        n["position"] = [n["position"][0] + 220, n["position"][1]]
    for a, b in (("Missive Travel Rule", BCW.SETTINGS_NODE), ("Daily Catch-Up 6:30 AM", BCW.SETTINGS_NODE),
                 (BCW.SETTINGS_NODE, "From Missive Rule?"), ("Travel Senders", "Missive Search"),
                 ("Missive Search", "Read Away Tab"), ("Read Away Tab", "Pick New Messages"), ("Pick New Messages", "Each Travel Email"),
                 ("Missive Get Messages", "Missive Get Full Emails"), ("Missive Get Full Emails", "Build Extraction Input"), ("Build Extraction Input", "Parse Known Formats"),
                 ("Parse Known Formats", "Read By Code?"),
                 ("Extract Flights", "Plan Flights"), ("Plan Flights", "Read Trip Window"), ("Read Trip Window", "Decide"),
                 ("Decide", "Anything To Create?"), ("Flights To Create", "Create Flight Event"), ("Create Flight Event", "Report"),
                 ("Report", "Away Row?"), ("Write Away Row", "Anything To Say?"), ("Post to #calendar", "Mark Done"),
                 ("Mark Done", "Each Travel Email")):
        link(C, a, b)
    link(C, "From Missive Rule?", "Read Away Tab", 0)
    link(C, "From Missive Rule?", "Travel Senders", 1)
    link(C, "Read By Code?", "Plan Flights", 0)
    link(C, "Read By Code?", "Extract Flights", 1)
    link(C, "Each Travel Email", "All Emails Checked", 0)
    link(C, "Each Travel Email", "Missive Get Messages", 1)
    link(C, "Anything To Create?", "Flights To Create", 0)
    link(C, "Anything To Create?", "Report", 1)
    link(C, "Away Row?", "Away Writes", 0)
    link(C, "Away Writes", "Write Away Row")
    link(C, "Away Row?", "Anything To Say?", 1)
    link(C, "Anything To Say?", "Post to #calendar", 0)
    link(C, "Anything To Say?", "Mark Done", 1)
    link(C, "Extract Model", "Extract Flights", kind="ai_languageModel")
    link(C, "Flights Parser", "Extract Flights", kind="ai_outputParser")
    return {"name": "[C9] Travel Emails → Calendar", "nodes": N, "connections": C, "active": False,
            "settings": {"executionOrder": "v1", "timezone": "America/New_York", "errorWorkflow": S8,
                         "callerPolicy": "workflowsFromSameOwner"},
            "pinData": {}}


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else OUT
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(build(), fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("wrote", out)


if __name__ == "__main__":
    main()
