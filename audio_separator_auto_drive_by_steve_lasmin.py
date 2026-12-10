"""
Audio Separator Auto-drive by Steve Lasmin
ComfyUI Custom Node (Python Backend + CPU RAM Cache + REST API)

Author:  Steve Lasmin (GitHub: Eklipsis | Comfy Registry: stevelasmin4real)
Contact: real.eclipse@gmail.com
Support: https://boosty.to/stevelasmin

Two-stage execution architecture:
  Stage 1 (auto_drive_chunk == 0):
    - Slices incoming AUDIO into sample-accurate chunks (rebalancing earlier
      chunks whenever the trailing chunk would be shorter than min_last_chunk).
    - Caches contiguous CPU tensors in RAM (never occupying GPU VRAM).
    - Sends a WebSocket event to the ComfyUI frontend with the full chunk breakdown
      and exact queue length, opening the confirmation modal.
    - Returns ComfyUI's ExecutionBlocker so downstream video generation nodes do NOT run yet.

  Stage 2 (auto_drive_chunk >= 1):
    - Triggered one-by-one from the ComfyUI queue after the user clicks YES
      (or resumes from any chunk index after an interruption/OOM).
    - Delivers chunk `auto_drive_chunk` directly from RAM with exact duration_seconds
      and model-aligned frame_count (LTX-2.5 8k+1 / MiniMax-H3 17k+5).
    - Includes automatic deterministic re-slicing fallback if RAM was cleared mid-queue.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import torch

from .chunker_by_steve_lasmin import (
    MODEL_LTX_2_5,
    SUPPORTED_MODELS,
    ChunkPlan,
    compute_chunk_boundaries,
)

logger = logging.getLogger("AudioSeparatorAutoDriveBySteveLasmin")

# Compatible import across all ComfyUI versions
try:
    from comfy_execution.graph_utils import ExecutionBlocker
except ImportError:
    try:
        from comfy_execution.graph import ExecutionBlocker
    except ImportError:  # pragma: no cover - headless unit test fallback
        class ExecutionBlocker:  # type: ignore[no-redef]
            def __init__(self, message: Optional[str] = None) -> None:
                self.message = message

try:
    from server import PromptServer
except ImportError:  # pragma: no cover - headless unit test fallback
    PromptServer = None  # type: ignore[assignment]

try:
    from aiohttp import web
except ImportError:  # pragma: no cover - headless unit test fallback
    web = None  # type: ignore[assignment]


EVENT_READY = "steve_lasmin.audio_autodrive.ready"
EVENT_CHUNK_RUNNING = "steve_lasmin.audio_autodrive.chunk_running"
EVENT_CLEARED = "steve_lasmin.audio_autodrive.cleared"


@dataclass
class CachedAudioSession:
    """RAM-resident sliced audio chunks and metadata for a single node instance."""

    node_id: str
    session_id: str
    plan: ChunkPlan
    chunks: List[Dict[str, Any]]
    ram_bytes: int
    created_at: float

    @property
    def total_chunks(self) -> int:
        return len(self.chunks)

    @property
    def ram_mb(self) -> float:
        return self.ram_bytes / (1024.0 * 1024.0)

    def to_frontend_payload(self, start_chunk: int = 1) -> Dict[str, Any]:
        clamped_start = max(1, min(int(start_chunk), self.total_chunks))
        queue_length = self.total_chunks - clamped_start + 1
        payload = self.plan.to_summary_dict()
        payload.update(
            {
                "cached": True,
                "node_id": self.node_id,
                "session_id": self.session_id,
                "start_chunk": clamped_start,
                "queue_length": queue_length,
                "ram_mb": round(self.ram_mb, 2),
                "created_at": self.created_at,
            }
        )
        return payload


class AudioRamCache:
    """Thread-safe CPU RAM cache storing sliced audio sessions keyed by ComfyUI node_id."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: Dict[str, CachedAudioSession] = {}

    def store(self, session: CachedAudioSession) -> None:
        with self._lock:
            # Replacing the entry drops references to any previous session's tensors
            self._sessions[session.node_id] = session

    def get(self, node_id: str) -> Optional[CachedAudioSession]:
        with self._lock:
            return self._sessions.get(str(node_id))

    def clear(self, node_id: Optional[str] = None) -> float:
        """Clear a single node's RAM cache or all cached sessions. Returns freed MB."""
        with self._lock:
            if node_id is None or node_id == "":
                freed_bytes = sum(s.ram_bytes for s in self._sessions.values())
                self._sessions.clear()
            else:
                removed = self._sessions.pop(str(node_id), None)
                freed_bytes = removed.ram_bytes if removed is not None else 0
        return freed_bytes / (1024.0 * 1024.0)


