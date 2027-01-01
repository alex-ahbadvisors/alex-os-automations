#!/usr/bin/env python3
"""[C8] Calendar Sheet Mirror: refresh the committed workflow's Code nodes from the library.

Since 2026-12-29 the layout is Alex's (built with the n8n AI, checked here): one lane
per sheet tab (Settings, Calendar Rules, Conferences, Away), each reading its tab and
its n8n table, planning only the changes and upserting them, all joined at All Tabs
Done before one #calendar report. The layout lives in the committed export
n8n-workflows/c8-calendar-sheet-mirror.json; this script only rewrites the shared part
of every Code node (everything up to the end-of-library marker) from
n8n/code-nodes/c8-mirror-lib.js, so the helpers have one source.

Run from the repo root. Optional argument: write to another path (the tests do).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
WF = os.path.join(REPO, "n8n-workflows", "c8-calendar-sheet-mirror.json")
LIB = os.path.join(REPO, "n8n", "code-nodes", "c8-mirror-lib.js")
MARK = "// ===== end c8-mirror-lib ====="
# The live Sync now form address (its Form Path option): every Sync now link uses it.
SYNC_NOW_WEBHOOK = "67fef0ab-a213-4aea-8221-53e1243596e9"
# Must differ from the address: on import n8n makes a new webhookId, and when the old one
# equals Form Path it moves Form Path too, which breaks every link (happened 2026-12-31).
SYNC_NOW_WEBHOOK_ID = "0c8f0a11-5e0b-4b7e-9d53-5c8a7e6b2c08"


def refresh(wf, lib):
    lib = lib.rstrip("\n")
    if not lib.endswith(MARK):
        sys.exit("c8-mirror-lib.js must end with %r" % MARK)
    for n in wf["nodes"]:
        if n["type"] != "n8n-nodes-base.code":
            continue
        code = n["parameters"]["jsCode"]
        if MARK not in code:
            sys.exit("[C8] Code node %r has no library marker; refusing to rebuild" % n["name"])
        n["parameters"]["jsCode"] = lib + code.split(MARK, 1)[1]
    # 2026-12-29: the address is pinned by the form's Form Path option, because n8n
    # gave the form a new webhookId when this file was imported into the live C8.
    form = [n for n in wf["nodes"] if n["type"] == "n8n-nodes-base.formTrigger"]
    if len(form) != 1 or (form[0]["parameters"].get("options") or {}).get("path") != SYNC_NOW_WEBHOOK:
        sys.exit("[C8] the Sync Now Form must keep Form Path %s (the address every Sync now link uses)" % SYNC_NOW_WEBHOOK)
    form[0]["webhookId"] = SYNC_NOW_WEBHOOK_ID
    return wf


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else WF
    with open(WF, encoding="utf-8") as fh:
        wf = json.load(fh)
    with open(LIB, encoding="utf-8") as fh:
        lib = fh.read()
    wf = refresh(wf, lib)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(wf, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("wrote", out)


if __name__ == "__main__":
    main()
