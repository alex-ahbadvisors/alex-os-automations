#!/usr/bin/env python3
"""test_calendar_rules.py: hermetic tests for [C1], [C2], the [R2c] slot engine
and the [8] brief line (calendar-rules build, 2026-12-16).

The shipped Code-node JavaScript is extracted from the workflow JSON and run,
unmodified, under the system `node` binary with a small mock of the n8n globals
($, $input, $vars, $getWorkflowStaticData). The engine uses Intl only (no Luxon),
so no npm install is needed. No network, no n8n, no calendar.

Run: python3 scripts/tests/test_calendar_rules.py   (exit 0 = all pass)
"""
import copy
import csv
import filecmp
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WF = os.path.join(REPO, "n8n-workflows")
SEED = os.path.join(REPO, "n8n", "calendar-rules", "calendar-rules-seed.csv")
FAILS = []
PASSES = [0]
# C2 can ship as its own PR: without its workflow, the C2 and R2d checks are skipped.
HAS_C2 = os.path.exists(os.path.join(WF, "c2-calendar-buffers.json"))
C2_FILES = ("c2-calendar-buffers.json", "r2d-detect-conflicting-events.json") if HAS_C2 else ()

RUNNER = r"""
const fs = require('fs');
const spec = JSON.parse(fs.readFileSync(0, 'utf8'));
if (spec.now) { const NOW = spec.now; Date.now = () => NOW; }
const nodes = spec.nodes || {};
const ref = name => {
  if (!(name in nodes)) throw new Error("Node '" + name + "' hasn't been executed");
  const arr = nodes[name];
  return { first: () => ({ json: arr[0] }), all: () => arr.map(j => ({ json: j })), item: { json: arr[0] } };
};
const input = spec.input || [];
const $input = { all: () => input.map(j => ({ json: j })), first: () => ({ json: input[0] }), item: { json: input[0] } };
const store = spec.staticData || {};
const fn = new Function('$', '$input', '$vars', '$getWorkflowStaticData', '$json', spec.code);
const out = fn(ref, $input, spec.vars || {}, () => store, input[0] || {});
process.stdout.write(JSON.stringify({ out, staticData: store }));
"""


def check(cond, name, detail=""):
    if cond:
        PASSES[0] += 1
    else:
        FAILS.append(name + (": " + detail if detail else ""))


def load(fname):
    with open(os.path.join(WF, fname), encoding="utf-8") as fh:
        return json.load(fh)


def code_of(wf, name):
    for n in wf["nodes"]:
        if n["name"] == name:
            return n["parameters"]["jsCode"]
    raise KeyError(name)


def run(code, nodes=None, inp=None, vars=None, static=None, now=None):
    spec = {"code": code, "nodes": nodes or {}, "input": inp or [], "vars": vars or {},
            "staticData": static if static is not None else {}, "now": now}
    p = subprocess.run(["node", "-e", RUNNER], input=json.dumps(spec), capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-2000:])
    res = json.loads(p.stdout)
    return res["out"], res["staticData"]


def seed_rows():
    with open(SEED, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def ev(eid, title, start, end, **kw):
    e = {"id": eid, "summary": title, "status": "confirmed",
         "start": {"dateTime": start}, "end": {"dateTime": end}, "htmlLink": "https://cal/" + eid}
    e.update(kw)
    return e


def iso(day, hhmm):
    return "%sT%s:00-05:00" % (day, hhmm)  # December: EST


RULES = seed_rows()


def test_seed():
    check(os.path.getsize(SEED) < 1024 * 1024, "seed under 1 MB")
    ids = [r["rule_id"] for r in RULES]
    check(len(ids) == len(set(ids)), "rule_id unique")
    check("priority" in RULES[0], "priority column present")
    pr = {r["rule_id"]: int(r["priority"]) for r in RULES}
    check(pr["MC-DAILY"] < pr["EUROPE"] < pr["WORK-BLOCK"], "precedence: client > Europe > work block")
    check(max(pr.values()) == pr["WORK-BLOCK"], "work block gives way first")


def test_build_in_sync():
    tmp = tempfile.mkdtemp()
    try:
        r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "build-calendar-workflows.py"),
                            "--src", REPO, "--base", REPO, "--out", tmp], capture_output=True, text=True)
        check(r.returncode == 0, "build script runs", r.stderr[-500:])
        for f in ("c1-calendar-rule-check.json", "r2c-scheduling-draft-assistant.json", "8-daily-brief.json") + C2_FILES:
            same = filecmp.cmp(os.path.join(tmp, "n8n-workflows", f), os.path.join(WF, f), shallow=False)
            check(same, "committed %s matches a fresh rebuild (idempotent, code nodes in sync)" % f)
    finally:
        shutil.rmtree(tmp)


def test_node_syntax():
    for f in ("c1-calendar-rule-check.json", "r2c-scheduling-draft-assistant.json") + C2_FILES[:1]:
        for n in load(f)["nodes"]:
            if n["type"] == "n8n-nodes-base.code":
                p = subprocess.run(["node", "-e", "new Function(require('fs').readFileSync(0,'utf8'))"],
                                   input=n["parameters"]["jsCode"], capture_output=True, text=True)
                check(p.returncode == 0, "%s / %s parses" % (f, n["name"]), p.stderr[-300:])


def test_structure():
    for f in ("c1-calendar-rule-check.json",) + C2_FILES[:1]:
        wf = load(f)
        check(wf.get("active") is False, f + " ships inactive")
        blob = json.dumps(wf)
        for n in wf["nodes"]:
            if "Langchain" in n["type"] or "lmChat" in n["type"]:
                FAILS.append(f + " has a model node; C1/C2 are deterministic")
            for k, v in (n.get("credentials") or {}).items():
                check(set(v) <= {"id", "name"} and v.get("name"), "%s credential by name only" % n["name"])
        for n in wf["nodes"]:
            for k, v in n["parameters"].items():
                if isinstance(v, str) and "{{" in v:
                    check(v.startswith("="), "%s.%s expression starts with =" % (n["name"], k))
    c2 = load("c2-calendar-buffers.json") if HAS_C2 else {"nodes": [], "connections": {}}
    writers = [n for n in c2["nodes"] if n["type"] == "n8n-nodes-base.httpRequest"
               and n["parameters"]["method"] in ("POST", "PATCH", "DELETE")]
    check(sorted(n["name"] for n in writers) == sorted([
        "Tag Meeting", "Create Buffer", "Mark Buffer Made", "Move Buffer", "Stamp After Move", "Delete Buffer",
        "Stamp After Delete", "Unmark Buffer Made", "Delete Retired Buffer", "Delete Orphan Buffer"]) or not HAS_C2,
        "C2 calendar writers are exactly the ten named",
        str([n["name"] for n in writers]))
    if HAS_C2:
        dry_true = c2["connections"]["Dry Run?"]["main"][0][0]["node"]
        check(dry_true == "DM Kendra (Dry Run)", "C2 dry-run branch only DMs")
    c1 = load("c1-calendar-rule-check.json")
    check(not any(n["type"] == "n8n-nodes-base.httpRequest" or
                  (n["type"] == "n8n-nodes-base.googleCalendar" and n["parameters"].get("operation") != "getAll")
                  for n in c1["nodes"]), "C1 is read-only (no calendar writes)")
    dm = [n for n in c1["nodes"] if n["type"] == "n8n-nodes-base.slack"][0]
    check(dm["parameters"]["user"]["value"] == "U09M2QMJACF", "C1 DMs Kendra")
    r2c = load("r2c-scheduling-draft-assistant.json")
    check(r2c["connections"]["Aggregate Busy Events"]["main"][0][0]["node"] == "Get Calendar Rules", "R2c reads rules before slots")
    schema = json.loads([n for n in r2c["nodes"] if n["name"] == "Extract Parser"][0]["parameters"]["inputSchema"])
    check("Meeting type" in schema["properties"], "R2c extract returns a meeting type")
    brief = load("8-daily-brief.json")
    check(brief["connections"]["Format Calendar"]["main"][0][0]["node"] == "Calendar Rule Line", "[8] calls C1 before the merge")
    asm = code_of(brief, "Deterministic Assembly")
    check(asm.count("Calendar rule line (from [C1])") == 1, "[8] brief line inserted once")
    check("Reclaim Block Titles" in json.dumps(brief), "[8] Reclaim references untouched (follow-up PR)")


# ------------------------------------------------------------------ C1
def c1_check(events, trig_events, static=None):
    wf = load("c1-calendar-rule-check.json")
    norm, _ = run(code_of(wf, "Normalize Trigger"), inp=trig_events)
    out, st = run(code_of(wf, "Check Rules"),
                  nodes={"Normalize Trigger": [norm[0]["json"]], "Get Calendar Rules": RULES},
                  inp=events, static=static)
    return norm[0]["json"], out, st


def test_c1_monday_readout():
    # Acceptance: a "Readout" on a Monday with no buffer -> one DM naming the rule.
    day = "2026-12-21"  # Monday
    prior = ev("p1", "AHB | Prep sync", iso(day, "12:00"), iso(day, "13:00"))
    readout = ev("r1", "Test Readout", iso(day, "13:00"), iso(day, "14:00"))
    norm, out, st = c1_check([prior, readout], [readout])
    check(norm["process"] is True, "C1 processes a timed readout")
    check(len(out) == 1, "C1 Monday readout -> exactly one DM", str(len(out)))
    if out:
        t = out[0]["json"]["text"]
        check("[READOUT]" in t and "on a Mon" in t, "DM names the READOUT day rule", t)
        check("30 min clear before" in t, "DM names the missing 30-min buffer", t)
        check("Fix:" in t, "DM carries a suggested fix")
    _, again, _ = c1_check([prior, readout], [readout], static=st)
    check(len(again) == 0, "C1 does not repeat the same flag")


