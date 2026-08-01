from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import cast

from zone_policy_result_schema import (
    JsonScalar,
    JsonValue,
    canonical_json_sha256,
    finite_float,
    load_json,
    same_scalar,
    strict_int,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
PUBLIC_EVIDENCE_ROOT = (
    REPOSITORY_ROOT / "experiments" / "results" / "evidence"
).resolve()


def _source_scalar(
    source: Mapping[str, JsonScalar | dict[str, JsonScalar]],
    key: str,
) -> JsonScalar:
    value = source.get(key)
    return None if isinstance(value, dict) else value


def public_reid_evidence_checks(
    evidence: Mapping[str, JsonValue],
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

    source = cast(dict[str, JsonScalar | dict[str, JsonScalar]], load_json(resolved_path))
    test_metrics_value = source.get("testMetrics")
    if not isinstance(test_metrics_value, dict):
        return True, False, False, False
    test_metrics = test_metrics_value

    sealed_count = strict_int(_source_scalar(source, "sealedTestEvaluationCount"))
    source_numeric_schema_valid = bool(
        sealed_count is not None
        and all(
            strict_int(test_metrics.get(key)) is not None
            for key in ("known_queries", "distractor_queries")
        )
        and all(
            (number := finite_float(test_metrics.get(key))) is not None
            and 0 <= number <= 1
            for key in (
                "known_rank1",
                "known_recall_at5",
                "distractor_false_match_rate",
                "automatic_decision_accuracy",
            )
        )
    )
    source_valid = bool(
        _source_scalar(source, "schemaVersion")
        == "prid2011-solider-open-set-v3-summary"
        and _source_scalar(source, "status") == "valid"
        and _source_scalar(source, "cacheMetadataValidated") is True
        and source_numeric_schema_valid
    )
    expected_metrics: dict[str, JsonScalar] = {
        "dataset": "PRID2011 public cross-camera proxy",
        "sealedTestEvaluationCount": sealed_count,
        "knownQueries": test_metrics.get("known_queries"),
        "distractorQueries": test_metrics.get("distractor_queries"),
        "knownRank1": test_metrics.get("known_rank1"),
        "knownRecallAt5": test_metrics.get("known_recall_at5"),
        "distractorFalseMatchRate": test_metrics.get("distractor_false_match_rate"),
        "automaticDecisionAccuracy": test_metrics.get("automatic_decision_accuracy"),
        "projectCctvEvidence": False,
    }
    metrics_match = all(
        same_scalar(evidence.get(key), value) for key, value in expected_metrics.items()
    )
    hash_matches = evidence.get("sha256") == canonical_json_sha256(resolved_path)
    return True, source_valid, hash_matches, metrics_match
