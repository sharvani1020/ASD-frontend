# app.py — Optimized for CPU inference

import os
os.environ['TORCHDYNAMO_DISABLE'] = '1'

from flask import Flask, request, jsonify
from flask_cors import CORS
import torch
import numpy as np
import tempfile
import base64
import time
import platform
import uuid
import threading
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from scipy.interpolate import interp1d, griddata
import io
import mne

try:
    import onnxruntime as ort
    ONNX_AVAILABLE = True
except Exception:
    ort = None
    ONNX_AVAILABLE = False

from model import load_model

if platform.system().lower() == 'windows' and hasattr(torch, 'compile'):
    def _compile_noop(model, *args, **kwargs):
        return model
    torch.compile = _compile_noop

app  = Flask(__name__)
CORS(app)

DEVICE     = 'cuda' if torch.cuda.is_available() else 'cpu'
MODEL_PATH = 'cnn_transformer_v2_best.pth'
ONNX_MODEL_PATH = 'cnn_transformer_v2_best_static.onnx'
THRESHOLD  = 0.45
BACKEND_INSTANCE_ID = str(uuid.uuid4())
APP_DEBUG_TOKEN = 'v2026-04-19b'
MODEL_LOCK = threading.Lock()
ENABLE_HEATMAP = True
ENABLE_ONNX_RUNTIME = True
ONNX_INFER_BATCH_SIZE = 1
EVENT_MERGE_GAP_SEC = 6.0
MIN_EVENT_DURATION_SEC = 10.0
VERBOSE_INFERENCE_PROGRESS = False
REQUEST_PROGRESS = {}
REQUEST_PROGRESS_LOCK = threading.Lock()
onnx_session = None

# Approximate 10-20 2D layout coordinates in normalized head space.
ELECTRODE_POS_2D = {
    'FP1': (-0.40, 0.92), 'FP2': (0.40, 0.92),
    'F7': (-0.86, 0.52),  'F3': (-0.42, 0.52),  'FZ': (0.00, 0.58),  'F4': (0.42, 0.52),  'F8': (0.86, 0.52),
    'T7': (-0.98, 0.00),  'T3': (-0.98, 0.00),  'C3': (-0.48, 0.00), 'CZ': (0.00, 0.00), 'C4': (0.48, 0.00),
    'T8': (0.98, 0.00),   'T4': (0.98, 0.00),
    'P7': (-0.86, -0.52), 'T5': (-0.86, -0.52), 'P3': (-0.42, -0.52), 'PZ': (0.00, -0.58), 'P4': (0.42, -0.52),
    'P8': (0.86, -0.52),  'T6': (0.86, -0.52),
    'O1': (-0.40, -0.92), 'O2': (0.40, -0.92),  'OZ': (0.00, -0.95),
    'A1': (-1.05, -0.15), 'A2': (1.05, -0.15),
}


def _canonicalize_channel_token(token):
    t = str(token).upper().strip()
    t = t.replace('EEG ', '').replace('REF', '').replace('.', '').replace(' ', '')
    t = t.replace('FPZ', 'FZ')
    return t


def _channel_xy_from_name(ch_name):
    name = str(ch_name).upper().strip()
    parts = [p for p in name.replace(' ', '').split('-') if p]
    if not parts:
        parts = [name]

    pts = []
    for p in parts:
        key = _canonicalize_channel_token(p)
        if key in ELECTRODE_POS_2D:
            pts.append(ELECTRODE_POS_2D[key])

    if not pts:
        return None

    if len(pts) == 1:
        return pts[0]

    # Bipolar channel => place marker midway between both electrodes.
    x = float(sum(v[0] for v in pts) / len(pts))
    y = float(sum(v[1] for v in pts) / len(pts))
    return (x, y)


