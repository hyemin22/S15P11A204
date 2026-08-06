import { createApp, nextTick } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const {
  fetchAdminCandidatesMock,
  listCamerasMock,
  listCasesMock,
  routeQuery,
  routerPushMock
} = vi.hoisted(() => ({
  fetchAdminCandidatesMock: vi.fn(),
  listCamerasMock: vi.fn(),
  listCasesMock: vi.fn(),
  routeQuery: {},
  routerPushMock: vi.fn()
}));

vi.mock("../api/candidateApi", () => ({ fetchAdminCandidates: fetchAdminCandidatesMock }));
vi.mock("../api/cameraApi", () => ({ listCameras: listCamerasMock }));
vi.mock("../api/caseApi", () => ({ listCases: listCasesMock }));
vi.mock("vue-router", () => ({
  useRoute: () => ({ query: routeQuery }),
  useRouter: () => ({ push: routerPushMock })
}));

import CandidatesView from "./CandidatesView.vue";

const candidate = (overrides = {}) => ({
  id: 101,
  caseNumber: "EFU-CASE-7",
  sourceType: "REALTIME",
  cameraCode: "camera-01",
  cameraName: "Camera 01",
  lastDetectedAt: "2026-08-06T01:00:00Z",
  trackId: "track-101",
  bestSimilarity: 0.91,
  reviewStatus: "PENDING",
  cropUrl: null,
  ...overrides
});

const candidateResult = (meta = {}) => ({
  rows: [candidate()],
  meta: {
    page: 0,
    size: 20,
    totalElements: 1,
    totalPages: 1,
    sort: "lastDetectedAt,desc",
    ...meta
  }
});

const paged = (data = []) => ({
  data,
  meta: {
    page: 0,
    size: 100,
    totalElements: data.length,
    totalPages: data.length ? 1 : 0
  }
});

const deferred = () => {
  let resolve;
  const promise = new Promise((resolvePromise) => { resolve = resolvePromise; });
  return { promise, resolve };
};

const casesResult = () => paged([{
  id: 7,
  caseNumber: "EFU-CASE-7",
  missingName: "홍길동"
}]);

const cameraRows = () => [
  { id: 2, cameraCode: "camera-02", cameraName: "" },
  { id: 1, cameraCode: "camera-01", cameraName: "Camera 01" }
];

const settle = async () => {
  for (let index = 0; index < 7; index += 1) {
    await Promise.resolve();
    await nextTick();
  }
};

const changeSelect = async (select, value) => {
  select.value = String(value);
  select.dispatchEvent(new Event("change", { bubbles: true }));
  await settle();
};

