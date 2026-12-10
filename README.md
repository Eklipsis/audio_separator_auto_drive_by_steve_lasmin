# Audio Separator Auto-drive by Steve Lasmin

A ComfyUI custom node that slices audio tracks from **LoadAudio** into sample-accurate chunks cached in **CPU RAM**, prompts you to confirm before queuing, and feeds each chunk one-by-one into your **LTX-2.5** or **MiniMax-H3** video generation workflow queue—with built-in **start-from-chunk resume** for OOM/crash recovery.

[![ComfyUI Registry](https://img.shields.io/badge/ComfyUI_Registry-stevelasmin4real-blue)](https://registry.comfy.org/publishers/stevelasmin4real)
[![Boosty](https://img.shields.io/badge/Support_on-Boosty-f15f2c)](https://boosty.to/stevelasmin)

---

## Features

- **Exact Sample-Accurate Slicing in CPU RAM:** Cuts audio into your chosen duration (e.g., `10.0s` or `7.65s`) and keeps chunks in CPU RAM so zero GPU VRAM is wasted.
- **Smart `< 2.0s` Tail Balancing:** If the final chunk would be shorter than `min_last_chunk` (default `2.0s`), all preceding chunks are evenly shortened so the final chunk is guaranteed to be at least `2.0s` with zero dropped samples.
- **Two-Stage Confirmation Workflow:** Clicking ComfyUI's **Run** button slices and caches the audio in RAM, blocks downstream video nodes (`ExecutionBlocker`), updates the **frontend-only Queue Length** readout, and opens a confirmation modal displaying every chunk's exact duration and frame count.
- **One-by-One Native Queue Feeding (OOM-Safe):** Clicking **Yes** submits each chunk as an individual ComfyUI queue job with its own injected chunk index and RAM session ID—bypassing stale cache issues and allowing you to cancel or recover mid-batch.
- **Resume from Any Chunk:** If chunk #4 hits an OOM or error, set `start_chunk = 4` (or click chunk #4 directly in the modal) and click **▶ Queue / Resume from RAM**—no need to re-render chunks 1–3.
- **Dedicated LTX-2.5 & MiniMax-H3 Alignment:**
  - **LTX-2.5:** Computes exact **`8k + 1`** latent-aligned frame counts (`9, 17, ..., 49, 97, 121, 185, 241...`) at your chosen FPS (`24`, `25`, `48`, `50`, etc.).
  - **MiniMax-H3:** Locks effective FPS to native **`24 fps`** and computes exact **`17k + 5`** frame counts (`5, 22, 39, 56, ..., 124, 243, 362...`).
  - **Optional Grid-Locked Cuts (`snap_chunks_to_model_grid`):** Enable to lock cut boundaries themselves to exact `8k + 1` or `17k + 5` frame boundaries for zero-seam clip stitching without ever oversizing the final chunk.

---

## Installation

### Option 1 — ComfyUI Manager / Comfy Registry
Install directly via ComfyUI Manager or `comfy-cli`:
```bash
comfy node registry-install audio_separator_auto_drive_by_steve_lasmin
```

### Option 2 — Manual / Git Clone
Clone or extract `audio_separator_auto_drive_by_steve_lasmin` into your `ComfyUI/custom_nodes/` folder:
```bash
cd ComfyUI/custom_nodes
git clone https://github.com/Eklipsis/audio_separator_auto_drive_by_steve_lasmin.git
```

Expected folder layout:
```text
ComfyUI/
└── custom_nodes/
    └── audio_separator_auto_drive_by_steve_lasmin/
        ├── __init__.py
        ├── audio_separator_auto_drive_by_steve_lasmin.py
        ├── chunker_by_steve_lasmin.py
        ├── js/
        │   └── audio_separator_auto_drive_by_steve_lasmin.js
        ├── pyproject.toml
        ├── requirements.txt
        ├── LICENSE
        └── README.md
```

Restart ComfyUI and hard-refresh your browser (`Ctrl+Shift+R` / `Cmd+Shift+R`). Search for **`Audio Separator Auto-drive by Steve Lasmin`** under `Steve Lasmin/Audio`.

No extra `pip` dependencies are required—it runs entirely on PyTorch and ComfyUI's built-in libraries.

---

## Node Parameters & Outputs

### Inputs
| Parameter | Type | Default | Description |
| --- | --- | --- | --- |
| `audio` | `AUDIO` | — | Connect directly from ComfyUI's **LoadAudio** node. |
| `target_model` | Dropdown | `LTX-2.5` | Choose `LTX-2.5` (`8k+1` grid) or `MiniMax-H3` (`17k+5` grid @ 24fps). |
| `chunk_length` | `FLOAT` | `10.0` | Target chunk length in seconds (e.g., `10.0` or `7.65`). |
| `fps` | `FLOAT` | `24.0` | Target video FPS (used for LTX-2.5; MiniMax-H3 locks to `24.0`). |
| `min_last_chunk` | `FLOAT` | `2.0` | Minimum final chunk duration (s). Earlier chunks auto-adjust if the tail is shorter. |
| `start_chunk` | `INT` | `1` | 1-based chunk index to start queuing from (resume support). |
| `snap_chunks_to_model_grid` | `BOOLEAN` | `False` | `Exact Seconds` (off) or `Grid-Locked` (on) cut points. |

### Frontend-Only UI Controls (Never Serialized to Backend)
- **Queue Length:** Live readout showing exact jobs to be queued (e.g. `3 jobs (Chunks 4–6 of 6)`).
- **RAM Cache:** Displays cached chunk count, RAM size in MB, model/FPS, and live progress (`▶ Chunk 2/6`).
- **▶ Queue / Resume from RAM:** Opens the confirmation modal directly from RAM without re-slicing.
- **🗑 Clear RAM Cache:** Frees cached audio tensors from CPU RAM immediately.

### Outputs
| Output | Type | Description |
| --- | --- | --- |
| `audio` | `AUDIO` | Current sliced audio chunk pulled from RAM. |
| `duration_seconds` | `FLOAT` | Exact length of this chunk in seconds (shorter on the final chunk). |
| `frame_count` | `INT` | Exact model-valid frame count (`8k+1` for LTX-2.5, `17k+5` for MiniMax-H3). |
| `fps` | `FLOAT` | Effective video FPS (`fps` for LTX-2.5, `24.0` for MiniMax-H3). |
| `chunk_index` | `INT` | 1-based index of the current chunk (`1` to `total_chunks`). |
| `total_chunks` | `INT` | Total number of chunks sliced from the audio file. |
| `chunk_tag` | `STRING` | Zero-padded label (e.g. `chunk_01_of_06`) ideal for `SaveVideo` `filename_prefix`. |

---

## Wiring Guide

### LTX-2.5 Workflow
1. `LoadAudio` → `audio` input on **Audio Separator Auto-drive by Steve Lasmin**.
2. Set `target_model = LTX-2.5`, `fps = 24` (or `25` / `48` / `50`), `chunk_length = 10.0` (or `7.65`).
3. Connect outputs:
   - `audio` → your LTX-2.5 audio encoder / audio guide / `SaveVideo` audio input.
   - `frame_count` → `length` input on `EmptyLTXVLatentVideo` (guaranteed `8k + 1`).
   - `fps` → `frame_rate` input on LTX-2.5 conditioning / `SaveVideo`.
   - `chunk_tag` → `filename_prefix` on `SaveVideo` (optional, keeps clips cleanly ordered).

### MiniMax-H3 Workflow
1. `LoadAudio` → `audio` input on **Audio Separator Auto-drive by Steve Lasmin**.
2. Set `target_model = MiniMax-H3`, `chunk_length = 10.0` (recommended `<= 15.0s` for single-pass, or pair with `MiniMaxH3ContextWindows` for longer chunks).
3. Connect outputs:
   - `audio` → `MiniMaxH3AddGuide` / reference audio / `SaveVideo` audio input.
   - `frame_count` → `length` input on `MiniMaxH3ImageToVideo` / `MiniMaxH3TextToVideo` (guaranteed `17k + 5` at 24 fps).
   - `chunk_tag` → `filename_prefix` on `SaveVideo`.

---

## Resuming After an OOM or Interruption

1. Clear any failed/remaining items from ComfyUI's queue if needed and adjust VRAM settings.
2. Set **`start_chunk`** to the first unfinished chunk (e.g., if chunks 1–3 succeeded and chunk 4 OOM'd, set `start_chunk = 4`).
3. Click **`▶ Queue / Resume from RAM`** on the node (or click ComfyUI's main **Run** button if ComfyUI was restarted).
4. Verify the **Queue Length** in the modal and click **Yes**.

---

## Running Unit Tests

```bash
python -m unittest discover -s tests -v
```

---

## Author, Contact & Support

- **Author:** Steve Lasmin
- **GitHub:** [github.com/Eklipsis](https://github.com/Eklipsis)
- **ComfyUI Registry Publisher ID:** `stevelasmin4real`
- **Email:** [real.eclipse@gmail.com](mailto:real.eclipse@gmail.com)
- **Support / Boosty:** [boosty.to/stevelasmin](https://boosty.to/stevelasmin)

---

## License

MIT License — Copyright (c) 2026 Steve Lasmin.
