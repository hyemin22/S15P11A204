from __future__ import annotations

import time
from pathlib import Path
from typing import Annotated

import cv2
import torch
import typer
from rich.console import Console

from qwen_backend.realtime_hud import render_dashboard
from qwen_backend.realtime_models import (
    AppearanceProfile,
    CameraOpenError,
    FrameReadError,
)
from qwen_backend.realtime_vision import RealtimeVisionConfig, RealtimeVisionEngine

WINDOW_NAME = "EYES:ON U - 실시간 인상착의 유사도 탐색"
app = typer.Typer(add_completion=False, no_args_is_help=True)
console = Console()


def _open_camera(camera_index: int) -> cv2.VideoCapture:
    capture = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
    if not capture.isOpened():
        raise CameraOpenError(camera_index=camera_index)
    capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    capture.set(cv2.CAP_PROP_FPS, 30)
    return capture


def _device_name(device: str) -> str:
    if device.startswith("cuda") and torch.cuda.is_available():
        return f"GPU  {torch.cuda.get_device_name(0)}"
    return f"Device  {device}"


@app.command()
def run(
    camera_index: Annotated[int, typer.Option("--camera-index", min=0)] = 0,
    yolo_weights: Annotated[str, typer.Option("--yolo-weights")] = "models/yolo11n.pt",
    device: Annotated[str, typer.Option("--device")] = "cuda",
    evidence_path: Annotated[
        Path,
        typer.Option("--evidence-path"),
    ] = Path("artifacts/realtime_demo/latest.jpg"),
    max_frames: Annotated[int, typer.Option("--max-frames", min=0)] = 0,
    auto_save_interval: Annotated[
        int,
        typer.Option(
            "--auto-save-interval",
            min=0,
            help="0이면 자동 저장을 끕니다. 양수이면 지정 프레임 간격으로 저장합니다.",
        ),
    ] = 0,
    headless: Annotated[bool, typer.Option("--headless")] = False,
) -> None:
    profile = AppearanceProfile.default_demo()
    capture = _open_camera(camera_index)
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    console.print(f"[cyan]카메라 {camera_index} 연결 완료[/cyan]")
    console.print("[cyan]YOLO + CLIP ViT-L/14 모델을 GPU에 올리는 중[/cyan]")
    engine = RealtimeVisionEngine(
        profile,
        RealtimeVisionConfig(
            yolo_weights=yolo_weights,
            device=device,
        ),
    )
    console.print(f"[green]실시간 추론 시작[/green]  {profile.description_ko}")

    frame_number = 0
    smoothed_fps = 0.0
    last_tick = time.perf_counter()
    try:
        if not headless:
            cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(WINDOW_NAME, 1420, 760)
        while True:
            ok, frame = capture.read()
            if not ok:
                raise FrameReadError(camera_index=camera_index)
            inference = engine.process(frame, frame_number)
            now = time.perf_counter()
            instant_fps = 1.0 / max(now - last_tick, 1e-6)
            smoothed_fps = (
                instant_fps if frame_number == 0 else smoothed_fps * 0.9 + instant_fps * 0.1
            )
            last_tick = now
            dashboard = render_dashboard(
                frame,
                profile,
                inference,
                camera_index=camera_index,
                fps=smoothed_fps,
                device_name=_device_name(device),
                auto_save_interval=auto_save_interval,
            )
            if auto_save_interval > 0 and frame_number % auto_save_interval == 0:
                if not cv2.imwrite(str(evidence_path), dashboard):
                    raise OSError(f"preview_write_failed: {evidence_path.name}")
            if not headless:
                cv2.imshow(WINDOW_NAME, dashboard)
                key = cv2.waitKey(1) & 0xFF
                if key in (ord("q"), 27):
                    break
                if key == ord("s") and not cv2.imwrite(str(evidence_path), dashboard):
                    raise OSError(f"preview_write_failed: {evidence_path.name}")
            frame_number += 1
            if max_frames > 0 and frame_number >= max_frames:
                break
    finally:
        capture.release()
        if not headless:
            cv2.destroyAllWindows()
    console.print(f"[green]종료[/green]  프레임={frame_number}  저장경로={evidence_path}")


def main() -> None:
    try:
        app()
    except (CameraOpenError, FrameReadError) as error:
        console.print(f"[red]{error}[/red]")
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