describe("CandidatesView", () => {
  let app;
  let root;

  const mount = () => {
    root = document.createElement("div");
    document.body.appendChild(root);
    app = createApp(CandidatesView);
    app.mount(root);
  };

  beforeEach(() => {
    vi.useFakeTimers();
    fetchAdminCandidatesMock.mockReset().mockResolvedValue(candidateResult());
    listCamerasMock.mockReset().mockResolvedValue(paged(cameraRows()));
    listCasesMock.mockReset().mockResolvedValue(casesResult());
    routerPushMock.mockReset();
    Object.keys(routeQuery).forEach((key) => delete routeQuery[key]);
  });

  afterEach(() => {
    app?.unmount();
    root?.remove();
    vi.clearAllTimers();
    vi.useRealTimers();
  });

  it("loads cameras by cameraCode and renders the all option followed by sorted labels", async () => {
    mount();
    await settle();

    expect(listCamerasMock).toHaveBeenCalledWith({
      page: 0,
      size: 100,
      sort: "cameraCode,asc"
    });
    const options = [...root.querySelector('select[name="cameraId"]').options]
      .map((option) => [option.value, option.textContent.trim()]);
    expect(options).toEqual([
      ["", "전체 카메라"],
      ["1", "Camera 01 (camera-01)"],
      ["2", "camera-02"]
    ]);
  });

  it("includes the selected camera database ID in the candidate request", async () => {
    mount();
    await settle();

    await changeSelect(root.querySelector('select[name="cameraId"]'), 2);

    expect(fetchAdminCandidatesMock).toHaveBeenLastCalledWith(expect.objectContaining({
      cameraId: "2",
      page: 0
    }));
  });

  it("omits cameraId after returning to all cameras", async () => {
    mount();
    await settle();

    const cameraSelect = root.querySelector('select[name="cameraId"]');
    await changeSelect(cameraSelect, 2);
    await changeSelect(cameraSelect, "");

    expect(fetchAdminCandidatesMock.mock.calls.at(-1)[0]).not.toHaveProperty("cameraId");
  });

  it("resets the current page before loading a newly selected camera", async () => {
    fetchAdminCandidatesMock.mockResolvedValue(candidateResult({
      totalElements: 21,
      totalPages: 2
    }));
    mount();
    await settle();

    root.querySelector(".pagination button:last-child").click();
    await settle();
    expect(fetchAdminCandidatesMock).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1 }));

    await changeSelect(root.querySelector('select[name="cameraId"]'), 2);
    expect(fetchAdminCandidatesMock).toHaveBeenLastCalledWith(expect.objectContaining({
      cameraId: "2",
      page: 0
    }));
  });

  it("combines camera filtering with case, source, review status, and page size", async () => {
    mount();
    await settle();

    root.querySelector(".case-picker-trigger").click();
    await nextTick();
    root.querySelectorAll(".case-picker-option")[1].click();
    await settle();

    const selects = root.querySelectorAll(".candidate-filter-bar select");
    await changeSelect(selects[0], "RECORDING_ANALYSIS");
    await changeSelect(selects[1], 2);
    await changeSelect(selects[2], "confirmed");
    await changeSelect(selects[3], 50);

    expect(fetchAdminCandidatesMock).toHaveBeenLastCalledWith({
      caseId: "7",
      sourceType: "RECORDING_ANALYSIS",
      cameraId: "2",
      reviewStatus: "CONFIRMED",
      page: 0,
      size: 50,
      sort: "lastDetectedAt,desc"
    });
  });

  it("keeps candidate loading available when the camera list request fails", async () => {
    listCamerasMock.mockRejectedValue(new Error("카메라 목록 조회 실패"));
    mount();
    await settle();

    expect(fetchAdminCandidatesMock).toHaveBeenCalledTimes(1);
    expect(root.textContent).toContain("EFU-CASE-7");
    expect(root.querySelector(".error-message")).toBeNull();
    expect([...root.querySelector('select[name="cameraId"]').options]
      .map((option) => option.textContent.trim())).toEqual(["전체 카메라"]);
  });

  it("keeps cameraId during polling and clears the timer on unmount", async () => {
    mount();
    await settle();
    await changeSelect(root.querySelector('select[name="cameraId"]'), 2);
    const callsBeforePolling = fetchAdminCandidatesMock.mock.calls.length;

    await vi.advanceTimersByTimeAsync(5_000);
    await settle();
    expect(fetchAdminCandidatesMock).toHaveBeenCalledTimes(callsBeforePolling + 1);
    expect(fetchAdminCandidatesMock).toHaveBeenLastCalledWith(expect.objectContaining({ cameraId: "2" }));

    app.unmount();
    app = null;
    await vi.advanceTimersByTimeAsync(5_000);
    expect(fetchAdminCandidatesMock).toHaveBeenCalledTimes(callsBeforePolling + 1);
  });

  it("does not load candidates or start polling after unmounting during setup", async () => {
    const cameraRequest = deferred();
    listCamerasMock.mockReturnValue(cameraRequest.promise);
    mount();
    await settle();
    expect(fetchAdminCandidatesMock).not.toHaveBeenCalled();

    app.unmount();
    app = null;
    cameraRequest.resolve(paged(cameraRows()));
    await settle();
    await vi.advanceTimersByTimeAsync(5_000);

    expect(fetchAdminCandidatesMock).not.toHaveBeenCalled();
  });

  it("does not start polling after unmounting during the initial candidate request", async () => {
    const candidateRequest = deferred();
    fetchAdminCandidatesMock.mockReturnValue(candidateRequest.promise);
    mount();
    await settle();
    expect(fetchAdminCandidatesMock).toHaveBeenCalledTimes(1);

    app.unmount();
    app = null;
    candidateRequest.resolve(candidateResult());
    await settle();
    await vi.advanceTimersByTimeAsync(5_000);

    expect(fetchAdminCandidatesMock).toHaveBeenCalledTimes(1);
  });

  it("preserves card, table, and candidate detail navigation behavior", async () => {
    mount();
    await settle();

    root.querySelector(".candidate-card").click();
    expect(routerPushMock).toHaveBeenLastCalledWith("/admin/candidates/101");

    root.querySelector('button[aria-label="테이블 보기"]').click();
    await nextTick();
    root.querySelector(".case-table .ghost-button").click();
    expect(routerPushMock).toHaveBeenLastCalledWith("/admin/candidates/101");
  });
});
