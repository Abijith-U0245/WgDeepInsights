"""
main.py — WGDeepInsight FastAPI backend (GigE direct connection)
Run with: uvicorn main:app --host 0.0.0.0 --port 8000 --reload

Endpoints
---------
GET  /health                      → camera + model status
GET  /stream/{part}/measure       → MJPEG live camera feed (measurement overlays)
GET  /stream/{part}/inspect       → MJPEG live camera feed (YOLO bounding boxes)
POST /trigger/{part}/measure      → one-shot dimensional measurement → JSON
POST /trigger/{part}/inspect      → one-shot surface defect detection → JSON
POST /run-test/{part}             → run both → final verdict + analytics JSON

Response additions (vs original):
  stage_timings  : { grab_ms, measure_ms, inspect_ms, total_ms }
  model_accuracy : { top_conf, side_conf, avg_conf }
  rejection_reason: set to "part_not_recognized" when YOLO finds no boxes
"""

import asyncio
import base64
import time
import contextlib
import re
import cv2
import numpy as np

from typing import Optional
from pydantic import BaseModel
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse, Response

from camera_manager import CameraManager
from part_runners import run_measurement, run_inspection
import db


class BatchInspectRequest(BaseModel):
    top_images: list[str] = []
    side_images: list[str] = []
    right_images: list[str] = []
    vis_top_images: list[str] = []
    vis_side_images: list[str] = []
    vis_right_images: list[str] = []


def _b64_to_frame(b64_str: Optional[str]) -> Optional[np.ndarray]:
    if not b64_str:
        return None
    try:
        if "," in b64_str:
            b64_str = b64_str.split(",", 1)[1]
        data = base64.b64decode(b64_str)
        arr = np.frombuffer(data, dtype=np.uint8)
        return cv2.imdecode(arr, cv2.IMREAD_COLOR)
    except Exception as e:
        print(f"[ERROR] Failed decoding b64 image: {e}")
        return None


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: open cameras. Shutdown: close cameras."""
    print("[API] Initialising GigE camera manager…")
    mgr = CameraManager.instance()
    print(f"[API] Cameras: {'ready' if mgr.ready else 'DEMO MODE'}")
    yield
    CameraManager.instance().shutdown()


app = FastAPI(title="WGDeepInsight Inspection API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

VALID_PARTS = {"capnut", "stud", "adapter", "adaptor", "pin", "pin1490", "pin0994"}


def _normalise(part: str) -> str:
    """
    Normalise any part string (e.g. 'Pin', 'Pin (100631510)', 'Pin (100631490)',
    'Pin (Grooved)', '4611000994', 'Capnut', 'Stud', 'Adapter', etc.) into one
    of the valid canonical keys: 'pin', 'pin1490', 'pin0994', 'capnut', 'stud', 'adapter'.
    """
    if not part:
        return "pin"
    raw = part.lower().strip().strip('"').strip("'")

    # Match Pin 0994 and Pin 1490 distinctly before generic Pin / Pin 1510
    if any(k in raw for k in ("0994", "4611000994", "grooved")):
        return "pin0994"
    if any(k in raw for k in ("1490", "100631490")):
        return "pin1490"
    if any(k in raw for k in ("pin", "1510", "100631510")):
        return "pin"
    if any(k in raw for k in ("capnut", "100336950")):
        return "capnut"
    if any(k in raw for k in ("stud", "100631500")):
        return "stud"
    if any(k in raw for k in ("adapt", "100631480")):
        return "adapter"

    # Clean non-alphanumeric
    cleaned = re.sub(r"[^a-z0-9]", "", raw)
    if any(k in cleaned for k in ("0994", "4611000994", "grooved")):
        return "pin0994"
    if any(k in cleaned for k in ("1490", "100631490")):
        return "pin1490"
    if any(k in cleaned for k in ("pin", "1510", "100631510")):
        return "pin"
    if "capnut" in cleaned:
        return "capnut"
    if "stud" in cleaned:
        return "stud"
    if "adapt" in cleaned:
        return "adapter"

    for vp in VALID_PARTS:
        if vp in cleaned:
            return "adapter" if vp == "adaptor" else vp

    raise HTTPException(status_code=404, detail=f"Unknown part: {part}")


# ── /health ────────────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    mgr = CameraManager.instance()
    return {"cameras": "ready" if mgr.ready else "demo", "status": "ok"}


# ── Live MJPEG SSE stream ──────────────────────────────────────────────────

def _annotate_live_measure(part: str, top: np.ndarray, side: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Lightweight overlay for the live preview (no heavy YOLO, just the camera feed)."""
    th_top = max(1, int(640 * top.shape[0] / top.shape[1]))
    th_side = max(1, int(640 * side.shape[0] / side.shape[1]))
    top_d  = cv2.resize(top,  (640, th_top), interpolation=cv2.INTER_AREA)
    side_d = cv2.resize(side, (640, th_side), interpolation=cv2.INTER_AREA)
    cv2.putText(top_d,  f"LIVE | {part.upper()} | TOP VIEW",  (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0,230,100), 2)
    cv2.putText(side_d, f"LIVE | {part.upper()} | SIDE VIEW", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0,200,255), 2)
    ts = time.strftime("%H:%M:%S")
    cv2.putText(top_d,  ts, (10, top_d.shape[0] - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180,180,180), 1)
    cv2.putText(side_d, ts, (10, side_d.shape[0] - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180,180,180), 1)
    return top_d, side_d


