#!/usr/bin/env python3
"""Tests for [C8] Calendar Sheet Mirror. Synthetic rows only; no network.

Run: python3 scripts/tests/test_calendar_mirror.py
"""
import json
import os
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
    check(conf == [], "a date typed as 1/5/2027 matches 2027-01-05 (no rewrite)", json.dumps(conf))
    sett, _ = run(code_of(w, "Plan Settings"), base_nodes())
    check(sorted(s["key"] for s in sett) == ["dropin_min_stay_min", "slack_channel"] and all(set(s) == {"key", "value"} for s in sett)
          and next(s for s in sett if s["key"] == "dropin_min_stay_min")["value"] == "30",
          "settings fill an empty Calendar Settings table, key and value only, as text", json.dumps(sett))
    sett2, _ = run(code_of(w, "Plan Settings"), base_nodes(**{"Get Calendar Settings": [{"id": 1, "key": "slack_channel", "value": "C0CVBCZTPJT"}, {"id": 2, "key": "dropin_min_stay_min", "value": "30"}]}))
    check(sett2 == [], "unchanged settings are not rewritten", json.dumps(sett2))
    # Never writes when a table can't be read or a tab is empty.
    r, _ = run(code_of(w, "Plan Rules"), base_nodes(**{"Get Calendar Rules": [{"error": "not found"}]}))
    check(r == [], "an unreadable table is left alone")
    r, _ = run(code_of(w, "Plan Rules"), base_nodes(**{"Read Rules Tab": [{}]}))
    check(r == [], "an empty tab writes nothing")
    r, _ = run(code_of(w, "Plan Rules"), base_nodes(**{"Get Calendar Rules": [{}]}))
    check(r == [], "an empty rules table writes nothing (seed first)")
    # Away tab (2026-12-29): copies into an empty table, every value as text; an empty tab is fine.
    trip = {"row_number": 2, "name": "Trip A", "start_date": "6/7/2027", "end_date": "2027-06-13", "kind": "working",
            "timezone": "Europe/Paris", "work_start": "9:00 AM", "work_end": "5:00 PM", "hours_in": "local", "active": True, "notes": ""}
    aw, _ = run(code_of(w, "Plan Away"), base_nodes(**{"Read Away Tab": [trip], "Get Away": []}))
    check(len(aw) == 1 and aw[0]["name"] == "Trip A" and aw[0]["start_date"] == "2027-06-07" and aw[0]["work_start"] == "09:00"
          and aw[0]["kind"] == "working" and all(isinstance(v, str) for k, v in aw[0].items()),
          "an Away row copies into an empty table, dates and start time normalized, all text", json.dumps(aw))
    same = dict((k, v) for k, v in aw[0].items()) if aw else {}
    aw2, _ = run(code_of(w, "Plan Away"), base_nodes(**{"Read Away Tab": [trip], "Get Away": [dict(same, id=1)]}))
    check(aw2 == [], "an unchanged Away row is not rewritten", json.dumps(aw2))
    rep, _ = run(code_of(w, "Mirror Report"), base_nodes(**{"Read Away Tab": [], "Get Away": []}))
    check(not any("Away" in o["text"] for o in rep), "an empty Away tab is not a problem", json.dumps(rep)[:300])
    rep2, _ = run(code_of(w, "Mirror Report"), base_nodes(**{"Read Away Tab": [{"error": "tab missing"}], "Get Away": []}))
    check(any("Away tab is empty or could not be read" in o["text"] for o in rep2), "an unreadable Away tab is reported", json.dumps(rep2)[:300])


