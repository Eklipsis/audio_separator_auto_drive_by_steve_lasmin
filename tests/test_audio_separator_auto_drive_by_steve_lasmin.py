"""
Comprehensive unit & integration test suite for
Audio Separator Auto-drive by Steve Lasmin.

Tests:
  1. LTX-2.5 (8k+1) and MiniMax-H3 (17k+5 @ 24fps) frame-grid math
  2. Exact slicing, <2s tail rebalancing, and edge cases
  3. Long-track grid-locked rebalancing (OOM protection: no oversized tail chunk)
  4. Multi-shape audio inputs (1D mono, 2D stereo, 3D batched) + bit-exact reconstruction
  5. Two-stage node execution, ExecutionBlocker, RAM caching, and cache-miss recovery
  6. Mocked PromptServer WebSocket events and JSON serialization
"""

from __future__ import annotations

import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path

import torch

REPO_ROOT = Path(__file__).resolve().parent.parent
PKG_NAME = "audio_separator_auto_drive_by_steve_lasmin"

if PKG_NAME not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        PKG_NAME,
        REPO_ROOT / "__init__.py",
        submodule_search_locations=[str(REPO_ROOT)],
    )
    assert spec and spec.loader
    pkg_mod = importlib.util.module_from_spec(spec)
    sys.modules[PKG_NAME] = pkg_mod
    spec.loader.exec_module(pkg_mod)

pkg = sys.modules[PKG_NAME]
chunker = sys.modules[f"{PKG_NAME}.chunker_by_steve_lasmin"]
nodes = sys.modules[f"{PKG_NAME}.audio_separator_auto_drive_by_steve_lasmin"]


class TestPackageExports(unittest.TestCase):
    def test_comfyui_entrypoint_exports(self) -> None:
        self.assertIn("AudioSeparatorAutoDrive", pkg.NODE_CLASS_MAPPINGS)
        self.assertEqual(
            pkg.NODE_DISPLAY_NAME_MAPPINGS["AudioSeparatorAutoDrive"],
            "Audio Separator Auto-drive by Steve Lasmin",
        )
        self.assertEqual(pkg.WEB_DIRECTORY, "./js")
        js_file = REPO_ROOT / "js" / "audio_separator_auto_drive_by_steve_lasmin.js"
        self.assertTrue(js_file.is_file(), f"Missing JS frontend file: {js_file}")

    def test_node_schema_integrity(self) -> None:
        cls = pkg.NODE_CLASS_MAPPINGS["AudioSeparatorAutoDrive"]
        input_types = cls.INPUT_TYPES()
        self.assertIn("required", input_types)
        self.assertIn("optional", input_types)
        self.assertIn("hidden", input_types)
        self.assertEqual(len(cls.RETURN_TYPES), len(cls.RETURN_NAMES))
        self.assertEqual(len(cls.RETURN_TYPES), len(cls.OUTPUT_TOOLTIPS))
        self.assertTrue(hasattr(cls, cls.FUNCTION))
        # IS_CHANGED returns NaN so Stage 1 always triggers
        is_changed_val = cls.IS_CHANGED()
        self.assertNotEqual(is_changed_val, is_changed_val)


class TestFrameSnapping(unittest.TestCase):
    def test_ltx_2_5_grid_8k_plus_1(self) -> None:
        self.assertEqual(chunker.snap_frame_count(240.0, chunker.MODEL_LTX_2_5, "ceil"), 241)
        self.assertEqual(chunker.snap_frame_count(241.0000001, chunker.MODEL_LTX_2_5, "ceil"), 241)
        self.assertEqual(chunker.snap_frame_count(183.6, chunker.MODEL_LTX_2_5, "ceil"), 185)
        self.assertEqual(chunker.snap_frame_count(48.0, chunker.MODEL_LTX_2_5, "ceil"), 49)

        for raw in (10.0, 48.0, 96.5, 121.0, 183.6, 240.0, 480.0):
            f = chunker.snap_frame_count(raw, chunker.MODEL_LTX_2_5, "ceil")
            self.assertEqual((f - 1) % 8, 0)
            self.assertGreaterEqual(f, raw - 1e-6)

    def test_minimax_h3_grid_17k_plus_5(self) -> None:
        self.assertEqual(chunker.snap_frame_count(120.0, chunker.MODEL_MINIMAX_H3, "ceil"), 124)
        self.assertEqual(chunker.snap_frame_count(240.0, chunker.MODEL_MINIMAX_H3, "ceil"), 243)
        self.assertEqual(chunker.snap_frame_count(48.0, chunker.MODEL_MINIMAX_H3, "ceil"), 56)
        self.assertEqual(chunker.snap_frame_count(124.0, chunker.MODEL_MINIMAX_H3, "ceil"), 124)

        for raw in (5.0, 48.0, 120.0, 183.6, 240.0, 360.0):
            f = chunker.snap_frame_count(raw, chunker.MODEL_MINIMAX_H3, "ceil")
            self.assertEqual((f - 5) % 17, 0)
            self.assertGreaterEqual(f, raw - 1e-6)


