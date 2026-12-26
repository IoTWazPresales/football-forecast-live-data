import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hbt_recovered_dashboard_research import audit_projection


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "hbt_live_data"
        self.root.mkdir()
        (self.root / "diagnostics").mkdir()
        (self.root.parent / "runtime").mkdir()
        self.date = "2026-11-06"
        self.now = datetime(2026, 11, 6, 12, 15, tzinfo=timezone.utc)
        self.fixture = dict(date=self.date, time="18:00", league="en.1", home="A", away="B")
        self.forecast = {"predictions": [{"fixture": self.fixture, "probs": [.4,.3,.3]}]}
        self.original = self.write(self.root / f"frozen_control_forecast_{self.date}.json", self.forecast)
        self.perf = self.write(self.root / "performance.json", {"generatedAt": "2026-11-06T12:00:00Z"})
        self.players = self.write(self.root / "player_features.json", {})
        self.deployment = self.write(self.root.parent / "runtime/hbt_frozen_fusion_deployment.json", {})
        self.shadow = {"schemaVersion": "HBT-RECOVERED-FUSION-SHADOW-1", "targetDate": self.date,
            "generatedAt": "2026-11-06T12:05:00Z",
            "sourceHashes": dict(control="projected", performance=self.perf, players=self.players, deployment=self.deployment),
            "policy": dict(bookmakerOddsUsedAsFeature=False, retrainingPerformed=False, retuningPerformed=False,
                           modelPromotionAllowed=False, executionAllowed=False),
            "predictions": [{"fixture": self.fixture.copy(), "status": "RESEARCH_ONLY", "executionEligible": False,
                              "layerPredictions": {"L0": [.4,.3,.3]}}]}
        self.report = {"schemaVersion": "HBT-FUSION-PROJECTION-PREFLIGHT-1", "date": self.date,
                       "originalPreserved": True, "originalSha256": self.original,
                       "projectedSha256": "projected", "shadowResult": self.shadow}
    def write(self, path, value):
        data = json.dumps(value).encode()
        path.write_bytes(data)
        return hashlib.sha256(data).hexdigest()
    def audit(self):
        self.write(self.root / "diagnostics" / f"hbt_fusion_projection_preflight_{self.date}.json", self.report)
        return audit_projection(self.root, self.date, self.now, self.forecast, lambda p: [{"selection": "test only"}])
    def test_fresh_projection_has_research_only_markets(self):
        row = self.audit()["fixtures"][0]
        self.assertEqual(row["status"], "RESEARCH_ONLY")
        self.assertFalse(row["markets"][0]["stakeReady"])
        self.assertIsNone(row["markets"][0]["observedOdds"])
    def test_stale_projection_has_no_markets(self):
        self.now = datetime(2026, 11, 6, 13, tzinfo=timezone.utc)
        row = self.audit()["fixtures"][0]
        self.assertEqual(row["reason"], "PERFORMANCE_OR_FORECAST_STALE")
        self.assertEqual(row["markets"], [])
    def test_changed_source_blocks_projection(self):
        self.write(self.root / "performance.json", {})
        self.assertEqual(self.audit()["status"], "PROJECTION_LINEAGE_UNVERIFIED")
    def test_competition_collision_blocks_projection(self):
        self.shadow["predictions"][0]["fixture"]["league"] = "en.2"
        self.assertEqual(self.audit()["status"], "PROJECTION_LINEAGE_UNVERIFIED")
    def test_l0_parity_mismatch_blocks_markets(self):
        self.shadow["predictions"][0]["layerPredictions"]["L0"] = [.5,.2,.3]
        self.assertEqual(self.audit()["fixtures"][0]["markets"], [])
    def test_postkickoff_blocks_markets(self):
        self.now = datetime(2026, 11, 6, 18, tzinfo=timezone.utc)
        self.assertEqual(self.audit()["fixtures"][0]["markets"], [])