def test_report():
    w = wf()
    js = code_of(w, "Mirror Report")
    out, st = run(js, base_nodes())
    text = out[0]["text"] if out else ""
    check("STEERCO (buffer_after_min 60 → 45)" in text and "BD (new)" in text, "report lists each change", text)
    for frag in ("row 4 has no rule_id", "COFFEE has buffer_before_min", "LUNCH is on the tab twice", "OLD is in n8n but not on the tab", "<@U09M2QMJACF>"):
        check(frag in text, "report names: " + frag, text)
    # Same problems next day, nothing changed: silent.
    quiet = base_nodes(**{"Get Calendar Rules": TABLE_RULES[:1] + [{"id": 4, "rule_id": "BD", "buffer_before_min": 0, "buffer_after_min": 15, "active": True, "earliest_start": "", "title_keywords": "bd"}] + TABLE_RULES[1:]})
    quiet["Read Rules Tab"] = [dict(r) for r in base_nodes()["Read Rules Tab"]]
    quiet["Read Rules Tab"][0]["buffer_after_min"] = "60"
    quiet["Get Calendar Settings"] = [{"id": 1, "key": "slack_channel", "value": "C0CVBCZTPJT"}, {"id": 2, "key": "dropin_min_stay_min", "value": "30"}]
    out1, st1 = run(js, quiet)
    out2, _ = run(js, quiet, static=st1)
    check(out1 and out2 == [], "a repeated problem is posted once, not every day", json.dumps([out1, out2])[:300])
    quiet2 = dict(quiet, **{"Read Rules Tab": [r for r in quiet["Read Rules Tab"] if r["rule_id"] in ("STEERCO", "LUNCH", "BD")][:3]})
    quiet2["Read Rules Tab"] = quiet2["Read Rules Tab"] + [{"row_number": 9, "rule_id": "OLD", "buffer_before_min": 0, "buffer_after_min": 0, "active": False, "earliest_start": "", "title_keywords": "old"}]
    out3, _ = run(js, quiet2, static={})
    check(out3 == [], "a scheduled run with nothing to report posts nothing", json.dumps(out3)[:300])
    out4, _ = run(js, dict(quiet2, **{"Sync Now Form": [{}]}), static={})
    check(out4 and "Nothing changed" in out4[0]["text"] and "(Sync now)" in out4[0]["text"],
          "Sync now always answers, even when nothing changed", json.dumps(out4)[:300])


def test_seed():
    w = wf()
    js = code_of(w, "Build Seed")
    nodes = {"Get Calendar Rules (Seed)": TABLE_RULES, "Get Conferences (Seed)": TABLE_CONF,
             "Read Rules Tab (Seed)": [{"error": "empty"}], "Read Conferences Tab (Seed)": [{}]}
    out, _ = run(js, nodes)
    o = out[0]
    check(o["refuse"] is False and o["rules"][0][0] == "rule_id" and len(o["rules"]) == 4 and "id" not in o["rules"][0],
          "seed copies every table row under a header, without n8n's id", json.dumps(o)[:300])
    check(o["conferences"][1][o["conferences"][0].index("start_date")] == "2027-01-05", "seed writes dates as YYYY-MM-DD")
    out, _ = run(js, dict(nodes, **{"Read Rules Tab (Seed)": [{"rule_id": "X"}]}))
    check(out[0]["refuse"] is True, "seed refuses when a tab already has rows")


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
    check(built["active"] is False and built["settings"].get("errorWorkflow") == "R13PnWNc00iTwmk7"
          and built["settings"].get("timezone") == "America/New_York",
          "C8 builds inactive, with S8 and Eastern time")
    check(w["settings"].get("errorWorkflow") == "R13PnWNc00iTwmk7", "committed C8 reports errors to S8")
    check(by["Every Day 6 AM"]["parameters"]["rule"]["interval"][0]["expression"] == "0 6 * * *", "runs once a day at 6 AM")
    for t in ("Every Day 6 AM", "Sync Now Form"):
        check(C[t]["main"][0][0]["node"] == "Get Calendar Settings", t + " starts the mirror")
    fan = sorted(x["node"] for x in C["Get Away"]["main"][0])
    check(fan == ["Mirror Report", "Plan Away", "Plan Conferences", "Plan Rules", "Plan Settings"], "one branch per table plus the report", str(fan))
    for built_or_committed, ww in (("committed", w), ("fresh", built)):
        pos = {n["name"]: n["position"] for n in ww["nodes"]}
        lanes = [k for k in pos if k.startswith(("Plan ", "Upsert "))]
        check(all(pos["Mirror Report"][1] > pos[k][1] for k in lanes),
              built_or_committed + " C8: the report sits below every lane, so it runs after every upsert (n8n v1 runs a fan top to bottom)",
              str({k: pos[k] for k in lanes + ["Mirror Report"]}))
    for up, key in (("Upsert Calendar Settings", "key"), ("Upsert Calendar Rules", "rule_id"), ("Upsert Conferences", "name")):
        p = by[up]["parameters"]
        check(p["operation"] == "upsert" and p["filters"]["conditions"][0]["keyName"] == key, up + " matches on " + key)
    check(not any(n["parameters"].get("operation") == "deleteRows" for n in w["nodes"]), "C8 never deletes a row")
    for n in w["nodes"]:
        if n["type"] == "n8n-nodes-base.code":
            p = subprocess.run(["node", "-e", "new Function(require('fs').readFileSync(0,'utf8'))"], input=n["parameters"]["jsCode"], capture_output=True, text=True)
            check(p.returncode == 0, n["name"] + " parses", p.stderr[-200:])
    check(r.returncode == 0 and canon(built) == canon(w),
          "committed C8 matches a fresh build (ignoring what S1's backup adds)")


def main():
    for t in (test_plans, test_report, test_seed, test_structure):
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
