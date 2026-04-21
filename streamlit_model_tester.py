import base64
import hashlib
import json
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests
import streamlit as st


st.set_page_config(
    page_title="Seizure Model Tester",
    page_icon="EEG",
    layout="wide",
)


if "debug_logs" not in st.session_state:
    st.session_state.debug_logs = []
if "last_response" not in st.session_state:
    st.session_state.last_response = None
if "last_request_meta" not in st.session_state:
    st.session_state.last_request_meta = None


def add_log(level: str, message: str, data=None) -> None:
    st.session_state.debug_logs.append(
        {
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "level": level,
            "message": message,
            "data": data,
        }
    )


def safe_json(response: requests.Response):
    try:
        return response.json(), None
    except Exception as exc:
        return None, str(exc)


def file_sha256(file_bytes: bytes) -> str:
    return hashlib.sha256(file_bytes).hexdigest()


st.title("Seizure Detection Model Tester")
st.caption("Standalone Streamlit frontend for testing your existing Flask model API with detailed debugging.")

with st.sidebar:
    st.header("API Settings")
    backend_url = st.text_input("Backend URL", value="http://127.0.0.1:5055")
    predict_path = st.text_input("Predict Path", value="/predict")
    health_path = st.text_input("Health Path", value="/health")
    timeout_sec = st.slider("Request Timeout (seconds)", min_value=5, max_value=1800, value=300)
    no_read_timeout = st.checkbox("No read timeout for prediction", value=True)

    st.header("Quick Test Mode")
    quick_test = st.checkbox("Process a test segment", value=False)
    quick_start_sec = st.number_input(
        "Quick test start point (seconds)",
        min_value=0,
        value=0,
        step=1,
        disabled=not quick_test,
        help="No hard max. Use any second offset in the file (e.g., 6250).",
    )
    max_duration_sec = st.number_input(
        "Segment duration (seconds)",
        min_value=1,
        value=120,
        step=1,
        disabled=not quick_test,
        help="Length of the segment to process from the start point.",
    )

    st.header("Debug Controls")
    auto_show_raw = st.checkbox("Auto-show raw JSON response", value=True)
    if st.button("Clear Debug Logs", use_container_width=True):
        st.session_state.debug_logs = []
        st.session_state.last_response = None
        st.session_state.last_request_meta = None
        st.success("Debug logs cleared.")

    st.divider()
    st.markdown("### Quick Health Check")
    if st.button("Check Backend Health", use_container_width=True):
        health_url = backend_url.rstrip("/") + health_path
        add_log("INFO", "Health check started", {"url": health_url})
        t0 = time.perf_counter()
        try:
            resp = requests.get(health_url, timeout=timeout_sec)
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            body, json_error = safe_json(resp)
            add_log(
                "INFO",
                "Health check completed",
                {
                    "status_code": resp.status_code,
                    "elapsed_ms": elapsed_ms,
                    "json_error": json_error,
                    "body": body if body is not None else resp.text,
                },
            )
            if resp.ok:
                st.success(f"Health OK ({resp.status_code}) in {elapsed_ms} ms")
            else:
                st.error(f"Health FAILED ({resp.status_code}) in {elapsed_ms} ms")
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            add_log(
                "ERROR",
                "Health check exception",
                {
                    "elapsed_ms": elapsed_ms,
                    "error": str(exc),
                    "traceback": traceback.format_exc(),
                },
            )
            st.error(f"Health exception after {elapsed_ms} ms: {exc}")

col_left, col_right = st.columns([2, 1])

with col_left:
    st.subheader("Upload EDF File")
    uploaded_file = st.file_uploader("Choose an .edf file", type=["edf"])

    run_btn = st.button("Run Model Prediction", type="primary", use_container_width=True)

with col_right:
    st.subheader("Request Preview")
    predict_url = backend_url.rstrip("/") + predict_path
    st.write(f"Predict URL: {predict_url}")
    if no_read_timeout:
        st.write(f"Timeout: connect={min(timeout_sec, 30)}s, read=None")
    else:
        st.write(f"Timeout: {timeout_sec} seconds")

    if uploaded_file is not None:
        file_bytes_preview = uploaded_file.getvalue()
        st.write(f"Filename: {uploaded_file.name}")
        st.write(f"Size: {len(file_bytes_preview)} bytes")
        st.write(f"SHA-256: {file_sha256(file_bytes_preview)[:16]}...")
        if quick_test:
            st.write(
                f"Quick test segment: {int(quick_start_sec)}s to "
                f"{int(quick_start_sec + max_duration_sec)}s"
            )

