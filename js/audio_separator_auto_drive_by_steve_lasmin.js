/**
 * Audio Separator Auto-drive by Steve Lasmin — ComfyUI Frontend Extension
 *
 * Author:  Steve Lasmin (GitHub: Eklipsis | Comfy Registry: stevelasmin4real)
 * Contact: real.eclipse@gmail.com
 * Support: https://boosty.to/stevelasmin
 */

import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const NODE_CLASS = "AudioSeparatorAutoDrive";
const EXTENSION_NAME = "SteveLasmin.AudioSeparatorAutoDrive";

const EVENT_READY = "steve_lasmin.audio_autodrive.ready";
const EVENT_CHUNK_RUNNING = "steve_lasmin.audio_autodrive.chunk_running";
const EVENT_CLEARED = "steve_lasmin.audio_autodrive.cleared";
const MODAL_ID = "steve-lasmin-audio-autodrive-modal";
const STYLE_ID = "steve-lasmin-audio-autodrive-styles";

/**
 * Per-node frontend cache of the latest RAM session summary.
 * Keys are stringified node IDs.
 */
const nodeSessionState = new Map();
let activeModalCleanup = null;

function formatError(err) {
    if (!err) return "Unknown error";
    if (typeof err === "string") return err;
    if (err.response) {
        const resp = err.response;
        if (resp.error) {
            const msg = typeof resp.error === "string"
                ? resp.error
                : resp.error.message || JSON.stringify(resp.error);
            if (resp.node_errors && Object.keys(resp.node_errors).length > 0) {
                return `${msg}\n${JSON.stringify(resp.node_errors)}`;
            }
            return msg;
        }
        if (resp.node_errors && Object.keys(resp.node_errors).length > 0) {
            return JSON.stringify(resp.node_errors);
        }
    }
    if (err.message) return err.message;
    try {
        return JSON.stringify(err);
    } catch {
        return String(err);
    }
}