async def _mjpeg_generator(part: str, cam: str = "all", mode: str = "measurement"):
    """Yields multipart MJPEG frames. cam can be 'top', 'side', 'right', or 'all'.
    Ultra-low latency: reads pre-scaled 640x640 display cache directly with zero CPU resize.
    """
    mgr = CameraManager.instance()
    await asyncio.get_event_loop().run_in_executor(None, mgr.set_parameters, part, mode)

    while True:
        ts = time.strftime("%H:%M:%S")

        if cam == "top":
            frame = mgr.grab_top_display().copy()
            cv2.putText(frame, f"LIVE | {part.upper()} | TOP VIEW", (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 230, 100), 2)
            cv2.putText(frame, ts, (10, frame.shape[0] - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180, 180, 180), 1)

        elif cam == "side":
            frame = mgr.grab_side_display().copy()
            cv2.putText(frame, f"LIVE | {part.upper()} | SIDE VIEW", (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 200, 255), 2)
            cv2.putText(frame, ts, (10, frame.shape[0] - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180, 180, 180), 1)

        elif cam == "right":
            frame = mgr.grab_right_display().copy()
            cv2.putText(frame, f"LIVE | {part.upper()} | RIGHT SIDE VIEW", (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.75, (200, 100, 255), 2)
            cv2.putText(frame, ts, (10, frame.shape[0] - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180, 180, 180), 1)

        else:
            top = mgr.grab_top_display()
            side = mgr.grab_side_display()
            frame = np.hstack([top, side])

        # JPEG quality 50 significantly reduces streaming bandwidth for ultra-low latency
        # without sacrificing camera field-of-view (100% full uncropped sensor frame preserved)
        _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 50])
        yield (
            b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
            + buf.tobytes()
            + b"\r\n"
        )
        await asyncio.sleep(0.04)  # ~25 fps smooth real-time stream