def create_brain_topography_image(channel_names, channel_importance, top_k=3):
    """Create a scalp-like topography image and return base64 + top-k channels."""
    if channel_names is None or channel_importance is None:
        return None, []

    scores = np.asarray(channel_importance, dtype=np.float32)
    if scores.size == 0:
        return None, []

    n = min(len(channel_names), len(scores))
    if n == 0:
        return None, []

    scores = scores[:n]
    names = list(channel_names[:n])

    order = np.argsort(scores)[::-1]
    top_idx = order[:max(1, min(int(top_k), n))]

    top_channels = [
        {
            'name': str(names[i]),
            'importance': float(scores[i]),
            'importance_percent': float(scores[i] * 100.0),
        }
        for i in top_idx
    ]

    # Build interpolation points using only top-k channels for display emphasis.
    pts = []
    vals = []
    for i in top_idx:
        xy = _channel_xy_from_name(names[i])
        if xy is None:
            continue
        pts.append(xy)
        vals.append(float(scores[i]))

    if len(pts) < 2:
        return None, top_channels

    # Add low-value boundary anchors to keep contours inside a scalp outline.
    theta = np.linspace(0, 2 * np.pi, 40, endpoint=False)
    for t in theta:
        pts.append((0.99 * np.cos(t), 0.99 * np.sin(t)))
        vals.append(0.0)

    pts = np.asarray(pts, dtype=np.float32)
    vals = np.asarray(vals, dtype=np.float32)

    gx, gy = np.mgrid[-1.05:1.05:240j, -1.05:1.05:240j]
    zi = griddata(pts, vals, (gx, gy), method='cubic', fill_value=np.nan)
    if np.isnan(zi).all():
        zi = griddata(pts, vals, (gx, gy), method='nearest', fill_value=0.0)
    else:
        nearest = griddata(pts, vals, (gx, gy), method='nearest', fill_value=0.0)
        zi = np.where(np.isnan(zi), nearest, zi)

    r = np.sqrt(gx**2 + gy**2)
    mask = r <= 1.0
    zmask = np.ma.array(zi, mask=~mask)

    fig, ax = plt.subplots(figsize=(5.5, 5.5), dpi=140)
    fig.patch.set_facecolor('#0b1020')
    ax.set_facecolor('#0b1020')

    im = ax.imshow(
        zmask.T,
        origin='lower',
        extent=[-1.05, 1.05, -1.05, 1.05],
        cmap='jet',
        vmin=0.0,
        vmax=max(0.25, float(np.nanmax(vals))),
        interpolation='bilinear'
    )

    # Head outline + simple nose/ears to look like EEG topomap style.
    head = plt.Circle((0, 0), 1.0, edgecolor='white', facecolor='none', linewidth=2)
    ax.add_patch(head)
    ax.plot([-0.12, 0.0, 0.12], [1.0, 1.10, 1.0], color='white', linewidth=2)
    ax.plot([-1.00, -1.07, -1.00], [0.18, 0.0, -0.18], color='white', linewidth=2)
    ax.plot([1.00, 1.07, 1.00], [0.18, 0.0, -0.18], color='white', linewidth=2)

    # Mark and label top-3 channels only.
    for row in top_channels:
        xy = _channel_xy_from_name(row['name'])
        if xy is None:
            continue
        ax.scatter([xy[0]], [xy[1]], s=36, c='white', edgecolors='black', linewidths=0.7, zorder=6)
        ax.text(
            xy[0] + 0.02,
            xy[1] + 0.02,
            row['name'],
            color='white',
            fontsize=8,
            fontweight='bold',
            zorder=7,
            bbox=dict(facecolor=(0, 0, 0, 0.45), edgecolor='none', pad=1.5)
        )

    cbar = plt.colorbar(im, ax=ax, fraction=0.05, pad=0.04)
    cbar.set_label('Importance', color='white', fontsize=8)
    cbar.ax.yaxis.set_tick_params(color='white', labelsize=7)
    plt.setp(plt.getp(cbar.ax.axes, 'yticklabels'), color='white')

    ax.set_xlim(-1.15, 1.2)
    ax.set_ylim(-1.12, 1.15)
    ax.set_aspect('equal')
    ax.axis('off')
    ax.set_title('Brain Topography (Top 3 Channels)', color='white', fontsize=10, pad=8)

    buf = io.BytesIO()
    plt.savefig(buf, format='png', bbox_inches='tight', facecolor=fig.get_facecolor())
    buf.seek(0)
    b64 = base64.b64encode(buf.read()).decode('utf-8')
    plt.close(fig)

    return b64, top_channels


def set_request_progress(request_id, percent, stage, detail=None, done=False, error=None):
    if not request_id:
        return
    with REQUEST_PROGRESS_LOCK:
        REQUEST_PROGRESS[request_id] = {
            'percent': max(0, min(100, int(percent))),
            'stage': stage,
            'detail': detail,
            'done': bool(done),
            'error': error,
            'updated_at': time.time(),
        }