function injectStylesOnce() {
    if (document.getElementById(STYLE_ID)) return;
    const style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = `
        #${MODAL_ID} {
            position: fixed;
            inset: 0;
            z-index: 10050;
            background: rgba(10, 12, 16, 0.76);
            backdrop-filter: blur(4px);
            display: flex;
            align-items: center;
            justify-content: center;
            font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            color: #e6ebf2;
        }
        #${MODAL_ID} .slad-card {
            width: min(680px, 94vw);
            max-height: 88vh;
            display: flex;
            flex-direction: column;
            background: #1a1d24;
            border: 1px solid #323846;
            border-radius: 12px;
            box-shadow: 0 24px 60px rgba(0, 0, 0, 0.55);
            overflow: hidden;
        }
        #${MODAL_ID} .slad-header {
            padding: 16px 20px 12px;
            background: #20242e;
            border-bottom: 1px solid #2e3442;
            display: flex;
            align-items: baseline;
            justify-content: space-between;
            gap: 12px;
        }
        #${MODAL_ID} .slad-title {
            font-size: 16px;
            font-weight: 700;
            color: #ffffff;
            margin: 0;
        }
        #${MODAL_ID} .slad-subtitle {
            font-size: 12px;
            color: #93a0b4;
        }
        #${MODAL_ID} .slad-body {
            padding: 16px 20px;
            overflow-y: auto;
            display: flex;
            flex-direction: column;
            gap: 14px;
        }
        #${MODAL_ID} .slad-badges {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
        }
        #${MODAL_ID} .slad-badge {
            background: #262b36;
            border: 1px solid #363d4d;
            border-radius: 6px;
            padding: 5px 10px;
            font-size: 12px;
            color: #d6deea;
        }
        #${MODAL_ID} .slad-badge strong {
            color: #ffffff;
        }
        #${MODAL_ID} .slad-banner {
            padding: 10px 12px;
            border-radius: 8px;
            font-size: 12.5px;
            line-height: 1.45;
        }
        #${MODAL_ID} .slad-banner-info {
            background: rgba(59, 130, 246, 0.14);
            border: 1px solid rgba(59, 130, 246, 0.4);
            color: #bfdbfe;
        }
        #${MODAL_ID} .slad-banner-warn {
            background: rgba(245, 158, 11, 0.14);
            border: 1px solid rgba(245, 158, 11, 0.45);
            color: #fde68a;
        }
        #${MODAL_ID} .slad-control-bar {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            background: #222732;
            border: 1px solid #343b4a;
            border-radius: 8px;
            padding: 12px 14px;
        }
        #${MODAL_ID} .slad-control-group {
            display: flex;
            align-items: center;
            gap: 10px;
            font-size: 13px;
        }
        #${MODAL_ID} .slad-select {
            background: #14171d;
            color: #ffffff;
            border: 1px solid #444d60;
            border-radius: 6px;
            padding: 6px 10px;
            font-size: 13px;
            cursor: pointer;
        }
        #${MODAL_ID} .slad-queue-pill {
            background: rgba(34, 197, 94, 0.16);
            border: 1px solid rgba(34, 197, 94, 0.45);
            color: #86efac;
            padding: 6px 12px;
            border-radius: 999px;
            font-size: 13px;
            font-weight: 600;
        }
        #${MODAL_ID} .slad-table-wrap {
            max-height: 250px;
            overflow-y: auto;
            border: 1px solid #2e3442;
            border-radius: 8px;
            background: #15181e;
        }
        #${MODAL_ID} table {
            width: 100%;
            border-collapse: collapse;
            font-size: 12.5px;
        }
        #${MODAL_ID} th {
            position: sticky;
            top: 0;
            background: #20242e;
            color: #9aa7bc;
            font-weight: 600;
            text-align: left;
            padding: 8px 10px;
            border-bottom: 1px solid #2e3442;
        }
        #${MODAL_ID} td {
            padding: 7px 10px;
            border-bottom: 1px solid #232833;
        }
        #${MODAL_ID} tr.slad-row {
            cursor: pointer;
            transition: background 0.12s ease;
        }
        #${MODAL_ID} tr.slad-row:hover {
            background: rgba(255, 255, 255, 0.05);
        }
        #${MODAL_ID} tr.slad-row-skipped {
            opacity: 0.45;
        }
        #${MODAL_ID} tr.slad-row-start {
            background: rgba(34, 197, 94, 0.12);
        }
        #${MODAL_ID} .slad-status-queued {
            color: #4ade80;
            font-weight: 600;
        }
        #${MODAL_ID} .slad-status-skipped {
            color: #94a3b8;
        }
        #${MODAL_ID} .slad-hint {
            font-size: 11.5px;
            color: #8996ab;
            margin: 0;
        }
        #${MODAL_ID} .slad-footer {
            padding: 14px 20px;
            background: #20242e;
            border-top: 1px solid #2e3442;
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
        }
        #${MODAL_ID} .slad-btn-group {
            display: flex;
            gap: 10px;
        }
        #${MODAL_ID} .slad-btn {
            border-radius: 7px;
            padding: 9px 16px;
            font-size: 13px;
            font-weight: 600;
            cursor: pointer;
            border: 1px solid transparent;
            transition: filter 0.12s ease, opacity 0.12s ease;
        }
        #${MODAL_ID} .slad-btn:hover:not(:disabled) {
            filter: brightness(1.1);
        }
        #${MODAL_ID} .slad-btn:disabled {
            opacity: 0.55;
            cursor: not-allowed;
        }
        #${MODAL_ID} .slad-btn-yes {
            background: #22c55e;
            color: #06210f;
        }
        #${MODAL_ID} .slad-btn-no {
            background: #2d3340;
            border-color: #424a5c;
            color: #e6ebf2;
        }
        #${MODAL_ID} .slad-btn-danger {
            background: transparent;
            border-color: rgba(239, 68, 68, 0.45);
            color: #fca5a5;
            padding: 8px 12px;
            font-size: 12px;
        }
    `;
    document.head.appendChild(style);
}

function hideInternalWidget(widget) {
    if (!widget) return;
    widget.type = "hidden";
    widget.hidden = true;
    widget.serialize = false;
    widget.computeSize = () => [0, -4];
}