if run_btn:
    if uploaded_file is None:
        st.warning("Please upload an EDF file first.")
    else:
        # Preflight: verify we are calling the expected backend instance.
        try:
            health_url = backend_url.rstrip("/") + health_path
            health_resp = requests.get(health_url, timeout=min(timeout_sec, 30))
            health_json, _ = safe_json(health_resp)
            add_log("INFO", "Preflight health", {
                "url": health_url,
                "status_code": health_resp.status_code,
                "json": health_json,
            })

            token = None
            if isinstance(health_json, dict):
                token = health_json.get("app_debug_token")

            if token != "v2026-04-19b":
                st.error(
                    "Wrong backend instance detected. "
                    "Set Backend URL to http://127.0.0.1:5055 and restart API."
                )
                st.stop()
        except Exception as exc:
            add_log("ERROR", "Preflight health failed", {
                "error": str(exc),
                "traceback": traceback.format_exc(),
            })
            st.error(f"Backend preflight failed: {exc}")
            st.stop()

        file_bytes = uploaded_file.getvalue()
        request_meta = {
            "predict_url": predict_url,
            "timeout_sec": timeout_sec,
            "no_read_timeout": no_read_timeout,
            "filename": uploaded_file.name,
            "size_bytes": len(file_bytes),
            "sha256": file_sha256(file_bytes),
            "quick_test": quick_test,
            "quick_start_sec": quick_start_sec if quick_test else None,
            "max_duration_sec": max_duration_sec if quick_test else None,
            "started_at": datetime.now().isoformat(),
        }
        st.session_state.last_request_meta = request_meta
        add_log("INFO", "Prediction request started", request_meta)

        with st.spinner("Running prediction on backend..."):
            t0 = time.perf_counter()
            try:
                files = {
                    "file": (
                        uploaded_file.name,
                        file_bytes,
                        "application/octet-stream",
                    )
                }
                form_data = {}
                if quick_test:
                    form_data["start_sec"] = str(int(quick_start_sec))
                    form_data["max_duration_sec"] = str(int(max_duration_sec))
                request_id = str(uuid.uuid4())
                form_data["request_id"] = request_id

                predict_timeout = (min(timeout_sec, 30), None) if no_read_timeout else timeout_sec

                progress_bar = st.progress(0)
                progress_text = st.empty()
                progress_text.info("Starting backend request...")

                def _do_request():
                    return requests.post(
                        predict_url,
                        files=files,
                        data=form_data,
                        timeout=predict_timeout,
                    )

                with ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(_do_request)

                    while not future.done():
                        try:
                            progress_url = backend_url.rstrip("/") + f"/progress/{request_id}"
                            p_resp = requests.get(progress_url, timeout=min(timeout_sec, 10))
                            if p_resp.ok:
                                p_json = p_resp.json()
                                pct = int(p_json.get("percent", 0))
                                stage = p_json.get("stage", "running")
                                detail = p_json.get("detail") or "Working..."
                                progress_bar.progress(max(0, min(100, pct)))
                                progress_text.info(f"{pct}% | {stage}: {detail}")
                        except Exception:
                            # Keep waiting even if one progress poll fails.
                            pass
                        time.sleep(0.5)

                    resp = future.result()

                # One final progress fetch for accurate completion state.
                try:
                    progress_url = backend_url.rstrip("/") + f"/progress/{request_id}"
                    p_resp = requests.get(progress_url, timeout=min(timeout_sec, 10))
                    if p_resp.ok:
                        p_json = p_resp.json()
                        pct = int(p_json.get("percent", 100))
                        stage = p_json.get("stage", "done")
                        detail = p_json.get("detail") or "Prediction complete"
                        progress_bar.progress(max(0, min(100, pct)))
                        progress_text.info(f"{pct}% | {stage}: {detail}")
                    else:
                        progress_bar.progress(100)
                        progress_text.info("100% | done: Prediction complete")
                except Exception:
                    progress_bar.progress(100)
                    progress_text.info("100% | done: Prediction complete")

                elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

                body_json, json_error = safe_json(resp)
                response_meta = {
                    "status_code": resp.status_code,
                    "ok": resp.ok,
                    "elapsed_ms": elapsed_ms,
                    "headers": dict(resp.headers),
                    "json_error": json_error,
                }
                st.session_state.last_response = {
                    "meta": response_meta,
                    "json": body_json,
                    "text": resp.text,
                }

                add_log("INFO", "Prediction response received", response_meta)

                if not resp.ok:
                    st.error(f"Request failed: HTTP {resp.status_code} ({elapsed_ms} ms)")
                else:
                    st.success(f"Request successful: HTTP {resp.status_code} ({elapsed_ms} ms)")

            except Exception as exc:
                elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
                error_meta = {
                    "elapsed_ms": elapsed_ms,
                    "error": str(exc),
                    "traceback": traceback.format_exc(),
                }
                st.session_state.last_response = {
                    "meta": {"ok": False, "status_code": None, "elapsed_ms": elapsed_ms},
                    "json": None,
                    "text": None,
                    "exception": error_meta,
                }
                add_log("ERROR", "Prediction request exception", error_meta)
                st.error(f"Prediction exception after {elapsed_ms} ms: {exc}")

