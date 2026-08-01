import assert from "node:assert/strict";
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