def test_c1_real_week():
    # 12/16 and 12/17 as they were on the calendar (titles from the live pull).
    d16, d17 = "2026-12-16", "2026-12-17"
    week = [
        ev("a", "W: Work Block 1", iso(d17, "08:00"), iso(d17, "08:30")),
        ev("b", "FW: P+ Daily Connect", iso(d17, "09:00"), iso(d17, "09:30")),
        ev("c", "[MCM RevOps] Weekly catchup", iso(d17, "11:00"), iso(d17, "11:30")),
        ev("d", "😎 Decompress", iso(d17, "11:30"), iso(d17, "11:40")),
        ev("e", "Market Sizing: Readouts (Alex | Todd | JP | Hunter)", iso(d17, "13:00"), iso(d17, "14:00")),
        ev("f", "😎 Decompress", iso(d17, "14:00"), iso(d17, "14:10")),
        ev("g", "P: ALEX TIME", iso(d17, "14:30"), iso(d17, "15:30")),
        ev("h", "AHB | Calendar Management", iso(d16, "11:30"), iso(d16, "12:30")),
        ev("i", "🚌 Travel", iso(d16, "12:45"), iso(d16, "13:15")),
        ev("j", "🌮 Lunch/Nosh: AHB + BH", iso(d16, "13:15"), iso(d16, "14:15"), location="Avra 48th Street"),
        ev("k", "P: ALEX TIME", iso(d16, "15:00"), iso(d16, "16:00")),
    ]
    _, out, _ = c1_check(week, [week[4]])
    check(len(out) == 0, "Prodege readout 12/17 passes (90 before, 30 after)",
          json.dumps([o["json"]["text"] for o in out]))
    _, out, _ = c1_check(week, [week[9]])
    texts = " ".join(o["json"]["text"] for o in out)
    check("ALEX TIME" in texts and "[LUNCH]" in texts, "12/16 lunch + Alex Time flagged (B11)", texts)
    check("clear before" not in texts, "Reclaim Travel is not an intruder", texts)


def test_c1_skips():
    buf = ev("x", "Buffer: Lunch", iso("2026-12-21", "12:00"), iso("2026-12-21", "12:30"),
             extendedProperties={"private": {"aosBufferOwner": "c2-calendar-buffers", "aosBufferParent": "y"}})
    allday = {"id": "z", "summary": "Readout day", "start": {"date": "2026-12-21"}, "end": {"date": "2026-12-22"}}
    norm, out, _ = c1_check([buf], [buf, allday])
    check(norm["process"] is False, "C1 skips its own buffers and all-day events")


def test_c1_mixed_day_and_gap():
    d = "2026-12-22"  # Tuesday
    evs = [ev("r", "Acme Readout", iso(d, "10:00"), iso(d, "11:00")),
           ev("k", "Beta Kickoff", iso(d, "11:30"), iso(d, "12:30")),
           ev("b", "BD call with Sam", iso(d, "15:00"), iso(d, "15:30"))]
    _, out, _ = c1_check(evs, [evs[2]])
    t = " ".join(o["json"]["text"] for o in out)
    check("mixes client work" in t, "client + BD on one day flagged (D4)", t)
    check("on a Tue" in t and "[BD]" in t, "BD on a Tuesday flagged (D3)", t)
    _, out, _ = c1_check(evs, [evs[1]])
    t = " ".join(o["json"]["text"] for o in out)
    check("30 min apart" in t, "two important meetings 30 min apart flagged (B3)", t)


def test_c1_work_block_yields():
    d = "2026-12-23"  # Wednesday
    evs = [ev("w", "W: Work Block 2", iso(d, "08:30"), iso(d, "09:00")),
           ev("r", "Client Readout", iso(d, "09:00"), iso(d, "10:00"))]
    _, out, _ = c1_check(evs, [evs[1]])
    check(len(out) == 0, "work block before a readout is not a buffer break (gives way)",
          json.dumps([o["json"]["text"] for o in out]))


def test_c1_brief_line():
    wf = load("c1-calendar-rule-check.json")
    d = "2026-12-21"
    evs = [ev("p", "Sync", iso(d, "12:00"), iso(d, "13:00")), ev("r", "Test Readout", iso(d, "13:00"), iso(d, "14:00"))]
    out, _ = run(code_of(wf, "Brief Line"), nodes={"Get Calendar Rules (Brief)": RULES}, inp=evs)
    line = out[0]["json"]["line"]
    check(line.startswith("Calendar: 1 rule break in the next 7 days"), "brief line counts events", line)
    out, _ = run(code_of(wf, "Brief Line"), nodes={"Get Calendar Rules (Brief)": RULES}, inp=[])
    check(out[0]["json"]["line"] == "Calendar: no rule breaks in the next 7 days.", "brief line when clean")
    out, _ = run(code_of(wf, "Brief Line"), nodes={"Get Calendar Rules (Brief)": [{}]}, inp=evs)
    check("unavailable" in out[0]["json"]["line"], "brief line says unavailable when the table is empty")


# ------------------------------------------------------------------ C2
# C2 runs on a fixed clock before every fixture date, so the suite does not change
# with the day it runs (past meetings are skipped, S43; dry-run memory expires).
C2_NOW = 1797238800000  # 2026-12-14T09:00:00Z


def c2_plan(trigger_items, nearby, existing_resp, vars=None, static=None, fresh=None, now=None):
    wf = load("c2-calendar-buffers.json")
    norm, _ = run(code_of(wf, "Normalize Trigger"), inp=trigger_items)
    normj = [n["json"] for n in norm]
    out, st = run(code_of(wf, "Plan Buffers"),
                  nodes={"Normalize Trigger": normj, "Get Calendar Rules": RULES,
                         "Find Existing Buffers": existing_resp or [{"items": []} for _ in normj],
                         "Get Meeting": fresh if fresh is not None else [n["parent"] for n in normj]},
                  inp=nearby, vars=vars, static=static, now=C2_NOW if now is None else now)
    return out[0]["json"], st


def test_c2_dry_run_lunch():
    d = "2026-12-22"
    lunch = ev("L1", "Test Lunch", iso(d, "12:30"), iso(d, "13:30"))
    plan, st = c2_plan([lunch], [lunch], None, vars={})
    check(plan["dryRun"] is True, "C2 is dry run when the variable is unset")
    ops = [(a["op"], a["line"]) for a in plan["actions"]]
    check(len(ops) == 2 and all(o == "create" for o, _ in ops), "dry run lists two buffers for a lunch", str(ops))
    txt = plan["dmText"]
    check("12:00 PM–12:30 PM (30 min)" in txt and "1:30 PM–2:15 PM (45 min)" in txt,
          "lunch buffers are 30 before and 45 after", txt)
    check("Nothing was written" in txt, "dry-run DM says nothing was written")
    plan2, st = c2_plan([lunch], [lunch], None, vars={}, static=st)
    check(plan2["anyChanges"] is False, "unchanged lunch -> no second DM")
    moved = ev("L1", "Test Lunch", iso(d, "13:00"), iso(d, "14:00"))
    plan3, st = c2_plan([moved], [moved], None, vars={}, static=st)
    check([a["op"] for a in plan3["actions"]] == ["move", "move"], "moved lunch -> two buffer moves")
    gone = dict(moved, status="cancelled")
    plan4, st = c2_plan([gone], [], None, vars={}, static=st)
    check([a["op"] for a in plan4["actions"]] == ["retire", "retire"], "deleted lunch -> both buffers retired",
          str(plan4["actions"]))
    check("remove before buffer" in plan4["dmText"] and "remove after buffer" in plan4["dmText"],
          "removal DM lists both buffers", plan4["dmText"])
    plan5, _ = c2_plan([lunch], [lunch], None, vars={"Calendar_Buffers_Dry_Run": "false"}, static={})
    check(plan5["dryRun"] is False, "the word false turns dry run off")
    for v in ("False", " false", "FALSE"):
        p_, _ = c2_plan([lunch], [lunch], None, vars={"Calendar_Buffers_Dry_Run": v}, static={})
        check(p_["dryRun"] is True, "only exactly 'false' goes live (%r stays dry)" % v)
    plan6, _ = c2_plan([lunch], [lunch], None, vars={"Calendar_Buffers_Dry_Run": "no"}, static={})
    check(plan6["dryRun"] is True, "anything else keeps dry run on")


def test_c2_live_never_touches_foreign_events():
    d = "2026-12-22"
    lunch = ev("L2", "Client Lunch", iso(d, "12:30"), iso(d, "13:30"))
    foreign = ev("F1", "Buffer: Client Lunch", iso(d, "12:00"), iso(d, "12:30"))  # same title, no marker
    other_parent = ev("F2", "Buffer: Other", iso(d, "13:30"), iso(d, "14:15"), extendedProperties={"private": {
        "aosBufferOwner": "c2-calendar-buffers", "aosBufferParent": "SOMEONE-ELSE", "aosBufferSide": "after"}})
    mine_old = ev("B1", "Buffer: Client Lunch", iso(d, "11:45"), iso(d, "12:15"), extendedProperties={"private": {
        "aosBufferOwner": "c2-calendar-buffers", "aosBufferParent": "L2", "aosBufferSide": "before"}})
    plan, _ = c2_plan([lunch], [lunch], [{"items": [foreign, other_parent, mine_old]}],
                      vars={"Calendar_Buffers_Dry_Run": "false"}, static={})
    touched = {a["bufferId"] for a in plan["actions"] if a["bufferId"]}
    check(touched == {"B1"}, "live mode moves only its own marked buffer", str(plan["actions"]))
    check(set(plan["refused"]) == {"F1", "F2"}, "foreign events are refused, not touched")
    create = [a for a in plan["actions"] if a["op"] == "create"][0]
    priv = create["body"]["extendedProperties"]["private"]
    check(priv == {"aosBufferOwner": "c2-calendar-buffers", "aosBufferParent": "L2", "aosBufferSide": "after"},
          "created buffer is linked to its parent")
    check(create["body"]["transparency"] == "opaque" and create["body"]["summary"] == "Buffer: Client Lunch",
          "buffer is busy and titled Buffer: <event>")
    check("id" not in create["body"], "create leaves the buffer id to Google")
    mv = [a for a in plan["actions"] if a["op"] == "move"][0]
    check("id" not in mv["body"], "move body does not try to change the event id")
    c2 = load("c2-calendar-buffers.json")
    cb = [n for n in c2["nodes"] if n["name"] == "Create Buffer"][0]
    check(cb.get("onError") == "continueErrorOutput" and
          [c["node"] for c in c2["connections"]["Create Buffer"]["main"][1]] == ["DM Kendra (Create Buffer Failed)"],
          "a failed create is reported to Kendra, never swallowed")


