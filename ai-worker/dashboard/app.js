import {
  buildDashboardView,
  candidateStatusLabel,
  formatPercent,
  policyDisplayName,
} from "./domain.js";
import { loadMockScenario, scenarioOptions } from "./mock-data.js";
import { policyExperiment } from "./experiment-data.js";
import { assertOfflineRuntime, runtimeConfig } from "./runtime-config.js";

assertOfflineRuntime();

const app = document.querySelector("#app");
let selectedScenario = "certain";
let selectedZoneId = 1;
let localDecision = "review";

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function statusClass(status) {
  if (status === "candidate_found") return "ready";
  if (status === "review_required") return "review";
  return "unknown";
}

function cameraCell(camera, nextCameraId) {
  const isNext = camera.cameraId === nextCameraId;
  return `
    <span class="camera-cell${isNext ? " next" : ""}">
      <span class="camera-cell-header">
        <strong>${escapeHtml(camera.cameraId)}</strong>
        <span class="status-badge ${isNext ? "ready" : "unknown"}">${isNext ? "다음" : "대기"}</span>
      </span>
      <small>효용 ${camera.utility.toFixed(4)} · EIG ${camera.expectedInformationGain.toFixed(4)}</small>
    </span>`;
}

function zoneCard(zone, view) {
  const isSelected = selectedZoneId === zone.zoneId;
  const hasCandidate = (zone.summary?.candidateCount ?? 0) > 0;
  return `
    <button
      class="zone-card"
      type="button"
      data-zone-id="${zone.zoneId}"
      aria-pressed="${isSelected}"
      aria-label="${zone.zoneId}구역 현재 존재확률 ${formatPercent(zone.probability)}"
      style="--probability-opacity: ${Math.max(0.2, zone.probability)}"
    >
      <span class="zone-card-header">
        <span><span class="zone-rank">우선순위 ${zone.rank}</span><h3>${zone.zoneId}구역</h3></span>
        <span class="status-badge ${hasCandidate ? "review" : "unknown"}">${hasCandidate ? "후보 있음" : "후보 없음"}</span>
      </span>
      <span class="probability-row">
        <strong class="probability-value">${formatPercent(zone.probability)}</strong>
        <span class="probability-caption">전체 상태 기준 posterior</span>
      </span>
      <span class="probability-track" aria-hidden="true">
        <span class="probability-fill" style="--probability-width: ${formatPercent(zone.probability)}"></span>
      </span>
      <span class="camera-grid">
        ${zone.cameras.map((camera) => cameraCell(camera, view.nextCameraId)).join("")}
      </span>
      <span class="zone-meta">
        <span>후보 ${zone.summary?.candidateCount ?? 0}건</span>
        <span>Top 후보 ${zone.summary?.topCandidateMatchProbability ? formatPercent(zone.summary.topCandidateMatchProbability) : "없음"}</span>
      </span>
    </button>`;
}

function candidateRows(view) {
  if (view.candidateAssessments.length === 0) {
    return '<tr><td colspan="7">현재 시나리오에는 등록된 후보가 없습니다.</td></tr>';
  }
  return view.candidateAssessments
    .map(
      (candidate) => `
        <tr>
          <td class="mono">${escapeHtml(candidate.eventId)}</td>
          <td>${candidate.zoneId}구역</td>
          <td class="mono">${escapeHtml(candidate.cameraId)}</td>
          <td class="candidate-score">${formatPercent(candidate.matchProbability)}</td>
          <td>${candidate.likelihoodRatio.toFixed(2)}</td>
          <td>${escapeHtml(candidate.priorityBand)}</td>
          <td>${candidate.usedForZoneUpdate ? "반영" : "미반영"}</td>
        </tr>`,
    )
    .join("");
}

