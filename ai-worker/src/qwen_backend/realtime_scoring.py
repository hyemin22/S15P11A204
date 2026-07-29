from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from qwen_backend.realtime_models import (
    AttributeEvidence,
    ColorTarget,
    DecisionBand,
    MatchDecision,
    RealtimeMatch,
    TrackState,
)


@dataclass(frozen=True, slots=True)
class DecisionThresholds:
    candidate: float = 0.70
    review: float = 0.52
    required_color: float = 0.45
    required_semantic: float = 0.55
    stable_observations: int = 3
    smoothing_alpha: float = 0.35
    candidate_margin: float = 0.08


DEFAULT_THRESHOLDS = DecisionThresholds()


def _clamp(score: float) -> float:
    return min(1.0, max(0.0, score))


def color_match_score(region_bgr: NDArray[np.uint8], *, target: ColorTarget) -> float:
    if region_bgr.size == 0:
        return 0.0
    pixels = region_bgr.reshape(-1, 3).astype(np.float32)
    blue = pixels[:, 0]
    green = pixels[:, 1]
    red = pixels[:, 2]

    if target == "navy":
        mask = (
            (blue >= 45.0)
            & (blue <= 180.0)
            & (blue >= green * 1.25)
            & (blue >= red * 1.55)
            & (green <= 130.0)
        )
    elif target == "black":
        maximum = pixels.max(axis=1)
        minimum = pixels.min(axis=1)
        mask = (maximum <= 85.0) & ((maximum - minimum) <= 45.0)
    else:
        maximum = pixels.max(axis=1)
        minimum = pixels.min(axis=1)
        brightness = pixels.mean(axis=1)
        mask = (
            (brightness >= 45.0)
            & (brightness <= 190.0)
            & ((maximum - minimum) <= 32.0)
        )

    return _clamp(float(np.mean(mask)) * 1.6)


def evaluate_attributes(
    evidence: AttributeEvidence,
    thresholds: DecisionThresholds = DEFAULT_THRESHOLDS,
) -> MatchDecision:
    weighted_evidence = (
        (evidence.top_color, 0.24),
        (evidence.bottom_color, 0.22),
        (evidence.glasses, 0.16),
        (evidence.hair, 0.14),
        (evidence.upper_style, 0.14),
        (evidence.holistic, 0.10),
    )
    observed = tuple(
        (value, weight) for value, weight in weighted_evidence if value is not None
    )
    observed_weight = sum(weight for _, weight in observed)
    score = _clamp(
        sum(value * weight for value, weight in observed) / observed_weight
        if observed_weight
        else 0.0
    )
    top_color = evidence.top_color
    bottom_color = evidence.bottom_color
    required_color_score: float | None
    if top_color is None or bottom_color is None:
        required_color_score = None
    else:
        required_color_score = min(top_color, bottom_color)
    required_colors_known = required_color_score is not None
    glasses = evidence.glasses
    hair = evidence.hair
    upper_style = evidence.upper_style
    required_semantic_score: float | None
    if glasses is None or hair is None or upper_style is None:
        required_semantic_score = None
    else:
        required_semantic_score = min(glasses, hair, upper_style)

    if (
        score >= thresholds.candidate
        and required_color_score is not None
        and required_color_score >= thresholds.required_color
        and required_semantic_score is not None
        and required_semantic_score >= thresholds.required_semantic
    ):
        band = DecisionBand.CANDIDATE
    elif not required_colors_known or required_semantic_score is None:
        band = DecisionBand.REVIEW
    elif score >= thresholds.review:
        band = DecisionBand.REVIEW
    else:
        band = DecisionBand.MISMATCH
    return MatchDecision(
        band=band,
        score=round(score, 4),
        required_color_score=(
            round(required_color_score, 4) if required_color_score is not None else None
        ),
        required_semantic_score=(
            round(required_semantic_score, 4)
            if required_semantic_score is not None
            else None
        ),
    )


def _smooth_value(previous: float | None, current: float | None, alpha: float) -> float | None:
    if current is None:
        return None
    if previous is None:
        return current
    return previous * (1.0 - alpha) + current * alpha


def _smooth(
    previous: AttributeEvidence,
    current: AttributeEvidence,
    alpha: float,
) -> AttributeEvidence:
    return AttributeEvidence(
        top_color=_smooth_value(previous.top_color, current.top_color, alpha),
        bottom_color=_smooth_value(previous.bottom_color, current.bottom_color, alpha),
        glasses=_smooth_value(previous.glasses, current.glasses, alpha),
        hair=_smooth_value(previous.hair, current.hair, alpha),
        upper_style=_smooth_value(previous.upper_style, current.upper_style, alpha),
        holistic=_smooth_value(previous.holistic, current.holistic, alpha),
    )


def update_track(
    previous: TrackState | None,
    evidence: AttributeEvidence,
    thresholds: DecisionThresholds = DEFAULT_THRESHOLDS,
) -> TrackState:
    smoothed = (
        evidence
        if previous is None
        else _smooth(previous.evidence, evidence, thresholds.smoothing_alpha)
    )
    observations = 1 if previous is None else previous.observations + 1
    decision = evaluate_attributes(smoothed, thresholds)
    if (
        decision.band is DecisionBand.CANDIDATE
        and observations < thresholds.stable_observations
    ):
        decision = MatchDecision(
            band=DecisionBand.REVIEW,
            score=decision.score,
            required_color_score=decision.required_color_score,
            required_semantic_score=decision.required_semantic_score,
        )
    return TrackState(
        evidence=smoothed,
        observations=observations,
        decision=decision,
    )


def resolve_frame_ambiguity(
    matches: tuple[RealtimeMatch, ...],
    thresholds: DecisionThresholds = DEFAULT_THRESHOLDS,
) -> tuple[RealtimeMatch, ...]:
    if len(matches) < 2:
        return matches
    top, runner_up = matches[:2]
    margin = round(
        top.state.decision.score - runner_up.state.decision.score,
        4,
    )
    has_candidate = any(
        match.state.decision.band is DecisionBand.CANDIDATE
        for match in matches
    )
    if not has_candidate:
        return matches
    if (
        top.state.decision.band is DecisionBand.CANDIDATE
        and margin > thresholds.candidate_margin
    ):
        return matches
    resolved: list[RealtimeMatch] = []
    for match in matches:
        if match.state.decision.band is DecisionBand.CANDIDATE:
            review_decision = replace(
                match.state.decision,
                band=DecisionBand.REVIEW,
            )
            review_state = replace(match.state, decision=review_decision)
            resolved.append(replace(match, state=review_state))
        else:
            resolved.append(match)
    return tuple(resolved)
