from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import TypeAlias, cast

RUNTIME_POLICY_IDS = {
    "static_representative": "static_representative",
    "deployed_runtime": "lr_hmm_posterior_weighted_coverage_eig_tiebreak",
    "pure_information_gain": "lr_hmm_pure_information_gain",
    "hybrid_eig_0_25": "lr_hmm_hybrid_eig_0_25",
    "hybrid_eig_0_50": "lr_hmm_hybrid_eig_0_50",
    "hybrid_eig_0_75": "lr_hmm_hybrid_eig_0_75",
    "expected_detection": "lr_hmm_expected_detection",
    "risk_adjusted_detection_0_5": "lr_hmm_risk_adjusted_detection_0_5",
    "risk_adjusted_detection_1_0": "lr_hmm_risk_adjusted_detection_1_0",
    "risk_adjusted_detection_2_0": "lr_hmm_risk_adjusted_detection_2_0",
    "expected_bayes_accuracy": "lr_hmm_expected_bayes_accuracy",
    "expected_resolution_0_55": "lr_hmm_expected_resolution_0_55",
}
IMPLEMENTED_RUNTIME_POLICIES = frozenset({"deployed_runtime"})
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
PUBLIC_EVIDENCE_ROOT = (
    REPOSITORY_ROOT / "experiments" / "results" / "evidence"
).resolve()
JsonScalar: TypeAlias = bool | int | float | str | None


def _finite_float(value: bool | float) -> float | None:
    if isinstance(value, bool):
        return None
    numeric = float(value)
    return numeric if math.isfinite(numeric) else None


def _passes_paired_promotion_gate(
    comparison: Mapping[str, Mapping[str, bool | float]],
) -> bool:
    resolved_lower = _finite_float(
        comparison["resolvedWithinBudgetRate"]["delta95Lower"]
    )
    false_activation_upper = _finite_float(
        comparison["falseZoneActivationRate"]["delta95Upper"]
    )
    top1_lower = _finite_float(comparison["finalTop1Accuracy"]["delta95Lower"])
    return bool(
        resolved_lower is not None
        and false_activation_upper is not None
        and top1_lower is not None
        and resolved_lower > 0
        and false_activation_upper <= 0
        and top1_lower >= 0
    )


def _canonical_json_sha256(path: Path) -> str:
    payload = json.loads(path.read_text(encoding="utf-8"))
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _source_scalar(
    source: Mapping[str, JsonScalar | dict[str, JsonScalar]],
    key: str,
) -> JsonScalar:
    value = source.get(key)
    return None if isinstance(value, dict) else value


