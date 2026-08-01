from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import cast

from zone_policy_public_evidence import (
    public_reid_evidence_checks as _public_reid_evidence_checks,
)
from zone_policy_result_schema import (
    EXPECTED_SCENARIOS,
    IMPLEMENTED_RUNTIME_POLICIES,
    RUNTIME_POLICY_IDS,
    JsonValue,
)
from zone_policy_result_schema import (
    aggregate_map_valid as _aggregate_map_valid,
)
from zone_policy_result_schema import (
    finite_float as _finite_float,
)
from zone_policy_result_schema import (
    load_json as _load_json,
)
from zone_policy_result_schema import (
    operating_points_valid as _operating_points_valid,
)
from zone_policy_result_schema import (
    paired_comparisons_valid as _paired_comparisons_valid,
)
from zone_policy_result_schema import (
    passes_paired_promotion_gate as _passes_paired_promotion_gate,
)
from zone_policy_result_schema import (
    strict_int as _strict_int,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate the zone-policy autoresearch mission")
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = cast(dict[str, JsonValue], _load_json(args.result))
    public_evidence = cast(dict[str, JsonValue], result["publicReidEvidence"])
    (
        public_evidence_path_allowed,
        public_evidence_source_valid,
        public_evidence_hash_matches,
        public_evidence_metrics_match,
    ) = _public_reid_evidence_checks(public_evidence)
    replay = cast(dict[str, JsonValue], result["topologyReplayEvidence"])
    selection_cohort = cast(dict[str, JsonValue], replay["selectionCohort"])
    sealed_cohort = cast(dict[str, JsonValue], replay["sealedTestCohort"])
    selection_aggregate = cast(dict[str, JsonValue], selection_cohort["aggregateByPolicy"])
    sealed_aggregate = cast(dict[str, JsonValue], sealed_cohort["aggregateByPolicy"])
    static_baseline = cast(dict[str, JsonValue], sealed_aggregate["static_representative"])
    deployed = cast(dict[str, JsonValue], sealed_aggregate["deployed_runtime"])
    selected_name = cast(str, result["selectedPolicy"])
    selection_comparisons = cast(
        dict[str, JsonValue], selection_cohort["pairedComparisonsAgainstDeployed"]
    )
    sealed_comparisons = cast(
        dict[str, JsonValue], sealed_cohort["pairedComparisonsAgainstDeployed"]
    )
    selection_comparison = selection_comparisons.get(selected_name)
    sealed_comparison = sealed_comparisons.get(selected_name)
    selection_interval_passed = bool(
        selection_comparison
        and isinstance(selection_comparison, dict)
        and _passes_paired_promotion_gate(selection_comparison)
    )
    sealed_interval_passed = bool(
        sealed_comparison
        and isinstance(sealed_comparison, dict)
        and _passes_paired_promotion_gate(sealed_comparison)
    )
    paired_improvement = selection_interval_passed and sealed_interval_passed
    promotion = cast(dict[str, JsonValue], result["promotionDecision"])
    promoted_policy_implemented = selected_name in IMPLEMENTED_RUNTIME_POLICIES
    expected_runtime_policy = RUNTIME_POLICY_IDS[
        selected_name
        if paired_improvement and promoted_policy_implemented
        else "deployed_runtime"
    ]
    scenarios = replay["scenarios"]
    operating_points = replay["operatingPoints"]
    episodes_per_cell = _strict_int(result["episodesPerCellPerCohort"], minimum=50)
    scenarios_valid = bool(
        isinstance(scenarios, list)
        and all(isinstance(value, str) for value in scenarios)
        and set(cast(list[str], scenarios)) == set(EXPECTED_SCENARIOS)
        and len(scenarios) == len(EXPECTED_SCENARIOS)
    )
    operating_points_are_valid = _operating_points_valid(operating_points)
    expected_paired_count = (
        len(cast(list[JsonValue], scenarios))
        * len(cast(list[JsonValue], operating_points))
        * episodes_per_cell
        if scenarios_valid and operating_points_are_valid and episodes_per_cell is not None
        else -1
    )
    aggregate_schema_valid = bool(
        expected_paired_count > 0
        and _aggregate_map_valid(
            selection_aggregate, expected_episodes=expected_paired_count
        )
        and _aggregate_map_valid(sealed_aggregate, expected_episodes=expected_paired_count)
    )
    paired_schema_valid = bool(
        _paired_comparisons_valid(selection_comparisons)
        and _paired_comparisons_valid(sealed_comparisons)
    )
    safety = cast(dict[str, JsonValue], result["runtimeSafetyContract"])
    deployed_resolved = _finite_float(deployed.get("resolvedWithinBudgetRate"))
    static_resolved = _finite_float(static_baseline.get("resolvedWithinBudgetRate"))
    deployed_top1 = _finite_float(deployed.get("finalTop1Accuracy"))
    static_top1 = _finite_float(static_baseline.get("finalTop1Accuracy"))
    deployed_false_activation = _finite_float(deployed.get("falseZoneActivationRate"))
    deployed_scans = _finite_float(deployed.get("meanScansToResolution"))
    static_scans = _finite_float(static_baseline.get("meanScansToResolution"))
    checks = {
        "result_valid": result["status"] == "valid",
        "public_reid_evidence_path_allowed": public_evidence_path_allowed,
        "public_reid_evidence_source_valid": public_evidence_source_valid,
        "public_reid_evidence_hash_matches": public_evidence_hash_matches,
        "public_reid_evidence_metrics_match": public_evidence_metrics_match,
        "scenario_schema_valid": scenarios_valid,
        "operating_point_schema_valid": operating_points_are_valid,
        "aggregate_metric_schema_valid": aggregate_schema_valid,
        "paired_interval_schema_valid": paired_schema_valid,
        "selected_policy_exists_in_both_cohorts": (
            selected_name in selection_aggregate and selected_name in sealed_aggregate
        ),
        "selection_and_test_are_sealed": (
            (selection_seed := _strict_int(selection_cohort.get("seedOffset"))) is not None
            and (sealed_seed := _strict_int(sealed_cohort.get("seedOffset"))) is not None
            and selection_seed != sealed_seed
        ),
        "paired_episode_count_is_sealed_only": (
            _strict_int(result["pairedEpisodeCount"]) == expected_paired_count
        ),
        "deployed_resolution_improved_over_static": (
            aggregate_schema_valid
            and deployed_resolved is not None
            and static_resolved is not None
            and deployed_resolved > static_resolved
        ),
        "deployed_top1_improved_over_static": (
            aggregate_schema_valid
            and deployed_top1 is not None
            and static_top1 is not None
            and deployed_top1 > static_top1
        ),
        "false_activation_within_manual_review_guardrail": (
            aggregate_schema_valid
            and deployed_false_activation is not None
            and deployed_false_activation <= 0.05
            and safety["autoMatchAllowed"] is False
            and safety["operatorReviewRequired"] is True
        ),
        "deployed_mean_scans_improved_over_static": (
            aggregate_schema_valid
            and deployed_scans is not None
            and static_scans is not None
            and deployed_scans < static_scans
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
        "causal_improvement_claim_blocked": (
            promotion["cameraUtilityCausalImprovementConfirmed"] is False
        ),
        "topology_proxy_claim_enforced": (
            replay["projectCctvEvidence"] is False
            and replay["synchronizedMultiCameraObservation"] is False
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
