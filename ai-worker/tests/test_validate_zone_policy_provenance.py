from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import TypeAlias, cast

RESULT_SOURCE = "experiments/results/zone_policy_risk_replay_large_20260801.json"
JsonValue: TypeAlias = (
    bool | int | float | str | None | list["JsonValue"] | dict[str, "JsonValue"]
)


def _run_validator(
    repository: Path,
    payload: dict[str, JsonValue],
    tmp_path: Path,
) -> tuple[subprocess.CompletedProcess[str], dict[str, JsonValue]]:
    result_path = tmp_path / "replay.json"
    output_path = tmp_path / "mission.json"
    result_path.write_text(json.dumps(payload), encoding="utf-8")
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
    artifact = cast(
        dict[str, JsonValue],
        json.loads(output_path.read_text(encoding="utf-8")),
    )
    return completed, artifact


def test_validator_rejects_tampered_public_evidence_hash(tmp_path: Path) -> None:
    repository = Path(__file__).resolve().parents[1]
    payload = cast(
        dict[str, JsonValue],
        json.loads((repository / RESULT_SOURCE).read_text(encoding="utf-8")),
    )
    public_evidence = cast(dict[str, JsonValue], payload["publicReidEvidence"])
    public_evidence["sha256"] = "0" * 64

    completed, artifact = _run_validator(repository, payload, tmp_path)
    checks = cast(dict[str, JsonValue], artifact["checks"])

    assert completed.returncode == 1
    assert checks["public_reid_evidence_hash_matches"] is False
    assert artifact["passed"] is False


def test_validator_rejects_tampered_public_evidence_metrics(tmp_path: Path) -> None:
    repository = Path(__file__).resolve().parents[1]
    payload = cast(
        dict[str, JsonValue],
        json.loads((repository / RESULT_SOURCE).read_text(encoding="utf-8")),
    )
    public_evidence = cast(dict[str, JsonValue], payload["publicReidEvidence"])
    public_evidence["knownRank1"] = 0.0

    completed, artifact = _run_validator(repository, payload, tmp_path)
    checks = cast(dict[str, JsonValue], artifact["checks"])

    assert completed.returncode == 1
    assert checks["public_reid_evidence_metrics_match"] is False
    assert artifact["passed"] is False
