#!/usr/bin/env python3
"""test_calendar_rules.py: hermetic tests for [C1], [C2], the [R2c] slot engine
and the [8] brief line (calendar-rules build, 2026-12-16).

The shipped Code-node JavaScript is extracted from the workflow JSON and run,
unmodified, under the system `node` binary with a small mock of the n8n globals
($, $input, $vars, $getWorkflowStaticData). The engine uses Intl only (no Luxon),
so no npm install is needed. No network, no n8n, no calendar.

Run: python3 scripts/tests/test_calendar_rules.py   (exit 0 = all pass)
"""
import atexit
import copy
import csv
import filecmp
import json
import os
import multiprocessing
import shutil
import re
import subprocess
import importlib.util
import sys
import tempfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WF = os.path.join(REPO, "n8n-workflows")
SEED = os.path.join(REPO, "n8n", "calendar-rules", "calendar-rules-seed.csv")
NODE = [None, None]   # the node process and the pid that started it
FAILS = []
PASSES = [0]
# C2 can ship as its own PR: without its workflow, the C2 and R2d checks are skipped.
HAS_C2 = os.path.exists(os.path.join(WF, "c2-calendar-buffers.json"))
C2_FILES = ("c2-calendar-buffers.json", "c7-detect-conflicting-events.json") if HAS_C2 else ()
HAS_C3 = os.path.exists(os.path.join(WF, "c3-meeting-type-sync.json"))
C3_FILES = ("c3-meeting-type-sync.json",) if HAS_C3 else ()
CONF_SEED = os.path.join(REPO, "n8n", "calendar-rules", "conferences-seed.csv")
SETTINGS_SEED = os.path.join(REPO, "n8n", "calendar-rules", "calendar-settings-seed.csv")
_spec = importlib.util.spec_from_file_location("bcw", os.path.join(REPO, "scripts", "build-calendar-workflows.py"))
BCW = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(BCW)
CHANNEL_EXPR = BCW.SLACK_CHANNEL_EXPR

