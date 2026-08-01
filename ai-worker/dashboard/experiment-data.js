export const policyExperiment = Object.freeze({
  artifact: "experiments/results/zone_policy_hybrid_replay_large_20260802.json",
  seed: 20260802,
  sealedEpisodes: 6000,
  runtimePolicy: "deployed_runtime",
  rawSelectionWinner: "hybrid_eig_0_25",
  promotionAccepted: false,
  deployed: Object.freeze({
    resolvedWithinBudgetRate: 0.6135,
    finalTop1Accuracy: 0.792333,
    falseZoneActivationRate: 0.009333,
    meanScansToResolution: 4.206667,
  }),
  selectedHybrid: Object.freeze({
    resolvedWithinBudgetRate: 0.613667,
    finalTop1Accuracy: 0.7935,
    falseZoneActivationRate: 0.009667,
    meanScansToResolution: 4.205667,
  }),
  pairedResolvedDelta95: Object.freeze({
    delta: 0.000167,
    lower: -0.000698,
    upper: 0.001031,
    includesZero: true,
  }),
});
