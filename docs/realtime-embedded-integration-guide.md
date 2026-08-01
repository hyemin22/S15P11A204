# RabbitMQ 작업 연동 안내서

이 문서는 Backend API가 Jetson Orin Nano와 AI Worker에 서로 다른 RabbitMQ 작업을 등록하고, 각 실행 주체가 상태와 후보 결과를 다시 RabbitMQ로 전달하는 **목표 계약**을 정의합니다.

> 현재 `dev` 브랜치에는 `search.target.exchange`의 변경 알림과 Jetson용 REST 조회·후보 등록 API만 구현되어 있습니다. 이 문서의 `eyesonu.*` 리소스, AI Worker 작업 큐, 결과 큐, outbox와 소비자는 아직 구현되지 않은 변경 계획입니다.

## 1. 최종 결정

| 구분 | Jetson Orin Nano | AI Worker |
|---|---|---|
| 역할 | 지정된 카메라의 실시간 스트림을 계속 탐색 | 지정된 녹화 파일을 끝이 있는 배치 작업으로 분석 |
| 작업 단위 | `사건 1건 + 카메라 1대`의 실시간 탐색 할당 | `analysis_jobs 1건 + 녹화본 1건 + 검색 조건 1건` |
| 작업 큐 | Jetson 장치별 전용 큐 | 같은 종류의 Worker가 경쟁 소비하는 공용 큐 |
| 주요 명령 | `JETSON_REALTIME_SEARCH_UPSERT`, `JETSON_REALTIME_SEARCH_STOP` | `AI_RECORDING_ANALYZE`, `AI_CLIP_GENERATE` |
| 주요 응답 | 설정 적용 상태, 실행 상태, 실시간 후보 | 시작·진행률·완료·실패, 녹화 후보, 클립 결과 |
| ACK 기준 | 할당을 로컬에 내구성 있게 반영한 직후 | terminal intent 등록 후 최종 결과 이벤트를 publisher confirm으로 발행한 직후 |
| 파일 전송 | 이미지·영상은 Object Storage에 먼저 업로드하고 object key만 발행 | 동일 |
| 복구 경로 | 전체 검색 대상 REST 스냅샷을 주기적으로 재조정 | DB의 `analysis_jobs`와 RabbitMQ 재전달·재시도 |

다음 정책을 v1의 기본값으로 정합니다.

- Jetson 작업은 사건 전체 알림이 아니라 `(caseId, cameraId)`별 할당입니다. 카메라 하나의 장애나 재배정이 다른 카메라 작업에 영향을 주지 않습니다.
- 시작과 조건 수정은 항상 최신 전체 스냅샷을 담은 `UPSERT`로 보냅니다. 부분 수정 메시지는 사용하지 않습니다.
- 후보 한 건이 발견되어도 실시간 탐색을 자동 종료하지 않습니다. 사건 상태와 검색 실행 상태를 분리하고, 명시적인 `STOP` 또는 `validUntil` 도달만 탐색을 종료합니다.
- AI 녹화 분석은 녹화본 하나와 검색 조건 하나당 `analysis_jobs` 행 하나, RabbitMQ 작업 하나를 생성합니다.
- RabbitMQ의 `reply-to`를 이용한 장기 RPC는 사용하지 않습니다. 명령과 결과 이벤트는 서로 독립적으로 저장·재시도합니다.
- 현재 별도 Jetson 엔터티가 없으므로 v1에서는 `미디어 서버 1대 = Jetson 1대`를 전제로 합니다. 다만 routing에 쓰는 `jetsonId`는 원본 `media_servers.server_code`가 아니라 장치 프로비저닝 때 저장한 별도 canonical ID를 사용합니다. 한 미디어 서버에 여러 Jetson이 붙으면 `jetson_devices`와 카메라 배정 테이블을 추가해야 합니다.

## 2. 전체 흐름

```mermaid
flowchart LR
    B["Backend API"] --> O["DB Transaction + Outbox"]
    O --> T["eyesonu.task.exchange"]
    T --> JQ["Jetson별 전용 Task Queue"]
    T --> AQ["AI Worker 공용 Task Queue"]
    JQ --> J["Jetson Orin Nano"]
    AQ --> A["AI Worker"]
    J --> S["MinIO / S3"]
    A --> S
    J --> R["eyesonu.result.exchange"]
    A --> R
    R --> JRQ["Backend Jetson Result Queue"]
    R --> ARQ["Backend AI Result Queue"]
    JRQ --> B
    ARQ --> B
```

실시간 후보와 녹화 후보의 저장 형식은 가능한 한 하나의 표준 후보 이벤트로 맞춥니다. 다만 Backend는 발행 주체를 다르게 검증합니다.

- Jetson 결과: RabbitMQ 계정의 `jetsonId`와 미디어 서버·카메라 소유 관계를 검증합니다.
- AI Worker 결과: `jobId`, `attempt`, 작업에 저장된 사건·녹화본·검색 조건 스냅샷을 검증합니다.

## 3. RabbitMQ 리소스

### 3.1 Exchange

| 이름 | 타입 | 발행 주체 | 용도 |
|---|---|---|---|
| `eyesonu.task.exchange` | `topic` | Backend API | Jetson과 AI Worker 작업·제어 명령 |
| `eyesonu.result.exchange` | `topic` | Jetson, AI Worker | 상태·진행률·후보·완료·실패 결과 |
| `eyesonu.dlx.exchange` | `topic` | RabbitMQ | 최대 재시도를 넘긴 메시지 격리 |

모든 Exchange와 Queue는 durable, 작업·결과 메시지는 persistent로 선언합니다. 운영 환경의 중요 Queue는 quorum queue를 권장합니다.

### 3.2 Queue와 Routing key

| 소비자 | Queue | Binding routing key | 소비 방식 |
|---|---|---|---|
| 특정 Jetson | `eyesonu.jetson.{jetsonId}.task.q` | `task.jetson.{jetsonId}.#` | 장치별 1개, `x-single-active-consumer=true` |
| 녹화 분석 Worker | `eyesonu.ai.recording-analysis.task.q` | `task.ai.recording.execute.v1` | Worker 간 경쟁 소비, GPU 슬롯당 prefetch 1 |
| 클립 생성 Worker | `eyesonu.ai.clip-generation.task.q` | `task.ai.clip.execute.v1` | Worker 간 경쟁 소비 |
| 특정 AI Worker 제어 | `eyesonu.ai.{workerId}.control.q` | `control.ai.{workerId}.#` | 실행 중인 작업의 대상 지정 취소 |
| Backend Jetson 결과 소비자 | `eyesonu.backend.jetson.result.q` | `result.jetson.#` | Backend 인스턴스 간 경쟁 소비 |
| Backend AI 결과 소비자 | `eyesonu.backend.ai.result.q` | `result.ai.#` | Backend 인스턴스 간 경쟁 소비 |

주요 routing key는 다음과 같습니다.

```text
task.jetson.{jetsonId}.realtime.upsert.v1
task.jetson.{jetsonId}.realtime.stop.v1

task.ai.recording.execute.v1
task.ai.clip.execute.v1
control.ai.{workerId}.cancel.v1

result.jetson.{jetsonId}.command.v1
result.jetson.{jetsonId}.progress.v1
result.jetson.{jetsonId}.candidate.v1

result.ai.{workerId}.status.v1
result.ai.{workerId}.progress.v1
result.ai.{workerId}.candidate.v1
```

`jetsonId`와 `workerId`는 `[a-z0-9][a-z0-9-]{0,62}`를 만족하는 불변 canonical ID입니다. 원본 서버 코드를 매번 소문자 변환해 routing key를 만들지 않고, 프로비저닝 시 충돌 검사를 거쳐 별도 저장합니다. Queue 생성과 권한 부여는 장치가 아니라 운영 배포 과정에서 수행합니다.

각 Task Queue와 Backend Result Queue에는 같은 이름 뒤에 `.retry.5s`, `.retry.30s`, `.retry.5m`, `.dlq`를 붙인 대응 Queue를 둡니다. 예를 들어 녹화 분석 DLQ는 `eyesonu.ai.recording-analysis.task.q.dlq`, AI 결과 DLQ는 `eyesonu.backend.ai.result.q.dlq`입니다.

Jetson 전용 Queue가 필요한 이유는 RabbitMQ의 Queue가 기본적으로 경쟁 소비 방식이기 때문입니다. 여러 Jetson이 기존 `search.target.realtime.queue` 하나를 함께 소비하면 메시지 한 건이 필요한 모든 장치가 아니라 한 장치에만 전달됩니다.

## 4. 공통 메시지 Envelope

모든 작업과 결과는 다음 Envelope를 사용합니다.

```json
{
  "schemaVersion": "1.0",
  "messageId": "da4ef53e-27bf-4c2a-bf51-0db259a1dcda",
  "messageType": "MESSAGE_TYPE",
  "jobId": "logical-job-id",
  "attempt": 1,
  "correlationId": "90919533-dc2c-4da9-a8d8-1e369726d7fe",
  "causationId": null,
  "producer": {
    "type": "BACKEND",
    "id": "backend-api"
  },
  "createdAt": "2026-08-01T10:00:00Z",
  "expiresAt": null,
  "traceId": "21e59f619ced4bd4b2c5332a6719f178",
  "payload": {}
}
```

| 필드 | 타입 | 규칙 |
|---|---|---|
| `schemaVersion` | string | 최초 `1.0`; 호환되지 않는 변경은 `.v2` routing key와 새 Queue 사용 |
| `messageId` | UUID string | 발행 메시지 식별자이자 소비자의 중복 처리 키 |
| `messageType` | string | 아래에 정의한 명령 또는 결과 종류 |
| `jobId` | string | 논리 작업 ID; Jetson 할당 또는 `analysis_jobs.id`를 문자열로 표현 |
| `attempt` | integer | 최초 1; 자동·관리 재실행으로 새 실행 시도를 만들 때 증가. 단순 transport 재전달 때는 바꾸지 않음 |
| `correlationId` | string | 같은 업무 흐름의 작업·응답을 연결하는 ID |
| `causationId` | string/null | 결과를 유발한 명령의 `messageId`; 최초 명령은 `null` |
| `producer` | object | 발행 구성요소 종류와 인증된 식별자 |
| `createdAt` | datetime | UTC RFC 3339 |
| `expiresAt` | datetime/null | 대기열에서 늦게 도착하면 실행할 수 없는 명령의 만료 시각 |
| `traceId` | string | 로그·분산 추적용 ID |
| `payload` | object | 메시지 종류별 업무 데이터 |

AMQP property도 JSON Envelope와 같은 값으로 설정합니다.