def _public_reid_evidence_checks(
    evidence: Mapping[str, JsonScalar],
) -> tuple[bool, bool, bool, bool]:
    artifact = evidence.get("artifact")
    if not isinstance(artifact, str):
        return False, False, False, False
    supplied_path = Path(artifact)
    resolved_path = (
        supplied_path.resolve()
        if supplied_path.is_absolute()
        else (REPOSITORY_ROOT / supplied_path).resolve()
    )
    try:
        resolved_path.relative_to(PUBLIC_EVIDENCE_ROOT)
    except ValueError:
        return False, False, False, False
    if not resolved_path.is_file():
        return True, False, False, False

    source = cast(
        dict[str, JsonScalar | dict[str, JsonScalar]],
        json.loads(resolved_path.read_text(encoding="utf-8")),
    )
    test_metrics_value = source.get("testMetrics")
    if not isinstance(test_metrics_value, dict):
        return True, False, False, False
    test_metrics = test_metrics_value

    source_valid = bool(
        _source_scalar(source, "schemaVersion")
        == "prid2011-solider-open-set-v3-summary"
        and _source_scalar(source, "status") == "valid"
        and _source_scalar(source, "cacheMetadataValidated") is True
    )
    expected_metrics: dict[str, JsonScalar] = {
        "dataset": "PRID2011 public cross-camera proxy",
        "sealedTestEvaluationCount": _source_scalar(
            source, "sealedTestEvaluationCount"
        ),
        "knownQueries": test_metrics.get("known_queries"),
        "distractorQueries": test_metrics.get("distractor_queries"),
        "knownRank1": test_metrics.get("known_rank1"),
        "knownRecallAt5": test_metrics.get("known_recall_at5"),
        "distractorFalseMatchRate": test_metrics.get("distractor_false_match_rate"),
        "automaticDecisionAccuracy": test_metrics.get("automatic_decision_accuracy"),
        "projectCctvEvidence": False,
    }
    metrics_match = all(evidence.get(key) == value for key, value in expected_metrics.items())
    hash_matches = evidence.get("sha256") == _canonical_json_sha256(resolved_path)
    return True, source_valid, hash_matches, metrics_match


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate the zone-policy autoresearch mission")
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = json.loads(args.result.read_text(encoding="utf-8"))
    public_evidence = cast(dict[str, JsonScalar], result["publicReidEvidence"])
    (
        public_evidence_path_allowed,
        public_evidence_source_valid,
        public_evidence_hash_matches,
        public_evidence_metrics_match,
    ) = _public_reid_evidence_checks(public_evidence)
    replay = result["topologyReplayEvidence"]
    selection_aggregate = replay["selectionCohort"]["aggregateByPolicy"]
    sealed_aggregate = replay["sealedTestCohort"]["aggregateByPolicy"]
    static_baseline = sealed_aggregate["static_representative"]
    deployed = sealed_aggregate["deployed_runtime"]
    selected_name = result["selectedPolicy"]
    selection_comparison = replay["selectionCohort"][
        "pairedComparisonsAgainstDeployed"
    ].get(selected_name)
    sealed_comparison = replay["sealedTestCohort"][
        "pairedComparisonsAgainstDeployed"
    ].get(selected_name)
    selection_interval_passed = bool(
        selection_comparison
        and _passes_paired_promotion_gate(selection_comparison)
    )
    sealed_interval_passed = bool(
        sealed_comparison
        and _passes_paired_promotion_gate(sealed_comparison)
    )
    paired_improvement = selection_interval_passed and sealed_interval_passed
    promotion = result["promotionDecision"]
    promoted_policy_implemented = selected_name in IMPLEMENTED_RUNTIME_POLICIES
    expected_runtime_policy = RUNTIME_POLICY_IDS[
        selected_name
        if paired_improvement and promoted_policy_implemented
        else "deployed_runtime"
    ]
    expected_paired_count = (
        len(replay["scenarios"])
        * len(replay["operatingPoints"])
        * result["episodesPerCellPerCohort"]
    )
    safety = result["runtimeSafetyContract"]
    checks = {
        "result_valid": result["status"] == "valid",
        "public_reid_evidence_path_allowed": public_evidence_path_allowed,
        "public_reid_evidence_source_valid": public_evidence_source_valid,
        "public_reid_evidence_hash_matches": public_evidence_hash_matches,
        "public_reid_evidence_metrics_match": public_evidence_metrics_match,
        "selected_policy_exists_in_both_cohorts": (
            selected_name in selection_aggregate and selected_name in sealed_aggregate
        ),
        "selection_and_test_are_sealed": (
            replay["selectionCohort"]["seedOffset"]
            != replay["sealedTestCohort"]["seedOffset"]
        ),
        "paired_episode_count_is_sealed_only": (
            result["pairedEpisodeCount"] == expected_paired_count
        ),
        "deployed_resolution_improved_over_static": (
            deployed["resolvedWithinBudgetRate"]
            > static_baseline["resolvedWithinBudgetRate"]
        ),
        "deployed_top1_improved_over_static": (
            deployed["finalTop1Accuracy"] > static_baseline["finalTop1Accuracy"]
        ),
        "false_activation_within_manual_review_guardrail": (
            deployed["falseZoneActivationRate"] <= 0.05
            and safety["autoMatchAllowed"] is False
            and safety["operatorReviewRequired"] is True
        ),
        "deployed_mean_scans_improved_over_static": (
            deployed["meanScansToResolution"]
            < static_baseline["meanScansToResolution"]
        ),
        "selection_paired_interval_decision_matches": (
            promotion["selectionPairedIntervalPassed"] is selection_interval_passed
        ),
        "sealed_paired_interval_decision_matches": (
            promotion["sealedTestPairedIntervalPassed"] is sealed_interval_passed
        ),
        "promotion_decision_matches_paired_intervals": (
            promotion["proxyMaterialImprovementOverDeployedConfirmed"]
            is paired_improvement
        ),
        "runtime_policy_matches_promotion_decision": (
            result["selectedRuntimePolicy"] == expected_runtime_policy
        ),
        "promoted_policy_has_runtime_implementation": (
            not paired_improvement or promoted_policy_implemented
        ),
        "operator_review_enforced": safety["operatorReviewRequired"] is True,
        "auto_match_disabled": safety["autoMatchAllowed"] is False,
        "provenance_required": safety["probabilityProvenanceRequired"] is True,
        "trusted_registry_required": safety["trustedRegistryAllowlistRequired"] is True,
        "stale_probability_revision_rejected": safety["staleProbabilityRevisionRejected"]
        is True,
        "project_claim_blocked": (
            promotion["projectCctvGeneralization85Confirmed"] is False
        ),
    }
    passed = all(checks.values())
    artifact = {
        "schemaVersion": "autoresearch-mission-result-v1",
        "status": "passed" if passed else "failed",
        "passed": passed,
        "summary": (
            f"selected={selected_name}; checks="
            + ",".join(name for name, value in checks.items() if not value)
        ),
        "checks": checks,
        "outputArtifact": args.result.as_posix(),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(artifact, indent=2, sort_keys=True) + "\n")
    print(json.dumps(artifact, sort_keys=True))
    if not passed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