class TestChunkBalancing(unittest.TestCase):
    def test_exact_multiple_no_adjustment(self) -> None:
        sr = 44100
        plan = chunker.compute_chunk_boundaries(
            total_samples=30 * sr,
            sample_rate=sr,
            chunk_length=10.0,
            min_last_chunk=2.0,
            target_model=chunker.MODEL_LTX_2_5,
            fps=24.0,
        )
        self.assertFalse(plan.adjusted_for_min_tail)
        self.assertEqual(plan.total_chunks, 3)
        for c in plan.chunks:
            self.assertAlmostEqual(c.duration_seconds, 10.0, places=5)
            self.assertEqual(c.frame_count, 241)

    def test_normal_tail_above_2s(self) -> None:
        sr = 48000
        plan = chunker.compute_chunk_boundaries(
            total_samples=int(25.5 * sr),
            sample_rate=sr,
            chunk_length=10.0,
            min_last_chunk=2.0,
            target_model=chunker.MODEL_LTX_2_5,
            fps=24.0,
        )
        self.assertFalse(plan.adjusted_for_min_tail)
        self.assertEqual(plan.total_chunks, 3)
        self.assertAlmostEqual(plan.chunks[0].duration_seconds, 10.0, places=5)
        self.assertAlmostEqual(plan.chunks[1].duration_seconds, 10.0, places=5)
        self.assertAlmostEqual(plan.chunks[2].duration_seconds, 5.5, places=5)
        self.assertEqual(plan.chunks[2].frame_count, 137)

    def test_tail_under_2s_rebalances_preceding_chunks(self) -> None:
        sr = 44100
        plan = chunker.compute_chunk_boundaries(
            total_samples=31 * sr,
            sample_rate=sr,
            chunk_length=10.0,
            min_last_chunk=2.0,
            target_model=chunker.MODEL_LTX_2_5,
            fps=24.0,
        )
        self.assertTrue(plan.adjusted_for_min_tail)
        self.assertEqual(plan.total_chunks, 4)
        for c in plan.chunks[:-1]:
            self.assertAlmostEqual(c.duration_seconds, 29.0 / 3.0, places=4)
        self.assertAlmostEqual(plan.chunks[-1].duration_seconds, 2.0, places=5)
        self.assertEqual(sum(c.num_samples for c in plan.chunks), 31 * sr)

    def test_fractional_chunk_7_65s_rebalance_minimax(self) -> None:
        sr = 44100
        plan = chunker.compute_chunk_boundaries(
            total_samples=16 * sr,
            sample_rate=sr,
            chunk_length=7.65,
            min_last_chunk=2.0,
            target_model=chunker.MODEL_MINIMAX_H3,
            fps=30.0,
        )
        self.assertTrue(plan.adjusted_for_min_tail)
        self.assertEqual(plan.effective_fps, 24.0)
        self.assertTrue(any("24" in w for w in plan.warnings))
        self.assertEqual(plan.total_chunks, 3)
        self.assertAlmostEqual(plan.chunks[0].duration_seconds, 7.0, places=4)
        self.assertAlmostEqual(plan.chunks[1].duration_seconds, 7.0, places=4)
        self.assertAlmostEqual(plan.chunks[2].duration_seconds, 2.0, places=4)
        self.assertEqual(plan.chunks[0].frame_count, 175)
        self.assertEqual(plan.chunks[2].frame_count, 56)

    def test_long_track_grid_locked_never_oversizes_tail(self) -> None:
        sr = 48000
        for model in chunker.SUPPORTED_MODELS:
            # 203.0s track (~20 chunks) with 10s target and grid lock enabled
            total_samples = 203 * sr
            plan = chunker.compute_chunk_boundaries(
                total_samples=total_samples,
                sample_rate=sr,
                chunk_length=10.0,
                min_last_chunk=2.0,
                target_model=model,
                fps=24.0,
                snap_chunks_to_model_grid=True,
            )
            self.assertEqual(sum(c.num_samples for c in plan.chunks), total_samples)
            for c in plan.chunks:
                self.assertLessEqual(c.duration_seconds, 10.2)
                self.assertGreaterEqual(c.duration_seconds, 2.0 - 1e-3)

    def test_min_last_chunk_clamped_when_larger_than_chunk_length(self) -> None:
        sr = 44100
        plan = chunker.compute_chunk_boundaries(
            total_samples=10 * sr,
            sample_rate=sr,
            chunk_length=3.0,
            min_last_chunk=5.0,
            target_model=chunker.MODEL_LTX_2_5,
            fps=24.0,
        )
        self.assertTrue(any("clamped" in w for w in plan.warnings))
        self.assertEqual(sum(c.num_samples for c in plan.chunks), 10 * sr)

    def test_short_audio_single_chunk(self) -> None:
        sr = 44100
        plan = chunker.compute_chunk_boundaries(
            total_samples=int(1.4 * sr),
            sample_rate=sr,
            chunk_length=10.0,
            min_last_chunk=2.0,
            target_model=chunker.MODEL_LTX_2_5,
            fps=24.0,
        )
        self.assertEqual(plan.total_chunks, 1)
        self.assertAlmostEqual(plan.chunks[0].duration_seconds, 1.4, places=4)

    def test_edge_case_tiny_chunk_cannot_all_exceed_2s(self) -> None:
        sr = 44100
        plan = chunker.compute_chunk_boundaries(
            total_samples=int(3.2 * sr),
            sample_rate=sr,
            chunk_length=2.5,
            min_last_chunk=2.0,
            target_model=chunker.MODEL_LTX_2_5,
            fps=24.0,
        )
        self.assertTrue(plan.adjusted_for_min_tail)
        self.assertEqual(plan.total_chunks, 2)
        self.assertAlmostEqual(plan.chunks[0].duration_seconds, 1.6, places=4)
        self.assertAlmostEqual(plan.chunks[1].duration_seconds, 1.6, places=4)


