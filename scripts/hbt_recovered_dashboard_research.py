"""Read-only recovered Fusion projection -> dashboard research boundary."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def stamp(value):
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return t.astimezone(timezone.utc) if t.tzinfo else None
    except (AttributeError, TypeError, ValueError):
        return None


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identity(pred):
    f = pred.get("fixture") or {}
    parts = tuple(f.get(k) for k in ("date", "league", "home", "away", "time"))
    return parts if all(isinstance(x, str) and x.strip() for x in parts) else None


def audit_projection(root, target, now, forecast, market_builder):
    root = Path(root)
    result = {"status": "PROJECTION_MISSING", "fixtures": [], "researchOnly": True,
              "executionAllowed": False}
    report_path = root / "diagnostics" / f"hbt_fusion_projection_preflight_{target}.json"
    if not report_path.is_file():
        return result
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        shadow = report["shadowResult"]
        hashes = shadow["sourceHashes"]
        original = root / f"frozen_control_forecast_{target}.json"
        sources = {"performance": root / "performance.json", "players": root / "player_features.json",
                   "deployment": root.parent / "runtime" / "hbt_frozen_fusion_deployment.json"}
        if (report.get("schemaVersion") != "HBT-FUSION-PROJECTION-PREFLIGHT-1"
                or report.get("date") != target or shadow.get("targetDate") != target
                or shadow.get("schemaVersion") != "HBT-RECOVERED-FUSION-SHADOW-1"
                or report.get("error") or report.get("originalPreserved") is not True
                or report.get("originalSha256") != digest(original)
                or not report.get("projectedSha256")
                or report["projectedSha256"] != hashes.get("control")
                or any(digest(path) != hashes.get(k) for k, path in sources.items())):
            raise ValueError("Projection lineage mismatch")
        policy = shadow.get("policy") or {}
        if any(policy.get(k) is not False for k in ("bookmakerOddsUsedAsFeature",
                "retrainingPerformed", "retuningPerformed", "modelPromotionAllowed", "executionAllowed")):
            raise ValueError("Research policy missing")
        originals = forecast.get("predictions") or []
        index = {identity(p): p for p in originals}
        rows = shadow["predictions"]
        keys = [identity(p) for p in rows]
        if (None in index or None in keys or len(index) != len(originals)
                or len(set(keys)) != len(keys) or set(keys) != set(index)):
            raise ValueError("Fixture identity mismatch")
        generated = stamp(shadow.get("generatedAt"))
        performance = json.loads(sources["performance"].read_text(encoding="utf-8"))
        feed = stamp(performance.get("generatedAt"))
        if not generated or not feed or not feed <= generated <= now:
            raise ValueError("Unverifiable forecast clock")
        result.update(status="VERIFIED_RESEARCH_PROJECTION", generatedAt=shadow["generatedAt"],
                      performanceAsOf=performance["generatedAt"], originalSha256=report["originalSha256"],
                      projectedSha256=report["projectedSha256"], sourceHashes=hashes)
        for p, key in zip(rows, keys):
            f = p["fixture"]
            row = {"fixture": f, "status": "UNAVAILABLE", "reason": p.get("reason"),
                   "predictionMode": p.get("predictionMode"), "markets": []}
            if p.get("status") == "RESEARCH_ONLY":
                ko = stamp(f"{f['date']}T{f['time']}:00Z")
                if (p.get("layerPredictions") or {}).get("L0") != index[key].get("probs"):
                    row["reason"] = "FROZEN_L0_PARITY_MISMATCH"
                elif not ko or not generated < ko or not now < ko:
                    row["reason"] = "NOT_A_CURRENT_PREKICKOFF_FORECAST"
                elif (now - feed).total_seconds() > 1800 or (now - generated).total_seconds() > 1800:
                    row["reason"] = "PERFORMANCE_OR_FORECAST_STALE"
                elif p.get("executionEligible") is not False:
                    row["reason"] = "RESEARCH_EXECUTION_POLICY_MISMATCH"
                else:
                    markets = market_builder(p)
                    row["markets"] = [dict(m, source="RECOVERED_FUSION_L4_RESEARCH",
                                           stakeReady=False, observedOdds=None,
                                           expectedProfitPerRand=None) for m in markets]
                    row["status"] = "RESEARCH_ONLY" if markets else "UNAVAILABLE"
                    row["reason"] = None if markets else "NO_VALID_MARKETS"
            result["fixtures"].append(row)
        return result
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"status": "PROJECTION_LINEAGE_UNVERIFIED", "fixtures": [],
                "researchOnly": True, "executionAllowed": False}