function render(view) {
  const nextCamera = view.rankedCameras[0];
  const coverageLabel = view.relativeCoverageSet.map((zoneId) => `${zoneId}구역`).join(" → ");
  app.innerHTML = `
    <div class="app-shell">
      <aside class="sidebar" aria-label="AI Worker 메뉴">
        <div class="brand">
          <span class="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 24 24" role="img"><path d="M2.5 12s3.6-6 9.5-6 9.5 6 9.5 6-3.6 6-9.5 6-9.5-6-9.5-6Zm9.5 3.2a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.4Z" fill="currentColor"/></svg>
            <span>EyesOnU</span>
          </span>
          <small>AI Worker 검증 콘솔</small>
        </div>
        <nav class="sidebar-nav" aria-label="주요 메뉴">
          <button class="nav-item active" type="button" aria-current="page">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 13h6V4H4v9Zm0 7h6v-5H4v5Zm10 0h6V11h-6v9Zm0-16v5h6V4h-6Z" fill="currentColor"/></svg>
            <span>구역 확률</span>
          </button>
        </nav>
        <div class="sidebar-footer">연결 사전준비 · 외부 전송 차단</div>
      </aside>
      <div class="app-content">
        <header class="topbar">
          <h1>실종자 탐색 구역 우선순위</h1>
          <div class="topbar-actions">
            <span class="system-time">CASE ${escapeHtml(view.caseId)}</span>
            <span class="status-badge mock">Mock 고정</span>
          </div>
        </header>
        <main id="main-content" class="page">
          <div class="page-heading">
            <div>
              <span class="eyebrow">AI WORKER · REVISION ${view.routingRevision}</span>
              <h2>구역 posterior와 다음 분석 카메라</h2>
              <p>${escapeHtml(view.mockMeta.scenarioDescription)}. 중앙 서버와 Jetson에는 아무 요청도 보내지 않습니다.</p>
            </div>
            <label>
              <span class="screen-reader-status">검증 시나리오</span>
              <select id="scenario-select" class="scenario-select">
                ${scenarioOptions.map((option) => `<option value="${option.value}"${selectedScenario === option.value ? " selected" : ""}>${escapeHtml(option.label)}</option>`).join("")}
              </select>
            </label>
          </div>
          <section class="summary-grid" aria-label="확률 요약">
            <article class="summary-card"><span class="eyebrow">최우선 구역</span><strong>${view.mostLikelyZoneId}구역 · ${formatPercent(view.mostLikelyZoneProbability)}</strong><p>전체 6상태 posterior 중 최댓값</p></article>
            <article class="summary-card"><span class="eyebrow">다음 분석 카메라</span><strong class="mono">${escapeHtml(view.nextCameraId)}</strong><p>효용 ${nextCamera.utility.toFixed(4)} · EIG ${nextCamera.expectedInformationGain.toFixed(4)}</p></article>
            <article class="summary-card"><span class="eyebrow">관할 밖 / 미확인</span><strong>${formatPercent(view.outsideProbability)} / ${formatPercent(view.unknownProbability)}</strong><p>네 구역에 억지 배분하지 않는 별도 상태</p></article>
            <article class="summary-card"><span class="eyebrow">불확실성 지수</span><strong>${formatPercent(view.uncertaintyIndex)}</strong><p>자연로그 entropy ÷ ln(6), 낮을수록 판단 집중</p></article>
          </section>
          <div class="dashboard-grid">
            <section class="panel" aria-labelledby="zone-map-title">
              <div class="section-heading">
                <div><h2 id="zone-map-title">4개 구역 확률 지도</h2><p>실제 배치와 같은 2×2 순서를 유지합니다.</p></div>
                <span class="status-badge ${statusClass(view.candidatePoolStatus)}">${candidateStatusLabel(view.candidatePoolStatus)}</span>
              </div>
              <div class="zone-grid">${view.zones.map((zone) => zoneCard(zone, view)).join("")}</div>
            </section>
            <div class="side-stack">
              <section class="panel" aria-labelledby="priority-title">
                <div class="section-heading"><div><h2 id="priority-title">카메라 분석 우선순위</h2><p>${policyDisplayName(view.cameraSelectionPolicy)}</p></div></div>
                <ol class="priority-list">
                  ${view.rankedCameras.slice(0, 6).map((camera, index) => `<li><span class="priority-rank">${index + 1}</span><span><strong class="mono">${escapeHtml(camera.cameraId)}</strong><br><span class="label">${camera.zoneId}구역 · 운영계수 ${camera.operationalFactor.toFixed(2)}</span></span><strong>${camera.utility.toFixed(4)}</strong></li>`).join("")}
                </ol>
                <div class="notice"><strong>관할 내 상대 80% 탐색 집합</strong><span>${coverageLabel}. outside·unknown을 제외한 관할 내 질량의 우선순위 표현이며 탐지 보장률이 아닙니다.</span></div>
              </section>
              <section class="panel" aria-labelledby="decision-title">
                <div class="section-heading"><div><h2 id="decision-title">관리자 로컬 판단</h2><p>화면 검증용 상태만 바뀌며 외부 전송은 차단됩니다.</p></div></div>
                <div class="decision-list">
                  <button class="decision-option confirm${localDecision === "confirm" ? " selected" : ""}" data-decision="confirm" type="button">후보 확정</button>
                  <button class="decision-option review${localDecision === "review" ? " selected" : ""}" data-decision="review" type="button">검토 필요</button>
                  <button class="decision-option reject${localDecision === "reject" ? " selected" : ""}" data-decision="reject" type="button">후보 제외</button>
                </div>
                <button class="dispatch-button" type="button" disabled>연결 비활성 · Jetson 전환 불가</button>
                <div class="notice"><strong>사람이 최종 판단</strong><span>모델은 우선순위와 근거를 제공하며 자동 일치는 허용하지 않습니다.</span></div>
              </section>
            </div>
          </div>
          <section class="panel full-width" aria-labelledby="candidate-title">
            <div class="section-heading"><div><h2 id="candidate-title">후보 근거</h2><p>후보 확률과 구역 존재확률은 서로 다른 값입니다.</p></div><span class="status-badge mock">모의 증거</span></div>
            <div class="table-scroll">
              <table class="data-table">
                <caption>AI Worker 후보 근거 목록</caption>
                <thead><tr><th>이벤트</th><th>구역</th><th>카메라</th><th>동일인 확률</th><th>Likelihood ratio</th><th>우선 등급</th><th>구역 갱신</th></tr></thead>
                <tbody>${candidateRows(view)}</tbody>
              </table>
            </div>
          </section>
          <section class="panel full-width" aria-labelledby="experiment-title">
            <div class="section-heading"><div><h2 id="experiment-title">정책 선택 근거</h2><p>Selection point estimate와 별도 sealed replay 신뢰구간을 함께 확인했습니다.</p></div><span class="status-badge ready">기존 정책 유지</span></div>
            <div class="experiment-grid">
              <div><span class="eyebrow">런타임 확정 정책</span><strong>${policyExperiment.runtimePolicy}</strong><p>Hybrid는 통계적 승격 기준 미충족</p></div>
              <div><span class="eyebrow">Sealed 해결률</span><strong>${formatPercent(policyExperiment.deployed.resolvedWithinBudgetRate, 2)}</strong><p>${policyExperiment.sealedEpisodes.toLocaleString("ko-KR")}회 proxy replay, 예산 내 해결</p></div>
              <div><span class="eyebrow">Sealed Top-1</span><strong>${formatPercent(policyExperiment.deployed.finalTop1Accuracy, 2)}</strong><p>모의 4구역 camera-selection 지표</p></div>
              <div><span class="eyebrow">Hybrid 해결률 차이</span><strong>+${formatPercent(policyExperiment.pairedResolvedDelta95.delta, 3)}p</strong><p>95% CI ${formatPercent(policyExperiment.pairedResolvedDelta95.lower, 3)}p ~ +${formatPercent(policyExperiment.pairedResolvedDelta95.upper, 3)}p, 0 포함</p></div>
            </div>
          </section>
          <p class="method-note">이 화면의 숫자는 API 스키마와 동일한 deterministic mock입니다. 실제 16카메라 운영 확률은 동기화된 이동·관측 로그로 재보정한 뒤에만 교체할 수 있습니다.</p>
          <div class="screen-reader-status" aria-live="polite">현재 ${escapeHtml(view.mockMeta.scenarioLabel)}, 선택 구역 ${selectedZoneId}구역, 로컬 판단 ${localDecision}</div>
        </main>
      </div>
    </div>`;
  bindInteractions();
}

function bindInteractions() {
  document.querySelector("#scenario-select")?.addEventListener("change", async (event) => {
    selectedScenario = event.target.value;
    const response = await loadMockScenario(selectedScenario);
    const view = buildDashboardView(response);
    selectedZoneId = view.mostLikelyZoneId;
    render(view);
  });
  document.querySelectorAll("[data-zone-id]").forEach((button) => {
    button.addEventListener("click", async () => {
      selectedZoneId = Number(button.dataset.zoneId);
      render(buildDashboardView(await loadMockScenario(selectedScenario)));
    });
  });
  document.querySelectorAll("[data-decision]").forEach((button) => {
    button.addEventListener("click", async () => {
      localDecision = button.dataset.decision;
      render(buildDashboardView(await loadMockScenario(selectedScenario)));
    });
  });
}

loadMockScenario(selectedScenario)
  .then((response) => render(buildDashboardView(response)))
  .catch((error) => {
    app.innerHTML = `<main class="showcase-page"><div class="notice"><strong>화면 초기화 실패</strong><span>${escapeHtml(error.message)}</span></div></main>`;
  });
