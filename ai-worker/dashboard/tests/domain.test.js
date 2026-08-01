import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  buildDashboardView,
  buildRelativeCoverageSet,
  normalizedUncertainty,
  validateProbabilityResponse,
} from "../domain.js";
import { mockScenarios } from "../mock-data.js";
import { policyExperiment } from "../experiment-data.js";

test("all mock scenarios preserve probability and human-review invariants", () => {
  for (const response of Object.values(mockScenarios)) {
    assert.equal(validateProbabilityResponse(response), response);
    assert.equal(response.operatorReviewRequired, true);
    assert.equal(response.autoMatchAllowed, false);
  }
});

test("relative coverage uses only in-jurisdiction zone mass", () => {
  const selected = buildRelativeCoverageSet([
    { zoneId: 1, probability: 0.62 },
    { zoneId: 2, probability: 0.06 },
    { zoneId: 3, probability: 0.05 },
    { zoneId: 4, probability: 0.05 },
  ]);
  assert.deepEqual(selected, [1, 2]);
});

test("dashboard view places the ranked first camera in nextCameraId", () => {
  const view = buildDashboardView(mockScenarios.current);
  assert.equal(view.nextCameraId, view.rankedCameras[0].cameraId);
  assert.equal(view.zones.length, 4);
  assert.equal(view.mostLikelyZoneId, 4);
});

test("uncertainty index is bounded to zero and one", () => {
  assert.equal(normalizedUncertainty(-1), 0);
  assert.equal(normalizedUncertainty(Math.log(6)), 1);
  assert.equal(normalizedUncertainty(999), 1);
});

test("invalid probability sum is rejected", () => {
  const invalid = structuredClone(mockScenarios.certain);
  invalid.outsideProbability = 0.5;
  assert.throws(() => validateProbabilityResponse(invalid), /posterior 합/);
});

test("future proxy text fields are rejected before HTML rendering", () => {
  const invalidStatus = structuredClone(mockScenarios.certain);
  invalidStatus.candidatePoolStatus = '<img src=x onerror="alert(1)">';
  assert.throws(() => validateProbabilityResponse(invalidStatus), /허용 목록/);

  const invalidPolicy = structuredClone(mockScenarios.certain);
  invalidPolicy.cameraSelectionPolicy = '<svg onload="alert(1)">';
  assert.throws(() => validateProbabilityResponse(invalidPolicy), /승인되지 않은/);
});

test("hybrid policy is not promoted when its paired interval includes zero", () => {
  assert.equal(policyExperiment.rawSelectionWinner, "hybrid_eig_0_25");
  assert.equal(policyExperiment.pairedResolvedDelta95.includesZero, true);
  assert.equal(policyExperiment.promotionAccepted, false);
  assert.equal(policyExperiment.runtimePolicy, "deployed_runtime");
});

test("dashboard experiment summary matches the sealed v3 replay artifact", () => {
  const artifact = JSON.parse(
    readFileSync(
      new URL(
        "../../experiments/results/zone_policy_risk_replay_large_20260801.json",
        import.meta.url,
      ),
      "utf8",
    ),
  );
  const replay = artifact.topologyReplayEvidence;
  const promotion = artifact.promotionDecision;
  const sealed = replay.sealedTestCohort;

  assert.equal(policyExperiment.artifact, "experiments/results/zone_policy_risk_replay_large_20260801.json");
  assert.equal(policyExperiment.schemaVersion, artifact.schemaVersion);
  assert.equal(policyExperiment.seed, artifact.seed);
  assert.equal(policyExperiment.episodesPerCellPerCohort, artifact.episodesPerCellPerCohort);
  assert.equal(policyExperiment.policyCount, Object.keys(sealed.aggregateByPolicy).length);
  assert.equal(policyExperiment.pairedRecordCount, artifact.pairedOutcomeEvidence.recordCount);
  assert.equal(policyExperiment.pairedEvidenceSha256, artifact.pairedOutcomeEvidence.sha256);
  assert.equal(policyExperiment.rawSelectionWinner, artifact.selectedPolicy);
  assert.equal(policyExperiment.runtimePolicyId, artifact.selectedRuntimePolicy);
  assert.deepEqual(policyExperiment.deployed, sealed.aggregateByPolicy.deployed_runtime);
  assert.deepEqual(policyExperiment.selectedHybrid, sealed.aggregateByPolicy[artifact.selectedPolicy]);
  const interval = sealed.pairedComparisonsAgainstDeployed[artifact.selectedPolicy]
    .resolvedWithinBudgetRate;
  assert.deepEqual(policyExperiment.pairedResolvedDelta95, {
    delta: interval.delta,
    lower: interval.delta95Lower,
    upper: interval.delta95Upper,
    includesZero: interval.includesZero,
  });
  assert.equal(
    policyExperiment.promotionAccepted,
    promotion.proxyMaterialImprovementOverDeployedConfirmed,
  );
  assert.equal(
    policyExperiment.selectionPairedIntervalPassed,
    promotion.selectionPairedIntervalPassed,
  );
  assert.equal(
    policyExperiment.sealedTestPairedIntervalPassed,
    promotion.sealedTestPairedIntervalPassed,
  );
  assert.equal(policyExperiment.projectCctvEvidence, replay.projectCctvEvidence);
});
