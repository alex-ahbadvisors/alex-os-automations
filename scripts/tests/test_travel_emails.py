#!/usr/bin/env python3
"""Tests for [C9] Travel Emails -> Calendar. Synthetic confirmations only (made-up
flights, traveler "Test Traveler", fake confirmation codes); no network.

Run: python3 scripts/tests/test_travel_emails.py
"""
import json
import os
import subprocess
import sys
import tempfile
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WF = os.path.join(REPO, "n8n-workflows", "c9-travel-emails-to-calendar.json")
FAILS, PASSES = [], [0]
NOW = 1798577000000  # 2026-12-29 ~20:43 UTC

RUNNER = r"""
const fs = require('fs');
const spec = JSON.parse(fs.readFileSync(0, 'utf8'));
const nodes = spec.nodes || {};
const ref = name => {
  if (!(name in nodes)) throw new Error("Node '" + name + "' hasn't been executed");
  const arr = nodes[name];
  return { isExecuted: true, first: () => ({ json: arr[0] }), all: () => arr.map(j => ({ json: j })) };
};
const store = spec.staticData || {};
const input = spec.input || [];
const $input = { first: () => ({ json: input[0] }), all: () => input.map(j => ({ json: j })), item: { json: input[0] } };
const realNow = Date.now;
if (spec.now) Date.now = () => spec.now;
const fn = new Function('$', '$input', '$getWorkflowStaticData', spec.code);
const out = fn(ref, $input, () => store);
process.stdout.write(JSON.stringify({ out, staticData: store }));
"""


def check(cond, name, detail=""):
    if cond:
        PASSES[0] += 1
    else:
        FAILS.append(name + (": " + str(detail)[:400] if detail else ""))


def wf():
    with open(WF, encoding="utf-8") as fh:
        return json.load(fh)


def code_of(w, name):
    return next(n for n in w["nodes"] if n["name"] == name)["parameters"]["jsCode"]


def run(code, nodes=None, inp=None, static=None, now=NOW):
    p = subprocess.run(["node", "-e", RUNNER], input=json.dumps({"code": code, "nodes": nodes or {}, "input": inp or [],
                       "staticData": static or {}, "now": now}), capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-1500:])
    r = json.loads(p.stdout)
    out = r["out"]
    if isinstance(out, dict):
        out = [out]
    return [i["json"] for i in out], r["staticData"]


def leg(num, dep, arr, dl, al, conf="TSTX9Q", **kw):
    d = {"airline": "Delta", "flight_number": num, "dep_iata": dep, "arr_iata": arr, "dep_local": dl, "arr_local": al,
         "dep_tz": "", "arr_tz": "", "confirmation": conf}
    d.update(kw)
    return d


AWAY_HEAD = ["name", "start_date", "end_date", "kind", "timezone", "work_start", "work_end", "hours_in", "active", "notes"]
AWAY_BLANK = [["", "", "", "", "", "", "", "", "FALSE"]] * 5


def pipeline(w, kind, flights, events=None, away_values=None, static=None, subject="Test Traveler: your trip is confirmed"):
    """Plan -> Decide -> (create) -> Report, as n8n would run them for one email."""
    inp = {"conversationId": "conv-test-1", "key": "conv-test-1:1798570000", "url": "https://mail.missiveapp.com/#inbox/conversations/conv-test-1",
           "messageId": "msg-test-1", "subject": subject, "text": "(synthetic)", "hasMessage": True}
    plan, _ = run(code_of(w, "Plan Flights"), nodes={"Build Extraction Input": [inp]},
                  inp=[{"output": {"email_kind": kind, "flights": flights}}])
    values = [AWAY_HEAD] + (away_values if away_values is not None else AWAY_BLANK)
    dec, st = run(code_of(w, "Decide"), nodes={"Plan Flights": plan, "Read Away Tab": [{"values": values}]},
                  inp=[{"items": events or []}], static=static)
    d = dec[0]
    d["writes"] = d.get("away") or []
    d["away"] = d["writes"][0] if len(d["writes"]) == 1 else (None if not d["writes"] else d["writes"])
    created = [{"htmlLink": "https://calendar.google.com/event?eid=test" + str(i), "id": "ev" + str(i)} for i, _ in enumerate(d["creates"])]
    nodes = {"Decide": [dict(d, away=d["writes"] or None)]}
    if created:
        nodes["Create Flight Event"] = created
    rep, _ = run(code_of(w, "Report"), nodes=nodes, inp=created or [d])
    return plan[0], d, rep[0], st


def c2_reads(body):
    """Run the shared calendar engine's flight reader on a C9 event body."""
    eng = open(os.path.join(REPO, "n8n", "code-nodes", "calendar-settings.js")).read() + "\n" + \
        open(os.path.join(REPO, "n8n", "code-nodes", "calendar-rules-engine.js")).read()
    ev = {"summary": body["summary"], "location": body["location"], "start": body["start"], "end": body["end"], "status": "confirmed"}
    out, _ = run(eng + "\nreturn [{ json: { f: crFlightInfo(" + json.dumps(ev) + ") } }];")
    return out[0]["f"]


def test_round_trip():
    w = wf()
    plan, d, rep, _ = pipeline(w, "booking", [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55", dep_terminal="4", arr_terminal="2E"),
                                              leg("DL9102", "CDG", "JFK", "2027-03-20T10:30", "2027-03-20T12:45")])
    c = d["creates"]
    check(len(c) == 2 and [x["body"]["summary"] for x in c] == ["Flight to Paris (DL 9101)", "Flight to New York (DL 9102)"],
          "round trip: two flights, Google's title format", [x["body"]["summary"] for x in c])
    b = c[0]["body"]
    check(b["location"] == "Kennedy Intl JFK" and b["start"] == {"dateTime": "2027-03-10T18:30:00", "timeZone": "America/New_York"}
          and b["end"] == {"dateTime": "2027-03-11T07:55:00", "timeZone": "Europe/Paris"},
          "round trip: location and times on each airport's clock", json.dumps(b)[:300])
    check(b["transparency"] == "opaque" and b["extendedProperties"]["private"] == {"aosTravelMsg": "conv-test-1:1798570000|DL 9101"}
          and "attendees" not in b, "event is busy, no guests, tagged only with aosTravelMsg (never aosAgent)", json.dumps(b)[:300])
    check("Terminal 4" in b["description"] and "Terminal 2E" in b["description"] and "Confirmation TSTX9Q" in b["description"],
          "description carries terminals and confirmation", b["description"])
    f = c2_reads(b)
    check(f and f["dep"] == "JFK" and f["arr"] == "CDG" and f["scope"] == "international",
          "C2 reads C9's event as an international JFK flight (airport buffers apply)", f)
    f2 = c2_reads(c[1]["body"])
    check(f2 and f2["dep"] == "CDG", "C2 reads the return leg's departure airport", f2)
    a = d["away"]
    check(a and a["values"][:5] == ["Trip: Paris 3/11–3/20 (from email)", "2027-03-11", "2027-03-20", "working", "Europe/Paris"]
          and a["values"][8] is False and a["range"] == "'Away'!A2:J2",
          "round trip: one Away row proposed, active unticked, in the first row with no name (blank checkbox rows count as empty)", json.dumps(a))
    check(rep["say"] and "<@U09M2QMJACF>" in rep["text"] and "<https://calendar.google.com/event?eid=test0|Flight to Paris (DL 9101)>" in rep["text"]
          and "proposed Away row 2" in rep["text"], "Kendra's post links the new events and names the Away row", rep["text"])


