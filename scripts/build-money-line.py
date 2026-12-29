#!/usr/bin/env python3
"""build-money-line.py: build [F3] Money Line (2026-12-29).

Writes n8n-workflows/f3-money-line.json. [8] Daily Brief calls it (node "Money Line",
patched by scripts/build-calendar-workflows.py) and prints its line on Mondays:
open AR from the Accounts Receivable list ([F2]) by age, and AP waiting from the AP
Accounts Payable list ([F1]) with what falls due in the next 7 days. Read-only:
two paged ClickUp reads and one Code node; no AI, no writes.

Optional argument: write to another path (the tests build into a temp folder).
"""
import json
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
OUT = os.path.join(REPO, "n8n-workflows", "f3-money-line.json")
CODE = os.path.join(REPO, "n8n", "code-nodes", "f3-money-line.js")
CLICKUP_CRED = {"clickUpOAuth2Api": {"id": "WiEsUqUCPM9Xds21", "name": "ClickUp Alex Oauth"}}
AR_LIST = "901112285837"   # Accounts Receivable ([F2])
AP_LIST = "901107582230"   # AP Accounts Payable ([F1])
S8 = "R13PnWNc00iTwmk7"


def nid(seed):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "aos-f3-money/" + seed))


def node(name, ntype, version, pos, params, **extra):
    n = {"parameters": params, "id": nid(name), "name": name, "type": ntype, "typeVersion": version, "position": pos}
    n.update(extra)
    return n


def tasks_read(name, pos, list_id):
    """Every open task on a list, 100 per page, up to 20 pages. A failed read hands
    on an error item, and the Code node names that list as unreadable."""
    return node(name, "n8n-nodes-base.httpRequest", 4.2, pos, {
        "url": "https://api.clickup.com/api/v2/list/%s/task" % list_id,
        "authentication": "predefinedCredentialType",
        "nodeCredentialType": "clickUpOAuth2Api",
        "sendQuery": True,
        "queryParameters": {"parameters": [
            {"name": "include_closed", "value": "false"},
            {"name": "subtasks", "value": "false"},
            {"name": "archived", "value": "false"},
        ]},
        "options": {"pagination": {"pagination": {
            "parameters": {"parameters": [{"name": "page", "value": "={{ $pageCount }}"}]},
            "paginationCompleteWhen": "other",
            "completeExpression": "={{ $response.body.last_page === true || (($response.body.tasks || []).length < 100) }}",
            "limitPagesFetched": True,
            "maxRequests": 20,
            "requestInterval": 250,
        }}},
    }, credentials=CLICKUP_CRED, executeOnce=True, alwaysOutputData=True, onError="continueRegularOutput",
        retryOnFail=True, maxTries=3, waitBetweenTries=2000)


def build():
    with open(CODE, encoding="utf-8") as fh:
        js = fh.read()
    N, C = [], {}
    N.append(node("About F3", "n8n-nodes-base.stickyNote", 1, [-360, -220], {
        "content": "## [F3] Money Line\nCalled by [8] Daily Brief (node **Money Line**); the brief prints it on Mondays.\n\n"
                   "Reads the open tasks on **Accounts Receivable** (filed by [F2]) and **AP Accounts Payable** "
                   "(filed by [F1]) and returns one line: AR open by age (0–30, 31–60, 61–90, 90+), past due and due "
                   "this week; AP waiting and due in 7 days. AR paid or written off (Invoice Status) is left out. "
                   "AP to-dos that are not invoices are left out. Read-only, no AI.\n\n"
                   "Logic: `n8n/code-nodes/f3-money-line.js` and `scripts/build-money-line.py` in alex-os-automations.",
        "height": 300, "width": 520}))
    N.append(node("Money Line Request", "n8n-nodes-base.executeWorkflowTrigger", 1.1, [0, 0], {"inputSource": "passthrough"}))
    N.append(tasks_read("Get AR Tasks", [240, 0], AR_LIST))
    N.append(tasks_read("Get AP Tasks", [480, 0], AP_LIST))
    N.append(node("Money Line", "n8n-nodes-base.code", 2, [720, 0], {"jsCode": js}, executeOnce=True))
    for a, b in (("Money Line Request", "Get AR Tasks"), ("Get AR Tasks", "Get AP Tasks"), ("Get AP Tasks", "Money Line")):
        C[a] = {"main": [[{"node": b, "type": "main", "index": 0}]]}
    return {"name": "[F3] Money Line", "nodes": N, "connections": C, "active": False,
            "settings": {"executionOrder": "v1", "timezone": "America/New_York", "errorWorkflow": S8,
                         "callerPolicy": "workflowsFromSameOwner", "saveDataSuccessExecution": "none"},
            "tags": [], "pinData": {}, "meta": {"templateCredsSetupCompleted": True}}


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else OUT
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(build(), fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("wrote", out)


if __name__ == "__main__":
    main()
