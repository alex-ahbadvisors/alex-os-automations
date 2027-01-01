#!/usr/bin/env python3
"""Tests for [C8] Calendar Sheet Mirror. Synthetic rows only; no network.

Run: python3 scripts/tests/test_calendar_mirror.py
"""
import json
import os
import re
import subprocess
import shutil
import tempfile
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WF = os.path.join(REPO, "n8n-workflows", "c8-calendar-sheet-mirror.json")
FAILS, PASSES = [], [0]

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
const fn = new Function('$', '$getWorkflowStaticData', spec.code);
const out = fn(ref, () => store);
process.stdout.write(JSON.stringify({ out, staticData: store }));
"""


def check(cond, name, detail=""):
    if cond:
        PASSES[0] += 1
    else:
        FAILS.append(name + (": " + detail if detail else ""))


def run(code, nodes, static=None):
    p = subprocess.run(["node", "-e", RUNNER], input=json.dumps({"code": code, "nodes": nodes, "staticData": static or {}}),
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-1500:])
    r = json.loads(p.stdout)
    return [i["json"] for i in r["out"]], r["staticData"]


def wf():
    with open(WF, encoding="utf-8") as fh:
        return json.load(fh)


def code_of(w, name):
    return next(n for n in w["nodes"] if n["name"] == name)["parameters"]["jsCode"]


TABLE_RULES = [
    {"id": 1, "rule_id": "STEERCO", "buffer_before_min": 30, "buffer_after_min": 60, "active": True, "earliest_start": "08:30", "title_keywords": "steerco"},
    {"id": 2, "rule_id": "LUNCH", "buffer_before_min": 30, "buffer_after_min": 45, "active": True, "earliest_start": "", "title_keywords": "lunch"},
    {"id": 3, "rule_id": "OLD", "buffer_before_min": 0, "buffer_after_min": 0, "active": False, "earliest_start": "", "title_keywords": "old"},
]
TABLE_CONF = [{"id": 1, "name": "CES 2027", "city": "Las Vegas", "start_date": "2027-01-05", "end_date": "2027-01-08", "timezone": "America/Los_Angeles", "active": True}]


def base_nodes(**over):
    n = {
        "Get Calendar Settings": [{}],
        "Read Settings Tab": [{"row_number": 2, "Key": "slack_channel", "Setting": "Channel", "Value": "C0CVBCZTPJT"},
                              {"row_number": 3, "Key": "dropin_min_stay_min", "Setting": "Stay", "Value": 30}],
        "Read Rules Tab": [
            {"row_number": 2, "rule_id": "STEERCO", "buffer_before_min": "30", "buffer_after_min": "45", "active": "TRUE", "earliest_start": "8:30 AM", "title_keywords": "steerco"},
            {"row_number": 3, "rule_id": "LUNCH", "buffer_before_min": 30, "buffer_after_min": 45, "active": True, "earliest_start": "", "title_keywords": "lunch"},
            {"row_number": 4, "rule_id": "", "buffer_before_min": "15", "buffer_after_min": "", "active": "", "earliest_start": "", "title_keywords": ""},
            {"row_number": 5, "rule_id": "COFFEE", "buffer_before_min": "abc", "buffer_after_min": "15", "active": "true", "earliest_start": "", "title_keywords": "coffee"},
            {"row_number": 6, "rule_id": "BD", "buffer_before_min": "0", "buffer_after_min": "15", "active": "yes", "earliest_start": "", "title_keywords": "bd"},
            {"row_number": 7, "rule_id": "LUNCH", "buffer_before_min": 99, "buffer_after_min": 99, "active": True, "earliest_start": "", "title_keywords": "lunch"},
        ],
        "Read Conferences Tab": [{"row_number": 2, "name": "CES 2027", "city": "Las Vegas", "start_date": "1/5/2027", "end_date": "2027-01-08", "timezone": "America/Los_Angeles", "active": "TRUE"}],
        "Get Calendar Rules": TABLE_RULES,
        "Get Conferences": TABLE_CONF,
    }
    n.update(over)
    return n


NONE = [{"_none": True}]   # a lane with no changes hands on one placeholder


def test_plans():
    w = wf()
    rules, _ = run(code_of(w, "Plan Rules"), base_nodes())
    by = {r["rule_id"]: r for r in rules}
    check(set(by) == {"STEERCO", "BD"}, "only changed and new rules are written", str(sorted(by)))
    check(by.get("STEERCO", {}).get("buffer_after_min") == 45 and isinstance(by["STEERCO"]["buffer_before_min"], int)
          and by["STEERCO"]["active"] is True and by["STEERCO"]["earliest_start"] == "08:30",
          "a changed rule keeps the table's types and the HH:MM time", json.dumps(by.get("STEERCO")))
    check(by.get("BD", {}).get("active") is True, "a new rule is added", json.dumps(by.get("BD")))
    conf, _ = run(code_of(w, "Plan Conferences"), base_nodes())
    check(conf == NONE, "a date typed as 1/5/2027 matches 2027-01-05 (no rewrite, placeholder only)", json.dumps(conf))
    sett, _ = run(code_of(w, "Plan Settings"), base_nodes())
    check(sorted(s["key"] for s in sett) == ["dropin_min_stay_min", "slack_channel"] and all(set(s) == {"key", "value"} for s in sett)
          and next(s for s in sett if s["key"] == "dropin_min_stay_min")["value"] == "30",
          "settings fill an empty Calendar Settings table, key and value only, as text", json.dumps(sett))
    sett2, _ = run(code_of(w, "Plan Settings"), base_nodes(**{"Get Calendar Settings": [{"id": 1, "key": "slack_channel", "value": "C0CVBCZTPJT"}, {"id": 2, "key": "dropin_min_stay_min", "value": "30"}]}))
    check(sett2 == NONE, "unchanged settings are not rewritten", json.dumps(sett2))
    r, _ = run(code_of(w, "Plan Rules"), base_nodes(**{"Get Calendar Rules": [{"error": "not found"}]}))
    check(r == NONE, "an unreadable table is left alone")
    r, _ = run(code_of(w, "Plan Rules"), base_nodes(**{"Read Rules Tab": [{}]}))
    check(r == NONE, "an empty tab writes nothing")
    r, _ = run(code_of(w, "Plan Rules"), base_nodes(**{"Get Calendar Rules": [{}]}))
    check(r == NONE, "an empty rules table writes nothing (seed first)")
    # Away tab: copies into an empty table, every value as text; blank rows (only an
    # unticked active box) are skipped; an empty tab is fine (2026-12-29).
    trip = {"row_number": 2, "name": "Trip A", "start_date": "6/7/2027", "end_date": "2027-06-13", "kind": "working",
            "timezone": "Europe/Paris", "work_start": "9:00 AM", "work_end": "5:00 PM", "hours_in": "local", "active": True, "notes": ""}
    blank = {"row_number": 9, "name": "", "start_date": "", "end_date": "", "kind": "", "timezone": "", "work_start": "",
             "work_end": "", "hours_in": "", "active": False, "notes": ""}
    blank2 = dict(blank, row_number=10, active="FALSE")
    aw, _ = run(code_of(w, "Plan Away"), base_nodes(**{"Read Away Tab": [trip, blank, blank2], "Get Away": []}))
    check(len(aw) == 1 and aw[0]["name"] == "Trip A" and aw[0]["start_date"] == "2027-06-07" and aw[0]["work_start"] == "09:00"
          and all(isinstance(v, str) for v in aw[0].values()),
          "an Away row copies into an empty table, dates and start time normalized, all text; blank rows skipped", json.dumps(aw))
    aw2, _ = run(code_of(w, "Plan Away"), base_nodes(**{"Read Away Tab": [trip, blank], "Get Away": [dict(aw[0], id=1)] if aw else []}))
    check(aw2 == NONE, "an unchanged Away row is not rewritten", json.dumps(aw2))
    aw3, _ = run(code_of(w, "Plan Away"), base_nodes(**{"Read Away Tab": [blank, blank2], "Get Away": []}))
    check(aw3 == NONE, "an Away tab with only blank rows writes nothing", json.dumps(aw3))


def test_report():
    w = wf()
    js = code_of(w, "Mirror Report")
    out, st = run(js, base_nodes())
    text = out[0]["text"] if out else ""
    check("STEERCO (buffer_after_min 60 → 45)" in text and "BD (new)" in text, "report lists each change", text)
    for frag in ("row 4 has no rule_id", "COFFEE has buffer_before_min", "LUNCH is on the tab twice", "OLD is in n8n but not on the tab", "<@U09M2QMJACF>"):
        check(frag in text, "report names: " + frag, text)
    blank = {"row_number": 9, "name": "", "start_date": "", "kind": "", "active": False}
    o, _ = run(js, base_nodes(**{"Read Away Tab": [blank, dict(blank, row_number=10)], "Get Away": []}), static={})
    check(o and "Away" not in o[0]["text"] and "no name" not in o[0]["text"].lower(), "blank Away rows are never reported", json.dumps(o)[:300])
    o, _ = run(js, base_nodes(**{"Read Away Tab": [{"error": "tab missing"}], "Get Away": []}), static={})
    check(o and "Away tab is empty or could not be read" in o[0]["text"], "an unreadable Away tab is reported", json.dumps(o)[:300])
    # Quiet run: nothing changed. Alex's layout (2026-12-29) posts a no-change line on
    # every run; a problem already reported shows only as "Still open".
    quiet = base_nodes(**{"Get Calendar Rules": TABLE_RULES[:1] + [{"id": 4, "rule_id": "BD", "buffer_before_min": 0, "buffer_after_min": 15, "active": True, "earliest_start": "", "title_keywords": "bd"}] + TABLE_RULES[1:]})
    quiet["Read Rules Tab"] = [dict(r) for r in base_nodes()["Read Rules Tab"]]
    quiet["Read Rules Tab"][0]["buffer_after_min"] = "60"
    quiet["Get Calendar Settings"] = [{"id": 1, "key": "slack_channel", "value": "C0CVBCZTPJT"}, {"id": 2, "key": "dropin_min_stay_min", "value": "30"}]
    out1, st1 = run(js, quiet, static={})
    out2, _ = run(js, quiet, static=st1)
    check(out1 and "please fix" in out1[0]["text"] and out2 and "please fix" not in out2[0]["text"] and "Still open" in out2[0]["text"],
          "a repeated problem is listed once, then shown as still open", json.dumps([out1, out2])[:400])
    clean = dict(quiet, **{"Read Rules Tab": [r for r in quiet["Read Rules Tab"] if r["rule_id"] in ("STEERCO", "LUNCH")][:2]
                           + [{"row_number": 6, "rule_id": "BD", "buffer_before_min": "0", "buffer_after_min": "15", "active": "yes", "earliest_start": "", "title_keywords": "bd"},
                              {"row_number": 9, "rule_id": "OLD", "buffer_before_min": 0, "buffer_after_min": 0, "active": False, "earliest_start": "", "title_keywords": "old"}]})
    out3, _ = run(js, clean, static={})
    check(out3 and out3[0]["text"].startswith(":white_check_mark: Calendar sheet checked: no changes.") and "please fix" not in out3[0]["text"],
          "a scheduled run with nothing to report posts the one-line no-change check", json.dumps(out3)[:300])
    out4, _ = run(js, dict(clean, **{"Sync Now Form": [{}]}), static={})
    check(out4 and "no changes (Sync now)" in out4[0]["text"], "Sync now always answers, even when nothing changed", json.dumps(out4)[:300])


def test_seed():
    w = wf()
    js = code_of(w, "Build Seed")
    nodes = {"Get Calendar Rules (Seed)": TABLE_RULES, "Get Conferences (Seed)": TABLE_CONF, "Get Away (Seed)": [],
             "Read Rules Tab (Seed)": [{"error": "empty"}], "Read Conferences Tab (Seed)": [{}], "Read Away Tab (Seed)": [{}]}
    out, _ = run(js, nodes)
    o = out[0]
    ranges = [d["range"] for d in o.get("data", [])]
    rules = next((d["values"] for d in o.get("data", []) if d["range"].startswith("'Calendar Rules'")), [])
    check(o["refuse"] is False and rules and rules[0][0] == "rule_id" and len(rules) == 4 and "id" not in rules[0],
          "seed copies every table row under a header, without n8n's id", json.dumps(o)[:300])
    conf = next((d["values"] for d in o.get("data", []) if d["range"].startswith("'Conferences'")), [])
    check(conf and conf[1][conf[0].index("start_date")] == "2027-01-05", "seed writes dates as YYYY-MM-DD")
    check(not any(r.startswith("'Settings'") for r in ranges), "seed never writes the Settings tab", str(ranges))
    out, _ = run(js, dict(nodes, **{"Read Rules Tab (Seed)": [{"rule_id": "X"}], "Read Conferences Tab (Seed)": [{"name": "Y"}]}))
    check(out[0]["refuse"] is True or not any(d["range"].startswith(("'Calendar Rules'", "'Conferences'")) for d in out[0].get("data", [])),
          "seed leaves a tab that already has rows alone", json.dumps(out[0])[:300])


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


def test_structure():
    w = wf()
    C = w["connections"]
    by = {n["name"]: n for n in w["nodes"]}
    tmp = tempfile.mkdtemp()
    try:
        built_path = os.path.join(tmp, "c8.json")
        r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "build-calendar-mirror.py"), built_path],
                           capture_output=True, text=True)
        with open(built_path, encoding="utf-8") as fh:
            built = json.load(fh)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    check(w["settings"].get("errorWorkflow") == "R13PnWNc00iTwmk7" and w["settings"].get("timezone") == "America/New_York",
          "committed C8 reports errors to S8 and runs on Eastern time")
    check(by["Every Day 6 AM"]["parameters"]["rule"]["interval"][0]["expression"] == "0 6 * * *", "runs once a day at 6 AM")
    check((by["Sync Now Form"]["parameters"].get("options") or {}).get("path") == "67fef0ab-a213-4aea-8221-53e1243596e9",
          "the Sync now form's address is pinned by Form Path (an import can change its webhookId)")
    for wf_file in sorted(os.listdir(os.path.join(REPO, "n8n-workflows"))):
        if not re.match(r"c\d+-.*\.json$", wf_file):
            continue
        with open(os.path.join(REPO, "n8n-workflows", wf_file), encoding="utf-8") as fh:
            nodes = json.load(fh)["nodes"]
        for n in nodes:
            if n["type"] in ("n8n-nodes-base.formTrigger", "n8n-nodes-base.webhook"):
                p = n["parameters"]
                path = p.get("path") or (p.get("options") or {}).get("path")
                check(bool(path) and path != n.get("webhookId"), wf_file + ": " + n["name"]
                      + " keeps its address on import (path set, and not equal to webhookId)", str(path))
    lanes = [("Settings", "Read Settings Tab", "Get Calendar Settings", "Upsert Calendar Settings", "key"),
             ("Rules", "Read Rules Tab", "Get Calendar Rules", "Upsert Calendar Rules", "rule_id"),
             ("Conferences", "Read Conferences Tab", "Get Conferences", "Upsert Conferences", "name"),
             ("Away", "Read Away Tab", "Get Away", "Upsert Away", "name")]
    nxt = lambda a, o=0: [x["node"] for x in C[a]["main"][o]]
    for t in ("Every Day 6 AM", "Sync Now Form"):
        check(sorted(nxt(t)) == sorted(l[1] for l in lanes), t + " starts all four lanes", str(nxt(t)))
    merge_in = {}
    for label, tab, table, up, key in lanes:
        ifn = "Any %s Changes?" % label
        ok = (nxt(tab) == [table] and nxt(table) == ["Plan " + label] and nxt("Plan " + label) == [ifn]
              and nxt(ifn, 0) == [up] and nxt(ifn, 1) == [label + " Done"] and nxt(up) == [label + " Done"])
        check(ok, label + " lane: tab, table, plan, changes?, upsert, done")
        p = by[up]["parameters"]
        check(p["operation"] == "upsert" and p["filters"]["conditions"][0]["keyName"] == key, up + " matches on " + key)
        check(by[up].get("alwaysOutputData") is True and by[label + " Done"].get("alwaysOutputData") is True,
              label + " lane always reaches All Tabs Done")
        d = C[label + " Done"]["main"][0][0]
        merge_in[label] = (d["node"], d["index"])
    check(sorted(merge_in.values()) == [("All Tabs Done", i) for i in range(4)] and by["All Tabs Done"]["parameters"].get("numberInputs") == 4,
          "the four lanes join All Tabs Done on inputs 0-3", str(merge_in))
    check(nxt("All Tabs Done") == ["Mirror Report"] and nxt("Mirror Report") == ["Post to #calendar"]
          and by["Mirror Report"].get("executeOnce") is True, "one report after every lane, posted once")
    check(not any(n["parameters"].get("operation") == "deleteRows" for n in w["nodes"]), "C8 never deletes a row")
    check("Read Settings Tab (Seed)" not in by and "Get Calendar Settings (Seed)" not in by, "the seed never reads or writes Settings")
    for n in w["nodes"]:
        if n["type"] == "n8n-nodes-base.code":
            p = subprocess.run(["node", "-e", "new Function(require('fs').readFileSync(0,'utf8'))"], input=n["parameters"]["jsCode"], capture_output=True, text=True)
            check(p.returncode == 0, n["name"] + " parses", p.stderr[-200:])
    check(r.returncode == 0 and canon(built) == canon(w),
          "committed C8 matches a refresh from c8-mirror-lib.js (ignoring what S1's backup adds)", r.stderr[-300:])


def test_missing_away_row():
    """2026-12-30: an active Away row deleted or renamed on the tab keeps running in n8n, so C8 says so."""
    w = wf()
    row = lambda n, a, e, act: {"id": 1, "name": n, "start_date": a, "end_date": e, "kind": "off", "timezone": "", "work_start": "",
                                "work_end": "", "hours_in": "", "active": act, "notes": ""}
    keep = row("Kept", "2099-01-01", "2099-01-05", "true")
    table = [keep, row("Deleted trip", "2099-02-01", "2099-02-05", "true"), row("Switched off", "2099-03-01", "2099-03-02", "false"),
             row("Long over", "2020-01-01", "2020-01-05", "true")]
    code = code_of(w, "Mirror Report").split("// ===== end c8-mirror-lib =====")[0] + "\nreturn [{ json: AWAY_PLAN() }];"
    for label, tab in (("one row gone", [dict(keep, row_number=2)]), ("every row gone", [])):
        out, _ = run(code, base_nodes(**{"Read Away Tab": tab, "Get Away": table}))
        said = " ".join(out[0]["problems"])
        check("Deleted trip" in said and "no longer on the tab" in said and "Switched off" not in said and "Long over" not in said,
              "a missing active Away row is reported, others are not (%s)" % label, said)
    out, _ = run(code, base_nodes(**{"Read Away Tab": [{"error": "quota"}], "Get Away": table}))
    check(not out[0]["problems"] and "could not be read" in out[0]["skipped"], "an unreadable tab is not mistaken for deleted rows", json.dumps(out))


def main():
    for t in (test_plans, test_missing_away_row, test_report, test_seed, test_structure):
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