AUDIO_RAM_CACHE = AudioRamCache()


def _normalize_audio_input(audio: Dict[str, Any]) -> Tuple[torch.Tensor, int]:
    """
    Validate and normalize a ComfyUI AUDIO dictionary onto CPU RAM as a 3D [B, C, T] tensor.
    """
    if not isinstance(audio, dict):
        raise ValueError("Invalid AUDIO input: expected a dictionary with 'waveform' and 'sample_rate'.")
    if "waveform" not in audio or "sample_rate" not in audio:
        raise ValueError("Invalid AUDIO input: missing 'waveform' or 'sample_rate' key.")

    waveform = audio["waveform"]
    sample_rate = int(audio["sample_rate"])

    if not isinstance(waveform, torch.Tensor):
        waveform = torch.as_tensor(waveform)

    if waveform.ndim == 1:
        waveform = waveform.unsqueeze(0).unsqueeze(0)
    elif waveform.ndim == 2:
        waveform = waveform.unsqueeze(0)
    elif waveform.ndim != 3:
        raise ValueError(
            f"Unsupported audio waveform shape {tuple(waveform.shape)}; expected 1D, 2D, or 3D [B, C, T]."
        )

    if waveform.shape[-1] <= 0:
        raise ValueError("Input audio waveform contains 0 samples.")
    if sample_rate <= 0:
        raise ValueError(f"Invalid audio sample_rate: {sample_rate}.")

    # Always store in CPU RAM so precious GPU VRAM stays free for LTX-2.5 / MiniMax-H3
    waveform_cpu = waveform.detach().cpu()
    return waveform_cpu, sample_rate


def _slice_audio_to_session(
    node_id: str,
    audio: Dict[str, Any],
    chunk_length: float,
    min_last_chunk: float,
    target_model: str,
    fps: float,
    snap_chunks_to_model_grid: bool,
    session_id: Optional[str] = None,
) -> CachedAudioSession:
    """Slice an incoming ComfyUI AUDIO tensor into RAM-cached chunks."""
    waveform_cpu, sample_rate = _normalize_audio_input(audio)
    total_samples = int(waveform_cpu.shape[-1])

    plan = compute_chunk_boundaries(
        total_samples=total_samples,
        sample_rate=sample_rate,
        chunk_length=float(chunk_length),
        min_last_chunk=float(min_last_chunk),
        target_model=str(target_model),
        fps=float(fps),
        snap_chunks_to_model_grid=bool(snap_chunks_to_model_grid),
    )

    chunks: List[Dict[str, Any]] = []
    ram_bytes = 0
    for spec in plan.chunks:
        chunk_tensor = waveform_cpu[..., spec.start_sample : spec.end_sample].contiguous().clone()
        ram_bytes += chunk_tensor.element_size() * chunk_tensor.nelement()
        chunks.append(
            {
                "waveform": chunk_tensor,
                "sample_rate": sample_rate,
            }
        )

    session = CachedAudioSession(
        node_id=str(node_id),
        session_id=session_id or uuid.uuid4().hex,
        plan=plan,
        chunks=chunks,
        ram_bytes=ram_bytes,
        created_at=time.time(),
    )
    AUDIO_RAM_CACHE.store(session)
    return session