```text
content_type   = application/json
content_encoding = utf-8
delivery_mode  = 2
message_id     = messageId
correlation_id = correlationId
type           = messageType
user_id        = 인증된 AMQP 계정 ID
```

본문을 계약의 최종 기준으로 사용하고, AMQP header만 보고 업무 처리를 결정하지 않습니다. 한 메시지는 256 KiB 이하로 제한하고 이미지·영상·임베딩 배열 같은 큰 데이터는 포함하지 않습니다.

`detectedAt`, `gateClosedAt`, `stoppedAt` 비교를 위해 Backend, Jetson, AI Worker의 시계는 NTP/chrony로 동기화하고 모두 UTC로 전송합니다. Backend는 별도 `receivedAt`도 기록하며, 운영 허용치를 넘는 clock skew가 감지된 장치의 시간 경계 결과는 자동 확정하지 않고 격리·경보합니다.

## 5. Jetson Orin Nano 작업

### 5.1 작업 수명 주기

```text
UPSERT 또는 STOP 수신
 → messageId 중복 검사
 → 대상 jetsonId와 schemaVersion 검증
 → assignmentRevision 비교
 → desiredRevision과 명령을 로컬 inbox/설정 저장소에 원자적으로 반영
 → UPSERT와 STOP 모두 신규 추론·후보 발행 gate를 닫고 gateClosedAt 기록
 → JETSON_COMMAND_STATUS(ACCEPTED)를 로컬 outbox에 기록
 → RabbitMQ ACK
 → 실제 카메라·모델 설정을 비동기로 적용
 → UPSERT 성공 시 appliedRevision=desiredRevision으로 바꾸고 gate를 다시 엶
 → JETSON_COMMAND_STATUS(APPLIED|STOPPED|APPLY_FAILED) 발행
 → retryable APPLY_FAILED는 로컬 scheduler가 같은 revision 적용을 재시도
 → 진행 상태와 후보 결과를 별도 이벤트로 발행
 → 더 높은 revision의 UPSERT 또는 STOP 적용
```

Jetson의 RabbitMQ 명령 ACK와 후보 발견은 관계가 없습니다. 후보가 한 건도 없을 수 있으므로 탐색 전체 기간 동안 원 명령을 unacked로 유지하면 안 됩니다.

명령을 로컬 durable storage에 기록하기 전의 디스크·연결 일시 오류는 ACK하지 않고 Task retry Queue로 보냅니다. 기록이 끝난 뒤의 적용 오류는 Broker redelivery가 아니라 Jetson의 내구성 있는 local retry가 책임집니다. 영구 validation 오류는 `REJECTED(retryable=false)`를 publisher confirm한 뒤 ACK합니다.

Jetson은 `desiredRevision`과 실제 추론에 쓰는 `appliedRevision`을 분리합니다. 첫 시작과 실행 중 조건 수정 모두 새 UPSERT를 `ACCEPTED`하는 순간 기존 pipeline의 추론·후보 gate를 일시 중지합니다. 적용에 성공한 경우에만 새 revision으로 gate를 열고, 실패하면 이전 pipeline 자원이 남아 있어도 후보를 만들지 않은 채 local retry합니다. 따라서 후보를 새 revision으로 잘못 표시하거나 Backend가 최신 revision 후보만 기다리는 동안 이전 설정 결과를 계속 보내는 일이 없습니다.

수정 명령을 Jetson이 받기 전까지 생성된 이전 `appliedRevision` 후보는 유실시키지 않습니다. Backend는 새 revision의 `ACCEPTED.gateClosedAt`을 저장하고, 바로 이전 revision의 `detectedAt <= gateClosedAt`인 in-flight 결과만 grace로 받아 late revision으로 표시합니다. 그 이후 이전 revision 후보는 거부·격리합니다. `ACCEPTED`가 오지 않는 전환 grace에는 운영 상한을 두고, 초과하면 장치를 stale로 경보하고 v2 스냅샷을 재조정합니다.

### 5.2 시작·수정 작업: `JETSON_REALTIME_SEARCH_UPSERT`

같은 `(caseId, cameraId)`의 조건을 수정할 때는 `jobId`를 유지하고 `assignmentRevision`을 1 증가시켜 전체 스냅샷을 다시 보냅니다.

```json
{
  "schemaVersion": "1.0",
  "messageId": "c2c8d8a0-0e85-4a29-9e34-9bd0f7a5a001",
  "messageType": "JETSON_REALTIME_SEARCH_UPSERT",
  "jobId": "realtime-101-2",
  "attempt": 1,
  "correlationId": "7e5564a5-9110-4bb7-9f84-ea64bc22433a",
  "causationId": null,
  "producer": {
    "type": "BACKEND",
    "id": "backend-api"
  },
  "createdAt": "2026-08-01T10:00:00Z",
  "expiresAt": "2026-08-01T10:05:00Z",
  "traceId": "21e59f619ced4bd4b2c5332a6719f178",
  "payload": {
    "target": {
      "jetsonId": "media-gangnam-01",
      "mediaServerCode": "MEDIA-GANGNAM-01"
    },
    "assignmentRevision": 7,
    "case": {
      "caseId": 101,
      "caseNumber": "EFU-0123456789ABCDEFGHJKMNPQRS"
    },
    "camera": {
      "cameraId": 2,
      "cameraCode": "CAM-001",
      "streamRef": "camera://CAM-001"
    },
    "validFrom": "2026-08-01T10:00:00Z",
    "validUntil": "2026-08-01T12:00:00Z",
    "searchConditions": [
      {
        "conditionId": 10,
        "prompt": "검은색 상의와 청바지를 입은 사람",
        "exclusionPrompt": "모자를 쓴 사람",
        "searchStart": "2026-08-01T09:00:00Z",
        "searchEnd": "2026-08-01T12:00:00Z",
        "searchArea": "강남역 주변",
        "similarityThreshold": 0.72,
        "referenceImageObjectKeys": []
      }
    ],
    "model": {
      "modelKey": "orin-dh",
      "modelVersion": "2026.08.1",
      "sampleFps": 5
    },
    "output": {
      "framePrefix": "frames/realtime/realtime-101-2/revision-7/{bootId}/",
      "cropPrefix": "crops/realtime/realtime-101-2/revision-7/{bootId}/"
    }
  }
}
```

필수 정보는 다음과 같습니다.

| 경로 | 용도 |
|---|---|
| `jobId` | `(사건, 카메라)` 실시간 할당의 안정적인 ID |
| `payload.target.jetsonId` | 메시지를 적용해야 하는 물리 장치 식별자 |
| `payload.assignmentRevision` | 오래된 업데이트·중지 명령을 무시하기 위한 단조 증가 정수 |
| `payload.case.caseId` | 후보 저장과 서버 검증의 사건 식별자 |
| `payload.camera.cameraId` | 서버 내부 카메라 식별자 |
| `payload.camera.cameraCode` | 후보 결과에 사용하는 외부 카메라 식별자 |
| `payload.camera.streamRef` | Jetson 로컬의 스트림 설정 참조; 비밀번호가 든 RTSP URL은 금지 |
| `payload.validFrom`, `validUntil` | 실시간 할당의 유효 구간; `validUntil=null`이면 STOP까지 실행 |
| `payload.searchConditions` | positive/negative prompt, 조건 ID, threshold의 전체 스냅샷 |
| `referenceImageObjectKeys` | 이미지 기반 비교를 사용할 때만 포함하는 읽기 전용 object key |
| `payload.model` | 재현 가능한 추론 프로필과 버전 |
| `payload.output` | `jobId + assignmentRevision + bootId`를 포함하는, 덮어쓰기가 금지된 실행 전용 Object Storage prefix |

`expiresAt`이 지난 UPSERT는 실행하지 않고 `EXPIRED` 상태를 발행한 뒤 v2 전체 할당 API로 재조정합니다. RTSP 계정, RabbitMQ 비밀번호, Device Key와 Object Storage secret은 메시지에 넣지 않습니다.

### 5.3 중지 작업: `JETSON_REALTIME_SEARCH_STOP`

```json
{
  "schemaVersion": "1.0",
  "messageId": "c2c8d8a0-0e85-4a29-9e34-9bd0f7a5a002",
  "messageType": "JETSON_REALTIME_SEARCH_STOP",
  "jobId": "realtime-101-2",
  "attempt": 1,
  "correlationId": "7e5564a5-9110-4bb7-9f84-ea64bc22433a",
  "causationId": null,
  "producer": {
    "type": "BACKEND",
    "id": "backend-api"
  },
  "createdAt": "2026-08-01T11:30:00Z",
  "expiresAt": null,
  "traceId": "21e59f619ced4bd4b2c5332a6719f178",
  "payload": {
    "target": {
      "jetsonId": "media-gangnam-01"
    },
    "assignmentRevision": 8,
    "caseId": 101,
    "cameraId": 2,
    "stoppedAt": "2026-08-01T11:30:00Z",
    "reason": "CASE_CLOSED"
  }
}
```

STOP은 안전을 위해 만료시키지 않습니다. Jetson은 현재 revision보다 큰 STOP을 durable desired state에 기록하는 동시에 신규 프레임 추론과 `detectedAt > stoppedAt` 후보 발행 gate를 먼저 닫은 뒤 ACK합니다. 스트림·GPU 자원 정리까지 끝나면 `STOPPED`를 발행합니다. 정리가 실패하면 gate는 닫힌 상태로 유지하면서 `APPLY_FAILED(retryable=true)`를 발행하고 local retry를 계속하므로, ACK 뒤 탐색이 되살아나지 않습니다. STOP 자체를 저장하거나 gate를 닫지 못하면 ACK하지 않고 Task retry Queue로 보냅니다.

Backend는 `detectedAt <= assignment.stoppedAt`인 in-flight 지연 후보는 저장하되 late arrival로 표시하고, STOP 이후 촬영된 후보는 거부·격리합니다.

`stoppedAt`은 Backend가 할당을 비활성화한 권위 시각이며 STOP payload와 DB에 같은 값을 저장합니다. Jetson 로컬 수신 시각으로 다시 만들지 않습니다.

## 6. Jetson에서 받을 응답

### 6.1 명령 적용 상태: `JETSON_COMMAND_STATUS`

