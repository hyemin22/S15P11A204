from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import NoReturn, TypeAlias, cast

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
METRIC_FIELDS = frozenset(
    {
        "episodes",
        "resolvedWithinBudgetRate",
        "finalTop1Accuracy",
        "falseZoneActivationRate",
        "meanScansToResolution",
        "p95ScansToResolution",
    }
)
PAIRED_METRICS = frozenset(
    {
        "resolvedWithinBudgetRate",
        "finalTop1Accuracy",
        "falseZoneActivationRate",
        "meanScansToResolution",
    }
)
INTERVAL_FIELDS = frozenset(
    {"delta", "delta95Lower", "delta95Upper", "includesZero"}
)
EXPECTED_SCENARIOS = frozenset(
    {
        "location_certain",
        "location_uncertain",
        "currently_inside",
        "recording_only_or_outside",
    }
)
JsonScalar: TypeAlias = bool | int | float | str | None
JsonValue: TypeAlias = JsonScalar | list["JsonValue"] | dict[str, "JsonValue"]


class MissionValidationInputError(ValueError):
    pass


def _reject_nonfinite_json(token: str) -> NoReturn:
    raise MissionValidationInputError(f"non-finite JSON number is forbidden: {token}")


def load_json(path: Path) -> JsonValue:
    return cast(
        JsonValue,
        json.loads(
            path.read_text(encoding="utf-8"),
            parse_constant=_reject_nonfinite_json,
        ),
    )


def canonical_json_sha256(path: Path) -> str:
    payload = load_json(path)
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def finite_float(value: JsonValue) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    numeric = float(value)
    return numeric if math.isfinite(numeric) else None


def strict_int(value: JsonValue, *, minimum: int = 0) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        return None
    return value


def same_scalar(left: JsonValue, right: JsonValue) -> bool:
    return type(left) is type(right) and left == right


def _metric_record_valid(value: JsonValue, *, expected_episodes: int) -> bool:
    if not isinstance(value, dict) or set(value) != set(METRIC_FIELDS):
        return False
    episodes = strict_int(value.get("episodes"))
    rates = (
        finite_float(value.get("resolvedWithinBudgetRate")),
        finite_float(value.get("finalTop1Accuracy")),
        finite_float(value.get("falseZoneActivationRate")),
    )
    scans = (
        finite_float(value.get("meanScansToResolution")),
        finite_float(value.get("p95ScansToResolution")),
    )
    return bool(
        episodes == expected_episodes
        and all(number is not None and 0 <= number <= 1 for number in rates)
        and all(number is not None and 0 <= number <= 9 for number in scans)
    )


def aggregate_map_valid(value: JsonValue, *, expected_episodes: int) -> bool:
    return bool(
        isinstance(value, dict)
        and set(value) == set(RUNTIME_POLICY_IDS)
        and all(
            _metric_record_valid(metrics, expected_episodes=expected_episodes)
            for metrics in value.values()
        )
    )


def _interval_valid(value: JsonValue) -> bool:
    if not isinstance(value, dict) or set(value) != set(INTERVAL_FIELDS):
        return False
    delta = finite_float(value.get("delta"))
    lower = finite_float(value.get("delta95Lower"))
    upper = finite_float(value.get("delta95Upper"))
    includes_zero = value.get("includesZero")
    return bool(
        delta is not None
        and lower is not None
        and upper is not None
        and isinstance(includes_zero, bool)
        and lower <= delta <= upper
        and includes_zero is (lower <= 0 <= upper)
    )


def paired_comparisons_valid(value: JsonValue) -> bool:
    candidate_policies = set(RUNTIME_POLICY_IDS) - {"deployed_runtime"}
    return bool(
        isinstance(value, dict)
        and set(value) == candidate_policies
        and all(
            isinstance(comparison, dict)
            and set(comparison) == set(PAIRED_METRICS)
            and all(_interval_valid(interval) for interval in comparison.values())
            for comparison in value.values()
        )
    )


def operating_points_valid(value: JsonValue) -> bool:
    if not isinstance(value, list) or not value:
        return False
    names: set[str] = set()
    for point in value:
        if not isinstance(point, dict):
            return False
        name = point.get("name")
        rates = (
            finite_float(point.get("sensitivity")),
            finite_float(point.get("false_positive_rate")),
            finite_float(point.get("unavailable_rate")),
        )
        if (
            not isinstance(name, str)
            or not name
            or name in names
            or not all(rate is not None and 0 <= rate <= 1 for rate in rates)
        ):
            return False
        names.add(name)
    return True


def passes_paired_promotion_gate(comparison: Mapping[str, JsonValue]) -> bool:
    resolved = comparison.get("resolvedWithinBudgetRate")
    false_activation = comparison.get("falseZoneActivationRate")
    top1 = comparison.get("finalTop1Accuracy")
    if not all(isinstance(value, dict) for value in (resolved, false_activation, top1)):
        return False
    resolved_lower = finite_float(
        cast(dict[str, JsonValue], resolved).get("delta95Lower")
    )
    false_activation_upper = finite_float(
        cast(dict[str, JsonValue], false_activation).get("delta95Upper")
    )
    top1_lower = finite_float(
        cast(dict[str, JsonValue], top1).get("delta95Lower")
    )
    return bool(
        resolved_lower is not None
        and false_activation_upper is not None
        and top1_lower is not None
        and resolved_lower > 0
        and false_activation_upper <= 0
        and top1_lower >= 0
    )
