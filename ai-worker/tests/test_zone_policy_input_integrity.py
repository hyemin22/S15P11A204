from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zlib
from pathlib import Path
from typing import TypeAlias, cast

import pytest

import scripts.zone_policy_paired_evidence as paired_evidence_module
import scripts.zone_policy_result_schema as result_schema
from scripts.zone_policy_json import MissionValidationInputError, parse_json_text
from scripts.zone_policy_paired_evidence import EvidenceSpec, validate_and_recompute
from scripts.zone_policy_public_evidence import public_reid_evidence_checks
from scripts.zone_policy_replay_seed import expected_target_state
from scripts.zone_policy_result_schema import JsonValue

RESULT_SOURCE = "experiments/results/zone_policy_risk_replay_large_20260801.json"
PAIRED_SOURCE = "experiments/results/evidence/zone_policy_paired_outcomes_20260801.jsonl.zlib"
RECEIPT_SOURCE = "experiments/results/evidence/zone_policy_replay_run_receipts_20260801.json"
TestJsonValue: TypeAlias = (
    bool | int | float | str | None | list["TestJsonValue"] | dict[str, "TestJsonValue"]
)


def _run_validator(
    repository: Path, source: str, tmp_path: Path
) -> subprocess.CompletedProcess[str]:
    result_path = tmp_path / "input.json"
    output_path = tmp_path / "output.json"
    result_path.write_text(source, encoding="utf-8")
    completed = subprocess.run(
        [
            sys.executable,
            "scripts/validate_zone_policy_mission.py",
            "--result",
            str(result_path),
            "--output",
            str(output_path),
        ],
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
    )
    assert not output_path.exists()
    return completed


@pytest.mark.parametrize("source", ["{", "[]", "{}"])
def test_validator_rejects_malformed_or_incomplete_json_without_traceback(
    tmp_path: Path, source: str
) -> None:
    repository = Path(__file__).resolve().parents[1]
    completed = _run_validator(repository, source, tmp_path)

    assert completed.returncode == 2
    assert "cannot load result" in completed.stderr
    assert "Traceback" not in completed.stderr


def test_duplicate_json_object_key_is_rejected_before_validation(tmp_path: Path) -> None:
    repository = Path(__file__).resolve().parents[1]
    source = (repository / RESULT_SOURCE).read_text(encoding="utf-8")
    tampered = source.replace('"status": "valid"', '"status": "valid", "status": "failed"', 1)
    assert tampered != source

    completed = _run_validator(repository, tampered, tmp_path)

    assert completed.returncode == 2
    assert "duplicate JSON object key" in completed.stderr
    assert "Traceback" not in completed.stderr
    with pytest.raises(MissionValidationInputError, match="duplicate JSON object key"):
        parse_json_text('{"outer": {"claim": true, "claim": false}}')


def test_validator_rejects_non_utf8_input_without_traceback(tmp_path: Path) -> None:
    repository = Path(__file__).resolve().parents[1]
    output_path = tmp_path / "output.json"
    completed = subprocess.run(
        [
            sys.executable,
            "scripts/validate_zone_policy_mission.py",
            "--result",
            str(repository / PAIRED_SOURCE),
            "--output",
            str(output_path),
        ],
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
    )

    assert completed.returncode == 2
    assert "must be valid UTF-8" in completed.stderr
    assert "Traceback" not in completed.stderr
    assert not output_path.exists()


def test_runtime_callable_must_match_the_fixed_trusted_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        result_schema,
        "RUNTIME_POLICY_IMPLEMENTATIONS",
        {"deployed_runtime": ("builtins", "print")},
    )

    assert result_schema.runtime_policy_implemented("deployed_runtime") is False


def test_resealed_target_state_tampering_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = Path(__file__).resolve().parents[1]
    result = cast(
        dict[str, TestJsonValue],
        json.loads((repository / RESULT_SOURCE).read_text(encoding="utf-8")),
    )
    source_bytes = (repository / PAIRED_SOURCE).read_bytes()
    records = [
        cast(dict[str, TestJsonValue], json.loads(line))
        for line in zlib.decompress(source_bytes).decode().splitlines()
    ]
    first = records[0]
    episode_key = (first["cohort"], first["episodeId"])
    original_target = first["targetState"]
    replacement_target = 2 if original_target != 2 else 3
    changed = 0
    for record in records:
        if (record["cohort"], record["episodeId"]) == episode_key:
            record["targetState"] = replacement_target
            changed += 1
    assert changed == 12

    tampered_text = (
        "\n".join(
            json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            for record in records
        )
        + "\n"
    )
    tampered_bytes = zlib.compress(tampered_text.encode(), level=9)
    evidence_root = (tmp_path / "evidence").resolve()
    evidence_root.mkdir()
    tampered_path = evidence_root / "resealed.jsonl.zlib"
    tampered_path.write_bytes(tampered_bytes)
    tampered_sha = hashlib.sha256(tampered_bytes).hexdigest()
    monkeypatch.setattr(paired_evidence_module, "REPOSITORY_ROOT", tmp_path.resolve())
    monkeypatch.setattr(paired_evidence_module, "EVIDENCE_ROOT", evidence_root)
    monkeypatch.setattr(paired_evidence_module, "EXPECTED_PAIRED_EVIDENCE_SHA256", tampered_sha)

    replay = cast(dict[str, TestJsonValue], result["topologyReplayEvidence"])
    points = cast(list[TestJsonValue], replay["operatingPoints"])
    evidence: dict[str, JsonValue] = {
        "artifact": "evidence/resealed.jsonl.zlib",
        "format": "jsonl-zlib-v1",
        "recordCount": len(records),
        "sha256": tampered_sha,
    }
    path_allowed, hash_matches, recomputed = validate_and_recompute(
        evidence,
        EvidenceSpec(
            base_seed=cast(int, result["seed"]),
            episodes_per_cell=cast(int, result["episodesPerCellPerCohort"]),
            scenarios=tuple(cast(list[str], replay["scenarios"])),
            operating_points=tuple(
                cast(str, cast(dict[str, TestJsonValue], point)["name"]) for point in points
            ),
        ),
    )

    assert path_allowed is True
    assert hash_matches is True
    assert recomputed is None