```json
{
  "schemaVersion": "1.0",
  "messageId": "7499113e-c7e9-43d9-94a0-f4f0293d1437",
  "messageType": "JETSON_COMMAND_STATUS",
  "jobId": "realtime-101-2",
  "attempt": 1,
  "correlationId": "7e5564a5-9110-4bb7-9f84-ea64bc22433a",
  "causationId": "c2c8d8a0-0e85-4a29-9e34-9bd0f7a5a001",
  "producer": {
    "type": "JETSON",
    "id": "media-gangnam-01"
  },
  "createdAt": "2026-08-01T10:00:01.120Z",
  "expiresAt": null,
  "traceId": "21e59f619ced4bd4b2c5332a6719f178",
  "payload": {
    "assignmentRevision": 7,
    "desiredRevision": 7,
    "previousAppliedRevision": 6,
    "appliedRevision": 7,
    "statusSequence": 2,
    "status": "APPLIED",
    "bootId": "boot-5c8f2ca4",
    "inferenceGateOpen": true,
    "gateClosedAt": "2026-08-01T10:00:00.400Z",
    "gateOpenedAt": "2026-08-01T10:00:01.100Z",
    "stateChangedAt": "2026-08-01T10:00:01.100Z",
    "localRetryCount": 0,
    "nextRetryAt": null,
    "error": null
  }
}
```

| 상태 | 의미 |
|---|---|
| `ACCEPTED` | 로컬 inbox와 desired state에 안전하게 기록되어 원 Task를 ACK할 수 있음 |
| `APPLIED` | 해당 revision의 전체 설정이 적용됨 |
| `SUPERSEDED` | 같거나 더 높은 revision이 이미 있어 실행하지 않음 |
| `EXPIRED` | 명령 만료 후 도착하여 실행하지 않음 |
| `REJECTED` | 지원하지 않는 schema/model 또는 잘못된 카메라 같은 영구 오류 |
| `STOPPED` | STOP의 추론 gate와 실제 자원 정리가 모두 완료됨 |
| `APPLY_FAILED` | durable 기록 뒤 실제 설정·자원 정리에 실패; `error` 필수, 재시도 시 `localRetryCount`와 `nextRetryAt` 필수 |

오류는 다음 공통 형식을 사용합니다.

```json
{
  "code": "CAMERA_PIPELINE_APPLY_FAILED",
  "message": "Camera pipeline could not be reconfigured",
  "stage": "APPLY_CONFIG",
  "retryable": true
}
```

`statusSequence`는 같은 `jobId + assignmentRevision`에서 1부터 단조 증가합니다. 일반적으로 `ACCEPTED=1` 뒤 적용 결과가 이어지고, `APPLY_FAILED(retryable=true)` 뒤 local retry가 성공하면 더 큰 sequence의 `APPLIED` 또는 `STOPPED`가 올 수 있습니다. Backend는 더 작은 sequence를 무시합니다. `REJECTED`, `SUPERSEDED`, `EXPIRED`와 `APPLY_FAILED(retryable=false)`는 해당 revision의 종단 명령 상태입니다.

UPSERT `ACCEPTED`에서는 `desiredRevision=assignmentRevision`, `appliedRevision=previousAppliedRevision`, `inferenceGateOpen=false`, `gateClosedAt`을 보냅니다. `APPLIED`에서만 `appliedRevision=desiredRevision`, `inferenceGateOpen=true`, `gateOpenedAt`을 보냅니다. `APPLY_FAILED`에서는 gate가 계속 닫혀 있습니다. STOP `ACCEPTED`와 `STOPPED`에서는 활성 추론 revision이 없으므로 `appliedRevision=null`, `inferenceGateOpen=false`입니다.

local retry는 지수 backoff와 최대 간격을 둡니다. retryable 상태인 최신 UPSERT는 적용·상위 revision 대체·`validUntil` 중 하나까지, STOP은 자원 정리 완료 또는 상위 revision 대체까지 재시작 후에도 계속합니다. Backend는 `nextRetryAt` 경과 후 상태가 갱신되지 않으면 경보하고, v2 전체 스냅샷으로 desired state를 재조정합니다.

### 6.2 실행 상태: `JETSON_SEARCH_PROGRESS`

실시간 탐색에는 완료 퍼센트가 없으므로 카메라와 추론의 건강 상태를 전송합니다. 정상 상태는 10초 간격을 기본으로 하되 설정으로 조정하고, 상태가 바뀌면 즉시 발행합니다.

```json
{
  "schemaVersion": "1.0",
  "messageId": "57f160e8-2317-45ee-bf68-4f1475af805c",
  "messageType": "JETSON_SEARCH_PROGRESS",
  "jobId": "realtime-101-2",
  "attempt": 1,
  "correlationId": "7e5564a5-9110-4bb7-9f84-ea64bc22433a",
  "causationId": "c2c8d8a0-0e85-4a29-9e34-9bd0f7a5a001",
  "producer": {
    "type": "JETSON",
    "id": "media-gangnam-01"
  },
  "createdAt": "2026-08-01T10:00:10Z",
  "expiresAt": null,
  "traceId": "21e59f619ced4bd4b2c5332a6719f178",
  "payload": {
    "assignmentRevision": 7,
    "desiredRevision": 7,
    "appliedRevision": 7,
    "inferenceGateOpen": true,
    "sequence": 17,
    "state": "RUNNING",
    "lastFrameAt": "2026-08-01T10:00:09.950Z",
    "inputFps": 15.1,
    "inferenceFps": 12.8,
    "inferenceP95Ms": 74,
    "processedFrames": 154,
    "droppedFrames": 14,
    "candidateEventCount": 0,
    "error": null
  }
}
```

`state`는 `STARTING`, `RUNNING`, `DEGRADED`, `FAILED`, `STOPPED` 중 하나입니다. `sequence`는 같은 `jobId + assignmentRevision` 안에서 단조 증가합니다. Backend는 작은 sequence를 무시하고, `FAILED` 또는 `STOPPED`를 같은 revision의 늦은 `RUNNING`이 덮어쓰지 못하게 합니다. 더 높은 revision은 새 실행 상태를 시작할 수 있습니다. 전환 중에는 `assignmentRevision=desiredRevision`, `appliedRevision`은 이전 값, `inferenceGateOpen=false`, `state=STARTING`으로 보고하며 후보를 발행하지 않습니다.

`JETSON_COMMAND_STATUS`는 명령의 수신·적용 결과만 나타냅니다. 설정 적용 뒤 발생한 카메라·모델 런타임 장애는 `JETSON_SEARCH_PROGRESS`의 `DEGRADED` 또는 `FAILED`로만 보고하고, 이 상태에서는 `error`가 필수입니다.

### 6.3 실시간 후보: `JETSON_CANDIDATE_DETECTED`

프레임과 모든 crop 업로드가 완료된 다음 결과 메시지를 발행합니다. 동일 후보 결과를 다시 보낼 때는 새 `messageId`를 사용할 수 있지만 `eventId`는 반드시 유지합니다.

후보의 `assignmentRevision`은 생성 당시 `appliedRevision`과 반드시 같고 `inferenceGateOpen=true`일 때만 생성할 수 있습니다. Backend는 현재 applied revision 또는 위에서 정의한 직전 revision의 `gateClosedAt` 이전 in-flight 결과만 허용합니다.

```json
{
  "schemaVersion": "1.0",
  "messageId": "389ab199-dccb-43e4-a501-c5fd57adfa79",
  "messageType": "JETSON_CANDIDATE_DETECTED",
  "jobId": "realtime-101-2",
  "attempt": 1,
  "correlationId": "7e5564a5-9110-4bb7-9f84-ea64bc22433a",
  "causationId": "c2c8d8a0-0e85-4a29-9e34-9bd0f7a5a001",
  "producer": {
    "type": "JETSON",
    "id": "media-gangnam-01"
  },
  "createdAt": "2026-08-01T10:03:12.300Z",
  "expiresAt": null,
  "traceId": "21e59f619ced4bd4b2c5332a6719f178",
  "payload": {
    "sourceType": "REALTIME",
    "assignmentRevision": 7,
    "caseId": 101,
    "cameraId": 2,
    "cameraCode": "CAM-001",
    "eventId": "rt-media-gangnam-01-boot5c8f-CAM-001-000044-20260801100312123",
    "detectedAt": "2026-08-01T10:03:12.123456Z",
    "frameObjectKey": "frames/realtime/realtime-101-2/revision-7/boot-5c8f2ca4/20260801/100312123.jpg",
    "frameWidth": 1920,
    "frameHeight": 1080,
    "coordinateSystem": "PIXEL_TOP_LEFT",
    "trackerSessionId": "boot-5c8f2ca4",
    "model": {
      "modelKey": "orin-dh",
      "modelVersion": "2026.08.1"
    },
    "detections": [
      {
        "trackId": "44",
        "conditionId": 10,
        "similarity": 0.86,
        "cropObjectKey": "crops/realtime/realtime-101-2/revision-7/boot-5c8f2ca4/20260801/100312123-track-44.jpg",
        "boundingBox": {
          "x": 100,
          "y": 80,
          "width": 120,
          "height": 240
        }
      }
    ]
  }
}
```

`conditionId`는 여러 프롬프트 중 어느 조건이 매치됐는지 남기기 위해 추가합니다. 현재 Backend DTO에는 이 필드가 없으므로 새 결과 소비자와 DB에 함께 반영해야 합니다.

`trackerSessionId`도 별도로 저장해야 합니다. 현재 `(caseId, cameraId, trackId)`만 후보 병합 키로 사용하면 Jetson 재시작 뒤 재사용된 `trackId`가 다른 사람과 합쳐질 수 있습니다. 전환 기간에 기존 DTO를 그대로 사용해야 한다면 `trackId`를 `boot-5c8f2ca4:44`처럼 합쳐 전송합니다.

## 7. AI Worker 작업

### 7.1 녹화 분석: `AI_RECORDING_ANALYZE`

작업 메시지는 Worker가 Backend DB를 직접 읽지 않아도 재현 가능하도록 녹화본과 검색 조건의 불변 스냅샷을 포함합니다. Object Storage의 presigned URL은 Queue 대기 중 만료될 수 있으므로 object key만 전달합니다.

Worker는 실제 분석 전에 `(jobId, attempt)` 실행 lease를 원자적으로 claim합니다. claim이 성공하면 `executionId`를 받고 heartbeat로 lease를 갱신하며, 이미 취소됐거나 다른 실행이 보유한 작업은 분석하지 않고 ACK합니다. 이 claim은 작업 입력을 DB에서 다시 조회하기 위한 것이 아니라 중복 실행·취소를 조정하기 위한 최소 상태 확인입니다.

#### 실행 lease 계약

Worker는 mTLS 또는 AI Worker 전용 service credential로 다음 내부 API를 호출합니다. 이 API 외에 Backend DB에 직접 접속하지 않습니다.

```http
POST /api/v1/internal/analysis-jobs/{jobId}/attempts/{attempt}/claim
Content-Type: application/json
```

```json
{
  "messageId": "4382c67e-5a6f-4a90-8724-d1132dc62eb4",
  "leaseSeconds": 30
}
```

