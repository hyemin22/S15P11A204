# EYES:ON U AI Worker

`ai-worker`는 중앙 AI 처리 서버에서 과거 영상을 검색하고, 개발용 USB 카메라에서
인상착의 기반 후보 탐색을 검증하는 Python 워커입니다. 모델 구현은 교체 가능한
경계 뒤에 두어 SOLIDER, CLIP, Qwen 계열 모델을 바꾸더라도 백엔드 계약을 유지합니다.

현재 실시간 데모는 사람의 신원을 확정하지 않습니다. YOLO 추적 결과에
CLIP ViT-L/14와 색상 규칙을 적용해 `인상착의 유사도 높음`, `인상착의 재검토`,
`인상착의 유사도 낮음`을 표시하는 후보 선별 도구입니다. 화면의 유사도점수는 보정된
확률이 아닌 휴리스틱 증거 점수입니다.

## 바로 실행

Windows와 NVIDIA GPU 기준입니다. Python 3.11 이상과
[uv](https://docs.astral.sh/uv/)가 필요합니다.

```powershell
cd ai-worker
uv sync --group realtime --frozen
New-Item -ItemType Directory -Force models
# 검증된 yolo11n.pt 파일을 models/yolo11n.pt에 배치
uv run --group realtime eyesonu-realtime
```

기본 프로필은 다음 인상착의입니다.

> 회색 반팔, 검은색 바지, 안경, 넘긴 머리

실행 후 조작:

- `Q` 또는 `ESC`: 종료
- `S`: 현재 대시보드 화면 저장
- 기본 저장 위치: `artifacts/realtime_demo/latest.jpg`
- 자동 저장은 기본적으로 꺼져 있음

다른 카메라나 YOLO 가중치를 지정할 수 있습니다.

```powershell
uv run --group realtime eyesonu-realtime `
  --camera-index 1 `
  --yolo-weights models/yolo11n.pt `
  --auto-save-interval 30 `
  --evidence-path artifacts/realtime_demo/camera-1.jpg
```

현재 프로필의 속성 정의와 CLIP 프롬프트는
`src/qwen_backend/realtime_models.py`의 `AppearanceProfile.default_demo()`에 함께
있습니다. 화면 문구만 바꾸고 프롬프트를 그대로 두는 불일치를 막기 위해 실시간 CLI는
부분적인 프로필 덮어쓰기를 허용하지 않습니다.

자세한 판정 의미와 운영 제한은
[실시간 USB 카메라 인상착의 유사도 가이드](docs/REALTIME_WEBCAM_DEMO.md)를 참고하세요.

## 중앙 AI 처리 서버 실행

환경 변수는 `.env.example`을 기준으로 별도 `.env`에 넣습니다. 실제 키와 인증 정보는
저장소에 커밋하지 않습니다.

```powershell
uv sync --frozen
uv run uvicorn qwen_backend.main:app --host 0.0.0.0 --port 8080
```

중앙 AI 워커의 기본 흐름은 다음과 같습니다.

1. 백엔드가 사건번호와 MinIO/S3 객체 정보를 전달합니다.
2. 워커가 입력 영상을 로컬 작업 디렉터리로 가져옵니다.
3. 모델 어댑터가 사람 트랙과 후보점수를 계산합니다.
4. 후보 crop, 프레임 시점, 바운딩 박스와 모델 메타데이터를 반환합니다.
5. 백엔드가 결과를 DB와 프론트 후보 검토 화면에 연결합니다.

API와 저장소 연동 계약은 다음 문서에 정리되어 있습니다.

- [AI 검색 런타임 연동](docs/AI_SEARCH_RUNTIME_INTEGRATION.md)
- [모델 선택과 증류 결정](docs/MODEL_SELECTION_AND_DISTILLATION_DECISION.md)
- [SOLIDER 서버 속성 통합](docs/SOLIDER_SERVER_ATTRIBUTE_INTEGRATION.md)

## 검증

```powershell
uv run --group realtime pytest -q
uv run --group realtime ruff check src tests
uv run --group realtime basedpyright
uv lock --check
```

기본 테스트는 모델 가중치·원본 CCTV crop·대형 실행 노트북 없이 재현 가능한 배포 계약만
실행합니다. 별도 연구 데이터 번들이 준비된 환경에서는 다음 명령으로 보존된
track-heldout/person-crop 산출물 계약도 검증합니다.

```powershell
uv run --group realtime pytest -q -m external_research_artifact `
  -o "addopts="
```

실시간 데모의 CLI 경계도 확인합니다.

```powershell
uv run --group realtime eyesonu-realtime --help
uv run --group realtime eyesonu-realtime --camera-index 99 --headless --max-frames 1
```

두 번째 명령은 카메라 열기 실패를 한 줄 오류로 반환하는 음수 경로입니다.

## 모델 파일과 데이터 정책

- YOLO 가중치는 `models/` 아래에만 배치하고
  `configs/realtime_model_manifest.json`의 SHA-256과 일치해야 합니다. 미등록 파일,
  URL, 변조된 파일은 실행 전에 거부합니다.
- CLIP ViT-L/14 체크포인트는 Hugging Face 캐시를 사용합니다.
- 모델 가중치, `.env`, 원본 CCTV 영상, 사람 crop, 실시간 캡처 이미지는 Git에 넣지
  않습니다.
- `artifacts/`, 실험 데이터와 체크포인트는 재현 문서만 남기고 파일 자체는 외부
  저장소에서 관리합니다.
- 후보점수 임계값은 로컬 데모용입니다. 실제 서비스의 자동 판정 임계값은
  identity/track-heldout 데이터와 독립 검수 결과로 별도 보정해야 합니다.

## 디렉터리

```text
ai-worker/
├─ src/qwen_backend/     FastAPI, 모델 어댑터, 실시간 데모
├─ tests/                계약·점수·런타임 회귀 테스트
├─ scripts/              데이터 준비, 학습, 평가 도구
├─ configs/              모델·실험 설정
├─ deployment/           GPU 서버 실행 구성
└─ docs/                 연동·학습·운영 문서
```
