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
    created = [{"htmlLink": "https://calendar.google.com/event?eid=test" + str(i), "id": "ev" + str(i)} for i, _ in enumerate(d["creates"])]
    nodes = {"Decide": dec}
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
    check(not d["creates"] and "DL 9101 changed" in rep["text"], "schedule change: nothing written, Kendra told", rep["text"])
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


def test_structure():
    w = wf()
    by = {n["name"]: n for n in w["nodes"]}
    C = w["connections"]
    nxt = lambda a, o=0: [x["node"] for x in C[a]["main"][o]]
    check(w["active"] is False and w["settings"]["errorWorkflow"] == "R13PnWNc00iTwmk7" and w["settings"]["timezone"] == "America/New_York",
          "C9 builds inactive, with S8 and Eastern time")
    check(by["Every 30 Min"]["parameters"]["rule"]["interval"][0] == {"field": "minutes", "minutesInterval": 30}, "runs every 30 minutes")
    check(nxt("Each Travel Email", 1) == ["Missive Get Messages"] and nxt("Mark Done") == ["Each Travel Email"]
          and by["Each Travel Email"]["parameters"]["batchSize"] == 1, "one email per pass of the loop")
    check(C["Extract Model"]["ai_languageModel"][0][0]["node"] == "Extract Flights" and C["Flights Parser"]["ai_outputParser"][0][0]["node"] == "Extract Flights",
          "the extractor has its model and structured parser")
    check(not any("delete" in json.dumps(n["parameters"]).lower() and n["type"].endswith("httpRequest") for n in w["nodes"])
          and by["Create Flight Event"]["parameters"]["method"] == "POST" and "sendUpdates=none" in by["Create Flight Event"]["parameters"]["url"],
          "C9 never deletes; creates without notifications")
    check("aosAgent" not in json.dumps(w) and "aosBufferOwner" not in json.dumps(w), "never tags events as holds or C2 buffers")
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


def main():
    for t in (test_round_trip, test_one_way_connection_redeye, test_unknown_and_unreadable, test_duplicates_and_cover,
              test_change_cancel_other, test_pick_and_done, test_structure):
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
