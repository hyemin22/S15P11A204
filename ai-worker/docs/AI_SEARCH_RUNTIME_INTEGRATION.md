# 과거 CCTV 실종자 후보 검색 런타임 적용

현재 배포 경로는 `hybrid-solider-clip-v1`이다. 중앙 워커가 MinIO/S3에서 녹화
영상과 참조 사진을 내려받고, GPU 런타임이 사람 track별 후보를 만든 뒤 crop,
시점, bbox, 점수를 중앙 백엔드로 반환한다. 모델 프로세스는 중앙 워커와
분리되어 있어 SOLIDER, CLIP, Qwen 체크포인트를 바꿔도 Spring API와 저장소
계약은 바뀌지 않는다.

Sonnet 보조 헤드는 운영 경로에 승격하지 않았다. 동일한 group-heldout 비교에서
baseline `0.856410`보다 Sonnet `0.830769`가 낮았기 때문이다. 선택 결과와
체크포인트 해시는
[`training/candidate_runtime_selection.json`](../training/candidate_runtime_selection.json)에
고정했다.

## 서비스 안에서 맡는 역할

```mermaid
flowchart LR
    A["관리자 실종자 정보와 참조 사진"] --> B["중앙 백엔드 검색 작업"]
    C["MTX가 저장한 과거 영상"] --> D["MinIO 또는 S3"]
    B --> E["AI 검색 워커가 lease claim"]
    D --> E
    E --> F["GPU 후보 런타임"]
    F --> G["YOLO 사람 검출과 ByteTrack"]
    G --> H["track 단위 사람 crop"]
    H --> I["SOLIDER ReID 참조사진 점수"]
    H --> J["CLIP ViT-L/14 인상착의 점수"]
    I --> K["track Top-3 평균과 Top-K 후보"]
    J --> K
    K --> L["crop, frameOffsetMs, bbox, similarity"]
    L --> D
    L --> B
    B --> M["프론트 후보 시점과 카메라 경로"]
```

이 런타임의 출력은 후보 검색 결과다. `similarity` 하나만으로 동일인을 자동
확정하지 않는다. 중앙 서비스는 임계값 이상 후보를 보여주고, 운영 검수 또는
별도의 calibrated decision 단계가 최종 판정을 맡아야 한다.

## 모델 처리 순서

1. YOLO11s가 영상에서 `person`만 검출한다.
2. ByteTrack이 프레임의 검출 결과를 사람 track으로 묶는다.
3. 각 track에서 최대 12장의 사람 crop을 0.75초 간격으로 저장한다.
4. 참조 사진이 있으면 SOLIDER-ReID Swin-Base가 같은 사람 유사도를 계산한다.
5. 인상착의 문장이 있으면 CLIP ViT-L/14가 문장과 crop의 의미 유사도를 계산한다.
6. 두 증거가 모두 있으면 `SOLIDER 0.75 + CLIP 0.25`로 결합한다.
7. track 안에서 점수가 높은 3개 프레임을 평균하고 전체 Top-20 track을 반환한다.

사건에 참조 사진이 없으면 CLIP 문장 검색만 사용한다. 사진과 인상착의가 모두
없으면 추론을 거부한다. crop은 워커가 만든 임시 작업 디렉터리 안에서만
허용되며 중앙 워커가 `ai-results/{jobId}/...` 경로로 업로드한다.

## GPU 서버 환경

GPU 서버의 `qwen3vl` Python 환경에서 다음 런타임이 필요하다.

- CUDA가 활성화된 PyTorch와 torchvision
- transformers, Pillow, NumPy
- ultralytics, opencv-python-headless
- SOLIDER-ReID 저장소와 MSMT17 Swin-Base 체크포인트
- 이 저장소를 editable 설치한 `qwen_backend` 패키지

환경변수는 `.env.example`의 `QWEN_CANDIDATE_*` 항목을 기준으로 설정한다.
비밀키는 이 런타임에 넣지 않는다. S3/MinIO 자격증명과 중앙 서버 Device Key는
중앙 워커의 비밀 저장소에서 주입한다.

```bash
cd /home/j-i15a204/qwen3vl-backend
/home/j-i15a204/.conda/envs/qwen3vl/bin/python -m pip install -e .

export QWEN_CANDIDATE_MODEL_KEY=hybrid-solider-clip-v1
export QWEN_CANDIDATE_DEVICE=cuda
export QWEN_CANDIDATE_YOLO_WEIGHTS=yolo11s.pt
export QWEN_CANDIDATE_REID_CHECKPOINT=/home/j-i15a204/models/solider_reid/swin_base_msmt17.pth
export SOLIDER_REID_ROOT=/home/j-i15a204/SOLIDER-REID
export QWEN_CANDIDATE_CLIP_CHECKPOINT=openai/clip-vit-large-patch14

/home/j-i15a204/.conda/envs/qwen3vl/bin/python \
  -m qwen_backend.candidate_runtime_cli --health
```