성공 응답은 다음과 같습니다.

```json
{
  "workerId": "ai-worker-gpu-01",
  "executionId": "3de941ce-9134-4f68-8758-d13ebdb2a0f0",
  "leaseExpiresAt": "2026-08-01T11:00:32Z"
}
```

- Backend는 mTLS 인증서 또는 service principal을 등록된 canonical `workerId`로 매핑합니다. 요청 body로 `workerId`를 선택하게 하지 않으며, 등록되지 않았거나 해당 `jobType` 실행 권한이 없는 주체는 `403`으로 거절합니다.
- `200`: 현재 DB attempt와 일치하고 실행 가능한 작업을 원자적으로 claim함
- `403 WORKER_NOT_AUTHORIZED`: 인증 주체가 Worker로 등록되지 않았거나 해당 작업 유형 권한이 없음; `reject(requeue=false)`로 해당 Task DLQ에 보내고 보안 경보
- `409 LEASE_ALREADY_HELD`: 같은 attempt의 유효 lease가 이미 있음; 이 Rabbit delivery는 no-op ACK
- `410 JOB_NOT_RUNNABLE`: 취소·종단 상태이거나 더 최신 attempt가 있음; no-op ACK

Worker는 `heartbeatIntervalSeconds`마다 다음 API로 lease를 갱신하고 같은 주기에 `AI_JOB_PROGRESS`도 발행합니다.

```http
PUT /api/v1/internal/analysis-jobs/{jobId}/attempts/{attempt}/executions/{executionId}/lease
Content-Type: application/json

{"leaseSeconds": 30}
```

Backend는 `jobId + attempt + executionId`와 인증된 `workerId`가 현재 lease와 모두 일치할 때만 갱신합니다. 갱신이 거절되면 Worker는 checkpoint에서 작업을 중지하고 늦은 결과를 발행하지 않습니다. Worker가 terminal handoff 전에 사라지면 `leaseExpiresAt` 이후 watchdog이 해당 attempt를 실패 처리합니다.

#### 종단 결과 handoff 계약

Worker는 `SUCCEEDED`, `FAILED`, `CANCELLED` 결과를 발행하기 전에 결과 초안과 고정된 `terminalMessageId`를 로컬 durable outbox에 저장하고, heartbeat를 계속 보내면서 다음 API를 호출합니다.

```http
POST /api/v1/internal/analysis-jobs/{jobId}/attempts/{attempt}/executions/{executionId}/terminal-intent
Content-Type: application/json
```

```json
{
  "terminalMessageId": "ea242f34-d026-4fb8-a04f-d104241de62f",
  "intendedStatus": "SUCCEEDED",
  "result": {
    "type": "RECORDING_MANIFEST",
    "objectKey": "analysis/9001/attempt-1/manifest.json",
    "sha256": "c1b9f09d0a75ab9194d09d7525100ee1385364c578e186810952b1b8f5df1a45",
    "candidateEventCount": 7,
    "modelVersion": "2026.08.1"
  },
  "error": null,
  "cancelReason": null
}
```

`RECORDING_ANALYSIS` 성공은 `result.type=RECORDING_MANIFEST`, `CLIP_GENERATION` 성공은 `result.type=CLIP_ARTIFACT`를 사용합니다. `FAILED`와 `CANCELLED`는 `result=null`로 보내고 각각 `error` 또는 `cancelReason`을 보냅니다. 성공 응답은 다음과 같습니다.

```json
{
  "terminalIntentId": "77b26795-a8c2-4a78-aa18-355d42521948",
  "terminalPayloadFingerprint": "sha256:3f2eaf547cb8a17ad8788ddf4f389e05bd3dcda85f55efb28d74073f070c51a9",
  "finalizationDeadlineAt": "2026-08-01T11:18:51Z"
}
```

Backend는 인증된 Worker와 현재 lease가 일치할 때만 `(jobId, attempt, executionId, terminalMessageId)`, intended status와 result/error/cancel의 canonical JSON fingerprint를 원자적으로 기록합니다. 성공한 요청의 재호출은 같은 `terminalIntentId`를 반환하고, 다른 종단 상태·message ID·fingerprint로 바꾸려는 요청은 `409`로 거절합니다. 이 시점부터 실행은 `FINALIZING` guard에 들어가며 DB의 공개 상태는 결과 소비 전까지 `RUNNING`으로 유지되지만, lease 만료로 `WORKER_LOST`나 새 attempt를 만들지 않습니다.

종단 이벤트의 envelope `messageId`는 terminal-intent 요청의 `terminalMessageId`와 반드시 같아야 합니다.

fingerprint 입력은 `intendedStatus`, `result`, `error`, `cancelReason`만이며 envelope 시각과 sequence는 제외합니다. Backend와 Worker는 키 정렬·UTF-8·숫자 표현을 고정한 같은 canonicalizer와 계약 fixture를 사용합니다.

취소 기록과 terminal intent는 같은 `analysis_jobs` 행의 version을 CAS하거나 같은 행 잠금을 사용해 순서를 결정합니다.

- `cancelRequestedAt`이 먼저 커밋되면 `intendedStatus=CANCELLED`만 허용하고 `SUCCEEDED` 또는 `FAILED` intent는 `409 CANCEL_REQUESTED`로 거절합니다.
- terminal intent가 먼저 커밋되면 이후 취소는 현재 attempt의 intended status를 바꾸거나 control 메시지를 만들지 않습니다. 대신 `retrySuppressedAt`을 기록하고 `202 JOB_FINALIZING_RETRY_SUPPRESSED`를 반환하여, 현재 finalization이 실패해도 새 attempt가 생기지 않게 합니다.
- `CANCELLED` intent 뒤의 같은 취소는 성공한 멱등 요청입니다. 동시에 시작된 요청은 먼저 CAS에 성공한 상태가 현재 attempt를 결정하고, 취소 요청은 어느 순서에서든 이후 retry를 억제합니다.

Worker가 `409 CANCEL_REQUESTED`를 받으면 성공·실패 결과 초안을 폐기하고 checkpoint에서 중단한 뒤 `CANCELLED` terminal intent를 새 고정 message ID로 등록합니다.

Worker의 종단 순서는 반드시 다음과 같습니다.

1. 후보·artifact와 종단 결과 초안을 local outbox에 내구 저장합니다.
2. 마지막 후보 결과까지 publisher confirm을 받고 terminal-intent API가 `200`을 반환할 때까지 heartbeat를 유지합니다.
3. 응답의 `terminalIntentId`를 종단 이벤트 payload에 넣어 발행하고 publisher confirm을 받습니다.
4. 원 Task delivery를 ACK하고 heartbeat를 중지합니다.

terminal-intent API가 성공하지 않으면 종단 이벤트를 발행하거나 원 Task를 ACK하지 않습니다. API 성공 뒤 Worker가 사라지면 Worker 재기동 시 local outbox를 재발행하고 Backend finalization watchdog은 Result Queue·DLQ를 확인합니다. 종단 이벤트가 기한까지 복구되지 않으면 일반 `WORKER_LOST` 재시도 대신 `TERMINAL_EVENT_MISSING`으로 종결합니다.

```json
{
  "schemaVersion": "1.0",
  "messageId": "4382c67e-5a6f-4a90-8724-d1132dc62eb4",
  "messageType": "AI_RECORDING_ANALYZE",
  "jobId": "9001",
  "attempt": 1,
  "correlationId": "48d4b10f-8117-48b2-95c2-498804cf10bd",
  "causationId": null,
  "producer": {
    "type": "BACKEND",
    "id": "backend-api"
  },
  "createdAt": "2026-08-01T11:00:00Z",
  "expiresAt": null,
  "traceId": "6c2650ccde0f43ef81fb6c6677497c39",
  "payload": {
    "jobType": "RECORDING_ANALYSIS",
    "caseId": 101,
    "timeoutSeconds": 1800,
    "heartbeatIntervalSeconds": 10,
    "searchCondition": {
      "conditionId": 10,
      "prompt": "검은색 상의와 청바지를 입은 사람",
      "exclusionPrompt": "모자를 쓴 사람",
      "searchStart": "2026-08-01T10:02:00Z",
      "searchEnd": "2026-08-01T10:10:00Z",
      "searchArea": "강남역 주변",
      "similarityThreshold": 0.72,
      "referenceImageObjectKeys": []
    },
    "recording": {
      "recordingId": 501,
      "cameraId": 2,
      "cameraCode": "CAM-001",
      "objectKey": "recordings/CAM-001/2026/08/01/100000.mp4",
      "fileSizeBytes": 104857600,
      "startTime": "2026-08-01T10:00:00Z",
      "endTime": "2026-08-01T10:10:00Z"
    },
    "analysisWindow": {
      "from": "2026-08-01T10:02:00Z",
      "to": "2026-08-01T10:10:00Z"
    },
    "model": {
      "modelKey": "student-clip",
      "modelVersion": "2026.08.1"
    },
    "sampling": {
      "framesPerSecond": 5
    },
    "output": {
      "framePrefix": "analysis/9001/attempt-1/frames/",
      "cropPrefix": "analysis/9001/attempt-1/crops/",
      "manifestObjectKey": "analysis/9001/attempt-1/manifest.json"
    }
  }
}
```

| 경로 | 용도 |
|---|---|
| `jobId` | `analysis_jobs.id`와 1:1로 대응하는 작업 ID |
| `attempt` | `retryCount + 1`; 이전 시도의 늦은 결과를 구분 |
| `payload.jobType` | `RECORDING_ANALYSIS` |
| `caseId` | 후보가 속할 사건 |
| `timeoutSeconds` | Worker 실행 제한; Rabbit consumer timeout보다 짧아야 함 |
| `heartbeatIntervalSeconds` | 진행 상태 발행 간격 |
| `searchCondition` | condition ID, prompt, exclusion, threshold의 불변 스냅샷 |
| `recording` | 녹화 ID, 카메라, object key, 실제 촬영 구간 |
| `analysisWindow` | 녹화 구간과 사건 검색 구간의 교집합 |
| `model` | 모델 선택과 결과 재현을 위한 버전 |
| `sampling` | 프레임 추출 정책 |
| `output` | 후보 이미지와 manifest의 작업·시도 전용 prefix |

현재 녹화 테이블에는 codec, FPS와 해상도가 없으므로 이를 필수 메시지 필드로 두지 않습니다. Worker가 FFprobe로 확인하고 완료 manifest에 기록합니다.

### 7.2 후보 클립 생성: `AI_CLIP_GENERATE`

클립 생성은 녹화 분석과 리소스 특성이 달라 별도 Queue를 사용합니다.

