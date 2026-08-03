# 녹화 AI Worker 연동 계약

## 1. 목적과 완료 범위

이 문서는 녹화영상 AI Worker가 EyesOnU Backend와 연동할 때 필요한 단일 계약 문서다. API만 구현해서는 연동이 끝나지 않는다. Worker는 RabbitMQ 작업 소비, Object Storage 입출력, Worker 인증, 중복·재시도 처리까지 함께 구현해야 한다.

Backend에는 다음 항목이 구현되어 있다.

- 녹화 분석 작업 생성 및 transactional outbox 기반 RabbitMQ 발행
- 작업 실행에 필요한 전체 snapshot 메시지
- Worker Key 인증과 Claim·Result·Fail API
- 결과 후보의 작업별 분리 저장과 결과 요청 멱등성
- 결과 이미지 경로·존재·형식 검증
- 실패 저장과 관리자 재시도 시 attempt 증가
- 관리자 후보 목록의 `REALTIME` 우선 정렬과 출처 필터

## 2. AI 팀이 준비할 항목

연동 전 Backend·인프라 담당자에게 다음 값을 전달받는다.

| 항목 | 설명 |
| --- | --- |
| Backend base URL | 예: `https://api.example.com` |
| Worker Key | 모든 내부 REST 요청의 `X-Worker-Key` 값 |
| RabbitMQ 접속 정보 | host, port, virtual host, username, password, TLS 설정 |
| Object Storage 접속 정보 | endpoint, bucket, access key, secret key, TLS 설정 |
| 녹화 파일 권한 | `recordingObjectKey` 읽기 |
| 결과 이미지 권한 | `analysis/analysis-{jobId}/attempt-{attempt}/` 아래 쓰기 |

Worker Key와 저장소 secret은 소스 코드·이미지·로그에 남기지 않고 실행 환경의 secret으로 주입한다.

## 3. 전체 처리 순서

1. `search.target.recording.queue`에서 메시지를 받는다.
2. `eventType`, `jobId`, `attempt`와 필수 필드를 검증한다.
3. Claim API를 호출한다.
4. Claim 응답의 `duplicate`가 `true`이면 메시지만 ACK하고 분석하지 않는다.
5. `recordingObjectKey`의 영상을 읽고 `searchStart`~`searchEnd` 범위를 분석한다.
6. 여러 프레임에서 검출된 동일 인물을 하나의 후보로 중복 제거한다.
7. 결과 frame·crop 이미지를 해당 job/attempt prefix에 업로드한다.
8. 후보 전체를 Result API 한 번으로 전송한다. 후보가 없어도 빈 배열을 전송한다.
9. Result API 성공 응답을 받은 뒤 RabbitMQ 메시지를 ACK한다.
10. 분석을 완료할 수 없는 업무 오류는 Fail API로 보고하고, 성공 응답 뒤 메시지를 ACK한다.

네트워크 오류나 Backend `5xx`처럼 결과 접수 여부를 알 수 없는 경우에는 같은 `resultId`와 같은 payload로 API를 재호출한다. 다른 payload로 바꾸어 보내지 않는다.

## 4. RabbitMQ 계약

| 구분 | 값 |
| --- | --- |
| exchange | `search.target.exchange` (`topic`, durable) |
| routing key | `search.target.recording.created` |
| queue | `search.target.recording.queue` (durable) |
| dead-letter exchange | `search.target.dlx` |
| dead-letter routing key | `search.target.recording.created.dlq` |
| dead-letter queue | `search.target.recording.queue.dlq` |

메시지는 persistent JSON이다. Backend outbox는 publisher confirm과 mandatory return을 확인한 뒤에만 발행 완료로 처리하므로 같은 `commandId`가 다시 전달될 수 있다. 전달은 exactly-once가 아니라 at-least-once로 취급한다.

