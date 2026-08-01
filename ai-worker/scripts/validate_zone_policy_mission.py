from __future__ import annotations

import argparse
import json
from pathlib import Path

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


def _passes_paired_promotion_gate(
    comparison: dict[str, dict[str, bool | float]],
) -> bool:
    return bool(
        comparison["resolvedWithinBudgetRate"]["delta95Lower"] > 0
        and comparison["falseZoneActivationRate"]["delta95Upper"] <= 0
        and comparison["finalTop1Accuracy"]["delta95Lower"] >= 0
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate the zone-policy autoresearch mission")
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = json.loads(args.result.read_text(encoding="utf-8"))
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