```json
{
  "schemaVersion": "1.0",
  "messageId": "e2e5be8f-baa7-4b4d-8d04-e4dac0800599",
  "messageType": "AI_CLIP_GENERATE",
  "jobId": "9100",
  "attempt": 1,
  "correlationId": "633625ac-607f-4b3a-865e-3e43960113f8",
  "causationId": null,
  "producer": {
    "type": "BACKEND",
    "id": "backend-api"
  },
  "createdAt": "2026-08-01T11:20:00Z",
  "expiresAt": null,
  "traceId": "6281b4caab594aec9735b50db0b1009c",
  "payload": {
    "jobType": "CLIP_GENERATION",
    "caseId": 101,
    "candidateId": 3001,
    "timeoutSeconds": 300,
    "heartbeatIntervalSeconds": 10,
    "input": {
      "recordingId": 501,
      "objectKey": "recordings/CAM-001/2026/08/01/100000.mp4",
      "clipStart": "2026-08-01T10:03:07.123456Z",
      "clipEnd": "2026-08-01T10:03:17.123456Z"
    },
    "output": {
      "clipObjectKey": "clips/candidates/3001/attempt-1.mp4"
    }
  }
}
```

Backend가 녹화본과 정확한 clip 구간을 먼저 결정합니다. Worker가 `candidateId`만 받고 Backend DB를 직접 조회하는 구조는 사용하지 않습니다.

클립 작업도 녹화 분석과 같은 claim·heartbeat·terminal-intent·ACK 순서를 사용합니다. 성공 terminal intent의 `result`는 다음 형태이며, 이후 `AI_JOB_STATUS_CHANGED.result`에도 같은 object key와 검증값을 넣습니다.

```json
{
  "terminalMessageId": "b9640584-9158-4a70-ab3e-8a02492f306c",
  "intendedStatus": "SUCCEEDED",
  "result": {
    "type": "CLIP_ARTIFACT",
    "candidateId": 3001,
    "objectKey": "clips/candidates/3001/attempt-1.mp4",
    "contentType": "video/mp4",
    "sha256": "228be4e9c2fdf820ab2ce97aab10a5b13a68d5a91bfdfa0c79868ff5198e1115",
    "sizeBytes": 4194304,
    "durationMs": 10000
  },
  "error": null,
  "cancelReason": null
}
```

클립 진행률은 `AI_JOB_PROGRESS`에 `phase=DOWNLOADING|TRANSCODING|UPLOADING`, `percent`, `processedDurationMs`를 보냅니다. `terminalMessageId`는 실제 클립 성공 상태 이벤트의 envelope `messageId`와 동일해야 하며, 그 이벤트의 `result`는 terminal intent의 `result`와 같아야 합니다.

### 7.3 실행 중 취소: `AI_JOB_CANCEL`

실행 중 작업은 Backend가 terminal intent와 같은 행을 CAS 검사합니다. 아직 intent가 없으면 같은 DB 트랜잭션에서 `cancelRequestedAt`과 cancel outbox를 기록한 뒤, claim 결과로 확인된 Worker의 `control.ai.{workerId}.cancel.v1`에 다음 메시지를 발행합니다. 이미 intent가 있으면 7.1의 승자 규칙을 적용하며 불필요한 control 메시지는 만들지 않습니다.

```json
{
  "schemaVersion": "1.0",
  "messageId": "fc38962a-350a-45c9-9e97-b2bc8e57c213",
  "messageType": "AI_JOB_CANCEL",
  "jobId": "9001",
  "attempt": 1,
  "correlationId": "48d4b10f-8117-48b2-95c2-498804cf10bd",
  "causationId": "4382c67e-5a6f-4a90-8724-d1132dc62eb4",
  "producer": {
    "type": "BACKEND",
    "id": "backend-api"
  },
  "createdAt": "2026-08-01T11:04:00Z",
  "expiresAt": null,
  "traceId": "6c2650ccde0f43ef81fb6c6677497c39",
  "payload": {
    "targetWorkerId": "ai-worker-gpu-01",
    "executionId": "3de941ce-9134-4f68-8758-d13ebdb2a0f0",
    "reason": "CASE_CLOSED",
    "requestedAt": "2026-08-01T11:04:00Z"
  }
}
```

- `jobId`, `attempt`, `executionId`가 현재 실행과 모두 일치할 때만 취소합니다.
- 이미 끝났거나 다른 attempt·execution을 가리키는 stale cancel은 상태를 바꾸지 않고 ACK합니다.
- 일치하는 취소는 프레임·세그먼트 checkpoint에서 중단한 뒤 terminal-intent API를 `intendedStatus=CANCELLED`로 먼저 완료합니다. 이어서 `AI_JOB_STATUS_CHANGED`를 `status=CANCELLED`, 동일 `executionId`, `terminalIntentId`, 다음 `sequence`, `completedAt`, `cancelReason`과 함께 발행합니다.
- 대기 중이고 아직 claim되지 않은 작업은 DB를 `CANCELLED`로 바꾸면 이후 claim이 `410 JOB_NOT_RUNNABLE`을 반환하므로 control 메시지가 필요 없습니다.

## 8. AI Worker에서 받을 응답

### 8.1 상태와 진행률

상태 응답은 `AI_JOB_STATUS_CHANGED`, 진행 응답은 `AI_JOB_PROGRESS`를 사용합니다.

| 이벤트 | 발행 시점 | 필수 업무 정보 |
|---|---|---|
| `AI_JOB_STATUS_CHANGED` / `RUNNING` | 실행 lease claim 직후 | `executionId`, `producer.id`, `sequence=1`, `startedAt` |
| `AI_JOB_PROGRESS` | heartbeat 간격 또는 의미 있는 진행 변화 | `executionId`, `sequence`, 처리 프레임·시각, 처리량, 후보 수 |
| `AI_JOB_STATUS_CHANGED` / 종단 상태 | terminal-intent 등록 직후 | `executionId`, `terminalIntentId`, 최종 `sequence`, `completedAt`, `result`, `error` 또는 `cancelReason` |

```json
{
  "schemaVersion": "1.0",
  "messageId": "77254f45-60d4-4160-8222-f5e7bcb26bda",
  "messageType": "AI_JOB_PROGRESS",
  "jobId": "9001",
  "attempt": 1,
  "correlationId": "48d4b10f-8117-48b2-95c2-498804cf10bd",
  "causationId": "4382c67e-5a6f-4a90-8724-d1132dc62eb4",
  "producer": {
    "type": "AI_WORKER",
    "id": "ai-worker-gpu-01"
  },
  "createdAt": "2026-08-01T11:00:12Z",
  "expiresAt": null,
  "traceId": "6c2650ccde0f43ef81fb6c6677497c39",
  "payload": {
    "jobType": "RECORDING_ANALYSIS",
    "executionId": "3de941ce-9134-4f68-8758-d13ebdb2a0f0",
    "sequence": 2,
    "status": "RUNNING",
    "startedAt": "2026-08-01T11:00:02Z",
    "progress": {
      "percent": 3.1,
      "processedFrames": 75,
      "totalFrames": null,
      "processedUntil": "2026-08-01T10:02:15Z",
      "throughputFps": 7.5,
      "etaSeconds": 515,
      "candidateEventCount": 0
    },
    "error": null
  }
}
```

현재 DB 상태와 직접 매핑하는 상태는 `QUEUED`, `RUNNING`, `SUCCEEDED`, `FAILED`, `CANCELLED`입니다. Worker는 `RUNNING`, `SUCCEEDED`, `FAILED`, `CANCELLED`만 발행합니다.

`sequence`는 같은 `jobId + attempt`에서 단조 증가합니다. Backend는 다음 규칙으로 상태가 되돌아가지 않게 합니다.

- 더 작은 `attempt`의 결과는 현재 작업 상태를 변경하지 않습니다.
- 같은 attempt의 더 작은 `sequence`는 무시합니다.
- `SUCCEEDED`, `FAILED`, `CANCELLED` 같은 종단 상태를 이후 `RUNNING`이 덮어쓸 수 없습니다.
- 후보가 0건이어도 정상 처리를 마치면 `SUCCEEDED`입니다.

### 8.2 녹화 후보: `AI_CANDIDATE_DETECTED`

Jetson 후보와 가능한 한 같은 payload를 사용하되 `sourceType`, `jobId`, `recordingId`, `searchConditionId`로 출처를 명시합니다.

```json
{
  "schemaVersion": "1.0",
  "messageId": "cb90802e-f434-4cf7-ad16-200c8a47ba45",
  "messageType": "AI_CANDIDATE_DETECTED",
  "jobId": "9001",
  "attempt": 1,
  "correlationId": "48d4b10f-8117-48b2-95c2-498804cf10bd",
  "causationId": "4382c67e-5a6f-4a90-8724-d1132dc62eb4",
  "producer": {
    "type": "AI_WORKER",
    "id": "ai-worker-gpu-01"
  },
  "createdAt": "2026-08-01T11:03:20Z",
  "expiresAt": null,
  "traceId": "6c2650ccde0f43ef81fb6c6677497c39",
  "payload": {
    "sourceType": "RECORDING",
    "executionId": "3de941ce-9134-4f68-8758-d13ebdb2a0f0",
    "recordingId": 501,
    "searchConditionId": 10,
    "caseId": 101,
    "cameraId": 2,
    "cameraCode": "CAM-001",
    "eventId": "rec-job9001-attempt1-frame4281",
    "candidateKey": "rec-501-cond-10-offset-us-192123456",
    "detectedAt": "2026-08-01T10:03:12.123456Z",
    "frameOffsetUs": 192123456,
    "frameObjectKey": "analysis/9001/attempt-1/frames/004281.jpg",
    "frameWidth": 1920,
    "frameHeight": 1080,
    "coordinateSystem": "PIXEL_TOP_LEFT",
    "trackerSessionId": "recording-501-attempt-1",
    "model": {
      "modelKey": "student-clip",
      "modelVersion": "2026.08.1"
    },
    "detections": [
      {
        "trackId": "44",
        "conditionId": 10,
        "similarity": 0.84,
        "cropObjectKey": "analysis/9001/attempt-1/crops/004281-track-44.jpg",
        "boundingBox": {
          "x": 100,
          "y": 80,
          "width": 120,
          "height": 240
        },
        "attributeSummary": "검은색 상의, 청바지"
      }
    ]
  }
}
```

