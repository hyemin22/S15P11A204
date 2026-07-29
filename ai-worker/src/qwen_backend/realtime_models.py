from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

ColorTarget = Literal["navy", "gray", "black"]


class DecisionBand(StrEnum):
    CANDIDATE = "candidate"
    REVIEW = "review"
    MISMATCH = "mismatch"


@dataclass(frozen=True, slots=True)
class AppearanceProfile:
    description_ko: str
    clip_query_en: str
    exclusion_query_en: str
    top_color_target: ColorTarget
    top_color_label_ko: str
    bottom_color_target: ColorTarget
    bottom_color_label_ko: str
    hair_label_ko: str
    hair_positive_en: str
    hair_negative_en: str
    upper_style_label_ko: str
    upper_style_positive_en: str
    upper_style_negative_en: str

    @classmethod
    def default_demo(cls) -> AppearanceProfile:
        return cls(
            description_ko="회색 반팔, 검은색 바지, 안경, 넘긴 머리",
            clip_query_en=(
                "a person with swept-back hair wearing eyeglasses, "
                "a gray short-sleeve shirt, and black pants"
            ),
            exclusion_query_en=(
                "a person in different-colored clothes with no glasses and a different hairstyle"
            ),
            top_color_target="gray",
            top_color_label_ko="회색 상의",
            bottom_color_target="black",
            bottom_color_label_ko="검은 바지",
            hair_label_ko="넘긴 머리",
            hair_positive_en="a portrait with swept-back or side-parted hair and visible forehead",
            hair_negative_en="a portrait with straight bangs covering the forehead",
            upper_style_label_ko="반팔",
            upper_style_positive_en="a short-sleeve shirt with bare forearms",
            upper_style_negative_en="a long-sleeve shirt, sweater, or jacket",
        )


@dataclass(frozen=True, slots=True)
class AttributeEvidence:
    top_color: float | None
    bottom_color: float | None
    glasses: float | None
    hair: float | None
    upper_style: float | None
    holistic: float | None


@dataclass(frozen=True, slots=True)
class MatchDecision:
    band: DecisionBand
    score: float
    required_color_score: float | None
    required_semantic_score: float | None


@dataclass(frozen=True, slots=True)
class TrackState:
    evidence: AttributeEvidence
    observations: int
    decision: MatchDecision


@dataclass(frozen=True, slots=True)
class BoundingBox:
    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True, slots=True)
class RealtimeMatch:
    track_id: int
    box: BoundingBox
    detection_confidence: float
    state: TrackState


@dataclass(frozen=True, slots=True)
class FrameInference:
    matches: tuple[RealtimeMatch, ...]
    inference_ms: float


class CameraOpenError(Exception):
    def __init__(self, camera_index: int) -> None:
        super().__init__(f"카메라 인덱스 {camera_index}를 열 수 없습니다.")


class FrameReadError(Exception):
    def __init__(self, camera_index: int) -> None:
        super().__init__(
            f"카메라 인덱스 {camera_index}에서 프레임을 읽지 못했습니다."
        )