```json
{
  "commandId": "57a3333d-f560-4e15-9870-7dadba9bd410",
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

시간은 ISO 8601로 전달하며 `searchStart`와 `searchEnd`는 UTC instant다. `exclusionPrompt`, 시간 범위, 검색 지역은 작업 조건에 따라 `null`일 수 있다. Worker는 모르는 추가 필드를 무시해 하위 호환성을 유지한다.

## 5. Worker REST 인증과 공통 응답

모든 API에 다음 헤더를 보낸다.

```http
X-Worker-Key: <issued-secret>
Content-Type: application/json
```

키가 없거나 다르면 `401 INVALID_WORKER_KEY`다. 성공 응답은 다음 envelope를 사용한다.

```json
{
  "timestamp": "2026-08-03T00:31:01Z",
  "data": {}
}
```

오류 응답은 다음 형식이다.

```json
{
  "timestamp": "2026-08-03T00:31:01Z",
  "status": 409,
  "code": "JOB_NOT_RUNNABLE",
  "message": "Recording analysis job cannot be claimed from status SUCCEEDED."
}
```

## 6. Claim API

```http
POST /api/v1/internal/recording-analysis-jobs/{jobId}/claim
```

요청 body는 없다.

```json
{
  "timestamp": "2026-08-03T00:31:01Z",
  "data": {
    "jobId": 42,
    "status": "RUNNING",
    "attempt": 1,
    "duplicate": false,
    "startedAt": "2026-08-03T00:31:01Z"
  }
}
```

- `QUEUED`이면 원자적으로 `RUNNING`으로 변경하고 `duplicate: false`를 반환한다.
- 이미 `RUNNING`이면 `200`, `duplicate: true`다. 중복 메시지로 보고 ACK만 한다.
- `SUCCEEDED`, `FAILED`, `CANCELLED`이면 `409 JOB_NOT_RUNNABLE`이다.
- 존재하지 않으면 `404 RESOURCE_NOT_FOUND`다.

## 7. Object Storage 계약

Worker는 메시지의 `recordingObjectKey`를 읽는다. 결과 이미지는 반드시 다음 prefix에 먼저 업로드한다.

```text
analysis/analysis-{jobId}/attempt-{attempt}/frames/<filename>.jpg
analysis/analysis-{jobId}/attempt-{attempt}/crops/<filename>.jpg
```

PNG도 허용한다. object key에는 역슬래시, `..`, 제어 문자를 사용할 수 없고 prefix 뒤에 실제 파일명이 있어야 한다. Backend는 Result API 처리 중 아래 항목을 확인한다.

- 현재 jobId와 attempt에 속한 frame/crop 경로인지
- 객체가 실제로 존재하고 크기가 0보다 큰지
- 허용 최대 크기를 넘지 않는지
- 확장자와 Content-Type이 JPEG 또는 PNG인지
- 파일 signature가 선언된 이미지 형식과 맞는지

권장 bucket policy는 녹화 prefix에 `GetObject`, 해당 분석 결과 prefix에 `PutObject`만 부여한다. Worker에는 삭제·목록·다른 작업 결과 읽기 권한을 주지 않는다. 현재 Worker 전용 presigned URL API는 없으므로 인프라에서 최소 권한 Object Storage 자격 증명을 별도로 발급해야 한다.

## 8. 후보 중복 제거 규칙

AI는 10프레임에 같은 한 사람이 반복 검출되더라도 Result payload에는 후보 하나만 넣는다. 한 요청 안에서 `trackId`는 유일해야 한다. 대표 frame/crop과 대표 시각·유사도를 선택하는 기준은 AI 내부 정책으로 유지하되, 재전송 시에는 선택 결과와 배열 순서까지 동일하게 유지한다.

Backend의 저장 범위는 다음과 같다.

- 실시간 후보: `REALTIME`, 사건+카메라 단위 dedupe scope
- 녹화 후보: `RECORDING_ANALYSIS`, job 단위 dedupe scope

따라서 같은 `trackId`라도 실시간과 녹화, 또는 서로 다른 녹화 job 사이에서는 합쳐지지 않는다.

## 9. Result API

```http
POST /api/v1/internal/recording-analysis-jobs/{jobId}/result
```

```json
{
  "resultId": "worker-a:42:1:success",
  "candidates": [
    {
      "trackId": "track-17",
      "detectedAt": "2026-08-03T09:10:11.123456+09:00",
      "similarity": 0.91,
      "frameObjectKey": "analysis/analysis-42/attempt-1/frames/track-17.jpg",
      "cropObjectKey": "analysis/analysis-42/attempt-1/crops/track-17.jpg",
      "boundingBox": {
        "x": 120,
        "y": 80,
        "width": 90,
        "height": 210
      }
    }
  ]
}
```

제약은 다음과 같다.

- `resultId`: Worker가 생성하는 255자 이하의 attempt별 고유 값
- `candidates`: 필수 배열, 0~1,000개
- `trackId`: 요청 안에서 유일, 100자 이하
- `detectedAt`: microsecond를 허용하는 ISO 8601 offset date-time
- `similarity`: 0.0~1.0
- `frameObjectKey`, `cropObjectKey`: 500자 이하
- bounding box: `x`, `y`는 0 이상, `width`, `height`는 1 이상

후보가 없을 때도 다음 요청을 보내야 한다.

```json
{
  "resultId": "worker-a:42:1:empty",
  "candidates": []
}
```

성공하면 후보 저장과 작업의 `SUCCEEDED` 변경이 한 트랜잭션으로 커밋된다.

```json
{
  "timestamp": "2026-08-03T00:40:00Z",
  "data": {
    "jobId": 42,
    "resultId": "worker-a:42:1:success",
    "status": "SUCCEEDED",
    "candidateCount": 1,
    "candidateIds": [301],
    "duplicate": false,
    "completedAt": "2026-08-03T00:40:00Z"
  }
}
```

## 10. Fail API

```http
POST /api/v1/internal/recording-analysis-jobs/{jobId}/fail
```

```json
{
  "resultId": "worker-a:42:1:failure",
  "errorCode": "MODEL_INFERENCE_FAILED",
  "errorMessage": "GPU out of memory"
}
```

- `resultId`: 255자 이하
- `errorCode`: 100자 이하의 안정적인 기계 판독 코드
- `errorMessage`: 선택 값, 1,000자 이하, secret·전체 stack trace를 포함하지 않는다.

성공하면 오류와 attempt 결과가 저장되고 작업은 `FAILED`가 된다. 같은 `resultId`와 같은 payload의 재전송은 `duplicate: true`로 성공한다.

## 11. 멱등성·충돌·재시도 정책

각 attempt에는 Result 또는 Fail 중 하나의 terminal 결과만 등록할 수 있다.

| 상황 | Worker 처리 |
| --- | --- |
| 같은 resultId와 같은 payload 재전송 | `200`, `duplicate: true`; ACK |
| 같은 attempt에 다른 payload 전송 | `409 RESULT_ID_CONFLICT`; ACK 후 운영 알림 |
| RUNNING이 아닌 작업에 Result/Fail | `409 JOB_NOT_RUNNABLE`; ACK 후 운영 알림 |
| 결과 payload에 같은 trackId 반복 | `400 DUPLICATE_TRACK_ID`; payload 수정 전 ACK하지 않음 |
| 다른 job/attempt 이미지 경로 | `400 INVALID_UPLOAD_OBJECT_KEY`; 올바른 prefix로 다시 업로드 |
| 이미지 없음·형식 오류 | `422 STORAGE_OBJECT_*`; 업로드를 확인한 뒤 같은 payload 재시도 |
| 저장소 또는 Backend 일시 장애 | `503`; 같은 resultId·payload로 지수 backoff 재시도 |

관리자 재시도는 `FAILED` 작업만 가능하다. Backend가 `retryCount`를 증가시키고 새 메시지를 발행하며 메시지의 `attempt`는 이전보다 1 증가한다. Worker는 새 attempt의 이미지 prefix와 새 resultId를 사용해야 한다. 이전 attempt의 결과를 새 attempt에 재사용하지 않는다.

프로세스가 Claim 후 비정상 종료하면 가능한 경우 Fail API를 호출한다. 현재 Claim에는 heartbeat/lease 자동 회수가 없으므로 `RUNNING` 상태에서 Worker가 사라진 경우 운영자 확인이 필요하다.

## 12. AI Worker 구현 체크리스트

- [ ] durable queue를 manual ACK 방식으로 소비한다.
- [ ] 한 GPU slot당 처리량에 맞게 prefetch를 제한한다.
- [ ] Claim 성공 전에는 영상 분석을 시작하지 않는다.
- [ ] `duplicate: true` Claim은 분석하지 않고 ACK한다.
- [ ] `searchStart`~`searchEnd` 구간과 similarity threshold를 적용한다.
- [ ] 동일 인물을 frame 단위 결과가 아닌 후보 하나로 중복 제거한다.
- [ ] jobId/attempt별 frame·crop prefix를 지킨다.
- [ ] 이미지 업로드 완료를 확인한 다음 Result API를 호출한다.
- [ ] 후보가 0명이어도 빈 배열 Result를 보낸다.
- [ ] API 재전송 시 resultId, payload, 후보 배열 순서를 유지한다.
- [ ] 복구할 수 없는 분석 오류는 Fail API로 보고한다.
- [ ] API 성공 뒤에만 RabbitMQ 메시지를 ACK한다.
- [ ] Worker Key와 RabbitMQ·Storage secret을 로그에 남기지 않는다.

## 13. 연동 확인 시나리오

1. 후보 1개 이상인 정상 작업이 `SUCCEEDED`가 되는지 확인한다.
2. `candidates: []` 작업도 `SUCCEEDED`가 되는지 확인한다.
3. 같은 Result 요청을 두 번 보내 두 번째 응답이 `duplicate: true`인지 확인한다.
4. 같은 attempt에 다른 payload를 보내 `RESULT_ID_CONFLICT`인지 확인한다.
5. 다른 job 또는 attempt prefix의 이미지가 거부되는지 확인한다.
6. Fail 이후 관리자 재시도로 `attempt`가 증가한 새 메시지가 오는지 확인한다.
7. 같은 `trackId`의 실시간 후보와 녹화 후보가 별개로 보이고 실시간 후보가 상단에 노출되는지 확인한다.