# ── Fix 1: Load model + optimize for inference ─────────────────────────────
print(f"🚀 Loading model on {DEVICE}...")
print(f"🧭 app.py: {os.path.abspath(__file__)} | cwd: {os.getcwd()} | token: {APP_DEBUG_TOKEN}")
model = load_model(MODEL_PATH, DEVICE)
model.eval()  # ALWAYS eval mode — disables dropout during inference

# Hard-disable torch.compile for now to avoid TorchDynamo compiler
# toolchain issues on Windows (cl.exe not found).
USE_TORCH_COMPILE = False
print("ℹ️  torch.compile disabled for stability")

print(f"✅ Model ready on {DEVICE}")


def _export_model_to_onnx_if_needed(
    torch_model,
    onnx_path=ONNX_MODEL_PATH,
    n_channels=23,
    n_timepoints=1024,
):
    """Export PyTorch model to ONNX once for faster CPU inference."""
    if os.path.exists(onnx_path):
        return

    print("🧩 ONNX model not found. Exporting from PyTorch weights...")
    dummy = torch.randn(1, 1, n_channels, n_timepoints, device=DEVICE)
    torch_model.eval()
    with torch.no_grad():
        try:
            # Prefer the dynamo exporter first: it supports more ops than the legacy path.
            torch.onnx.export(
                torch_model,
                dummy,
                onnx_path,
                export_params=True,
                opset_version=18,
                do_constant_folding=True,
                input_names=['input'],
                output_names=['logits'],
                dynamo=True,
            )
        except Exception as dynamo_error:
            print(f"⚠️  Dynamo ONNX export failed: {dynamo_error}. Retrying legacy export...")
            torch.onnx.export(
                torch_model,
                dummy,
                onnx_path,
                export_params=True,
                opset_version=17,
                do_constant_folding=True,
                input_names=['input'],
                output_names=['logits'],
            )
    print(f"✅ ONNX export complete: {onnx_path}")


def _init_onnx_runtime(torch_model):
    """Initialize ONNX Runtime session with safe fallback to PyTorch."""
    if not ENABLE_ONNX_RUNTIME:
        print("ℹ️  ONNX runtime disabled by config")
        return None

    if not ONNX_AVAILABLE:
        print("⚠️  onnxruntime not installed. Falling back to PyTorch inference.")
        return None

    try:
        _export_model_to_onnx_if_needed(torch_model)

        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.enable_cpu_mem_arena = True

        providers = ['CPUExecutionProvider']
        session = ort.InferenceSession(ONNX_MODEL_PATH, sess_options=so, providers=providers)
        print("✅ ONNX Runtime session initialized (CPUExecutionProvider)")
        return session
    except Exception as e:
        print(f"⚠️  ONNX init failed: {e}. Falling back to PyTorch inference.")
        return None


onnx_session = _init_onnx_runtime(model)