`eventId`는 한 attempt 안에서 RabbitMQ 재전달을 멱등 처리하는 ID이므로 attempt를 포함합니다. `candidateKey`는 재실행 간 같은 논리 후보를 합치기 위한 값이며 attempt를 포함하지 않습니다. 녹화 분석 v1은 검색 조건·sample frame당 후보 이벤트를 최대 하나만 만들고 사람별 결과는 `detections` 배열에 넣으며, `recordingId + searchConditionId + frameOffsetUs`를 canonical 문자열로 만든 뒤 `candidateKey`를 결정적으로 생성합니다. 모델·sampling·검색 조건이 달라지면 같은 작업의 retry가 아니라 새 `jobId`를 만들어야 합니다.

여기서 `candidateKey`는 사람 한 명이 아니라 `candidate_events` 부모 프레임 이벤트의 키입니다. 한 프레임의 여러 사람은 배열 순서인 `detectionIndex`로 구분되는 `candidate_event_detections` 자식이며, 성공 attempt의 부모와 전체 detections 배열을 한 트랜잭션으로 승격합니다. 서로 다른 사람을 `candidateKey` 하나로 합치지 않고, 서로 다른 attempt의 detections를 섞지도 않습니다. 같은 attempt의 재발행에서는 detections 순서까지 고정해야 합니다.

AI 후보는 수신 즉시 공개 `candidate_events`에 넣지 않고 `(jobId, attempt, eventId)`가 UNIQUE인 attempt staging에 저장합니다. 현재 attempt가 manifest 검증까지 거쳐 `SUCCEEDED`로 확정될 때만 같은 트랜잭션에서 `(jobId, candidateKey)` 기준으로 공개 후보에 승격합니다. `FAILED`, `CANCELLED`, finalization timeout attempt의 부분 후보는 사용자에게 노출하거나 다음 attempt 후보 수에 합산하지 않고 감사 보관 후 Object Storage 수명 주기로 정리합니다. 이전 attempt의 늦은 결과도 staging에서 격리하며 현재 성공 attempt를 바꾸지 않습니다.

후보를 완료 메시지 하나의 큰 배열로 보내지 않습니다. 임계값을 넘고 track 병합을 거친 후보 이벤트를 개별 또는 작은 배치로 발행합니다. Worker는 모든 후보 이벤트의 publisher confirm을 받은 뒤에만 작업 완료를 발행합니다. 다만 publisher confirm은 Broker가 메시지를 맡았다는 뜻이지 Backend DB 저장 완료를 뜻하지 않으므로, Backend는 아래 최종 확정 절차를 별도로 수행합니다.

### 8.3 분석 완료: `AI_JOB_STATUS_CHANGED`

```json
{
  "schemaVersion": "1.0",
  "messageId": "ea242f34-d026-4fb8-a04f-d104241de62f",
  "messageType": "AI_JOB_STATUS_CHANGED",
  "jobId": "9001",
  "attempt": 1,
  "correlationId": "48d4b10f-8117-48b2-95c2-498804cf10bd",
  "causationId": "4382c67e-5a6f-4a90-8724-d1132dc62eb4",
  "producer": {
    "type": "AI_WORKER",
    "id": "ai-worker-gpu-01"
  },
  "createdAt": "2026-08-01T11:08:51Z",
  "expiresAt": null,
  "traceId": "6c2650ccde0f43ef81fb6c6677497c39",
  "payload": {
    "jobType": "RECORDING_ANALYSIS",
    "executionId": "3de941ce-9134-4f68-8758-d13ebdb2a0f0",
    "terminalIntentId": "77b26795-a8c2-4a78-aa18-355d42521948",
    "sequence": 42,
    "status": "SUCCEEDED",
    "startedAt": "2026-08-01T11:00:02Z",
    "completedAt": "2026-08-01T11:08:51Z",
    "summary": {
      "processedFrames": 2400,
      "candidateEventCount": 7,
      "elapsedMs": 529000
    },
    "result": {
      "type": "RECORDING_MANIFEST",
      "objectKey": "analysis/9001/attempt-1/manifest.json",
      "sha256": "c1b9f09d0a75ab9194d09d7525100ee1385364c578e186810952b1b8f5df1a45",
      "candidateEventCount": 7,
      "modelVersion": "2026.08.1"
    },
    "error": null
  }
}
```

완료 manifest에는 최소한 다음 정보를 기록합니다.

```json
{
  "jobId": "9001",
  "attempt": 1,
  "executionId": "3de941ce-9134-4f68-8758-d13ebdb2a0f0",
  "candidateEventCount": 7,
  "candidateEventIds": [
    "rec-job9001-attempt1-frame4281",
    "rec-job9001-attempt1-frame5010",
    "rec-job9001-attempt1-frame6102",
    "rec-job9001-attempt1-frame7188",
    "rec-job9001-attempt1-frame8204",
    "rec-job9001-attempt1-frame9320",
    "rec-job9001-attempt1-frame10411"
  ]
}
```

`candidateEventIds` 개수는 `candidateEventCount`와 같아야 합니다.

Backend 결과 Queue는 여러 인스턴스가 경쟁 소비하므로 후보 이벤트보다 완료 이벤트가 먼저 DB에 반영될 수 있습니다. 따라서 완료 이벤트를 받았다고 즉시 `analysis_jobs.status=SUCCEEDED`로 바꾸지 않습니다.

1. 종단 이벤트의 `messageId`, `terminalIntentId`, `executionId`, status와 result/error/cancel fingerprint가 앞서 동기 등록된 terminal intent와 모두 일치하는지 확인합니다.
2. 완료 보고와 manifest key·checksum·예상 event ID를 저장하고 `completionReportedAt`을 설정합니다. 작업 상태는 아직 `RUNNING`으로 유지하고 `FINALIZING` guard를 유지합니다.
3. `(jobId, attempt, executionId)`에 속한 모든 `candidateEventIds`가 멱등 저장되고 artifact 검증까지 끝났는지 확인합니다.
4. 조건을 만족할 때만 attempt staging 후보를 `(jobId, candidateKey)`로 공개 후보에 승격하고, 같은 트랜잭션에서 `SUCCEEDED`로 전환한 뒤 terminal intent를 닫습니다.
5. 후보 소비자도 저장 후 완료 대기 작업을 다시 확인합니다. 후보가 0건이면 유효한 빈 manifest 확인 뒤 즉시 확정합니다.
6. `finalizationDeadlineAt`까지 종단 이벤트 자체가 없으면 `TERMINAL_EVENT_MISSING`, 이벤트는 있으나 예상 결과가 모두 적재되지 않으면 `RESULT_INGEST_INCOMPLETE`로 기록합니다. Worker local outbox 재발행과 Backend의 Result Queue·DLQ·manifest 대조로 먼저 복구합니다.

finalization 복구 제한 횟수를 넘기면 해당 attempt와 terminal intent를 실패로 닫습니다. `cancelRequestedAt`과 `retrySuppressedAt`이 모두 없고 최대 attempt 미만일 때만 9.3 규칙으로 새 attempt를 생성합니다. 실패로 닫힌 attempt의 뒤늦은 종단·후보 결과는 staging 감사 자료로만 남고 공개 후보로 승격하거나 새 attempt를 되돌리지 않습니다.

`CLIP_GENERATION`은 후보 이벤트 대조 대신 `result.objectKey`, checksum, 크기와 재생 가능한 컨테이너를 검증한 뒤 `SUCCEEDED`로 확정합니다.

클립 생성 성공 시 `result`에는 다음 정보를 반환합니다.

```json
{
  "type": "CLIP_ARTIFACT",
  "candidateId": 3001,
  "objectKey": "clips/candidates/3001/attempt-1.mp4",
  "contentType": "video/mp4",
  "sizeBytes": 4194304,
  "sha256": "228be4e9c2fdf820ab2ce97aab10a5b13a68d5a91bfdfa0c79868ff5198e1115",
  "durationMs": 10000
}
```

### 8.4 실패: `AI_JOB_STATUS_CHANGED`

```json
{
  "schemaVersion": "1.0",
  "messageId": "8f40826f-cb65-4bcf-917a-82c516c6d458",
  "messageType": "AI_JOB_STATUS_CHANGED",
  "jobId": "9001",
  "attempt": 1,
  "correlationId": "48d4b10f-8117-48b2-95c2-498804cf10bd",
  "causationId": "4382c67e-5a6f-4a90-8724-d1132dc62eb4",
  "producer": {
    "type": "AI_WORKER",
    "id": "ai-worker-gpu-01"
  },
  "createdAt": "2026-08-01T11:01:30Z",
  "expiresAt": null,
  "traceId": "6c2650ccde0f43ef81fb6c6677497c39",
  "payload": {
    "jobType": "RECORDING_ANALYSIS",
    "executionId": "3de941ce-9134-4f68-8758-d13ebdb2a0f0",
    "terminalIntentId": "a4d9ed23-d77b-459d-ac77-7983cc9f0f6c",
    "sequence": 5,
    "status": "FAILED",
    "startedAt": "2026-08-01T11:00:02Z",
    "completedAt": "2026-08-01T11:01:30Z",
    "error": {
      "code": "STORAGE_TEMPORARILY_UNAVAILABLE",
      "message": "Recording object could not be read",
      "stage": "DOWNLOAD",
      "retryable": true
    }
  }
}
```

Backend는 `FAILED` 또는 `CANCELLED` 이벤트도 앞서 등록한 `terminalIntentId`, `terminalMessageId`, `executionId`가 모두 일치할 때만 반영합니다. 일치하면 해당 attempt의 종단 상태와 오류를 저장하고 `FINALIZING` guard를 닫습니다. `FAILED(retryable=true)`의 새 attempt 생성은 9.3의 정책을 따르며, `CANCELLED`에서는 생성하지 않습니다.

오류 코드는 최소한 다음 범주를 사용합니다.

| 코드 | 기본 재시도 | 의미 |
|---|---:|---|
| `INVALID_MESSAGE` | X | 필수 필드·값 범위 오류 |
| `UNSUPPORTED_SCHEMA` | X | 지원하지 않는 계약 버전 |
| `UNSUPPORTED_MODEL` | X | Worker가 요구 모델을 실행할 수 없음 |
| `SOURCE_NOT_FOUND` | X | 녹화 object가 존재하지 않음 |
| `STORAGE_TEMPORARILY_UNAVAILABLE` | O | Object Storage 일시 장애 |
| `MODEL_LOAD_FAILED` | 조건부 | GPU 메모리·모델 파일 상태에 따라 결정 |
| `INFERENCE_FAILED` | 조건부 | 추론 중 오류 |
| `TIMEOUT` | 조건부 | 작업 제한 시간 초과 |
| `CANCELLED` | X | 명시적 취소 |
| `WORKER_LOST` | O | 실행 lease 만료 또는 heartbeat 중단 |
| `TERMINAL_EVENT_MISSING` | O | terminal intent 이후 종단 이벤트가 제한 시간 내 도착하지 않음 |
| `RESULT_INGEST_INCOMPLETE` | O | 완료 manifest의 후보가 모두 저장되지 않음 |
| `INTERNAL_ERROR` | 조건부 | 분류되지 않은 Worker 오류 |

