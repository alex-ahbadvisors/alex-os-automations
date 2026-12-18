#!/usr/bin/env python3
"""
test_validate_node_versions.py -- hermetic tests for validate-n8n.py check P019
(node typeVersion above anything the repo has shipped), added 2026-12-18 after
the cloud instance rejected httpRequest 4.5, set 3.5, switch 3.5, slack 2.7,
scheduleTrigger 1.4 and convertToFile 1.2 in [7] Data table retention.

Covers: a version above the baseline is HIGH; at or below is clean; the file
being validated is excluded from its own baseline; a node type no other
workflow uses is MEDIUM; the override list raises the ceiling and starts with
no entries; a malformed override line fails loudly; the real repo rejects the
six versions from the 12/18 import; main() exits 1 on a HIGH.

No network, no live n8n. Run: python3 scripts/tests/test_validate_node_versions.py
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
VALIDATOR = os.path.join(REPO, "scripts", "validate-n8n.py")

spec = importlib.util.spec_from_file_location("validate_n8n", VALIDATOR)
validate_n8n = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate_n8n)


def wf(*nodes):
    return {"nodes": [{"name": f"N{i}", "type": f"n8n-nodes-base.{t}", "typeVersion": v, "parameters": {}}
                      for i, (t, v) in enumerate(nodes)], "connections": {}}


class P019(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "n8n-workflows")
        os.mkdir(self.dir)
        self.overrides = os.path.join(self.tmp.name, "overrides.txt")
        self.override("# none yet\n")
        self.write("a.json", wf(("httpRequest", 4.3), ("set", 3.4), ("slack", 2.3)))
        self.write("b.json", wf(("httpRequest", 4.2), ("slack", 2.4), ("code", 2)))
        with open(os.path.join(self.dir, "broken.json"), "w") as f:
            f.write("{not json")

    def tearDown(self):
        self.tmp.cleanup()

    def override(self, text):
        with open(self.overrides, "w") as f:
            f.write(text)

    def write(self, name, workflow):
        path = os.path.join(self.dir, name)
        with open(path, "w") as f:
            json.dump(workflow, f)
        return path

    def check(self, workflow, path=None):
        found = validate_n8n.check_p019_node_version_ceiling(
            workflow, workflow["nodes"], {}, {}, path, workflows_dir=self.dir, overrides_file=self.overrides)
        return sorted((i["severity"], i["node"]) for i in found)

    def test_above_baseline_is_high(self):
        self.assertEqual(self.check(wf(("httpRequest", 4.5), ("set", 3.5), ("slack", 2.7))),
                         [("HIGH", "N0"), ("HIGH", "N1"), ("HIGH", "N2")])

    def test_at_or_below_baseline_is_clean(self):
        self.assertEqual(self.check(wf(("httpRequest", 4.3), ("httpRequest", 4.2), ("slack", 2.4), ("code", 2))), [])

    def test_missing_type_version_reads_as_1(self):
        workflow = wf(("code", 2))
        del workflow["nodes"][0]["typeVersion"]
        self.assertEqual(self.check(workflow), [])

    def test_the_validated_file_is_not_its_own_baseline(self):
        path = self.write("c.json", wf(("httpRequest", 4.5)))
        self.assertEqual(self.check(validate_n8n.load_workflow(path), path), [("HIGH", "N0")])
        self.assertEqual(self.check(validate_n8n.load_workflow(path)), [], "without a path the file counts itself")

    def test_unseen_node_type_is_medium(self):
        self.assertEqual(self.check(wf(("convertToFile", 1.1))), [("MEDIUM", "N0")])

    def test_override_raises_the_ceiling(self):
        self.override("n8n-nodes-base.httpRequest 4.5  # confirmed 2026-12-18\n"
                      "n8n-nodes-base.convertToFile 1.1\n")
        self.assertEqual(self.check(wf(("httpRequest", 4.5), ("convertToFile", 1.1))), [])
        self.assertEqual(self.check(wf(("httpRequest", 4.6))), [("HIGH", "N0")])

    def test_malformed_override_fails_loudly(self):
        self.override("n8n-nodes-base.httpRequest\n")
        with self.assertRaises(ValueError):
            self.check(wf(("httpRequest", 4.3)))


class RealRepo(unittest.TestCase):
    def test_override_list_starts_empty(self):
        self.assertEqual(validate_n8n.load_version_overrides(), {})

    def test_the_12_18_rejections_are_high(self):
        rejected = [("httpRequest", 4.5), ("set", 3.5), ("switch", 3.5), ("slack", 2.7),
                    ("scheduleTrigger", 1.4), ("convertToFile", 1.2)]
        workflow = wf(*rejected)
        retention = os.path.join(REPO, "n8n-workflows", "7-data-table-retention.json")
        found = validate_n8n.check_p019_node_version_ceiling(workflow, workflow["nodes"], {}, {}, retention)
        by_node = {i["node"]: i["severity"] for i in found}
        # convertToFile appears only in [7], so excluding [7] leaves no baseline for it.
        self.assertEqual(by_node, {"N0": "HIGH", "N1": "HIGH", "N2": "HIGH", "N3": "HIGH", "N4": "HIGH",
                                   "N5": "MEDIUM"})

    def test_retention_workflow_has_no_high(self):
        path = os.path.join(REPO, "n8n-workflows", "7-data-table-retention.json")
        issues, _ = validate_n8n.run_all_checks(validate_n8n.load_workflow(path), path)
        self.assertEqual([i for i in issues if i["severity"] == "HIGH"], [])

    def test_cli_exits_1_on_a_version_above_the_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "new.json")
            with open(path, "w") as f:
                json.dump(wf(("httpRequest", 4.5)), f)
            r = subprocess.run([sys.executable, VALIDATOR, path], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("[P019]", r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