class TestNodeExecutionAndServerIntegration(unittest.TestCase):
    def setUp(self) -> None:
        nodes.AUDIO_RAM_CACHE.clear()

    def test_multi_shape_audio_normalization(self) -> None:
        sr = 16000
        for shape in [(sr * 5,), (2, sr * 5), (1, 2, sr * 5), (2, 2, sr * 5)]:
            wf = torch.randn(shape, dtype=torch.float32)
            norm, out_sr = nodes._normalize_audio_input({"waveform": wf, "sample_rate": sr})
            self.assertEqual(norm.ndim, 3)
            self.assertEqual(norm.shape[-1], sr * 5)
            self.assertEqual(out_sr, sr)
            self.assertEqual(norm.device.type, "cpu")

    def test_two_stage_execution_ws_events_and_cache_fallback(self) -> None:
        sr = 16000
        waveform = torch.randn((1, 2, int(21.0 * sr)), dtype=torch.float32)
        audio = {"waveform": waveform, "sample_rate": sr}
        node = nodes.AudioSeparatorAutoDrive()

        emitted_events = []

        class MockPromptServer:
            def __init__(self) -> None:
                self.routes = {}

            def send_sync(self, event_name: str, payload: dict) -> None:
                json.dumps(payload)
                emitted_events.append((event_name, payload))

        orig_server = nodes.PromptServer
        try:
            mock_srv_cls = types.SimpleNamespace(instance=MockPromptServer())
            nodes.PromptServer = mock_srv_cls

            # Stage 1: Prepare & block
            out_stage1 = node.execute(
                audio=audio,
                target_model="LTX-2.5",
                chunk_length=10.0,
                fps=24.0,
                min_last_chunk=2.0,
                start_chunk=2,
                snap_chunks_to_model_grid=False,
                auto_drive_chunk=0,
                auto_drive_session="",
                unique_id="42",
            )
            self.assertEqual(len(out_stage1), len(node.RETURN_TYPES))
            for item in out_stage1:
                self.assertIsInstance(item, nodes.ExecutionBlocker)

            self.assertEqual(len(emitted_events), 1)
            ev_name, ev_payload = emitted_events[0]
            self.assertEqual(ev_name, nodes.EVENT_READY)
            self.assertEqual(ev_payload["total_chunks"], 3)
            self.assertEqual(ev_payload["start_chunk"], 2)
            self.assertEqual(ev_payload["queue_length"], 2)
            self.assertTrue(ev_payload["adjusted_for_min_tail"])

            session = nodes.AUDIO_RAM_CACHE.get("42")
            self.assertIsNotNone(session)
            assert session is not None

            # Stage 2: Execute all 3 chunks & reconstruct stereo audio bit-for-bit
            reconstructed = []
            for idx in (1, 2, 3):
                chunk_audio, dur, frames, out_fps, chunk_idx, total, tag = node.execute(
                    audio=audio,
                    target_model="LTX-2.5",
                    chunk_length=10.0,
                    fps=24.0,
                    min_last_chunk=2.0,
                    start_chunk=2,
                    snap_chunks_to_model_grid=False,
                    auto_drive_chunk=idx,
                    auto_drive_session=session.session_id,
                    unique_id="42",
                )
                self.assertEqual(chunk_idx, idx)
                self.assertEqual(total, 3)
                self.assertEqual(out_fps, 24.0)
                self.assertEqual((frames - 1) % 8, 0)
                self.assertEqual(tag, f"chunk_0{idx}_of_03")
                self.assertEqual(chunk_audio["waveform"].shape[:2], (1, 2))
                reconstructed.append(chunk_audio["waveform"])
                if idx < 3:
                    self.assertAlmostEqual(dur, 9.5, places=4)
                else:
                    self.assertAlmostEqual(dur, 2.0, places=4)

            self.assertTrue(torch.equal(torch.cat(reconstructed, dim=-1), waveform))
            running_events = [e for e in emitted_events if e[0] == nodes.EVENT_CHUNK_RUNNING]
            self.assertEqual(len(running_events), 3)

            # Test cache-miss resilience
            freed = nodes.AUDIO_RAM_CACHE.clear("42")
            self.assertGreater(freed, 0.0)
            self.assertIsNone(nodes.AUDIO_RAM_CACHE.get("42"))
            chunk_audio_3, dur_3, _, _, idx_3, total_3, _ = node.execute(
                audio=audio,
                target_model="LTX-2.5",
                chunk_length=10.0,
                fps=24.0,
                min_last_chunk=2.0,
                start_chunk=3,
                snap_chunks_to_model_grid=False,
                auto_drive_chunk=3,
                auto_drive_session=session.session_id,
                unique_id="42",
            )
            self.assertEqual(idx_3, 3)
            self.assertEqual(total_3, 3)
            self.assertAlmostEqual(dur_3, 2.0, places=4)
            self.assertTrue(torch.equal(chunk_audio_3["waveform"], reconstructed[2]))

            # Test out-of-range chunk raises cleanly
            with self.assertRaises(ValueError):
                node.execute(
                    audio=audio,
                    target_model="LTX-2.5",
                    chunk_length=10.0,
                    fps=24.0,
                    min_last_chunk=2.0,
                    start_chunk=1,
                    snap_chunks_to_model_grid=False,
                    auto_drive_chunk=99,
                    auto_drive_session=session.session_id,
                    unique_id="42",
                )
        finally:
            nodes.PromptServer = orig_server


if __name__ == "__main__":
    unittest.main()