function getWidget(node, name) {
    return node?.widgets?.find((w) => w.name === name) || null;
}

function makeReadOnlyWidget(widget) {
    if (!widget) return;
    widget.serialize = false;
    widget.disabled = true;
}

function formatSeconds(sec) {
    return `${Number(sec).toFixed(2)}s`;
}

function isInputLinked(node, name) {
    return Boolean(node?.inputs?.some((inp) => inp.name === name && inp.link != null));
}

function hasSlicingSettingsChanged(node, detail) {
    if (!node || !detail) return false;
    const model = getWidget(node, "target_model")?.value;
    const chunkLen = Number(getWidget(node, "chunk_length")?.value);
    const fps = Number(getWidget(node, "fps")?.value);
    const minLast = Number(getWidget(node, "min_last_chunk")?.value);
    const snap = Boolean(getWidget(node, "snap_chunks_to_model_grid")?.value);

    if (!isInputLinked(node, "target_model") && model !== undefined && String(model) !== String(detail.target_model)) return true;
    if (!isInputLinked(node, "chunk_length") && !Number.isNaN(chunkLen) && Math.abs(chunkLen - Number(detail.requested_chunk_length)) > 1e-3) return true;
    if (!isInputLinked(node, "fps") && !Number.isNaN(fps) && Math.abs(fps - Number(detail.requested_fps)) > 1e-3) return true;
    const effectiveChunkLen = isInputLinked(node, "chunk_length") ? Number(detail.requested_chunk_length) : (chunkLen || minLast);
    if (!isInputLinked(node, "min_last_chunk") && !Number.isNaN(minLast) && Math.abs(Math.min(minLast, effectiveChunkLen) - Number(detail.min_last_chunk)) > 1e-3) return true;
    if (!isInputLinked(node, "snap_chunks_to_model_grid") && snap !== Boolean(detail.snap_chunks_to_model_grid)) return true;
    return false;
}

function findNodeByUniqueId(uniqueId) {
    const idStr = String(uniqueId);
    const graph = app?.graph;
    if (!graph) return null;

    // Direct lookup for root graph nodes
    const numericId = Number(idStr);
    if (!Number.isNaN(numericId) && String(numericId) === idStr) {
        const direct = graph.getNodeById?.(numericId);
        if (direct) return direct;
    }

    const byStr = graph.getNodeById?.(idStr);
    if (byStr) return byStr;

    // Subgraph composite IDs (e.g. "5:12") -> match tail ID & class
    const tailId = idStr.includes(":") ? idStr.split(":").pop() : idStr;
    const allNodes = graph._nodes || [];
    for (const node of allNodes) {
        if (node.comfyClass === NODE_CLASS && (String(node.id) === idStr || String(node.id) === tailId)) {
            return node;
        }
    }

    // Fallback: single AudioSeparatorAutoDrive node in graph
    const matching = allNodes.filter((n) => n.comfyClass === NODE_CLASS);
    return matching.length === 1 ? matching[0] : null;
}

function resolvePromptNodeKey(output, uniqueId, node) {
    if (!output || typeof output !== "object") return null;

    const candidates = [String(uniqueId), node ? String(node.id) : null].filter(Boolean);
    for (const key of candidates) {
        if (output[key] && output[key].class_type === NODE_CLASS) {
            return key;
        }
    }

    // Subgraph key ending with `:<node.id>`
    if (node) {
        const suffix = `:${node.id}`;
        const suffixMatch = Object.keys(output).find(
            (k) => k.endsWith(suffix) && output[k]?.class_type === NODE_CLASS
        );
        if (suffixMatch) return suffixMatch;
    }

    // Final fallback if only one AudioSeparatorAutoDrive exists in prompt
    const allMatches = Object.keys(output).filter((k) => output[k]?.class_type === NODE_CLASS);
    return allMatches.length === 1 ? allMatches[0] : null;
}