def _send_ws_event(event_name: str, payload: Dict[str, Any]) -> None:
    """Send a synchronous WebSocket event to connected ComfyUI browser clients."""
    if PromptServer is None or getattr(PromptServer, "instance", None) is None:
        return
    try:
        PromptServer.instance.send_sync(event_name, payload)
    except Exception as exc:  # pragma: no cover
        logger.warning("[AudioSeparatorAutoDrive] Failed to emit WebSocket event %s: %s", event_name, exc)


def _format_chunk_tag(chunk_index: int, total_chunks: int) -> str:
    width = max(2, len(str(total_chunks)))
    return f"chunk_{chunk_index:0{width}d}_of_{total_chunks:0{width}d}"


class AudioSeparatorAutoDrive:
    """
    Audio Separator Auto-drive by Steve Lasmin

    Slices a LoadAudio track into exact-length chunks in CPU RAM (automatically
    rebalancing preceding chunks if the tail would be shorter than min_last_chunk),
    asks for confirmation before queuing each chunk individually to LTX-2.5 or
    MiniMax-H3 video workflows, and supports resuming from any chunk index.
    """

    CATEGORY = "Steve Lasmin/Audio"
    FUNCTION = "execute"
    DESCRIPTION = (
        "Slices audio into exact chunks in CPU RAM, balances trailing chunks < 2s, "
        "aligns frame counts for LTX-2.5 (8k+1) and MiniMax-H3 (17k+5 @ 24fps), "
        "asks before auto-queuing each chunk one-by-one, and supports resuming from any chunk."
    )

    RETURN_TYPES = ("AUDIO", "FLOAT", "INT", "FLOAT", "INT", "INT", "STRING")
    RETURN_NAMES = (
        "audio",
        "duration_seconds",
        "frame_count",
        "fps",
        "chunk_index",
        "total_chunks",
        "chunk_tag",
    )
    OUTPUT_TOOLTIPS = (
        "Current audio chunk tensor pulled directly from CPU RAM.",
        "Exact duration of the current audio chunk in seconds (reflects shorter final chunk).",
        "Model-valid frame count covering this chunk (LTX-2.5: 8k+1, MiniMax-H3: 17k+5).",
        "Effective video FPS (user FPS for LTX-2.5; locked to 24.0 for MiniMax-H3).",
        "1-based index of the current chunk (matches start_chunk).",
        "Total number of chunks sliced from the input audio.",
        "Zero-padded filename tag (e.g. 'chunk_01_of_06') for SaveVideo filename_prefix.",
    )

    @classmethod
    def INPUT_TYPES(cls) -> Dict[str, Any]:
        return {
            "required": {
                "audio": (
                    "AUDIO",
                    {
                        "tooltip": "Connect directly from ComfyUI's LoadAudio node.",
                    },
                ),
                "target_model": (
                    SUPPORTED_MODELS,
                    {
                        "default": MODEL_LTX_2_5,
                        "tooltip": (
                            "Target video model for exact latent frame-grid alignment: "
                            "LTX-2.5 uses 8k+1 frames; MiniMax-H3 uses 17k+5 frames at 24fps."
                        ),
                    },
                ),
                "chunk_length": (
                    "FLOAT",
                    {
                        "default": 10.0,
                        "min": 2.0,
                        "max": 600.0,
                        "step": 0.05,
                        "round": 0.001,
                        "tooltip": "Desired chunk duration in seconds (e.g. 10.0 or 7.65).",
                    },
                ),
                "fps": (
                    "FLOAT",
                    {
                        "default": 24.0,
                        "min": 1.0,
                        "max": 120.0,
                        "step": 1.0,
                        "round": 0.01,
                        "tooltip": (
                            "Target video FPS. LTX-2.5 supports 24/25/48/50fps; "
                            "MiniMax-H3 automatically locks to its native 24fps."
                        ),
                    },
                ),
                "min_last_chunk": (
                    "FLOAT",
                    {
                        "default": 2.0,
                        "min": 0.5,
                        "max": 60.0,
                        "step": 0.1,
                        "round": 0.01,
                        "tooltip": (
                            "Minimum duration (seconds) for the final chunk. If the remainder "
                            "is shorter, preceding chunks are evenly shortened so the last chunk "
                            "is at least this length."
                        ),
                    },
                ),
                "start_chunk": (
                    "INT",
                    {
                        "default": 1,
                        "min": 1,
                        "max": 10000,
                        "step": 1,
                        "tooltip": (
                            "1-based chunk index to begin queuing from. Set to e.g. 4 to resume "
                            "after chunks 1–3 finished successfully."
                        ),
                    },
                ),
                "snap_chunks_to_model_grid": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "label_on": "Grid-Locked",
                        "label_off": "Exact Seconds",
                        "tooltip": (
                            "Off: cuts at exact requested seconds. On: snaps cut boundaries to "
                            "the model's exact latent frame grid (8k+1 or 17k+5) for zero-seam stitching."
                        ),
                    },
                ),
            },
            "optional": {
                "auto_drive_chunk": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 100000,
                        "step": 1,
                        "tooltip": "Internal Auto-drive execution index (0 = prepare & ask, >=1 = feed chunk). Managed by UI.",
                    },
                ),
                "auto_drive_session": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "Internal Auto-drive RAM session identifier. Managed by UI.",
                    },
                ),
            },
            "hidden": {
                "unique_id": "UNIQUE_ID",
            },
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs: Any) -> float:
        # Always run so Stage 1 always prompts the user and Stage 2 resumes never stall on stale cache.
        # Upstream LoadAudio remains cached by ComfyUI across queued jobs.
        return float("nan")

    def execute(
        self,
        audio: Dict[str, Any],
        target_model: str,
        chunk_length: float,
        fps: float,
        min_last_chunk: float,
        start_chunk: int,
        snap_chunks_to_model_grid: bool,
        auto_drive_chunk: int = 0,
        auto_drive_session: str = "",
        unique_id: str = "0",
    ) -> Tuple[Any, ...]:
        node_id = str(unique_id)
        drive_chunk = int(auto_drive_chunk or 0)
        drive_session = str(auto_drive_session or "")

        # ------------------------------------------------------------------
        # STAGE 1: Slice audio into CPU RAM, notify frontend, block downstream
        # ------------------------------------------------------------------
        if drive_chunk <= 0:
            session = _slice_audio_to_session(
                node_id=node_id,
                audio=audio,
                chunk_length=chunk_length,
                min_last_chunk=min_last_chunk,
                target_model=target_model,
                fps=fps,
                snap_chunks_to_model_grid=snap_chunks_to_model_grid,
            )

            payload = session.to_frontend_payload(start_chunk=start_chunk)
            logger.info(
                "[AudioSeparatorAutoDrive] Node %s sliced %.2fs into %d chunks (%.2f MB in RAM, %s @ %g fps). "
                "Waiting for user confirmation (start=%d, queue=%d).",
                node_id,
                session.plan.total_duration,
                session.total_chunks,
                session.ram_mb,
                session.plan.target_model,
                session.plan.effective_fps,
                payload["start_chunk"],
                payload["queue_length"],
            )
            _send_ws_event(EVENT_READY, payload)

            # Block downstream video generation until the user confirms YES
            return tuple(ExecutionBlocker(None) for _ in self.RETURN_TYPES)

        # ------------------------------------------------------------------
        # STAGE 2: Serve chunk `drive_chunk` (1-based) directly from CPU RAM
        # ------------------------------------------------------------------
        session = AUDIO_RAM_CACHE.get(node_id)
        if session is None or (drive_session and session.session_id != drive_session):
            logger.info(
                "[AudioSeparatorAutoDrive] RAM cache miss for node %s (session %s); "
                "re-slicing deterministically on the fly for chunk %d.",
                node_id,
                drive_session or "<none>",
                drive_chunk,
            )
            session = _slice_audio_to_session(
                node_id=node_id,
                audio=audio,
                chunk_length=chunk_length,
                min_last_chunk=min_last_chunk,
                target_model=target_model,
                fps=fps,
                snap_chunks_to_model_grid=snap_chunks_to_model_grid,
                session_id=drive_session or None,
            )

        if drive_chunk < 1 or drive_chunk > session.total_chunks:
            raise ValueError(
                f"Requested chunk {drive_chunk} is out of range for cached audio "
                f"(valid range: 1..{session.total_chunks})."
            )

        idx0 = drive_chunk - 1
        chunk_audio = session.chunks[idx0]
        spec = session.plan.chunks[idx0]
        chunk_tag = _format_chunk_tag(spec.index, session.total_chunks)

        _send_ws_event(
            EVENT_CHUNK_RUNNING,
            {
                "node_id": node_id,
                "session_id": session.session_id,
                "chunk_index": spec.index,
                "total_chunks": session.total_chunks,
                "duration_seconds": round(spec.duration_seconds, 6),
                "frame_count": spec.frame_count,
                "effective_fps": session.plan.effective_fps,
                "target_model": session.plan.target_model,
                "chunk_tag": chunk_tag,
            },
        )

        logger.info(
            "[AudioSeparatorAutoDrive] Node %s executing %s: %.3fs -> %d frames (%s @ %g fps)",
            node_id,
            chunk_tag,
            spec.duration_seconds,
            spec.frame_count,
            session.plan.target_model,
            session.plan.effective_fps,
        )

        return (
            chunk_audio,
            float(round(spec.duration_seconds, 6)),
            int(spec.frame_count),
            float(session.plan.effective_fps),
            int(spec.index),
            int(session.total_chunks),
            chunk_tag,
        )