정상 preflight는 `ready: true`와 빈 `reasons` 배열을 출력하고 종료 코드 0을
반환한다. CUDA, SOLIDER 저장소, 체크포인트 중 하나라도 없으면 종료 코드 2로
실패한다.

## 중앙 AI 워커 설정

`S15P11A204/apps/ai-search-worker/.env`에 다음 값을 설정한다.

```dotenv
EYESONU_AI_MODEL_BACKEND=eyesonu_ai_worker.command_candidate_model:create_model
EYESONU_AI_COMMAND_MODEL_KEY=hybrid-solider-clip-v1
EYESONU_AI_COMMAND_MODEL_EXECUTABLE=/home/j-i15a204/.conda/envs/qwen3vl/bin/python
EYESONU_AI_COMMAND_MODEL_ARGUMENTS=["-m","qwen_backend.candidate_runtime_cli"]
EYESONU_AI_COMMAND_MODEL_WORKING_DIRECTORY=/home/j-i15a204/qwen3vl-backend
EYESONU_AI_COMMAND_MODEL_TIMEOUT_SECONDS=1800

EYESONU_AI_STORAGE_BACKEND=s3
EYESONU_AI_S3_REGION=ap-northeast-2
EYESONU_AI_S3_BUCKET=eyesonu-media
EYESONU_AI_S3_PATH_STYLE=false
EYESONU_AI_AUTO_POLL=true
```

AWS S3는 IAM role 또는 AWS 기본 자격증명 체인을 사용한다. MinIO를 쓸 때만
endpoint, path-style, access key, secret key를 추가한다. 중앙 서버에서 발급한
AI worker 전용 Device Key는 `EYESONU_AI_DEVICE_KEY`로 주입한다.

```bash
cd /path/to/S15P11A204/apps/ai-search-worker
uv sync --frozen
uv run uvicorn eyesonu_ai_worker.main:app --host 0.0.0.0 --port 8000
```

확인은 다음 순서로 한다.

```bash
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
curl -fsS -X POST http://127.0.0.1:8000/v1/worker/run-once
```

`ready`가 503이면 모델 명령, 작업 디렉터리 또는 실행 파일 경로가 잘못된
상태다. 추론 프로세스의 비정상 종료는 작업에
`MODEL_INFERENCE_FAILED`, 시간 초과는 `MODEL_TIMEOUT`, 계약이 다른 JSON은
`MODEL_RESPONSE_INVALID`로 기록된다.

## Sonnet 승격 기준

Sonnet은 API/CLI 응답으로 속성 pseudo-label을 만드는 black-box teacher다.
teacher의 logit이나 내부 feature를 받는 전통적인 logit KD가 아니다. 따라서
후보 검색 모델에 넣을 때도 새 이름이나 PA-100K 훈련 점수만 보고 승격하지
않는다.

| 기준 | baseline | Sonnet | 판정 |
|---|---:|---:|---|
| 같은 checkpoint replay의 CCTV proxy group-heldout | 0.856410 | 0.830769 | baseline 유지 |
| 차이 |  | -0.025641 | 개선 없음 |
| promotion gate |  | false | 승격 금지 |
| project CCTV gate |  | false | 승격 금지 |

`candidate_model_selection.select_candidate_model()`은 Sonnet 점수가 같은
held-out 프로토콜에서 baseline보다 높고, promotion gate와 project CCTV
gate가 모두 통과할 때만 `selected_attribute_head=sonnet`을 반환한다. 새
Sonnet 학습 결과를 같은 JSON 계약으로 넣으면 이 테스트를 그대로 재사용할 수
있다.

## 모델 교체

중앙 워커가 의존하는 출력은 다음 여섯 필드뿐이다.

- `candidateKey`
- `frameOffsetMs`
- `similarity`
- `cropPath`
- `boundingBox`
- `attributeSummary`

새 Qwen, Gemma, ReID 모델을 적용할 때
`CandidateRuntimeEngine.analyze()`가 이 계약을 반환하게 만들고
`EYESONU_AI_COMMAND_MODEL_KEY`를 새 버전으로 바꾼다. 중앙 백엔드, S3/MinIO
경로, 프론트 응답은 수정하지 않는다. 동일 데이터 split과 같은 threshold
정책에서 기존 모델보다 좋아졌다는 결과가 있어야 운영 key를 바꾼다.

## 검증 명령

```bash
cd /home/j-i15a204/qwen3vl-backend
uv run pytest
uv run ruff check .
uv run basedpyright

cd /path/to/S15P11A204/apps/ai-search-worker
uv run pytest
uv run ruff check .
uv run basedpyright
```

모델 정확도 검증과 서비스 연결 검증은 분리한다. 이 문서의 preflight와
`run-once`가 통과하면 파일·작업·crop 반환 경로가 동작한다는 뜻이다. 일반화
85%는 별도의 identity/track-heldout 평가 결과로만 판정한다.
