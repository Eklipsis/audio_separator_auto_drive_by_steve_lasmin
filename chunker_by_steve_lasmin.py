"""
Pure audio chunking and video-model frame-grid alignment math for
Audio Separator Auto-drive by Steve Lasmin.

Author:  Steve Lasmin (GitHub: Eklipsis | Comfy Registry: stevelasmin4real)
Contact: real.eclipse@gmail.com
Support: https://boosty.to/stevelasmin

Designed specifically for:
  - LTX-2.5    : 8k + 1 frame grid, user-selectable FPS (24, 25, 48, 50, etc.)
  - MiniMax-H3 : 17k + 5 frame grid, native 24 FPS
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

MODEL_LTX_2_5 = "LTX-2.5"
MODEL_MINIMAX_H3 = "MiniMax-H3"

SUPPORTED_MODELS = [MODEL_LTX_2_5, MODEL_MINIMAX_H3]

MODEL_SPECS: Dict[str, Dict[str, float]] = {
    MODEL_LTX_2_5: {
        "step": 8,
        "offset": 1,
        "min_frames": 9,
        "recommended_max_seconds": 20.0,
        "optimal_max_seconds": 10.0,
        "lock_fps": 0.0,  # 0 = use user FPS
    },
    MODEL_MINIMAX_H3: {
        "step": 17,
        "offset": 5,
        "min_frames": 5,
        "trained_min_frames": 124,
        "trained_max_frames": 362,
        "lock_fps": 24.0,  # MiniMax-H3 native ComfyUI nodes run at 24fps
    },
}

_EPS = 1e-6


@dataclass(frozen=True)
class ChunkSpec:
    """Metadata for a single sample-accurate audio chunk (1-based index)."""

    index: int
    start_sample: int
    end_sample: int
    sample_rate: int
    duration_seconds: float
    frame_count: int
    start_time: float
    end_time: float

    @property
    def num_samples(self) -> int:
        return self.end_sample - self.start_sample

    def to_dict(self) -> Dict[str, object]:
        return {
            "index": self.index,
            "start_sample": self.start_sample,
            "end_sample": self.end_sample,
            "num_samples": self.num_samples,
            "duration_seconds": round(self.duration_seconds, 6),
            "frame_count": self.frame_count,
            "start_time": round(self.start_time, 6),
            "end_time": round(self.end_time, 6),
        }


@dataclass
class ChunkPlan:
    """Complete deterministic plan describing how an audio track is sliced."""

    chunks: List[ChunkSpec]
    sample_rate: int
    total_samples: int
    total_duration: float
    requested_chunk_length: float
    min_last_chunk: float
    target_model: str
    effective_fps: float
    requested_fps: float
    snap_chunks_to_model_grid: bool
    adjusted_for_min_tail: bool = False
    warnings: List[str] = field(default_factory=list)

    @property
    def total_chunks(self) -> int:
        return len(self.chunks)

    def to_summary_dict(self) -> Dict[str, object]:
        return {
            "sample_rate": self.sample_rate,
            "total_samples": self.total_samples,
            "total_duration": round(self.total_duration, 6),
            "requested_chunk_length": round(self.requested_chunk_length, 6),
            "min_last_chunk": round(self.min_last_chunk, 6),
            "target_model": self.target_model,
            "effective_fps": round(self.effective_fps, 4),
            "requested_fps": round(self.requested_fps, 4),
            "snap_chunks_to_model_grid": self.snap_chunks_to_model_grid,
            "adjusted_for_min_tail": self.adjusted_for_min_tail,
            "total_chunks": self.total_chunks,
            "warnings": list(self.warnings),
            "chunks": [c.to_dict() for c in self.chunks],
        }


def resolve_effective_fps(target_model: str, requested_fps: float) -> Tuple[float, List[str]]:
    """Return (effective_fps, warnings) for the chosen video model."""
    if target_model not in MODEL_SPECS:
        raise ValueError(
            f"Unsupported target_model '{target_model}'. Expected one of {SUPPORTED_MODELS}."
        )
    if requested_fps <= 0:
        raise ValueError(f"fps must be positive, got {requested_fps}.")

    warnings: List[str] = []
    spec = MODEL_SPECS[target_model]
    locked_fps = spec["lock_fps"]

    if locked_fps > 0.0:
        if abs(requested_fps - locked_fps) > 1e-3:
            warnings.append(
                f"MiniMax-H3 operates natively at {locked_fps:g} fps; "
                f"locked effective FPS from {requested_fps:g} to {locked_fps:g} fps for exact A/V sync."
            )
        return float(locked_fps), warnings

    # LTX-2.5 supports flexible FPS, trained primarily on 24/25/48/50 fps
    if requested_fps not in (24.0, 25.0, 30.0, 48.0, 50.0, 60.0):
        warnings.append(
            f"LTX-2.5 is typically run at 24, 25, 48, or 50 fps (currently {requested_fps:g} fps)."
        )
    return float(requested_fps), warnings


def snap_frame_count(raw_frames: float, target_model: str, mode: str = "ceil") -> int:
    """
    Snap a raw (possibly fractional) frame count to the target model's latent frame grid:
      - LTX-2.5    : 8k + 1 (min 9, or 1 if raw_frames <= 1)
      - MiniMax-H3 : 17k + 5 (min 5)

    Modes:
      - "ceil"    : smallest valid grid count >= raw_frames (default: never truncates audio)
      - "nearest" : closest valid grid count
      - "floor"   : largest valid grid count <= raw_frames
    """
    if target_model not in MODEL_SPECS:
        raise ValueError(
            f"Unsupported target_model '{target_model}'. Expected one of {SUPPORTED_MODELS}."
        )
    if raw_frames <= 0:
        raise ValueError(f"raw_frames must be positive, got {raw_frames}.")

    spec = MODEL_SPECS[target_model]
    step = int(spec["step"])
    offset = int(spec["offset"])
    min_frames = int(spec["min_frames"])

    if target_model == MODEL_LTX_2_5 and raw_frames <= 1.0 + _EPS:
        return 1

    if mode == "ceil":
        if raw_frames <= offset + _EPS:
            frames = offset
        else:
            k = math.ceil((raw_frames - offset - _EPS) / step)
            frames = step * k + offset
    elif mode == "floor":
        if raw_frames < offset - _EPS:
            frames = offset
        else:
            k = max(0, math.floor((raw_frames - offset + _EPS) / step))
            frames = step * k + offset
    elif mode == "nearest":
        k = max(0, round((raw_frames - offset) / step))
        frames = step * k + offset
    else:
        raise ValueError(f"Unknown snap mode '{mode}'. Expected 'ceil', 'nearest', or 'floor'.")

    if frames < min_frames:
        frames = min_frames
    return int(frames)


def _distribute_samples_evenly(total_samples: int, count: int) -> List[int]:
    """Split total_samples across `count` buckets with at most 1-sample variance and exact sum."""
    if count <= 0:
        raise ValueError("count must be >= 1")
    base = total_samples // count
    extra = total_samples % count
    return [base + (1 if i < extra else 0) for i in range(count)]


def _compute_sample_lengths(
    total_samples: int,
    target_samples: int,
    min_last_samples: int,
) -> Tuple[List[int], bool]:
    """
    Compute exact per-chunk sample lengths.

    Rules:
      1. If total_samples <= target_samples: return 1 chunk of [total_samples].
      2. Divide into `full_chunks = total_samples // target_samples` full chunks
         plus `remainder = total_samples % target_samples`.
      3. If remainder == 0: all chunks have exact `target_samples`.
      4. If remainder >= min_last_samples: keep all full chunks + final remainder chunk.
      5. If 0 < remainder < min_last_samples:
         Adjust all preceding `full_chunks` chunks evenly so the last chunk is at least
         `min_last_samples` (and no chunk exceeds `target_samples`).
         - When `total_samples >= (full_chunks + 1) * min_last_samples`:
           last chunk = `min_last_samples`, preceding `full_chunks` share
           `total_samples - min_last_samples` evenly (each >= min_last_samples and < target_samples).
         - Otherwise (total audio is too short to give every chunk >= min_last_samples
           without exceeding target_samples): distribute `total_samples` evenly across
           `full_chunks + 1` chunks to maximize the shortest chunk while staying <= target_samples.
    """
    if total_samples <= 0:
        raise ValueError("Input audio is empty (0 samples).")
    if target_samples <= 0:
        raise ValueError("target_samples must be positive.")

    min_last_samples = max(1, min(min_last_samples, target_samples))

    if total_samples <= target_samples:
        return [total_samples], False

    full_chunks = total_samples // target_samples
    remainder = total_samples % target_samples

    if remainder == 0:
        return [target_samples] * full_chunks, False

    if remainder >= min_last_samples:
        return ([target_samples] * full_chunks) + [remainder], False

    # 0 < remainder < min_last_samples -> rebalance preceding chunks
    prefix_samples = total_samples - min_last_samples
    if prefix_samples // full_chunks >= min_last_samples:
        lengths = _distribute_samples_evenly(prefix_samples, full_chunks)
        lengths.append(min_last_samples)
        return lengths, True

    # Edge case: total_samples < (full_chunks + 1) * min_last_samples
    # Split evenly across (full_chunks + 1) chunks so every chunk <= target_samples
    return _distribute_samples_evenly(total_samples, full_chunks + 1), True


def _snap_rebalanced_prefix_to_grid(
    total_samples: int,
    num_prefix: int,
    avg_prefix_sec: float,
    sample_rate: int,
    effective_fps: float,
    target_model: str,
    target_grid_frames: int,
    min_grid_frames: int,
    target_samples: int,
    min_last_samples: int,
) -> Optional[List[int]]:
    """
    Align rebalanced prefix chunks to exact model frame-grid boundaries without
    ever allowing the final chunk to exceed `target_samples` (OOM-safe for long tracks).
    """
    lower_frames = max(
        min_grid_frames,
        min(
            target_grid_frames,
            snap_frame_count(avg_prefix_sec * effective_fps, target_model, mode="floor"),
        ),
    )
    upper_frames = max(
        min_grid_frames,
        min(
            target_grid_frames,
            snap_frame_count(avg_prefix_sec * effective_fps, target_model, mode="ceil"),
        ),
    )

    lower_samples = max(1, int(round((lower_frames / effective_fps) * sample_rate)))
    upper_samples = max(1, int(round((upper_frames / effective_fps) * sample_rate)))

    if upper_samples == lower_samples:
        candidate_last = total_samples - (lower_samples * num_prefix)
        if (
            lower_samples >= min_last_samples
            and lower_samples <= target_samples
            and min_last_samples <= candidate_last <= target_samples
        ):
            return [lower_samples] * num_prefix + [candidate_last]
        return None

    # Use a two-level grid split: `m` chunks of `upper_samples` + `(num_prefix - m)` of `lower_samples`.
    # Pick the largest `m` such that candidate_last >= min_last_samples and <= target_samples.
    delta = upper_samples - lower_samples
    base_last = total_samples - (lower_samples * num_prefix)
    if base_last < min_last_samples:
        return None

    max_m = min(num_prefix, (base_last - min_last_samples) // delta)
    if max_m < 0:
        return None

    candidate_last = base_last - (max_m * delta)
    if min_last_samples <= candidate_last <= target_samples and lower_samples >= min_last_samples:
        return ([upper_samples] * max_m) + ([lower_samples] * (num_prefix - max_m)) + [candidate_last]

    return None


def compute_chunk_boundaries(
    total_samples: int,
    sample_rate: int,
    chunk_length: float,
    min_last_chunk: float = 2.0,
    target_model: str = MODEL_LTX_2_5,
    fps: float = 24.0,
    snap_chunks_to_model_grid: bool = False,
) -> ChunkPlan:
    """
    Build a deterministic, sample-accurate ChunkPlan for the given audio track
    and video generation model (LTX-2.5 or MiniMax-H3).
    """
    if total_samples <= 0:
        raise ValueError("Input audio is empty (0 samples).")
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {sample_rate}.")
    if chunk_length <= 0:
        raise ValueError(f"chunk_length must be positive, got {chunk_length}.")
    if min_last_chunk <= 0:
        raise ValueError(f"min_last_chunk must be positive, got {min_last_chunk}.")

    effective_fps, warnings = resolve_effective_fps(target_model, fps)
    total_duration = total_samples / float(sample_rate)

    if min_last_chunk > chunk_length + _EPS:
        warnings.append(
            f"min_last_chunk ({min_last_chunk:.2f}s) exceeded chunk_length ({chunk_length:.2f}s); "
            f"clamped min_last_chunk to {chunk_length:.2f}s."
        )
    effective_min_last = min(min_last_chunk, chunk_length)
    effective_target_seconds = chunk_length
    min_grid_frames = 0
    target_grid_frames = 0

    if snap_chunks_to_model_grid:
        min_grid_frames = snap_frame_count(
            effective_min_last * effective_fps, target_model, mode="ceil"
        )
        target_grid_frames = snap_frame_count(
            chunk_length * effective_fps, target_model, mode="nearest"
        )
        if target_grid_frames < min_grid_frames:
            target_grid_frames = min_grid_frames
        effective_target_seconds = target_grid_frames / effective_fps
        effective_min_last = min_grid_frames / effective_fps

    target_samples = max(1, int(round(effective_target_seconds * sample_rate)))
    min_last_samples = max(1, int(round(effective_min_last * sample_rate)))

    lengths, adjusted = _compute_sample_lengths(
        total_samples=total_samples,
        target_samples=target_samples,
        min_last_samples=min_last_samples,
    )

    # If grid-locked AND rebalanced, snap non-final chunks to exact grid boundaries
    # while guaranteeing the final chunk stays within [min_last_samples, target_samples].
    if snap_chunks_to_model_grid and adjusted and len(lengths) > 1:
        num_prefix = len(lengths) - 1
        avg_prefix_sec = (sum(lengths[:-1]) / num_prefix) / float(sample_rate)
        snapped = _snap_rebalanced_prefix_to_grid(
            total_samples=total_samples,
            num_prefix=num_prefix,
            avg_prefix_sec=avg_prefix_sec,
            sample_rate=sample_rate,
            effective_fps=effective_fps,
            target_model=target_model,
            target_grid_frames=target_grid_frames,
            min_grid_frames=min_grid_frames,
            target_samples=target_samples,
            min_last_samples=min_last_samples,
        )
        if snapped is not None:
            lengths = snapped

    # Build ChunkSpec entries with exact contiguous boundaries
    chunks: List[ChunkSpec] = []
    cursor = 0
    for i, length in enumerate(lengths):
        start_sample = cursor
        end_sample = cursor + length
        cursor = end_sample

        duration_sec = length / float(sample_rate)
        raw_frames = duration_sec * effective_fps
        frame_count = snap_frame_count(raw_frames, target_model, mode="ceil")

        chunks.append(
            ChunkSpec(
                index=i + 1,
                start_sample=start_sample,
                end_sample=end_sample,
                sample_rate=sample_rate,
                duration_seconds=duration_sec,
                frame_count=frame_count,
                start_time=start_sample / float(sample_rate),
                end_time=end_sample / float(sample_rate),
            )
        )

    # Sanity invariant check: zero dropped or duplicated samples
    if cursor != total_samples:
        raise RuntimeError(f"Chunk sample sum mismatch: {cursor} != {total_samples}")

    # Model-specific advisory checks
    max_chunk_sec = max(c.duration_seconds for c in chunks)
    max_chunk_frames = max(c.frame_count for c in chunks)

    if target_model == MODEL_LTX_2_5:
        if max_chunk_sec > MODEL_SPECS[MODEL_LTX_2_5]["recommended_max_seconds"] + _EPS:
            warnings.append(
                f"Longest chunk is {max_chunk_sec:.2f}s. LTX-2.5's recommended clip envelope "
                f"is 2–20s (<=10s for highest temporal coherence)."
            )
    elif target_model == MODEL_MINIMAX_H3:
        trained_max = int(MODEL_SPECS[MODEL_MINIMAX_H3]["trained_max_frames"])
        if max_chunk_frames > trained_max:
            warnings.append(
                f"Longest chunk snaps to {max_chunk_frames} frames ({max_chunk_frames / effective_fps:.2f}s). "
                f"MiniMax-H3 single-pass trained ceiling is {trained_max} frames (~15.08s); "
                f"consider MiniMaxH3ContextWindows or shorter chunks."
            )

    return ChunkPlan(
        chunks=chunks,
        sample_rate=sample_rate,
        total_samples=total_samples,
        total_duration=total_duration,
        requested_chunk_length=chunk_length,
        min_last_chunk=effective_min_last,
        target_model=target_model,
        effective_fps=effective_fps,
        requested_fps=fps,
        snap_chunks_to_model_grid=snap_chunks_to_model_grid,
        adjusted_for_min_tail=adjusted,
        warnings=warnings,
    )
