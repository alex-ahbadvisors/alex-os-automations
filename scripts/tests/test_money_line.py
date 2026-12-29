#!/usr/bin/env python3
"""Tests for [F3] Money Line and the Monday money line in [8] Daily Brief.
Synthetic tasks only (Client A, Vendor B, made-up amounts); no network.

Run: python3 scripts/tests/test_money_line.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WF = os.path.join(REPO, "n8n-workflows", "f3-money-line.json")
D1 = os.path.join(REPO, "n8n-workflows", "d1-daily-brief.json")
FAILS, PASSES = [], [0]

RUNNER = r"""
const fs = require('fs');
const spec = JSON.parse(fs.readFileSync(0, 'utf8'));
const nodes = spec.nodes || {};
const RealDate = Date;
if (spec.now) {
  const fixed = spec.now;
  global.Date = class extends RealDate { constructor(...a) { a.length ? super(...a) : super(fixed); } static now() { return fixed; } };
}
const ref = name => {
  if (!(name in nodes)) throw new Error("Node '" + name + "' hasn't been executed");
  const arr = nodes[name];
  return { isExecuted: true, first: () => ({ json: arr[0] }), all: () => arr.map(j => ({ json: j })) };
};
const fn = new Function('$', spec.code);
process.stdout.write(JSON.stringify({ out: fn(ref) }));
"""

AR_AMOUNT = "70137b89-8b56-46d1-a356-75db21fb8d1b"
AR_DUE = "2471a30f-cba5-4db7-b223-d9e36889ee91"
AR_STATUS = "e510392e-ddba-4b16-ac65-3a7fb4b76f26"
OPTS = [{"id": "87155fc1-51a0-4edf-8177-eec0e2e64d0b", "name": "Pending", "orderindex": 0},
        {"id": "78d07afc-7d0a-4088-bbf2-c7bc7bc66f93", "name": "Invoice Sent", "orderindex": 1},
        {"id": "b16d9b0e-7381-4934-b70c-795aafbe65d9", "name": "Payment Received", "orderindex": 2},
        {"id": "6ecdc899-c406-49ec-a01b-929ce495e470", "name": "Write-off", "orderindex": 3}]
DAY = 86400000
# Monday 2027-01-11, 07:45 ET = 12:45 UTC.
MON = 1799671500000


def check(cond, name, detail=""):
    if cond:
        PASSES[0] += 1
    else:
        FAILS.append(name + ((": " + str(detail)[:400]) if detail else ""))


def run(code, nodes, now=None):
    p = subprocess.run(["node", "-e", RUNNER], input=json.dumps({"code": code, "nodes": nodes, "now": now}),
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-1500:])
    return json.loads(p.stdout)["out"]


def code_of(wf, name):
    return next(n for n in wf["nodes"] if n["name"] == name)["parameters"]["jsCode"]


def iso(ms):
    import datetime
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")


def ar(tid, issued_days_ago, amount=1000, due_in=None, status=1, closed=False, name=None, status_as="index"):
    issued = iso(MON - issued_days_ago * DAY)
    cf = []
    if amount is not None:
        cf.append({"id": AR_AMOUNT, "type": "currency", "value": str(amount)})
    if due_in is not None:
        cf.append({"id": AR_DUE, "type": "date", "value": str(MON + due_in * DAY)})
    st = {"id": AR_STATUS, "type": "drop_down", "type_config": {"options": OPTS}}
    st["value"] = status if status_as == "index" else OPTS[status]["id"]
    cf.append(st)
    return {"id": tid, "name": name or ("[%s] - 1%03d - Client A" % (issued, abs(hash(tid)) % 1000)),
            "status": {"status": "inactive" if closed else "active", "type": "closed" if closed else "open"},
            "date_created": str(MON - issued_days_ago * DAY), "custom_fields": cf}


def ap(tid, amount=500, cur="USD", due_in=3, closed=False, name=None):
    return {"id": tid, "name": name or ("[2027-01-01] Vendor B \u2013 %s  %s" % (amount, cur)),
            "status": {"status": "Closed" if closed else "update required", "type": "closed" if closed else "custom"},
            "due_date": str(MON + due_in * DAY) if due_in is not None else None, "custom_fields": []}


def money(code, ar_pages, ap_pages, now=MON):
    return run(code, {"Get AR Tasks": ar_pages, "Get AP Tasks": ap_pages}, now)[0]["json"]


def test_f3():
    wf = json.load(open(WF))
    code = code_of(wf, "Money Line")
    # Empty lists.
    j = money(code, [{"tasks": [], "last_page": True}], [{"tasks": [], "last_page": True}])
    check(j["line"] == "Money: AR nothing open; AP nothing waiting.", "empty lists say so", j["line"])
    # Unreadable lists.
    j = money(code, [{"error": {"message": "401"}}], [{"tasks": [ap("p1")]}])
    check(j["line"].startswith("Money: AR unavailable (list unreadable); AP $500 waiting (1)"), "an unreadable AR list is named", j["line"])
    j = money(code, [{"error": "x"}], [{"error": "y"}])
    check(j["line"] == "Money: unavailable (AR and AP lists unreadable).", "both lists unreadable", j["line"])
    j = money(code, [], [])
    check("unavailable" in j["line"], "no pages at all counts as unreadable", j["line"])
    # Bucket edges: ages 30/31/60/61/90/91 days.
    tasks = [ar("a30", 30), ar("a31", 31), ar("a60", 60), ar("a61", 61), ar("a90", 90), ar("a91", 91)]
    j = money(code, [{"tasks": tasks}], [{"tasks": []}])
    d = j["details"][0]
    check("0\u201330 $1,000 (1)" in d and "31\u201360 $2,000 (2)" in d and "61\u201390 $2,000 (2)" in d and "90+ $1,000 (1)" in d,
          "age buckets: 30 is 0-30, 31 and 60 are 31-60, 61 and 90 are 61-90, 91 is 90+", d)
    check("over 60 days (3)" in j["line"] and "$3,000 over 60 days" in j["line"] and "oldest 91 days" in d,
          "over 60 days counts 61, 90 and 91; oldest age shown", j["line"] + " | " + d)
    check("AR $6,000 open (6)" in j["line"], "AR total and count", j["line"])
    # Paging: 150 tasks over two pages, one repeated across pages.
    p1 = [ar("t%d" % i, 5, amount=100) for i in range(100)]
    p2 = [ar("t%d" % i, 5, amount=100) for i in range(99, 150)]
    j = money(code, [{"tasks": p1, "last_page": False}, {"tasks": p2, "last_page": True}], [{"tasks": []}])
    check("AR $15,000 open (150)" in j["line"], "pages are joined and a repeated task counts once", j["line"])
    # Missing amount, missing dates, closed and settled tasks.
    tasks = [ar("m1", 10, amount=None), ar("m2", 10, name="EXPENSIFY - trip (no date)"),
             ar("c1", 10, closed=True), ar("s1", 10, status=2), ar("s2", 10, status=3, status_as="id"), ar("ok", 10, amount=250)]
    tasks[1]["date_created"] = None
    j = money(code, [{"tasks": tasks}], [{"tasks": []}])
    check("AR $1,250 open (3)" in j["line"], "closed, paid and written-off AR are left out; a task with no amount still counts", j["line"])
    check("1 without an amount" in j["details"][0], "AR without an amount is noted", j["details"][0])
    # Past due vs due this week.
    tasks = [ar("pd", 40, amount=700, due_in=-5), ar("dw", 5, amount=300, due_in=2), ar("later", 5, amount=50, due_in=20),
             ar("edge", 5, amount=10, due_in=6), ar("edge7", 5, amount=1, due_in=7)]
    j = money(code, [{"tasks": tasks}], [{"tasks": []}])
    check("$700 past due (1)" in j["line"] and "$310 due this week (2)" in j["line"],
          "AR past due and due this week (today+6 in, today+7 out)", j["line"])
    # AP: only invoice tasks, currency, due in 7 days, past due, closed.
    aps = [ap("p1", 1200, due_in=2), ap("p2", "3,400.50", due_in=10), ap("p3", 99, cur="EUR", due_in=1),
           ap("p4", 50, due_in=-3), ap("p5", 75, closed=True), ap("todo", name="Pay the plumber"),
           {"id": "p6", "name": "Utility bill", "status": {"type": "open"}, "due_date": None,
            "custom_fields": [{"id": "cab63c89-4cdd-4f13-88f2-af9afceb079e", "type": "currency", "value": "20"}]}]
    j = money(code, [{"tasks": []}], [{"tasks": aps}])
    check("AP $4,671 waiting (5)" in j["line"], "AP total in USD, to-dos and closed left out, Expense field counts", j["line"])
    check("$1,250 due in 7 days (3)" in j["line"], "AP due in 7 days counts the EUR one but not in the total", j["line"])
    check(j["details"] and "1 past due" in j["details"][0] and "1 in EUR (not in the total)" in j["details"][0],
          "AP notes past due and other currencies", j.get("details"))
    # Formatting.
    j = money(code, [{"tasks": [ar("big", 3, amount=1234567.89)]}], [{"tasks": []}])
    check("AR $1,234,568 open (1)" in j["line"], "money is rounded to whole dollars with commas", j["line"])
    # Monday in ET while UTC is already Tuesday: the day key is ET.
    late_mon = 1799719200000   # 2027-01-12 02:00 UTC = Mon 1/11 21:00 ET
    j = money(code, [{"tasks": []}], [{"tasks": []}], now=late_mon)
    check(j["asOf"] == "2027-01-11", "Monday evening ET (already Tuesday in UTC): the line's date is the ET day", j["asOf"])
    # Structure.
    by = {n["name"]: n for n in wf["nodes"]}
    check(wf["settings"].get("errorWorkflow") == "R13PnWNc00iTwmk7" and wf["settings"].get("timezone") == "America/New_York"
          and wf["settings"].get("callerPolicy") == "workflowsFromSameOwner" and wf["active"] is False,
          "F3 settings: S8, Eastern, same-owner callers, inactive in the file")
    for name, lst in (("Get AR Tasks", "901112285837"), ("Get AP Tasks", "901107582230")):
        p = by[name]["parameters"]
        q = {x["name"]: x["value"] for x in p["queryParameters"]["parameters"]}
        check(lst in p["url"] and q.get("include_closed") == "false" and p["options"]["pagination"]["pagination"]["maxRequests"] >= 10
              and by[name].get("onError") == "continueRegularOutput" and by[name].get("alwaysOutputData") is True,
              name + ": the right list, open tasks only, paged, a failure never stops the brief")
    check(not any(n["type"].endswith(("clickUp", "slack", "gmail")) or
                  (n["type"].endswith("httpRequest") and n["parameters"].get("method", "GET") != "GET") for n in wf["nodes"]),
          "F3 never writes anything")
    tmp = tempfile.mkdtemp()
    try:
        out = os.path.join(tmp, "f3.json")
        subprocess.run([sys.executable, os.path.join(REPO, "scripts", "build-money-line.py"), out], check=True, capture_output=True)
        check(json.load(open(out)) == wf, "committed F3 matches a fresh build")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_d1():
    d1 = json.load(open(D1))
    by = {n["name"]: n for n in d1["nodes"]}
    C = d1["connections"]
    ml = by.get("Money Line", {})
    check(ml.get("type") == "n8n-nodes-base.executeWorkflow" and "Money_Line_F3_Workflow_Id" in json.dumps(ml.get("parameters"))
          and ml.get("onError") == "continueRegularOutput" and ml.get("alwaysOutputData") is True,
          "D1 calls F3 by variable, and a failed call never stops the brief")
    check(C["Calendar Rule Line"]["main"][0][0]["node"] == "Money Line" and C["Money Line"]["main"][0][0]["node"] == "Wait for All Data"
          and C["Money Line"]["main"][0][0]["index"] == 0, "D1: Calendar Rule Line -> Money Line -> Wait for All Data (input 0)")
    asm = by["Deterministic Assembly"]["parameters"]["jsCode"]
    mark = "// --- Money line (from [F3], Mondays) ---"
    check(asm.count(mark) == 1, "D1 has the money snippet once")
    s = asm.index(mark)
    e = asm.index("md += '\\n';\n\n// --- My Action Items ---", s)
    snippet = "var md = '';\n" + asm[s:e] + "\nreturn [{ json: { md } }];"
    line = {"line": "Money: AR $1,000 open (1); AP nothing waiting.", "details": ["AR by age: x.", "AP: y.", "extra"]}
    out = run(snippet, {"Money Line": [line]}, MON)[0]["json"]["md"]
    check(out == "- Money: AR $1,000 open (1); AP nothing waiting.\n  - AR by age: x.\n  - AP: y.\n",
          "Monday: the line and at most two sub-lines", out)
    tue = MON + DAY
    check(run(snippet, {"Money Line": [line]}, tue)[0]["json"]["md"] == "", "not Monday: no money line")
    out = run(snippet, {}, MON)[0]["json"]["md"]
    check(out == "- Money: unavailable ([F3] did not answer).\n", "Monday with no answer from F3: an honest line", out)
    sun_et = 1799629200000   # 2027-01-11 01:00 UTC = Sun 1/10 20:00 ET
    check(run(snippet, {"Money Line": [line]}, sun_et)[0]["json"]["md"] == "", "Sunday evening ET (already Monday in UTC): no line")
    check(run(snippet, {"Money Line": [line]}, 1799719200000)[0]["json"]["md"] != "", "Monday evening ET (already Tuesday in UTC): still Monday")


def main():
    if shutil.which("node") is None:
        print("SKIP: node not installed")
        return 0
    for t in (test_f3, test_d1):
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
