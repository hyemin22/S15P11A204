from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import cast

import numpy as np
import torch
from PIL import Image
from transformers import AutoProcessor, CLIPModel

from qwen_backend.realtime_model_security import verified_yolo_weights
from qwen_backend.realtime_models import (
    AppearanceProfile,
    AttributeEvidence,
    BoundingBox,
    FrameInference,
    RealtimeMatch,
    TrackState,
)
from qwen_backend.realtime_protocols import (
    ClipModelFactory,
    Detector,
    ProcessorFactory,
)
from qwen_backend.realtime_scoring import (
    color_match_score,
    resolve_frame_ambiguity,
    update_track,
)

os.environ["ULTRALYTICS_SAFE_LOAD"] = "1"


@dataclass(frozen=True, slots=True)
class RealtimeVisionConfig:
    clip_checkpoint: str = "openai/clip-vit-large-patch14"
    clip_revision: str = "32bd64288804d66eefd0ccbe215aa642df71cc41"
    yolo_weights: str = "models/yolo11n.pt"
    model_directory: str = "models"
    model_manifest: str = "configs/realtime_model_manifest.json"
    device: str = "cuda"
    confidence: float = 0.30
    image_size: int = 640
    score_every_frames: int = 4
    track_ttl_frames: int = 90


class ClipAttributeScorer:
    def __init__(
        self,
        profile: AppearanceProfile,
        config: RealtimeVisionConfig,
    ) -> None:
        self._profile = profile
        self._device = torch.device(config.device)
        processor_factory = cast(ProcessorFactory, AutoProcessor)
        self._processor = processor_factory.from_pretrained(
            config.clip_checkpoint,
            revision=config.clip_revision,
            local_files_only=True,
            use_fast=False,
        )
        model_factory = cast(ClipModelFactory, CLIPModel)
        model = model_factory.from_pretrained(
            config.clip_checkpoint,
            revision=config.clip_revision,
            dtype=torch.float16,
            local_files_only=True,
            use_safetensors=True,
        )
        self._model = cast(
            CLIPModel,
            torch.nn.Module.to(model, device=self._device),
        ).eval()
        prompts = (
            profile.clip_query_en,
            profile.exclusion_query_en,
            "a close-up portrait with clearly visible eyeglass frames",
            "a close-up portrait with bare eyes and unobstructed face",
            profile.hair_positive_en,
            profile.hair_negative_en,
            profile.upper_style_positive_en,
            profile.upper_style_negative_en,
        )
        text_inputs = self._processor(text=prompts, return_tensors="pt", padding=True)
        text_inputs = {name: value.to(self._device) for name, value in text_inputs.items()}
        with torch.inference_mode():
            features = self._model.get_text_features(**text_inputs)
            self._text_features = torch.nn.functional.normalize(features, dim=-1)
            self._logit_scale = self._model.logit_scale.exp().clamp(max=100.0)

    @staticmethod
    def _regions(crop_bgr: np.ndarray) -> tuple[np.ndarray, ...]:
        height, width = crop_bgr.shape[:2]
        head = crop_bgr[
            : max(1, round(height * 0.36)),
            round(width * 0.16) : max(round(width * 0.84), 1),
        ]
        upper = crop_bgr[
            round(height * 0.18) : max(round(height * 0.62), 1),
            round(width * 0.10) : max(round(width * 0.90), 1),
        ]
        lower = crop_bgr[
            round(height * 0.52) : max(round(height * 0.98), 1),
            round(width * 0.16) : max(round(width * 0.84), 1),
        ]
        return crop_bgr, head, upper, lower

    def score(self, crop_bgr: np.ndarray) -> AttributeEvidence:
        full, head, upper, lower = self._regions(crop_bgr)
        height, width = crop_bgr.shape[:2]
        pants_are_visible = height >= width * 1.3
        images = [
            Image.fromarray(np.ascontiguousarray(region[:, :, ::-1]))
            for region in (full, head, upper)
        ]
        image_inputs = self._processor(images=images, return_tensors="pt")
        pixel_values = image_inputs["pixel_values"].to(
            self._device,
            dtype=self._model.dtype,
        )
        with torch.inference_mode():
            features = self._model.get_image_features(
                pixel_values=cast(torch.FloatTensor, pixel_values)
            )
            image_features = torch.nn.functional.normalize(features, dim=-1)
            logits = self._logit_scale * image_features @ self._text_features.T

        def pair_score(image_index: int, positive: int, negative: int) -> float:
            pair = logits[image_index, [positive, negative]].float()
            return float(torch.softmax(pair, dim=0)[0].cpu())

        return AttributeEvidence(
            top_color=color_match_score(upper, target=self._profile.top_color_target),
            bottom_color=(
                color_match_score(lower, target=self._profile.bottom_color_target)
                if pants_are_visible
                else None
            ),
            glasses=pair_score(1, 2, 3),
            hair=pair_score(1, 4, 5),
            upper_style=pair_score(2, 6, 7),
            holistic=pair_score(0, 0, 1),
        )