RUNNER = r"""
const REAL_NOW = Date.now;
function one(spec) {
Date.now = spec.now ? () => spec.now : REAL_NOW;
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
return JSON.stringify({ out, staticData: store });
}
require('readline').createInterface({ input: process.stdin }).on('line', line => {
  let r;
  try { r = one(JSON.parse(line)); } catch (e) { r = JSON.stringify({ crash: String((e && e.stack) || e) }); }
  process.stdout.write(r + '\n');
});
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
    # One node process per test process (2026-12-30), not one per call: starting node
    # was most of the suite's time. Each call still gets fresh inputs, static data and clock.
    if NODE[0] is None or NODE[1] != os.getpid():
        NODE[0] = subprocess.Popen(["node", "-e", RUNNER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        NODE[1] = os.getpid()
        atexit.register(NODE[0].kill)
    NODE[0].stdin.write(json.dumps(spec) + "\n")
    NODE[0].stdin.flush()
    line = NODE[0].stdout.readline()
    if not line:
        NODE[0] = None
        raise RuntimeError("node stopped")
    res = json.loads(line)
    if "crash" in res:
        raise RuntimeError(res["crash"][-2000:])
    return res["out"], res["staticData"]


def seed_rows():
    with open(SEED, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


# v2 (review fix 2): type buffers need a real meeting, so fixtures carry one
# outside guest by default. solo=True makes an event of Alex's alone.
FIXTURE_GUESTS = [{"email": "alex@ahbadvisors.com", "self": True, "responseStatus": "accepted"},
                  {"email": "guest@client.example", "responseStatus": "accepted"}]


def ev(eid, title, start, end, solo=False, **kw):
    e = {"id": eid, "summary": title, "status": "confirmed",
         "start": {"dateTime": start}, "end": {"dateTime": end}, "htmlLink": "https://cal/" + eid}
    if not solo and "attendees" not in kw:
        e["attendees"] = copy.deepcopy(FIXTURE_GUESTS)
    e.update(kw)
    return e


def iso(day, hhmm):
    return "%sT%s:00-05:00" % (day, hhmm)  # December: EST


RULES = seed_rows()
SETTINGS_NODE_NAME = "Get Calendar Settings"


def test_seed():
    check(os.path.getsize(SEED) < 1024 * 1024, "seed under 1 MB")
    ids = [r["rule_id"] for r in RULES]
    check(len(ids) == len(set(ids)), "rule_id unique")
    check("priority" in RULES[0], "priority column present")
    pr = {r["rule_id"]: int(r["priority"]) for r in RULES}
    check(pr["MC-DAILY"] < pr["EUROPE"] < pr["WORK-BLOCK"], "precedence: client > Europe > work block")
    check(max(pr.values()) == pr["WORK-BLOCK"], "work block gives way first")


# S1's weekly backup rewrites the committed exports with what n8n holds: the
# published flag, version ids, node positions, column lists the editor fills in,
# defaults it drops, no trailing newline. None of that changes what runs, so the
# rebuild checks compare what does: nodes (type, version, parameters, credentials),
# wiring, and the error workflow (2026-12-29).
def canon(wf):
    def params(n):
        p = json.loads(json.dumps(n.get("parameters", {})))
        cols = p.get("columns")
        if isinstance(cols, dict):
            cols.pop("schema", None)
            # Map-automatically mode never reads columns.value (n8n's DataTable
            # addRow.ts), so the defaults the editor writes there change nothing.
            if cols.get("mappingMode") == "autoMapInputData":
                cols["value"] = {}
        if n.get("type") == "n8n-nodes-base.formTrigger" and p.get("responseMode") == "onReceived":
            p.pop("responseMode")
        return p
    nodes = sorted((n["name"], n["type"], n.get("typeVersion"), json.dumps(params(n), sort_keys=True),
                    json.dumps(n.get("credentials", {}), sort_keys=True)) for n in wf["nodes"])
    return {"name": wf.get("name"), "nodes": nodes,
            "connections": json.dumps(wf.get("connections", {}), sort_keys=True),
            "errorWorkflow": (wf.get("settings") or {}).get("errorWorkflow")}


def test_build_in_sync():
    tmp = tempfile.mkdtemp()
    try:
        r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "build-calendar-workflows.py"),
                            "--src", REPO, "--base", REPO, "--out", tmp], capture_output=True, text=True)
        check(r.returncode == 0, "build script runs", r.stderr[-500:])
        for f in ("c1-calendar-rule-check.json", "c5-check-availability-for-invitations.json", "c6-scheduling-draft-assistant.json", "d1-daily-brief.json") + C2_FILES + C3_FILES:
            with open(os.path.join(tmp, "n8n-workflows", f), encoding="utf-8") as fh:
                built = json.load(fh)
            same = canon(built) == canon(load(f))
            check(same, "committed %s matches a fresh rebuild (code nodes and wiring in sync)" % f)
    finally:
        shutil.rmtree(tmp)


def test_node_syntax():
    for f in ("c1-calendar-rule-check.json", "c6-scheduling-draft-assistant.json") + C2_FILES[:1] + C3_FILES:
        for n in load(f)["nodes"]:
            if n["type"] == "n8n-nodes-base.code":
                p = subprocess.run(["node", "-e", "new Function(require('fs').readFileSync(0,'utf8'))"],
                                   input=n["parameters"]["jsCode"], capture_output=True, text=True)
                check(p.returncode == 0, "%s / %s parses" % (f, n["name"]), p.stderr[-300:])


def test_structure():
    for f in ("c1-calendar-rule-check.json",) + C2_FILES[:1] + C3_FILES:
        wf = load(f)
        # 2026-12-28: C1-C3 are patched from the live export, so they carry its active flag;
        # a --fresh build still ships inactive (test_fresh_build_inactive).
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
               and n["parameters"].get("method", "GET") in ("POST", "PATCH", "DELETE")]
    check(sorted(n["name"] for n in writers) == sorted([
        "Tag Meeting", "Create Buffer", "Mark Buffer Made", "Move Buffer", "Stamp After Move", "Delete Buffer",
        "Stamp After Delete", "Unmark Buffer Made", "Delete Retired Buffer", "Delete Orphan Buffer",
        "Nudge Neighbour"]) or not HAS_C2,
        "C2 calendar writers are exactly the eleven named (v2 adds Nudge Neighbour)",
        str([n["name"] for n in writers]))
    if HAS_C2:
        dry_true = c2["connections"]["Dry Run?"]["main"][0][0]["node"]
        check(dry_true == "DM Kendra (Dry Run)", "C2 dry-run branch only DMs")
    c1 = load("c1-calendar-rule-check.json")
    check(not any(n["type"] == "n8n-nodes-base.httpRequest" or
                  (n["type"] == "n8n-nodes-base.googleCalendar" and n["parameters"].get("operation") != "getAll")
                  for n in c1["nodes"]), "C1 is read-only (no calendar writes)")
    dm = [n for n in c1["nodes"] if n["type"] == "n8n-nodes-base.slack"][0]
    check(dm["parameters"]["select"] == "channel" and dm["parameters"]["channelId"]["value"] == CHANNEL_EXPR, "C1 posts to the sheet's channel (default #calendar)")
    r2c = load("c6-scheduling-draft-assistant.json")
    check(r2c["connections"]["Aggregate Busy Events"]["main"][0][0]["node"] == "Get Calendar Rules", "R2c reads rules before slots")
    schema = json.loads([n for n in r2c["nodes"] if n["name"] == "Extract Parser"][0]["parameters"]["inputSchema"])
    check("Meeting type" in schema["properties"], "R2c extract returns a meeting type")
    b8 = load("d1-daily-brief.json")
    c8 = b8["connections"]
    check([x["node"] for x in c8["Build Metadata"]["main"][0]] == ["Upload COS brief markdown"]
          and sorted(x["node"] for x in c8["Collect Artifact URLs"]["main"][0]) == ["Commit brief to alex-wiki", "Flatten Metrics"]
          and [x["node"] for x in c8["Upload COS brief markdown"]["main"][0]] == ["Create a task"]
          and [x["node"] for x in c8["Create a task"]["main"][0]] == ["Collect Artifact URLs"],
          "[8] the wiki commit runs after the ClickUp task and Drive upload", str({k: c8[k] for k in ("Build Metadata", "Collect Artifact URLs")}))
    fc8 = {n["name"]: n for n in b8["nodes"]}["Commit brief to alex-wiki"]["parameters"]["fileContent"]
    check("clickupUrl" in fc8 and "gdriveUrl" in fc8 and fc8.startswith("={{ $('Collect Artifact URLs').first().json.briefMarkdown }}"),
          "[8] the wiki copy is the brief plus ClickUp and Drive links", fc8)
    brief = load("d1-daily-brief.json")
    check(brief["connections"]["Format Calendar"]["main"][0][0]["node"] == "Calendar Rule Line", "[8] calls C1 before the merge")
    asm = code_of(brief, "Deterministic Assembly")
    check(asm.count("Calendar rule line (from [C1])") == 1, "[8] brief line inserted once")
    check("Reclaim Block Titles" in json.dumps(brief), "[8] Reclaim references untouched (follow-up PR)")


# ------------------------------------------------------------------ C1
# C1 runs on a fixed clock before every fixture date: its "already told Kendra"
# memory expires two days after each event, so a real clock made the repeat-flag
# test fail once 12/23 had passed.
C1_NOW = 1797238800000  # 2026-12-14T09:00:00Z


def c1_check(events, trig_events, static=None, now=C1_NOW):
    wf = load("c1-calendar-rule-check.json")
    norm, _ = run(code_of(wf, "Normalize Trigger"), inp=trig_events, now=now)
    out, st = run(code_of(wf, "Check Rules"),
                  nodes={"Normalize Trigger": [norm[0]["json"]], "Get Calendar Rules": RULES},
                  inp=events, static=static, now=now)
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
    # The memory is pruned two days after the event: run well after it and the flag is fresh again.
    _, later, _ = c1_check([prior, readout], [readout], static=st, now=C1_NOW + 30 * 86400000)
    check(len(later) == 1, "C1 forgets a flag two days after its event (memory pruned)")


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
    fl = [ev("f", "Flight to Reykjavik (DL 614)", iso(d, "09:00"), iso(d, "12:00")),
          ev("g", "Flight to Paris (AF 11)", iso(d, "18:00"), iso(d, "23:00"), location="JFK")]
    out, _ = run(code_of(wf, "Brief Line"), nodes={"Get Calendar Rules (Brief)": RULES}, inp=fl)
    line = out[0]["json"]["line"]
    check(out[0]["json"]["unknownAirports"] == 1 and "Unknown airport on 1 flight (Flight to Reykjavik (DL 614))" in line
          and "Paris" not in line.split("Unknown airport")[1], "brief line names a flight whose airport is unknown, not a known one", line)


# ------------------------------------------------------------------ C2
# C2 runs on a fixed clock before every fixture date, so the suite does not change
# with the day it runs (past meetings are skipped, S43; dry-run memory expires).
C2_NOW = 1797238800000  # 2026-12-14T09:00:00Z


def c2_plan(trigger_items, nearby, existing_resp, vars=None, static=None, fresh=None, now=None, confs=None):
    wf = load("c2-calendar-buffers.json")
    norm, _ = run(code_of(wf, "Normalize Trigger"), inp=trigger_items)
    normj = [n["json"] for n in norm]
    out, st = run(code_of(wf, "Plan Buffers"),
                  nodes={"Normalize Trigger": normj, "Get Calendar Rules": RULES,
                         "Find Existing Buffers": existing_resp or [{"items": []} for _ in normj],
                         "Get Meeting": fresh if fresh is not None else [n["parent"] for n in normj],
                         "Get Conferences": confs if confs is not None else []},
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
    check(priv == {"aosBufferOwner": "c2-calendar-buffers", "aosBufferParent": "L2", "aosBufferSide": "after", "aosBufferFor": "Client Lunch", "aosBufferPlace": ""},
          "created buffer is linked to its parent")
    check(create["body"]["transparency"] == "opaque" and create["body"]["summary"] == "🚌 Travel from Client Lunch" and create["body"]["location"] == "",
          "buffer is busy and titled for what it is")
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
    readonly = ev("q", "Team check-in", iso(d, "10:00"), iso(d, "10:30"), solo=True)
    plan, _ = c2_plan([readonly], [readonly], None, vars={}, static={})
    check(plan["anyChanges"] is False, "a solo check-in gets no buffers")
    withguest = ev("q2", "Team check-in", iso(d, "10:00"), iso(d, "10:30"))
    plan, _ = c2_plan([withguest], [withguest], None, vars={}, static={})
    check([a["op"] for a in plan["actions"]] == ["create"] and "(10 min)" in plan["dmText"],
          "review fix 3: a check-in (creates_buffers false) with a guest gets the DEFAULT 10 after", plan["dmText"])
    buf = ev("bb", "Buffer: Lunch", iso(d, "12:00"), iso(d, "12:30"), extendedProperties={"private": {
        "aosBufferOwner": "c2-calendar-buffers", "aosBufferParent": "L3", "aosBufferSide": "before"}})
    wf = load("c2-calendar-buffers.json")
    norm, _ = run(code_of(wf, "Normalize Trigger"), inp=[buf])
    check(norm == [], "C2 ignores triggers from its own buffers")


# ------------------------------------------------------------------ R2c
NOW_MS = 1797436800000  # 2026-12-16T15:00:00Z = Wed 10:00 ET


def r2c(meeting_type, busy, sender_known=True, europe=False, duration=30, all_slots=False):
    wf = load("c6-scheduling-draft-assistant.json")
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
    wf = load("c6-scheduling-draft-assistant.json")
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
    r2d = load("c7-detect-conflicting-events.json")
    ns = [n for n in r2d["nodes"] if n["name"] == "Notify Slack"]
    check(len(ns) == 1 and ns[0]["parameters"]["channelId"]["value"] == CHANNEL_EXPR
          and "C08HH2DTVK6" not in json.dumps(r2d), "R2d posts to the sheet's channel (default #calendar), never #scheduling")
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


def c2_live_run(cal, pid, snap=None, after_query=None, fresh_error=False, static=None, gone=False, now=None,
                keep_nudges=False):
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
    # v2: neighbour nudges are checked in test_v2_review_fixes; the v1 state rows
    # look at one meeting, so they are set aside here.
    plan["nudges"] = [a for a in plan["actions"] if a["op"] == "nudge"]
    if not keep_nudges:
        plan["actions"] = [a for a in plan["actions"] if a["op"] != "nudge"]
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
            # Move Buffer PATCHes the whole body; Google merges the private properties.
            cal.ev[a["bufferId"]].update(copy.deepcopy({k: a["body"][k] for k in ("summary", "start", "end", "description", "location")}))
            cal.priv(a["bufferId"]).update(a["body"]["extendedProperties"]["private"])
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
        elif op == "nudge":
            per.append([S(stamp(a), "Nudge Neighbour", i)])
        else:
            per.append([S(unmark(a), "Unmark Buffer Made", i),
                        S(delete(a), "Delete Retired Buffer", i, "Unmark Buffer Made")])
    if not by_node:
        return [s for chain in per for s in chain]
    order = ["Tag Meeting", "Create Buffer", "Mark Buffer Made", "Move Buffer", "Stamp After Move", "Delete Buffer",
             "Stamp After Delete", "Unmark Buffer Made", "Delete Retired Buffer", "Delete Orphan Buffer", "Nudge Neighbour"]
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
    check(set(st) <= {"c2DryRun", "c2DrySpan", "crTableDay"} and "c2Span" not in st and "c2Seen" not in st,
          "dry run keeps only its preview memory (and its own neighbour memory)", str(list(st)))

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
    check(sorted(b["summary"] for b in cal.buffers("L")) == ["🚌 Travel from Client Lunch (Acme)", "🚌 Travel to Client Lunch (Acme)"] and all(b["extendedProperties"]["private"]["aosBufferFor"] == "Client Lunch (Acme)" and b["description"].startswith("For: Client Lunch (Acme)") for b in cal.buffers("L")) and len(cal.buffers("L")) == 2,
          "S04 rename updates the meeting name in both buffers", str([b["summary"] for b in cal.buffers("L")]))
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
    # S29 no buffers for a strict 0/0 type (v2: Check-in now falls back to DEFAULT), series masters and Reclaim blocks
    for e_ in (ev("q", "P+ Daily Connect", iso(d, "09:00"), iso(d, "09:30")),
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
    cal.ev["L"]["summary"] = "P+ Daily Connect"
    plan = c2_live_run(cal, "L")
    check(ops(plan) == ["retire", "retire"], "S33 a type without buffers (strict 0/0) retires both", str(plan["actions"]))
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
    check(ops(plan) == ["create"] and plan["actions"][0]["side"] == "after",
          "S43 a meeting in progress gets its after-buffer; its before-buffer is over, so it is not written (fix 7)",
          str(plan["actions"]))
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
              dm[0]["type"] == "n8n-nodes-base.slack" and dm[0]["parameters"]["channelId"]["value"] == CHANNEL_EXPR,
              "S21 %s reports a failed write to #calendar" % w)
    check([c["node"] for c in c2["connections"]["Unmark Buffer Made"]["main"][0]] == ["Delete Retired Buffer"],
          "S23 Delete Retired Buffer runs only on a successful unmark")


# ------------------------------------------------------------------ v2 (2026-12-25)
# Meeting type from aosMeetingType / color / flight / title / conference window /
# DEFAULT; travel for in-person events; flights; Conferences table; [C3].
def engine_js(tail, rules=None, conferences=None):
    js = code_of(load("c1-calendar-rule-check.json"), "Brief Line").split("// [C1] Brief Line")[0]
    return js + "\nconst RULES = crWithConferences(crNormalizeRules(%s), %s);\n" % (
        json.dumps(RULES if rules is None else rules), json.dumps(conferences or [])) + tail


def conf_rows():
    with open(CONF_SEED, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def rules_with(**changes):
    """Seed rules with per-row overrides, e.g. rules_with(STEERCO={'color_ids': '3'})."""
    out = copy.deepcopy(RULES)
    for r in out:
        r.update(changes.get(r["rule_id"].replace("-", "_"), {}))
    return out


GUEST = [{"email": "alex@ahbadvisors.com", "self": True, "responseStatus": "accepted"},
         {"email": "pat@acme.com", "responseStatus": "accepted"}]
INTERNAL = [{"email": "alex@ahbadvisors.com", "self": True}, {"email": "kendra@ahbadvisors.com"}]


def test_v2_seed():
    by = {r["rule_id"]: r for r in RULES}
    check({"color_ids", "travel_included"} <= set(RULES[0]), "seed has color_ids and travel_included columns")
    check(len(RULES[0]) == 24 and len(RULES) == 19, "seed is 19 rows x 24 columns", "%d x %d" % (len(RULES), len(RULES[0])))
    want = {"STEERCO": ("30", "60"), "READOUT": ("30", "60"), "CONFERENCE": ("30", "30"), "DEFAULT": ("0", "10"),
            "TRAVEL": ("30", "30"), "LUNCH": ("30", "45"), "COFFEE": ("30", "45"), "KICKOFF": ("30", "15"),
            "WORKING": ("15", "15"), "MC-DAILY": ("0", "0")}
    for rid, (b, a) in want.items():
        check((by[rid]["buffer_before_min"], by[rid]["buffer_after_min"]) == (b, a), "seed %s is %s/%s" % (rid, b, a),
              str((by[rid]["buffer_before_min"], by[rid]["buffer_after_min"])))
    check(by["FLIGHT"]["buffer_after_min"] == "60", "seed FLIGHT: 60 min after landing")
    check(by["STEERCO"]["title_keywords"] == "steerco, steering committee, steer co", "seed STEERCO keywords")
    check(by["CONFERENCE"]["title_keywords"] == "", "review fix 1: CONFERENCE has no title keyword")
    check(by["BRADFORD"]["title_keywords"] == "Bradford Training" and (by["BRADFORD"]["buffer_before_min"], by["BRADFORD"]["buffer_after_min"]) == ("0", "30"),
          "BRADFORD row: keyword 'Bradford Training' only (last round), 0/30")
    check("P+ Daily Connect" in by["MC-DAILY"]["title_keywords"] and "Daily Connect" in by["MC-DAILY"]["title_keywords"],
          "review fix 11: MC-DAILY matches the real title")
    check({r["rule_id"] for r in RULES if crbool(r["travel_included"])} == {"LUNCH", "COFFEE", "COFFEE-GOTHAM", "CONFERENCE", "FLIGHT", "BRADFORD"},
          "travel already included for lunch, coffee, conference, flights and Bradford")
    check(all(not r["color_ids"] for r in RULES), "seed colors start blank (Kendra fills them on 1/4)")
    c = conf_rows()
    check(len(c) == 5 and c[0]["name"] == "CES 2027" and c[0]["city"] == "Las Vegas" and
          (c[0]["start_date"], c[0]["end_date"], c[0]["active"]) == ("2027-01-05", "2027-01-08", "true") and
          "Fontainebleau" in c[0]["venues"] and "LVCC" in c[0]["venues"], "conferences seed: CES 2027 with venues", str(c))
    check([(r["name"], r["timezone"]) for r in c] == [("CES 2027", "America/Los_Angeles"), ("IAB ALM 2027", "America/Chicago"),
          ("POSSIBLE Miami 2027", "America/New_York"), ("Cannes Lions 2027", "Europe/Paris"), ("Advertising Week New York 2027", "America/New_York")],
          "conferences seed: every row names its time zone", str(c))
    check(c[4]["active"] == "false" and not c[4]["city"],
          "conferences seed: AWNY stays off with no city, so ordinary NYC meetings never count as conference", str(c[4]))


def crbool(v):
    return str(v).strip().lower() in ("true", "yes", "y", "1")


IN_PERSON = ["Gotham, 12 E 12th St", "Avra 48th Street", "Avra Madison, 14 E 60th St, New York, NY 10022, USA",
             "The Venetian Expo, 201 Sands Ave, Las Vegas, NV 89169", "1500 Broadway", "Pilates studio",
             "Ambassadors Clubhouse", "10 Downing St, London SW1A 2AA", "Le Bernardin restaurant",
             "Wynn Las Vegas Resort"]
NOT_IN_PERSON = ["", "Zoom", "https://us02web.zoom.us/j/123456789", "Google Meet", "Microsoft Teams Meeting",
                 "meet.google.com/abc-defg-hij", "+1 (212) 555-1234", "Phone call", "Kennedy Intl JFK",
                 "Conference Room 4B", "New York, NY", "TBD", "123 Main St / Zoom", "Webex", "calendly.com/acme",
                 "Alex to call Pat", "Dial-in: 646 558 8656"]


def test_v2_in_person():
    out, _ = run(engine_js("return [%s.map(crIsInPerson), %s.map(crIsInPerson)];" %
                           (json.dumps(IN_PERSON), json.dumps(NOT_IN_PERSON))))
    for loc, v in zip(IN_PERSON, out[0]):
        check(v is True, "in person: %r" % loc)
    for loc, v in zip(NOT_IN_PERSON, out[1]):
        check(v is False, "not in person (when in doubt, no): %r" % loc)


FLIGHTS = [  # synthetic, in the formats Vimcal and Gmail use on Alex's calendar
    ("✈️ Flight DL 607 | JFK to LAS", "", ("JFK", "LAS", "domestic", 75, 90, 0)),
    ("✈️ Flight | JFK to SCL | LA0533", "", ("JFK", "SCL", "international", 75, 150, 0)),
    ("✈️ Flight | SCL to PUQ  | LA0083", "", ("SCL", "PUQ", "international", 45, 150, 0)),
    ("Flight to San Antonio (DL 1166)", "Kennedy Intl JFK", ("JFK", "SAT", "domestic", 75, 90, 0)),
    ("Flight to Kennedy Intl (DL 1166)", "San Antonio SAT", ("SAT", "JFK", "domestic", 45, 90, 0)),
    ("B6 1234 LGA to BOS", "", ("LGA", "BOS", "domestic", 30, 90, 0)),
    ("UA 88 EWR-LHR", "", ("EWR", "LHR", "international", 75, 150, 0)),
    ("Flight to Vegas", "", ("", "LAS", "domestic", 75, 90, 1)),
    ("✈️ Flight to Lisbon", "", ("", "LIS", "international", 75, 150, 1)),
]
NOT_FLIGHTS = ["Q1 2027 planning", "Flight review with Acme", "Intro: JFK office team", "AHB | Calendar Management",
               "Readout for MCM to LAS team", "Flights of fancy", "CES 2027 prep"]


def test_v2_flights():
    evs = [{"summary": t, "location": l} for t, l, _ in FLIGHTS]
    out, _ = run(engine_js("return [%s.map(crFlightInfo), %s.map(t => crFlightInfo({ summary: t }))];" %
                           (json.dumps(evs), json.dumps(NOT_FLIGHTS))))
    for (title, _, want), got in zip(FLIGHTS, out[0]):
        ok = got and (got["dep"], got["arr"], got["scope"], got["toAirport"], got["atAirport"], len(got["flags"])) == want
        check(ok, "flight %r -> %s" % (title, want), str(got))
    for title, got in zip(NOT_FLIGHTS, out[1]):
        check(got is None, "not a flight: %r" % title, str(got))


def needs(events, rules=None, conferences=None):
    out, _ = run(engine_js("return %s.map(e => { const n = crBufferNeeds(e, RULES); const c = crClassify(e, RULES); "
                           "return [c ? c.id : null, n.before.min, n.after.min, n.before.label, n.after.label, n.notes]; });"
                           % json.dumps(events), rules, conferences))
    return out


def test_v2_classify():
    d = "2026-12-22"
    E = lambda title, **kw: ev("x", title, kw.pop("start", iso(d, "10:00")), kw.pop("end", iso(d, "11:00")), **kw)
    rules = rules_with(STEERCO={"color_ids": "3"}, CONFERENCE={"color_ids": "10"}, READOUT={"color_ids": "3"})
    cases = [
        ("color alone sets the type (no type word)", E("Weekly sync", colorId="3", attendees=GUEST), "READOUT"),
        ("saved property beats color", E("Weekly sync", colorId="10",
            extendedProperties={"private": {"aosMeetingType": "STEERCO"}}, attendees=GUEST), "STEERCO"),
        ("unknown saved property falls through to color", E("Weekly sync", colorId="10",
            extendedProperties={"private": {"aosMeetingType": "NOPE"}}, attendees=GUEST), "CONFERENCE"),
        ("title keyword still works", E("Acme steerco", attendees=GUEST), "STEERCO"),
        ("steering committee keyword", E("Q1 Steering Committee", attendees=GUEST), "STEERCO"),
        ("color beats title", E("Acme readout", colorId="10", attendees=GUEST), "CONFERENCE"),
        ("flight beats a title keyword", E("Flight to Las Vegas conference (DL 1)"), "FLIGHT"),
        ("color beats flight detection", E("✈️ Flight DL 607 | JFK to LAS", colorId="10"), "CONFERENCE"),
        ("untyped meeting with a guest is DEFAULT", E("Acme catch-up", attendees=GUEST), "DEFAULT"),
        ("internal meeting with Kendra is DEFAULT", E("AHB | weekly", attendees=INTERNAL), "DEFAULT"),
        ("no guests: no DEFAULT", E("Think time", solo=True), None),
        ("only Alex invited: no DEFAULT", E("Think time", attendees=[{"email": "alex@ahbadvisors.com", "self": True}]), None),
        ("a room is not a guest", E("Think time", attendees=[{"email": "room@resource.calendar.google.com", "resource": True}]), None),
        ("out of office is never DEFAULT", E("OOO", eventType="outOfOffice", attendees=GUEST), None),
        ("Mastercard daily stays MC-DAILY", E("FW: P+ Daily Connect", attendees=GUEST), "MC-DAILY"),
        ("work block stays a block", E("W: Work Block 1", attendees=GUEST), "WORK-BLOCK"),
    ]
    out, _ = run(engine_js("return %s.map(e => { const r = crClassify(e, RULES); return r ? r.id : null; });"
                           % json.dumps([c[1] for c in cases]), rules))
    for (name, _, want), got in zip(cases, out):
        check(got == want, "classify: " + name, "%s != %s" % (got, want))
    # Conferences window (CES 2027, Las Vegas, 1/5-1/8).
    j = lambda day, **kw: ev("c", kw.pop("title", "Acme catch-up"), iso(day, "10:00"), iso(day, "10:30"), **kw)
    cases = [
        ("in the window, outside guest, Vegas location -> CONFERENCE", j("2027-01-06", location="Wynn Las Vegas", attendees=GUEST), "CONFERENCE"),
        ("conference name in the location", j("2027-01-07", location="CES 2027 booth 4", attendees=GUEST), "CONFERENCE"),
        ("internal guests only -> DEFAULT", j("2027-01-06", location="Wynn Las Vegas", attendees=INTERNAL), "DEFAULT"),
        ("after the window -> DEFAULT", j("2027-01-12", location="Wynn Las Vegas", attendees=GUEST), "DEFAULT"),
        ("Zoom during CES -> DEFAULT", j("2027-01-06", location="Zoom", attendees=GUEST), "DEFAULT"),
        ("a title keyword wins over the window", j("2027-01-06", title="Lunch with Acme", location="Wynn Las Vegas", attendees=GUEST), "LUNCH"),
    ]
    out, _ = run(engine_js("return %s.map(e => { const r = crClassify(e, RULES); return r ? r.id : null; });"
                           % json.dumps([c[1] for c in cases]), None, conf_rows()))
    for (name, _, want), got in zip(cases, out):
        check(got == want, "conference: " + name, "%s != %s" % (got, want))
    out, _ = run(engine_js("return [crNormalizeConferences(%s).length, crNormalizeConferences([{error: 'x'}]).length, "
                           "crNormalizeConferences([{ name: 'X', city: 'Y', start_date: '2027-02-02', end_date: '2027-02-01', active: 'true' }]).length,"
                           "crNormalizeConferences(%s).length];" %
                           (json.dumps(conf_rows()), json.dumps([dict(conf_rows()[0], active="false")]))))
    check(out == [4, 0, 0, 0], "Conferences rows: a failed read, a reversed window or an inactive row give no window", str(out))

    # Buffer minutes per side.
    addr = "Avra Madison, 14 E 60th St, New York, NY 10022"
    evs = [
        E("Acme catch-up", attendees=GUEST),                                   # DEFAULT 0/10
        E("Acme catch-up", attendees=GUEST, location=addr),                    # + travel
        E("Acme steerco", attendees=GUEST, location=addr),                     # 30+30 / 60+30
        E("Lunch with Pat", location=addr),                                    # travel included
        E("Coffee with Pat", location="Gotham, 12 E 12th St"),                 # Gotham 15/15
        E("FW: P+ Daily Connect", attendees=GUEST, location=addr),             # strict 0/0
        E("W: Work Block 1", location=addr),                                   # yields
        E("Pilates", location="Pilates studio", solo=True),                    # travel only
        E("Acme check-in", attendees=GUEST, location=addr),                    # no type buffer, travel
        E("Acme catch-up", attendees=GUEST, location="Zoom"),                  # no travel
        E("Acme catch-up", attendees=[GUEST[0] | {"responseStatus": "declined"}, GUEST[1]], location=addr),
        {"id": "ad", "summary": "Acme day", "start": {"date": d}, "end": {"date": "2026-12-23"}, "location": addr},
        E("✈️ Flight DL 607 | JFK to LAS", solo=True),
        E("Flight to Vegas", solo=True),
    ]
    got = needs(evs)
    want = [("DEFAULT", 0, 10, "", ""), ("DEFAULT", 30, 40, "travel", "30 travel + 10"),
            ("STEERCO", 60, 90, "30 travel + 30", "30 travel + 60"), ("LUNCH", 30, 45, "", ""),
            ("COFFEE-GOTHAM", 15, 15, "", ""), ("MC-DAILY", 0, 0, "", ""), ("WORK-BLOCK", 0, 0, "", ""),
            (None, 30, 30, "travel", "travel"), ("CHECKIN", 30, 40, "travel", "30 travel + 10"), ("DEFAULT", 0, 10, "", ""),
            ("DEFAULT", 0, 0, "", ""), (None, 0, 0, "", ""),
            ("FLIGHT", 165, 60, "75 to JFK + 90 at airport", "after landing"),
            ("FLIGHT", 165, 60, "75 to airport + 90 at airport, check airports", "after landing")]
    names = ["default", "default in person", "steerco in person", "lunch at an address", "Gotham coffee",
             "Mastercard daily", "work block", "personal event at a venue", "check-in in person", "Zoom",
             "declined", "all-day", "flight", "flight, airport unknown"]
    for n, w, g in zip(names, want, got):
        check(tuple(g[:5]) == w, "buffer minutes: " + n, "%s != %s" % (g[:5], w))
    check(got[13][5] and "departure airport not found" in got[13][5][0], "an unknown airport is flagged", str(got[13]))
    # Switches: TRAVEL or DEFAULT inactive.
    off = needs(evs[:2], rules_with(TRAVEL={"active": "false"}))
    check([tuple(x[1:3]) for x in off] == [(0, 10), (0, 10)], "TRAVEL inactive: no travel added", str(off))
    off = needs(evs[:1], rules_with(DEFAULT={"active": "false"}))
    check(off[0][:3] == [None, 0, 0], "DEFAULT inactive: untyped meetings get nothing", str(off))
    off = needs(evs[12:13], rules_with(FLIGHT={"active": "false"}))
    check(off[0][0] != "FLIGHT" and off[0][1] == 0, "FLIGHT inactive: no airport buffer", str(off))


def test_v2_r2c():
    d = "2026-12-18"   # Friday
    addr = "1500 Broadway, New York, NY 10036"
    busy = [ev("ip", "Acme catch-up", iso(d, "12:00"), iso(d, "13:00"), location=addr, attendees=GUEST),
            ev("fl", "✈️ Flight DL 607 | JFK to LAS", iso("2026-12-21", "15:00"), iso("2026-12-21", "18:00")),
            ev("st", "Acme steerco", iso("2026-12-22", "10:00"), iso("2026-12-22", "11:00"), attendees=GUEST)]
    windows = [(_dt(iso(d, "11:30")), _dt(iso(d, "13:40"))),                       # 30 before, 30+10 after
               (_dt(iso("2026-12-21", "12:15")), _dt(iso("2026-12-21", "19:00"))),  # 165 before, 60 after
               (_dt(iso("2026-12-22", "09:30")), _dt(iso("2026-12-22", "12:00")))]  # 30 / 60
    total = 0
    for mtype, known in (("other", True), ("intro", False), ("bd", True), ("check-in", True)):
        o = r2c(mtype, busy, sender_known=known, all_slots=True)
        for s in o["slots"]:
            a, b = _dt(s["startISO"]), _dt(s["endISO"])
            total += 1
            hit = [w for w in windows if a < w[1] and b > w[0]]
            check(not hit, "R2c never offers a time inside a C2 buffer (%s, %s %s)" % (mtype, s["Date"], s["Start"]))
    check(total > 50, "R2c v2 buffer check covers a meaningful number of times", str(total))
    o = r2c("intro", busy, sender_known=False, all_slots=True)
    fri = [s["Start"] for s in o["slots"] if s["Date"].startswith("Friday, December 18")]
    check("11:00 AM ET" in fri and "2:00 PM ET" in fri and "1:30 PM ET" not in fri,
          "R2c keeps travel clear around an in-person meeting (30 before, 40 after)", str(fri))
    o = r2c("steerco", [], duration=60)
    check(o["ruleId"] == "STEERCO" and "30 min clear before, 60 after" in o["ruleNote"], "R2c knows the steerco type", o["ruleNote"])
    wf = load("c6-scheduling-draft-assistant.json")
    check(wf["connections"]["Get Calendar Rules"]["main"][0][0]["node"] == "Get Conferences" and
          wf["connections"]["Get Conferences"]["main"][0][0]["node"] == "Get Calendar Settings" and
          wf["connections"]["Get Calendar Settings"]["main"][0][0]["node"] == "Get Away" and
          wf["connections"]["Get Away"]["main"][0][0]["node"] == "Slot Engine (Code)", "R2c reads Conferences, Calendar Settings and Away before slots")
    gc = [n for n in wf["nodes"] if n["name"] == "Get Conferences"][0]
    check(gc.get("onError") == "continueRegularOutput" and "Conferences_Table_Id" in json.dumps(gc),
          "R2c Conferences read is optional (continues without the table)")
    schema = json.loads([n for n in wf["nodes"] if n["name"] == "Extract Parser"][0]["parameters"]["inputSchema"])
    check({"steerco", "conference"} <= set(schema["properties"]["Meeting type"]["enum"]), "R2c extract knows steerco and conference")
    sm = [n for n in wf["nodes"] if n["name"] == "Extract with AI"][0]["parameters"]["options"]["systemMessage"]
    check(sm.count('ALSO RETURN "Meeting type"') == 1 and "- steerco:" in sm, "R2c addendum replaced once, not stacked")
    cl = json.dumps([n for n in wf["nodes"] if n["name"] == "Classify with AI"][0]["parameters"])
    check("$('Flatten Messages').first().json.messagesText" in cl, "R2c keeps the 12/25 classifier fix")
    check([n["parameters"]["path"] for n in wf["nodes"] if n["type"].endswith("webhook")] ==
          ["d3f7a9c2-6b1e-4a80-9d54-scheduling2c01"], "R2c webhook path unchanged")
    # With the Conferences table missing (node errored), the slot engine still runs.
    nodes = {"Search Window Fields": [{"durationMinutes": 30, "searchStartDate": "2026-12-16", "searchEndDate": "2026-12-30"}],
             "Extract with AI": [{"output": {"Meeting type": "other"}}], "Aggregate Busy Events": [{"data": busy}],
             "Get Calendar Rules": RULES, "Get Conferences": [{"error": {"message": "variable missing"}}]}
    out, _ = run(code_of(wf, "Slot Engine (Code)"), nodes=nodes, now=NOW_MS)
    check(out[0]["json"]["slotCount"] == 3, "R2c works when the Conferences read failed")


def untyped_js():
    src = os.path.join(REPO, "n8n", "code-nodes")
    with open(os.path.join(src, "calendar-rules-engine.js"), encoding="utf-8") as a, \
            open(os.path.join(src, "c1-untyped-list.js"), encoding="utf-8") as b:
        return a.read() + "\n" + b.read()


def test_v2_untyped_list_off():
    c1 = load("c1-calendar-rule-check.json")
    check(not any("Untyped" in n["name"] for n in c1["nodes"]), "the Slack morning list is off in C1 (replaced by C3)")
    # The code is kept; it still runs (source, not shipped).
    now = 1797238800000 + 86400000   # Tue 2026-12-15 09:00Z
    up = "2026-12-15T12:00:00Z"
    mk = lambda i, title, a, b, **kw: dict(ev(i, title, iso("2026-12-22", a), iso("2026-12-22", b),
                                              updated=up, created=up, attendees=GUEST), **kw)
    evs = [mk("a", "Acme review", "10:00", "11:00"), mk("b", "Quick sync", "12:00", "12:30"),
           mk("c", "AHB | weekly", "14:00", "15:00", attendees=INTERNAL),
           mk("d", "Acme weekly", "15:00", "16:00", recurringEventId="series1"), mk("e", "Acme readout", "16:00", "17:00")]
    out, st = run(untyped_js(), nodes={"Get Calendar Rules (Untyped)": RULES}, inp=evs, now=now)
    t = out[0]["json"]["text"] if out else ""
    check(out and out[0]["json"]["count"] == 4 and "Acme readout" not in t and "other meeting" not in t,
          "untyped list: every untyped meeting, no importance filter (flag off)", t)
    js = untyped_js().replace("const ONLY_LIKELY_IMPORTANT = false;", "const ONLY_LIKELY_IMPORTANT = true;")
    out_f, _ = run(js, nodes={"Get Calendar Rules (Untyped)": RULES}, inp=evs, now=now)
    t = out_f[0]["json"]["text"] if out_f else ""
    check(out_f and out_f[0]["json"]["count"] == 1 and "3 other meetings got the default 10-minute buffer" in t,
          "untyped list: the importance filter still works behind its flag", t)
    out2, _ = run(untyped_js(), nodes={"Get Calendar Rules (Untyped)": RULES}, inp=evs, now=now, static=st)
    check(out2 == [], "untyped list does not repeat a meeting")


def test_v2_c2_state_rows():
    """C2-STATE-TABLE.md rows S46-S54 (v2 types, travel, flights). Check names start with the row id."""
    d = "2026-12-22"
    addr = "Avra Madison, 14 E 60th St, New York, NY 10022"
    sums = lambda plan: sorted((a["op"], a["side"], a.get("body", {}).get("summary", "") if a.get("body") else "",
                                a["line"].split("(")[-1].rstrip(")")) for a in plan["actions"])
    # S46 untyped meeting with a guest: one 10-minute after buffer.
    m = ev("D1", "Acme catch-up", iso(d, "10:00"), iso(d, "11:00"), attendees=GUEST)
    plan, _ = c2_plan([m], [m], None, vars=C2_LIVE, static={})
    check([(a["op"], a["side"]) for a in plan["actions"]] == [("create", "after")] and
          "11:00 AM–11:10 AM (10 min)" in plan["dmText"], "S46 untyped meeting gets a 10-minute after buffer", plan["dmText"])
    # S47 never DEFAULT: no guest, declined, Alex Time, Mastercard daily, all-day.
    for name, e in (("no guest", ev("N1", "Think time", iso(d, "10:00"), iso(d, "11:00"), solo=True)),
                    ("declined", ev("N2", "Acme catch-up", iso(d, "10:00"), iso(d, "11:00"),
                                    attendees=[GUEST[0] | {"responseStatus": "declined"}, GUEST[1]])),
                    ("Alex Time", ev("N3", "P: ALEX TIME", iso(d, "10:00"), iso(d, "11:00"), attendees=GUEST)),
                    ("Mastercard daily", ev("N4", "FW: P+ Daily Connect", iso(d, "09:00"), iso(d, "09:30"), attendees=GUEST)),
                    ("all-day", {"id": "N5", "summary": "Acme", "status": "confirmed", "start": {"date": d},
                                 "end": {"date": "2026-12-23"}, "attendees": GUEST})):
        plan, _ = c2_plan([e], [e], None, vars=C2_LIVE, static={})
        check(plan["actions"] == [], "S47 no default buffer: " + name, str(plan["actions"]))
    # S48 in person: one buffer per side, travel + type, labelled; lunch keeps 30/45.
    s = ev("ST", "Acme steerco", iso(d, "13:00"), iso(d, "14:00"), attendees=GUEST, location=addr)
    plan, _ = c2_plan([s], [s], None, vars=C2_LIVE, static={})
    bodies = {a["side"]: a["body"]["summary"] + "|" + a["body"]["extendedProperties"]["private"]["aosBufferFor"] for a in plan["actions"] if a["op"] == "create"}
    check(bodies == {"before": "🚌 Travel to Acme steerco|Acme steerco (30 travel + 30)", "after": "🚌 Travel from Acme steerco|Acme steerco (30 travel + 60)"},
          "S48 in-person steerco: travel + type in one buffer per side, labelled", str(bodies))
    check("12:00 PM–1:00 PM (60 min)" in plan["dmText"] and "2:00 PM–3:30 PM (90 min)" in plan["dmText"],
          "S48 in-person steerco: 60 before, 90 after", plan["dmText"])
    l = ev("LU", "Lunch with Pat", iso(d, "12:30"), iso(d, "13:30"), location=addr)
    plan, _ = c2_plan([l], [l], None, vars=C2_LIVE, static={})
    check(sorted(a["body"]["summary"] for a in plan["actions"]) == ["🚌 Travel from Lunch with Pat", "🚌 Travel to Lunch with Pat"] and
          "12:00 PM–12:30 PM (30 min)" in plan["dmText"] and "1:30 PM–2:15 PM (45 min)" in plan["dmText"],
          "S48 lunch at an address keeps 30/45 (travel included)", plan["dmText"])
    # S49 an address is added to a meeting that already has its buffers: same sides, moved and retitled.
    cal = FakeCal([m])
    c2_converge(cal, "D1")
    after_id = cal.by_side("D1")["after"][0]["id"]
    cal.ev["D1"]["location"] = addr
    runs = c2_converge(cal, "D1")
    sides = cal.by_side("D1")
    check(runs is not None and sorted(runs[0]) == ["create", "move"] and sides["after"][0]["id"] == after_id and
          sides["after"][0]["summary"] == "🚌 Travel from Acme catch-up" and sides["before"][0]["summary"] == "🚌 Travel to Acme catch-up" and
          sides["before"][0]["location"] == addr and sides["after"][0]["location"] == "" and
          sides["after"][0]["extendedProperties"]["private"]["aosBufferFor"] == "Acme catch-up (30 travel + 10)" and
          sides["before"][0]["extendedProperties"]["private"]["aosBufferFor"] == "Acme catch-up (travel)",
          "S49 address added: the after buffer grows in place, a before buffer is added", str(c2_state(cal, "D1")))
    check(not any(k.startswith("aosBufferSuppressed") and v == "1" for k, v in cal.priv("D1").items()), "S49 nothing suppressed")
    # S50 a color turns a DEFAULT meeting into a steerco (rules with a color for STEERCO).
    global RULES
    saved = RULES
    try:
        RULES = rules_with(STEERCO={"color_ids": "3"})
        cal = FakeCal([m])
        c2_converge(cal, "D1")
        cal.ev["D1"]["colorId"] = "3"
        runs = c2_converge(cal, "D1")
        check(runs is not None and sorted(runs[0]) == ["create", "move"], "S50 color set: steerco buffers replace the default", str(runs))
        c2_ok(cal, "D1", {"before": ("14:30", "15:00"), "after": ("16:00", "17:00")}, "S50 color set")
        # S51 C3 writes aosMeetingType: it wins over the color.
        cal.patch_private("D1", {"aosMeetingType": "DEFAULT"})
        runs = c2_converge(cal, "D1")
        check(runs is not None and sorted(runs[0]) == ["move", "retire"], "S51 saved type DEFAULT beats the steerco color", str(runs))
        c2_ok(cal, "D1", {"after": ("16:00", "16:10")}, "S51 saved type")
    finally:
        RULES = saved
    # S52 flights: before = travel to the airport + time there, after = 60 min.
    f = ev("FL", "✈️ Flight | JFK to SCL | LA0533", "2027-01-18T20:15:00-05:00", "2027-01-19T05:50:00-05:00")
    plan, _ = c2_plan([f], [f], None, vars=C2_LIVE, static={})
    b = {a["side"]: (a["body"]["summary"] + "|" + a["body"]["extendedProperties"]["private"]["aosBufferFor"], a["line"]) for a in plan["actions"]}
    check(b["travel"][0] == "🚌 Travel to JFK|✈️ Flight | JFK to SCL | LA0533 (75 to JFK)" and "4:30 PM–5:45 PM (75 min)" in b["travel"][1] and
          b["before"][0] == "✈️ Airport|✈️ Flight | JFK to SCL | LA0533 (150 at airport)" and "5:45 PM–8:15 PM (150 min)" in b["before"][1],
          "S52 international flight from JFK: 225 min before", str(b))
    check("(60 min)" in b["after"][1] and b["after"][0].startswith("🛬 Landing|") and b["after"][0].endswith("(after landing)"), "S52 60 min after landing", str(b))
    u = ev("FU", "Flight to Vegas", iso(d, "15:00"), iso(d, "18:00"))
    plan, _ = c2_plan([u], [u], None, vars={}, static={})
    check("(75 min)" in plan["dmText"] and ":warning: flight: departure airport not found" in plan["dmText"],
          "S52 unknown airport: domestic, 75 min, flagged in the DM", plan["dmText"])
    # S53 a video location never adds travel.
    z = ev("Z1", "Acme catch-up", iso(d, "10:00"), iso(d, "11:00"), attendees=GUEST, location="https://zoom.us/j/1")
    plan, _ = c2_plan([z], [z], None, vars=C2_LIVE, static={})
    check([(a["op"], a["side"]) for a in plan["actions"]] == [("create", "after")] and "(10 min)" in plan["dmText"],
          "S53 Zoom location: default buffer only", plan["dmText"])
    # S54 a meeting inside the CES window: CONFERENCE 30/30, no extra travel.
    c = ev("CE", "Acme catch-up", iso("2027-01-06", "10:00"), iso("2027-01-06", "10:30"), attendees=GUEST,
           location="Wynn Las Vegas, 3131 S Las Vegas Blvd, Las Vegas, NV 89109")
    plan, _ = c2_plan([c], [c], None, vars=C2_LIVE, static={}, confs=conf_rows())
    check("6:30 AM–7:00 AM PT (30 min; 9:30 AM–10:00 AM ET)" in plan["dmText"] and "7:30 AM–8:00 AM PT (30 min; 10:30 AM–11:00 AM ET)" in plan["dmText"]
          and "Acme catch-up*, Wed 1/6 7:00 AM PT" in plan["dmText"],
          "S54 CES meeting: 30/30 from the Conferences window, printed in PT with ET alongside", plan["dmText"])
    plan, _ = c2_plan([c], [c], None, vars=C2_LIVE, static={}, confs=[{"error": {"message": "no table"}}])
    check("(40 min)" in plan["dmText"] and "(30 min)" in plan["dmText"],
          "S54 Conferences table missing: the meeting is DEFAULT plus travel", plan["dmText"])
    c2 = load("c2-calendar-buffers.json")
    nx = lambda n: [x["node"] for x in c2["connections"][n]["main"][0]]
    check(nx("Get Calendar Rules") == ["Get Conferences"] and nx("Get Conferences") == ["Get Calendar Settings"] and nx("Get Calendar Settings") == ["Get Away"]
          and nx("Get Away") == ["Get Nearby Events"],
          "S54 C2 reads Conferences, Calendar Settings and Away between the rules and the nearby events")


C3_FIELD = "mt-field"
C3_OPTIONS = [{"id": "o-steer", "name": "Steerco", "orderindex": 0}, {"id": "o-read", "name": "Readout", "orderindex": 1},
              {"id": "o-kick", "name": "Kickoff", "orderindex": 2}, {"id": "o-work", "name": "Working session", "orderindex": 3},
              {"id": "o-conf", "name": "Conference", "orderindex": 4}, {"id": "o-reg", "name": "Regular", "orderindex": 5},
              {"id": "o-x", "name": "Lunch-ish", "orderindex": 6}]


def c3_task(tid, value, gcal, updated="1700000000000"):
    fields = [{"id": C3_FIELD, "name": "Meeting type", "type": "drop_down", "value": value,
               "type_config": {"options": C3_OPTIONS}}]
    if gcal is not None:
        fields.append({"id": "f776c228-cef3-4405-aad5-0b279e2dcb8f", "name": "gCal ID", "type": "short_text", "value": gcal})
    return {"id": tid, "name": "[2026-12-22] Acme " + tid, "url": "https://app.clickup.com/t/" + tid,
            "date_updated": updated, "custom_fields": fields}


def test_c3():
    wf = load("c3-meeting-type-sync.json")
    plan_js, decide_js, remember_js = (code_of(wf, n) for n in ("Plan Type Sync", "Decide Type Writes", "Remember Writes"))
    V = {"ClickUp_Meeting_Type_Field_Id": C3_FIELD}

    def plan(tasks, vars=None, static=None, pages=None, rules=None):
        inp = pages if pages is not None else [{"tasks": tasks}]
        out, st = run(plan_js, nodes={"Get Agenda Tasks": inp, "Get Calendar Rules": RULES if rules is None else rules},
                      inp=RULES, vars=V if vars is None else vars, static=static if static is not None else {})
        return [o["json"] for o in out], st

    # Mapping: every dropdown option, by orderindex and by option id.
    tasks = [c3_task("t%d" % i, i, "g%d" % i) for i in range(6)] + [c3_task("tid", "o-read", "gid")]
    p, _ = plan(tasks)
    check([x["ruleId"] for x in p] == ["STEERCO", "READOUT", "KICKOFF", "WORKING", "CONFERENCE", "DEFAULT", "READOUT"],
          "C3 maps Steerco/Readout/Kickoff/Working session/Conference/Regular to rule ids", str([x["ruleId"] for x in p]))
    check(all(not x.get("problem") for x in p) and [x["gcalId"] for x in p][:2] == ["g0", "g1"], "C3 reads the gCal ID field")
    # Two pages, one duplicate task: each task once.
    p, _ = plan(None, pages=[{"tasks": tasks[:2]}, {"tasks": tasks[1:3]}])
    check([x["taskId"] for x in p] == ["t0", "t1", "t2"], "C3 reads every page and de-duplicates tasks", str(p))
    # Unknown option, custom map, missing gCal ID, empty field, no field id.
    p, _ = plan([c3_task("u", 6, "gu")])
    check(len(p) == 1 and p[0]["problem"] == "unknown option" and not p[0]["ruleId"], "C3: an unknown option is a problem, never written", str(p))
    p, _ = plan([c3_task("u", 6, "gu")], vars=dict(V, Meeting_Type_Option_Map='{"o-x": "lunch"}'))
    check(p[0]["ruleId"] == "LUNCH" and not p[0].get("problem"), "C3: Meeting_Type_Option_Map adds or overrides an option", str(p))
    p, _ = plan([c3_task("m", 0, None), c3_task("m2", 0, "  ")])
    check([x["problem"] for x in p] == ["no gCal ID on the task"] * 2, "C3: a task with no gCal ID is a problem", str(p))
    p, _ = plan([c3_task("e", None, "ge"), c3_task("e2", "", "ge2"), c3_task("e3", None, None)])
    check([x["taskId"] for x in p] == ["e", "e2"] and all(x.get("probe") for x in p),
          "C3: an empty field C3 has no record of is probed once (re-import case); no gCal ID, nothing", str(p))
    p, _ = plan(tasks, vars={})
    check(p == [], "C3 does nothing until ClickUp_Meeting_Type_Field_Id is set")
    p, _ = plan(tasks, vars={"ClickUp_Meeting_Type_Field_Id": "pending"})
    check(p == [], "C3 does nothing while the field id is 'pending'")
    p, _ = plan(None, pages=[{"tasks": [{"id": "bad", "name": "x", "custom_fields": "garbage"}]}])
    check(p == [], "C3: a malformed task is skipped, not fatal", str(p))

    def decide(plans, reads, vars=None, static=None):
        out, st = run(decide_js, nodes={"Plan Type Sync": plans}, inp=reads, vars=vars or {},
                      static=static if static is not None else {})
        return out[0]["json"], st

    ev_ = lambda gid, mt=None, **kw: dict({"id": gid, "summary": "Acme review", "status": "confirmed",
                                           "extendedProperties": {"private": dict({"aosBufferMade_after": "b1"},
                                                                                  **({"aosMeetingType": mt} if mt else {}))}}, **kw)
    p, st = plan([c3_task("t0", 0, "g0"), c3_task("t1", 1, "g1"), c3_task("u", 6, "gu"), c3_task("m", 0, None),
                  c3_task("dl", 2, "gdel"), c3_task("cx", 2, "gcx")])
    reads = [ev_("g0"), ev_("g1", "READOUT"), {"error": {"message": "404"}}, {"error": {"message": "404"}},
             {"error": {"message": "410 - Resource has been deleted", "httpCode": "410"}}, ev_("gcx", status="cancelled")]
    # Plan only (default): nothing written, Kendra is told once.
    d, st2 = decide(p, reads, static=st)
    check(d["apply"] is False and d["writes"] == [] and d["anyWrites"] is False, "C3 is plan only unless Meeting_Type_Sync_Apply is 'true'")
    check("Acme review: (none) → STEERCO" in d["dmText"] and "Nothing was written" in d["dmText"], "C3 plan-only DM lists the would-be write", d["dmText"])
    check(d["dmText"].count("READOUT") == 0, "C3: an event already carrying the type is not listed (idempotent)", d["dmText"])
    for why in ('unknown option ("Lunch-ish")', "no gCal ID on the task", "the calendar event was deleted"):
        check(why in d["dmText"], "C3 tells Kendra: " + why, d["dmText"])
    check(d["dmText"].count("the calendar event was deleted") == 2, "C3: a cancelled or purged event is skipped", d["dmText"])
    d2, _ = decide(p, reads, static=st2)
    check(d2["anyDm"] is False, "C3 does not repeat the same plan or problem within a day", d2["dmText"])
    for v in ("True", " true", "yes"):
        dv, _ = decide(p, reads, vars={"Meeting_Type_Sync_Apply": v})
        check(dv["apply"] is False, "C3: only exactly 'true' applies (%r stays plan only)" % v)
    # Apply: one PATCH body per change, only the aosMeetingType key.
    d, st3 = decide(p, reads, vars={"Meeting_Type_Sync_Apply": "true"}, static=st)
    check([w["gcalId"] for w in d["writes"]] == ["g0"], "C3 applies only the event whose type differs", str(d["writes"]))
    check(d["writes"][0]["body"] == {"extendedProperties": {"private": {"aosMeetingType": "STEERCO"}}},
          "C3 writes only aosMeetingType (no title, no other key)", str(d["writes"][0]["body"]))
    check(st3["c3Done"].get("t1", {}).get("v") == "READOUT", "C3 remembers a task whose event already has the type")
    # Change of type on an already-typed event writes the new value.
    d, _ = decide([dict(p[1], ruleId="STEERCO")], [ev_("g1", "READOUT")], vars={"Meeting_Type_Sync_Apply": "true"})
    check([w["body"]["extendedProperties"]["private"]["aosMeetingType"] for w in d["writes"]] == ["STEERCO"],
          "C3 overwrites a different saved type")
    # Remember after a successful PATCH, then the next Plan skips both tasks (no event read).
    out, st4 = run(remember_js, nodes={"Split Writes": d["writes"] and [dict(d["writes"][0], gcalId="g1", taskId="t1")]},
                   inp=[ev_("g1", "STEERCO")], static=st3)
    check(out[0]["json"]["remembered"] == 1 and st4["c3Done"]["t1"]["v"] == "STEERCO", "C3 remembers a successful write")
    p2, _ = plan([c3_task("t1", 0, "g1")], static=st4)
    check(p2 == [], "C3: a remembered task with no change is not read again (idempotent)", str(p2))
    p3, _ = plan([c3_task("t1", 0, "g1", updated="1800000000000")], static=st4)
    check(len(p3) == 1, "C3: an edited task is checked again", str(p3))
    out, st5 = run(remember_js, nodes={"Split Writes": [{"gcalId": "g9", "taskId": "t9", "ruleId": "KICKOFF", "version": "1"}]},
                   inp=[ev_("g9", "READOUT")], static={})
    check(out[0]["json"]["remembered"] == 0, "C3 does not remember a write the event does not show")
    # Wiring and safety.
    # 2026-12-28: C3 carries the live export's active flag (see test_fresh_build_inactive).
    writers = [n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.httpRequest" and n["parameters"].get("method") in ("POST", "PATCH", "PUT", "DELETE")]
    check([n["name"] for n in writers] == ["Set Meeting Type"], "C3 has one calendar writer", str([n["name"] for n in writers]))
    con = wf["connections"]
    nx = lambda n, o=0: [x["node"] for x in con[n]["main"][o]]
    check(nx("Apply Writes?") == ["Split Writes"] and nx("Split Writes") == ["Set Meeting Type"] and
          nx("Set Meeting Type", 1) == ["DM Kendra (Set Meeting Type Failed)"], "C3 write path: apply gate, then PATCH, failures DM Kendra")
    check(nx("Field Id Set?") == ["Get Agenda Tasks"], "C3 reads ClickUp only once the field id is set")
    trig = [n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.scheduleTrigger"][0]
    check(trig["parameters"]["rule"]["interval"][0] == {"field": "minutes", "minutesInterval": 15}, "C3 runs every 15 minutes")
    get = [n for n in wf["nodes"] if n["name"] == "Get Agenda Tasks"][0]
    check("list/901107582941/task" in get["parameters"]["url"], "C3 reads the [R2a] agenda list")
    gev = [n for n in wf["nodes"] if n["name"] == "Get Event"][0]
    check(gev.get("onError") == "continueRegularOutput", "C3: a missing event does not stop the run")
    dms = [n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.slack"]
    check(dms and all(n["parameters"]["channelId"]["value"] == CHANNEL_EXPR for n in dms), "C3 posts only to the sheet's channel (default #calendar)")
    check(not any(n["type"].endswith("webhook") for n in wf["nodes"]), "C3 has no webhook")


def classify_ids(events, rules=None, conferences=None):
    out, _ = run(engine_js("return %s.map(e => { const r = crClassify(e, RULES); return r ? r.id : null; });"
                           % json.dumps(events), rules, conferences))
    return out


def test_v2_review_fixes():
    """Review round 2026-12-25 (adversarial BLOCK + edge-case notes). Check names start with the fix number."""
    d = "2026-12-22"
    E = lambda title, **kw: ev("x", title, kw.pop("start", iso(d, "10:00")), kw.pop("end", iso(d, "11:00")), **kw)
    addr = "14 E 60th St, New York, NY 10022"
    # 1 "conference" is not a title keyword.
    check(classify_ids([E("Conference call with Bob")]) == ["DEFAULT"], "1 'Conference call with Bob' is DEFAULT")
    check(classify_ids([E("Acme sync", colorId="10")], rules_with(CONFERENCE={"color_ids": "10"})) == ["CONFERENCE"],
          "1 CONFERENCE still comes from a color")
    # 2 + Alex (a): type buffers need a guest; Alex's own in-person events get travel only.
    got = needs([E("Lunch", solo=True), E("Dentist", location="123 Main St", solo=True),
                 E("Hold", location="Smith Bar", solo=True), E("Lunch", location="Avra, 14 E 60th St", solo=True),
                 E("Lunch", attendees=[{"email": "alex@ahbadvisors.com", "self": True},
                                       {"email": "room-4b@resource.calendar.google.com", "resource": True},
                                       {"email": "alexander.brownstein@mastercard.com"}], location=addr),
                 E("W: Work Block 1", location=addr, solo=True), E("P: ALEX TIME", location=addr, solo=True),
                 E("OOO", location=addr, eventType="outOfOffice", solo=True),
                 E("Dentist", location=addr, solo=True, transparency="transparent"),
                 E("Lunch with Pat", location=addr)])
    want = [(0, 0), (30, 30), (30, 30), (30, 30), (30, 30), (0, 0), (0, 0), (0, 0), (0, 0), (30, 45)]
    names = ["a solo 'Lunch' gets nothing", "a solo dentist at a street address gets travel only",
             "a solo hold at a bar gets travel only", "a solo lunch at an address gets travel, not lunch buffers",
             "Alex + a room + Alex's Mastercard address is solo: travel only", "a work block gets nothing",
             "Alex Time gets nothing", "out of office gets nothing", "a free (transparent) event gets nothing",
             "a lunch with a guest keeps 30/45"]
    for n, w, g in zip(names, want, got):
        check((g[1], g[2]) == w, "2 " + n, str(g))
    check(got[1][3] == "travel" and got[1][4] == "travel", "2 solo travel is labelled 'travel'", str(got[1]))
    # Alex (b): BRADFORD.
    got = needs([E("P: Bradford Training", solo=True), E("P: Bradford Training ", solo=True, location="Equinox gym, 14 E 61st St"),
                 E("Kendra training", attendees=INTERNAL), E("Call with Bradford re invoice")])
    check(got[0][:3] == ["BRADFORD", 0, 30], "b Bradford session (solo) gets 0 before, 30 after", str(got[0]))
    check(got[1][:3] == ["BRADFORD", 0, 30], "b Bradford at a gym address gets no extra travel", str(got[1]))
    check(got[2][0] == "DEFAULT", "b 'training' alone is not Bradford", str(got[2]))
    check(got[3][0] == "DEFAULT", "last round 4: 'Bradford' alone is not a training session", str(got[3]))
    # 3 creates_buffers false rows fall back to DEFAULT; strict 0/0 suppresses.
    got = needs([E("Acme check-in"), E("Europe sync with Zed"), E("FW: P+ Daily Connect")])
    check([(g[0], g[1], g[2]) for g in got] == [("CHECKIN", 0, 10), ("EUROPE", 0, 10), ("MC-DAILY", 0, 0)],
          "3 check-in and Europe get DEFAULT 0/10; the Mastercard daily (strict 0/0) gets none", str(got))
    # 4 neighbouring buffers.
    A = ev("A", "Acme steerco", iso(d, "10:00"), iso(d, "11:00"))          # after 60
    B = ev("B", "Beta readout", iso(d, "11:45"), iso(d, "12:45"))          # before 30
    plan_a, _ = c2_plan([A], [A, B], None, vars={}, static={})
    plan_b, _ = c2_plan([B], [A, B], None, vars={}, static={})
    check("11:00 AM–11:15 AM (15 min)" in plan_a["dmText"] and "11:15 AM–11:45 AM (30 min)" in plan_b["dmText"],
          "4 a 45-min gap is split: the next meeting's 30 before first, the rest (15) after", plan_a["dmText"] + plan_b["dmText"])
    B2 = ev("B", "Beta readout", iso(d, "11:20"), iso(d, "12:20"))         # gap 20 < 30
    plan_a, _ = c2_plan([A], [A, B2], None, vars={}, static={})
    plan_b, _ = c2_plan([B2], [A, B2], None, vars={}, static={})
    check("add after" not in plan_a["dmText"] and "11:00 AM–11:20 AM (20 min)" in plan_b["dmText"],
          "4 a gap smaller than the next before-buffer goes to it entirely", plan_a["dmText"] + "|" + plan_b["dmText"])
    dbl = ev("DB", "Other client call", iso(d, "10:30"), iso(d, "11:30"))  # double-booked over the end of A
    plan_a, _ = c2_plan([A], [A, dbl], None, vars={}, static={})
    check("add after" not in plan_a["dmText"] and "add before" in plan_a["dmText"],
          "4 a double-booking that runs past the end leaves no after-buffer", plan_a["dmText"])
    f1 = ev("F1", "✈️ Flight | JFK to SCL | LA0533", "2027-01-18T20:15:00-05:00", "2027-01-19T05:50:00-05:00")
    f2 = ev("F2", "✈️ Flight | SCL to PUQ | LA0083", "2027-01-19T08:50:00-05:00", "2027-01-19T11:18:00-05:00")
    p1, _ = c2_plan([f1], [f1, f2], None, vars={}, static={})
    p2, _ = c2_plan([f2], [f1, f2], None, vars={}, static={})
    a1 = [a for a in p1["actions"] if a["side"] == "after"]
    b2 = [a for a in p2["actions"] if a["side"] == "before"]
    check(b2 and _dt(b2[0]["body"]["start"]["dateTime"]) >= _dt(f1["end"]["dateTime"]) and
          (not a1 or _dt(a1[0]["body"]["end"]["dateTime"]) <= _dt(b2[0]["body"]["start"]["dateTime"])),
          "4 connecting flights: the layover buffers do not overlap (the 3-h layover goes to the next departure)",
          str([x["line"] for x in a1 + b2]))
    # 5 neighbours are re-planned (live): a new meeting nudges the nearest ones, once.
    L = ev("L", "Client Lunch", iso(d, "12:30"), iso(d, "13:30"))
    n1 = ev("N1", "Call A", iso(d, "11:00"), iso(d, "11:45"))
    n2 = ev("N2", "Call B", iso(d, "14:30"), iso(d, "15:00"))
    far = ev("N3", "Call C", iso("2026-12-23", "09:00"), iso("2026-12-23", "09:30"))
    cal = FakeCal([L, n1, n2, far])
    st = {}
    plan = c2_live_run(cal, "L", static=st, keep_nudges=True)
    check(plan["nudges"] == [] and "L" in st.get("c2Span", {}),
          "last round 1: a meeting C2 has never seen is recorded, its neighbours are not nudged", str(plan["nudges"]))
    for nid_ in ("N1", "N2", "N3"):
        c2_live_run(cal, nid_, static=st, keep_nudges=True)
    check(all(k in st["c2Span"] for k in ("N1", "N2", "N3")), "last round 1: first live run records every meeting, no cascade")
    c2_apply(cal, plan)
    plan = c2_live_run(cal, "L", static=st, keep_nudges=True)
    check(plan["nudges"] == [], "5 an unchanged meeting nudges nobody (idempotent)", str(plan["nudges"]))
    cal.ev["L"].update(start={"dateTime": iso(d, "16:00")}, end={"dateTime": iso(d, "17:00")})
    old_k = st["c2Span"]["L"]["k"]
    plan = c2_live_run(cal, "L", static=st, keep_nudges=True)
    check({"N1", "N2"} <= {a["parentId"] for a in plan["nudges"]}, "5 a moved meeting re-plans the neighbours it left", str(plan["nudges"]))
    check(st["c2Span"]["L"]["k"] == old_k, "last round 3: the new span waits for the nudges to succeed", str(st["c2Span"]["L"]))
    plan2 = c2_live_run(cal, "L", static=st, keep_nudges=True)
    check({a["parentId"] for a in plan2["nudges"]} == {a["parentId"] for a in plan["nudges"]},
          "last round 3: a nudge that did not succeed is retried on the next run", str(plan2["nudges"]))
    rs = code_of(load("c2-calendar-buffers.json"), "Remember Span")
    acts = plan["nudges"]
    part, st_p = run(rs, nodes={"Split Actions": acts}, inp=[{"id": acts[0]["parentId"]}], static=copy.deepcopy(st))
    check(st_p["c2Span"]["L"]["k"] == old_k and part[0]["json"]["recorded"] == [],
          "last round 3: one failed nudge of two keeps the old span", str(part))
    full, st_f = run(rs, nodes={"Split Actions": acts}, inp=[{"id": a["parentId"]} for a in acts], static=copy.deepcopy(st))
    check(full[0]["json"]["recorded"] == ["L"] and st_f["c2Span"]["L"]["k"] != old_k,
          "last round 3: all nudges succeeded, the new span is recorded", str(full))
    st.clear(); st.update(st_f)
    plan3 = c2_live_run(cal, "L", static=st, keep_nudges=True)
    check(plan3["nudges"] == [], "last round 3: after Remember Span the move is not nudged again", str(plan3["nudges"]))
    c2w = load("c2-calendar-buffers.json")
    check([c["node"] for c in c2w["connections"]["Nudge Neighbour"]["main"][0]] == ["Remember Span"] and
          [c["node"] for c in c2w["connections"]["Nudge Neighbour"]["main"][1]] == ["DM Kendra (Nudge Neighbour Failed)"],
          "last round 3: Remember Span runs only on success; a failure still DMs Kendra")
    nud = [n_ for n_ in load("c2-calendar-buffers.json")["nodes"] if n_["name"] == "Nudge Neighbour"][0]
    c2 = load("c2-calendar-buffers.json")
    check(nud.get("onError") == "continueErrorOutput" and
          [c["node"] for c in c2["connections"]["Route Action"]["main"][7]] == ["Nudge Neighbour"],
          "5 nudges go through Nudge Neighbour and report failures")
    solo = ev("S1", "Think time", iso(d, "11:50"), iso(d, "12:20"), solo=True)
    dst = {"c2DrySpan": {"S1": {"k": "old", "s": _dt(iso(d, "11:00")) * 1000, "e": _dt(iso(d, "11:30")) * 1000,
                                "x": C2_NOW + 86400000 * 60}}}
    dplan, _ = c2_plan([solo], [solo, L, n1, n2], None, vars={}, static=dst)
    check("would re-check the buffers of *Client Lunch*" in dplan["dmText"] and dplan["actions"] == [] and
          dplan["anyChanges"] is True, "last round 2: dry run counts 'would re-check' lines as a change, so Kendra sees them",
          dplan["dmText"])
    # 6 mirror copies.
    m = ev("M1", "Acme review", iso(d, "15:00"), iso(d, "16:00"), created="2026-12-01T10:00:00Z")
    copy_ = ev("M2", "Acme review", iso(d, "15:00"), iso(d, "16:00"), created="2026-12-01T10:05:00Z", solo=True)
    pm, _ = c2_plan([m], [m, copy_], None, vars={}, static={})
    pc, _ = c2_plan([copy_], [m, copy_], None, vars={}, static={})
    check([a["op"] for a in pm["actions"]] == ["create"] and pc["actions"] == [],
          "6 a meeting and its mirror copy get one set of buffers", pm["dmText"] + "|" + pc["dmText"])
    copy2 = dict(copy.deepcopy(m), id="M3", created="2026-12-01T10:09:00Z")
    pc2, _ = c2_plan([copy2], [m, copy2], None, vars={}, static={})
    check(pc2["actions"] == [], "6 a later copy with the same guests is skipped too")
    # 7 flights.
    got = needs([E("Flight to Santiago (LA 533)", solo=True, location="Kennedy Intl JFK"),
                 E("United 123 EWR to LAX", solo=True), E("JetBlue 1234 jfk to bos", solo=True),
                 E("Flight plan review | JFK to LAS", solo=True), E("Flight: LAS to LAS", solo=True),
                 E("Flight to SJU (B6 1)", solo=True, location="New York JFK"), E("Flight to London", solo=True),
                 E("Lunch at 3 in LA", attendees=GUEST)])
    check(got[0][:3] == ["FLIGHT", 225, 60], "7 Flight to Santiago from JFK is international (225 before)", str(got[0]))
    check(got[1][:3] == ["FLIGHT", 165, 60], "7 'United 123' is a flight number", str(got[1]))
    check(got[2][:3] == ["FLIGHT", 165, 60], "7 lower-case route and 'JetBlue 1234'", str(got[2]))
    check(got[3][0] != "FLIGHT", "7 'Flight plan review | JFK to LAS' is not a flight", str(got[3]))
    check(got[4][0] == "FLIGHT" and got[4][1] == 165 and "check airports" in got[4][3],
          "7 departure = arrival is flagged and uses the unknown-departure default", str(got[4]))
    check(got[5][:3] == ["FLIGHT", 165, 60], "7 San Juan (SJU) counts as domestic", str(got[5]))
    check(got[6][1] == 225, "7 Flight to London: international, departure unknown (75 + 150)", str(got[6]))
    check(got[7][0] == "LUNCH", "7 'Lunch at 3 in LA' is not a flight", str(got[7]))
    # Alex's list (12/26): every city he flies to resolves, with the right scope.
    cities = {"London": ("LHR", "international"), "Paris": ("CDG", "international"), "Amsterdam": ("AMS", "international"),
              "Berlin": ("BER", "international"), "Nice": ("NCE", "international"), "Cannes": ("NCE", "international"),
              "Detroit": ("DTW", "domestic"), "Miami": ("MIA", "domestic"), "New York": ("JFK", "domestic"),
              "Los Angeles": ("LAX", "domestic"), "LA": ("LAX", "domestic"), "San Antonio": ("SAT", "domestic"),
              "Las Vegas": ("LAS", "domestic"), "Salt Lake City": ("SLC", "domestic"), "Denver": ("DEN", "domestic"),
              "Geneva": ("GVA", "international"), "Milan": ("MXP", "international"),
              "Houston": ("IAH", "domestic"), "Dallas": ("DFW", "domestic"), "Austin": ("AUS", "domestic"),
              "Mexico City": ("MEX", "international"), "Singapore": ("SIN", "international"), "Dubai": ("DXB", "international"),
              "Abu Dhabi": ("AUH", "international"), "Doha": ("DOH", "international"), "Qatar": ("DOH", "international"),
              "Hong Kong": ("HKG", "international")}
    out, _ = run(engine_js("return %s.map(c => { const f = crFlightInfo({ summary: 'Flight to ' + c + ' (DL 100)', location: 'JFK' }); "
                           "return f ? [f.arr, f.scope] : null; });" % json.dumps(list(cities))))
    for (city, want), got in zip(cities.items(), out):
        check(got == list(want), "airports: flight to " + city, str(got))
    out, _ = run(engine_js("return [crFlightInfo({ summary: '✈️ Flight | JFK to NCE | AF 11' }).scope, "
                           "crFlightInfo({ summary: '✈️ Flight | BER to LHR | BA 983' }).scope, crFlightInfo({ summary: 'Nice to meet you' })];"))
    check(out == ["international", "international", None], "airports: NCE and BER codes; 'Nice to meet you' is not a flight", str(out))
    out, _ = run(engine_js("const a = crFlightInfo({ summary: 'Flight to Reykjavik (DL 614)' }), "
                           "b = crFlightInfo({ summary: 'Flight to Reykjavik' }); return [a && [a.scope, a.toAirport, a.atAirport, a.flags.length], b];"))
    check(out == [["international", 75, 150, 1], None],
          "airports: unknown airport + flight number = flight on the longest buffers, flagged; no number and no airport = not a flight", str(out))
    out, _ = run(engine_js("return crFlightInfo({ summary: '✈️ Flight | SCL to JFK | LA0532' }).scope;"))
    check(out == "international", "7 international when the departure is outside the US", str(out))
    past = ev("FP", "✈️ Flight DL 607 | JFK to LAS", iso(d, "11:00"), iso(d, "14:00"))
    plan, _ = c2_plan([past], [past], None, vars=C2_LIVE, static={}, now=_dt(iso(d, "11:30")) * 1000)
    check([a["side"] for a in plan["actions"] if a["op"] == "create"] == ["after"],
          "7 a before-buffer that is already over is not written", str([a["line"] for a in plan["actions"]]))
    # 8 qualifier vetoes on title keywords only.
    ids = classify_ids([E("Steerco prep (internal)"), E("Readout dry run"), E("Readout dry-run"), E("Lunch & Learn (virtual)"),
                        E("Kickoff rehearsal"), E("Acme pre-read: readout"), E("Coffee", location="Zoom"),
                        E("Readout dry run", extendedProperties={"private": {"aosMeetingType": "READOUT"}}),
                        E("Readout dry run", colorId="3")], rules_with(READOUT={"color_ids": "3"}))
    check(ids == ["DEFAULT"] * 7 + ["READOUT", "READOUT"],
          "8 prep / dry run / internal / pre-read / rehearsal / virtual veto keywords; a saved type or color still wins", str(ids))
    # 9 conferences: venues, whole words, the event's own time zone, virtual, bad rows.
    C = conf_rows()
    j = lambda loc, start="2027-01-06T10:00:00-08:00", end="2027-01-06T10:30:00-08:00", tz="America/Los_Angeles": \
        dict(ev("c", "Acme catch-up", start, end, attendees=GUEST, location=loc),
             start={"dateTime": start, "timeZone": tz}, end={"dateTime": end, "timeZone": tz})
    ids = classify_ids([j("Fontainebleau, Suite 4"), j("ARIA Sky Suites"), j("Atlanta office"),
                        j("Zoom (Las Vegas)"), j("Wynn", "2027-01-08T23:30:00-08:00", "2027-01-08T23:50:00-08:00"),
                        j("Wynn", "2027-01-04T22:30:00-08:00", "2027-01-04T22:50:00-08:00")], None, C)
    check(ids == ["CONFERENCE", "CONFERENCE", "DEFAULT", "DEFAULT", "CONFERENCE", "DEFAULT"],
          "9 venues match, 'la' in Atlanta does not, virtual never counts, the window is judged in Vegas time", str(ids))
    bad = [dict(C[0], name="Bad dates", start_date="Jan 5"), dict(C[0], name="NoPlace", city="", venues="")]
    out, _ = run(engine_js("const r = crWithConferences(crNormalizeRules(%s), %s); return [r.conferences.length, r.conferenceProblems];"
                           % (json.dumps(RULES), json.dumps(bad + C))))
    check(out[0] == 4 and len(out[1]) == 2 and "Bad dates" in out[1][0], "9 a Conferences row that cannot be read is reported", str(out))
    # 9b the conference's time zone wins over the event's: a 10:30 PM Vegas meeting on 1/4 saved
    # in New York time (01:30 on 1/5) is before CES; without the column it would count.
    ces = [dict(C[0])]
    nyc = lambda s, e: dict(ev("c", "Acme catch-up", s, e, attendees=GUEST, location="Wynn"),
                            start={"dateTime": s, "timeZone": "America/New_York"}, end={"dateTime": e, "timeZone": "America/New_York"})
    early = nyc("2027-01-05T01:30:00-05:00", "2027-01-05T01:50:00-05:00")
    ids = classify_ids([early, nyc("2027-01-06T13:00:00-05:00", "2027-01-06T13:30:00-05:00")], None, ces)
    check(ids == ["DEFAULT", "CONFERENCE"], "9b the window is judged in the conference's time zone", str(ids))
    ids = classify_ids([early], None, [dict(C[0], timezone="")])
    check(ids == ["CONFERENCE"], "9b with no timezone the event's own zone is used (old behavior)", str(ids))
    out, _ = run(engine_js("const r = crWithConferences(crNormalizeRules(%s), %s); return [r.conferences.length, r.conferences[0].timezone, r.conferenceProblems];"
                           % (json.dumps(RULES), json.dumps([dict(C[0], timezone="Vegas")]))))
    check(out[0] == 1 and out[1] == "" and len(out[2]) == 1 and "Vegas" in out[2][0],
          "9b a bad timezone is reported and the row still counts", str(out))
    # 10 Gotham: location only.
    ids = classify_ids([E("Coffee at Gotham", location="Blue Bottle, 1 Rockefeller Plaza"), E("Coffee", location="Gotham, 12 E 12th St")])
    check(ids == ["COFFEE", "COFFEE-GOTHAM"], "10 location_keywords match the location field only", str(ids))
    # 12 in person: non-US and named places.
    more = ["Av. Apoquindo 4700, Las Condes", "Calle de Alcalá 42", "Rue de Rivoli 10", "15 Hudson Yards",
            "1 World Trade Center", "Park Ave & 59th", "Grand Central", "Bellagio", "Friedrichstraße 43"]
    out, _ = run(engine_js("return %s.map(crIsInPerson);" % json.dumps(more)))
    for loc, v in zip(more, out):
        check(v is True, "12 in person: %r" % loc)
    out, _ = run(engine_js("return ['Rue', 'Calle', 'Plaza meeting room', 'Conference Room 4B'].map(crIsInPerson);"))
    check(out == [False, False, False, False], "12 still conservative: a bare street word is not an address", str(out))
    # 14 every Alex address counts for "declined".
    got = needs([E("Acme review", attendees=[{"email": "alexander.brownstein@mastercard.com", "responseStatus": "declined"},
                                             {"email": "pat@acme.com"}]),
                 E("Acme review", attendees=[{"email": "alex@ahbadvisors.com", "self": True, "responseStatus": "accepted"},
                                             {"email": "alexander.brownstein@mastercard.com", "responseStatus": "declined"},
                                             {"email": "pat@acme.com"}])])
    check(got[0][2] == 0 and got[1][2] == 10, "14 declined under another address counts, unless he accepted under one", str(got))
    # 15 + 16 table check.
    rows = [r for r in copy.deepcopy(RULES) if r["rule_id"] not in ("DEFAULT", "TRAVEL")]
    for r in rows:
        r.pop("travel_included", None)
        if r["rule_id"] == "STEERCO":
            r["color_ids"] = "3, 05, 12"
    out, _ = run(engine_js("const r = crNormalizeRules(%s); return [r.tableProblems, crSpecial(r, 'DEFAULT').after, "
                           "crSpecial(r, 'TRAVEL').before, crSpecial(r, 'STEERCO').colorIds];" % json.dumps(rows)))
    probs = " ".join(out[0])
    check("travel_included" in probs and "no DEFAULT row" in probs and "no TRAVEL row" in probs,
          "15 a missing column or required row is reported", probs)
    check(out[1] == 10 and out[2] == 30, "15 missing rows fall back to the seed values", str(out))
    check('"05, 12"' in probs and out[3] == ["3"], "16 invalid color tokens are reported and ignored", probs)
    c1 = load("c1-calendar-rule-check.json")
    st = {}
    trig = ev("r1", "Test Readout", iso("2026-12-21", "13:00"), iso("2026-12-21", "14:00"))
    norm, _ = run(code_of(c1, "Normalize Trigger"), inp=[trig], now=C1_NOW)
    out, st = run(code_of(c1, "Check Rules"), nodes={"Normalize Trigger": [norm[0]["json"]], "Get Calendar Rules": rows},
                  inp=[trig], static=st, now=C1_NOW)
    texts = [o["json"]["text"] for o in out]
    check(any("rules tables need a fix" in t for t in texts), "15 C1 DMs Kendra about the table", str(texts)[:300])
    out, _ = run(code_of(c1, "Check Rules"), nodes={"Normalize Trigger": [norm[0]["json"]], "Get Calendar Rules": rows},
                 inp=[trig], static=st, now=C1_NOW + 3600000)
    check(not any("rules tables need a fix" in o["json"]["text"] for o in out), "15 the table DM is sent once a day")
    plan, _ = c2_plan([L], [L], None, vars={}, static={})
    check(plan["anyTableDm"] is False, "15 no table DM when the table is complete")
    pl = c2_plan_rows([L], rows)
    check(pl["anyTableDm"] is True and "rules tables need a fix" in pl["tableDm"], "15 C2 DMs Kendra about the table", pl["tableDm"])
    check([x["node"] for x in c2["connections"]["Table Problems?"]["main"][0]] == ["DM Kendra (Table Check)"],
          "15 C2 table DM is wired")


def c2_plan_rows(trigger_items, rows):
    wf = load("c2-calendar-buffers.json")
    norm, _ = run(code_of(wf, "Normalize Trigger"), inp=trigger_items)
    normj = [n["json"] for n in norm]
    out, _ = run(code_of(wf, "Plan Buffers"), nodes={"Normalize Trigger": normj, "Get Calendar Rules": rows,
                 "Find Existing Buffers": [{"items": []} for _ in normj], "Get Meeting": [n["parent"] for n in normj],
                 "Get Conferences": []}, inp=trigger_items, vars={}, static={}, now=C2_NOW)
    return out[0]["json"]


def test_c3_review_fixes():
    """Review fix 13 for [C3]."""
    wf = load("c3-meeting-type-sync.json")
    plan_js, decide_js = code_of(wf, "Plan Type Sync"), code_of(wf, "Decide Type Writes")
    V = {"ClickUp_Meeting_Type_Field_Id": C3_FIELD}
    A = dict(V, Meeting_Type_Sync_Apply="true")

    def plan(tasks, static=None, rules=None):
        out, st = run(plan_js, nodes={"Get Agenda Tasks": [{"tasks": tasks}], "Get Calendar Rules": RULES if rules is None else rules},
                      vars=V, static={} if static is None else static)
        return [o["json"] for o in out], st

    def decide(plans, reads, vars=None, static=None):
        out, st = run(decide_js, nodes={"Plan Type Sync": plans}, inp=reads, vars=vars or {}, static={} if static is None else static)
        return out[0]["json"], st

    evx = lambda gid, mt=None: {"id": gid, "summary": "Acme review", "status": "confirmed",
                                "extendedProperties": {"private": ({"aosMeetingType": mt} if mt else {})}}
    # A mapped id that is not an active row.
    p, _ = plan([c3_task("t", 2, "g")], rules=rules_with(KICKOFF={"active": "false"}))
    check(p[0].get("problem", "").startswith("maps to KICKOFF, which is not an active row"), "13 an inactive rule id is never written", str(p))
    p, _ = plan([c3_task("t", 0, "g")], rules=[{"error": {"message": "table"}}])
    check(len(p) == 1 and "could not be read" in p[0]["problem"], "13 an unreadable rules table writes nothing and says so", str(p))
    # Clearing the dropdown removes aosMeetingType.
    p, st = plan([c3_task("t", 1, "g")])
    d, st = decide(p, [evx("g", "READOUT")], vars=A, static=st)
    p, st = plan([c3_task("t", None, "g", updated="1800000000000")], static=st)
    check(len(p) == 1 and p[0]["clear"] is True and p[0]["ruleId"] == "", "13 a cleared dropdown plans a removal", str(p))
    d, st = decide(p, [evx("g", "READOUT")], vars=A, static=st)
    check(d["writes"] and d["writes"][0]["body"] == {"extendedProperties": {"private": {"aosMeetingType": ""}}},
          "13 the removal writes an empty aosMeetingType", str(d["writes"]))
    d2, st2 = decide(p, [evx("g")], vars=A, static=st)
    check(d2["writes"] == [] and "t" not in st2["c3Seen"], "13 once removed, the task is forgotten", str(st2.get("c3Seen")))
    p, st = plan([c3_task("never", None, "g9")])
    d, st = decide(p, [evx("g9")], vars=A, static=st)
    check(d["writes"] == [] and d["anyDm"] is False, "13 a task that never had a type writes nothing (probe finds no type)", str(d))
    p, _ = plan([c3_task("never", None, "g9")], static=st)
    check(p == [], "last round 5: a probed task is not read again until it changes", str(p))
    # Last round 5: re-import (empty static data), field empty, event still typed -> clear, logged.
    p, st = plan([c3_task("ri", None, "gri")])
    d, st = decide(p, [evx("gri", "READOUT")], vars=A, static=st)
    check(d["writes"] and d["writes"][0]["body"] == {"extendedProperties": {"private": {"aosMeetingType": ""}}} and
          "empty but the event still says READOUT" in d["dmText"] and "removed." in d["dmText"],
          "last round 5: after a re-import, a stale type on an untyped task is removed and logged", d["dmText"])
    d, _ = decide(p, [evx("gri", "READOUT")], static={})
    check(d["writes"] == [] and "it would be removed." in d["dmText"], "last round 5: plan only, the stale type is listed, not written", d["dmText"])
    # Two tasks pointing at the same event.
    p, _ = plan([c3_task("t1", 0, "same"), c3_task("t2", 1, "same"), c3_task("t3", 2, "other")])
    probs = {x["taskId"]: x.get("problem", "") for x in p}
    check(probs["t1"] == probs["t2"] == "two agenda tasks point at the same calendar event" and not probs["t3"],
          "13 two tasks on one event: neither is written", str(p))
    d, _ = decide(p, [{"error": {"message": "404"}}, {"error": {"message": "404"}}, evx("other")], vars=A)
    check([w["gcalId"] for w in d["writes"]] == ["other"] and "same calendar event" in d["dmText"],
          "13 the duplicate is DM'd and the other task still syncs", d["dmText"])
    # Plan-only: one DM per distinct change, not daily.
    p, st = plan([c3_task("t", 0, "g")])
    d, st = decide(p, [evx("g")], static=st)
    later = dict(st, c3Told={k: v for k, v in st["c3Told"].items()})
    out, st3 = run(decide_js, nodes={"Plan Type Sync": p}, inp=[evx("g")], vars={}, static=later, now=C2_NOW + 3 * 86400000)
    check("STEERCO" in d["dmText"] and out[0]["json"]["anyDm"] is False, "13 plan-only DM is not repeated days later", out[0]["json"]["dmText"])
    p2 = [dict(p[0], ruleId="READOUT")]
    d3, _ = decide(p2, [evx("g")], static=st3)
    check("READOUT" in d3["dmText"], "13 a different change is DM'd again", d3["dmText"])
    get = [n for n in wf["nodes"] if n["name"] == "Get Agenda Tasks"][0]
    check("due_date_gt" in json.dumps(get["parameters"]) and "IS NOT NULL" not in json.dumps(get["parameters"]),
          "13 C3 reads every agenda task in the window (cleared fields included)")
    check([c["node"] for c in wf["connections"]["Get Agenda Tasks"]["main"][0]] == ["Get Calendar Rules"],
          "13 C3 reads Calendar Rules before planning")
    r2a = json.dumps(load("c4-calendar-event-clickup-agenda-task.json"))
    check('"dueDate": "={{ $json.dueMs }}"' in r2a and r2a.count('"dueDate": "={{ $json.dueMs }}"') == 2,
          "13 [R2a] sets the due date on create and on update (so due_date_gt finds every agenda task)")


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


def test_r2d_attendance():
    """R2d attendance (2026-12-28): fixed / session / drop-in, unaccepted invites,
    reservation duplicates and local-time display. Synthetic copies of the six
    CES 2027 flags Alex reviewed; no real names."""
    if not HAS_C2:
        return
    r2d = load("c7-detect-conflicting-events.json")
    comp = code_of(r2d, "Compute Conflicts")
    norm = code_of(r2d, "Normalize Trigger")
    TZ = "America/Los_Angeles"

    def pt(day, hhmm):
        return "%sT%s:00-08:00" % (day, hhmm)

    def cev(eid, title, day, s, e, **kw):
        x = ev(eid, title, pt(day, s), pt(day, e), **kw)
        x["start"]["timeZone"] = TZ
        x["end"]["timeZone"] = TZ
        return x

    def conflicts_for(trig, others, vars=None):
        ctx = {"trigId": trig["id"], "trigTitle": trig["summary"], "trigStartRaw": trig["start"]["dateTime"],
               "trigEndRaw": trig["end"]["dateTime"], "processTrigger": True}
        out, _ = run(comp, nodes={"Normalize Trigger": [ctx]}, inp=[trig] + others, vars=vars or {})
        return out[0]["json"]

    d1, d2 = "2027-01-06", "2027-01-07"
    # 1. A reservation for the same meal is one event.
    lunch = cev("l1", "AHB | CES Lunch at Golden Dumpling", d2, "13:15", "14:30")
    res = cev("r1", "Reservation at Golden Dumpling Vegas", d2, "13:15", "15:15")
    j = conflicts_for(lunch, [res])
    check(j["conflictCount"] == 0, "R2d: a reservation for the same meal is not a conflict", json.dumps(j["conflicts"]))
    j = conflicts_for(res, [lunch])
    check(j["conflictCount"] == 0, "R2d: the reservation as trigger is not a conflict either")
    # 2. A 1:1 against a long meet & greet: the drop-in has time left, no conflict.
    one = cev("o1", "Acme x AHB Advisors | CES 1:1", d1, "08:30", "09:00")
    mg = cev("m1", "Coffee Meet & Greet @ CES 2027", d1, "08:30", "11:00")
    check(conflicts_for(one, [mg])["conflictCount"] == 0, "R2d: a 1:1 inside a long meet & greet is not a conflict")
    # 3. An invite Alex has not accepted never blocks time.
    arcade = cev("a1", "Arcade Co - Invitation", d1, "15:00", "15:30",
                 attendees=[{"email": "alex@ahbadvisors.com", "self": True, "responseStatus": "needsAction"},
                            {"email": "host@arcade.example", "responseStatus": "accepted"}])
    coffee = cev("c1", "Coffee | Alex + Guest", d1, "14:45", "15:15")
    check(conflicts_for(coffee, [arcade])["conflictCount"] == 0, "R2d: an unaccepted invite is not a conflict")
    out, _ = run(norm, inp=[arcade])
    o = out["json"] if isinstance(out, dict) else out[0]["json"]
    check(o["processTrigger"] is False and o["skipReason"] == "not accepted", "R2d: an unaccepted invite never triggers", json.dumps(o))
    # 4. A coffee during a VIP party and a lunch (plus its reservation): only the lunch conflicts.
    vip = cev("v1", "Creative Co VIP Exclusive @CES2027", d1, "10:30", "14:30")
    amaya = cev("al", "AHB | Lunch at Casa Verde Modern Mexican", d1, "12:15", "13:30")
    amres = cev("ar", "Reservation at Casa Verde Modern Mexican", d1, "12:15", "14:15")
    c2 = cev("c2", "Coffee | AHB + Guest Two", d1, "13:00", "13:30")
    j = conflicts_for(c2, [vip, amaya, amres])
    titles = [c["title"] for c in j["conflicts"]]
    check(titles == ["AHB | Lunch at Casa Verde Modern Mexican"], "R2d: only the lunch conflicts with the coffee", str(titles))
    # 5. A seated breakfast against a client call stays a conflict.
    bk = cev("b1", "Innovation Series Breakfast at CES 2027", d2, "07:30", "09:00")
    call = cev("k1", "[Client] Weekly catchup", d2, "08:00", "08:30")
    check(conflicts_for(bk, [call])["conflictCount"] == 1, "R2d: a breakfast against a client call is still a conflict")
    # 6. A drop-in with too little time left is a conflict, with a note.
    hh = cev("h1", "Happy Hour at the Lounge", d1, "17:00", "18:00")
    m1 = cev("x1", "Partner meeting", d1, "17:00", "17:45")
    j = conflicts_for(m1, [hh])
    check(j["conflictCount"] == 1 and "15 min free" in j["slackSummary"], "R2d: a drop-in with 15 min left is a conflict, noted", j["slackSummary"])
    check(conflicts_for(m1, [hh], vars={"R2d_Dropin_Min_Stay_Min": "10"})["conflictCount"] == 0,
          "R2d: the minimum stay comes from R2d_Dropin_Min_Stay_Min")
    # Two drop-ins never conflict; two sessions do.
    p1 = cev("p1", "Opening Night Party", d1, "19:00", "22:00")
    p2 = cev("p2", "Agency Reception", d1, "20:00", "23:00")
    check(conflicts_for(p1, [p2])["conflictCount"] == 0, "R2d: two drop-ins never conflict")
    s1 = cev("s1", "Keynote: Retail Media", d2, "10:00", "11:00")
    s2 = cev("s2", "Panel: CTV Measurement", d2, "10:30", "11:30")
    check(conflicts_for(s1, [s2])["conflictCount"] == 1, "R2d: two sessions conflict (pick one)")
    # Times print where Alex is (2026-12-29): Eastern, unless the day is inside an
    # active Conferences row with a time zone. The event's own zone is not used.
    j = conflicts_for(bk, [call])
    check("Thu, Jan 7, 10:30 AM EST" in j["slackSummary"], "R2d: with no conference, times print in Eastern", j["slackSummary"])
    ces = [{"name": "CES 2027", "start_date": "2027-01-05", "end_date": "2027-01-08", "timezone": TZ, "active": "TRUE"}]
    def conflicts_conf(trig, others, confs):
        ctx = {"trigId": trig["id"], "trigTitle": trig["summary"], "trigStartRaw": trig["start"]["dateTime"],
               "trigEndRaw": trig["end"]["dateTime"], "processTrigger": True}
        out, _ = run(comp, nodes={"Normalize Trigger": [ctx], "Get Conferences": confs}, inp=[trig] + others)
        return out[0]["json"]
    j = conflicts_conf(bk, [call], ces)
    check("Thu, Jan 7, 7:30 AM PST" in j["slackSummary"] and "8:00 AM PST" in j["slackSummary"]
          and "Thu, Jan 7, 7:30 AM PST" in j["taskName"], "R2d: on a conference day, times print in the conference's zone", j["slackSummary"])
    paris = cev("pa", "2:45pm PT Meeting with a partner", d1, "14:45", "15:15")
    paris["start"]["timeZone"] = paris["end"]["timeZone"] = "Europe/Paris"
    hold = cev("ho", "Coffee | Alex + Partner", d1, "14:45", "15:15")
    j = conflicts_conf(paris, [hold], ces)
    check("Wed, Jan 6, 2:45 PM PST" in j["slackSummary"] and "GMT" not in j["slackSummary"],
          "R2d: an invite made abroad prints in the conference's zone, not its own", j["slackSummary"])
    check("Wed, Jan 6, 5:45 PM EST" in conflicts_conf(paris, [hold], [dict(ces[0], active="FALSE")])["slackSummary"],
          "R2d: an inactive conference row is ignored (Eastern)")
    check("5:45 PM EST" in conflicts_conf(paris, [hold], [{"error": "table missing"}])["slackSummary"],
          "R2d: an unreadable Conferences table means Eastern")
    nl = [n for n in r2d["nodes"] if n["name"] == "Notify Slack"][0]["parameters"]["text"]
    check("https://app.clickup.com/9011763462/t/{{ $json.id }}" in nl and "app.clickup.com/t/" not in nl,
          "R2d: the Slack link uses the workspace form of the ClickUp URL")
    gc = [n for n in r2d["nodes"] if n["name"] == "Get Conferences"]
    check(len(gc) == 1 and gc[0]["type"] == "n8n-nodes-base.dataTable" and gc[0].get("onError") == "continueRegularOutput"
          and gc[0].get("executeOnce") is True and "Conferences_Table_Id" in json.dumps(gc[0]["parameters"]),
          "R2d: C7 reads the Conferences table once, and a failed read never stops it")
    # An event with no time zone prints in Eastern, named.
    e1 = ev("e1", "Client call", "2027-01-11T10:00:00-05:00", "2027-01-11T10:30:00-05:00")
    e2 = ev("e2", "Other call", "2027-01-11T10:15:00-05:00", "2027-01-11T10:45:00-05:00")
    j = conflicts_for(e1, [e2])
    check("10:00 AM EST" in j["slackSummary"] and j["conflictCount"] == 1, "R2d: no time zone prints Eastern", j["slackSummary"])
    # A 'Drinks with' meeting is a person, not a drop-in.
    dr = cev("d1", "Drinks with a prospect", d1, "17:00", "18:00")
    check(conflicts_for(m1, [dr])["conflictCount"] == 1, "R2d: drinks with a person stays fixed")
def test_c6_before_ces():
    """C6 pre-CES fixes (2026-12-28): conference days use the conference's zone,
    every busy event is read, the duplicate check reads posts, and the writer and
    Kendra's ping handle fewer than three times. Synthetic events only."""
    wf = load("c6-scheduling-draft-assistant.json")
    by = {n["name"]: n for n in wf["nodes"]}
    eng = code_of(wf, "Slot Engine (Code)")
    now = 1798479000000  # 2026-12-28T17:30:00Z, a Monday
    confs = [{"name": "CES 2027", "city": "Las Vegas", "venues": "LVCC", "start_date": "2027-01-05",
              "end_date": "2027-01-08", "timezone": "America/Los_Angeles", "active": "true"}]

    def slots(start, end, conferences, busy=None, mtype="conference"):
        nodes = {"Search Window Fields": [{"durationMinutes": 30, "searchStartDate": start, "searchEndDate": end}],
                 "Extract with AI": [{"output": {"Meeting type": mtype}}], "Aggregate Busy Events": [{"data": busy or []}],
                 "Get Calendar Rules": RULES, "Get Conferences": conferences,
                 "Missive Get Conversation Messages": [{"messages": [{"from_field": {"address": "alex@ahbadvisors.com"}}]}]}
        out, _ = run(eng, nodes=nodes, now=now)
        return out[0]["json"]

    o = slots("2027-01-06", "2027-01-07", confs)
    check(o["slotCount"] >= 1, "C6 finds times on CES days", json.dumps(o)[:300])
    for s in o["slots"]:
        h = (datetime.utcfromtimestamp(_dt(s["startISO"])).hour - 8) % 24   # UTC to Pacific (PST, UTC-8)
        check(10 <= h < 18 and s["timeZone"] == "America/Los_Angeles",
              "C6 offers CES times inside 10-6 Las Vegas time", "%s %s" % (s["Start"], s["startISO"]))
        check(s["Start"].endswith("ET)") and " PT (" in s["Start"], "C6 prints a CES time in PT with ET alongside", s["Start"])
    check(" PT (" in o["proposedTimesText"], "the writer gets PT times on CES days", o["proposedTimesText"])
    # Without the Conferences row the same days use the Eastern window, as before.
    o2 = slots("2027-01-06", "2027-01-07", [])
    for s in o2["slots"]:
        h = (datetime.utcfromtimestamp(_dt(s["startISO"])).hour - 5) % 24
        check(10 <= h < 18 and s["Start"].endswith(" ET") and "PT" not in s["Start"],
              "C6 keeps the Eastern window outside conferences", s["Start"])
    # A conference in Eastern time adds no second zone.
    east = [dict(confs[0], name="POSSIBLE", timezone="America/New_York")]
    o3 = slots("2027-01-06", "2027-01-07", east)
    check(all(s["Start"].endswith(" ET") and "(" not in s["Start"] for s in o3["slots"]),
          "C6 prints one zone when the conference is in Eastern time", str([s["Start"] for s in o3["slots"]]))
    # A CES day full of events still respects every one of them (more than 100 events in the window).
    busy = []
    for day in ("2027-01-06", "2027-01-07"):
        for i in range(60):
            mins = 10 * 60 + i * 8
            st = "%sT%02d:%02d:00-08:00" % (day, mins // 60, mins % 60)
            en_m = mins + 8
            en = "%sT%02d:%02d:00-08:00" % (day, en_m // 60, en_m % 60)
            busy.append(ev("b%s%d" % (day[-1], i), "Booked %d" % i, st, en))
    o4 = slots("2027-01-06", "2027-01-07", confs, busy=busy)
    taken = [s for s in o4["slots"] if s["Date"].startswith(("Wednesday, January 6", "Thursday, January 7"))]
    check(not taken, "C6 offers nothing on fully booked CES days", str([(s["Date"], s["Start"]) for s in taken]))
    fbe = by["Find Busy Events"]["parameters"]
    check(fbe.get("returnAll") is True and "limit" not in fbe, "C6 reads every busy event (no 100-event cap)")
    # The duplicate check reads posts, where the marker is written.
    check("/posts?limit=10" in by["Check Existing Draft Marker"]["parameters"]["url"], "C6 duplicate check reads posts")
    expr = by["Already Drafted?"]["parameters"]["conditions"]["conditions"][0]["leftValue"]
    js = "return [" + expr[3:-2].strip() + "];"
    run_expr = lambda j: run(js, inp=[j])[0][0]
    check(run_expr({"posts": [{"markdown": "Scheduling reply drafted. [auto-scheduling-draft-created]"}]}) == "dup",
          "C6 sees its own marker in posts")
    check(run_expr({"posts": [{"markdown": "something else"}]}) == "new", "C6 drafts when no marker is present")
    check(run_expr({"comments": [{"body": "[auto-scheduling-draft-created]"}]}) == "dup", "C6 still honours an old comment marker")
    # The writer proposes what the engine found; the ping carries the summary.
    wr = by["Write Email Draft"]["parameters"]
    check("slotCount" in wr["text"] and "exact three" not in wr["text"], "C6 tells the writer how many times it found")
    sm = wr["options"]["systemMessage"]
    check("EXACTLY the three" not in sm and "If none are given" in sm and "time zone included" in sm,
          "C6 writer handles fewer than three times and keeps the zone")
    ping = by["Slack Ping Kendra"]["parameters"]
    check("summaryForEA" in ping["text"] and ping["channelId"]["value"] == CHANNEL_EXPR,
          "Kendra's ping carries the slot summary and posts to #calendar, not #scheduling")


def test_c6_counterpart_zone():
    """C6 counterpart time zone (2026-12-29): when the thread shows the other
    person's zone, times read in it first, with Alex's zone (and ET) alongside.
    The times offered never change; evidence is required; a bad zone falls back.
    Synthetic threads only."""
    from zoneinfo import ZoneInfo
    wf = load("c6-scheduling-draft-assistant.json")
    by = {n["name"]: n for n in wf["nodes"]}
    eng = code_of(wf, "Slot Engine (Code)")
    now = 1798479000000  # 2026-12-28T17:30:00Z, a Monday
    ces = [{"name": "CES 2027", "city": "Las Vegas", "venues": "LVCC", "start_date": "2027-01-05",
            "end_date": "2027-01-08", "timezone": "America/Los_Angeles", "active": "true"}]

    def slots(extra, start="2027-01-12", end="2027-01-14", conferences=None):
        out_ = dict({"Meeting type": "other"}, **extra)
        nodes = {"Search Window Fields": [{"durationMinutes": 30, "searchStartDate": start, "searchEndDate": end}],
                 "Extract with AI": [{"output": out_}], "Aggregate Busy Events": [{"data": []}],
                 "Get Calendar Rules": RULES, "Get Conferences": conferences or [],
                 "Missive Get Conversation Messages": [{"messages": [{"from_field": {"address": "alex@ahbadvisors.com"}}]}]}
        out, _ = run(eng, nodes=nodes, now=now)
        return out[0]["json"]

    base = slots({})
    check(base["slotCount"] == 3 and all(s["Start"].endswith(" ET") and "(" not in s["Start"] for s in base["slots"]),
          "C6: with no zone in the thread, times read in ET only", str([s["Start"] for s in base["slots"]]))
    check("shown in" not in base["summaryForEA"].lower(), "C6: no zone note when the thread shows none")
    sf = slots({"Counterpart time zone": "America/Los_Angeles", "Time zone evidence": "\"based in SF\" (signature)"})
    for s in sf["slots"]:
        loc = datetime.fromisoformat(s["startISO"].replace("Z", "+00:00")).astimezone(ZoneInfo("America/Los_Angeles"))
        et = loc.astimezone(ZoneInfo("America/New_York"))
        check(9 <= loc.hour and loc.hour * 60 + loc.minute + 30 <= 18 * 60 and 10 <= et.hour < 18,
              "C6: a Pacific counterpart gets times inside their working day and Alex's hours", s["Start"])
    check("outside their working day" not in sf["summaryForEA"], "C6: no outside-hours note when every time fits")
    ny = slots({"Counterpart time zone": "America/New_York", "Time zone evidence": "\"NYC office\""})
    check([s["startISO"] for s in ny["slots"]] == [s["startISO"] for s in base["slots"]]
          and all(s["Start"].endswith(" ET") and "(" not in s["Start"] for s in ny["slots"]),
          "C6: a counterpart in Alex's own zone changes nothing")
    late = slots({"Counterpart time zone": "America/Los_Angeles", "Time zone evidence": "\"in SF\""})
    narrow = slots({"Counterpart time zone": "Asia/Singapore", "Time zone evidence": "\"in Singapore\""})
    check(narrow["slotCount"] == 3 and "3 of them fall outside their working day (9:00 AM to 6:00 PM their time)" in narrow["summaryForEA"],
          "C6: when nothing fits their working day, Alex's times are still offered and Kendra is told", narrow["summaryForEA"])
    check(all(re.match(r"^\d{1,2}:\d{2} [AP]M PT \(\d{1,2}:\d{2} [AP]M ET\)$", s["Start"]) for s in sf["slots"]),
          "C6: a Pacific counterpart reads PT first, ET alongside", str([s["Start"] for s in sf["slots"]]))
    s0 = sf["slots"][0]
    pt = datetime.fromisoformat(s0["startISO"].replace("Z", "+00:00")).astimezone(ZoneInfo("America/Los_Angeles"))
    check(s0["Start"].startswith(pt.strftime("%-I:%M %p")), "C6: the PT time is the right hour", s0["Start"] + " vs " + pt.isoformat())
    check(s0["timeZone"] == "America/Los_Angeles" and s0["alexTimeZone"] == "America/New_York",
          "C6: each slot names the zone it reads in and Alex's zone")
    check('Times shown in PT for them: "based in SF" (signature).' in sf["summaryForEA"],
          "C6: Kendra's summary says which zone and why, quoted once", sf["summaryForEA"])
    check("PT (" in sf["proposedTimesText"], "C6: the writer gets the counterpart's times")
    nowhy = slots({"Counterpart time zone": "America/Los_Angeles"})
    check(all(s["Start"].endswith(" ET") for s in nowhy["slots"]), "C6: a zone with no quoted evidence is ignored")
    bad = slots({"Counterpart time zone": "PST", "Time zone evidence": "\"2pm PST works\""})
    check(all(s["Start"].endswith(" ET") for s in bad["slots"]) and "could not be used" in bad["summaryForEA"],
          "C6: an abbreviation or unknown zone falls back to Alex's zone, and says so", bad["summaryForEA"])
    bogus = slots({"Counterpart time zone": "Mars/Olympus_Mons", "Time zone evidence": "\"on Mars\""})
    check(all(s["Start"].endswith(" ET") for s in bogus["slots"]), "C6: a zone name that doesn't exist falls back")
    ldn = slots({"Counterpart time zone": "Europe/London", "Time zone evidence": "\"London time\""})
    check(all(" London time (" in s["Start"] and s["Start"].endswith(" ET)") for s in ldn["slots"]),
          "C6: a London counterpart reads in London time, ET alongside", str([s["Start"] for s in ldn["slots"]]))
    early = [datetime.fromisoformat(s["startISO"].replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York")).hour
             for s in ldn["slots"]]
    check(early and min(early) < 10, "C6: a London zone also picks the earlier Europe window", str(early))
    sg = slots({"Counterpart time zone": "Asia/Singapore", "Time zone evidence": "\"I'm in Singapore\""})
    for s in sg["slots"]:
        local = datetime.fromisoformat(s["startISO"].replace("Z", "+00:00")).astimezone(ZoneInfo("Asia/Singapore"))
        check(s["Date"].startswith(local.strftime("%A, %B ") + str(local.day)) and " Singapore time (" in s["Start"],
              "C6: the date line is the counterpart's own date", s["Date"] + " " + s["Start"])
    east_on_ces = slots({"Counterpart time zone": "America/New_York", "Time zone evidence": "\"we're in NYC\""},
                        start="2027-01-06", end="2027-01-07", conferences=ces)
    check(east_on_ces["slots"] and all(re.match(r"^\d{1,2}:\d{2} [AP]M ET \(\d{1,2}:\d{2} [AP]M PT\)$", s["Start"])
                                       for s in east_on_ces["slots"]),
          "C6: on a CES day an ET counterpart reads ET first, Las Vegas time alongside", str([s["Start"] for s in east_on_ces["slots"]]))
    # The email reader asks for the zone only from what the thread shows; the writer keeps every zone.
    schema = json.loads(by["Extract Parser"]["parameters"]["inputSchema"])
    check({"Counterpart time zone", "Time zone evidence"} <= set(schema["properties"]), "C6 reader returns the zone and its evidence")
    sysmsg = by["Extract with AI"]["parameters"]["options"]["systemMessage"]
    check("NEVER guess from a name, a company, an email domain or a phone number" in sysmsg and sysmsg.count("Counterpart time zone") == 1,
          "C6 reader fills the zone only from the thread, and the instruction appears once")
    wsys = by["Write Email Draft"]["parameters"]["options"]["systemMessage"]
    check("the first is the recipient's own time" in wsys and wsys.count("the first is the recipient's own time") == 1,
          "C6 writer copies every zone, once")


def test_fresh_build_inactive():
    """A from-scratch build (a new n8n instance) still ships C1-C3 inactive."""
    tmp = tempfile.mkdtemp()
    try:
        r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "build-calendar-workflows.py"),
                            "--src", REPO, "--base", REPO, "--out", tmp, "--fresh"], capture_output=True, text=True)
        check(r.returncode == 0, "fresh build runs", r.stderr[-500:])
        for f in ("c1-calendar-rule-check.json",) + C2_FILES[:1] + C3_FILES:
            with open(os.path.join(tmp, "n8n-workflows", f), encoding="utf-8") as fh:
                check(json.load(fh).get("active") is False, f + " ships inactive in a fresh build")
    finally:
        shutil.rmtree(tmp)