def test_one_way_connection_redeye():
    w = wf()
    _, d, rep, _ = pipeline(w, "booking", [leg("BA 9177", "JFK", "LHR", "2027-04-02T19:00", "2027-04-03T07:10")])
    check(len(d["creates"]) == 1 and d["away"] and d["away"]["values"][1] == d["away"]["values"][2] == "2027-04-03"
          and "one-way" in d["away"]["values"][9], "one-way: end date = start, note says to set it", json.dumps(d["away"]))
    _, d, _, _ = pipeline(w, "booking", [leg("LA 9533", "JFK", "SCL", "2027-01-18T20:15", "2027-01-19T07:50"),
                                         leg("LA 9083", "SCL", "PUQ", "2027-01-21T08:50", "2027-01-21T13:18")])
    check([x["body"]["summary"] for x in d["creates"]] == ["Flight to Santiago (LA 9533)", "Flight to Punta Arenas (LA 9083)"]
          and d["away"]["values"][4] == "America/Santiago", "connection: both legs added, trip zone from the first leg abroad", json.dumps(d["away"]))
    _, d, _, _ = pipeline(w, "booking", [leg("DL 9450", "LAX", "JFK", "2027-02-04T23:00", "2027-02-05T07:30")])
    b = d["creates"][0]["body"]
    check(b["start"] == {"dateTime": "2027-02-04T23:00:00", "timeZone": "America/Los_Angeles"}
          and b["end"] == {"dateTime": "2027-02-05T07:30:00", "timeZone": "America/New_York"} and d["away"] is None,
          "red-eye home: crosses midnight, no Away row (lands in New York)", json.dumps(b)[:200])
    _, d, _, _ = pipeline(w, "booking", [leg("B6 9011", "BOS", "JFK", "2027-02-10T09:00", "2027-02-10T10:20")])
    check(len(d["creates"]) == 1 and d["away"] is None, "a trip inside the Eastern zone proposes no Away row")


def test_unknown_and_unreadable():
    w = wf()
    _, d, rep, _ = pipeline(w, "booking", [leg("AF 9001", "JFK", "QQX", "2027-05-01T18:00", "2027-05-02T08:00", arr_tz="Europe/Paris")])
    check(len(d["creates"]) == 1 and d["creates"][0]["body"]["summary"] == "Flight to QQX (AF 9001)" and d["creates"][0]["unknownAirport"]
          and "check the time zone" in rep["text"], "unknown airport with a zone: added, flagged for Kendra", rep["text"])
    _, d, rep, _ = pipeline(w, "booking", [leg("AF 9002", "JFK", "QQY", "2027-05-01T18:00", "2027-05-02T08:00")])
    check(not d["creates"] and "could not read AF 9002 (time zones" in rep["text"], "unknown airport, no zone: not added, Kendra told", rep["text"])
    _, d, rep, _ = pipeline(w, "booking", [leg("DL 9300", "JFK", "CDG", "next Tuesday", "2027-05-02T08:00"),
                                           leg("", "JFK", "CDG", "2027-05-01T18:00", "2027-05-02T08:00"),
                                           leg("DL 9301", "CDG", "JFK", "2027-05-10T12:00", "2027-05-10T05:00")])
    check(not d["creates"] and len(d["unreadable"]) == 3 and rep["say"] and "could not read" in rep["text"],
          "unparseable legs (bad time, no number, arrival before departure) never reach the calendar", json.dumps(d["unreadable"]))