function updateFrontendWidgets(node, summary, overrideStatusText = null) {
    if (!node) return;
    const queueWidget = getWidget(node, "Queue Length");
    const ramWidget = getWidget(node, "RAM Cache");
    const startWidget = getWidget(node, "start_chunk");

    if (!summary || !summary.cached) {
        if (queueWidget) queueWidget.value = "Pending (run once to slice)";
        if (ramWidget) ramWidget.value = overrideStatusText || "Empty";
        app.graph?.setDirtyCanvas?.(true, true);
        return;
    }

    const total = Number(summary.total_chunks) || 0;
    const requestedStart = startWidget ? Number(startWidget.value) || 1 : Number(summary.start_chunk) || 1;
    const clampedStart = Math.max(1, Math.min(requestedStart, Math.max(1, total)));
    const queueLen = total > 0 ? total - clampedStart + 1 : 0;

    if (queueWidget) {
        queueWidget.value = `${queueLen} job${queueLen === 1 ? "" : "s"} (Chunks ${clampedStart}–${total} of ${total})`;
    }
    if (ramWidget) {
        ramWidget.value =
            overrideStatusText ||
            `${total} chunks | ${Number(summary.ram_mb).toFixed(2)} MB | ${summary.target_model} @ ${summary.effective_fps}fps`;
    }
    app.graph?.setDirtyCanvas?.(true, true);
}

function closeExistingModal() {
    if (typeof activeModalCleanup === "function") {
        activeModalCleanup();
        activeModalCleanup = null;
    }
    const existing = document.getElementById(MODAL_ID);
    if (existing) {
        existing.remove();
    }
}

async function clearRamOnServer(nodeId, node) {
    const res = await api.fetchApi("/steve_lasmin/audio_autodrive/clear", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ node_id: String(nodeId) }),
    });
    if (!res.ok) {
        throw new Error(`Failed to clear RAM cache (HTTP ${res.status})`);
    }
    const data = await res.json();
    nodeSessionState.delete(String(nodeId));
    if (node) {
        nodeSessionState.delete(String(node.id));
        updateFrontendWidgets(node, null, `Cleared (${data.freed_mb} MB freed)`);
    }
    return data;
}

async function fetchStatusFromServer(nodeId, startChunk = 1) {
    const res = await api.fetchApi(
        `/steve_lasmin/audio_autodrive/status/${encodeURIComponent(String(nodeId))}?start_chunk=${encodeURIComponent(String(startChunk))}`
    );
    if (!res.ok) {
        return { cached: false, node_id: String(nodeId) };
    }
    return await res.json();
}

async function queueChunksOneByOne(node, detail, startChunk) {
    const totalChunks = Number(detail.total_chunks);
    const clampedStart = Math.max(1, Math.min(Number(startChunk), totalChunks));

    // Ensure the live node's start_chunk reflects the user's confirmed choice
    const startWidget = getWidget(node, "start_chunk");
    if (startWidget) {
        startWidget.value = clampedStart;
    }

    let queuedCount = 0;
    for (let chunkIdx = clampedStart; chunkIdx <= totalChunks; chunkIdx++) {
        // Re-evaluate graphToPrompt per chunk so random seeds (e.g. rgthree Seed = -1)
        // advance cleanly for each queued job, and clone via JSON to avoid structuredClone
        // DataCloneError on Proxy / non-cloneable frontend metadata objects.
        const promptData = await app.graphToPrompt();
        const { output, workflow } = promptData;

        const promptNodeKey = resolvePromptNodeKey(output, detail.node_id, node);
        if (!promptNodeKey) {
            throw new Error(
                "Could not locate 'Audio Separator Auto-drive by Steve Lasmin' in the active workflow graph. " +
                "Make sure the node is not muted or bypassed."
            );
        }

        const clonedOutput = JSON.parse(JSON.stringify(output));
        if (!clonedOutput[promptNodeKey].inputs) {
            clonedOutput[promptNodeKey].inputs = {};
        }
        clonedOutput[promptNodeKey].inputs.auto_drive_chunk = chunkIdx;
        clonedOutput[promptNodeKey].inputs.auto_drive_session = String(detail.session_id);

        // number = 0 appends each chunk job sequentially in FIFO order
        const response = await api.queuePrompt(0, {
            output: clonedOutput,
            workflow,
        });

        if (response?.error) {
            const errMsg =
                typeof response.error === "string"
                    ? response.error
                    : response.error.message || JSON.stringify(response.error);
            throw new Error(`ComfyUI rejected chunk ${chunkIdx}: ${errMsg}`);
        }
        if (response?.node_errors && Object.keys(response.node_errors).length > 0) {
            throw new Error(
                `Workflow validation failed on chunk ${chunkIdx}: ${JSON.stringify(response.node_errors)}`
            );
        }
        queuedCount++;
    }

    updateFrontendWidgets(
        node,
        detail,
        `Queued ${queuedCount} job${queuedCount === 1 ? "" : "s"} (Chunks ${clampedStart}–${totalChunks})`
    );
    return queuedCount;
}