`message`에는 비밀정보, 전체 로컬 경로와 stack trace를 넣지 않습니다. 상세 진단은 `traceId`로 Worker 로그에서 찾습니다.

## 9. ACK, 멱등성, 재시도와 순서

### 9.1 ACK

- Backend 결과 소비자는 DB 저장과 inbox 기록을 같은 트랜잭션으로 커밋한 뒤 결과 메시지를 ACK합니다.
- Jetson은 명령과 desired state를 로컬에 내구 저장한 뒤 ACK합니다. 이후 적용 실패는 local retry가 책임지며, STOP은 추론·후보 gate까지 닫혀야 ACK할 수 있습니다. 전체 탐색 기간이나 후보 업로드 완료까지 기다리지 않습니다.
- AI Worker v1은 claim 성공 후 최종 `SUCCEEDED`, `FAILED` 또는 `CANCELLED`의 terminal intent를 동기 등록하고, 같은 `terminalMessageId`의 이벤트가 publisher confirm된 뒤 원 작업을 ACK합니다. `timeoutSeconds + 여유 시간`보다 RabbitMQ consumer acknowledgement timeout을 길게 설정합니다.
- Envelope를 읽을 수 있는 영구 업무 오류는 `REJECTED` 또는 `FAILED(retryable=false)`를 발행한 뒤 원 메시지를 ACK합니다. 이미 lease를 claim했다면 동일하게 terminal-intent 절차를 거칩니다.
- JSON 파싱 실패처럼 `messageId/jobId`조차 신뢰할 수 없는 poison message만 `reject(requeue=false)`로 DLQ에 보냅니다.
- claim API에 도달하지 못한 경우처럼 claim 전 일시 장애는 ACK하지 않고 지연 retry Queue로 이동합니다. claim 뒤 Object Storage·모델·추론 장애는 같은 delivery를 broker retry하지 않고 `FAILED(retryable=true)` terminal handoff 후 ACK하며, Backend가 새 attempt를 결정합니다.
- Backend 결과 소비자의 일시 DB 장애는 원 Result 메시지를 같은 `messageId`로 지연 retry Queue에 보내며, 즉시 `requeue=true`를 무한 반복하지 않습니다.

AI 작업을 수신 직후 ACK하려면 Worker 측 durable inbox와 재시작 복구, Backend lease watchdog이 모두 먼저 구현되어야 합니다. 그 전에는 완료 후 ACK가 더 단순하고 안전합니다.

### 9.2 멱등 키

| 처리 | 멱등 키 |
|---|---|
| 모든 소비자의 전송 중복 | `messageId` |
| Jetson 할당 상태 | `jetsonId + jobId + assignmentRevision` |
| AI 실행 시도 | `jobId + attempt` |
| AI 상태·진행 순서 | `jobId + attempt + sequence` |
| 후보 전송·staging | `eventId`와 payload fingerprint |
| AI 후보의 재시도 간 승격 | `jobId + candidateKey` |

RabbitMQ의 단순 재전달과 retry Queue 이동은 claim 전 Task delivery 또는 Backend의 Result ingest에만 적용하고 같은 `messageId`, `jobId`, `attempt`를 유지합니다. claim된 실행이 끝난 뒤 재시도할 때는 자동 정책이든 관리자 요청이든 새 `messageId`를 만들고 `attempt`를 1 증가시킵니다. claim된 동일 attempt를 Broker redelivery로 다시 실행하지 않습니다.

같은 `eventId`에 같은 payload가 오면 성공한 전송 중복으로 처리하고, 다른 payload가 오면 conflict로 격리합니다. 서로 다른 attempt의 AI 후보는 `eventId`가 달라도 안정적인 `candidateKey`로 공개 승격 중복을 막습니다.

### 9.3 Retry와 DLQ

기본 재시도 간격은 다음과 같이 시작하되 운영 설정으로 조정합니다.

```text
5초 → 30초 → 5분 → DLQ
```

- 일시 오류만 retry Queue로 보냅니다. 이 규칙은 Task Queue뿐 아니라 Backend Jetson·AI Result Queue에도 동일하게 적용합니다.
- 식별 가능한 영구 validation 오류와 지원하지 않는 버전은 실패 결과를 남기고 ACK합니다. 식별할 수 없는 poison message만 DLQ로 격리합니다.
- AI Worker가 claim한 뒤 보낸 `FAILED` 종단 결과는 Broker transport retry 대상이 아닙니다. Backend는 일치하는 terminal intent와 결과를 한 번 저장하고, `retryable=true`, `cancelRequestedAt=null`, `retrySuppressedAt=null`, 최대 시도 횟수 미만일 때만 실패 attempt를 닫은 뒤 backoff를 적용하여 `attempt + 1`과 새 `messageId`의 Task outbox를 원자적으로 생성합니다.
- DLQ는 자동 무한 redrive하지 않습니다. 원인을 수정한 뒤 운영자가 명시적으로 재처리합니다.
- `publisher confirm + mandatory=true`로 Exchange binding이 없거나 Broker에 저장되지 않은 발행을 감지합니다.

### 9.4 Outbox와 유실 방지

Backend는 업무 데이터 변경과 outbox 메시지 생성을 같은 DB 트랜잭션으로 커밋합니다. 별도 publisher가 outbox를 읽어 RabbitMQ에 발행하고 publisher confirm 뒤 발행 완료로 표시합니다.

현재처럼 DB commit 뒤 프로세스 메모리에서 바로 발행하면 commit 직후 프로세스 또는 Broker 장애가 발생할 때 작업 메시지가 유실될 수 있습니다. persistent message만으로 이 구간을 막을 수 없습니다.

Jetson과 AI Worker도 후보·완료 결과를 로컬 outbox에 보관하고 publisher confirm 전에는 삭제하지 않습니다.

## 10. 취소와 장애 복구

### Jetson

- 더 높은 `assignmentRevision`의 `JETSON_REALTIME_SEARCH_STOP`으로 취소합니다.
- 재시작 때 `desiredRevision != appliedRevision`이면 추론 gate를 닫은 상태로 최신 desired snapshot 적용을 재개합니다. 로컬 pipeline 존재만 보고 gate를 열지 않습니다.
- Jetson 재시작·RabbitMQ 재연결 때 `GET /api/v2/device/realtime-search-assignments` 전체 스냅샷을 한 번 즉시 조회합니다.
- 메시지 유실·DLQ 누락을 복구하기 위해 ETag 조건부 전체 동기화를 주기적으로 유지합니다.
- 전체 스냅샷에 없는 로컬 할당은 중지합니다.

현재 `/api/v1/device/search-targets` 응답에는 새 계약의 `jobId`, `assignmentRevision`, 대상 Jetson, `streamRef`, model과 output prefix가 없으므로 그대로는 복구 기준으로 사용할 수 없습니다. v2 응답의 각 항목은 `JETSON_REALTIME_SEARCH_UPSERT`의 `jobId`와 payload 전체를 반환하고, 비활성 할당은 목록에서 제외합니다. v1은 전환 기간의 legacy 소비자 전용으로 유지합니다.

### AI Worker

- 대기 중 작업은 DB를 먼저 `CANCELLED`로 바꾸고, 늦게 소비된 메시지는 실행 lease claim이 거절되면 no-op ACK합니다.
- 실행 중 취소가 필요하면 terminal intent와 CAS한 뒤, 아직 finalizing이 아닐 때만 `cancelRequestedAt`과 cancel outbox를 같은 트랜잭션으로 저장하고 현재 lease의 `workerId` 전용 control Queue로 `AI_JOB_CANCEL`을 라우팅합니다. 이미 finalizing이면 `retrySuppressedAt`만 기록하고 현재 intent는 유지하며 control 메시지는 발행하지 않습니다.
- Worker는 프레임 또는 세그먼트 checkpoint마다 취소를 확인하고 terminal-intent를 `CANCELLED`로 등록한 뒤 종단 결과를 발행합니다.
- terminal intent가 없는 상태에서 lease가 만료되면 Backend watchdog은 `cancelRequestedAt`을 함께 CAS 검사합니다. 값이 있으면 `CANCELLED`로 종결하고 새 attempt를 만들지 않으며, 값이 없을 때만 현재 attempt를 `FAILED + WORKER_LOST(retryable=true)`로 닫고 정책 범위 안에서 새 `messageId`, `attempt + 1` 작업을 등록합니다.
- terminal intent가 이미 있으면 lease 만료와 무관하게 finalization watchdog만 동작하며 새 attempt를 만들지 않습니다.
- 이전 attempt가 늦게 보낸 진행·완료 결과는 현재 상태를 바꾸지 않습니다.

## 11. 보안과 네트워크

현재 Compose 구성은 RabbitMQ를 `127.0.0.1` 또는 Docker 내부 네트워크에만 두므로 외부 Jetson과 외부 GPU Worker가 바로 소비할 수 없습니다.

[dev Tailscale 연동 운영](<./Tailscale 연동 운영.md>)은 현재 HLS `8888`과 MinIO `9000`만 허용하고 RabbitMQ와 후보 REST 경로 변경은 범위에서 제외합니다. 따라서 이 문서의 RabbitMQ 직결은 기존 Grants만으로 동작하지 않으며, 아래 접근을 별도 변경으로 승인·구현해야 합니다.

- dev: `tag:eyesonu-jetson`과 외부 GPU 장비용 `tag:eyesonu-ai-worker`를 추가하고, 필요한 태그에서 `tag:eyesonu-dev-ec2`의 AMQP port로 향하는 단방향 Grant만 추가합니다.
- dev: Broker listener 또는 TCP proxy를 EC2의 Tailscale 주소에만 bind하고, Tailscale 밖의 공인 인터페이스에는 port를 열지 않습니다. EC2 내부 Docker AI Worker는 기존 내부 네트워크를 사용하므로 이 Grant가 필요 없습니다.
- prod: 사설망과 AMQPS `5671`을 함께 사용합니다.
- Tailscale에 직접 참여할 수 없는 Jetson은 내부 미디어 서버 Gateway가 RabbitMQ를 소비한 뒤 로컬망으로 전달합니다.

dev에서 Tailscale 암호화 구간의 AMQP `5672`를 임시 사용하려면 기존 Tailscale 운영 문서의 Grants와 인수 항목을 먼저 확장해야 하며, 장치별 RabbitMQ 계정과 최소 권한은 그대로 적용합니다. 공개 인터넷에 평문 AMQP `5672`나 Management UI `15672`를 노출하지 않습니다.