def test_duplicates_and_cover():
    w = wf()
    ev_google = {"summary": "Flight to Paris (DL 9101)", "status": "confirmed", "start": {"dateTime": "2027-03-10T18:30:00-05:00"}}
    ev_hand = {"summary": "Flight DL9102 | CDG to JFK", "status": "confirmed", "start": {"dateTime": "2027-03-20T05:30:00-04:00"}}
    _, d, rep, _ = pipeline(w, "booking", [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55"),
                                           leg("DL 9102", "CDG", "JFK", "2027-03-20T10:30", "2027-03-20T12:45")], events=[ev_google, ev_hand])
    check(not d["creates"] and len(d["skipped"]) == 2 and "skipped DL 9101: already on the calendar" in rep["text"],
          "a flight already on the calendar (Google's copy or a hand-made one) is skipped", rep["text"])
    ev_other_day = dict(ev_google, start={"dateTime": "2027-04-10T18:30:00-04:00"})
    _, d, _, _ = pipeline(w, "booking", [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55")], events=[ev_other_day])
    check(len(d["creates"]) == 1, "the same flight number on another date is not a duplicate")
    ev_c9 = {"summary": "renamed by Kendra", "status": "confirmed", "start": {"dateTime": "2027-03-10T18:30:00-05:00"},
             "extendedProperties": {"private": {"aosTravelMsg": "older-conv:1|DL 9101"}}}
    _, d, _, _ = pipeline(w, "booking", [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55")], events=[ev_c9])
    check(not d["creates"], "an event C9 made earlier (even renamed) is not added again")
    named = [["Antarctica", "2027-01-18", "2027-01-29", "off", "", "", "", "", "TRUE", ""]] + AWAY_BLANK
    _, d, _, _ = pipeline(w, "booking", [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55")], away_values=named)
    check(d["away"]["row"] == 3, "the proposal goes right after the last named Away row", d["away"])
    cov = [["Paris week", "2027-03-09", "2027-03-21", "working", "Europe/Paris", "", "", "", "TRUE", ""]]
    _, d, rep, _ = pipeline(w, "booking", [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55"),
                                           leg("DL 9102", "CDG", "JFK", "2027-03-20T10:30", "2027-03-20T12:45")], away_values=cov)
    check(d["away"] is None and "already covers 3/11–3/20" in rep["text"], "an Away row already covering the dates: no new row", rep["text"])
    _, d, _, st = pipeline(w, "booking", [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55"),
                                          leg("DL 9102", "CDG", "JFK", "2027-03-20T10:30", "2027-03-20T12:45")],
                           static={"c9Proposed": {"2027-03-11|2027-03-20|Europe/Paris": NOW - 1000}})
    check(d["away"] is None, "a trip proposed earlier (before C8 copied it) is not proposed twice")
    _, d, _, _ = pipeline(w, "booking", [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55")],
                          static={"c9LastRow": {"row": 2, "at": NOW - 60000}})
    check(d["away"]["row"] == 3, "a second proposal in the same run takes the next row", d["away"]["row"])


def test_change_cancel_other():
    w = wf()
    _, d, rep, _ = pipeline(w, "cancellation", [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55")])
    check(not d["creates"] and d["away"] is None and "DL 9101 was cancelled" in rep["text"] and "never edits or deletes" in rep["text"],
          "cancellation: nothing written, Kendra told to check the calendar", rep["text"])
    _, d, rep, _ = pipeline(w, "change", [leg("DL 9101", "JFK", "CDG", "2027-03-10T19:30", "2027-03-11T08:55")])
    check(not d["creates"] and "change, delay or warning for DL 9101" in rep["text"], "schedule change: nothing written, Kendra told", rep["text"])
    _, d, rep, _ = pipeline(w, "other", [])
    check(not d["creates"] and rep["say"] is False, "a non-flight email (card statement, marketing) posts nothing")


def test_pick_and_done():
    w = wf()
    since = NOW // 1000 - 3600
    convs = [{"id": "c1", "subject": "Your trip confirmation", "last_activity_at": since},
             {"id": "c2", "subject": "Earn double miles this winter", "last_activity_at": since},
             {"id": "c3", "subject": "eTicket receipt", "last_activity_at": NOW // 1000 - 10 * 86400},
             {"id": "c4", "latest_message_subject": "Schedule change to your flight", "last_activity_at": since}]
    nodes = {"Missive Search": [{"conversations": convs}, {"conversations": convs[:1]}, {"error": {"message": "429"}}]}
    out, _ = run(code_of(w, "Pick New Messages"), nodes=nodes)
    check([o["conversationId"] for o in out] == ["c1", "c4"], "pick: subject filter, lookback, one per conversation, a failed search ignored",
          [o["conversationId"] for o in out])
    done, st = run(code_of(w, "Mark Done"), nodes={"Decide": [{"key": "c1:" + str(since), "away": None}]})
    out2, _ = run(code_of(w, "Pick New Messages"), nodes=nodes, static=st)
    check([o["conversationId"] for o in out2] == ["c4"], "a message processed once is not processed again", out2)
    convs_later = [dict(convs[0], last_activity_at=since + 600)]
    out3, _ = run(code_of(w, "Pick New Messages"), nodes={"Missive Search": [{"conversations": convs_later}]}, static=st)
    check([o["conversationId"] for o in out3] == ["c1"], "a later email in the same thread (a change) is handled again")
    old = {"c9Done": {"stale:1": NOW - 200 * 86400000}}
    _, st2 = run(code_of(w, "Mark Done"), nodes={"Decide": [{"key": "k", "away": None}]}, static=old)
    check("stale:1" not in st2["c9Done"] and "k" in st2["c9Done"], "the processed list forgets entries after 120 days")
    msgs = {"messages": [{"id": "m1", "subject": "Fwd: trip", "from_field": {"address": "alex@ahbadvisors.com"}, "delivered_at": since, "body": "<p>fwd</p>"},
                         {"id": "m2", "subject": "Your trip confirmation", "from_field": {"address": "noreply@t.delta.com"}, "delivered_at": since - 60,
                          "body": "<style>x{}</style><p>Test Traveler</p><br>DL 9101 JFK&nbsp;to CDG"}]}
    bi, _ = run(code_of(w, "Build Extraction Input"), nodes={"Each Travel Email": [{"conversationId": "c1", "key": "c1:1", "subject": "Your trip confirmation"}]}, inp=[msgs])
    check(bi[0]["messageId"] == "m2" and "DL 9101 JFK to CDG" in bi[0]["text"] and "x{}" not in bi[0]["text"],
          "the airline's own message is read, as plain text", bi[0]["text"][:200])
    bi, _ = run(code_of(w, "Build Extraction Input"), nodes={"Each Travel Email": [{"conversationId": "c1", "key": "c1:1", "subject": "s"}]},
                inp=[{"messages": msgs["messages"][1]}])
    check(bi[0]["messageId"] == "m2" and "DL 9101 JFK to CDG" in bi[0]["text"], "a thread with one email is read (Missive sends an object)")


# ---- Synthetic fixtures mimicking the two layouts read by code (made-up flights and codes) ----
def amex_html(legs, trip="Trip to Lisbon", window="Mar 4, 2027 - Mar 12, 2027"):
    rows = []
    for L in legs:
        rows.append(
            "<table><tr><td>%s</td></tr><tr><td>%s</td></tr></table>"
            "<table><tr><td><b>From:</b></td></tr><tr><td><b>%s</b></td></tr><tr><td>Terminal %s</td></tr><tr><td>%s</td></tr>"
            "<tr><td>%s</td></tr><tr><td><b>%s</b></td></tr></table>"
            "<table><tr><td><b>To:</b></td></tr><tr><td><b>%s</b></td></tr><tr><td>Terminal %s</td></tr><tr><td>%s</td></tr>"
            "<tr><td>%s</td></tr><tr><td><b>%s</b></td></tr></table>"
            "<p><b>Flight Number:</b></p><p>%s</p>%s<p><b>Airline Confirmation:</b></p><p>%s</p>"
            "<p><b>Duration:</b></p><p>07H 10M, Non-Stop</p>"
            % (L["day"], L["head"], L["dep"], L["dterm"], L["dname"], L["dcity"], L["dtime"],
               L["arr"], L["aterm"], L["aname"], L["acity"], L["atime"], L["num"],
               ("<p>Operated by %s</p>" % L["op"]) if L.get("op") else "", L["conf"]))
    return ("<html><body><p>Thank you for booking through American Express Travel.</p><p>%s</p><p>%s</p>"
            "<p><b>Test Traveler</b> (Adult)</p>%s<p>Total Trip Cost: $0.00</p></body></html>") % (trip, window, "".join(rows))


AMEX_OUT = dict(day="Thursday, March 4, 2027", head="DELTA AIR LINES - New York - Lisbon", dep="JFK", dterm="4", dname="John F Kennedy Intl",
                dcity="New York, NY, US", dtime="08:15 PM", arr="LIS", aterm="1", aname="Humberto Delgado", acity="Lisbon, PT",
                atime="08:25 AM +1 Day(s)", num="DL 9471", op="TAP AIR PORTUGAL", conf="QZT8KW")
AMEX_BACK = dict(day="Friday, March 12, 2027", head="DELTA AIR LINES - Lisbon - New York", dep="LIS", dterm="1", dname="Humberto Delgado",
                 dcity="Lisbon, PT", dtime="11:40 AM", arr="JFK", aterm="4", aname="John F Kennedy Intl", acity="New York, NY, US",
                 atime="02:55 PM", num="DL 9472", conf="QZT8KW")


def delta_text(legs, header="Thursday, September 23", route="BOS&rarr;SFO", conf="WQ7RPL"):
    parts = ["<p>Hi Test Traveler, your trip is coming up.</p><p>%s</p><p>%s</p><p>CONFIRMATION #</p><p>%s</p>" % (header, route, conf)]
    for i, L in enumerate(legs, 1):
        parts.append("<p>Flight %d of %d</p><p>%s</p><p>Boarding Closes %s</p><p>%s</p><p>%s</p>%s<p>%s</p><p>%s</p><p>%s- %s</p><p>%s</p>"
                     % (i, len(legs), L["num"], L["board"], L["dep_t"], L["dur"], ("<p>%s</p>" % L["dep_date"]) if L.get("dep_date") else "",
                        L["arr_date"], L["arr_t"], L["dep"], L.get("dname", "Terminal A"), L["arr"]))
    parts.append("<p>Check in on the Fly Delta app. TSA PreCheck available.</p>")
    return "".join(parts)


def run_build_and_parse(w, html, subject, sender, sent_unix):
    msgs = {"messages": [{"id": "m-syn", "subject": subject, "from_field": {"address": sender}, "delivered_at": sent_unix, "body": html}]}
    bi, _ = run(code_of(w, "Build Extraction Input"), nodes={"Each Travel Email": [{"conversationId": "c-syn", "key": "c-syn:1", "subject": subject}]}, inp=[msgs])
    pk, _ = run(code_of(w, "Parse Known Formats"), nodes={"Build Extraction Input": bi})
    return bi[0], pk[0]


def hook(cid="11111111-2222-3333-4444-555555555555", subject="Your trip confirmation", sender="noreply@t.delta.com", mid="msg-1"):
    return [{"body": {"rule": {"id": "r"}, "conversation": {"id": cid, "subject": "older subject", "last_activity_at": NOW // 1000},
                      "latest_message": {"id": mid, "subject": subject, "from_field": {"address": sender}}}}]


def test_missive_rule_start():
    w = wf()
    pick = code_of(w, "Pick New Messages")
    go = lambda h, **kw: run(pick, nodes={"Missive Travel Rule": h}, **kw)[0]
    out = go(hook())
    check(len(out) == 1 and out[0]["conversationId"].startswith("11111111") and out[0]["key"].endswith(":msg-1")
          and out[0]["subject"] == "Your trip confirmation", "rule: the one conversation it sent is picked, keyed by message", out)
    real = hook()   # what Missive really sends (run 100133): `message`, and no authors on a new thread
    real[0]["body"]["message"] = real[0]["body"].pop("latest_message")
    real[0]["body"]["conversation"]["authors"] = []
    out = go(real)
    check(len(out) == 1 and out[0]["key"].endswith(":msg-1"), "rule: Missive's real payload is picked", out)
    check(go(hook(subject="Earn double miles this winter")) == [], "rule: a promotion is dropped by the subject check")
    check(go(hook(subject="Reservation Confirmation #3 for X", sender="marriottbonvoy@email-marriott.com")) == [], "rule: a promo sender is dropped")
    check(go(hook(subject="Your reservation discount awaits", sender="reservations@res-marriott.com")) == [], "rule: per-sender subject rules apply")
    check(len(go(hook(subject="Reservation Confirmation #3 for X", sender="reservations@res-marriott.com"))) == 1, "rule: a Marriott confirmation is picked")
    check(go(hook(cid="../../x?y=1")) == [] and go([{"body": {}}]) == [] and go([{}]) == [], "rule: a bad or empty payload picks nothing")
    check(go(hook(subject="Order confirmation", sender="a@alibaba.com")) == [] and len(go(hook(sender="a@ba.com"))) == 1,
          "rule: only a known sender domain is picked (alibaba.com is not ba.com)")
    no_msg = hook()
    del no_msg[0]["body"]["latest_message"]
    no_msg[0]["body"]["conversation"].update({"latest_message_subject": "Your itinerary", "authors": [{"address": "x@delta.com"}]})
    check(len(go(no_msg)) == 1, "rule: works from the conversation when the payload has no message")
    # The rule handles the email; the next morning's catch-up finds it with a new activity stamp.
    _, st = run(code_of(w, "Mark Done"), nodes={"Decide": [{"key": out[0]["key"], "away": None}], "Build Extraction Input": [{"messageId": "msg-1"}]})
    check(go(hook(), static=st) == [], "rule: the same message sent twice is handled once")
    msgs = {"messages": [{"id": "msg-1", "subject": "Your trip confirmation", "from_field": {"address": "noreply@t.delta.com"}, "delivered_at": NOW // 1000 - 600, "body": "x"}]}
    item = {"Each Travel Email": [{"conversationId": "c", "key": "c:999", "subject": "s"}]}
    bi, _ = run(code_of(w, "Build Extraction Input"), nodes=item, inp=[msgs], static=st)
    pk, _ = run(code_of(w, "Parse Known Formats"), nodes={"Build Extraction Input": bi}, static=st)
    check(bi[0]["alreadyDone"] is True and pk[0]["parsed"] is True and pk[0]["readBy"] == "already handled", "catch-up: an email the rule handled is not read again", pk)
    _, d, rep = decide_for(w, pk[0], "Your trip confirmation")
    check(rep["say"] is False and not d["creates"] and not d["away"], "catch-up: and nothing is posted about it", rep["text"])
    msgs["messages"].append(dict(msgs["messages"][0], id="msg-2", subject="Schedule change", delivered_at=NOW // 1000))
    bi, _ = run(code_of(w, "Build Extraction Input"), nodes=item, inp=[msgs], static=st)
    check(bi[0]["messageId"] == "msg-2" and bi[0]["alreadyDone"] is False, "a later email in the thread is still read")


def ev(num, start, end, summary=None):
    return {"summary": summary or "Flight to Paris (" + num + ")", "status": "confirmed", "start": {"dateTime": start}, "end": {"dateTime": end}}


def test_changes_flagged():
    w = wf()
    new = [leg("DL 9101", "JFK", "CDG", "2027-03-10T21:10", "2027-03-11T10:35")]
    old = ev("DL 9101", "2027-03-10T18:30:00-05:00", "2027-03-11T07:55:00+01:00")
    same = ev("DL 9101", "2027-03-10T21:10:00-05:00", "2027-03-11T10:35:00+01:00")
    for kind in ("booking", "change"):
        _, d, rep, _ = pipeline(w, kind, new, events=[old])
        check(not d["creates"] and len(d["moved"]) == 1 and not d["skipped"] and "different time for DL 9101" in rep["text"]
              and "6:30 PM" in rep["text"] and "9:10 PM" in rep["text"] and "already on the calendar" not in rep["text"],
              kind + ": a new time for a flight on the calendar is flagged with both times, never 'already on the calendar'", rep["text"])
    _, d, rep, _ = pipeline(w, "booking", new, events=[same])
    check(not d["moved"] and "already on the calendar" in rep["text"], "the same time is still just skipped", rep["text"])
    _, d, rep, _ = pipeline(w, "booking", new, events=[old, same])
    check(not d["moved"] and len(d["skipped"]) == 1, "two copies on the calendar: one with the right time is enough")
    allday = {"summary": "DL 9101", "status": "confirmed", "start": {"date": "2027-03-10"}, "end": {"date": "2027-03-11"}}
    _, d, _, _ = pipeline(w, "booking", new, events=[allday])
    check(not d["moved"] and not d["creates"], "an all-day event has no time to compare")
    _, d, rep, _ = pipeline(w, "change", [leg("DL 9333", "JFK", "CDG", "2027-03-10T21:10", "2027-03-11T10:35")])
    check(not d["creates"] and not d["away"] and "DL 9333 is not on the calendar" in rep["text"], "change to a new flight number: not added, Kendra told to add it", rep["text"])
    for kind, words in (("change", "reports a change, delay or warning"), ("cancellation", "reports a cancellation")):
        _, d, rep, _ = pipeline(w, kind, [])
        check(rep["say"] and words in rep["text"] and "could not tell for which" in rep["text"] and "conv-test-1" in rep["text"],
              kind + " with no flight number still posts, with the email link", rep["text"])
    ai = {"output": {"email_kind": "cancellation", "flights": [], "stays": [{"hotel": "Sunny Test Flat", "check_in": "2027-06-13", "check_out": "2027-06-20", "city": "Cannes", "country": "France"}]}}
    _, _, rep = decide_for(w, ai, "Reservation cancelled")
    check("Sunny Test Flat" in rep["text"] and "could not tell" not in rep["text"], "a cancelled stay keeps its own line only", rep["text"])
    pick = code_of(w, "Pick New Messages")
    go = lambda s, a="noreply@t.delta.com": len(run(pick, nodes={"Missive Travel Rule": hook(subject=s, sender=a)})[0])
    check(all(go(s) == 1 for s in ("Important information about your upcoming travel", "Winter storm travel advisory", "Your departure is delayed",
                                   "Update from Delta", "You have been rebooked")), "vaguer change subjects are read")
    check(go("Update your account details", "alerts@welcome.americanexpress.com") == 0 and go("Alexander, explore your next trip", "americanexpress@member.americanexpress.com") == 0
          and go("Merchant credit/refund was issued", "americanexpress@welcome.americanexpress.com") == 0
          and all(go(s, a) == 1 for s, a in (("Confirmed: your trip to Lisbon", "AmericanExpress@welcome.americanexpress.com"),
                                             ("Modification confirmed: your trip to Lisbon", "AmericanExpress@welcome.americanexpress.com"),
                                             ("Notification of Changes to Your 03/04/2027 Flight", "noreply@myamextravel.americanexpress.com"))),
          "Amex: trip and flight mail from its two travel addresses is read, card mail and promotions are not")
    _, pk = run_build_and_parse(w, "<p>x</p>", "Updated: your trip", "x@welcome.americanexpress.com", 1798500000)
    check(pk["parsed"] is False, "an update goes to the AI, which can tell a change from a booking")


def amex_change_html(legs):
    out = "<p>American ExpressTravel has received notification that there has been a change to your upcoming flight.</p><ul><li>Minor time change</li></ul>"
    for L in legs:
        cell = lambda ts: "<br>".join(ts)
        out += ("<table><tr><td>%s</td></tr></table><table><tr><td><img></td><td>%s<br>%s</td></tr></table><p>Schedule Change Information</p>"
                "<table><tr><td>%s</td><td><img></td><td>%s</td></tr><tr><td>Airport A<br>United States<br>TERMINAL 4</td><td>Airport B<br>TERMINAL A</td></tr>"
                "<tr><td>Departure</td><td>Arrival</td></tr><tr><td>%s</td><td>%s</td></tr></table><p>Status: Confirmed</p><p>Airline Booking Reference: TQ8ZWX</p>"
                "<p>Class: Economy</p><p>Estimated Time: %s Non-stop</p>") % (L[0], L[1], L[2], L[3], L[4], cell(L[5]), cell(L[6]), L[7])
    return out


def test_amex_change_notice():
    w = wf()
    subj, who = "Notification of Changes to Your 03/01/2027 Flight", "noreply@myamextravel.americanexpress.com"
    legs = [("Monday, 01 March 2027", "Delta Air Lines 9166", "MON, MAR 1, 2027", "JFK", "SAT", ["8:30 AM", "8:35 AM"], ["12:12 PM", "12:17 PM"], "4 hour(s) and 42 minute(s)"),
            ("Thursday, 04 March 2027", "Delta Air Lines 9167", "THU, MAR 4, 2027", "JFK", "LAS", ["4:59 PM"], ["7:47 PM", "7:46 PM"], "5 hour(s) and 47 minute(s)")]
    _, pk = run_build_and_parse(w, amex_change_html(legs), subj, who, 1798500000)
    f = pk.get("flights") or [{}, {}]
    check(pk.get("readBy") == "Amex change parser" and pk["email_kind"] == "change" and len(f) == 2, "Amex change notice is read by code", json.dumps(pk)[:300])
    check(f[0].get("flight_number") == "DL 9166" and f[0]["dep_local"] == "2027-03-01T08:35" and f[0]["arr_local"] == "2027-03-01T12:17" and f[0]["confirmation"] == "TQ8ZWX",
          "both times changed: the second of each pair is the new one", json.dumps(f[0]))
    check(f[1].get("dep_local") == "2027-03-04T16:59" and f[1].get("arr_local") == "2027-03-04T19:46", "only the arrival changed: the duration decides", json.dumps(f[1]))
    one = lambda L: run_build_and_parse(w, amex_change_html([L]), subj, who, 1798500000)[1]
    dep = one(legs[1][:5] + (["4:49 PM", "4:59 PM"], ["7:46 PM"], legs[1][7]))
    check(dep["flights"][0]["dep_local"] == "2027-03-04T16:59", "only the departure changed: the duration decides", json.dumps(dep)[:300])
    red = one(("x", "Delta Air Lines 9168", "THU, MAR 4, 2027", "LAS", "JFK", ["9:30 PM", "9:45 PM"], ["5:30 AM", "5:44 AM"], "4 hour(s) and 59 minute(s)"))
    check(red["flights"][0]["arr_local"] == "2027-03-05T05:44", "a red-eye lands the next day", json.dumps(red)[:300])
    check(one(legs[0][:7] + ("9 hour(s) and 1 minute(s)",))["parsed"] is False, "a duration that does not fit goes to the AI, never a guess")
    check(one(("x", "Some Regional Air 12") + legs[0][2:])["parsed"] is False, "an unknown airline goes to the AI")
    plan, _ = run(code_of(w, "Plan Flights"), nodes={"Build Extraction Input": [{"key": "k", "subject": subj, "url": "u", "text": ""}], "Parse Known Formats": [pk]}, inp=[pk])
    stale = {"summary": "Flight to San Antonio (DL 9166)", "status": "confirmed", "start": {"dateTime": "2027-03-01T08:30:00-05:00"}, "end": {"dateTime": "2027-03-01T13:12:00-05:00"}}
    good = {"summary": "DL 9167", "status": "confirmed", "start": {"dateTime": "2027-03-04T16:59:00-05:00"}, "end": {"dateTime": "2027-03-04T22:46:00-05:00"}}
    dec, _ = run(code_of(w, "Decide"), nodes={"Plan Flights": plan, "Read Away Tab": [{"values": [AWAY_HEAD]}]}, inp=[{"items": [stale, good]}])
    rep, _ = run(code_of(w, "Report"), nodes={"Decide": dec}, inp=[dec[0]])
    check("different time for DL 9166" in rep[0]["text"] and "8:30 AM JFK" in rep[0]["text"] and "8:35 AM JFK" in rep[0]["text"]
          and "with the time this email gives" in rep[0]["text"], "a 5-minute change is flagged; an unchanged leg shows the time that was checked", rep[0]["text"])
    _, pk = run_build_and_parse(w, amex_html([AMEX_OUT]), "Modification confirmed: your trip to Lisbon", "AmericanExpress@welcome.americanexpress.com", 1795000000)
    _, d, rep = decide_for(w, pk, "Modification confirmed: your trip to Lisbon")
    check(len(d["creates"]) == 1 and "replaces an earlier one" in rep["text"], "a modified itinerary adds its flights and says the old ones stay", rep["text"])
    _, pk = run_build_and_parse(w, amex_html([AMEX_OUT]), "Confirmed: your trip to Lisbon", "AmericanExpress@welcome.americanexpress.com", 1795000000)
    _, d, rep = decide_for(w, pk, "Confirmed: your trip to Lisbon")
    check("replaces an earlier" not in rep["text"], "a plain confirmation does not")


def test_overlapping_runs():
    w = wf()
    L = [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55"), leg("DL 9102", "CDG", "JFK", "2027-03-20T10:30", "2027-03-20T12:45")]
    _, a, _, _ = pipeline(w, "booking", L)
    _, b, _, _ = pipeline(w, "booking", [dict(L[0], flight_number="DL9101", confirmation="OTHER1")])
    ids = [c["body"]["id"] for c in a["creates"]]
    check(ids[0] == b["creates"][0]["body"]["id"] and ids[0] != ids[1], "the same flight from two emails gets the same event id; another flight does not", ids)
    check(all(5 <= len(i) <= 1024 and set(i) <= set("0123456789abcdefghijklmnopqrstuv") for i in ids), "event ids use only Google's allowed characters", ids)
    _, c, _, _ = pipeline(w, "booking", [dict(L[0], dep_local="2027-03-11T18:30", arr_local="2027-03-12T07:55")])
    check(c["creates"][0]["body"]["id"] != ids[0], "the same flight number on another day gets its own id")
    dec = dict(a, away=None)
    ok = {"id": "x", "htmlLink": "https://calendar.google.com/event?eid=ok"}
    rep, _ = run(code_of(w, "Report"), nodes={"Decide": [dec], "Create Flight Event": [{"error": {"message": "409 - The requested identifier already exists."}}, ok]}, inp=[ok])
    check("skipped DL 9101" in rep[0]["text"] and "added <https://calendar.google.com/event?eid=ok|" in rep[0]["text"], "a refused duplicate is reported as skipped, the other flight as added", rep[0]["text"])
    try:
        run(code_of(w, "Report"), nodes={"Decide": [dec], "Create Flight Event": [{"error": {"message": "403 - Forbidden"}}, ok]}, inp=[ok])
        check(False, "any other calendar error stops the run")
    except RuntimeError as e:
        check("could not add DL 9101" in str(e), "any other calendar error stops the run (S8 alerts, catch-up retries)", e)


def test_amex_parser():
    w = wf()
    _, pk = run_build_and_parse(w, amex_html([AMEX_OUT, AMEX_BACK]), "Confirmed: your trip to Lisbon",
                                "americanexpress@welcome.americanexpress.com", 1795000000)
    f = pk.get("flights", [])
    check(pk.get("parsed") is True and pk.get("readBy") == "Amex parser" and len(f) == 2, "Amex round trip is read by code, two legs", json.dumps(pk)[:400])
    if len(f) == 2:
        a, b = f
        check(a["flight_number"] == "DL 9471" and a["dep_iata"] == "JFK" and a["arr_iata"] == "LIS" and a["dep_local"] == "2027-03-04T20:15"
              and a["arr_local"] == "2027-03-05T08:25", "Amex: times on each airport's clock, +1 Day(s) moves the arrival date", json.dumps(a))
        check(a["operated_by"] == "Tap Air Portugal" and a["airline"] == "Delta Air Lines" and a["confirmation"] == "QZT8KW"
              and a["dep_terminal"] == "4" and a["arr_terminal"] == "1", "Amex: operator, airline, confirmation and terminals", json.dumps(a))
        check(b["dep_local"] == "2027-03-12T11:40" and b["arr_local"] == "2027-03-12T14:55" and b["operated_by"] == "",
              "Amex: return leg, same-day arrival, no operator line", json.dumps(b))
    _, pk1 = run_build_and_parse(w, amex_html([AMEX_OUT], window="Mar 4, 2027 - Mar 4, 2027"), "Confirmed: your trip to Lisbon",
                                 "americanexpress@welcome.americanexpress.com", 1795000000)
    check(pk1.get("parsed") and len(pk1["flights"]) == 1, "Amex one-way is read by code", json.dumps(pk1)[:300])
    plan, _ = run(code_of(w, "Plan Flights"), nodes={"Build Extraction Input": [{"key": "c-syn:1", "subject": "Confirmed"}], "Parse Known Formats": [pk]}, inp=[pk])
    check(plan[0]["readBy"] == "Amex parser" and len(plan[0]["flights"]) == 2 and plan[0]["trip"]["tz"] == "Europe/Lisbon",
          "parsed flights go through the same checks (zones from the airport table)", json.dumps(plan[0])[:300])
    dec, _ = run(code_of(w, "Decide"), nodes={"Plan Flights": plan, "Read Away Tab": [{"values": [AWAY_HEAD]}]}, inp=[{"items": []}])
    check(all("Read by: Amex parser." in c["body"]["description"] for c in dec[0]["creates"]) and len(dec[0]["creates"]) == 2,
          "each event's description says how it was read", dec[0]["creates"][0]["body"]["description"] if dec[0]["creates"] else dec)


def test_delta_parser():
    w = wf()
    one = [dict(num="DL1390", board="6:50 PM", dep_t="7:05 PM", dur="2h 28m", arr_date="Thu, Sep 23", arr_t="10:33 PM", dep="BOS", arr="SFO")]
    bi, pk = run_build_and_parse(w, delta_text(one), "Your BOS > SFO Trip Details", "deltaairlines@t.delta.com", 1789700000)  # sent 2026-09-18
    f = pk.get("flights", [])
    check("BOS→SFO" in bi["text"], "the HTML arrow entity becomes an arrow in the text", bi["text"][:200])
    check(pk.get("parsed") is True and pk.get("readBy") == "Delta parser" and len(f) == 1 and f[0]["flight_number"] == "DL 1390"
          and f[0]["dep_iata"] == "BOS" and f[0]["arr_iata"] == "SFO" and f[0]["dep_local"] == "2026-09-23T19:05"
          and f[0]["arr_local"] == "2026-09-23T22:33" and f[0]["confirmation"] == "WQ7RPL",
          "Delta Trip Details: one leg, boarding time ignored, year from the email", json.dumps(pk)[:400])
    two = [dict(num="DL2201", board="5:40 AM", dep_t="6:00 AM", dur="1h 50m", arr_date="Mon, Jan 11", arr_t="7:50 AM", dep="LGA", arr="ATL"),
           dict(num="DL 2457", board="9:05 AM", dep_t="9:25 AM", dur="2h 40m", arr_date="Mon, Jan 11", arr_t="10:05 AM", dep="ATL", arr="AUS",
                dep_date="Mon, Jan 11")]
    _, pk2 = run_build_and_parse(w, delta_text(two, header="Monday, January 11", route="LGA&rarr;AUS"), "Your LGA > AUS Trip Details",
                                 "deltaairlines@t.delta.com", 1798500000)  # sent 2026-12-28
    f2 = pk2.get("flights", [])
    check(len(f2) == 2 and [x["flight_number"] for x in f2] == ["DL 2201", "DL 2457"] and [x["dep_iata"] + x["arr_iata"] for x in f2] == ["LGAATL", "ATLAUS"],
          "Delta multi-leg: each leg read", json.dumps(f2)[:400])
    check(len(f2) == 2 and f2[0]["dep_local"] == "2027-01-11T06:00" and f2[1]["arr_local"] == "2027-01-11T10:05",
          "Delta: a January flight in a December email rolls to next year", json.dumps(f2)[:300])
    plan, _ = run(code_of(w, "Plan Flights"), nodes={"Build Extraction Input": [{"key": "k", "subject": "s"}], "Parse Known Formats": [pk2]}, inp=[pk2])
    check(len(plan[0]["flights"]) == 2 and not plan[0]["unreadable"], "Delta legs pass the deterministic checks", json.dumps(plan[0]["unreadable"]))


def test_ai_only_as_fallback():
    w = wf()
    C = w["connections"]
    nxt = lambda a, o=0: [x["node"] for x in C[a]["main"][o]]
    check(nxt("Build Extraction Input") == ["Parse Known Formats"] and nxt("Parse Known Formats") == ["Read By Code?"]
          and nxt("Read By Code?", 0) == ["Plan Flights"] and nxt("Read By Code?", 1) == ["Extract Flights"] and nxt("Extract Flights") == ["Plan Flights"],
          "the AI extractor is only on the 'not read by code' branch")
    cond = next(n for n in w["nodes"] if n["name"] == "Read By Code?")["parameters"]["conditions"]["conditions"][0]["leftValue"]
    check(cond == "={{ $json.parsed === true }}", "Read By Code? tests the parser's flag", cond)
    _, pk = run_build_and_parse(w, amex_html([AMEX_OUT]), "Confirmed: your trip to Lisbon", "americanexpress@welcome.americanexpress.com", 1795000000)
    check(pk["parsed"] is True, "a matching Amex email takes the code branch, so the AI node is not reached")
    _, pk = run_build_and_parse(w, "<p>Your United itinerary: UA 9123 EWR to DEN, Jan 5, 8:00 AM</p>", "Your United itinerary",
                                "unitedairlines@united.com", 1798500000)
    check(pk["parsed"] is False and pk["readBy"] == "AI", "another airline's email goes to the AI fallback", pk)
    _, pk = run_build_and_parse(w, amex_html([AMEX_OUT]), "Cancelled: your trip to Lisbon", "americanexpress@welcome.americanexpress.com", 1795000000)
    check(pk["parsed"] is False, "a cancellation or change is left to the AI (it classifies the email)", pk)
    plan, _ = run(code_of(w, "Plan Flights"), nodes={"Build Extraction Input": [{"key": "k", "subject": "s"}], "Parse Known Formats": [{"parsed": False, "readBy": "AI"}]},
                  inp=[{"output": {"email_kind": "booking", "flights": [leg("UA 9123", "EWR", "DEN", "2027-01-05T08:00", "2027-01-05T10:15")]}}])
    check(plan[0]["readBy"] == "AI" and len(plan[0]["flights"]) == 1, "the AI branch's output is validated the same way", json.dumps(plan[0])[:200])


# ---- Second revision (12/29): Chase Travel flights, Marriott and Soho House stays, Airbnb via the AI ----
def chase_html(blocks, conf="RQ4TZM"):
    parts = ["<p>Travel Reservation Center</p><p>Flight | $412.50</p><p>%s</p><p>Airline confirmation: %s</p>" % (blocks[0]["window"], conf)]
    for b in blocks:
        parts.append("<p>%s (%s)</p><p>%s (%s)</p><p>%s</p><p>%s</p><p>%s</p><p>%s</p><p>%s</p><p>%s</p><p>%s</p><p>%s</p><p>%s | Airbus A321</p>%s"
                     % (b["dcity"], b["dep"], b["acity"], b["arr"], b["label"], b["date"], b["dt"], b["dep"], b["at"], b["arr"], b["dur"],
                        b["airline"], b["num"], ("<p>operated by %s</p>" % b["op"]) if b.get("op") else ""))
    return "".join(parts)


CH_OUT = dict(window="Mon, Apr 05, 2027 - Fri, Apr 09, 2027", dcity="New York", dep="JFK", acity="Mexico City", arr="MEX", label="Depart:",
              date="Mon, Apr 05, 2027", dt="08:10 am", at="11:45 am", dur="5h 35m", airline="Delta Air Lines", num="DL 9611", op="AEROMEXICO")
CH_BACK = dict(window=CH_OUT["window"], dcity="Mexico City", dep="MEX", acity="New York", arr="JFK", label="Return:", date="Fri, Apr 09, 2027",
               dt="01:20 pm", at="07:05 pm", dur="4h 45m", airline="Delta Air Lines", num="DL 9612")


def marriott_html(kind="Confirmation", hotel="The Test Grand Hotel", nights=("Tuesday, May 18, 2027", "Friday, May 21, 2027"),
                  address="1200 Example Avenue Austin, Texas 78701 USA", conf="81234567"):
    return ("<p>Thank you for choosing %s.</p><p>%s</p><p>Check-In: | %s | 04:00 PM</p><p>Check-Out: | %s | 12:00 PM</p>"
            "<p>Confirmation Number: %s</p><p>Guest: Test Traveler</p>") % (hotel, address, nights[0], nights[1], conf), \
        "Reservation %s #%s for %s" % (kind, conf, hotel)


def soho_html(house="Test Street Townhouse", nights=("Saturday, October 10, 2026 after 15:00 (3:00 PM)", "Saturday, October 17, 2026 before 12:00 (12:00 PM)"),
              address="12 Example Lane, London, United Kingdom +44 20 0000 0000", code="TSTH-4471"):
    return ("<p>Booking confirmation for %s</p><p>Check in | %s</p><p>Check out | %s</p><p>Location | %s</p><p>Reservation number | %s</p>"
            "<p>Guests | Test Traveler</p><p>Address</p><p>%s</p>") % (house, nights[0], nights[1], house, code, address)


def decide_for(w, pk_or_ai, subject, text="(synthetic)", away_values=None, static=None):
    inp = {"key": "k-" + subject[:8], "subject": subject, "url": "u", "text": text}
    known = pk_or_ai if pk_or_ai.get("parsed") else {"parsed": False, "readBy": "AI"}
    plan, _ = run(code_of(w, "Plan Flights"), nodes={"Build Extraction Input": [inp], "Parse Known Formats": [known]},
                  inp=[pk_or_ai if pk_or_ai.get("parsed") else {"output": pk_or_ai["output"]}])
    dec, st = run(code_of(w, "Decide"), nodes={"Plan Flights": plan, "Read Away Tab": [{"values": [AWAY_HEAD] + (away_values or AWAY_BLANK)}]},
                  inp=[{"items": []}], static=static)
    rep, _ = run(code_of(w, "Report"), nodes={"Decide": dec}, inp=[dec[0]])
    return plan[0], dec[0], rep[0]


def test_chase():
    w = wf()
    _, pk = run_build_and_parse(w, chase_html([CH_OUT]), "Travel Reservation Center Trip ID # 9988776", "donotreply@chasetravel.com", 1798500000)
    f = pk.get("flights", [])
    check(pk.get("readBy") == "Chase Travel parser" and len(f) == 1 and f[0]["flight_number"] == "DL 9611" and f[0]["dep_iata"] == "JFK"
          and f[0]["arr_iata"] == "MEX" and f[0]["dep_local"] == "2027-04-05T08:10" and f[0]["arr_local"] == "2027-04-05T11:45"
          and f[0]["operated_by"] == "Aeromexico" and f[0]["confirmation"] == "RQ4TZM" and f[0]["airline"] == "Delta Air Lines",
          "Chase Travel one-way read by code (lower-case am/pm, operated by)", json.dumps(pk)[:400])
    _, pk = run_build_and_parse(w, chase_html([CH_OUT, CH_BACK]), "Travel Reservation Center Trip ID # 9988777", "donotreply@chasetravel.com", 1798500000)
    f = pk.get("flights", [])
    check(len(f) == 2 and f[1]["dep_iata"] == "MEX" and f[1]["dep_local"] == "2027-04-09T13:20" and f[1]["arr_local"] == "2027-04-09T19:05",
          "Chase Travel round trip: the Return: block is a second leg", json.dumps(f)[:300])
    plan, d, _ = decide_for(w, pk, "Travel Reservation Center Trip ID # 9988777")
    check(len(d["creates"]) == 2 and d["away"] and d["away"][0]["values"][4] == "America/Mexico_City", "Chase trip: flights added and an Away row proposed", json.dumps(d["away"]))
    _, pk = run_build_and_parse(w, "<p>Travel Reservation Center</p><p>Hotel | $812.00</p><p>The Example Inn, 2 nights</p>",
                                "Travel Reservation Center Trip ID # 9988778", "donotreply@chasetravel.com", 1798500000)
    check(pk["parsed"] is False, "a Chase Travel hotel booking goes to the AI fallback")


def test_marriott():
    w = wf()
    html, subj = marriott_html()
    _, pk = run_build_and_parse(w, html, subj, "reservations@res-marriott.com", 1798500000)
    s = (pk.get("stays") or [{}])[0]
    check(pk.get("readBy") == "Marriott parser" and pk["email_kind"] == "booking" and s.get("hotel") == "The Test Grand Hotel"
          and s.get("check_in") == "2027-05-18" and s.get("check_out") == "2027-05-21" and s.get("confirmation") == "81234567"
          and "Austin, Texas" in s.get("address", ""), "Marriott confirmation read by code (multi-night, address, confirmation)", json.dumps(pk)[:400])
    plan, d, rep = decide_for(w, pk, subj)
    a = (d["away"] or [{}])[0]
    check(not d["creates"] and a.get("values", [None] * 5)[:5] == ["Stay: The Test Grand Hotel 5/18–5/21 (from email)", "2027-05-18", "2027-05-21", "working", "America/Chicago"]
          and a["values"][8] is False and "81234567" in a["values"][9], "a stay proposes an Away row (zone from the state), no calendar event", json.dumps(d["away"]))
    html, subj = marriott_html(kind="Cancellation")
    _, pk = run_build_and_parse(w, html, subj, "reservations@res-marriott.com", 1798500000)
    rows = [["Stay: The Test Grand Hotel 5/18–5/21 (from email)", "2027-05-18", "2027-05-21", "working", "America/Chicago", "", "", "", "FALSE",
             "Proposed by [C9] stay The Test Grand Hotel, confirmation 81234567."]]
    _, d, rep = decide_for(w, pk, subj, away_values=rows)
    check(pk["email_kind"] == "cancellation" and d["away"] is None and "Away row 2" in rep["text"] and "may no longer apply" in rep["text"],
          "Marriott cancellation: the sheet is not edited, Kendra told which row may no longer apply", rep["text"])
    _, pk = run_build_and_parse(w, "<p>Earn 3x points this winter</p>", "Your Bonvoy winter offer", "marriottbonvoy@email-marriott.com", 1798500000)
    check(pk["parsed"] is True and pk["readBy"] == "ignored sender" and not pk["stays"] and not pk["flights"], "a Marriott Bonvoy promo is ignored")
    since = NOW // 1000 - 3600
    out, _ = run(code_of(w, "Pick New Messages"), nodes={"Travel Senders": [{"domain": "res-marriott.com"}],
                 "Missive Search": [{"conversations": [{"id": "p1", "subject": "Your reservation discount awaits", "last_activity_at": since},
                                                       {"id": "p2", "subject": "Reservation Confirmation #1 for The Test Grand Hotel", "last_activity_at": since,
                                                        "authors": [{"address": "reservations@res-marriott.com"}]},
                                                       {"id": "p3", "subject": "Reservation Confirmation #2 for X", "last_activity_at": since,
                                                        "authors": [{"address": "marriottbonvoy@email-marriott.com"}]}]}]})
    check([o["conversationId"] for o in out] == ["p2"], "per-sender subject rules and the promo sender are filtered before any reading", out)


def test_soho_and_airbnb():
    w = wf()
    _, pk = run_build_and_parse(w, soho_html(), "Your Test Street Townhouse Booking Confirmation", "bedrooms@sohohouse.com", 1798500000)
    s = (pk.get("stays") or [{}])[0]
    check(pk.get("readBy") == "Soho House parser" and s.get("hotel") == "Test Street Townhouse" and s.get("check_in") == "2026-10-10"
          and s.get("check_out") == "2026-10-17" and s.get("confirmation") == "TSTH-4471" and s.get("address", "").startswith("12 Example Lane, London")
          and "+44" not in s.get("address", ""), "Soho House confirmation read by code", json.dumps(pk)[:400])
    _, d, _ = decide_for(w, pk, "Your Test Street Townhouse Booking Confirmation")
    check(d["away"] and d["away"][0]["values"][4] == "Europe/London", "Soho House stay: an Away row in London time", json.dumps(d["away"]))
    since = NOW // 1000 - 3600
    out, _ = run(code_of(w, "Pick New Messages"), nodes={"Travel Senders": [{"domain": "sohohouse.com"}],
                 "Missive Search": [{"conversations": [{"id": "s1", "subject": "Your Up Coming Stay", "last_activity_at": since}]}]})
    check(out == [], "a Soho 'Up Coming Stay' reminder is never picked", out)
    _, pk = run_build_and_parse(w, "<p>We look forward to welcoming you</p>", "Your Up Coming Stay", "info@teststreettownhouse.com", 1798500000)
    check(not pk.get("stays"), "a house's own reminder is not read as a stay by code")
    ai = {"output": {"email_kind": "booking", "flights": [], "stays": [{"hotel": "Sunny Test Flat", "check_in": "2027-06-13", "check_out": "2027-06-20",
                                                                         "city": "Cannes", "country": "France", "confirmation": "HMTEST1"}]}}
    _, d, rep = decide_for(w, ai, "Reservation confirmed - Sunny Test Flat")
    check(d["away"] and d["away"][0]["values"][4] == "Europe/Paris" and "Stay: Sunny Test Flat" in d["away"][0]["values"][0],
          "an Airbnb confirmation, read by the AI fallback, proposes a stay", json.dumps(d["away"]))
    for subj, text in (("Your receipt from Airbnb", "8 nights in Cannes. Reservation change: cancellation"),
                       ("Your refund is on its way", "Refund for Sunny Test Flat")):
        _, d, rep = decide_for(w, ai, subj, text=text)
        check(d["away"] is None, "an Airbnb receipt or refund never proposes a stay: " + subj, json.dumps(d["away"]))
    _, pk = run_build_and_parse(w, "<p>Get 15% off</p>", "Your next trip awaits", "discover@airbnb.com", 1798500000)
    check(pk["readBy"] == "ignored sender", "Airbnb mail from other senders is ignored")


def test_stays_merge_and_ny():
    w = wf()
    rt = [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55"), leg("DL 9102", "CDG", "JFK", "2027-03-20T10:30", "2027-03-20T12:45")]
    ai = {"output": {"email_kind": "booking", "flights": rt, "stays": [{"hotel": "Hotel Test Paris", "check_in": "2027-03-11", "check_out": "2027-03-18",
                                                                          "city": "Paris", "country": "France"}]}}
    _, d, rep = decide_for(w, ai, "Your trip and hotel")
    check(d["away"] and len(d["away"]) == 1 and d["away"][0]["values"][1:3] == ["2027-03-11", "2027-03-20"] and "Hotel Test Paris" in d["away"][0]["values"][9],
          "a stay overlapping the flight trip in the same zone is one Away row", json.dumps(d["away"]))
    prior = [["Trip: Paris 3/11–3/14 (from email)", "2027-03-11", "2027-03-14", "working", "Europe/Paris", "", "", "", "FALSE", "Proposed by [C9] from DL 9101."]]
    html, subj = marriott_html(hotel="Hotel Test Paris", nights=("Thursday, March 11, 2027", "Thursday, March 18, 2027"),
                               address="5 Rue Exemple 75001 Paris, France", conf="77700011")
    _, pk = run_build_and_parse(w, html, subj, "reservations@res-marriott.com", 1798500000)
    _, d, rep = decide_for(w, pk, subj, away_values=prior)
    check(d["away"] and d["away"][0].get("extend") and d["away"][0]["row"] == 2 and d["away"][0]["values"][2] == "2027-03-18"
          and d["away"][0]["values"][0] == "Trip: Paris 3/11–3/18 (from email)" and "extended Away row 2" in rep["text"],
          "a later stay extends C9's still-unticked row instead of adding one", json.dumps(d["away"]))
    ticked = [prior[0][:8] + ["TRUE"] + prior[0][9:]]
    _, d, rep = decide_for(w, pk, subj, away_values=ticked)
    check(d["away"] is None and "left as it is" in rep["text"], "a ticked (confirmed) row is never edited; Kendra is told", rep["text"])
    html, subj = marriott_html(hotel="The Test Midtown", address="10 Example Street New York, New York 10019 USA")
    _, pk = run_build_and_parse(w, html, subj, "reservations@res-marriott.com", 1798500000)
    _, d, rep = decide_for(w, pk, subj)
    check(d["away"] is None and "Eastern zone" in rep["text"], "a stay in New York proposes no Away row", rep["text"])


def test_structure():
    w = wf()
    by = {n["name"]: n for n in w["nodes"]}
    C = w["connections"]
    nxt = lambda a, o=0: [x["node"] for x in C[a]["main"][o]]
    check(w["active"] is False and w["settings"]["errorWorkflow"] == "R13PnWNc00iTwmk7" and w["settings"]["timezone"] == "America/New_York",
          "C9 builds inactive, with S8 and Eastern time")
    trig = [n for n in w["nodes"] if n["type"].endswith("Trigger") or n["type"].endswith(".webhook")]
    check(len(trig) == 2 and by["Missive Travel Rule"]["parameters"]["path"] == "c9b7e2d4-5a16-4f83-8d0c-travelemails01"
          and by["Missive Travel Rule"]["parameters"]["httpMethod"] == "POST"
          and by["Daily Catch-Up 6:30 AM"]["parameters"]["rule"]["interval"] == [{"field": "cronExpression", "expression": "30 6 * * *"}],
          "starts from the Missive rule, plus one catch-up a day (never a short poll)")
    check(nxt("Missive Travel Rule") == nxt("Daily Catch-Up 6:30 AM") == ["Get Calendar Settings"] and nxt("Get Calendar Settings") == ["From Missive Rule?"]
          and nxt("From Missive Rule?", 0) == ["Read Away Tab"] and nxt("From Missive Rule?", 1) == ["Travel Senders"]
          and nxt("Travel Senders") == ["Missive Search"] and nxt("Missive Search") == ["Read Away Tab"],
          "a rule run never searches Missive; only the daily catch-up does")
    check(nxt("Missive Get Messages") == ["Missive Get Full Emails"] and nxt("Missive Get Full Emails") == ["Build Extraction Input"]
          and "/v1/messages/{{" in by["Missive Get Full Emails"]["parameters"]["url"], "the full email is fetched, not the preview")
    check(by["Create Flight Event"]["onError"] == "continueRegularOutput", "a refused duplicate does not stop the run")
    check(nxt("Each Travel Email", 1) == ["Missive Get Messages"] and nxt("Mark Done") == ["Each Travel Email"]
          and by["Each Travel Email"]["parameters"]["batchSize"] == 1, "one email per pass of the loop")
    check(C["Extract Model"]["ai_languageModel"][0][0]["node"] == "Extract Flights" and C["Flights Parser"]["ai_outputParser"][0][0]["node"] == "Extract Flights",
          "the extractor has its model and structured parser")
    check(not any("delete" in json.dumps(n["parameters"]).lower() and n["type"].endswith("httpRequest") for n in w["nodes"])
          and by["Create Flight Event"]["parameters"]["method"] == "POST" and "sendUpdates=none" in by["Create Flight Event"]["parameters"]["url"],
          "C9 never deletes; creates without notifications")
    src = json.dumps(w)
    check("aosAgent" not in src and src.count("aosBufferOwner") == 1 and "if (priv.aosBufferOwner ||" in src,
          "never tags events as holds or C2 buffers (it only reads the buffer tag, to skip buffers)")
    for n in w["nodes"]:
        if n["type"] == "n8n-nodes-base.code":
            p = subprocess.run(["node", "-e", "new Function(require('fs').readFileSync(0,'utf8'))"], input=n["parameters"]["jsCode"], capture_output=True, text=True)
            check(p.returncode == 0, n["name"] + " parses", p.stderr[-200:])
    tmp = tempfile.mkdtemp()
    try:
        path = os.path.join(tmp, "c9.json")
        r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "build-travel-emails.py"), path], capture_output=True, text=True)
        with open(path) as fh:
            built = json.load(fh)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    strip = lambda x: json.dumps({"nodes": sorted(json.dumps({k: v for k, v in n.items() if k not in ("position",)}, sort_keys=True) for n in x["nodes"]),
                                  "c": x["connections"]}, sort_keys=True)
    check(r.returncode == 0 and strip(built) == strip(w), "committed C9 matches a fresh build")


def test_golive_2026_12_30():
    """An unread Away tab, C2's buffers and connections."""
    w = wf()
    legs = [leg("DL 9101", "JFK", "CDG", "2027-03-10T18:30", "2027-03-11T07:55"), leg("DL 9102", "CDG", "JFK", "2027-03-20T10:30", "2027-03-20T12:45")]
    plan, _, _, _ = pipeline(w, "booking", legs)
    for label, read in (("an error", {"error": {"message": "quota"}}), ("no values", {}), ("no header", {"values": [["", ""]]})):
        dec, _ = run(code_of(w, "Decide"), nodes={"Plan Flights": [plan], "Read Away Tab": [read]}, inp=[{"items": []}])
        check(not dec[0]["away"] and "could not read the Away tab" in dec[0]["awayNote"] and len(dec[0]["creates"]) == 2,
              "Away tab not read (%s): no row written, Kendra told, flights still added" % label, json.dumps(dec[0])[:300])
    buf = {"summary": "Buffer: Flight to Paris (DL 9101) (75 to JFK + 150 at airport)", "status": "confirmed",
           "start": {"dateTime": "2027-03-10T14:45:00-05:00"}, "end": {"dateTime": "2027-03-10T18:30:00-05:00"}}
    for b in (buf, dict(buf, summary="DL 9101 travel", extendedProperties={"private": {"aosBufferOwner": "c2-calendar-buffers"}})):
        _, d, _, _ = pipeline(w, "booking", legs[:1], events=[b])
        check(len(d["creates"]) == 1 and not d["moved"], "a C2 buffer is not taken for the flight", json.dumps(d["skipped"]))
    _, d, _, _ = pipeline(w, "booking", [leg("AF 9001", "JFK", "CDG", "2027-06-10T18:00", "2027-06-11T07:30"),
                                         leg("AF 9002", "CDG", "ATH", "2027-06-11T10:00", "2027-06-11T14:15", arr_tz="Europe/Athens"),
                                         leg("DL 9003", "ATH", "JFK", "2027-06-18T11:00", "2027-06-18T15:00", dep_tz="Europe/Athens")])
    v = d["away"]["values"]
    check(v[1:3] == ["2027-06-11", "2027-06-18"] and v[4] == "Europe/Athens" and "Paris" not in v[0],
          "a connection within a day is not the destination", json.dumps(v))


def main():
    for t in (test_golive_2026_12_30, test_round_trip, test_one_way_connection_redeye, test_unknown_and_unreadable, test_duplicates_and_cover,
              test_change_cancel_other, test_pick_and_done, test_missive_rule_start, test_changes_flagged, test_amex_change_notice, test_overlapping_runs, test_amex_parser, test_delta_parser, test_ai_only_as_fallback,
              test_chase, test_marriott, test_soho_and_airbnb, test_stays_merge_and_ny, test_structure):
        try:
            t()
        except Exception as e:
            FAILS.append("%s crashed: %s" % (t.__name__, e))
    print("%d checks passed, %d failed" % (PASSES[0], len(FAILS)))
    for f in FAILS:
        print("FAIL:", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