if st.session_state.last_response is not None:
    st.divider()
    st.header("Prediction Output")

    result = st.session_state.last_response
    meta = result.get("meta", {})
    payload = result.get("json")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("HTTP Status", str(meta.get("status_code", "N/A")))
    m2.metric("Elapsed (ms)", str(meta.get("elapsed_ms", "N/A")))
    m3.metric("Request OK", str(meta.get("ok", "N/A")))
    m4.metric("JSON Parsed", str(payload is not None))

    if payload is not None and isinstance(payload, dict):
        seizure_detected = payload.get("seizure_detected")
        summary = payload.get("summary")
        total_windows = payload.get("total_windows")
        max_conf = payload.get("max_confidence")
        max_prob_raw = payload.get("max_probability_raw")
        threshold_raw = payload.get("threshold_raw")
        threshold_percent = payload.get("threshold_percent")
        top_windows = payload.get("top_windows", [])
        backend_instance_id = payload.get("backend_instance_id")
        torch_compile_enabled = payload.get("torch_compile_enabled")

        st.subheader("Backend Diagnostics")
        d1, d2 = st.columns(2)
        d1.write(f"backend_instance_id: {backend_instance_id}")
        d2.write(f"torch_compile_enabled: {torch_compile_enabled}")

        st.subheader("Model Summary")
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Seizure Detected", str(seizure_detected))
        c2.metric("Total Windows", str(total_windows))
        c3.metric("Max Confidence (%)", f"{max_conf:.2f}" if isinstance(max_conf, (int, float)) else "N/A")
        c4.metric("Seizure Events", str(payload.get("seizure_count", "N/A")))

        c5, c6 = st.columns(2)
        c5.metric("Max Probability (raw)", f"{max_prob_raw:.6f}" if isinstance(max_prob_raw, (int, float)) else "N/A")
        c6.metric(
            "Threshold (raw / %)",
            (
                f"{threshold_raw:.3f} / {threshold_percent:.1f}%"
                if isinstance(threshold_raw, (int, float)) and isinstance(threshold_percent, (int, float))
                else "N/A"
            ),
        )

        if summary:
            st.info(summary)

        events = payload.get("seizure_events", [])
        st.subheader("Seizure Events")
        if events:
            st.dataframe(events, use_container_width=True)
        else:
            st.write("No seizure events returned.")

        st.subheader("Top Scoring Windows (Diagnostics)")
        if top_windows:
            st.dataframe(top_windows, use_container_width=True)
        else:
            st.write("No top-window diagnostics returned.")

        heatmap_b64 = payload.get("heatmap")
        st.subheader("Heatmap")
        if heatmap_b64:
            try:
                image_bytes = base64.b64decode(heatmap_b64)
                st.image(image_bytes, caption="Model attention heatmap", use_container_width=True)
                add_log("INFO", "Heatmap decoded and displayed", {"bytes": len(image_bytes)})
            except Exception as exc:
                add_log(
                    "ERROR",
                    "Heatmap decode failed",
                    {"error": str(exc), "traceback": traceback.format_exc()},
                )
                st.error(f"Failed to decode heatmap: {exc}")
        else:
            st.write("No heatmap provided (likely no seizure detected).")

    if auto_show_raw:
        st.subheader("Raw JSON / Response")
        if payload is not None:
            st.json(payload)
        elif result.get("text"):
            st.code(result.get("text"), language="json")
        elif result.get("exception"):
            st.code(json.dumps(result.get("exception"), indent=2), language="json")

st.divider()
st.header("Debug Console")

if st.session_state.last_request_meta is not None:
    with st.expander("Last Request Metadata", expanded=False):
        st.json(st.session_state.last_request_meta)

with st.expander("Debug Logs", expanded=True):
    if not st.session_state.debug_logs:
        st.write("No logs yet.")
    else:
        for idx, entry in enumerate(st.session_state.debug_logs, start=1):
            st.markdown(
                f"{idx}. [{entry['time']}] {entry['level']}: {entry['message']}"
            )
            if entry.get("data") is not None:
                st.code(json.dumps(entry["data"], indent=2), language="json")

st.caption("Tip: Start your Flask API first (python app.py), then test here.")