권한은 구성요소별로 분리합니다.

| 계정 | 읽기 권한 | 쓰기 권한 |
|---|---|---|
| Backend | Jetson·AI 결과 Queue | Task exchange 전체 |
| Jetson 장치 계정 | 자신의 Task Queue만 | 자신의 `result.jetson.{jetsonId}.#`만 |
| AI Worker 계정 | 해당 AI Task Queue와 자신의 Control Queue | `result.ai.{workerId}.#` |

일반 exchange resource 쓰기 권한만으로는 공유 topic exchange에서 특정 routing key만 허용할 수 없습니다. `eyesonu.result.exchange`에 RabbitMQ topic permission을 별도로 설정하여 장치 계정마다 위 패턴만 publish하도록 제한합니다.

모든 결과 메시지는 AMQP `user_id`를 설정하고, Backend는 Broker가 인증한 AMQP 계정 또는 mTLS 주체를 프로비저닝된 `jetsonId/workerId`와 대조합니다. JSON의 `producer.id`는 이 인증 주체와 일치할 때만 신뢰하며, payload 값만으로 발행자를 인증하지 않습니다.

메시지에는 다음 데이터를 넣지 않습니다.

- 신고자 이름·전화번호·이메일과 관리자 메모
- Device Key, RabbitMQ 비밀번호와 S3/MinIO secret
- 인증정보가 포함된 RTSP URL
- 만료되는 presigned URL
- 이미지·영상 바이너리와 큰 임베딩 벡터

Object Storage 권한은 구성요소별 service account와 필요한 prefix로 제한합니다. Worker가 업로드하는 object는 overwrite를 금지하고 checksum, content type, 크기를 Backend가 검증합니다.

## 12. 현재 구현과의 차이 및 전환 순서

### 12.1 현재 구현

현재 `dev`의 실제 흐름은 다음과 같습니다.

```text
Backend
 → search.target.exchange / search.target.updated
 → search.target.realtime.queue
 → Jetson이 GET /api/v1/device/search-targets
 → Jetson이 Object Storage 업로드
 → POST /api/v1/device/candidate-events
```

현재 RabbitMQ 메시지는 작업이 아니라 `commandId`, `eventType`, `caseId`, `updatedAt`, `occurredAt`만 가진 변경 알림입니다. AI Worker 작업·결과 Queue와 Backend 결과 소비자는 구현되어 있지 않습니다.

### 12.2 필요한 Backend·DB 변경

| 영역 | 필요한 변경 |
|---|---|
| Jetson 식별 | 1:1이어도 routing용 canonical `rabbit_node_id`를 별도 저장; 다대일이면 `jetson_devices`, `camera_jetson_assignments` 추가 |
| 실시간 할당 | `(caseId, cameraId, jetsonId)`별 `jobId`, desired state, `desired_revision`, `applied_revision`, `gate_closed_at`, 직전 revision grace 저장 |
| Jetson local state | durable command inbox·desired state·result outbox·retry scheduler와 revision별 `status_sequence` 구현; STOP gate 원자 저장 |
| Outbox/Inbox | Backend outbox와 결과 소비자 inbox 테이블, `messageId` UNIQUE |
| Rabbit 설정 | 대상별 Jetson Queue, AI Queue, 결과 Queue, Task·Result retry Queue와 DLQ, topic permission 선언 |
| Publisher | 고정 routing key 직접 발행을 대상별 outbox 발행으로 교체 |
| Result consumer | Jetson·AI 상태/후보/완료 소비자와 멱등 저장 구현 |
| AI 실행 lease | 인증 주체 기반 claim·renew·terminal-intent API와 `(jobId, attempt, executionId)` CAS, Worker 전용 control Queue 구현 |
| `analysis_jobs` | `progress`, `worker_id`, `execution_id`, `lease_expires_at`, `last_heartbeat_at`, `cancel_requested_at`, `retry_suppressed_at`, `terminal_intent_id`, `terminal_intent_at`, `terminal_intended_status`, `terminal_message_id`, `terminal_payload_fingerprint`, `terminal_result_type`, `terminal_result_object_key`, `terminal_result_sha256`, `finalization_deadline_at`, `completion_reported_at`, `result_manifest_key`, `error_code` 권장 |
| AI attempt 이력 | 자동 재시도와 늦은 결과를 감사할 수 있도록 `(job_id, attempt)` UNIQUE인 `analysis_job_attempts` 또는 동등한 불변 이력 저장 |
| AI 후보 staging | `(job_id, attempt, event_id)` UNIQUE, `candidate_key`, payload fingerprint, 승격·폐기 상태를 가진 staging 저장소 추가 |
| AI 완료 확정 | manifest의 예상 `eventId`가 모두 staging에 저장된 뒤 `(job_id, candidate_key)`로 공개 후보를 승격하고 `SUCCEEDED`로 전환 |
| 사건·검색 상태 | 후보 발견과 탐색 실행을 분리하고, 명시적 STOP 또는 사건 종료 때만 실시간 할당 비활성화 |
| 후보 추적성 | `source_type`, `analysis_job_id`, `recording_id`, `search_condition_id`, `candidate_key`, `tracker_session_id`, `model_version` 추가 |
| 후보 검증 | Jetson은 장치·카메라 소유권, AI는 유효한 `analysis_jobs` 스냅샷을 기준으로 별도 검증 |
| 복구 API | `/api/v2/device/realtime-search-assignments`에서 새 UPSERT와 같은 전체 스냅샷·ETag 제공 |

AI 후보를 현재 `CandidateEventCommandService`에 그대로 넣으면 미디어 서버 Device principal과 현재 사건의 `SEARCHING` 상태를 요구하므로 실패할 수 있습니다. AI 결과는 전용 내부 진입점에서 attempt staging에 저장하고, 성공 확정 때만 공통 후보 저장 로직으로 승격합니다.

Jetson 후보도 사건 상태가 `SEARCHING`인지 여부만으로 거부하지 않고, 해당 `jobId + assignmentRevision`의 실시간 할당이 활성 상태인지 검증해야 합니다. 그래야 후보 발견 후 사건 화면 상태가 바뀌어도 명시적 STOP 전까지 탐색을 계속할 수 있습니다.

이를 위해 현재 구현도 함께 바꿉니다.

- `CaseCommandService`: `SEARCHING → CANDIDATE_FOUND`만으로 `SEARCH_TARGET_DISABLED`를 발행하지 않고, 사건 종료 또는 명시적 검색 중지 때 할당을 비활성화합니다.
- `MissingCaseMapper` 검색 대상 조회: `cases.status = SEARCHING` 대신 활성 실시간 할당을 기준으로 v2 스냅샷을 만듭니다.
- `CandidateEventCommandService`: 사건 상태 단독 검사 대신 현재 applied revision, 직전 revision의 `detectedAt <= gateClosedAt`, STOP의 `detectedAt <= stoppedAt` 지연 결과 규칙을 검증합니다.

### 12.3 단계적 전환

1. JSON Schema와 공통 fixture를 저장소에 추가하고 Backend, Jetson, AI Worker CI에서 같은 계약을 검증합니다.
2. Backend outbox, 새 Exchange·Queue·DLQ·topic permission과 Jetson 대상 식별을 구현합니다.
3. 기존 알림과 새 Jetson 작업을 한 릴리스 동안 이중 발행하되 새 Jetson은 legacy 공용 Queue를 소비하지 않습니다.
4. Jetson 결과 Queue를 기존 후보 저장 서비스의 공통 내부 로직에 연결합니다.
5. `analysis_jobs` 생성 API·publisher, claim·renew·terminal-intent API, AI Worker 상태 소비자와 후보 staging·승격을 구현합니다.
6. v2 전체 할당 API를 복구 기준으로 추가하고, Rabbit 결과 경로가 안정될 때까지 `/api/v1/device/search-targets`와 `/api/v1/device/candidate-events`는 legacy 호환용으로 유지합니다.
7. 처리량·중복·DLQ·재연결 시험을 통과하면 legacy `search.target.realtime.queue` 발행을 중단합니다.

## 13. 완료 기준

- 사건·조건·카메라 변경 시 영향받는 Jetson 각각의 전용 Queue에 올바른 작업이 발행됩니다.
- 같은 명령이 재전달돼도 할당이 중복 생성되지 않고 오래된 revision이 최신 상태를 되돌리지 않습니다.
- Jetson은 후보가 없어도 명령을 ACK하며 실행 상태를 계속 보고합니다.
- Jetson UPSERT 적용 중에는 추론 gate가 닫히고, 성공 뒤에만 `appliedRevision`이 바뀌어 새 revision 후보가 시작됩니다.
- Jetson이 STOP을 ACK한 뒤 자원 정리에 실패해도 신규 추론·후보 gate는 닫힌 채 local retry가 계속됩니다.
- 녹화본 하나당 AI 분석 작업 하나가 Worker 복제본 사이에 경쟁 분배되고, 중복 전달은 lease와 `jobId + attempt`로 무해하게 처리됩니다.
- Worker 장애·재연결·timeout·관리 재시도에서도 `jobId + attempt`로 상태가 일관됩니다.
- AI 종단 이벤트가 Result Queue에서 lease보다 오래 지연돼도 terminal intent 때문에 `WORKER_LOST` 재시도가 생성되지 않습니다.
- 실행 중 취소 뒤 Worker가 사라져도 `cancelRequestedAt` 때문에 새 attempt가 생성되지 않습니다.
- Jetson과 AI 후보는 `eventId`로 전송 중복을 제거하고, AI 재시도 후보는 안정적인 `candidateKey`와 staging 승격으로 중복·부분 노출을 막습니다.
- 이미지·영상은 RabbitMQ에 들어가지 않고 Object Storage object key와 검증 정보만 전달됩니다.
- unroutable 메시지, 최대 재시도 초과와 poison message가 DLQ에서 확인됩니다.
- RabbitMQ가 일시 중단돼도 DB outbox를 통해 작업이 복구됩니다.
- 외부 Jetson은 dev의 Tailscale ACL 또는 운영 사설망·AMQPS와 장치별 최소 권한 계정으로만 Broker에 접근합니다.

## 14. RabbitMQ 공식 참고 문서

- [Authentication, Authorisation, Access Control](https://www.rabbitmq.com/docs/access-control)
- [Consumers and Single Active Consumer](https://www.rabbitmq.com/docs/consumers)
- [Consumer Acknowledgements and Publisher Confirms](https://www.rabbitmq.com/docs/confirms)
- [Configurable Limits and consumer timeout](https://www.rabbitmq.com/docs/limits)