def test_every_sealed_target_is_derived_from_its_cell_seed() -> None:
    repository = Path(__file__).resolve().parents[1]
    records = [
        cast(dict[str, TestJsonValue], json.loads(line))
        for line in zlib.decompress((repository / PAIRED_SOURCE).read_bytes()).decode().splitlines()
    ]

    assert all(
        record["targetState"]
        == expected_target_state(cast(int, record["cellSeed"]), cast(str, record["scenario"]))
        for record in records
    )


def test_trusted_evidence_is_hashed_and_parsed_from_one_file_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository = Path(__file__).resolve().parents[1]
    result = cast(
        dict[str, JsonValue],
        json.loads((repository / RESULT_SOURCE).read_text(encoding="utf-8")),
    )
    public = cast(dict[str, JsonValue], result["publicReidEvidence"])
    paired = cast(dict[str, JsonValue], result["pairedOutcomeEvidence"])
    replay = cast(dict[str, JsonValue], result["topologyReplayEvidence"])
    points = cast(list[JsonValue], replay["operatingPoints"])
    watched = {
        (repository / cast(str, public["artifact"])).resolve(): 0,
        (repository / cast(str, paired["artifact"])).resolve(): 0,
    }
    original_read_bytes = Path.read_bytes

    def counted_read_bytes(path: Path) -> bytes:
        resolved = path.resolve()
        if resolved in watched:
            watched[resolved] += 1
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", counted_read_bytes)

    assert public_reid_evidence_checks(public) == (True, True, True, True)
    path_allowed, hash_matches, recomputed = validate_and_recompute(
        paired,
        EvidenceSpec(
            base_seed=cast(int, result["seed"]),
            episodes_per_cell=cast(int, result["episodesPerCellPerCohort"]),
            scenarios=tuple(cast(list[str], replay["scenarios"])),
            operating_points=tuple(
                cast(str, cast(dict[str, JsonValue], point)["name"]) for point in points
            ),
        ),
    )

    assert path_allowed is True
    assert hash_matches is True
    assert recomputed is not None
    assert set(watched.values()) == {1}


def test_run_receipt_matches_the_tracked_replay_artifacts() -> None:
    repository = Path(__file__).resolve().parents[1]
    replay_path = repository / RESULT_SOURCE
    replay = json.loads(replay_path.read_text(encoding="utf-8"))
    receipt_value = parse_json_text((repository / RECEIPT_SOURCE).read_text(encoding="utf-8"))
    assert isinstance(receipt_value, dict)
    receipt = receipt_value
    canonical = json.dumps(replay, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    assert set(receipt) == {"schemaVersion", "environment", "runs", "attestationBoundary"}
    assert receipt["schemaVersion"] == "eyesonu-zone-policy-run-receipts-v2"
    runs_value = receipt["runs"]
    assert isinstance(runs_value, list)
    assert len(runs_value) == 3
    assert all(isinstance(run, dict) for run in runs_value)
    runs = cast(list[dict[str, JsonValue]], runs_value)
    base_run_fields = {
        "captureId",
        "commandSha256",
        "exactCommandRecorded",
        "durationMilliseconds",
        "stdoutSha256",
    }
    assert all(set(run) == base_run_fields for run in runs[:2])
    assert set(runs[-1]) == base_run_fields | {"command", "artifacts"}
    assert [run["exactCommandRecorded"] for run in runs] == [False, False, True]
    assert len({cast(str, run["captureId"]) for run in runs}) == len(runs)
    assert len({cast(str, run["stdoutSha256"]) for run in runs}) == 1
    assert all(cast(int, run["durationMilliseconds"]) > 0 for run in runs)

    final_run = runs[-1]
    command = final_run["command"]
    assert isinstance(command, str)
    assert final_run["commandSha256"] == hashlib.sha256(command.encode()).hexdigest()
    artifacts_value = final_run["artifacts"]
    assert isinstance(artifacts_value, dict)
    artifacts = artifacts_value
    assert set(artifacts) == {
        "pairedEvidenceSha256",
        "replayRawSha256",
        "replayCanonicalSha256",
    }
    assert artifacts["pairedEvidenceSha256"] == replay["pairedOutcomeEvidence"]["sha256"]
    assert artifacts["replayRawSha256"] == hashlib.sha256(replay_path.read_bytes()).hexdigest()
    assert artifacts["replayCanonicalSha256"] == hashlib.sha256(canonical.encode()).hexdigest()
    attestation_boundary = receipt["attestationBoundary"]
    assert isinstance(attestation_boundary, str)
    assert "not an independent protected-CI attestation" in attestation_boundary