def test_c2_trims_and_skips():
    d = "2026-12-22"
    lunch = ev("L3", "Lunch with Pat", iso(d, "12:30"), iso(d, "13:30"))
    before = ev("m", "Client call", iso(d, "11:30"), iso(d, "12:15"))
    plan, _ = c2_plan([lunch], [lunch, before], None, vars={}, static={})
    t = plan["dmText"]
    check("12:15 PM–12:30 PM (15 min)" in t and "shortened" in t, "buffer trimmed to the free gap", t)
    readonly = ev("q", "Team check-in", iso(d, "10:00"), iso(d, "10:30"))
    plan, _ = c2_plan([readonly], [readonly], None, vars={}, static={})
    check(plan["anyChanges"] is False, "types without creates_buffers get no buffers")
    buf = ev("bb", "Buffer: Lunch", iso(d, "12:00"), iso(d, "12:30"), extendedProperties={"private": {
        "aosBufferOwner": "c2-calendar-buffers", "aosBufferParent": "L3", "aosBufferSide": "before"}})
    wf = load("c2-calendar-buffers.json")
    norm, _ = run(code_of(wf, "Normalize Trigger"), inp=[buf])
    check(norm == [], "C2 ignores triggers from its own buffers")


# ------------------------------------------------------------------ R2c
NOW_MS = 1797436800000  # 2026-12-16T15:00:00Z = Wed 10:00 ET


def r2c(meeting_type, busy, sender_known=True, europe=False, duration=30, all_slots=False):
    wf = load("r2c-scheduling-draft-assistant.json")
    msgs = [{"from_field": {"address": "someone@example.com"}}]
    if sender_known:
        msgs.append({"from_field": {"address": "kendra@ahbadvisors.com"}})
    nodes = {
        "Search Window Fields": [{"durationMinutes": duration, "searchStartDate": "2026-12-16", "searchEndDate": "2026-12-30"}],
        "Extract with AI": [{"output": {"Meeting type": meeting_type, "Counterpart in Europe": europe}}],
        "Missive Get Conversation Messages": [{"messages": msgs}],
        "Aggregate Busy Events": [{"data": busy}],
        "Get Calendar Rules": RULES,
    }
    code = code_of(wf, "Slot Engine (Code)")
    if all_slots:  # test-only: return every candidate the engine would accept, not just the 3 offered
        assert "picked.slice(0, 3).map" in code
        code = code.replace("picked.slice(0, 3).map", "candidates.map")
    out, _ = run(code, nodes=nodes, inp=RULES, now=NOW_MS)
    return out[0]["json"]


def test_r2c():
    o = r2c("other", [], sender_known=False)
    days = [s["Date"].split(",")[0] for s in o["slots"]]
    check(o["meetingType"] == "intro", "unknown sender with no type -> intro")
    check(len(days) == 3 and set(days) == {"Friday"}, "unknown inbound offered Friday times first", str(days))
    o = r2c("readout", [], duration=60)
    days = [s["Date"].split(",")[0] for s in o["slots"]]
    check(set(days) <= {"Tuesday", "Wednesday", "Thursday"} and len(days) == 3, "readout offered Tue-Thu", str(days))
    o = r2c("bd", [])
    days = [s["Date"].split(",")[0] for s in o["slots"]]
    check(days and days[0] == "Friday" and set(days) <= {"Monday", "Friday"}, "BD offered Fri, then Mon", str(days))
    daily = []
    for d in ("2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24", "2026-12-28", "2026-12-29", "2026-12-30"):
        daily.append(ev("mc" + d, "FW: P+ Daily Connect", iso(d, "09:00"), iso(d, "09:30")))
        daily.append(ev("wb" + d, "W: Work Block 2", iso(d, "08:30"), iso(d, "09:00")))
    o = r2c("other", daily, europe=True)
    starts = [s["Start"] for s in o["slots"]]
    check(starts and starts[0] == "8:30 AM ET", "Europe: 8:30 offered when the Mastercard daily holds 9:00 (work block gives way)", str(starts))
    o = r2c("other", [], sender_known=True)
    check(o["meetingType"] == "other" and o["slotCount"] == 3, "known sender, no type -> old weekday grid")
    check(all(10 <= int(s["Start"].split(":")[0]) % 12 + (12 if "PM" in s["Start"] and not s["Start"].startswith("12") else 0) < 18
              for s in o["slots"]), "default window stays 10-6", str([s["Start"] for s in o["slots"]]))
    for k in ("slots", "proposedTimesText", "slotCount", "enoughSlots", "durationMinutes", "summaryForEA"):
        check(k in o, "R2c output keeps field " + k)
    d = "2026-12-18"
    lunch = [ev("L", "Lunch with Bo", iso(d, "12:00"), iso(d, "13:00"))]
    o = r2c("intro", lunch)
    for s in o["slots"]:
        if s["Date"].startswith("Friday, December 18"):
            check(not ("11:" in s["Start"] and "AM" in s["Start"] and s["Start"].startswith("11:30")),
                  "slot respects the lunch's 30-min before buffer", s["Start"])


def test_review_fixes():
    # Reclaim filter: exact strings only; a meeting that mentions Reclaim stays busy.
    d = "2026-12-18"
    mention = ev("rm", "Pitch: Acme", iso(d, "10:00"), iso(d, "11:00"),
                 description="Booked via reclaim.ai scheduling link")
    o = r2c("intro", [mention])
    check(not any(s["Date"].startswith("Friday, December 18") and s["Start"] in ("10:00 AM ET", "10:30 AM ET")
                  for s in o["slots"]), "a meeting mentioning Reclaim still blocks its slot", str(o["slots"]))
    # Old 15-minute pad around unclassified and non-strict events.
    chk = ev("ck", "Acme check-in", iso(d, "10:30"), iso(d, "11:00"))
    o = r2c("intro", [chk])
    check(not any(s["Date"].startswith("Friday, December 18") and s["Start"] in ("10:00 AM ET", "11:00 AM ET")
                  for s in o["slots"]), "non-strict events keep the 15-min pad", str(o["slots"]))
    # Missing thread must not default to Intro.
    wf = load("r2c-scheduling-draft-assistant.json")
    nodes = {"Search Window Fields": [{"durationMinutes": 30, "searchStartDate": "2026-12-16", "searchEndDate": "2026-12-30"}],
             "Extract with AI": [{"output": {"Meeting type": "other"}}],
             "Aggregate Busy Events": [{"data": []}], "Get Calendar Rules": RULES}
    out, _ = run(code_of(wf, "Slot Engine (Code)"), nodes=nodes, inp=RULES, now=NOW_MS)
    check(out[0]["json"]["meetingType"] == "other" and out[0]["json"]["threadRead"] is False,
          "no thread read -> not treated as unknown inbound")
    out, _ = run(code_of(wf, "Slot Engine (Code)"), nodes=dict(nodes, **{"Get Calendar Rules": [{}]}), inp=[], now=NOW_MS)
    check(out[0]["json"]["slotCount"] == 3, "empty rules table -> default grid still offers 3 times")
    r = [n for n in wf["nodes"] if n["name"] == "Get Calendar Rules"][0]
    check(r.get("onError") == "continueRegularOutput", "R2c rules read falls through on error")
    bad = dict(nodes); bad["Search Window Fields"] = [{"durationMinutes": 30, "searchStartDate": "2026-13-45", "searchEndDate": "2026-12-30"}]
    out, _ = run(code_of(wf, "Slot Engine (Code)"), nodes=bad, inp=RULES, now=NOW_MS)
    check(out[0]["json"]["searchStartResolved"] == "2026-12-16", "impossible dates are repaired to today")
    if not HAS_C2:
        return
    # R2d ignores C2 buffers (patched only with C2).
    r2d = load("r2d-detect-conflicting-events.json")
    buf = ev("bb", "Buffer: Lunch", iso(d, "12:00"), iso(d, "12:30"), extendedProperties={"private": {
        "aosBufferOwner": "c2-calendar-buffers", "aosBufferParent": "x", "aosBufferSide": "before"}})
    out, _ = run(code_of(r2d, "Normalize Trigger"), inp=[buf])
    check(out["json"]["processTrigger"] is False if isinstance(out, dict) else out[0]["json"]["processTrigger"] is False,
          "R2d skips a C2 buffer as the trigger")
    comp = code_of(r2d, "Compute Conflicts")
    check(comp.count("aosBufferOwner === 'c2-calendar-buffers') continue;") == 1, "R2d never counts a buffer as a conflict")
    meeting = ev("mm", "Client call", iso(d, "12:00"), iso(d, "12:30"))
    real = ev("rr", "Other call", iso(d, "12:15"), iso(d, "12:45"))
    ctx = {"trigId": "mm", "trigTitle": "Client call", "trigStartRaw": iso(d, "12:00"), "trigEndRaw": iso(d, "12:30"), "processTrigger": True}
    out, _ = run(comp, nodes={"Normalize Trigger": [ctx]}, inp=[buf, real, meeting])
    blob = json.dumps(out)
    check("Other call" in blob and "Buffer: Lunch" not in blob, "R2d still reports real conflicts, not buffers", blob[:300])


def test_preclose_round1():
    """Pre-close round 1: rule minimum length in R2c."""
    # The round-1 C2 buffer-id generation checks were replaced in round 4 (test_preclose_round4).
    # R2c: a 30-minute ask for a lunch is booked for the rule's full hour.
    o = r2c("lunch", [], duration=30)
    lens = [(_dt(s["endISO"]) - _dt(s["startISO"])) for s in o["slots"]]
    check(o["durationMinutes"] == 60, "lunch asked at 30 min resolves to the 60-min rule", str(o["durationMinutes"]))
    check(len(lens) == 3 and all(x == 3600 for x in lens), "every lunch slot is a full hour", str(lens))
    check("asked 30" in o["ruleNote"], "rule note says the length was raised", o["ruleNote"])
    o = r2c("lunch", [], duration=90)
    check(o["durationMinutes"] == 90, "a longer ask than the rule minimum is kept")
    o = r2c("other", [], duration=30)
    check(o["durationMinutes"] == 30, "types without a minimum keep the asked length")


def test_preclose_round2():
    """Pre-close round 2: clearances compare as a max, not a sum."""
    days = ("2026-12-17", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24",
            "2026-12-25", "2026-12-28", "2026-12-29", "2026-12-30")
    full = [ev("f" + d, "Client call", iso(d, "07:00"), iso(d, "20:00")) for d in days]
    d = "2026-12-18"
    ok_day = full + [ev("a", "Client call", iso(d, "07:00"), iso(d, "11:00")),
                     ev("b", "Client call", iso(d, "13:15"), iso(d, "20:00"))]
    o = r2c("lunch", ok_day, duration=60)
    starts = [(s["Date"], s["Start"]) for s in o["slots"]]
    check(("Friday, December 18", "11:30 AM ET") in starts,
          "lunch fits 30 min after an ordinary meeting and 45 before the next (max, not sum)", str(starts))
    tight = full + [ev("a", "Client call", iso(d, "07:00"), iso(d, "11:15")),
                    ev("b", "Client call", iso(d, "13:15"), iso(d, "20:00"))]
    o = r2c("lunch", tight, duration=60)
    check(not any(s["Date"].startswith("Friday, December 18") and s["Start"] == "11:30 AM ET" for s in o["slots"]),
          "lunch still needs its own 30 min clear before", str(o["slots"]))
    pad = full + [ev("a", "Client call", iso(d, "07:00"), iso(d, "10:00")),
                  ev("b", "Client call", iso(d, "11:00"), iso(d, "20:00"))]
    o = r2c("other", pad, sender_known=True, duration=30)
    check(not any(s["Date"].startswith("Friday, December 18") for s in o["slots"]),
          "ordinary events keep their 15-min pad when the proposal needs none", str(o["slots"]))

    # The round-2 C2 generation checks were replaced in round 4 (test_preclose_round4).


