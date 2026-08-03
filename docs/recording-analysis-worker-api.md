# 녹화 분석 Worker API 명세

이 문서는 Backend와 녹화 분석 AI Worker 사이에서 현재 구현된 REST API와 RabbitMQ 작업 메시지를 정의한다. 모든 REST 요청은 `X-Worker-Key` 헤더를 포함해야 한다.

## RabbitMQ 작업 메시지

- exchange: `search.target.exchange`
- routing key: `search.target.recording.created`
- queue: `search.target.recording.queue`

```json
{
  "commandId": "01K1...",
  "eventType": "RECORDING_ANALYSIS_JOB_CREATED",
  "jobId": 42,
  "caseId": 7,
  "recordingId": 15,
  "cameraId": 3,
  "cameraCode": "CAM-003",
  "cameraName": "정문",
  "recordingObjectKey": "recordings/CAM-003/2026/08/03/video.mp4",
  "prompt": "a man wearing a black short sleeve top and black pants",
  "exclusionPrompt": null,
  "similarityThreshold": 0.72,
  "searchStart": "2026-08-03T00:00:00Z",
  "searchEnd": "2026-08-03T00:30:00Z",
  "searchArea": "서울시 강남구",
  "attempt": 1,
  "occurredAt": "2026-08-03T00:31:00Z"
}
```

`commandId`는 메시지 중복 판별에 사용한다. `attempt`는 최초 실행이 1이며 관리자 재시도마다 증가한다.

## 작업 선점

`POST /api/v1/internal/recording-analysis-jobs/{jobId}/claim`

- `QUEUED` 작업을 `RUNNING`으로 변경한다.
- 같은 작업이 이미 `RUNNING`이면 성공 응답과 `duplicate: true`를 반환한다.
- 종료된 작업은 `409 JOB_NOT_RUNNABLE`을 반환한다.

## 결과 일괄 등록

`POST /api/v1/internal/recording-analysis-jobs/{jobId}/result`

```json
{
  "resultId": "worker-a:42:1",
  "candidates": [
    {
      "trackId": "track-17",
      "detectedAt": "2026-08-03T09:10:11.123456+09:00",
      "similarity": 0.91,
      "frameObjectKey": "analysis/analysis-42/attempt-1/frames/track-17.jpg",
      "cropObjectKey": "analysis/analysis-42/attempt-1/crops/track-17.jpg",
      "boundingBox": { "x": 120, "y": 80, "width": 90, "height": 210 }
    }
  ]
}
```

- AI가 여러 프레임의 동일 인물을 하나의 후보로 중복 제거한 뒤 전송한다.
- 한 요청에서 `trackId`는 중복될 수 없으며 후보는 최대 1,000개다.
- 후보가 없으면 `candidates: []`로 전송하며 작업은 정상적으로 `SUCCEEDED`가 된다.
- 동일 `resultId`와 동일 payload의 재전송은 성공하고 `duplicate: true`를 반환한다.
- 이미 접수된 attempt에 다른 payload를 전송하면 `409 RESULT_ID_CONFLICT`를 반환한다.
- 후보와 작업 상태 변경은 하나의 트랜잭션으로 처리한다.

## 실패 보고

`POST /api/v1/internal/recording-analysis-jobs/{jobId}/fail`

```json
{
  "resultId": "worker-a:42:1:failure",
  "errorCode": "MODEL_INFERENCE_FAILED",
  "errorMessage": "GPU out of memory"
}
```

실패가 접수되면 작업은 `FAILED`가 된다. 관리자가 재시도하면 `retryCount`와 다음 메시지의 `attempt`가 증가하며 작업 메시지가 다시 발행된다.

## Object Storage 규칙

결과 이미지 key는 현재 작업과 attempt의 아래 경로에 있어야 한다.

- frame: `analysis/analysis-{jobId}/attempt-{attempt}/frames/...`
- crop: `analysis/analysis-{jobId}/attempt-{attempt}/crops/...`

Backend는 경로 소유권, 객체 존재 여부, 크기, 확장자·MIME type과 이미지 signature를 검증한다. Worker 자격 증명에는 녹화 원본 읽기와 위 결과 prefix 쓰기만 허용한다.

## 후보 조회

관리자 후보 목록은 `sourceType=REALTIME|RECORDING_ANALYSIS` 필터를 지원한다. 필터가 없으면 `REALTIME` 후보가 항상 먼저 오고 각 그룹 안에서 요청한 최신순·유사도순 정렬을 적용한다. 서로 다른 녹화 작업은 별도 dedupe scope를 사용한다.