function openConfirmationModal(node, detail) {
    injectStylesOnce();
    closeExistingModal();

    const totalChunks = Number(detail.total_chunks) || 1;
    const startWidget = getWidget(node, "start_chunk");
    let selectedStart = Math.max(
        1,
        Math.min(Number(startWidget?.value ?? detail.start_chunk ?? 1), totalChunks)
    );

    const overlay = document.createElement("div");
    overlay.id = MODAL_ID;

    const card = document.createElement("div");
    card.className = "slad-card";

    // Header
    const header = document.createElement("div");
    header.className = "slad-header";
    const title = document.createElement("h3");
    title.className = "slad-title";
    title.textContent = "Audio Separator Auto-drive";
    const subtitle = document.createElement("span");
    subtitle.className = "slad-subtitle";
    subtitle.textContent = "by Steve Lasmin — Confirm Video Generation Queue";
    header.append(title, subtitle);

    // Body
    const body = document.createElement("div");
    body.className = "slad-body";

    // Summary badges
    const badges = document.createElement("div");
    badges.className = "slad-badges";
    const gridLabel = detail.target_model === "MiniMax-H3" ? "17k+5" : "8k+1";
    const badgeSpecs = [
        ["Model", `${detail.target_model} (${gridLabel})`],
        ["FPS", `${detail.effective_fps} fps`],
        ["Total Audio", formatSeconds(detail.total_duration)],
        ["Chunks in RAM", `${totalChunks} (${Number(detail.ram_mb).toFixed(2)} MB)`],
    ];
    for (const [label, val] of badgeSpecs) {
        const b = document.createElement("span");
        b.className = "slad-badge";
        b.innerHTML = `${label}: <strong></strong>`;
        b.querySelector("strong").textContent = val;
        badges.appendChild(b);
    }
    body.appendChild(badges);

    // Warn if user modified slicing settings since this RAM snapshot was created
    if (hasSlicingSettingsChanged(node, detail)) {
        const staleBanner = document.createElement("div");
        staleBanner.className = "slad-banner slad-banner-warn";
        staleBanner.textContent =
            "Note: Slicing settings on the node have changed since this RAM cache was created. " +
            "Click ComfyUI's Run button to re-slice with the new settings, or click Yes to queue the cached chunks below.";
        body.appendChild(staleBanner);
    }

    // Info banner if last chunk < min_last_chunk triggered automatic rebalancing
    if (detail.adjusted_for_min_tail) {
        const infoBanner = document.createElement("div");
        infoBanner.className = "slad-banner slad-banner-info";
        infoBanner.textContent =
            `Smart Tail Balance applied: the final chunk would have been shorter than ` +
            `${Number(detail.min_last_chunk).toFixed(2)}s, so preceding chunks were evenly ` +
            `adjusted to ensure the last chunk is at least ${Number(detail.min_last_chunk).toFixed(2)}s.`;
        body.appendChild(infoBanner);
    }

    // Model-specific advisory warnings
    if (Array.isArray(detail.warnings) && detail.warnings.length > 0) {
        const warnBanner = document.createElement("div");
        warnBanner.className = "slad-banner slad-banner-warn";
        warnBanner.textContent = detail.warnings.join(" ");
        body.appendChild(warnBanner);
    }

    // Start-from-chunk selector + live queue length pill
    const controlBar = document.createElement("div");
    controlBar.className = "slad-control-bar";

    const controlGroup = document.createElement("div");
    controlGroup.className = "slad-control-group";

    const selectLabel = document.createElement("label");
    selectLabel.textContent = "Start Queue from Chunk:";
    selectLabel.htmlFor = "slad-start-chunk-select";

    const select = document.createElement("select");
    select.id = "slad-start-chunk-select";
    select.className = "slad-select";
    for (let i = 1; i <= totalChunks; i++) {
        const c = detail.chunks[i - 1];
        const opt = document.createElement("option");
        opt.value = String(i);
        opt.textContent = `Chunk #${i} (${formatSeconds(c.duration_seconds)}, ${c.frame_count}f)`;
        if (i === selectedStart) opt.selected = true;
        select.appendChild(opt);
    }
    controlGroup.append(selectLabel, select);

    const queuePill = document.createElement("div");
    queuePill.className = "slad-queue-pill";

    controlBar.append(controlGroup, queuePill);
    body.appendChild(controlBar);

    // Chunk breakdown table
    const tableWrap = document.createElement("div");
    tableWrap.className = "slad-table-wrap";
    const table = document.createElement("table");
    table.innerHTML = `
        <thead>
            <tr>
                <th>#</th>
                <th>Time Range</th>
                <th>Exact Length</th>
                <th>Frames (${gridLabel})</th>
                <th>Queue Status</th>
            </tr>
        </thead>
    `;
    const tbody = document.createElement("tbody");
    const rowRefs = [];

    for (const chunk of detail.chunks) {
        const tr = document.createElement("tr");
        tr.className = "slad-row";

        const tdIdx = document.createElement("td");
        tdIdx.textContent = `#${chunk.index}`;

        const tdRange = document.createElement("td");
        tdRange.textContent = `${formatSeconds(chunk.start_time)} → ${formatSeconds(chunk.end_time)}`;

        const tdDur = document.createElement("td");
        tdDur.textContent = formatSeconds(chunk.duration_seconds);

        const tdFrames = document.createElement("td");
        tdFrames.textContent = `${chunk.frame_count} f`;

        const tdStatus = document.createElement("td");

        tr.append(tdIdx, tdRange, tdDur, tdFrames, tdStatus);
        tr.addEventListener("click", () => {
            selectedStart = chunk.index;
            select.value = String(selectedStart);
            refreshSelectionUI();
        });

        tbody.appendChild(tr);
        rowRefs.push({ tr, tdStatus, index: chunk.index });
    }

    table.appendChild(tbody);
    tableWrap.appendChild(table);
    body.appendChild(tableWrap);

    const hint = document.createElement("p");
    hint.className = "slad-hint";
    hint.textContent =
        "Tip: Click any row above to resume from that chunk. Each chunk is queued as its own ComfyUI job for OOM safety.";
    body.appendChild(hint);

    // Footer buttons
    const footer = document.createElement("div");
    footer.className = "slad-footer";

    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.className = "slad-btn slad-btn-danger";
    clearBtn.textContent = "Clear RAM & Cancel";

    const btnGroup = document.createElement("div");
    btnGroup.className = "slad-btn-group";

    const noBtn = document.createElement("button");
    noBtn.type = "button";
    noBtn.className = "slad-btn slad-btn-no";
    noBtn.textContent = "No — Keep in RAM";

    const yesBtn = document.createElement("button");
    yesBtn.type = "button";
    yesBtn.className = "slad-btn slad-btn-yes";

    btnGroup.append(noBtn, yesBtn);
    footer.append(clearBtn, btnGroup);

    card.append(header, body, footer);
    overlay.appendChild(card);

    function refreshSelectionUI() {
        const queueLen = totalChunks - selectedStart + 1;
        queuePill.textContent = `Queue Length: ${queueLen} job${queueLen === 1 ? "" : "s"}`;
        yesBtn.textContent = `Yes — Queue ${queueLen} Video Job${queueLen === 1 ? "" : "s"}`;

        if (startWidget) {
            startWidget.value = selectedStart;
        }
        updateFrontendWidgets(node, detail);

        for (const row of rowRefs) {
            row.tr.classList.remove("slad-row-skipped", "slad-row-start");
            if (row.index < selectedStart) {
                row.tr.classList.add("slad-row-skipped");
                row.tdStatus.innerHTML = `<span class="slad-status-skipped">Skipped</span>`;
            } else {
                if (row.index === selectedStart) {
                    row.tr.classList.add("slad-row-start");
                }
                row.tdStatus.innerHTML = `<span class="slad-status-queued">Will Queue</span>`;
            }
        }
    }

    select.addEventListener("change", () => {
        selectedStart = Math.max(1, Math.min(Number(select.value) || 1, totalChunks));
        refreshSelectionUI();
    });

    const onKeyDown = (e) => {
        if (e.key === "Escape") {
            cleanup();
        }
    };

    function cleanup() {
        window.removeEventListener("keydown", onKeyDown);
        overlay.remove();
        if (activeModalCleanup === cleanup) {
            activeModalCleanup = null;
        }
    }
    activeModalCleanup = cleanup;

    overlay.addEventListener("click", (e) => {
        if (e.target === overlay) {
            cleanup();
        }
    });

    noBtn.addEventListener("click", () => {
        cleanup();
    });

    clearBtn.addEventListener("click", async () => {
        clearBtn.disabled = true;
        yesBtn.disabled = true;
        try {
            await clearRamOnServer(detail.node_id, node);
        } catch (err) {
            console.error("[AudioSeparatorAutoDrive]", err);
            alert(formatError(err));
        } finally {
            cleanup();
        }
    });

    yesBtn.addEventListener("click", async () => {
        yesBtn.disabled = true;
        noBtn.disabled = true;
        clearBtn.disabled = true;
        yesBtn.textContent = "Queuing...";
        try {
            await queueChunksOneByOne(node, detail, selectedStart);
            cleanup();
        } catch (err) {
            console.error("[AudioSeparatorAutoDrive]", err);
            alert(`Audio Separator Auto-drive Error:\n${formatError(err)}`);
            yesBtn.disabled = false;
            noBtn.disabled = false;
            clearBtn.disabled = false;
            refreshSelectionUI();
        }
    });

    window.addEventListener("keydown", onKeyDown);
    document.body.appendChild(overlay);
    refreshSelectionUI();
}