# ---------------------------------------------------------------------------
# Lightweight REST API routes for frontend RAM inspection & cleanup
# ---------------------------------------------------------------------------
def _register_routes() -> None:
    if PromptServer is None or web is None:
        return
    server_instance = getattr(PromptServer, "instance", None)
    if server_instance is None or not hasattr(server_instance, "routes"):
        return
    if getattr(server_instance, "_steve_lasmin_audio_autodrive_routes_registered", False):
        return

    routes = server_instance.routes

    @routes.get("/steve_lasmin/audio_autodrive/status/{node_id}")
    async def get_autodrive_status(request: web.Request) -> web.Response:
        node_id = str(request.match_info.get("node_id", ""))
        start_param = request.query.get("start_chunk", "1")
        try:
            start_chunk = max(1, int(start_param))
        except ValueError:
            start_chunk = 1

        session = AUDIO_RAM_CACHE.get(node_id)
        if session is None:
            return web.json_response({"cached": False, "node_id": node_id})
        return web.json_response(session.to_frontend_payload(start_chunk=start_chunk))

    @routes.post("/steve_lasmin/audio_autodrive/clear")
    async def clear_autodrive_cache(request: web.Request) -> web.Response:
        node_id: Optional[str] = None
        try:
            body = await request.json()
            if isinstance(body, dict) and body.get("node_id") is not None:
                node_id = str(body["node_id"])
        except Exception:
            node_id = None

        freed_mb = AUDIO_RAM_CACHE.clear(node_id)
        _send_ws_event(
            EVENT_CLEARED,
            {
                "node_id": node_id or "*",
                "freed_mb": round(freed_mb, 2),
            },
        )
        return web.json_response(
            {
                "cleared": True,
                "node_id": node_id or "*",
                "freed_mb": round(freed_mb, 2),
            }
        )

    setattr(server_instance, "_steve_lasmin_audio_autodrive_routes_registered", True)


_register_routes()

NODE_CLASS_MAPPINGS = {
    "AudioSeparatorAutoDrive": AudioSeparatorAutoDrive,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "AudioSeparatorAutoDrive": "Audio Separator Auto-drive by Steve Lasmin",
}
