"""Data-contract tests that keep the shared vocabulary and the evidence graph
consistent across server.py, services/ and data/v2-demo.json.

These tests exist to catch the exact class of frontend/backend drift that the
capability词表 mismatch and the JP-claim hardcoding produced.
"""

import json
import unittest
from pathlib import Path

import server
from models import ScenarioContext
from services.scenario_engine import build_requirements

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "data" / "v2-demo.json").read_text(encoding="utf-8"))

V2_CAPABILITY_STATUSES = {"CONFIRMED", "VENDOR_CLAIMED", "PARTIAL", "UNKNOWN", "NOT_SUPPORTED"}


class SharedVocabularyTest(unittest.TestCase):
    def test_vendor_capabilities_use_shared_vocabulary(self):
        for vendor in DATA["vendors"]:
            for capability, record in vendor["capabilities"].items():
                self.assertIn(capability, server.CAPABILITIES,
                              f"{vendor['name']} 使用了 server.CAPABILITIES 中不存在的能力: {capability}")
                self.assertIn(record["status"], V2_CAPABILITY_STATUSES,
                              f"{vendor['name']} · {capability} 使用了未知状态: {record['status']}")

    def test_scenario_requirements_use_shared_vocabulary(self):
        context = ScenarioContext("JP", 300, "Retail", "Monthly", "Medium", True, 2,
                                  "Preferred", "Local statutory + regional", "HRIS + Finance", "High")
        for item in build_requirements(context):
            self.assertIn(item.capability, server.CAPABILITIES,
                          f"Scenario 生成的能力不在词表中: {item.capability}")

    def test_every_referenced_claim_exists_in_graph(self):
        claim_ids = {claim["id"] for claim in DATA["claims"]}
        for vendor in DATA["vendors"]:
            for capability, record in vendor["capabilities"].items():
                for claim_id in record.get("claimIds", []):
                    self.assertIn(claim_id, claim_ids,
                                  f"{vendor['name']} · {capability} 引用了不存在的 claim: {claim_id}")
        for item in build_requirements(ScenarioContext(
                "JP", 300, "Retail", "Monthly", "Medium", True, 2,
                "Preferred", "Local statutory + regional", "HRIS + Finance", "High")):
            for claim_id in item.evidence_refs:
                self.assertIn(claim_id, claim_ids,
                              f"Requirement {item.id} 引用了不存在的 claim: {claim_id}")


class EvidenceAwareVendorFitTest(unittest.TestCase):
    def test_demo_graph_loads_into_evidence_items(self):
        graph = server.v2_graph(DATA)
        self.assertIn("claim-adp-payroll", graph)
        self.assertEqual(len(graph["claim-adp-payroll"]), 2)

    def test_demo_vendor_fit_is_evidence_aware(self):
        demo = server.japan_retail_demo()
        for vendor in demo["vendor_fit"]:
            for result in vendor["requirements"]:
                if result["fit_status"] == "FIT":
                    self.assertIn(result["evidence_status"], ("VERIFIED", "SUPPORTED"),
                                  f"{vendor['vendor']} · {result['capability']} "
                                  "FIT 必须有证据支撑")
                else:
                    self.assertNotEqual(result["evidence_status"], "VERIFIED",
                                        f"{vendor['vendor']} · {result['capability']} "
                                        "非 FIT 状态不应显示 VERIFIED")

    def test_demo_unknown_capabilities_stay_unknown(self):
        demo = server.japan_retail_demo()
        adp = next(v for v in demo["vendor_fit"] if v["vendor"] == "ADP Japan")
        commission = next(r for r in adp["requirements"] if r["capability"] == "Commission Management")
        self.assertEqual(commission["fit_status"], "UNKNOWN")
        self.assertEqual(commission["evidence_status"], "INSUFFICIENT")


if __name__ == "__main__":
    unittest.main()