function attachNodeFrontendUI(node) {
    // 1. Hide internal Stage 2 orchestration widgets (always remain 0 / "" in live graph)
    hideInternalWidget(getWidget(node, "auto_drive_chunk"));
    hideInternalWidget(getWidget(node, "auto_drive_session"));

    // Guard against attaching frontend-only widgets twice
    if (getWidget(node, "Queue Length")) return;

    // 2. Frontend-only Queue Length readout (serialize = false)
    const queueWidget = node.addWidget(
        "text",
        "Queue Length",
        "Pending (run once to slice)",
        () => {},
        { serialize: false }
    );
    makeReadOnlyWidget(queueWidget);

    // 3. Frontend-only RAM Cache status readout (serialize = false)
    const ramWidget = node.addWidget(
        "text",
        "RAM Cache",
        "Empty",
        () => {},
        { serialize: false }
    );
    makeReadOnlyWidget(ramWidget);

    // 4. Keep Queue Length readout live when start_chunk changes
    const startWidget = getWidget(node, "start_chunk");
    if (startWidget) {
        const origCallback = startWidget.callback;
        startWidget.callback = function (...args) {
            const res = origCallback?.apply(this, args);
            const cached = nodeSessionState.get(String(node.id));
            if (cached?.cached) {
                updateFrontendWidgets(node, cached);
            }
            return res;
        };
    }

    // 5. Frontend-only Resume / Queue from RAM button (serialize = false)
    const resumeBtn = node.addWidget(
        "button",
        "▶ Queue / Resume from RAM",
        null,
        async () => {
            try {
                const startVal = Number(getWidget(node, "start_chunk")?.value ?? 1);
                let session = nodeSessionState.get(String(node.id));
                if (!session || !session.cached) {
                    session = await fetchStatusFromServer(node.id, startVal);
                }
                if (!session || !session.cached) {
                    alert(
                        "RAM cache is currently empty for this node.\n" +
                        "Click ComfyUI's Run button once to slice the audio into RAM first."
                    );
                    return;
                }
                nodeSessionState.set(String(node.id), session);
                openConfirmationModal(node, session);
            } catch (err) {
                console.error("[AudioSeparatorAutoDrive]", err);
                alert(`Failed to read RAM cache: ${formatError(err)}`);
            }
        },
        { serialize: false }
    );
    resumeBtn.serialize = false;

    // 6. Frontend-only Clear RAM button (serialize = false)
    const clearBtn = node.addWidget(
        "button",
        "🗑 Clear RAM Cache",
        null,
        async () => {
            try {
                await clearRamOnServer(node.id, node);
            } catch (err) {
                console.error("[AudioSeparatorAutoDrive]", err);
                alert(`Failed to clear RAM cache: ${formatError(err)}`);
            }
        },
        { serialize: false }
    );
    clearBtn.serialize = false;

    // Ensure node box accommodates frontend controls neatly
    const minSize = node.computeSize();
    node.setSize([Math.max(node.size?.[0] || 320, 340), Math.max(node.size?.[1] || 0, minSize[1])]);
}