# ── Fix 5: Fast vectorized windowing (no Python loop) ─────────────────────
def fast_preprocess_and_window(edf_path,
                                window_sec=4,
                                step_sec=1,
                                target_sfreq=256,
                                start_sec=None,
                                max_duration_sec=None):
    """
    Optimized preprocessing + windowing using numpy stride tricks.

    WHY faster than before:
    Before: Python loop creating one window at a time
    Now: numpy creates ALL windows simultaneously using memory views
    This is 10-50x faster for large files.
    """
    t0  = time.time()

    # Load EDF lazily first. This avoids loading very long recordings
    # into memory before optional quick-test cropping.
    raw = mne.io.read_raw_edf(edf_path, preload=False, verbose=False)

    segment_start_sec = float(start_sec) if start_sec is not None else 0.0
    if segment_start_sec < 0:
        segment_start_sec = 0.0

    # Optional quick-test mode: only process first N seconds BEFORE loading.
    if max_duration_sec is not None:
        max_duration_sec = float(max_duration_sec)
        start_sec_val = segment_start_sec
        if max_duration_sec > 0:
            end_sec = start_sec_val + max_duration_sec
            file_end_sec = float(raw.times[-1])
            if start_sec_val >= file_end_sec:
                raise ValueError(
                    f"Start second {start_sec_val} is beyond file end {file_end_sec:.2f}."
                )
            raw.crop(
                tmin=start_sec_val,
                tmax=min(end_sec, file_end_sec),
                include_tmax=False,
            )

    # Load only the selected segment into memory.
    raw.load_data()

    # Pick EEG channels
    eeg_ch = [ch for ch in raw.ch_names
               if any(x in ch.upper()
                      for x in ['FP','F','T','C','P','O'])]
    if not eeg_ch:
        eeg_ch = raw.ch_names
    raw.pick_channels(eeg_ch[:23], ordered=False)

    # Filter + resample
    raw.filter(l_freq=0.5, h_freq=40.0, verbose=False)
    raw.notch_filter(freqs=60.0, verbose=False)
    if raw.info['sfreq'] != target_sfreq:
        raw.resample(target_sfreq, verbose=False)

    data = raw.get_data()  # (n_channels, n_times)
    n_channels, n_times = data.shape
    sfreq = int(raw.info['sfreq'])

    print(f"   Preprocessing: {time.time()-t0:.1f}s")
    t1 = time.time()

    # ── Fix 5: Vectorized windowing ────────────────────────────────────────
    window_samples = int(window_sec * sfreq)   # 1024
    step_samples   = int(step_sec   * sfreq)   # 256

    # Calculate number of windows
    max_start = n_times - window_samples
    if max_start <= 0:
        raise ValueError(
            f"Signal too short for {window_sec}s window after preprocessing. "
            f"Need at least {window_samples} samples, got {n_times}."
        )
    # Match training loop semantics exactly:
    # range(0, n_times - window_samples, step_samples)
    n_windows = ((max_start - 1) // step_samples) + 1

    # Use numpy stride tricks to create all windows at once
    # WITHOUT copying data — just creates views into existing array
    # shape: (n_windows, n_channels, window_samples)
    from numpy.lib.stride_tricks import as_strided

    shape   = (n_windows, n_channels, window_samples)
    strides = (
        data.strides[1] * step_samples,  # stride between windows
        data.strides[0],                  # stride between channels
        data.strides[1]                   # stride between timepoints
    )
    windows_view = as_strided(data, shape=shape, strides=strides)

    # Copy to contiguous array (needed for normalization)
    windows = windows_view.copy().astype(np.float32)

    # ── Vectorized normalization (all windows at once) ─────────────────────
    # shape: (n_windows, n_channels, window_samples)
    mean = windows.mean(axis=2, keepdims=True)   # (N, 23, 1)
    std  = windows.std(axis=2,  keepdims=True)   # (N, 23, 1)
    windows = (windows - mean) / (std + 1e-8)

    # Start times for each window
    time_starts = segment_start_sec + (np.arange(n_windows) * step_sec)

    print(f"   Windowing    : {time.time()-t1:.1f}s  ({n_windows} windows)")
    return windows, time_starts, sfreq, list(raw.ch_names)


# ── Fix 2+3: Fast batch inference + heatmap only if seizure ───────────────
def run_inference(windows, batch_size=256, on_progress=None):
    """
    Run model on all windows with large batches.

    Fix 2: torch.no_grad() throughout — no gradient tracking needed
    Fix 3: batch_size=256 — 4x larger than before
    WHY larger batch: CPU processes multiple windows in parallel
                      diminishing returns above 512 on most CPUs
    """
    all_probs = []
    t0 = time.time()

    # ONNX path: fastest for bulk prediction on CPU
    if onnx_session is not None:
        X_np = np.expand_dims(windows.astype(np.float32, copy=False), axis=1)
        input_name = onnx_session.get_inputs()[0].name
        onnx_bs = max(1, int(ONNX_INFER_BATCH_SIZE))

        for i in range(0, len(X_np), onnx_bs):
            batch_np = X_np[i:i+onnx_bs]
            logits = onnx_session.run(None, {input_name: batch_np})[0]
            logits = np.asarray(logits).reshape(-1)
            probs = 1.0 / (1.0 + np.exp(-logits))
            all_probs.extend(probs.tolist())

            if on_progress is not None:
                on_progress(min(i + onnx_bs, len(X_np)), len(X_np))

            if VERBOSE_INFERENCE_PROGRESS and i % (onnx_bs * 50) == 0:
                pct = 100 * i / len(X_np)
                print(f"   Inference(ONNX bs={onnx_bs}): {pct:.0f}% ({i}/{len(X_np)})")

        print(f"   Inference(ONNX): {time.time()-t0:.1f}s total")
        return np.array(all_probs, dtype=np.float32)

    # Fallback path: original PyTorch inference
    X_tensor = torch.FloatTensor(windows).unsqueeze(1)
    with torch.no_grad():
        for i in range(0, len(X_tensor), batch_size):
            batch   = X_tensor[i:i+batch_size].to(DEVICE)
            outputs = model(batch)
            probs   = torch.sigmoid(outputs).cpu().numpy()
            all_probs.extend(probs)

            if on_progress is not None:
                on_progress(min(i + batch_size, len(X_tensor)), len(X_tensor))

            if VERBOSE_INFERENCE_PROGRESS and i % (batch_size * 5) == 0:
                pct = 100 * i / len(X_tensor)
                print(f"   Inference(PyTorch): {pct:.0f}% ({i}/{len(X_tensor)})")

    print(f"   Inference(PyTorch): {time.time()-t0:.1f}s total")
    return np.array(all_probs)


def group_seizure_windows(
    seizure_idx,
    time_starts,
    all_probs,
    step_sec=1.0,
    merge_gap_sec=6.0,
    min_event_duration_sec=10.0,
):
    """Group consecutive seizure windows into seizure events."""
    if len(seizure_idx) == 0:
        return []

    merge_gap_idx = int(np.ceil(float(merge_gap_sec) / float(step_sec)))
    if merge_gap_idx < 1:
        merge_gap_idx = 1

    events    = []
    start_idx = seizure_idx[0]
    prev_idx  = seizure_idx[0]

    for idx in seizure_idx[1:]:
        if idx - prev_idx <= merge_gap_idx:
            prev_idx = idx
        else:
            events.append((start_idx, prev_idx))
            start_idx = idx
            prev_idx  = idx
    events.append((start_idx, prev_idx))

    events_out = [{
        'start_sec'  : float(time_starts[s]),
        'end_sec'    : float(time_starts[e] + 4),
        'confidence' : float(all_probs[s:e+1].max() * 100),
        'duration_sec': float(time_starts[e] + 4 - time_starts[s])
    } for s, e in events]

    if min_event_duration_sec is None:
        return events_out

    min_event_duration_sec = float(min_event_duration_sec)
    if min_event_duration_sec <= 0:
        return events_out

    return [
        event for event in events_out
        if float(event['duration_sec']) >= min_event_duration_sec
    ]


def build_top_windows_diagnostics(all_probs, time_starts, top_k=20, window_sec=4):
    """Return top-k highest probability windows with timestamps."""
    if len(all_probs) == 0:
        return []

    k = min(top_k, len(all_probs))
    top_idx = np.argsort(all_probs)[-k:][::-1]

    rows = []
    for idx in top_idx:
        prob = float(all_probs[idx])
        rows.append({
            'window_index': int(idx),
            'start_sec': float(time_starts[idx]),
            'end_sec': float(time_starts[idx] + window_sec),
            'probability_raw': prob,
            'confidence_percent': float(prob * 100.0),
            'above_threshold': bool(prob > THRESHOLD),
        })
    return rows


def generate_heatmap_for_window(window):
    """
    Fix 3: Only called when seizure IS detected.
    Grad-CAM for the highest-confidence seizure window.
    """
    gradients   = []
    activations = []

    def save_grad(grad):
        gradients.append(grad.detach().cpu())

    def fwd_hook(module, inp, out):
        activations.append(out.detach().cpu())
        out.register_hook(save_grad)

    # Hook onto branch_4s (most informative branch)
    # Access underlying model if compiled
    base_model = model._orig_mod if hasattr(model, '_orig_mod') else model
    hook       = base_model.branch_4s.pool.register_forward_hook(fwd_hook)

    x = torch.FloatTensor(window).unsqueeze(0).unsqueeze(0).to(DEVICE)
    x.requires_grad = True

    # Need gradients for CAM so temporarily disable no_grad
    output = model(x)
    prob   = torch.sigmoid(output).item()
    output.backward()
    hook.remove()

    if not activations or not gradients:
        return None, prob, None, None

    act  = activations[0]
    grad = gradients[0]

    if act.dim() >= 4 and grad.dim() >= 4:
        w   = grad.mean(dim=tuple(range(2, grad.dim())), keepdim=True)
        cam = torch.relu((w * act).sum(dim=1)).squeeze()
    elif act.dim() == 3 and grad.dim() == 3:
        w   = grad.mean(dim=2, keepdim=True)
        if act.shape[0] == 1:
            cam = torch.relu((w * act).sum(dim=1)).squeeze()
        else:
            cam = torch.relu((w * act).sum(dim=0)).squeeze()
    elif act.dim() == 2 and grad.dim() == 2:
        w   = grad.mean(dim=1, keepdim=True)
        cam = torch.relu((w * act).sum(dim=0)).squeeze()
    else:
        return None, prob, None, None

    cam = cam.detach().cpu().numpy()

    if cam.max() > cam.min():
        cam = (cam - cam.min()) / (cam.max() - cam.min())
    else:
        cam = np.ones_like(cam) * 0.5

    # Input-gradient saliency gives channel-level and time-level model focus
    # for this specific 4s window.
    x_grad = x.grad.detach().cpu().numpy().squeeze()  # (n_channels, n_timepoints)
    grad_abs = np.abs(x_grad)

    channel_importance = grad_abs.mean(axis=1)
    if channel_importance.max() > channel_importance.min():
        channel_importance = (channel_importance - channel_importance.min()) / (
            channel_importance.max() - channel_importance.min()
        )
    else:
        channel_importance = np.ones_like(channel_importance) * 0.5

    temporal_attention = grad_abs.mean(axis=0)
    if temporal_attention.max() > temporal_attention.min():
        temporal_attention = (temporal_attention - temporal_attention.min()) / (
            temporal_attention.max() - temporal_attention.min()
        )
    else:
        temporal_attention = np.ones_like(temporal_attention) * 0.5

    return cam, prob, temporal_attention.astype(np.float32), channel_importance.astype(np.float32)


def create_heatmap_image(window, cam_scores, confidence):
    """Create heatmap PNG (single channel) with correct time axis and return as base64 string.
    
    window: shape (n_channels, 1024) - 4-second windows at 256 Hz
    cam_scores: shape (128,) - attention weights from Grad-CAM
    confidence: float - seizure confidence percentage
    """
    # Use first channel
    signal = window[0]
    time_axis   = np.linspace(0, 4, 1024)  # 1024 samples over 4 seconds at 256Hz
    token_times = np.linspace(0, 4, 128)   # 128 CAM tokens

    # Interpolate CAM scores to match sample rate
    attn_interp = interp1d(
        token_times, cam_scores, kind='cubic'
    )(time_axis)
    attn_interp = np.clip(attn_interp, 0, 1)

    fig, axes = plt.subplots(2, 1, figsize=(12, 6))
    fig.suptitle(
        f'Seizure Detected — Confidence: {confidence:.1f}%',
        fontsize=13, fontweight='bold'
    )

    # Top panel: Raw EEG signal
    axes[0].plot(time_axis, signal,
                 color='#534AB7', linewidth=1)
    axes[0].set_title('EEG signal (Channel 0 — highest confidence window)')
    axes[0].set_ylabel('Amplitude (normalized)')
    axes[0].grid(alpha=0.3)
    axes[0].set_xlim(0, 4)

    # Bottom panel: Attention heatmap overlay
    axes[1].plot(time_axis, signal,
                 color='#534AB7', alpha=0.6, linewidth=1)
    for i in range(len(time_axis)-1):
        color = plt.cm.RdYlBu_r(attn_interp[i])
        axes[1].axvspan(
            time_axis[i], time_axis[i+1],
            alpha=attn_interp[i] * 0.5,
            color=color, linewidth=0
        )
    axes[1].set_title('Attention heatmap — Red = model focused here')
    axes[1].set_xlabel('Time (seconds)')
    axes[1].set_ylabel('Amplitude')
    axes[1].grid(alpha=0.3)
    axes[1].set_xlim(0, 4)

    sm = plt.cm.ScalarMappable(
        cmap='RdYlBu_r', norm=plt.Normalize(0, 1)
    )
    sm.set_array([])
    plt.colorbar(sm, ax=axes[1], pad=0.01).set_label(
        'Attention weight', fontsize=9
    )

    plt.tight_layout()

    buf = io.BytesIO()
    plt.savefig(buf, format='png', dpi=100, bbox_inches='tight')
    buf.seek(0)
    b64 = base64.b64encode(buf.read()).decode('utf-8')
    plt.close()

    return b64


# ── Routes ─────────────────────────────────────────────────────────────────
@app.route('/health', methods=['GET'])
def health():
    return jsonify({
        'status': 'running',
        'device': DEVICE,
        'model' : 'CNN+Transformer v2 (optimized)',
        'inference_runtime': 'onnxruntime' if onnx_session is not None else 'pytorch',
        'onnx_available': bool(ONNX_AVAILABLE),
        'torch_compile_enabled': USE_TORCH_COMPILE,
        'platform': platform.system(),
        'pid': os.getpid(),
        'backend_instance_id': BACKEND_INSTANCE_ID,
        'app_debug_token': APP_DEBUG_TOKEN,
    })


@app.route('/progress/<request_id>', methods=['GET'])
def progress(request_id):
    with REQUEST_PROGRESS_LOCK:
        data = REQUEST_PROGRESS.get(request_id)
    if data is None:
        return jsonify({'error': 'Unknown request_id'}), 404
    return jsonify(data)


@app.route('/predict', methods=['POST'])
def predict():
    if 'file' not in request.files:
        return jsonify({'error': 'No file uploaded'}), 400

    file = request.files['file']
    if not file.filename.endswith('.edf'):
        return jsonify({'error': 'Only .edf files supported'}), 400

    if not MODEL_LOCK.acquire(blocking=False):
        return jsonify({
            'error': 'Backend is busy processing another file. Please retry in a moment.'
        }), 429

    t_total = time.time()
    request_id = request.form.get('request_id')
    set_request_progress(request_id, 2, 'queued', 'Request received by backend')

    try:
        # Save temp file
        set_request_progress(request_id, 5, 'upload', 'Saving uploaded EDF to temporary file')
        with tempfile.NamedTemporaryFile(
            suffix='.edf', delete=False
        ) as tmp:
            file.save(tmp.name)
            tmp_path = tmp.name

        print(f"\n📦 Processing: {file.filename}")

        # Optional quick-test inputs from frontend form data
        start_sec = request.form.get('start_sec')
        max_duration_sec = request.form.get('max_duration_sec')

        # Step 1: Preprocess + window
        set_request_progress(request_id, 12, 'preprocess', 'Reading EDF and running filtering/resampling/windowing')
        windows, time_starts, sfreq, eeg_channels = fast_preprocess_and_window(
            tmp_path,
            start_sec=start_sec,
            max_duration_sec=max_duration_sec
        )
        set_request_progress(request_id, 45, 'preprocess_done', f'Prepared {len(windows)} windows')

        # Step 2: Run inference (large batches, no gradients)
        set_request_progress(request_id, 50, 'inference', 'Running model inference batches')

        def _inference_progress(done, total):
            ratio = done / max(total, 1)
            pct = 50 + int(ratio * 35)
            set_request_progress(
                request_id,
                pct,
                'inference',
                f'Inference batches: {done}/{total} windows'
            )

        all_probs = run_inference(windows, batch_size=256, on_progress=_inference_progress)
        all_preds = (all_probs > THRESHOLD).astype(int)
        set_request_progress(request_id, 88, 'postprocess', 'Grouping seizure windows and building diagnostics')

            # Step 3: Find seizure windows
        seizure_idx = np.where(all_preds == 1)[0]
        print(f"   Positive windows: {len(seizure_idx)}")

        # Step 4: Group into events
        seizure_events = group_seizure_windows(
            seizure_idx,
            time_starts,
            all_probs,
            step_sec=1.0,
            merge_gap_sec=EVENT_MERGE_GAP_SEC,
            min_event_duration_sec=MIN_EVENT_DURATION_SEC,
        )
        seizure_detected = len(seizure_events) > 0

        print(f"   Seizure events after filtering: {len(seizure_events)}")
        top_windows = build_top_windows_diagnostics(
            all_probs, time_starts, top_k=20, window_sec=4
        )

        # ── Heatmap generation (disabled for faster testing) ───────────────
        heatmap_b64 = None
        best_win_idx = None
        best_win_confidence = None
        best_window_start_sec = None
        best_window_end_sec = None
        temporal_attention_bars = None
        temporal_peak_sec = None
        channel_importance = None
        brain_topography_b64 = None
        top_channels = []
        topography_primary_channel = None
        if seizure_detected and ENABLE_HEATMAP:
            set_request_progress(request_id, 92, 'heatmap', 'Generating Grad-CAM heatmap')
            print("   Generating heatmap for highest confidence window...")
            t_heatmap = time.time()

            best_win_idx       = int(all_probs.argmax())
            best_win_confidence = float(all_probs[best_win_idx] * 100)
            best_window_start_sec = float(time_starts[best_win_idx])
            best_window_end_sec = float(time_starts[best_win_idx] + 4.0)

            cam_scores, _, temporal_attn, channel_attn = generate_heatmap_for_window(
                windows[best_win_idx]
            )

            if cam_scores is not None:
                heatmap_b64 = create_heatmap_image(
                    windows[best_win_idx],
                    cam_scores,
                    best_win_confidence
                )

            if temporal_attn is not None and len(temporal_attn) > 0:
                # Compress 4-second window into exactly 4 bins (1 bar per second).
                n_bins = 4
                edges = np.linspace(0, len(temporal_attn), n_bins + 1, dtype=int)
                bars = []
                for i in range(n_bins):
                    s = edges[i]
                    e = edges[i + 1]
                    if e <= s:
                        e = min(len(temporal_attn), s + 1)
                    bars.append(float(np.mean(temporal_attn[s:e])))

                bars_np = np.asarray(bars, dtype=np.float32)
                if bars_np.max() > bars_np.min():
                    bars_np = (bars_np - bars_np.min()) / (bars_np.max() - bars_np.min())
                else:
                    bars_np = np.ones_like(bars_np) * 0.5

                temporal_attention_bars = bars_np.tolist()
                peak_idx = int(np.argmax(bars_np))
                # 4s window, 4 bins => 1s per bin, report bin center in seconds.
                temporal_peak_sec = float((peak_idx + 0.5) * (4.0 / n_bins))

            if channel_attn is not None and len(channel_attn) > 0:
                channel_importance = np.asarray(channel_attn, dtype=np.float32).tolist()
                brain_topography_b64, top_channels = create_brain_topography_image(
                    eeg_channels,
                    channel_importance,
                    top_k=3,
                )
                if top_channels:
                    topography_primary_channel = top_channels[0].get('name')

                print(f"   Heatmap: {time.time()-t_heatmap:.1f}s")
        elif seizure_detected:
            print("   Seizure detected — heatmap generation disabled ✅")
        else:
            print("   No seizure — skipping heatmap generation ✅")

        # Cleanup
        os.unlink(tmp_path)
        set_request_progress(request_id, 97, 'finalizing', 'Preparing response payload')

        total_time = time.time() - t_total
        print(f"✅ Total time: {total_time:.1f}s")

        # Build response
        set_request_progress(request_id, 100, 'done', 'Prediction complete', done=True)
        return jsonify({
            'filename'        : file.filename,
            'total_windows'   : int(len(windows)),
            'processing_time_sec': round(total_time, 2),
            'start_sec'       : float(start_sec) if start_sec is not None else None,
            'segment_duration_sec': float(max_duration_sec) if max_duration_sec is not None else None,
            'backend_instance_id': BACKEND_INSTANCE_ID,
            'torch_compile_enabled': USE_TORCH_COMPILE,
            'app_debug_token': APP_DEBUG_TOKEN,
            'seizure_detected': seizure_detected,
            'seizure_count'   : len(seizure_events),
            'seizure_windows' : int(len(seizure_idx)),
            'seizure_events'  : seizure_events,
            'threshold_raw'   : float(THRESHOLD),
            'threshold_percent': float(THRESHOLD * 100),
            'max_probability_raw': float(all_probs.max()),
            'max_confidence'  : float(all_probs.max() * 100),
            'top_windows'     : top_windows,
            'probability_series': np.asarray(all_probs, dtype=np.float32).tolist(),
            'time_starts': np.asarray(time_starts, dtype=np.float32).tolist(),
            'eeg_channels': eeg_channels,
            'heatmap_window': ({
                'window_index': int(best_win_idx),
                'start_sec': float(best_window_start_sec),
                'end_sec': float(best_window_end_sec),
                'confidence_percent': float(best_win_confidence),
            } if best_win_idx is not None else None),
            'heatmap'         : heatmap_b64,
            'temporal_attention': temporal_attention_bars,
            'temporal_peak_sec': temporal_peak_sec,
            'channel_importance': channel_importance,
            'brain_topography': brain_topography_b64,
            'top_channels': top_channels,
            'topography_primary_channel': topography_primary_channel,
            # Summary for frontend display
            'summary': (
                f"Detected {len(seizure_events)} seizure event(s) "
                f"with {all_probs.max()*100:.1f}% max confidence"
                if seizure_detected
                else "No seizure activity detected"
            )
        })

    except Exception as e:
        if 'tmp_path' in locals() and os.path.exists(tmp_path):
            os.unlink(tmp_path)
        set_request_progress(request_id, 100, 'error', str(e), done=True, error=str(e))
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500
    finally:
        MODEL_LOCK.release()


if __name__ == '__main__':
    # threaded=False: prevents model being called from multiple threads
    # We run threaded=True so /health remains responsive during long predicts;
    # MODEL_LOCK ensures only one predict runs at a time.
    port = int(os.getenv('PORT', '5055'))
    print(f"🌐 Starting API on port {port}")
    app.run(debug=False, host='0.0.0.0', port=port, threaded=True)