def test_calendar_settings():
    """Calendar Settings sheet (2026-12-28): every tunable number and word list is a
    sheet row Kendra can edit; a blank or bad value keeps the default and is named.
    Synthetic data only."""
    settings_js = open(os.path.join(REPO, "n8n", "code-nodes", "calendar-settings.js"), encoding="utf-8").read()
    probe = settings_js + """
return [{ json: {
  stay: csNum('dropin_min_stay_min', 'R2d_Dropin_Min_Stay_Min', 30, 1, 600),
  lead: csNum('lead_time_min', null, 120, 0, 10080),
  start: csTime('day_start', 600), end: csTime('day_end', 1080), frac: csTime('frac_time', 0),
  pm: csTime('pm_time', 0), words: csList('session_keywords', null, 'keynote'),
  air: csNumMap('airport_travel_min', { JFK: 75 }), pairs: csPairs('meeting_type_map'),
  ignored: CS_IGNORED, note: csIgnoredNote() } }];"""
    rows = [{"key": "dropin_min_stay_min", "value": "45 min"}, {"Key": "lead_time_min", "Value": "soon"},
            {"Key": "day_start", "Value": "9:30 AM"}, {"Key": "day_end", "Value": "17:00"},
            {"Key": "frac_time", "Value": 0.375}, {"Key": "pm_time", "Value": "6pm"},
            {"Key": "session_keywords", "Value": "Keynote, Panel"},
            {"Key": "airport_travel_min", "Value": "JFK=60, BOS=40, nonsense"},
            {"Key": "meeting_type_map", "Value": "Board meeting = STEERCO"}]
    o = run(probe, nodes={"Get Calendar Settings": rows})[0][0]["json"]
    check(o["stay"] == 45 and o["start"] == 570 and o["end"] == 1020 and o["frac"] == 540 and o["pm"] == 1080,
          "settings: numbers and times read from the sheet", json.dumps(o))
    check(o["lead"] == 120 and "lead_time_min" in o["ignored"] and "lead_time_min" in o["note"],
          "settings: an unreadable value keeps the default and is named", json.dumps(o))
    check(o["words"] == ["keynote", "panel"] and o["air"] == {"JFK": 60, "BOS": 40} and "airport_travel_min" in o["ignored"],
          "settings: lists and airport times read; a bad entry is named", json.dumps(o))
    check(o["pairs"] == {"board meeting": "STEERCO"}, "settings: meeting-type pairs read", json.dumps(o))
    # No sheet (node missing or read failed): every default, nothing named.
    o = run(probe)[0][0]["json"]
    check(o["stay"] == 30 and o["lead"] == 120 and o["start"] == 600 and o["words"] == ["keynote"] and not o["ignored"],
          "settings: without the sheet every default holds", json.dumps(o))
    # The old variable still counts when the sheet has no value.
    o = run(probe, vars={"R2d_Dropin_Min_Stay_Min": "20"})[0][0]["json"]
    check(o["stay"] == 20, "settings: sheet, then the old variable, then the default", json.dumps(o))

    # The seed sheet and the code agree: every key the code reads is a row, and every row is read.
    with open(SETTINGS_SEED, encoding="utf-8") as fh:
        seed = {r["Key"]: r for r in csv.DictReader(fh)}
    used = set()
    for f in ("c1-calendar-rule-check.json", "c6-scheduling-draft-assistant.json") + C2_FILES + C3_FILES:
        blob = json.dumps(load(f))
        used |= set(re.findall(r"cs(?:Num|List|Time|NumMap|Pairs)\('([a-z_]+)'", blob))
        used |= set(re.findall(r"=== '(slack_channel)'", blob))
    check(used == set(seed), "every Calendar Settings row is read, and every key read is a row",
          "only in code: %s; only in sheet: %s" % (sorted(used - set(seed)), sorted(set(seed) - used)))
    # Each seed default is what the code falls back to (a fresh sheet changes nothing).
    vals = dict((k, r["Value"]) for k, r in seed.items())
    check(vals["dropin_min_stay_min"] == "30" and vals["lead_time_min"] == "120" and vals["slot_step_min"] == "30"
          and vals["slack_channel"] == "C0CVBCZTPJT", "seed sheet carries today's values")

    # Wiring: one sheet read per workflow, after the node it was spliced behind, and it never stops the run.
    where = {"c1-calendar-rule-check.json": "Get Calendar Rules", "c6-scheduling-draft-assistant.json": "Get Conferences"}
    if HAS_C2:
        where.update({"c2-calendar-buffers.json": "Get Conferences", "c7-detect-conflicting-events.json": "Merge Triggers"})
    if HAS_C3:
        where["c3-meeting-type-sync.json"] = "Get Calendar Rules"
    for f, after in where.items():
        wf = load(f)
        sh = [n for n in wf["nodes"] if n["name"] == "Get Calendar Settings"]
        ok = (len(sh) == 1 and sh[0]["type"] == "n8n-nodes-base.dataTable"
              and sh[0]["parameters"]["dataTableId"]["value"] == BCW.SETTINGS_TABLE
              and sh[0].get("executeOnce") and sh[0].get("alwaysOutputData") and sh[0].get("onError") == "continueRegularOutput")
        check(ok, f + ": reads the Calendar Settings n8n table once, and a failed read continues")
        check(wf["connections"][after]["main"][0][0]["node"] == "Get Calendar Settings", f + ": sheet read follows " + after)
        slack = [n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.slack"]
        check(slack and all(n["parameters"]["channelId"] == {"__rl": True, "mode": "id", "value": CHANNEL_EXPR} for n in slack),
              f + ": every Slack post goes to the sheet's channel, default #calendar")
        blob = json.dumps(wf)
        check("U09M2QMJACF' }}" not in blob and "C08HH2DTVK6" not in blob, f + ": no DM or #scheduling fallback")
    if HAS_C2:
        r2d = load("c7-detect-conflicting-events.json")
        check(r2d["connections"]["Get Calendar Settings"]["main"][0][0]["node"] == "Get Conferences"
              and r2d["connections"]["Get Conferences"]["main"][0][0]["node"] == "Get Away"
              and r2d["connections"]["Get Away"]["main"][0][0]["node"] == "Restore Trigger Items"
              and r2d["connections"]["Restore Trigger Items"]["main"][0][0]["node"] == "Each New Event"
              and "return $('Merge Triggers').all().map(it => ({ json: it.json, pairedItem: { item: 0 } }));" in code_of(r2d, "Restore Trigger Items"),
              "C7 hands the trigger items on unchanged after the sheet read, into the per-event loop")
        # 2026-12-29: a batch (two events created in one minute) is checked event by event.
        by7 = {n["name"]: n for n in r2d["nodes"]}
        lp = by7.get("Each New Event", {})
        C7 = r2d["connections"]
        check(lp.get("type") == "n8n-nodes-base.splitInBatches" and lp.get("typeVersion") == 3 and lp["parameters"].get("batchSize") == 1
              and [x["node"] for x in C7["Each New Event"]["main"][0]] == ["All Events Checked"]
              and [x["node"] for x in C7["Each New Event"]["main"][1]] == ["Normalize Trigger"]
              and all(C7[e]["main"][0][0]["node"] == "Each New Event" for e in ("Skip Trigger Event", "No Conflicts", "Notify Slack", "Merge Write Branches")),
              "C7: Each New Event (Loop Over Items, batch 1) feeds Normalize Trigger, and every branch end returns to it")
        nsrc = code_of(r2d, "Normalize Trigger")
        check("$input.first().json" in nsrc and "$input.item.json" not in nsrc, "C7: Normalize Trigger reads the event it was handed")
        ea = ev("ea", "First call", "2027-01-11T10:00:00-05:00", "2027-01-11T10:30:00-05:00")
        eb = ev("eb", "Second call", "2027-01-11T14:00:00-05:00", "2027-01-11T14:30:00-05:00")
        nout, _ = run(nsrc, nodes={"Calendar Event Created": [ea, eb], "Merge Triggers": [ea, eb]}, inp=[eb])
        nj = (nout[0] if isinstance(nout, list) else nout)["json"]
        check(nj["trigId"] == "eb", "C7: Normalize Trigger checks the event it is handed (with the loop, one per pass); the loop check above is the one that fails on main", str(nj))
        # The channel expression picks the sheet's ID, rejects junk, and defaults to #calendar.
        expr = CHANNEL_EXPR[3:-2].strip()
        js = "const _ref = $; $ = n => Object.assign(_ref(n), { isExecuted: true });\nreturn [" + expr + "];"
        pick = lambda rows: run(js, nodes={"Get Calendar Settings": rows})[0][0]
        check(pick([{"Key": "slack_channel", "Value": "C0123456789"}]) == "C0123456789", "channel: the sheet's ID is used")
        check(pick([{"Key": "slack_channel", "Value": "#calendar"}]) == "C0CVBCZTPJT", "channel: a name instead of an ID falls back to #calendar")
        # Behavior: a sheet edit changes what C7 flags. A 30-min 1:1 inside a 2.5-hour meet & greet
        # leaves 120 min of the drop-in free: no conflict at the default 30-min stay.
        comp = code_of(r2d, "Compute Conflicts")
        def pt(h):
            e = "2027-01-06T%s:00-08:00" % h
            return e
        one = ev("o1", "Acme x AHB | CES 1:1", pt("08:30"), pt("09:00"))
        mg = ev("m1", "Coffee Meet & Greet @ CES", pt("08:30"), pt("11:00"))
        ctx = {"trigId": "o1", "trigTitle": one["summary"], "trigStartRaw": one["start"]["dateTime"],
               "trigEndRaw": one["end"]["dateTime"], "processTrigger": True}
        cnt = lambda rows: run(comp, nodes={"Normalize Trigger": [ctx], "Get Calendar Settings": rows},
                               inp=[one, mg])[0][0]["json"]["conflictCount"]
        check(cnt([]) == 0, "C7: default stay, a 1:1 inside a long meet & greet is fine")
        check(cnt([{"Key": "dropin_min_stay_min", "Value": "150"}]) == 1, "C7: a longer minimum stay in the sheet makes it a conflict")
        check(cnt([{"Key": "dropin_keywords", "Value": "jam session"}]) == 1, "C7: drop-in words come from the sheet")
    # Behavior: C6 offers times on the hour when the sheet says 60-minute spacing.
    c6 = load("c6-scheduling-draft-assistant.json")
    eng = code_of(c6, "Slot Engine (Code)")
    def offer(rows):
        nodes = {"Search Window Fields": [{"durationMinutes": 30, "searchStartDate": "2027-01-12", "searchEndDate": "2027-01-14"}],
                 "Extract with AI": [{"output": {"Meeting type": "other"}}], "Aggregate Busy Events": [{"data": []}],
                 "Get Calendar Rules": RULES, "Get Conferences": [], "Get Calendar Settings": rows,
                 "Missive Get Conversation Messages": [{"messages": [{"from_field": {"address": "alex@ahbadvisors.com"}}]}]}
        return run(eng, nodes=nodes, now=1798479000000)[0][0]["json"]
    o = offer([{"Key": "slot_step_min", "Value": "60"}, {"Key": "day_start", "Value": "11:00 AM"}])
    mins = [(_dt(x["startISO"]) // 60) % 60 for x in o["slots"]]
    hrs = [((_dt(x["startISO"]) // 3600) - 5) % 24 for x in o["slots"]]
    check(o["slots"] and all(m == 0 for m in mins) and all(h >= 11 for h in hrs),
          "C6: spacing and earliest time come from the sheet", str([x["Start"] for x in o["slots"]]))
    o = offer([{"Key": "slot_step_min", "Value": "often"}])
    check("slot_step_min" in o["summaryForEA"], "C6: Kendra's ping names a setting it could not read", o["summaryForEA"])


def test_away_days():
    """Away tab (2026-12-29, Alex): days off and days Alex works from another zone.
    C6 offers nothing on off days and reads his hours in the away zone; C1 flags
    off-day meetings and away-hours breaks; C7 prints in the away zone; a
    conference day wins. Also: the stretch window for far-away counterparts, the
    hours a person states, and both dates when they differ. Synthetic data only."""
    from zoneinfo import ZoneInfo
    wf = load("c6-scheduling-draft-assistant.json")
    eng = code_of(wf, "Slot Engine (Code)")
    now = 1798479000000  # 2026-12-28T17:30:00Z, a Monday
    ces = [{"name": "CES 2027", "city": "Las Vegas", "venues": "LVCC", "start_date": "2027-01-05",
            "end_date": "2027-01-08", "timezone": "America/Los_Angeles", "active": "true"}]
    paris = {"name": "Trip A", "start_date": "2027-01-11", "end_date": "2027-01-15", "kind": "working",
             "timezone": "Europe/Paris", "work_start": "", "work_end": "", "hours_in": "", "active": "true"}

    def slots(extra=None, away=None, start="2027-01-11", end="2027-01-15", conferences=None):
        out_ = dict({"Meeting type": "other"}, **(extra or {}))
        nodes = {"Search Window Fields": [{"durationMinutes": 30, "searchStartDate": start, "searchEndDate": end}],
                 "Extract with AI": [{"output": out_}], "Aggregate Busy Events": [{"data": []}],
                 "Get Calendar Rules": RULES, "Get Conferences": conferences or [], "Get Away": away or [],
                 "Missive Get Conversation Messages": [{"messages": [{"from_field": {"address": "alex@ahbadvisors.com"}}]}]}
        out, _ = run(eng, nodes=nodes, now=now)
        return out[0]["json"]

    def local(s, tz):
        return datetime.fromisoformat(s["startISO"].replace("Z", "+00:00")).astimezone(ZoneInfo(tz))

    # --- off days ---
    off = slots(away=[{"name": "Ski", "start_date": "2027-01-11", "end_date": "2027-01-12", "kind": "off", "active": "true"}])
    days = {local(s, "America/New_York").strftime("%Y-%m-%d") for s in off["slots"]}
    check(off["slotCount"] == 3 and not days & {"2027-01-11", "2027-01-12"}, "C6: no times on an off day", str(days))
    check("Alex is off 1/11–1/12 (Ski), so no times then." in off["summaryForEA"], "C6: Kendra is told which days are off", off["summaryForEA"])
    none = slots(away=[{"name": "Ski", "start_date": "2027-01-01", "end_date": "2027-01-31", "kind": "off", "active": "true"}])
    check(none["slotCount"] == 0, "C6: a window that is all off days offers nothing", str(none["slotCount"]))
    check(slots(away=[dict(paris, kind="off", active="FALSE")])["slots"][0]["Start"].endswith(" ET"), "C6: an inactive Away row is ignored")
    # --- working away, local hours (blank = day_start/day_end in the away zone) ---
    pa = slots(away=[paris])
    check(pa["slotCount"] == 3 and all(10 <= local(s, "Europe/Paris").hour and local(s, "Europe/Paris").hour * 60 + local(s, "Europe/Paris").minute + 30 <= 18 * 60
                                       for s in pa["slots"]), "C6: working from Paris, times fall in 10-6 Paris time", str([s["Start"] for s in pa["slots"]]))
    check(all(re.match(r"^\d{1,2}:\d{2} [AP]M Paris time \(\d{1,2}:\d{2} [AP]M ET\)$", s["Start"]) for s in pa["slots"])
          and all(s["alexTimeZone"] == "Europe/Paris" for s in pa["slots"]),
          "C6: away times read in Paris time with ET alongside", str([s["Start"] for s in pa["slots"]]))
    check("Alex works in Paris time 1/11–1/15 (Trip A)." in pa["summaryForEA"], "C6: Kendra is told Alex is away", pa["summaryForEA"])
    nine = slots(away=[dict(paris, work_start="9:00 AM", work_end="5:00 PM")])
    check(all(9 <= local(s, "Europe/Paris").hour < 17 for s in nine["slots"]) and
          any(local(s, "Europe/Paris").hour == 9 for s in nine["slots"]), "C6: away work hours set the window (9-5 Paris)", str([s["Start"] for s in nine["slots"]]))
    et = slots(away=[dict(paris, work_start="3:00 AM", work_end="11:00 AM", hours_in="ET")])
    check([s["startISO"] for s in et["slots"]] == [s["startISO"] for s in nine["slots"]],
          "C6: the same hours written on the ET clock give the same times", str([s["Start"] for s in et["slots"]]))
    bad = slots(away=[dict(paris, timezone="Paris")])
    check(all(s["Start"].endswith(" ET") for s in bad["slots"]) and 'Away row "Trip A" needs a time zone name' in bad["summaryForEA"],
          "C6: an Away row with a bad zone is ignored and named", bad["summaryForEA"])
    cw = slots(away=[dict(paris, start_date="2027-01-05", end_date="2027-01-08")], start="2027-01-06", end="2027-01-07", conferences=ces)
    check(cw["slots"] and all(" PT" in s["Start"] for s in cw["slots"]), "C6: a conference day wins over an Away row",
          str([s["Start"] for s in cw["slots"]]))
    # --- stretch window and stated hours (Dubai, 9 hours ahead in January) ---
    dub = {"Counterpart time zone": "Asia/Dubai", "Time zone evidence": "\"I work 8:00am to 6:00pm dubai time\"",
           "Counterpart work start": "8:00 AM", "Counterpart work end": "6:00 PM"}
    d = slots(dub)
    ok = all(8 * 60 <= local(s, "Asia/Dubai").hour * 60 + local(s, "Asia/Dubai").minute and
             local(s, "Asia/Dubai").hour * 60 + local(s, "Asia/Dubai").minute + 30 <= 18 * 60 for s in d["slots"])
    check(d["slotCount"] == 3 and ok, "C6: Dubai gets times inside their 8-6 by starting Alex early", str([s["Start"] for s in d["slots"]]))
    check(all(local(s, "America/New_York").hour >= 8 for s in d["slots"]), "C6: the stretch never starts before 8:00 AM ET")
    check("outside Alex's usual hours" in d["summaryForEA"] and "as they said" in d["summaryForEA"]
          and "fall outside their working day" not in d["summaryForEA"], "C6: Kendra is told the times are early for Alex", d["summaryForEA"])
    sf = slots({"Counterpart time zone": "America/Los_Angeles", "Time zone evidence": "\"in SF\""})
    check("outside Alex's usual hours" not in sf["summaryForEA"], "C6: no stretch when usual hours already fit", sf["summaryForEA"])
    check(all(local(s, "America/New_York").hour >= 10 for s in sf["slots"]), "C6: no early times when usual hours fit")
    nostated = slots(dict(dub, **{"Counterpart work start": "", "Counterpart work end": ""}))
    check("as they said" not in nostated["summaryForEA"] and nostated["counterpartHours"]["stated"] is False,
          "C6: without stated hours the Settings day is used", nostated["summaryForEA"])
    junk = slots(dict(dub, **{"Counterpart work start": "early", "Counterpart work end": "6:00 PM"}))
    check(junk["counterpartHours"]["stated"] is False, "C6: unreadable stated hours are ignored")
    # --- both dates when they differ (Singapore) ---
    sg = slots({"Counterpart time zone": "Asia/Singapore", "Time zone evidence": "\"in Singapore\""})
    for s in sg["slots"]:
        theirs, his = local(s, "Asia/Singapore").date(), local(s, "America/New_York").date()
        check((theirs != his) == ("ET)" in s["Date"]), "C6: a date shows Alex's too only when it differs", s["Date"] + " | " + s["Start"])
    # --- C1 ---
    c1 = load("c1-calendar-rule-check.json")
    by1 = {n["name"]: n for n in c1["nodes"]}
    check(c1["connections"][SETTINGS_NODE_NAME]["main"][0][0]["node"] == "Get Away"
          and c1["connections"]["Get Away"]["main"][0][0]["node"] == "Get Day Events"
          and c1["connections"]["Get Calendar Rules (Brief)"]["main"][0][0]["node"] == "Get Away (Brief)"
          and by1["Get Away"].get("onError") == "continueRegularOutput" and "Away_Table_Id" in json.dumps(by1["Get Away"]["parameters"]),
          "C1 reads the Away table on both paths, and a failed read never stops it")
    def c1_run(events, away):
        norm, _ = run(code_of(c1, "Normalize Trigger"), inp=events, now=C1_NOW)
        out, _ = run(code_of(c1, "Check Rules"), nodes={"Normalize Trigger": [norm[0]["json"]], "Get Calendar Rules": RULES,
                                                          "Get Away": away}, inp=events, now=C1_NOW)
        return " ".join(o["json"].get("text", "") for o in out)
    m = ev("m1", "Client call", iso("2026-12-22", "11:00"), iso("2026-12-22", "11:30"))
    txt = c1_run([m], [{"name": "Holiday", "start_date": "2026-12-22", "end_date": "2026-12-22", "kind": "off", "active": True}])
    check("a day off (Holiday)" in txt, "C1 flags a meeting booked on an off day", txt)
    check("day off" not in c1_run([m], []), "C1: no Away rows, no off-day flag")
    trip = {"name": "Trip B", "start_date": "2026-12-22", "end_date": "2026-12-22", "kind": "working", "timezone": "Europe/Paris",
            "work_start": "9:00 AM", "work_end": "5:00 PM", "hours_in": "local", "active": True}
    early = ev("m2", "Client call", iso("2026-12-22", "04:00"), iso("2026-12-22", "04:30"))
    check("outside Alex's hours while away" not in c1_run([early], [trip]), "C1: 10:00 AM Paris is inside the away hours")
    late_m = ev("m3", "Client call", iso("2026-12-22", "11:30"), iso("2026-12-22", "12:00"))
    txt = c1_run([late_m], [trip])
    check("outside Alex's hours while away" in txt and "Paris time" in txt, "C1 flags a meeting past the away hours, on the Paris clock", txt)
    # --- C7 ---
    if HAS_C2:
        r2d = load("c7-detect-conflicting-events.json")
        check(r2d["connections"]["Get Conferences"]["main"][0][0]["node"] == "Get Away", "C7 reads Away after Conferences")
        comp = code_of(r2d, "Compute Conflicts")
        def c7(trig, other, confs, away):
            ctx = {"trigId": trig["id"], "trigTitle": trig["summary"], "trigStartRaw": trig["start"]["dateTime"],
                   "trigEndRaw": trig["end"]["dateTime"], "processTrigger": True}
            out, _ = run(comp, nodes={"Normalize Trigger": [ctx], "Get Conferences": confs, "Get Away": away}, inp=[trig, other])
            return out[0]["json"]
        a = ev("c1", "Client call", "2027-01-12T10:00:00-05:00", "2027-01-12T10:30:00-05:00")
        b = ev("c2", "Other call", "2027-01-12T10:15:00-05:00", "2027-01-12T10:45:00-05:00")
        pr = [dict(paris)]
        check("4:00 PM GMT+1" in c7(a, b, [], pr)["slackSummary"], "C7: on a working-away day, times print in the away zone",
              c7(a, b, [], pr)["slackSummary"])
        check("10:00 AM EST" in c7(a, b, [], [dict(paris, kind="off")])["slackSummary"], "C7: an off day prints Eastern")
        cc = [{"name": "Show", "start_date": "2027-01-12", "end_date": "2027-01-12", "timezone": "America/Los_Angeles", "active": "TRUE"}]
        check("7:00 AM PST" in c7(a, b, cc, pr)["slackSummary"], "C7: a conference day wins over an Away row")
    # --- prompts ---
    by6 = {n["name"]: n for n in wf["nodes"]}
    schema = json.loads(by6["Extract Parser"]["parameters"]["inputSchema"])
    check("Counterpart work start" in schema["properties"] and "Counterpart work end" in schema["properties"],
          "C6 extract returns the hours a person states")
    sysw = by6["Write Email Draft"]["parameters"]["options"]["systemMessage"]
    check(sysw.count("NEVER use an em dash") == 1 and sysw.count("A time can show two or three zones") == 1
          and sysw.count("Copy it exactly.") == 1, "C6 writer: no dashes, both dates copied, each instruction once")


def test_golive_2026_12_30():
    """The fixes made before C2 writes to the calendar (Alex, 12/30: calendar sooner)."""
    if not (HAS_C2 and HAS_C3):
        return
    c2 = load("c2-calendar-buffers.json")
    plan_js, norm_js = code_of(c2, "Plan Buffers"), code_of(c2, "Normalize Trigger")
    now = int(datetime.fromisoformat("2027-01-07T12:00:00+00:00").timestamp() * 1000)
    d = "2027-01-14"
    KEN = [{"email": "alex@ahbadvisors.com", "self": True, "responseStatus": "accepted"},
           {"email": "kendra@ahbadvisors.com", "responseStatus": "accepted"}]
    # The mock has no isExecuted; this stands in for a run started by the form.
    FORM = ("const real$ = $; $ = n => n === 'Check Upcoming Meetings' ? { isExecuted: true } : real$(n);\n")

    def plan(trigs, nearby, form=False, live=False, static=None):
        nodes = {"Normalize Trigger": [{"parentId": e["id"], "parent": e, "cancelled": e["status"] == "cancelled"} for e in trigs],
                 "Get Calendar Rules": RULES, "Get Conferences": [], "Get Away": [],
                 "Find Existing Buffers": [{"items": []} for _ in trigs], "Get Meeting": trigs}
        out, st = run((FORM if form else "") + plan_js, nodes=nodes, inp=nearby,
                      vars={"Calendar_Buffers_Dry_Run": "false" if live else "true"}, static=static, now=now)
        return out[0]["json"], st

    def mins(b):
        t = lambda x: datetime.fromisoformat(b[x]["dateTime"].replace("Z", "+00:00"))
        return int((t("end") - t("start")).total_seconds() // 60)

    def made(e, nearby):
        _, st = plan([e], nearby)
        got = st["c2DryRun"].get(e["id"]) or {"buffers": []}
        return {b["extendedProperties"]["private"]["aosBufferSide"]: mins(b) for b in got["buffers"]}

    # 1. Holds get no buffers, with or without the one-letter lead; a type picked by hand wins.
    for title in ("Content: approve tomorrow's news card (15 min)", "A: Athena inbox", "P: ALEX TIME"):
        h = ev("h", title, iso(d, "21:00"), iso(d, "21:15"), attendees=KEN)
        check(made(h, [h]) == {}, "golive: a hold gets no buffer (%s)" % title, str(made(h, [h])))
    typed = ev("h", "Content: Acme review", iso(d, "21:00"), iso(d, "22:00"),
               extendedProperties={"private": {"aosMeetingType": "READOUT"}})
    check(made(typed, [typed]) == {"before": 30, "after": 60}, "golive: a type picked by hand beats the hold words", str(made(typed, [typed])))
    plain = ev("m", "Acme / AHB", iso(d, "19:00"), iso(d, "20:00"))
    check(made(plain, [plain]) == {"after": 10}, "golive: an ordinary meeting still gets its 10 minutes", str(made(plain, [plain])))

    # 2. Airport time is not cut by Alex's own block, but is by a real meeting.
    fl = ev("f", "Flight DL 795 | LAS to JFK", iso(d, "20:25"), iso(d, "23:59"), solo=True)
    course = ev("c", "Course Work", iso(d, "19:00"), iso(d, "20:00"), solo=True)
    full = made(fl, [fl]).get("before", 0)
    both = lambda m: m.get("travel", 0) + m.get("before", 0)
    full = both(made(fl, [fl]))
    check(full >= 135 and both(made(fl, [fl, course])) == full, "golive: a solo block does not shorten airport time", str(made(fl, [fl, course])))
    check(made(fl, [fl, plain]).get("before") == 25, "golive: a real meeting still does", str(made(fl, [fl, plain])))

    # 3. A dinner and its reservation share one buffer on each side they share.
    loc = "3730 S Las Vegas Blvd, Las Vegas, NV 89158"
    dinner = ev("a-din", "Dinner at Gymkhana", iso(d, "22:00"), iso(d, "23:00"), location=loc)
    res = ev("b-res", "Reservation at Gymkhana", iso(d, "22:00"), iso(d, "23:30"), solo=True, location=loc)
    b1, b2 = made(dinner, [dinner, res]), made(res, [dinner, res])
    check(("before" in b1) != ("before" in b2), "golive: same start, one before-buffer", str((b1, b2)))
    same = dict(res, end={"dateTime": iso(d, "23:00")})
    b1, b2 = made(dinner, [dinner, same]), made(same, [dinner, same])
    check(set(b1) == {"before", "after"} and b2 == {}, "golive: same start and end, the meeting with guests keeps both", str((b1, b2)))
    _, st = plan([dinner], [dinner, same], live=True, static={})
    p, _ = plan([dict(dinner, status="cancelled")], [same], live=True, static=st)
    check(any(a["op"] == "nudge" and a["parentId"] == "b-res" for a in p["actions"]),
          "golive: deleting the meeting that held the shared buffer re-checks the other", str([a["op"] for a in p["actions"]]))

    # 4. The form: what goes in, the list in dry run, the writes when live.
    allday = {"id": "ad", "summary": "Hotel", "status": "confirmed", "start": {"date": d}, "end": {"date": "2027-01-15"}}
    hold = ev("h", "W: Work Block 1", iso(d, "13:00"), iso(d, "13:25"), solo=True)
    buf = ev("bf", "Buffer: x", iso(d, "20:00"), iso(d, "20:10"), solo=True,
             extendedProperties={"private": {"aosBufferOwner": "c2-calendar-buffers"}})
    rec = ev("rt", "\U0001f68c Travel", iso(d, "16:00"), iso(d, "16:30"), solo=True)
    ids = lambda out: [o["json"]["parentId"] for o in out]
    out, _ = run(FORM + norm_js, inp=[allday, hold, buf, rec, plain, fl])
    check(ids(out) == ["m", "f"], "golive: the form looks only at meetings that can have a buffer", str(ids(out)))
    out, _ = run(norm_js, inp=[allday, hold, buf, plain])
    check(ids(out) == ["ad", "h", "m"], "golive: an ordinary trigger is unchanged", str(ids(out)))
    early = dict(plain, start={"dateTime": iso(d, "14:00")}, end={"dateTime": iso(d, "15:00")})   # well clear of the flight
    p, st = plan([early, fl], [early, fl], form=True)
    p2, _ = plan([early, fl], [early, fl], form=True, static=st)
    dry = c2["connections"]["Dry Run?"]["main"]   # planned actions reach the writers only through its false side
    check([x["node"] for x in dry[0]] == ["DM Kendra (Dry Run)"] and "DM Kendra (Dry Run)" not in c2["connections"],
          "golive: in dry run the list is posted and the run ends there", str(dry))
    check(p["dryRun"] and p["anyChanges"] and all(x in p["dmText"] for x in
          ("the list to approve", "Acme / AHB", "DL 795", "2 meetings")), "golive: dry run posts one list and writes nothing", p["dmText"][:300])
    check(p2["dmText"] == p["dmText"], "golive: pressing it again posts the full list again", p2["dmText"][:200])
    p, _ = plan([plain], [plain], form=True, live=True)
    ops = [a["op"] for a in p["actions"]]
    priv = p["actions"][0]["body"]["extendedProperties"]["private"] if ops[:1] == ["create"] else {}
    check(ops == ["create", "notify"] and priv.get("aosBufferBulk") and "making these changes to 1" in p["actions"][-1]["line"],
          "golive: live, it adds the buffers and posts one report", str(ops))
    p, _ = plan([plain], [plain], live=True)
    check("aosBufferBulk" not in json.dumps(p), "golive: an ordinary run carries no bulk stamp")
    C, by = c2["connections"], {n["name"]: n for n in c2["nodes"]}
    check("Check Upcoming Meetings" in C and C["Check Upcoming Meetings"]["main"][0][0]["node"] == "Get Upcoming Events" and
          C["Get Upcoming Events"]["main"][0][0]["node"] == "Normalize Trigger", "golive: the form is wired in")
    check("aosBufferBulk" in by["Mark Buffer Made"]["parameters"]["jsonBody"] and
          "batching" in by["Create Buffer"]["parameters"]["options"], "golive: bulk stamp and pacing on the writes")

    # 5. C1 and C7 ignore a meeting C2's bulk run touched, and nothing else.
    r2d = load("c7-detect-conflicting-events.json")
    n7, comp = code_of(r2d, "Normalize Trigger"), code_of(r2d, "Compute Conflicts")
    n1 = code_of(load("c1-calendar-rule-check.json"), "Normalize Trigger")
    stamp = {"private": {"aosBufferBulk": "2027-01-07T12:00:00.000Z"}}
    just = dict(plain, extendedProperties=stamp, updated="2027-01-07T12:01:00.000Z")
    later = dict(plain, extendedProperties=stamp, updated="2027-01-07T12:30:00.000Z")

    def c7(e):
        o, _ = run(n7, inp=[e], now=now)
        return (o if isinstance(o, dict) else o[0])["json"]["processTrigger"]

    c1 = lambda e: run(n1, inp=[e], now=now)[0][0]["json"]["process"]
    check(not c7(just) and not c1(just), "golive: C1 and C7 skip C2's own bulk touch")
    check(c7(later) and c1(later) and c7(plain) and c1(plain), "golive: a later change to the same meeting is checked")

    # 6. C7: Travel blocks, all-day events and "P: ALEX TIME" never conflict.
    check(not c7(rec), "golive: a Reclaim Travel block raises nothing")
    check(c7(ev("tr", "Travel planning with Acme", iso(d, "16:00"), iso(d, "16:30"))), "golive: a meeting about travel is still checked")
    trig = ev("t", "Acme / AHB", iso(d, "16:00"), iso(d, "17:00"))
    ctx = {"trigId": "t", "trigTitle": trig["summary"], "trigStartRaw": trig["start"]["dateTime"],
           "trigEndRaw": trig["end"]["dateTime"], "processTrigger": True}

    def hits(others):
        o, _ = run(comp, nodes={"Normalize Trigger": [ctx]}, inp=[trig] + others)
        return [c["title"] for c in o[0]["json"]["conflicts"]]
    me = ev("p", "P: ALEX TIME", iso(d, "16:15"), iso(d, "16:45"), solo=True)
    real = ev("r", "Beta call", iso(d, "16:30"), iso(d, "17:30"))
    check(hits([rec, allday, me]) == [], "golive: none of the three counts as a conflict", str(hits([rec, allday, me])))
    check(hits([rec, allday, me, real]) == ["Beta call"], "golive: a real overlap still does", str(hits([real])))

    # 7. C3: a pair is seen even when one of the two is already synced.
    c3js = code_of(load("c3-meeting-type-sync.json"), "Plan Type Sync")

    def c3(tasks, static=None):
        o, _ = run(c3js, nodes={"Get Agenda Tasks": [{"tasks": tasks}], "Get Calendar Rules": RULES},
                   vars={"ClickUp_Meeting_Type_Field_Id": C3_FIELD}, static=static or {}, now=1800000000000)
        return [x["json"] for x in o]
    done = {"c3Done": {"t1": {"v": "STEERCO", "u": "1700000000000", "g": "same", "x": 9000000000000}},
            "c3Seen": {"t1": {"v": "STEERCO", "g": "same", "x": 9000000000000}}}
    for label, other in (("another type", 1), ("no type", None)):
        p = c3([c3_task("t1", 0, "same"), c3_task("t2", other, "same")], static=copy.deepcopy(done))
        check([x["taskId"] for x in p] == ["t2"] and "two agenda tasks" in p[0].get("problem", "") and p[0]["ruleId"] == "",
              "golive: C3 leaves a synced type alone when a second task has " + label, str(p))
    p = c3([c3_task("t1", None, "same"), c3_task("t2", None, "same")])
    check(len(p) == 1 and not p[0].get("problem"), "golive: two untyped tasks on one event are not a problem", str(p))

    # 8. C5 and C6: the comment removes the label and moves the thread; no dead addresses.
    for f, post, label in (("c5-check-availability-for-invitations.json", "Post Not-An-Invite Comment", "0e8d8577-ffa9-4972-849a-e55dc5c7da7b"),
                           ("c6-scheduling-draft-assistant.json", "Post Not-Scheduling Comment", "dcb38c89-f619-41c8-962c-07fec6852644")):
        w, code = load(f), f[:2].upper()
        by = {n["name"]: n for n in w["nodes"]}
        pst = json.loads(re.sub(r"\{\{.*?\}\}", "conv", by[post]["parameters"]["jsonBody"].lstrip("=")))["posts"]
        check(pst.get("remove_shared_labels") == [label] and pst.get("add_to_team_inbox") is True and pst.get("team") and
              pst.get("organization") and pst["conversation"] == "conv" and pst["markdown"] and pst["notification"]["title"],
              "golive: %s changes the label through its post" % code, str(pst))
        urls = " ".join(str(n["parameters"].get("url", "")) for n in w["nodes"])
        check("/labels" not in urls and "/team" not in urls, "golive: %s calls no address Missive lacks" % code)
        refs = {c["node"] for v in w["connections"].values() for outs in v.values() for o in outs for c in (o or [])}
        check(refs | set(w["connections"]) <= set(by), "golive: %s has no link to a removed node" % code)
    c5 = {n["name"]: n for n in load("c5-check-availability-for-invitations.json")["nodes"]}
    check("/posts?" in c5["Check Avails Marker"]["parameters"]["url"] and "$json.posts" in json.dumps(c5["Avails Already Checked?"]["parameters"]),
          "golive: C5 looks for its note among posts, where it writes it")


def test_buffer_titles_2026_12_31():
    """Reclaim-style titles (Alex, 12/31): what the buffer is, not which meeting."""
    d = "2026-12-22"
    def titles(e):
        plan, _ = c2_plan([e], [e], None, vars=C2_LIVE, static={})
        return {a["side"]: a["body"]["summary"] for a in plan["actions"] if a["op"] == "create"}
    at_ = lambda t, **k: ev("T1", t, iso(d, "15:00"), iso(d, "16:00"), **k)
    addr = "135 E 71st St, New York, NY 10021, USA"
    check(titles(at_("Acme catch-up", attendees=GUEST)) == {"after": "😎 Decompress"}, "titles: a call is followed by Decompress")
    check(titles(at_("Acme steerco", attendees=GUEST)) == {"before": "📝 Prep", "after": "😎 Decompress"}, "titles: a steerco has Prep and Decompress")
    check(titles(at_("Dentist", location=addr)) == {"before": "🚌 Travel to Dentist", "after": "🚌 Travel from Dentist"}, "titles: an appointment at an address has Travel")
    check(titles(at_("P: Bradford Training")) == {"after": "😎 Decompress"}, "titles: training is followed by Decompress",
          str(titles(at_("P: Bradford Training"))))
    # A flight: the trip and the airport are two events that touch (Alex, 12/31).
    fl = ev("T1", "✈️ Flight DL 607 | JFK to LAS", iso(d, "15:00"), iso(d, "21:00"))
    def spans(events):
        plan, _ = c2_plan([fl], events, None, vars=C2_LIVE, static={})
        return {a["side"]: (a["body"]["summary"], a["body"]["start"]["dateTime"][11:16], a["body"]["end"]["dateTime"][11:16],
                            a["body"]["extendedProperties"]["private"]["aosBufferFor"]) for a in plan["actions"]}, plan
    s, plan = spans([fl])
    check(s["travel"][:3] == ("🚌 Travel to JFK", "17:15", "18:30") and s["before"][:3] == ("✈️ Airport", "18:30", "20:00")
          and s["after"][0] == "🛬 Landing" and "(75 to JFK)" in s["travel"][3] and "(90 at airport)" in s["before"][3],
          "flight: 75 of travel, then 90 at the airport", str(s))
    check("add airport travel buffer" in plan["dmText"], "flight: the report names the trip", plan["dmText"])
    busy = lambda end: ev("B9", "Acme call", iso(d, "12:00"), iso(d, end), attendees=GUEST)
    s, plan = spans([fl, busy("13:10")])
    check(s["travel"][1:3] == ("18:10", "18:30") and s["before"][1] == "18:30" and "shortened" in plan["dmText"],
          "flight: a meeting cuts the trip before the airport time", str(s))
    s, plan = spans([fl, busy("14:00")])
    check("travel" not in s and s["before"][1:3] == ("19:00", "20:00") and "shortened" in plan["dmText"], "flight: no room for the trip", str(s))
    # The one block of 165 minutes made on 12/31 becomes two, and then nothing more changes.
    cal = FakeCal([fl])
    c2_converge(cal, "T1")
    tr, bf = cal.by_side("T1")["travel"][0], cal.by_side("T1")["before"][0]
    cal.ev.pop(tr["id"])
    cal.priv("T1").pop("aosBufferMade_travel")
    cal.ev[bf["id"]].update(summary="Buffer: x (75 to JFK + 90 at airport)", start=tr["start"])
    cal.ev[bf["id"]]["extendedProperties"]["private"].pop("aosBufferFor")
    runs = c2_converge(cal, "T1")
    sd = cal.by_side("T1")
    check(runs == [["create", "move"]] and sd["before"][0]["id"] == bf["id"] and sd["travel"][0]["end"] == sd["before"][0]["start"]
          and len(cal.buffers("T1")) == 3, "flight: the old single block is split once", str((runs, c2_state(cal, "T1"))))
    # Deleting only the trip keeps the airport time, and the trip stays deleted.
    cal.ev.pop(sd["travel"][0]["id"])
    c2_converge(cal, "T1")
    sd = cal.by_side("T1")
    check("travel" not in sd and len(sd["before"]) == 1 and cal.priv("T1").get("aosBufferSuppressed_travel") == "1",
          "flight: a trip deleted by hand stays deleted", str(c2_state(cal, "T1")))
    # The 43 buffers made before this change are renamed in place, once, and keep their ids and times.
    m = at_("Bianca <> Alex - Demo", attendees=GUEST)
    cal = FakeCal([m])
    c2_converge(cal, "T1")
    b = cal.buffers("T1")[0]
    old = cal.ev[b["id"]]
    old["summary"] = "Buffer: Bianca <> Alex - Demo"
    old["extendedProperties"]["private"].pop("aosBufferFor")
    runs = c2_converge(cal, "T1")
    new = cal.buffers("T1")
    check(runs == [["move"]] and len(new) == 1 and new[0]["id"] == b["id"] and new[0]["start"] == b["start"] and new[0]["end"] == b["end"]
          and new[0]["summary"] == "😎 Decompress", "titles: an old buffer is renamed once, in place", str((runs, new)))
    check("<" not in new[0]["description"] and "Bianca" in new[0]["description"], "titles: the meeting is named in the description", new[0]["description"])
    old = cal.ev[b["id"]]
    old["summary"] = "Buffer: x"
    plan = c2_live_run(cal, "T1")
    check("rename after buffer: 😎 Decompress" in plan["dmText"] and "(was" not in plan["dmText"], "titles: the report says rename", plan["dmText"])
    w = {n["name"]: n for n in load("c2-calendar-buffers.json")["nodes"]}
    check(all(w[n]["parameters"]["options"]["batching"]["batch"]["batchSize"] == 1 for n in
              ("Create Buffer", "Mark Buffer Made", "Tag Meeting", "Move Buffer", "Stamp After Move", "Stamp After Delete",
               "Unmark Buffer Made", "Nudge Neighbour")), "C2 never sends two writes to a meeting at once")
    # The address: on the way there only, and it follows the meeting (Alex, 12/31).
    cal = FakeCal([at_("🍽️ AHB | Dinner with Pat", location=addr, attendees=GUEST)])
    c2_converge(cal, "T1")
    s = {k: v[0] for k, v in cal.by_side("T1").items()}
    check(s["before"]["summary"] == "🚌 Travel to Dinner with Pat" and s["before"]["location"] == addr and s["after"]["location"] == "",
          "address: the way there carries it, emoji and AHB are dropped from the name", str(s))
    cal.ev["T1"]["location"] = "1388 2nd Ave, New York, NY 10021"
    runs = c2_converge(cal, "T1")
    s = {k: v[0] for k, v in cal.by_side("T1").items()}
    check(runs == [["move"]] and s["before"]["location"].startswith("1388 2nd"), "address: a new address updates the buffer, once", str(runs))
    conf = [{"name": "CES 2027", "start_date": "2026-12-22", "end_date": "2026-12-22", "city": "Las Vegas", "timezone": "America/Los_Angeles",
             "venues": "ARIA", "active": True}]
    def conf_titles(loc, **k):
        e = at_("Coffee | Alex + Karen", location=loc, **k)
        plan, _ = c2_plan([e], [e], None, vars=C2_LIVE, static={}, confs=conf)
        return [(a["body"]["summary"], a["body"]["location"]) for a in plan["actions"]]
    got = conf_titles("ARIA Resort & Casino, 3730 S Las Vegas Blvd, Las Vegas, NV 89158", attendees=GUEST)
    check(got and got[0] == ("🎪 Travel to Coffee | Alex + Karen", "ARIA Resort & Casino, 3730 S Las Vegas Blvd, Las Vegas, NV 89158")
          and got[1] == ("🎪 Travel from Coffee | Alex + Karen", ""), "conference: its own emoji", str(got))
    got = conf_titles(addr, attendees=GUEST)
    check(got and got[0][0].startswith("🚌"), "conference: a meeting in another city on those days is ordinary travel", str(got))
    long = titles(at_("The Very Long Name of a Panel About Advertising and Everything Else in Media", location=addr))["before"]
    check(len(long) < 80 and long.endswith("…"), "titles: a long name is cut", long)
    # Two meetings start together and only one needs travel: same answer in either order.
    first = ev("T1", "Acme catch-up", iso(d, "15:00"), iso(d, "15:30"), attendees=GUEST)
    call = ev("T2", "Acme call", iso(d, "15:45"), iso(d, "16:15"), attendees=GUEST)
    trip = ev("T3", "Dentist", iso(d, "15:45"), iso(d, "16:30"), location=addr)
    got = []
    for day in ([first, call, trip], [first, trip, call]):
        plan, _ = c2_plan([first], day, None, vars=C2_LIVE, static={})
        got.append([a["side"] for a in plan["actions"]])
    check(got == [[], []], "same start: the trip's buffer is served first, whatever the order", str(got))


def test_full_emails_2026_12_31():
    """C5 and C6 read whole emails, and tell Kendra when the AI gives no answer."""
    def msg(i, who, at, preview):
        return {"id": i, "from_field": {"address": who, "name": who}, "delivered_at": at, "subject": "S", "preview": preview, "to_fields": []}
    listed = {"messages": [msg("m3", "new@client.com", 300, "Alex, the biggest opportunity is on #2, with s"),
                           msg("m2", "alex@ahbadvisors.com", 200, "Hi"), msg("m1", "old@client.com", 100, "First")]}
    html = ("<html><head><title>T</title><style>p{color:red}</style></head><p>Alex,&nbsp;the biggest opportunity is on #2.</p>"
            "<div>Can you do Tuesday at 2 &amp; bring &#8220;the deck&#8221;? 5 &lt; 6</div><br>Joe</html>")
    for f in ("c5-check-availability-for-invitations.json", "c6-scheduling-draft-assistant.json"):
        w, tag = load(f), f[:2].upper()
        by, C = {n["name"]: n for n in w["nodes"]}, w["connections"]
        nxt = lambda a, o=0: [x["node"] for x in C[a]["main"][o]]
        check(nxt("Missive Get Conversation Messages") == ["Get Full Emails"] and nxt("Get Full Emails") == ["Read Full Emails"]
              and nxt("Read Full Emails") == ["Flatten Messages"], tag + " fetches the full emails before reading them")
        get = by["Get Full Emails"]
        ids, _ = run("return [{ json: { v: (" + re.search(r"\{\{(.*)\}\}", get["parameters"]["url"]).group(1) + ") } }];", inp=[listed])
        check(get["parameters"]["url"].startswith("=https://public.missiveapp.com/v1/messages/{{") and ids[0]["json"]["v"] == "m3,m2,m1"
              and get.get("retryOnFail") and get.get("credentials") == by["Missive Get Conversation Messages"].get("credentials"),
              tag + " asks Missive for every listed email by id", str(ids))
        code = by["Read Full Emails"]["parameters"]["jsCode"]
        L = listed["messages"]
        several = {"messages": [dict(L[2], body="<p>" + "old " * 2000 + "</p>"), dict(L[0], body=html), dict(L[1], body="")]}
        out, _ = run(code, inp=[several])
        ms = out[0]["json"]["messages"]
        t = ms[0]["preview"]
        check([m["id"] for m in ms] == ["m3", "m2", "m1"] and "Tuesday at 2 & bring \u201cthe deck\u201d? 5 < 6" in t and "Joe" in t
              and "color:red" not in t and "<p>" not in t, tag + " gives the AI the whole email as plain text", t)
        check(ms[1]["preview"] == "Hi" and len(ms[2]["preview"]) < 2100 and "left out" in ms[2]["preview"],
              tag + " keeps the preview for an empty body and shortens older emails", str(len(ms[2]["preview"])))
        one, _ = run(code, inp=[{"messages": dict(L[0], body=html)}])
        check("Tuesday at 2" in one[0]["json"]["messages"][0]["preview"], tag + " reads a thread with one email (Missive sends an object)")
        flat = {a["name"]: a["value"] for a in by["Flatten Messages"]["parameters"]["assignments"]["assignments"]}
        js = lambda e: "return [{ json: { v: (" + e.strip()[3:].strip()[:-2] + ") } }];"
        txt, _ = run(js(flat["messagesText"]), inp=[out[0]["json"]])
        check("Tuesday at 2" in txt[0]["json"]["v"], tag + " passes the full text on to the AI steps")
        if tag == "C6":
            s, _ = run(js(flat["senderEmail"]), inp=[out[0]["json"]])
            check(s[0]["json"]["v"] == "new@client.com", "C6 replies to whoever wrote last, not first", str(s))
            k = {"messages": [msg("m4", "kendra@ahbadvisors.com", 400, "x")] + listed["messages"]}
            s, _ = run(js(flat["senderEmail"]), inp=[k])
            check(s[0]["json"]["v"] == "new@client.com", "C6 never addresses the reply to Kendra", str(s))
        for ai, tell in (("Classify with AI", "Tell Kendra AI Was Unsure"), ("Extract with AI", "Tell Kendra Details Unclear")):
            check(by[ai].get("onError") == "continueErrorOutput" and by[ai].get("retryOnFail") is True and by[ai].get("maxTries") == 2
                  and nxt(ai, 1) == [tell] and len(nxt(ai)) == 1, tag + " tells Kendra when '%s' fails twice" % ai)
            al = by[tell]
            check("<@U09M2QMJACF>" in al["parameters"]["text"] and "conversationWebUrl" in al["parameters"]["text"] and al.get("credentials")
              and "C0CVBCZTPJT" in al["parameters"]["channelId"]["value"], tag + " alert names Kendra, links the email, posts in #calendar")
        check(len({n["id"] for n in w["nodes"]}) == len(w["nodes"]) and len({tuple(n["position"]) for n in w["nodes"]}) == len(w["nodes"]),
              tag + " nodes have their own ids and places")


SLOW_TESTS = ("test_c2_state_table", "test_v2_review_fixes", "test_preclose_round4", "test_v2_c2_state_rows")


def _run_one(t):
    """One test, counted on its own: (checks passed, failures)."""
    PASSES[0] = 0
    del FAILS[:]
    try:
        t()
    except Exception as e:  # a crash is a failure, not a skip
        FAILS.append("%s crashed: %s" % (t.__name__, e))
    if NODE[0] is not None and NODE[1] == os.getpid():
        NODE[0].stdin.close()
        NODE[0].wait(timeout=10)
        NODE[0] = None
    out = (PASSES[0], list(FAILS))
    PASSES[0] = 0
    del FAILS[:]
    return out


def main():
    if shutil.which("node") is None:
        print("SKIP: node not installed")
        return 0
    c2_tests = (test_c2_dry_run_lunch, test_c2_live_never_touches_foreign_events, test_c2_trims_and_skips,
                test_preclose_round4, test_c2_state_table) if HAS_C2 else ()
    if not HAS_C2:
        print("C2 not in this checkout: C2 and R2d checks skipped")
    v2_tests = (test_v2_seed, test_v2_in_person, test_v2_flights, test_v2_classify, test_v2_r2c, test_c6_before_ces, test_c6_counterpart_zone, test_away_days,
                test_v2_untyped_list_off, test_calendar_settings, test_fresh_build_inactive) + ((test_v2_c2_state_rows,) if HAS_C2 else ()) + ((test_c3, test_c3_review_fixes) if HAS_C3 else ()) + \
        ((test_v2_review_fixes, test_r2d_attendance, test_golive_2026_12_30, test_full_emails_2026_12_31, test_buffer_titles_2026_12_31) if HAS_C2 else ())
    tests = (test_seed, test_build_in_sync, test_node_syntax, test_structure, test_c1_monday_readout,
                  test_c1_real_week, test_c1_skips, test_c1_mixed_day_and_gap, test_c1_work_block_yields,
                  test_c1_brief_line, test_r2c, test_review_fixes, test_preclose_round1, test_preclose_round2,
                  test_preclose_round3, test_dst) + c2_tests + v2_tests
    # Each test runs in its own process (2026-12-30): they share no state, and the
    # suite took 77 s one after another. JOBS=1 runs them in order, as before.
    # Six at a time by default, so a run leaves room for the other jobs on the Mac.
    jobs = int(os.environ.get("JOBS") or min(6, max(1, (os.cpu_count() or 2) // 2)))
    if jobs > 1:
        ctx = multiprocessing.get_context("fork")
        with ctx.Pool(jobs, maxtasksperchild=1) as pool:
            # Longest first, so the slowest test is not left running alone at the end.
            slow = [t for t in tests if t.__name__ in SLOW_TESTS]
            order = slow + [t for t in tests if t not in slow]
            results = pool.map(_run_one, order, chunksize=1)
    else:
        results = [_run_one(t) for t in tests]
    for passed, fails in results:
        PASSES[0] += passed
        FAILS.extend(fails)
    print("%d checks passed, %d failed" % (PASSES[0], len(FAILS)))
    for f in FAILS:
        print("FAIL:", f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