PARITY_TITLES = {"readout": "Acme readout", "kickoff": "Acme kickoff", "lunch": "Lunch with Pat",
                 "coffee": "Coffee with Pat", "working session": "Working session: Acme",
                 "check-in": "Acme check-in", "bd": "BD call with Neely", "intro": "Intro: Zed",
                 "other": "Call with Acme"}


def parity_calendar():
    evs = []
    for d in ("2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23",
              "2026-12-24", "2026-12-25", "2026-12-28", "2026-12-29", "2026-12-30"):
        evs.append(ev("mc" + d, "FW: P+ Daily Connect", iso(d, "09:00"), iso(d, "09:30")))
        evs.append(ev("wa" + d, "W: Work Block 1", iso(d, "08:30"), iso(d, "09:00")))
        evs.append(ev("wb" + d, "W: Work Block 2", iso(d, "14:00"), iso(d, "15:00")))
    extra = [
        ("k1", "Acme kickoff", "2026-12-17", "10:00", "11:00"), ("at1", "P: ALEX TIME", "2026-12-17", "16:00", "17:00"),
        ("bd1", "BD call with Neely", "2026-12-18", "11:00", "11:30"),
        ("l1", "Lunch with Bo", "2026-12-21", "12:30", "13:30"), ("c1", "Acme check-in", "2026-12-21", "15:00", "15:30"),
        ("r1", "Acme readout", "2026-12-22", "13:00", "14:00"), ("cf1", "Coffee with Pat", "2026-12-22", "10:30", "11:30"),
        ("ws1", "Working session: Acme", "2026-12-23", "11:00", "12:00"), ("at2", "P: ALEX TIME", "2026-12-23", "12:00", "13:00"),
        ("i1", "Intro: Zed", "2026-12-24", "10:00", "10:30"),
        ("r2", "Acme readout", "2026-12-28", "11:00", "12:00"),
        ("cg1", "Coffee", "2026-12-29", "15:00", "15:30"), ("x1", "Client call", "2026-12-30", "10:00", "11:00"),
    ]
    for eid, title, d, a, b in extra:
        kw = {"location": "Gotham, 12 E 12th St"} if eid == "cg1" else {}
        evs.append(ev(eid, title, iso(d, a), iso(d, b), **kw))
    evs.append(ev("tk1", "Prep deck", iso("2026-12-30", "15:30"), iso("2026-12-30", "16:30"),
                  description="Only you can see this Task's event details."))
    return evs


def c1_flags_for(title, cands, events):
    js = code_of(load("c1-calendar-rule-check.json"), "Brief Line").split("// [C1] Brief Line")[0] + """
const rules = crNormalizeRules(%s);
const events = %s;
const out = [];
for (const c of %s) {
  const prop = { id: 'PROP', summary: %s, status: 'confirmed', start: { dateTime: c.startISO }, end: { dateTime: c.endISO }, htmlLink: '' };
  const v = crCheck(events.concat([prop]), rules, { focusId: 'PROP' });
  if (v.length) out.push([c.startISO, v.map(x => x.code + ': ' + x.text)]);
}
return out;""" % (json.dumps(RULES), json.dumps(events), json.dumps(cands), json.dumps(title))
    out, _ = run(js)
    return out


def test_preclose_round3():
    """Pre-close round 3: important-meeting gap in R2c, and C1/R2c parity across the seed rules."""
    cal = parity_calendar()
    o = r2c("readout", cal, duration=60, all_slots=True)
    thu = [s["Start"] for s in o["slots"] if s["Date"].startswith("Thursday, December 17")]
    check("11:30 AM ET" not in thu and "11:00 AM ET" not in thu,
          "readout 30 min after a kickoff is refused (60-min important gap)", str(thu))
    check("12:00 PM ET" in thu, "readout a full hour after the kickoff is still offered", str(thu))
    o = r2c("kickoff", cal, duration=60, all_slots=True)
    mon = [s["Start"] for s in o["slots"] if s["Date"].startswith("Monday, December 28")]
    check("12:30 PM ET" not in mon and "1:00 PM ET" in mon,
          "kickoff after a readout waits for the readout's 60-min gap", str(mon))
    o = r2c("lunch", cal, duration=60, all_slots=True)
    check(not any(s["Date"].startswith(("Thursday, December 17", "Wednesday, December 23")) for s in o["slots"]),
          "lunch never offered on an Alex Time day", str(sorted({s["Date"] for s in o["slots"]})))
    o = r2c("bd", cal, all_slots=True)
    check(not any(s["Date"].startswith("Monday, December 21") or s["Date"].startswith("Monday, December 28")
                  for s in o["slots"]), "BD never offered on a client day", str(sorted({s["Date"] for s in o["slots"]})))
    o = r2c("readout", cal, duration=60, all_slots=True)
    check(not any(s["Date"].startswith("Friday, December 18") for s in o["slots"]),
          "readout never offered on a BD day", str(sorted({s["Date"] for s in o["slots"]})))

    # Parity: every time R2c would accept, for every seed meeting type (and the
    # Europe window), passes C1's checks once booked. C1 must never flag an R2c offer.
    total = 0
    for mtype, title in PARITY_TITLES.items():
        for europe in (False, True):
            dur = 60 if mtype in ("readout", "kickoff", "working session") else 30
            o = r2c(mtype, cal, europe=europe, duration=dur, all_slots=True)
            cands = [{"startISO": s["startISO"], "endISO": s["endISO"]} for s in o["slots"]]
            total += len(cands)
            flags = c1_flags_for(title, cands, cal)
            check(cands and not flags, "parity: C1 accepts every R2c time for %s%s (%d times)" %
                  (mtype, " / Europe" if europe else "", len(cands)), json.dumps(flags[:3]))
    check(total > 300, "parity covers a meaningful number of candidate times", str(total))


# ------------------------------------------------------------------ C2 live, round 4
C2_LIVE = {"Calendar_Buffers_Dry_Run": "false"}
C2_OWNER = "c2-calendar-buffers"