@app.get("/stream/{part}/measure")
async def stream_measure(part: str, cam: str = "all"):
    key = _normalise(part)
    return StreamingResponse(
        _mjpeg_generator(key, cam=cam, mode="measurement"),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/stream/{part}/inspect")
async def stream_inspect(part: str, cam: str = "all"):
    key = _normalise(part)
    return StreamingResponse(
        _mjpeg_generator(key, cam=cam, mode="inspect"),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/stream/{part}/top")
async def stream_top(part: str):
    key = _normalise(part)
    return StreamingResponse(
        _mjpeg_generator(key, cam="top", mode="measurement"),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/stream/{part}/side")
async def stream_side(part: str):
    key = _normalise(part)
    return StreamingResponse(
        _mjpeg_generator(key, cam="side", mode="measurement"),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/stream/{part}/right")
async def stream_right(part: str):
    """MJPEG live stream for CAM 3 / Right Side camera.

    Uses the dedicated right camera when a 3rd GigE camera is connected
    (set GIGE_RIGHT_SERIAL env var).  Falls back to a branded placeholder
    frame so the endpoint always returns 200 — never 404.
    """
    key = _normalise(part)
    return StreamingResponse(
        _mjpeg_generator(key, cam="right", mode="measurement"),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


# ── Trigger endpoints ──────────────────────────────────────────────────────

@app.post("/trigger/{part}/measure")
async def trigger_measure(part: str):
    """Capture one frame pair, run dimensional measurement, return JSON results."""
    key = _normalise(part)
    mgr = CameraManager.instance()
    started = time.time()
    await asyncio.get_event_loop().run_in_executor(None, mgr.set_parameters, key, "measurement")

    t0 = time.time()
    top, side = await asyncio.get_event_loop().run_in_executor(None, mgr.grab_pair)
    grab_ms = int((time.time() - t0) * 1000)

    result = await asyncio.get_event_loop().run_in_executor(
        None, run_measurement, key, top, side
    )
    measure_ms = int((time.time() - t0) * 1000) - grab_ms
    result["duration_ms"] = int((time.time() - started) * 1000)
    result["stage_timings"] = {"grab_ms": grab_ms, "measure_ms": measure_ms}
    return JSONResponse(content=result)


@app.post("/trigger/{part}/inspect")
async def trigger_inspect(part: str):
    """Capture one frame pair, run YOLO defect detection, return JSON results."""
    key = _normalise(part)
    mgr = CameraManager.instance()
    started = time.time()
    await asyncio.get_event_loop().run_in_executor(None, mgr.set_parameters, key, "inspect")

    t0 = time.time()
    top, side = await asyncio.get_event_loop().run_in_executor(None, mgr.grab_pair)
    grab_ms = int((time.time() - t0) * 1000)

    result = await asyncio.get_event_loop().run_in_executor(
        None, run_inspection, key, top, side
    )
    inspect_ms = int((time.time() - t0) * 1000) - grab_ms
    result["duration_ms"] = int((time.time() - started) * 1000)
    result["stage_timings"] = {"grab_ms": grab_ms, "inspect_ms": inspect_ms}
    return JSONResponse(content=result)


@app.post("/run-test/{part}")
async def run_test(part: str):
    """
    Capture one frame pair, run BOTH measurement and defect inspection,
    combine and return a final verdict with full stage timings and model accuracy.

    Response shape:
    {
      "verdict":          "ok" | "reject",
      "rejection_reason": null | "part_not_recognized" | "measurement_fail" | "defect_detected",
      "measure_status":   "PASS" | "FAIL",
      "inspect_status":   "pass" | "reject",
      "measurements":     [...],
      "defects":          [...],
      "model_accuracy":   { "top_conf": float, "side_conf": float, "avg_conf": float },
      "stage_timings":    { "grab_ms": int, "measure_ms": int, "inspect_ms": int, "total_ms": int },
      "top_measure_b64":  "<jpeg>",
      "side_measure_b64": "<jpeg>",
      "top_inspect_b64":  "<jpeg>",
      "side_inspect_b64": "<jpeg>",
      "duration_ms":      int,
    }
    """
    key = _normalise(part)
    mgr = CameraManager.instance()
    total_start = time.time()

    # ── 1. Grab frame pair ────────────────────────────────────────────────
    await asyncio.get_event_loop().run_in_executor(None, mgr.set_parameters, key)
    t_grab = time.time()
    top, side = await asyncio.get_event_loop().run_in_executor(None, mgr.grab_pair)
    grab_ms = int((time.time() - t_grab) * 1000)

    loop = asyncio.get_event_loop()

    # ── 2. Run measurement and inspection in parallel ──────────────────────
    t_analysis = time.time()
    measure_res, inspect_res = await asyncio.gather(
        loop.run_in_executor(None, run_measurement, key, top, side),
        loop.run_in_executor(None, run_inspection,  key, top, side),
    )
    analysis_ms = int((time.time() - t_analysis) * 1000)
    measure_ms  = analysis_ms // 2   # approximate split
    inspect_ms  = analysis_ms - measure_ms

    total_ms = int((time.time() - total_start) * 1000)

    # ── 3. Model accuracy from inspect result ─────────────────────────────
    model_accuracy = inspect_res.pop("model_accuracy", {
        "top_conf":  0.0,
        "side_conf": 0.0,
        "avg_conf":  0.0,
    })

    # ── 4. Verdict logic ──────────────────────────────────────────────────
    measure_pass  = measure_res["status"] == "PASS"
    inspect_pass  = inspect_res["status"] == "pass"
    part_seen     = inspect_res.get("part_detected", True)   # set by run_inspection

    rejection_reason = None
    if not part_seen:
        verdict = "reject"
        rejection_reason = "part_not_recognized"
    elif not measure_pass and not inspect_pass:
        verdict = "reject"
        rejection_reason = "measurement_fail_and_defect_detected"
    elif not measure_pass:
        verdict = "reject"
        rejection_reason = "measurement_fail"
    elif not inspect_pass:
        verdict = "reject"
        rejection_reason = "defect_detected"
    else:
        verdict = "ok"

    return JSONResponse(content={
        "verdict":           verdict,
        "rejection_reason":  rejection_reason,
        "measure_status":    measure_res["status"],
        "inspect_status":    inspect_res["status"],
        "measurements":      measure_res["measurements"],
        "defects":           inspect_res["defects"],
        "model_accuracy":    model_accuracy,
        "stage_timings": {
            "grab_ms":    grab_ms,
            "measure_ms": measure_ms,
            "inspect_ms": inspect_ms,
            "total_ms":   total_ms,
        },
        "top_measure_b64":  measure_res["top_annotated_b64"],
        "side_measure_b64": measure_res["side_annotated_b64"],
        "top_inspect_b64":  inspect_res["top_annotated_b64"],
        "side_inspect_b64": inspect_res["side_annotated_b64"],
        "duration_ms":      total_ms,
    })


# ── Snapshot One-Shot Capture ──────────────────────────────────────────────────

@app.get("/capture/{part}/top")
async def capture_top_snapshot(part: str):
    """Capture one high-resolution JPEG snapshot frame from Top camera."""
    key = _normalise(part)
    mgr = CameraManager.instance()
    await asyncio.get_event_loop().run_in_executor(None, mgr.set_parameters, key)
    top, _ = await asyncio.get_event_loop().run_in_executor(None, mgr.grab_pair)
    _, buf = cv2.imencode(".jpg", top, [cv2.IMWRITE_JPEG_QUALITY, 98])
    return Response(content=buf.tobytes(), media_type="image/jpeg")


@app.get("/capture/{part}/side")
async def capture_side_snapshot(part: str):
    """Capture one high-resolution JPEG snapshot frame from Side camera."""
    key = _normalise(part)
    mgr = CameraManager.instance()
    await asyncio.get_event_loop().run_in_executor(None, mgr.set_parameters, key)
    _, side = await asyncio.get_event_loop().run_in_executor(None, mgr.grab_pair)
    _, buf = cv2.imencode(".jpg", side, [cv2.IMWRITE_JPEG_QUALITY, 98])
    return Response(content=buf.tobytes(), media_type="image/jpeg")


@app.get("/capture/{part}/right")
async def capture_right_snapshot(part: str):
    """Capture one high-resolution JPEG snapshot frame from Right Side (CAM 3) camera."""
    key = _normalise(part)
    mgr = CameraManager.instance()
    await asyncio.get_event_loop().run_in_executor(None, mgr.set_parameters, key)
    right = await asyncio.get_event_loop().run_in_executor(None, mgr.grab_right)
    _, buf = cv2.imencode(".jpg", right, [cv2.IMWRITE_JPEG_QUALITY, 98])
    return Response(content=buf.tobytes(), media_type="image/jpeg")


@app.get("/capture-dual/{part}")
async def capture_dual_snapshots(part: str):
    """
    Dual-exposure capture for all 3 cameras:
      - dim frames (top, side, right) at measurement exposure/gain
      - vis frames (vis_top, vis_side, vis_right) at visual defect exposure/gain
    """
    key = _normalise(part)
    mgr = CameraManager.instance()
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, mgr.set_parameters, key)
    dual = await loop.run_in_executor(None, mgr.grab_dual_triplet)

    def _to_data_url(frame: np.ndarray) -> str:
        _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 98])
        return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")

    dim_top, dim_side, dim_right = dual["dim"]
    vis_top, vis_side, vis_right = dual["vis"]
    return JSONResponse(content={
        "top":       _to_data_url(dim_top),
        "side":      _to_data_url(dim_side),
        "right":     _to_data_url(dim_right),
        "vis_top":   _to_data_url(vis_top),
        "vis_side":  _to_data_url(vis_side),
        "vis_right": _to_data_url(vis_right),
    })


# ── Multi-Pair Background Trigger & Batch Inspection ─────────────────────────

PRE_FETCHED_PAIRS: dict[tuple[str, int], dict] = {}


@app.post("/process-pair/{part}")
async def process_pair(part: str, pair_index: int = 1):
    """
    Triggered asynchronously when the user clicks 'Capture Image'.
    Pre-runs AI models in background to avoid any delay when user clicks 'Inspect':
    - Pair 1: Runs BOTH Dimensional Measurement and Surface Defect detection.
    - Pairs 2..5: Runs Surface Defect detection ONLY.
    """
    key = _normalise(part)
    mgr = CameraManager.instance()
    await asyncio.get_event_loop().run_in_executor(None, mgr.set_parameters, key)

    top, side = await asyncio.get_event_loop().run_in_executor(None, mgr.grab_pair)
    loop = asyncio.get_event_loop()

    pair_num = max(1, min(pair_index, 5))

    measure_res, inspect_res = await asyncio.gather(
        loop.run_in_executor(None, run_measurement, key, top, side),
        loop.run_in_executor(None, run_inspection,  key, top, side),
    )

    res_data = {
        "pair_index": pair_num,
        "measure_res": measure_res,
        "inspect_res": inspect_res,
    }
    PRE_FETCHED_PAIRS[(key, pair_num)] = res_data
    return JSONResponse(content={"status": "ok", "pair_index": pair_num})


@app.post("/run-test-batch/{part}")
async def run_test_batch(part: str, request: Optional[BatchInspectRequest] = None, count: int = 1):
    """
    Run multi-pair batch inspection for captured image pairs.
    If request payload contains top_images or side_images, evaluates those exact captured snapshot frames.
    Otherwise, grabs live/cached frames for up to N pairs.
    """
    key = _normalise(part)
    mgr = CameraManager.instance()
    total_start = time.time()
    await asyncio.get_event_loop().run_in_executor(None, mgr.set_parameters, key)

    top_imgs       = request.top_images       if request and request.top_images       else []
    side_imgs      = request.side_images      if request and request.side_images      else []
    right_imgs     = request.right_images     if request and request.right_images     else []
    vis_top_imgs   = request.vis_top_images   if request and request.vis_top_images   else []
    vis_side_imgs  = request.vis_side_images  if request and request.vis_side_images  else []
    vis_right_imgs = request.vis_right_images if request and request.vis_right_images else []

    if top_imgs or side_imgs or right_imgs:
        num_pairs = max(len(top_imgs), len(side_imgs), len(right_imgs))
        has_custom_snapshots = True
    else:
        num_pairs = max(1, min(count, 5))
        has_custom_snapshots = False

    annotated_frames = []
    all_measurements = []
    all_defects = []
    has_rejection = False

    loop = asyncio.get_event_loop()

    for pair_idx in range(num_pairs):
        pair_num = pair_idx + 1

        if has_custom_snapshots:
            top_b64   = top_imgs[pair_idx]   if pair_idx < len(top_imgs)   else None
            side_b64  = side_imgs[pair_idx]  if pair_idx < len(side_imgs)  else None
            right_b64 = right_imgs[pair_idx] if pair_idx < len(right_imgs) else None
            top   = _b64_to_frame(top_b64)
            side  = _b64_to_frame(side_b64)
            right = _b64_to_frame(right_b64)

            vis_top   = _b64_to_frame(vis_top_imgs[pair_idx])   if pair_idx < len(vis_top_imgs)   else top
            vis_side  = _b64_to_frame(vis_side_imgs[pair_idx])  if pair_idx < len(vis_side_imgs)  else side
            vis_right = _b64_to_frame(vis_right_imgs[pair_idx]) if pair_idx < len(vis_right_imgs) else right

            # Measurement runs on dim frames; visual defect inspection runs on vis frames.
            measure_task = loop.run_in_executor(None, run_measurement, key, top, side, right)
            inspect_task = loop.run_in_executor(None, run_inspection,  key, vis_top, vis_side, vis_right)

            measure_res, inspect_res = await asyncio.gather(measure_task, inspect_task)
            right_inspect_res = None   # Right is already embedded in inspect_res for pin
        else:
            cached_res = PRE_FETCHED_PAIRS.get((key, pair_num))
            if cached_res:
                measure_res = cached_res["measure_res"]
                inspect_res = cached_res["inspect_res"]
            elif key in ("pin", "pin1490", "pin0994"):
                dual = await loop.run_in_executor(None, mgr.grab_dual_triplet)
                dim_top, dim_side, dim_right = dual["dim"]
                vis_top, vis_side, vis_right = dual["vis"]
                measure_res, inspect_res = await asyncio.gather(
                    loop.run_in_executor(None, run_measurement, key, dim_top, dim_side, dim_right),
                    loop.run_in_executor(None, run_inspection,  key, vis_top, vis_side, vis_right),
                )
            else:
                top, side, right = await loop.run_in_executor(None, mgr.grab_triplet)
                measure_res, inspect_res = await asyncio.gather(
                    loop.run_in_executor(None, run_measurement, key, top, side, right),
                    loop.run_in_executor(None, run_inspection,  key, top, side, right),
                )
            right_inspect_res = None

        # Tag measurements with pair_index.
        # For Pin 1510: keep TOP Body Width only on Pass #1 (single overall OD check),
        # and keep Right-camera measurements on both Pass #1 and Pass #2.
        pair_measures = []
        for m in measure_res.get("measurements", []):
            if key in ("pin", "pin1490", "pin0994") and pair_num > 1 and m.get("source") == "TOP":
                continue
            m_copy = dict(m)
            m_copy["pair_index"] = pair_num
            pair_measures.append(m_copy)
            all_measurements.append(m_copy)

        measure_pass = all(m.get("pass", False) for m in pair_measures) if pair_measures else (measure_res["status"] == "PASS")
        inspect_pass = inspect_res["status"] == "pass"
        # Also factor right-side inspection into overall pass/fail
        right_pass = (right_inspect_res is None) or (right_inspect_res["status"] == "pass")
        pair_pass = measure_pass and inspect_pass and right_pass
        if not pair_pass:
            has_rejection = True

        # Tag defects with pair_index (left side + right side)
        pair_defects = []
        for d in inspect_res.get("defects", []):
            d_copy = dict(d)
            d_copy["pair_index"] = pair_num
            pair_defects.append(d_copy)
            all_defects.append(d_copy)
        # Note: for Pin 1510, right side defects are already embedded in inspect_res.defects
        # (pin1510_run_inspection handles all 3 cameras); right_inspect_res is None for pin.
        if right_inspect_res:
            for d in right_inspect_res.get("defects", []):
                d_copy = dict(d)
                d_copy["pair_index"] = pair_num
                d_copy["cam"] = "RIGHT SIDE VIEW"
                pair_defects.append(d_copy)
                all_defects.append(d_copy)

        # Right-side annotated frames
        # For Pin 1510: pin1510_run_measurement returns right_annotated_b64 directly;
        # pin1510_run_inspection returns right_annotated_b64 directly.
        right_measure_b64 = measure_res.get("right_annotated_b64") or measure_res.get("side_annotated_b64", "")
        right_inspect_b64 = (
            inspect_res.get("right_annotated_b64") or
            (right_inspect_res.get("side_annotated_b64", "") if right_inspect_res else "")
        )

        annotated_frames.append({
            "pair_index": pair_num,
            "top_measure_b64":   measure_res.get("top_annotated_b64", ""),
            "side_measure_b64":  measure_res.get("side_annotated_b64", ""),
            "right_measure_b64": right_measure_b64,
            "top_inspect_b64":   inspect_res.get("top_annotated_b64", ""),
            "side_inspect_b64":  inspect_res.get("side_annotated_b64", ""),
            "right_inspect_b64": right_inspect_b64,
            "measurements": pair_measures,
            "defects": pair_defects,
            "measure_status": measure_res["status"],
            "inspect_status": inspect_res["status"],
            "pass": pair_pass,
        })

    # Clear pre-fetched cache after batch run completes
    PRE_FETCHED_PAIRS.clear()

    overall_verdict = "reject" if has_rejection else "ok"
    total_ms = int((time.time() - total_start) * 1000)

    # Save batch inspection result to local PostgreSQL
    try:
        db_images = []
        for frame_item in annotated_frames:
            p_idx = frame_item.get("pair_index", 1)
            for key_name, label in (
                ("top_measure_b64", f"Pass {p_idx} Top (Measurement)"),
                ("side_measure_b64", f"Pass {p_idx} Left Side (Measurement)"),
                ("right_measure_b64", f"Pass {p_idx} Right Side (Measurement)"),
                ("top_inspect_b64", f"Pass {p_idx} Top (Defect)"),
                ("side_inspect_b64", f"Pass {p_idx} Left Side (Defect)"),
                ("right_inspect_b64", f"Pass {p_idx} Right Side (Defect)"),
            ):
                b64 = frame_item.get(key_name)
                if b64:
                    url = b64 if b64.startswith("data:") else f"data:image/jpeg;base64,{b64}"
                    db_images.append({"image_type": label, "image_url": url})

        db.save_inspection(
            part_name=part,
            status="PASS" if overall_verdict == "ok" else "FAIL",
            duration=round(total_ms / 1000.0, 2),
            measurements=all_measurements,
            defects=all_defects,
            images=db_images,
        )
    except Exception as e:
        print(f"[DB] Error saving batch inspection to local postgres: {e}")

    return JSONResponse(content={
        "verdict": overall_verdict,
        "total_pairs": num_pairs,
        "annotated_frames": annotated_frames,
        "measurements": all_measurements,
        "defects": all_defects,
        "duration_ms": total_ms,
    })


# ── Local PostgreSQL Database REST Endpoints ─────────────────────────

@app.get("/api/parts")
async def get_db_parts():
    try:
        return db.get_parts()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/specifications")
async def get_db_specifications(part_id: Optional[str] = None):
    try:
        return db.get_specifications(part_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/models")
async def get_db_models(part_id: Optional[str] = None):
    try:
        return db.get_models(part_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/inspections")
async def get_db_inspections(limit: int = 500):
    try:
        return db.get_inspections(limit)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/inspections/{inspection_id}")
async def get_db_inspection_detail(inspection_id: str):
    try:
        return db.get_inspection_detail(inspection_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/profiles")
async def get_db_profiles():
    try:
        return db.get_profiles()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/user_roles")
async def get_db_user_roles():
    try:
        return db.get_user_roles()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

from fastapi import FastAPI, HTTPException, Body

@app.post("/api/{table_name}")
async def post_db_insert(table_name: str, payload: dict | list = Body(...)):
    try:
        res = db.insert_row(table_name, payload)
        return res
    except Exception as e:
        print(f"[DB POST Error] {table_name}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/inspections/{inspection_id}")
async def delete_inspection_endpoint(inspection_id: str):
    try:
        result = db.delete_inspection(inspection_id)
        if not result["deleted"]:
            raise HTTPException(status_code=404, detail="Inspection not found")
        return result
    except HTTPException:
        raise
    except Exception as e:
        print(f"[DB DELETE Error] inspections/{inspection_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