class RealtimeVisionEngine:
    def __init__(
        self,
        profile: AppearanceProfile,
        config: RealtimeVisionConfig,
    ) -> None:
        from ultralytics import YOLO

        self._config = config
        self._detector = cast(Detector, YOLO(verified_yolo_weights(config)))
        self._scorer = ClipAttributeScorer(profile, config)
        self._states: dict[int, TrackState] = {}
        self._last_scored: dict[int, int] = {}

    def _expire_stale_tracks(self, frame_number: int) -> None:
        stale_track_ids = tuple(
            track_id
            for track_id, last_scored in self._last_scored.items()
            if frame_number - last_scored > self._config.track_ttl_frames
        )
        for track_id in stale_track_ids:
            self._states.pop(track_id, None)
            self._last_scored.pop(track_id, None)

    def process(self, frame_bgr: np.ndarray, frame_number: int) -> FrameInference:
        started = time.perf_counter()
        self._expire_stale_tracks(frame_number)
        results = self._detector.track(
            source=frame_bgr,
            persist=True,
            classes=[0],
            conf=self._config.confidence,
            imgsz=self._config.image_size,
            tracker="bytetrack.yaml",
            device=self._config.device,
            verbose=False,
        )
        result = results[0]
        boxes = result.boxes
        if boxes is None or boxes.id is None:
            elapsed = (time.perf_counter() - started) * 1_000
            return FrameInference(matches=(), inference_ms=elapsed)

        coordinates = boxes.xyxy.detach().cpu().numpy().astype(np.int32)
        confidences = boxes.conf.detach().cpu().numpy().astype(np.float32)
        track_ids = boxes.id.detach().cpu().numpy().astype(np.int32)
        matches: list[RealtimeMatch] = []
        height, width = frame_bgr.shape[:2]
        for coordinates_row, confidence, track_id in zip(
            coordinates,
            confidences,
            track_ids,
            strict=True,
        ):
            left, top, right, bottom = (
                max(0, int(coordinates_row[0])),
                max(0, int(coordinates_row[1])),
                min(width, int(coordinates_row[2])),
                min(height, int(coordinates_row[3])),
            )
            crop = frame_bgr[top:bottom, left:right]
            box_area = (right - left) * (bottom - top)
            if crop.size == 0 or box_area < height * width * 0.01:
                continue
            track_id = int(track_id)
            previous = self._states.get(track_id)
            should_score = (
                previous is None
                or frame_number - self._last_scored.get(track_id, -999)
                >= self._config.score_every_frames
            )
            if should_score:
                state = update_track(previous, self._scorer.score(crop))
                self._states[track_id] = state
                self._last_scored[track_id] = frame_number
            else:
                assert previous is not None
                state = previous
            matches.append(
                RealtimeMatch(
                    track_id=track_id,
                    box=BoundingBox(left=left, top=top, right=right, bottom=bottom),
                    detection_confidence=float(confidence),
                    state=state,
                )
            )
        matches.sort(key=lambda item: item.state.decision.score, reverse=True)
        elapsed = (time.perf_counter() - started) * 1_000
        resolved = resolve_frame_ambiguity(tuple(matches))
        return FrameInference(matches=resolved, inference_ms=elapsed)