class FakeCal:
    """Google Calendar as C2 sees it: Google assigns ids; PATCH merges private props."""

    def __init__(self, events):
        self.ev = {e["id"]: copy.deepcopy(e) for e in events}
        self.n = 0
        self.clock = 0

    def touch(self, eid):
        """Google bumps 'updated' on every change."""
        self.clock += 1
        self.ev[eid]["updated"] = "2026-12-17T%02d:%02d:%02d.000Z" % (self.clock // 3600, self.clock // 60 % 60, self.clock % 60)

    def priv(self, eid):
        return self.ev[eid].setdefault("extendedProperties", {}).setdefault("private", {})

    def buffers(self, pid):
        return [copy.deepcopy(e) for e in self.ev.values()
                if ((e.get("extendedProperties") or {}).get("private") or {}).get("aosBufferOwner") == C2_OWNER
                and e["extendedProperties"]["private"].get("aosBufferParent") == pid]

    def by_side(self, pid):
        out = {}
        for b in self.buffers(pid):
            out.setdefault(b["extendedProperties"]["private"]["aosBufferSide"], []).append(b)
        return out

    def patch_private(self, eid, tags):
        self.priv(eid).update(tags)
        self.touch(eid)

    def create(self, body):
        if "id" in body:
            raise AssertionError("C2 sent a client-chosen id")
        self.n += 1
        e = copy.deepcopy(body)
        e.update(id="g%03d" % self.n, status="confirmed")
        self.ev[e["id"]] = e
        return e


def c2_live_run(cal, pid, snap=None, after_query=None, fresh_error=False, static=None, gone=False, now=None):
    """One live C2 execution for meeting pid: trigger copy, tag query, meeting re-read, plan."""
    snap = copy.deepcopy(snap if snap is not None else cal.ev[pid])
    query = {"kind": "calendar#events", "items": cal.buffers(pid)}
    if after_query:
        after_query()
    if gone:
        fresh = {"error": {"message": "410 - Resource has been deleted", "httpCode": "410"}}
    elif fresh_error:
        fresh = {"error": {"message": "500 - Backend Error"}}
    else:
        fresh = copy.deepcopy(cal.ev[pid])
    nearby = [copy.deepcopy(e) for e in cal.ev.values() if e.get("status") != "cancelled"]
    plan, st = c2_plan([snap], nearby, [query], vars=C2_LIVE, static={} if static is None else static, fresh=[fresh],
                       now=now)
    if static is not None:
        static.clear()
        static.update(st)
    return plan


def c2_steps(cal, plan, by_node=True):
    return [s["f"] for s in c2_steps_full(cal, plan, by_node)]


def c2_steps_full(cal, plan, by_node=True):
    """The calendar writes the workflow makes for a plan, in an order n8n can run them.
    Chains stay in order: Create Buffer -> Mark Buffer Made, Unmark Buffer Made -> Delete Retired Buffer.
    by_node=True: node by node (every item of one node, then the next node), as n8n does."""
    created = {}
    acts = plan["actions"]

    def tag(a):
        return lambda: cal.patch_private(a["parentId"], a["body"]["extendedProperties"]["private"])

    def create(i, a):
        def f():
            created[i] = cal.create(a["body"])
        return f

    def mark(i):
        def f():
            e = created[i]
            p = e["extendedProperties"]["private"]
            cal.patch_private(p["aosBufferParent"], {"aosBufferMade_" + p["aosBufferSide"]: e["id"]})
        return f

    def move(a):
        def f():
            cal.ev[a["bufferId"]].update(copy.deepcopy({k: a["body"][k] for k in ("summary", "start", "end")}))
        return f

    def stamp(a):
        return lambda: cal.patch_private(a["parentId"], a["stampBody"]["extendedProperties"]["private"])

    def delete(a):
        return lambda: cal.ev.pop(a["bufferId"])

    def unmark(a):
        return lambda: cal.patch_private(a["parentId"], a["unmarkBody"]["extendedProperties"]["private"])

    # Each step: f, its node, the action index, and needs = the step that must
    # succeed first (Create -> Mark, Unmark -> Delete Retired).
    S = lambda f, node, i, needs=None: {"f": f, "node": node, "i": i, "needs": needs}
    per = []
    for i, a in enumerate(acts):
        op = a["op"]
        if op == "tag":
            per.append([S(tag(a), "Tag Meeting", i)])
        elif op == "create":
            per.append([S(create(i, a), "Create Buffer", i), S(mark(i), "Mark Buffer Made", i, "Create Buffer")])
        elif op == "move":
            per.append([S(move(a), "Move Buffer", i), S(stamp(a), "Stamp After Move", i, "Move Buffer")])
        elif op == "delete":
            per.append([S(delete(a), "Delete Buffer", i), S(stamp(a), "Stamp After Delete", i, "Delete Buffer")])
        elif op == "purge":
            per.append([S(delete(a), "Delete Orphan Buffer", i)])
        elif op == "notify":
            per.append([])
        else:
            per.append([S(unmark(a), "Unmark Buffer Made", i),
                        S(delete(a), "Delete Retired Buffer", i, "Unmark Buffer Made")])
    if not by_node:
        return [s for chain in per for s in chain]
    order = ["Tag Meeting", "Create Buffer", "Mark Buffer Made", "Move Buffer", "Stamp After Move", "Delete Buffer",
             "Stamp After Delete", "Unmark Buffer Made", "Delete Retired Buffer", "Delete Orphan Buffer"]
    flat = [s for chain in per for s in chain]
    return [s for node in order for s in flat if s["node"] == node]


def c2_apply(cal, plan, fail_at=None, by_node=True, mode="stop"):
    """mode stop: the execution dies at write fail_at (crash, timeout).
    mode skip: only write fail_at fails; its error output DMs Kendra, the step that
    needs it is skipped, everything else runs (every C2 writer continues on error).
    Returns the failed steps' (node, action) pairs, i.e. Kendra's DMs."""
    failed = []
    for k, st in enumerate(c2_steps_full(cal, plan, by_node)):
        if k == fail_at:
            if mode == "stop":
                return [(st["node"], st["i"])]
            failed.append((st["node"], st["i"]))
            continue
        if (st["needs"], st["i"]) in failed:
            continue   # its prerequisite failed; n8n never reaches it
        st["f"]()
    return failed


def c2_converge(cal, pid, max_runs=4):
    """Run C2 (each run succeeding) until it plans nothing. Returns the runs that changed something."""
    runs = []
    for _ in range(max_runs):
        plan = c2_live_run(cal, pid)
        if not plan["actions"]:
            return runs
        runs.append([a["op"] for a in plan["actions"]])
        c2_apply(cal, plan)
    return None


def c2_state(cal, pid):
    sides = cal.by_side(pid)
    pv = cal.priv(pid)
    return {side: [(b["start"]["dateTime"][11:16], b["end"]["dateTime"][11:16]) for b in sides.get(side, [])]
            for side in ("before", "after")}, {k: v for k, v in pv.items() if k.startswith("aosBuffer")}


def c2_ok(cal, pid, want, name):
    """want: {side: (start HH:MM UTC, end)} or None. Exactly one buffer per wanted side, Made tag names it,
    nothing suppressed."""
    sides = cal.by_side(pid)
    pv = cal.priv(pid)
    for side in ("before", "after"):
        have = sides.get(side, [])
        if want.get(side):
            good = (len(have) == 1 and pv.get("aosBufferMade_" + side) == have[0]["id"] and
                    (have[0]["start"]["dateTime"][11:16], have[0]["end"]["dateTime"][11:16]) == want[side])
        else:
            good = not have
        check(good, "%s: %s buffer" % (name, side), str(c2_state(cal, pid)))
    check(not any(k.startswith("aosBufferSuppressed") and v == "1" for k, v in pv.items()),
          name + ": nothing suppressed", str(pv))


def test_preclose_round4():
    """Pre-close round 4: no client ids, no generation; buffer state lives in calendar tags."""
    d = "2026-12-22"
    lunch = ev("L", "Client Lunch", iso(d, "12:30"), iso(d, "13:30"))
    want_lunch = {"before": ("17:00", "17:30"), "after": ("18:30", "19:15")}   # 12:00-12:30, 1:30-2:15 ET
    calls = [ev("n1", "Call A", iso(d, "13:00"), iso(d, "13:30")), ev("n2", "Call B", iso(d, "14:30"), iso(d, "15:00"))]

    def settled():
        cal = FakeCal([lunch])
        c2_converge(cal, "L")
        return cal

    base = settled()
    c2_ok(base, "L", want_lunch, "fresh lunch")
    ids0 = {b["id"] for b in base.buffers("L")}
    check(all(i.startswith("g") for i in ids0), "buffer ids come from Google", str(ids0))

    def to_tight(cal):
        cal.ev.update({c["id"]: copy.deepcopy(c) for c in calls})
        cal.ev["L"].update(start={"dateTime": iso(d, "13:30")}, end={"dateTime": iso(d, "14:30")})

    def restore(cal):
        for c in calls:
            cal.ev.pop(c["id"], None)
        cal.ev["L"].update(start={"dateTime": iso(d, "12:30")}, end={"dateTime": iso(d, "13:30")})

    # 1. The blocker: a retire whose writes fail part-way, then the meeting moves back.
    probe = copy.deepcopy(base)
    to_tight(probe)
    plan = c2_live_run(probe, "L")
    check(sorted(a["op"] for a in plan["actions"]) == ["retire", "retire"], "tight gap retires both buffers",
          str(plan["actions"]))
    n_steps = len(c2_steps(probe, plan))
    check(n_steps == 4, "each retire is unmark then delete", str(n_steps))
    for by_node in (True, False):
        for k in range(n_steps + 1):
            cal = copy.deepcopy(base)
            to_tight(cal)
            c2_apply(cal, c2_live_run(cal, "L"), fail_at=k, by_node=by_node)
            restore(cal)
            runs = c2_converge(cal, "L")
            c2_ok(cal, "L", want_lunch, "retire failed at write %d (%s), meeting moved back" %
                  (k, "node order" if by_node else "item order"))
            check(runs is not None and len(runs) <= 2, "converges in two runs (fail at %d)" % k, str(runs))
            # Same failure, but the meeting stays in the tight gap: the next run finishes the retire.
            cal = copy.deepcopy(base)
            to_tight(cal)
            c2_apply(cal, c2_live_run(cal, "L"), fail_at=k, by_node=by_node)
            c2_converge(cal, "L")
            c2_ok(cal, "L", {}, "retire failed at write %d, stays tight" % k)
            restore(cal)
            c2_converge(cal, "L")
            c2_ok(cal, "L", want_lunch, "retire failed at write %d, finished, then moved back" % k)

    # 2. Creates failing part-way (create without its Made tag, or one side only).
    for k in range(5):
        cal = FakeCal([lunch])
        c2_apply(cal, c2_live_run(cal, "L"), fail_at=k)
        c2_converge(cal, "L")
        c2_ok(cal, "L", want_lunch, "create failed at write %d" % k)

    # 3. Concurrent runs: both query before either creates; one dedupe pass cleans up.
    cal = FakeCal([lunch])
    pa, pb = c2_live_run(cal, "L"), c2_live_run(cal, "L")
    c2_apply(cal, pa)
    c2_apply(cal, pb)
    check(all(len(v) == 2 for v in cal.by_side("L").values()), "racing runs can double-create", str(c2_state(cal, "L")))
    made = {cal.priv("L")["aosBufferMade_before"], cal.priv("L")["aosBufferMade_after"]}
    runs = c2_converge(cal, "L")
    check(runs is not None and len(runs) == 1 and sorted(runs[0]) == ["delete", "delete"],
          "one dedupe pass removes the extra buffers, nothing else", str(runs))
    c2_ok(cal, "L", want_lunch, "after the race")
    check({b["id"] for b in cal.buffers("L")} == made, "dedupe keeps the buffers the meeting's Made tags name")
    # Run B queries before run A creates and re-reads the meeting after A tags it: not a hand delete.
    cal = FakeCal([lunch])
    pa = c2_live_run(cal, "L")
    pb = c2_live_run(cal, "L", after_query=lambda: c2_apply(cal, pa))
    check(not any(a["op"] == "tag" for a in pb["actions"]) and
          sorted(a["op"] for a in pb["actions"]) == ["create", "create"],
          "a run that misses a racing create does not suppress", str(pb["actions"]))
    c2_apply(cal, pb)
    runs = c2_converge(cal, "L")
    check(runs is not None and len(runs) == 1, "interleaved race needs one dedupe pass", str(runs))
    c2_ok(cal, "L", want_lunch, "after the interleaved race")
    # A run triggered before a racing retire, querying after it: the re-read shows the cleared tag.
    cal = copy.deepcopy(base)
    snap = copy.deepcopy(cal.ev["L"])      # trigger copy: Made tags set
    to_tight(cal)
    c2_apply(cal, c2_live_run(cal, "L"))   # the other run retires both buffers
    restore(cal)
    query_after = cal.buffers("L")
    fresh = copy.deepcopy(cal.ev["L"])
    plan, _ = c2_plan([snap], [copy.deepcopy(cal.ev["L"])], [{"items": query_after}], vars=C2_LIVE, static={},
                      fresh=[fresh])
    check(sorted(a["op"] for a in plan["actions"]) == ["create", "create"] and
          not any(a["op"] == "tag" for a in plan["actions"]),
          "C2's own retire never reads as a hand delete", str(plan["actions"]))

    # 4. Kendra deletes a buffer by hand: it stays deleted through later moves.
    cal = copy.deepcopy(base)
    gone = cal.by_side("L")["before"][0]["id"]
    cal.ev.pop(gone)
    plan = c2_live_run(cal, "L")
    tags = [a for a in plan["actions"] if a["op"] == "tag"]
    check(len(tags) == 1 and tags[0]["body"]["extendedProperties"]["private"] == {"aosBufferSuppressed_before": "1"}
          and not any(a["op"] == "create" for a in plan["actions"]),
          "a hand-deleted buffer is suppressed, not recreated", str(plan["actions"]))
    check("deleted by hand" in plan["dmText"], "the change note says the buffer was deleted by hand", plan["dmText"])
    c2_apply(cal, plan)
    cal.ev["L"].update(start={"dateTime": iso(d, "13:00")}, end={"dateTime": iso(d, "14:00")})
    runs = c2_converge(cal, "L")
    check(runs == [["move"]], "after a move only the kept buffer moves", str(runs))
    check(not cal.by_side("L").get("before"), "the suppressed side stays empty", str(c2_state(cal, "L")))
    cal.ev["L"]["status"] = "cancelled"
    c2_converge(cal, "L")
    check(not cal.buffers("L"), "deleting the meeting removes the kept buffer", str(c2_state(cal, "L")))

    # 5. Unreadable inputs never look like "no buffers".
    cal = copy.deepcopy(base)
    snap = copy.deepcopy(cal.ev["L"])
    plan, _ = c2_plan([snap], [snap], [{"error": {"message": "500"}}], vars=C2_LIVE, static={}, fresh=[snap])
    check([a["op"] for a in plan["actions"]] == ["notify"] and [x["id"] for x in plan["skipped"]] == ["L"],
          "a failed buffer query skips the meeting (S25) and tells Kendra once", str(plan["actions"]))
    check("could not read" in plan["actions"][0]["line"], "S25 the notice says the buffers were not checked",
          str(plan["actions"]))
    cal.ev.pop(cal.by_side("L")["before"][0]["id"])
    plan = c2_live_run(cal, "L", fresh_error=True)
    check([a["op"] for a in plan["actions"]] == ["notify"] and plan["skipped"][0]["why"] == "meeting could not be re-read",
          "no plan without the meeting re-read (S26), and Kendra is told", str(plan))
    # Dry run still writes nothing and keeps no buffer state beyond its own preview memory.
    _, st = c2_plan([lunch], [lunch], None, vars={}, static={})
    check(set(st) == {"c2DryRun"}, "dry run keeps only its preview memory", str(list(st)))

    # 6. Wiring.
    c2 = load("c2-calendar-buffers.json")
    conns = c2["connections"]
    nxt = lambda n, o=0: [c["node"] for c in conns[n]["main"][o]]
    check(nxt("Find Existing Buffers") == ["Get Meeting"] and nxt("Get Meeting") == ["Plan Window"] and
          nxt("Plan Window") == ["Get Calendar Rules"],
          "buffer query, then meeting re-read, then the plan window from the re-read")
    check([nxt("Route Action", i) for i in range(5)] ==
          [["Create Buffer"], ["Move Buffer"], ["Delete Buffer"], ["Unmark Buffer Made"], ["Tag Meeting"]],
          "route outputs: create, move, delete, retire, tag")
    check(nxt("Create Buffer") == ["Mark Buffer Made"], "a create records its id on the meeting")
    check(nxt("Unmark Buffer Made") == ["Delete Retired Buffer"], "a retire clears the Made tag before deleting")
    q = [n for n in c2["nodes"] if n["name"] == "Find Existing Buffers"][0]["parameters"]["url"]
    check("privateExtendedProperty=aosBufferOwner%3Dc2-calendar-buffers" in q and
          "privateExtendedProperty=aosBufferParent%3D" in q, "buffers are found by their private tags")
    blob = json.dumps(c2)
    check("crBufferId" not in blob and "c2Gen" not in blob and "c2buf" not in blob,
          "no client-chosen ids or generation counter remain")
    gm = [n for n in c2["nodes"] if n["name"] == "Get Meeting"][0]
    check(gm.get("onError") == "continueRegularOutput", "a failed meeting re-read does not stop the run")


def test_c2_state_table():
    """reviews/C2-STATE-TABLE.md: one block per row; every check name starts with the row id."""
    d = "2026-12-22"
    lunch = ev("L", "Client Lunch", iso(d, "12:30"), iso(d, "13:30"))
    W = {"before": ("17:00", "17:30"), "after": ("18:30", "19:15")}          # 12:00-12:30, 1:30-2:15 ET
    W_MOVED = {"before": ("17:30", "18:00"), "after": ("19:00", "19:45")}    # lunch at 1:00-2:00 ET
    W_AFTER = {"after": ("18:30", "19:15")}
    squeeze = ev("sq", "Call A", iso(d, "12:00"), iso(d, "12:28"))        # leaves 2 min before: side not wanted

    def at(cal, s, e):
        cal.ev["L"].update(start={"dateTime": iso(d, s)}, end={"dateTime": iso(d, e)})

    def cancel(cal):
        cal.ev["L"]["status"] = "cancelled"

    def restore(cal):
        cal.ev["L"]["status"] = "confirmed"

    def settled(events=None):
        cal = FakeCal(events or [lunch])
        c2_converge(cal, "L")
        return cal

    def suppressed(cal):
        return {k for k, v in cal.priv("L").items() if k.startswith("aosBufferSuppressed") and v == "1"}

    def ops(plan):
        return sorted(a["op"] for a in plan["actions"])

    # S01 new meeting
    cal = FakeCal([lunch])
    plan = c2_live_run(cal, "L")
    check(ops(plan) == ["create", "create"], "S01 new meeting plans two creates", str(plan["actions"]))
    c2_apply(cal, plan)
    c2_ok(cal, "L", W, "S01 new meeting")
    base = copy.deepcopy(cal)
    # S02 unchanged / C2's own tag write re-triggers
    check(c2_live_run(cal, "L")["actions"] == [], "S02 re-trigger after C2's own tag writes plans nothing")
    # S03 moved, room both sides
    cal = copy.deepcopy(base)
    at(cal, "13:00", "14:00")
    plan = c2_live_run(cal, "L")
    check(ops(plan) == ["move", "move"], "S03 move plans two moves only", str(plan["actions"]))
    c2_apply(cal, plan)
    c2_ok(cal, "L", W_MOVED, "S03 moved")
    # S04 renamed
    cal = copy.deepcopy(base)
    cal.ev["L"]["summary"] = "Client Lunch (Acme)"
    c2_converge(cal, "L")
    check(all(b["summary"] == "Buffer: Client Lunch (Acme)" for b in cal.buffers("L")) and len(cal.buffers("L")) == 2,
          "S04 rename retitles both buffers", str([b["summary"] for b in cal.buffers("L")]))
    # S05 gap shrinks partly: trimmed
    cal = settled([lunch, ev("m", "Client call", iso(d, "11:30"), iso(d, "12:15"))])
    c2_ok(cal, "L", {"before": ("17:15", "17:30"), "after": ("18:30", "19:15")}, "S05 trimmed")
    # S06 gap closes on one side
    cal = copy.deepcopy(base)
    cal.ev["sq"] = copy.deepcopy(squeeze)
    plan = c2_live_run(cal, "L")
    check(ops(plan) == ["retire"] and plan["actions"][0]["side"] == "before", "S06 closed side is retired",
          str(plan["actions"]))
    c2_apply(cal, plan)
    c2_ok(cal, "L", W_AFTER, "S06 one side closed")
    # S07 gap reopens
    cal.ev.pop("sq")
    c2_converge(cal, "L")
    c2_ok(cal, "L", W, "S07 reopened side is recreated")
    # S08 cancelled
    cal = copy.deepcopy(base)
    cancel(cal)
    plan = c2_live_run(cal, "L")
    check(ops(plan) == ["retire", "retire"] and all(a["unmarkBody"] for a in plan["actions"]),
          "S08 cancel retires both sides (Made tags cleared first)", str(plan["actions"]))
    c2_apply(cal, plan)
    check(not cal.buffers("L") and not any(v for k, v in cal.priv("L").items() if k.startswith("aosBufferMade")),
          "S08 cancel leaves no buffers and no Made tags", str(c2_state(cal, "L")))
    # S09 cancelled then restored (round-5 blocker)
    restore(cal)
    plan = c2_live_run(cal, "L")
    check(ops(plan) == ["create", "create"], "S09 restored meeting recreates both buffers", str(plan["actions"]))
    c2_apply(cal, plan)
    c2_converge(cal, "L")
    c2_ok(cal, "L", W, "S09 restored")
    # S10 cancelled, restored at a new time
    cal = copy.deepcopy(base)
    cancel(cal)
    c2_apply(cal, c2_live_run(cal, "L"))
    restore(cal)
    at(cal, "13:00", "14:00")
    c2_converge(cal, "L")
    c2_ok(cal, "L", W_MOVED, "S10 restored at a new time")
    # S11 hand delete
    hand = copy.deepcopy(base)
    hand.ev.pop(hand.by_side("L")["before"][0]["id"])
    plan = c2_live_run(hand, "L")
    check(ops(plan) == ["tag"] and plan["actions"][0]["body"]["extendedProperties"]["private"] == {"aosBufferSuppressed_before": "1"},
          "S11 hand delete is recorded, not recreated", str(plan["actions"]))
    c2_apply(hand, plan)
    check(c2_live_run(hand, "L")["actions"] == [], "S11 then quiet")
    # S12 hand delete, then moved
    cal = copy.deepcopy(hand)
    at(cal, "13:00", "14:00")
    c2_converge(cal, "L")
    st, _ = c2_state(cal, "L")
    check(st == {"before": [], "after": [W_MOVED["after"]]}, "S12 kept side moves, suppressed side stays off", str(st))
    # S13 hand delete, then cancel and restore
    cal = copy.deepcopy(hand)
    cancel(cal)
    c2_converge(cal, "L")
    restore(cal)
    c2_converge(cal, "L")
    st, _ = c2_state(cal, "L")
    check(st == {"before": [], "after": [W["after"]]} and suppressed(cal) == {"aosBufferSuppressed_before"},
          "S13 cancel + restore keeps the hand-deleted side off and restores the other", str(c2_state(cal, "L")))
    # S14 hand delete while the side is not wanted, then the gap reopens
    cal = copy.deepcopy(base)
    cal.ev.pop(cal.by_side("L")["before"][0]["id"])
    cal.ev["sq"] = copy.deepcopy(squeeze)
    c2_converge(cal, "L")
    cal.ev.pop("sq")
    c2_converge(cal, "L")
    check(not cal.by_side("L").get("before") and suppressed(cal) == {"aosBufferSuppressed_before"},
          "S14 a hand delete is honoured even when the side was closing", str(c2_state(cal, "L")))
    # S18 duplicates, Made names neither
    cal = copy.deepcopy(base)
    extra = copy.deepcopy(cal.by_side("L")["before"][0])
    extra["id"] = "zz-extra"
    cal.ev[extra["id"]] = extra
    cal.patch_private("L", {"aosBufferMade_before": "stale-id"})
    plan = c2_live_run(cal, "L")
    check(ops(plan) == ["delete", "tag"] and not suppressed(cal), "S18 dedupe deletes one and repairs the Made tag",
          str(plan["actions"]))
    c2_apply(cal, plan)
    c2_converge(cal, "L")
    c2_ok(cal, "L", W, "S18 after dedupe")
    # S19 unknown side tag
    cal = copy.deepcopy(base)
    odd = copy.deepcopy(cal.by_side("L")["after"][0])
    odd["id"] = "odd"
    odd["extendedProperties"]["private"]["aosBufferSide"] = "middle"
    cal.ev["odd"] = odd
    plan = c2_live_run(cal, "L")
    check([(a["op"], a["bufferId"]) for a in plan["actions"]] == [("delete", "odd")],
          "S19 a buffer with an unknown side is deleted", str(plan["actions"]))

    # S21 a write fails at every step of every multi-write plan, both failure models, both orders
    shrink = lambda c: c.ev.__setitem__("sq", copy.deepcopy(squeeze))
    dup = copy.deepcopy(base)
    x = copy.deepcopy(dup.by_side("L")["after"][0])
    x["id"] = "zz-dup"
    dup.ev[x["id"]] = x
    dup.patch_private("L", {"aosBufferMade_after": "gone"})
    gone = copy.deepcopy(base)
    cancel(gone)
    c2_apply(gone, c2_live_run(gone, "L"))
    restore(gone)
    cases = [
        # (name, start state, event before the failing run, next change, final want)
        ("create", FakeCal([lunch]), lambda c: None, lambda c: None, W),
        ("move", base, lambda c: at(c, "13:00", "14:00"), lambda c: None, W_MOVED),
        ("shrink", base, shrink, lambda c: c.ev.pop("sq"), W),
        ("cancel", base, cancel, restore, W),
        ("restore", gone, lambda c: None, lambda c: None, W),
        ("dedupe", dup, lambda c: None, lambda c: None, W),
    ]
    for name, start, event, nxt, want in cases:
        probe = copy.deepcopy(start)
        event(probe)
        n = len(c2_steps_full(probe, c2_live_run(probe, "L")))
        check(n >= 1, "S21 %s plan has writes" % name)
        for mode in ("stop", "skip"):
            for by_node in (True, False):
                for k in range(n):
                    cal = copy.deepcopy(start)
                    event(cal)
                    plan = c2_live_run(cal, "L")
                    dms = c2_apply(cal, plan, fail_at=k, by_node=by_node, mode=mode)
                    tagname = "S21 %s, write %d fails (%s, %s)" % (name, k, mode, "node order" if by_node else "item order")
                    check(len(dms) == 1, tagname + ": the failure is reported", str(dms))
                    # Never a Made tag naming a buffer that is gone, unless Kendra deleted it.
                    pv = cal.priv("L")
                    ids = {b["id"] for b in cal.buffers("L")}
                    check(all(pv.get("aosBufferMade_" + sd, "") in ("", "gone", "stale-id") or
                              pv.get("aosBufferMade_" + sd) in ids for sd in ("before", "after")),
                          tagname + ": no Made tag names a deleted buffer", str(c2_state(cal, "L")))
                    nxt(cal)
                    runs = c2_converge(cal, "L")
                    check(runs is not None and len(runs) <= 2, tagname + ": converges on the next change", str(runs))
                    c2_ok(cal, "L", want, tagname)

    # S22 create ok, Mark fails: next run repairs the tag, no duplicate
    cal = FakeCal([lunch])
    plan = c2_live_run(cal, "L")
    steps = c2_steps_full(cal, plan)
    k = [i for i, s_ in enumerate(steps) if s_["node"] == "Mark Buffer Made"][0]
    c2_apply(cal, plan, fail_at=k, mode="skip")
    plan = c2_live_run(cal, "L")
    check(ops(plan) == ["tag"], "S22 a missing Made tag is repaired, nothing recreated", str(plan["actions"]))
    c2_apply(cal, plan)
    c2_ok(cal, "L", W, "S22 repaired")
    # S23 cancel, Unmark fails on one side: that buffer is kept and reported; restore keeps it
    cal = copy.deepcopy(base)
    cancel(cal)
    plan = c2_live_run(cal, "L")
    steps = c2_steps_full(cal, plan)
    k = [i for i, s_ in enumerate(steps) if s_["node"] == "Unmark Buffer Made"][0]
    dms = c2_apply(cal, plan, fail_at=k, mode="skip")
    check(len(cal.buffers("L")) == 1 and dms and dms[0][0] == "Unmark Buffer Made",
          "S23 a failed unmark keeps that buffer and tells Kendra", str((dms, c2_state(cal, "L"))))
    restore(cal)
    c2_converge(cal, "L")
    c2_ok(cal, "L", W, "S23 restored after a failed unmark")
    # S24 cancel, Delete Retired fails: buffer kept with Made cleared; restore reuses it
    cal = copy.deepcopy(base)
    cancel(cal)
    plan = c2_live_run(cal, "L")
    steps = c2_steps_full(cal, plan)
    k = [i for i, s_ in enumerate(steps) if s_["node"] == "Delete Retired Buffer"][0]
    c2_apply(cal, plan, fail_at=k, mode="skip")
    kept = {b["id"] for b in cal.buffers("L")}
    restore(cal)
    c2_converge(cal, "L")
    c2_ok(cal, "L", W, "S24 restored after a failed delete")
    check(kept <= {b["id"] for b in cal.buffers("L")}, "S24 the kept buffer is reused, not duplicated")
    # S28 two meetings in one poll, one cancelled
    l2 = ev("M", "Coffee with Pat", iso("2026-12-23", "10:00"), iso("2026-12-23", "10:30"))
    cal = settled([lunch, l2])
    c2_converge(cal, "M")
    cancel(cal)
    snaps = [copy.deepcopy(cal.ev["L"]), copy.deepcopy(cal.ev["M"])]
    qs = [{"items": cal.buffers("L")}, {"items": cal.buffers("M")}]
    plan, _ = c2_plan(snaps, [copy.deepcopy(cal.ev["M"])], qs, vars=C2_LIVE, static={}, fresh=copy.deepcopy(snaps))
    byp = {}
    for a in plan["actions"]:
        byp.setdefault(a["parentId"], []).append(a["op"])
    check(byp == {"L": ["retire", "retire"]}, "S28 two meetings in one poll keep their own buffers", str(byp))
    # S29 no buffers for non-buffered types, series masters and Reclaim blocks
    for e_ in (ev("q", "Team check-in", iso(d, "10:00"), iso(d, "10:30")),
               ev("r", "Client Lunch", iso(d, "12:30"), iso(d, "13:30"), recurrence=["RRULE:FREQ=WEEKLY"]),
               ev("t", "😎 Decompress", iso(d, "15:00"), iso(d, "15:30"),
                  description="This AI-powered event was created by Reclaim.ai")):
        cal = FakeCal([e_])
        check(c2_live_run(cal, e_["id"])["actions"] == [], "S29 no buffers for %s" % e_["summary"])
    # S31 known limit: Mark fails and Kendra deletes the buffer before any later run
    cal = FakeCal([lunch])
    plan = c2_live_run(cal, "L")
    steps = c2_steps_full(cal, plan)
    k = [i for i, s_ in enumerate(steps) if s_["node"] == "Mark Buffer Made"][0]
    c2_apply(cal, plan, fail_at=k, mode="skip")
    unmarked = [b for b in cal.buffers("L") if not cal.priv("L").get("aosBufferMade_" + b["extendedProperties"]["private"]["aosBufferSide"])]
    cal.ev.pop(unmarked[0]["id"])
    plan = c2_live_run(cal, "L")
    check("create" in ops(plan), "S31 known limit: a buffer whose Made tag never landed comes back after a hand delete",
          str(plan["actions"]))
    # S32 Kendra moves a buffer by hand: reset on the meeting's next change, never suppressed
    cal = copy.deepcopy(base)
    b = cal.by_side("L")["after"][0]
    cal.ev[b["id"]].update(start={"dateTime": iso(d, "15:00")}, end={"dateTime": iso(d, "15:30")})
    cal.ev["L"]["summary"] = "Client Lunch (Acme)"
    c2_converge(cal, "L")
    st, _ = c2_state(cal, "L")
    check(st == {"before": [W["before"]], "after": [W["after"]]} and not suppressed(cal),
          "S32 a hand-moved buffer is put back on the meeting's next change", str(c2_state(cal, "L")))
    # S33 meeting becomes a type without buffers, then back
    cal = copy.deepcopy(base)
    cal.ev["L"]["summary"] = "Team check-in"
    plan = c2_live_run(cal, "L")
    check(ops(plan) == ["retire", "retire"], "S33 a type without buffers retires both", str(plan["actions"]))
    c2_apply(cal, plan)
    cal.ev["L"]["summary"] = "Client Lunch"
    c2_converge(cal, "L")
    c2_ok(cal, "L", W, "S33 type changed back")
    # ---- Out-of-order and stale triggers (pre-close round 6). C2 plans from the meeting as re-read now.
    W_TWO = {"before": ("18:30", "19:00"), "after": ("20:00", "20:45")}     # lunch at 2:00-3:00 ET
    # S34 an old move processed after a newer one
    cal = copy.deepcopy(base)
    at(cal, "13:00", "14:00")
    old_move = copy.deepcopy(cal.ev["L"])
    at(cal, "14:00", "15:00")
    c2_converge(cal, "L")
    plan = c2_live_run(cal, "L", snap=old_move)
    check(plan["actions"] == [], "S34 a delayed move trigger does not move buffers back", str(plan["actions"]))
    c2_ok(cal, "L", W_TWO, "S34 still at the newer time")
    # S35 an old cancellation processed after the restore
    for handled_first in (True, False):
        cal = copy.deepcopy(base)
        cancel(cal)
        old_cancel = copy.deepcopy(cal.ev["L"])
        if handled_first:
            c2_apply(cal, c2_live_run(cal, "L"))
        restore(cal)
        c2_converge(cal, "L")
        plan = c2_live_run(cal, "L", snap=old_cancel)
        check(plan["actions"] == [], "S35 a delayed cancel trigger after the restore retires nothing (%s)" %
              ("cancel handled first" if handled_first else "cancel never handled"), str(plan["actions"]))
        c2_ok(cal, "L", W, "S35 restored meeting keeps its buffers (%s)" % handled_first)
    # S36 an old restore/update processed after a newer cancellation
    cal = copy.deepcopy(base)
    old_live = copy.deepcopy(cal.ev["L"])
    cancel(cal)
    c2_converge(cal, "L")
    plan = c2_live_run(cal, "L", snap=old_live)
    check(plan["actions"] == [] and not cal.buffers("L"), "S36 a delayed update after the cancel creates nothing",
          str(plan["actions"]))
    # S37 a re-read older than one already acted on is skipped
    cal = copy.deepcopy(base)
    st = {}
    stale = copy.deepcopy(cal.ev["L"])
    stale["updated"] = "2026-12-17T00:00:01.000Z"
    at(cal, "13:00", "14:00")
    cal.touch("L")
    c2_apply(cal, c2_live_run(cal, "L", static=st))
    plan, _ = c2_plan([copy.deepcopy(cal.ev["L"])], [stale], [{"items": cal.buffers("L")}], vars=C2_LIVE,
                      static=copy.deepcopy(st), fresh=[stale])
    check(plan["actions"] == [] and plan["skipped"][0]["why"] == "meeting read is older than one already acted on",
          "S37 an older re-read than one already acted on is skipped", str(plan))
    # S38 two runs overlap: A read the meeting before it moved, B after; B finishes first, A writes late.
    cal = copy.deepcopy(base)
    plan_a_cal = copy.deepcopy(cal)
    at(plan_a_cal, "13:00", "14:00")                      # A saw the 1:00 move
    plan_a = c2_live_run(plan_a_cal, "L")
    at(cal, "14:00", "15:00")                             # the meeting is now at 2:00
    c2_apply(cal, c2_live_run(cal, "L"))                  # B plans from 2:00 and writes
    check(all(a["stampBody"] for a in plan_a["actions"] if a["op"] == "move"),
          "S38 every move is followed by a meeting write (one more C2 run)", str(plan_a["actions"]))
    c2_apply(cal, plan_a)                                 # A's stale moves land last, then its stamp
    runs = c2_converge(cal, "L")                          # the run that stamp triggers
    check(runs is not None and len(runs) == 1 and runs[0] == ["move", "move"],
          "S38 the run after a late stale write puts the buffers back", str(runs))
    c2_ok(cal, "L", W_TWO, "S38 buffers follow the current meeting")
    # S39 meeting purged (410) on a cancel trigger: plain deletes, no meeting writes
    cal = copy.deepcopy(base)
    cancel(cal)
    plan = c2_live_run(cal, "L", gone=True)
    check(ops(plan) == ["purge", "purge"] and not any(a["unmarkBody"] or a["stampBody"] for a in plan["actions"]),
          "S39 buffers of a purged meeting are deleted without meeting writes", str(plan["actions"]))
    c2_apply(cal, plan)
    check(not cal.buffers("L"), "S39 no buffers left")
    live_gone = copy.deepcopy(base)
    plan = c2_live_run(live_gone, "L", snap=copy.deepcopy(live_gone.ev["L"]), gone=True)
    check(plan["actions"] == [], "S39 a 404 on a live trigger is a failed read: skipped", str(plan["actions"]))
    # S40 the nearby window follows the re-read meeting, not the trigger copy
    wf = load("c2-calendar-buffers.json")
    old_day = ev("L", "Client Lunch", iso("2026-12-22", "12:30"), iso("2026-12-22", "13:30"))
    new_day = ev("L", "Client Lunch", iso("2026-12-29", "12:30"), iso("2026-12-29", "13:30"))
    norm, _ = run(code_of(wf, "Normalize Trigger"), inp=[old_day])
    win, _ = run(code_of(wf, "Plan Window"), nodes={"Normalize Trigger": [n["json"] for n in norm]}, inp=[new_day])
    check(win[0]["json"]["timeMin"].startswith("2026-12-29") and win[0]["json"]["timeMax"].startswith("2026-12-29"),
          "S40 nearby events are read around the meeting's current day", str(win))
    # S41 loop breaker: a meeting whose buffers change on every run stops after four runs and tells Kendra once
    cal = copy.deepcopy(base)
    st = {}
    seen_ops = []
    for i in range(6):
        at(cal, "13:00", "14:00") if i % 2 == 0 else at(cal, "12:30", "13:30")
        plan = c2_live_run(cal, "L", static=st)
        seen_ops.append(ops(plan))
        c2_apply(cal, plan)
    check(seen_ops[:4] == [["move", "move"]] * 4 and seen_ops[4] == ["notify"] and seen_ops[5] == [],
          "S41 four changing runs in ten minutes, then one notice, then quiet", str(seen_ops))
    # S42 known limit: a delayed trigger whose copy predates the Made tag cannot see a hand delete
    cal = FakeCal([lunch])
    early = copy.deepcopy(cal.ev["L"])
    c2_converge(cal, "L")
    cal.ev.pop(cal.by_side("L")["before"][0]["id"])
    plan = c2_live_run(cal, "L", snap=early)
    check(ops(plan) == ["create"], "S42 known limit: a hand delete seen only through a pre-Made trigger copy is recreated",
          str(plan["actions"]))
    # S43 a meeting that has already ended gets no new buffers (RSVP, notes or attachment
    # updates after the meeting); one that already has buffers still takes them with it
    end_ms = int(datetime.fromisoformat(iso(d, "13:30")).timestamp() * 1000)
    later = end_ms + 3600000
    cal = FakeCal([lunch])
    plan = c2_live_run(cal, "L", now=later)
    check(plan["actions"] == [] and [x["why"] for x in plan["skipped"]] == ["meeting already over"],
          "S43 an ended meeting without buffers gets none", str(plan))
    dplan, _ = c2_plan([lunch], [lunch], None, vars={}, now=later)
    check(dplan["actions"] == [] and dplan["dmText"] == "", "S43 dry run lists nothing for an ended meeting", str(dplan))
    cal = copy.deepcopy(base)
    cal.ev["L"]["status"] = "cancelled"
    plan = c2_live_run(cal, "L", now=later)
    check(ops(plan) == ["retire", "retire"], "S43 an ended meeting that has buffers still retires them when deleted",
          str(plan["actions"]))
    cal = FakeCal([lunch])
    plan = c2_live_run(cal, "L", now=end_ms - 60000)
    check(ops(plan) == ["create", "create"], "S43 a meeting still in progress is planned as usual", str(plan["actions"]))
    # S44 known limit: a meeting carrying Made tags copied from another meeting (if a
    # duplicate copies private properties) reads as hand-deleted on both sides
    cal = copy.deepcopy(base)
    twin = copy.deepcopy(cal.ev["L"])
    twin["id"] = "L2"
    cal.ev["L2"] = twin
    plan = c2_live_run(cal, "L2")
    check(ops(plan) == ["tag"] and set(plan["actions"][0]["body"]["extendedProperties"]["private"]) == {"aosBufferSuppressed_before",
                                                                       "aosBufferSuppressed_after"},
          "S44 known limit: copied Made tags suppress both sides of the copy", str(plan["actions"]))
    # Wiring for S25: a failed buffer query continues, so only that meeting is skipped.
    fe = [n_ for n_ in load("c2-calendar-buffers.json")["nodes"] if n_["name"] == "Find Existing Buffers"][0]
    check(fe.get("onError") == "continueRegularOutput", "S25 Find Existing Buffers continues on error", str(fe))
    # Wiring for S21-S24: every writer reports its failure; chains skip on error.
    c2 = load("c2-calendar-buffers.json")
    for w in ("Tag Meeting", "Create Buffer", "Mark Buffer Made", "Move Buffer", "Stamp After Move", "Delete Buffer",
              "Stamp After Delete", "Unmark Buffer Made", "Delete Retired Buffer", "Delete Orphan Buffer"):
        node = [n_ for n_ in c2["nodes"] if n_["name"] == w][0]
        outs = c2["connections"][w]["main"]
        dm = [n_ for n_ in c2["nodes"] if n_["name"] == "DM Kendra (%s Failed)" % w]
        check(node.get("onError") == "continueErrorOutput" and [c["node"] for c in outs[1]] == [dm[0]["name"]] and
              dm[0]["type"] == "n8n-nodes-base.slack" and dm[0]["parameters"]["user"]["value"] == "U09M2QMJACF",
              "S21 %s reports a failed write to Kendra" % w)
    check([c["node"] for c in c2["connections"]["Unmark Buffer Made"]["main"][0]] == ["Delete Retired Buffer"],
          "S23 Delete Retired Buffer runs only on a successful unmark")


def _dt(s):
    from datetime import datetime
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def test_dst():
    code = load("c1-calendar-rule-check.json")
    js = code_of(code, "Brief Line").split("// [C1] Brief Line")[0] + \
        "\nreturn [crWallToMs(2027,3,14,9,0), crWallToMs(2026,11,1,9,0), crFmtTime(crWallToMs(2027,3,14,9,0))];"
    out, _ = run(js)
    from datetime import datetime, timezone
    want_spring = int(datetime(2027, 3, 14, 13, 0, tzinfo=timezone.utc).timestamp() * 1000)  # 9:00 EDT
    want_fall = int(datetime(2026, 11, 1, 14, 0, tzinfo=timezone.utc).timestamp() * 1000)    # 9:00 EST
    check(out[0] == want_spring, "DST spring-forward 9:00 ET resolves", str(out))
    check(out[1] == want_fall, "DST fall-back 9:00 ET resolves", str(out))
    check(out[2] == "9:00 AM", "DST round-trip formats 9:00 AM", str(out))


def main():
    if shutil.which("node") is None:
        print("SKIP: node not installed")
        return 0
    c2_tests = (test_c2_dry_run_lunch, test_c2_live_never_touches_foreign_events, test_c2_trims_and_skips,
                test_preclose_round4, test_c2_state_table) if HAS_C2 else ()
    if not HAS_C2:
        print("C2 not in this checkout: C2 and R2d checks skipped")
    for t in (test_seed, test_build_in_sync, test_node_syntax, test_structure, test_c1_monday_readout,
              test_c1_real_week, test_c1_skips, test_c1_mixed_day_and_gap, test_c1_work_block_yields,
              test_c1_brief_line, test_r2c, test_review_fixes, test_preclose_round1, test_preclose_round2,
              test_preclose_round3, test_dst) + c2_tests:
        try:
            t()
        except Exception as e:  # a crash is a failure, not a skip
            FAILS.append("%s crashed: %s" % (t.__name__, e))
    print("%d checks passed, %d failed" % (PASSES[0], len(FAILS)))
    for f in FAILS:
        print("FAIL:", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