async function syncExistingRamStatusForNode(node) {
    if (!node || node.comfyClass !== NODE_CLASS) return;
    try {
        const startVal = Number(getWidget(node, "start_chunk")?.value ?? 1);
        const status = await fetchStatusFromServer(node.id, startVal);
        if (status?.cached) {
            nodeSessionState.set(String(node.id), status);
            updateFrontendWidgets(node, status);
        }
    } catch {
        // Silently ignore if server is not yet ready
    }
}

app.registerExtension({
    name: EXTENSION_NAME,

    async setup() {
        api.addEventListener(EVENT_READY, ({ detail }) => {
            if (!detail) return;
            const node = findNodeByUniqueId(detail.node_id);
            if (node) {
                nodeSessionState.set(String(node.id), detail);
            }
            nodeSessionState.set(String(detail.node_id), detail);
            updateFrontendWidgets(node, detail);
            openConfirmationModal(node, detail);
        });

        api.addEventListener(EVENT_CHUNK_RUNNING, ({ detail }) => {
            if (!detail) return;
            const node = findNodeByUniqueId(detail.node_id);
            const cached =
                nodeSessionState.get(String(detail.node_id)) ||
                (node ? nodeSessionState.get(String(node.id)) : null);
            const runningText =
                `▶ Chunk ${detail.chunk_index}/${detail.total_chunks} ` +
                `(${formatSeconds(detail.duration_seconds)}, ${detail.frame_count}f)`;
            updateFrontendWidgets(node, cached, runningText);
        });

        api.addEventListener(EVENT_CLEARED, ({ detail }) => {
            if (!detail) return;
            if (detail.node_id === "*") {
                nodeSessionState.clear();
                for (const node of app.graph?._nodes || []) {
                    if (node.comfyClass === NODE_CLASS) {
                        updateFrontendWidgets(node, null, `Cleared (${detail.freed_mb} MB freed)`);
                    }
                }
                return;
            }
            nodeSessionState.delete(String(detail.node_id));
            const node = findNodeByUniqueId(detail.node_id);
            if (node) {
                nodeSessionState.delete(String(node.id));
                updateFrontendWidgets(node, null, `Cleared (${detail.freed_mb} MB freed)`);
            }
        });
    },

    async nodeCreated(node) {
        if (node.comfyClass !== NODE_CLASS) return;
        attachNodeFrontendUI(node);
    },

    async afterConfigureGraph() {
        const nodes = app.graph?._nodes || [];
        for (const node of nodes) {
            if (node.comfyClass === NODE_CLASS) {
                attachNodeFrontendUI(node);
                // Reset internal fields defensively on workflow load
                const chunkW = getWidget(node, "auto_drive_chunk");
                const sessW = getWidget(node, "auto_drive_session");
                if (chunkW) chunkW.value = 0;
                if (sessW) sessW.value = "";
                syncExistingRamStatusForNode(node);
            }
        }
    },
});
