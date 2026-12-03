import os
import sys
import math
import json
from collections import deque
from ctypes import *
from pathlib import Path

os.environ["OPENCV_OPENCL_DEVICE"] = "disabled"
os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"

import cv2
import numpy as np
import torch
from ultralytics import YOLO

cv2.ocl.setUseOpenCL(False)

BASE_DIR = Path(__file__).resolve().parent
PARENT_DIR = BASE_DIR.parent
MVS_PYTHON_PATH = Path(r"C:\Program Files (x86)\MVS\Development\Samples\Python\MvImport")

for p in (BASE_DIR, PARENT_DIR, MVS_PYTHON_PATH):
    if p.exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

try:
    from MvImport.MvCameraControl_class import *
except ImportError:
    from MvCameraControl_class import *


def find_matrix(candidates: list[str]) -> Path:
    search_dirs = [
        BASE_DIR,
        BASE_DIR / "right camera measurement",
        PARENT_DIR,
    ]
    for name in candidates:
        for d in search_dirs:
            p = d / name
            if p.exists():
                return p
    return BASE_DIR / candidates[0]


# ==============================================================================
# 1. CONFIGURATION — PART 4611000994 (RIGHT SIDE + TOP ONLY)
# ==============================================================================
MODEL_PATH = next(
    (p for p in [
        BASE_DIR / "dimension_best.pt",
        BASE_DIR / "Dimension_best.pt",
        BASE_DIR / "best.pt",
        PARENT_DIR / "dimension_best.pt",
    ] if p.exists()),
    BASE_DIR / "dimension_best.pt",
)

# Spec sheet: 4611000994 (Pin Grooved)
NOMINALS = {
    "dim-0994-full": (60.65,  0.25),   # Total Length:    60.40 - 60.90 mm
    "dim-0994-1":    (16.30,  0.20),   # Length-1 Side 1: 16.10 - 16.50 mm
    "dim-0994-2":    (28.00,  0.20),   # Length-2:        27.80 - 28.20 mm
    "dim-0994-3":    (16.30,  0.20),   # Length-1 Side 2: 16.10 - 16.50 mm
    "outer_dia":     (11.979, 0.021),  # Outer Diameter:  11.958 - 12.000 mm (TOP)
}

CLASS_COLORS = {
    "dim-0994-full": (0, 255, 0),      # Green
    "dim-0994-1":    (255, 255, 0),    # Cyan
    "dim-0994-2":    (0, 180, 255),    # Orange
    "dim-0994-3":    (255, 0, 255),    # Magenta
}

RIGHT_CAMERA = {
    "serial":           "DA9884694",
    "exposure":         18000.0,
    "gain":             8.65,
    "rotate_180":       True,
    "calib_w":          1431,          # Change to 1291 if using newer 1291x1080 right_*.npy
    "calib_h":          1080,
    "mtx_file":         find_matrix(["right_camera_matrix.npy"]),
    "dist_file":        find_matrix(["right_dist_coeffs.npy"]),
    "homography_file":  find_matrix(["right_homography_matrix.npy"]),
    "scale_correction": 0.9540,
    "use_alpha0":       False,
    "offsets":          {"full": 0.15, "seg1": 0.35, "seg2": 1.75, "seg3": -0.45},
}

TOP_CAMERA = {
    "serial":       "DB0763438",
    "exposure":     5000.0,
    "gain":         0.0,
    "ppm":          19.3989,           # Locked from master pin (press 't' in TOP view to re-lock)
    "offset_mm":    0.0,
    "min_area_px":  5000,
}

CONF_THRESH = 0.50
IMGSZ = 1280
INFER_DEVICE = 0 if torch.cuda.is_available() else "cpu"
OPEN_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
TOP_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))


# ==============================================================================
# 2. TEMPORAL BOX SMOOTHER (KILLS 1-3 PX JITTER ON SEG2)
# ==============================================================================
class BoxSmoother:
    """Rolling median filter on (x, y, w, h) per class; auto-resets on pin swap."""

    def __init__(self, window: int = 5, jump_px: int = 25):
        self.window = window
        self.jump_px = jump_px
        self.buffers: dict[str, deque] = {}

    def update(self, key: str, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        buf = self.buffers.setdefault(key, deque(maxlen=self.window))
        if buf:
            last = buf[-1]
            if max(abs(box[i] - last[i]) for i in range(4)) > self.jump_px:
                buf.clear()
        buf.append(box)
        arr = np.median(np.array(buf, dtype=np.float32), axis=0)
        return tuple(int(round(v)) for v in arr)

    def prune_missing(self, present_keys: set[str]):
        for k in list(self.buffers.keys()):
            if k not in present_keys:
                self.buffers[k].clear()

    def clear(self):
        self.buffers.clear()


# ==============================================================================
# 3. CAMERA WRAPPERS (RIGHT CALIBRATED CAM + PURE OPENCV TOP CAM)
# ==============================================================================
class CalibratedCam:
    def __init__(self, name: str, cfg: dict):
        self.name = name
        self.cfg = cfg
        self.cam = None
        self.bgr_buf = None
        self.buf_size = 0
        self.frame_out = MV_FRAME_OUT()
        memset(byref(self.frame_out), 0, sizeof(self.frame_out))

        self.mtx = np.load(cfg["mtx_file"])
        self.dist = np.load(cfg["dist_file"])
        self.homography = np.load(cfg["homography_file"])
        self.alpha0_mtx, _ = cv2.getOptimalNewCameraMatrix(
            self.mtx, self.dist, (cfg["calib_w"], cfg["calib_h"]), 0, (cfg["calib_w"], cfg["calib_h"])
        )
        print(
            f"[{self.name}] Matrices loaded ({cfg['calib_w']}x{cfg['calib_h']}) -> "
            f"{cfg['mtx_file'].name}"
        )

    def open(self, dev_info) -> bool:
        self.cam = MvCamera()
        if self.cam.MV_CC_CreateHandle(dev_info) != 0:
            return False
        if self.cam.MV_CC_OpenDevice(MV_ACCESS_Exclusive, 0) != 0:
            return False

        self.cam.MV_CC_SetIntValue("OffsetX", 0)
        self.cam.MV_CC_SetIntValue("OffsetY", 0)
        self.cam.MV_CC_SetIntValue("Width", 2448)
        self.cam.MV_CC_SetIntValue("Height", 2048)

        self.cam.MV_CC_SetEnumValue("ExposureAuto", 0)
        self.cam.MV_CC_SetFloatValue("ExposureTime", float(self.cfg["exposure"]))
        self.cam.MV_CC_SetEnumValue("GainAuto", 0)
        self.cam.MV_CC_SetFloatValue("Gain", float(self.cfg["gain"]))
        self.cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)

        if self.cam.MV_CC_StartGrabbing() != 0:
            return False
        print(
            f"[{self.name}] Opened serial={self.cfg['serial']} | "
            f"exp={self.cfg['exposure']}us | gain={self.cfg['gain']:.2f}"
        )
        return True

    def flush(self):
        if self.cam is None:
            return
        for _ in range(10):
            if self.cam.MV_CC_GetImageBuffer(self.frame_out, 1) == 0:
                self.cam.MV_CC_FreeImageBuffer(self.frame_out)
            else:
                break

    def grab_undistorted(self):
        if self.cam is None:
            return None
        ret = self.cam.MV_CC_GetImageBuffer(self.frame_out, 500)
        if ret != 0:
            return None

        h = self.frame_out.stFrameInfo.nHeight
        w = self.frame_out.stFrameInfo.nWidth
        needed = w * h * 3

        if self.bgr_buf is None or self.buf_size != needed:
            self.bgr_buf = (c_ubyte * needed)()
            self.buf_size = needed

        conv = MV_CC_PIXEL_CONVERT_PARAM()
        memset(byref(conv), 0, sizeof(conv))
        conv.nWidth = w
        conv.nHeight = h
        conv.pSrcData = self.frame_out.pBufAddr
        conv.nSrcDataLen = self.frame_out.stFrameInfo.nFrameLen
        conv.enSrcPixelType = self.frame_out.stFrameInfo.enPixelType
        conv.enDstPixelType = PixelType_Gvsp_BGR8_Packed
        conv.pDstBuffer = self.bgr_buf
        conv.nDstBufferSize = needed

        ret_conv = self.cam.MV_CC_ConvertPixelType(conv)
        self.cam.MV_CC_FreeImageBuffer(self.frame_out)
        if ret_conv != 0:
            return None

        bgr = np.frombuffer(self.bgr_buf, dtype=np.uint8).reshape((h, w, 3))
        if self.cfg["rotate_180"]:
            bgr = cv2.rotate(bgr, cv2.ROTATE_180)

        cw, ch = self.cfg["calib_w"], self.cfg["calib_h"]
        resized = cv2.resize(bgr, (cw, ch), interpolation=cv2.INTER_AREA)

        target_mtx = self.alpha0_mtx if self.cfg["use_alpha0"] else self.mtx
        return cv2.undistort(resized, self.mtx, self.dist, None, target_mtx)

    def px_to_mm(self, xy):
        pt = np.array([[[float(xy[0]), float(xy[1])]]], dtype=np.float32)
        return cv2.perspectiveTransform(pt, self.homography)[0][0]

    def close(self):
        if self.cam is not None:
            self.cam.MV_CC_StopGrabbing()
            self.cam.MV_CC_CloseDevice()
            self.cam.MV_CC_DestroyHandle()
            self.cam = None


class TopCam:
    def __init__(self, cfg: dict):
        self.name = "TOP"
        self.cfg = cfg
        self.cam = None
        self.bgr_buf = None
        self.buf_size = 0
        self.frame_out = MV_FRAME_OUT()
        memset(byref(self.frame_out), 0, sizeof(self.frame_out))

    def open(self, dev_info) -> bool:
        self.cam = MvCamera()
        if self.cam.MV_CC_CreateHandle(dev_info) != 0:
            return False
        if self.cam.MV_CC_OpenDevice(MV_ACCESS_Exclusive, 0) != 0:
            return False

        self.cam.MV_CC_SetIntValue("OffsetX", 0)
        self.cam.MV_CC_SetIntValue("OffsetY", 0)
        self.cam.MV_CC_SetIntValue("Width", 2448)
        self.cam.MV_CC_SetIntValue("Height", 2048)

        self.cam.MV_CC_SetEnumValue("ExposureAuto", 0)
        self.cam.MV_CC_SetFloatValue("ExposureTime", float(self.cfg["exposure"]))
        self.cam.MV_CC_SetEnumValue("GainAuto", 0)
        self.cam.MV_CC_SetFloatValue("Gain", float(self.cfg["gain"]))
        self.cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)

        if self.cam.MV_CC_StartGrabbing() != 0:
            return False
        print(
            f"[TOP] Opened serial={self.cfg['serial']} | "
            f"exp={self.cfg['exposure']}us | gain={self.cfg['gain']:.2f} | ppm={self.cfg['ppm']:.4f}"
        )
        return True

    def flush(self):
        if self.cam is None:
            return
        for _ in range(10):
            if self.cam.MV_CC_GetImageBuffer(self.frame_out, 1) == 0:
                self.cam.MV_CC_FreeImageBuffer(self.frame_out)
            else:
                break

    def grab_frame(self):
        if self.cam is None:
            return None
        ret = self.cam.MV_CC_GetImageBuffer(self.frame_out, 500)
        if ret != 0:
            return None

        h = self.frame_out.stFrameInfo.nHeight
        w = self.frame_out.stFrameInfo.nWidth
        needed = w * h * 3

        if self.bgr_buf is None or self.buf_size != needed:
            self.bgr_buf = (c_ubyte * needed)()
            self.buf_size = needed

        conv = MV_CC_PIXEL_CONVERT_PARAM()
        memset(byref(conv), 0, sizeof(conv))
        conv.nWidth = w
        conv.nHeight = h
        conv.pSrcData = self.frame_out.pBufAddr
        conv.nSrcDataLen = self.frame_out.stFrameInfo.nFrameLen
        conv.enSrcPixelType = self.frame_out.stFrameInfo.enPixelType
        conv.enDstPixelType = PixelType_Gvsp_BGR8_Packed
        conv.pDstBuffer = self.bgr_buf
        conv.nDstBufferSize = needed

        ret_conv = self.cam.MV_CC_ConvertPixelType(conv)
        self.cam.MV_CC_FreeImageBuffer(self.frame_out)
        if ret_conv != 0:
            return None

        return np.frombuffer(self.bgr_buf, dtype=np.uint8).reshape((h, w, 3)).copy()

    def close(self):
        if self.cam is not None:
            self.cam.MV_CC_StopGrabbing()
            self.cam.MV_CC_CloseDevice()
            self.cam.MV_CC_DestroyHandle()
            self.cam = None


# ==============================================================================
# 4. MEASUREMENT LOGIC (RIGHT: STABILIZED YOLO BBOX | TOP: PURE OPENCV OD)
# ==============================================================================
OFFSET_KEY_MAP = {
    "dim-0994-full": "full",
    "dim-0994-1":    "seg1",
    "dim-0994-2":    "seg2",
    "dim-0994-3":    "seg3",
}


def measure_right_frame(
    cam_obj: CalibratedCam,
    frame_bgr: np.ndarray,
    model: YOLO,
    smoother: BoxSmoother,
    smooth_on: bool = True,
):
    view = frame_bgr.copy()
    ch, cw = view.shape[:2]
    scale = cam_obj.cfg["scale_correction"]
    offs = cam_obj.cfg["offsets"]

    results = model.predict(
        view,
        conf=CONF_THRESH,
        imgsz=IMGSZ,
        retina_masks=False,
        device=INFER_DEVICE,
        verbose=False,
    )

    cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 1)
    cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 1)

    metrics = {}
    best_raw = {}  # cname -> (conf, (x, y, w, h))

    if results and results[0].boxes is not None and len(results[0].boxes) > 0:
        res = results[0]
        boxes_xyxy = res.boxes.xyxy.cpu().numpy()
        confs = res.boxes.conf.cpu().numpy()
        classes = res.boxes.cls.cpu().numpy().astype(int)
        names = model.names

        for box_xyxy, conf, cid in zip(boxes_xyxy, confs, classes):
            cname = (names.get(cid, str(cid)) if isinstance(names, dict) else names[cid]).lower()
            if cname not in OFFSET_KEY_MAP:
                continue

            x1, y1, x2, y2 = [int(round(v)) for v in box_xyxy]
            x = max(0, min(cw - 1, x1))
            y = max(0, min(ch - 1, y1))
            w = max(0, min(cw - 1, x2) - x)
            h = max(0, min(ch - 1, y2) - y)
            if w <= 0 or h <= 0:
                continue

            prev = best_raw.get(cname)
            if prev is None or float(conf) > prev[0]:
                best_raw[cname] = (float(conf), (x, y, w, h))

    smoother.prune_missing(set(best_raw.keys()))

    best_by_cls = {}  # cname -> (height_mm, (x, y, w, h))
    for cname, (_, raw_box) in best_raw.items():
        box = smoother.update(cname, raw_box) if smooth_on else raw_box
        x, y, w, h = box

        tl_mm = cam_obj.px_to_mm([x, y])
        tr_mm = cam_obj.px_to_mm([x + w, y])
        bl_mm = cam_obj.px_to_mm([x, y + h])
        br_mm = cam_obj.px_to_mm([x + w, y + h])

        left_h = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1])
        right_h = math.hypot(br_mm[0] - tr_mm[0], br_mm[1] - tr_mm[1])
        off_key = OFFSET_KEY_MAP[cname]
        height_mm = round(((left_h + right_h) / 2.0) * scale + offs[off_key], 3)
        best_by_cls[cname] = (height_mm, box)

    # 1. Draw SEG1, SEG2, SEG3 with labels on the right side
    for cname in ("dim-0994-1", "dim-0994-2", "dim-0994-3"):
        if cname not in best_by_cls:
            continue
        height_mm, (x, y, w, h) = best_by_cls[cname]
        off_key = OFFSET_KEY_MAP[cname]
        color = CLASS_COLORS[cname]
        cv2.rectangle(view, (x, y), (x + w, y + h), color, 2)

        nom, tol = NOMINALS[cname]
        tag = "OK" if abs(height_mm - nom) <= tol else "NG"
        cv2.putText(
            view, f"{off_key.upper()}: {height_mm:.2f}mm [{tag}]",
            (x + w + 12, max(45, y + h // 2)),
            cv2.FONT_HERSHEY_SIMPLEX, 0.72, color, 2
        )
        metrics[f"{off_key}_mm"] = height_mm

    # 2. Compute & draw FULL (Total Length): SEG1 top -> SEG3 bottom span
    full_box = None
    full_src = ""
    if "dim-0994-1" in best_by_cls and "dim-0994-3" in best_by_cls:
        b1 = best_by_cls["dim-0994-1"][1]
        b3 = best_by_cls["dim-0994-3"][1]
        fx1 = min(b1[0], b3[0])
        fy1 = min(b1[1], b3[1])
        fx2 = max(b1[0] + b1[2], b3[0] + b3[2])
        fy2 = max(b1[1] + b1[3], b3[1] + b3[3])
        full_box = (fx1, fy1, fx2 - fx1, fy2 - fy1)
        full_src = "SPAN"
    elif "dim-0994-full" in best_by_cls:
        full_box = best_by_cls["dim-0994-full"][1]
        full_src = "BOX"

    if full_box is not None:
        fx, fy, fw, fh = full_box
        tl_mm = cam_obj.px_to_mm([fx, fy])
        tr_mm = cam_obj.px_to_mm([fx + fw, fy])
        bl_mm = cam_obj.px_to_mm([fx, fy + fh])
        br_mm = cam_obj.px_to_mm([fx + fw, fy + fh])
        left_h = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1])
        right_h = math.hypot(br_mm[0] - tr_mm[0], br_mm[1] - tr_mm[1])
        full_mm = round(((left_h + right_h) / 2.0) * scale + offs["full"], 3)

        nom, tol = NOMINALS["dim-0994-full"]
        tag = "OK" if abs(full_mm - nom) <= tol else "NG"
        cv2.rectangle(
            view,
            (max(0, fx - 6), max(0, fy - 2)),
            (min(cw - 1, fx + fw + 6), min(ch - 1, fy + fh + 2)),
            (0, 255, 0),
            2,
        )
        cv2.putText(
            view, f"FULL({full_src}): {full_mm:.2f}mm [{tag}]",
            (max(15, fx - 300), max(55, fy + 25)),
            cv2.FONT_HERSHEY_SIMPLEX, 0.72, (0, 255, 0), 2
        )
        metrics["full_mm"] = full_mm

    # 3. SEG1 vs SEG3 difference
    if "dim-0994-1" in best_by_cls and "dim-0994-3" in best_by_cls:
        h1 = best_by_cls["dim-0994-1"][0]
        h3 = best_by_cls["dim-0994-3"][0]
        diff_mm = round(abs(h1 - h3), 3)
        metrics["seg1_seg3_diff_mm"] = diff_mm
        cv2.rectangle(view, (0, ch - 46), (620, ch), (15, 15, 15), -1)
        cv2.putText(
            view, f"SEG1-SEG3 DIFF: {diff_mm:.2f}mm (S1:{h1:.2f} | S3:{h3:.2f})",
            (15, ch - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (0, 255, 255), 2
        )

    # Dark top banner so HUD is always readable
    cv2.rectangle(view, (0, 0), (cw, 46), (15, 15, 15), -1)
    sm_tag = "SMOOTH:ON" if smooth_on else "SMOOTH:OFF"
    hud = (
        f"RIGHT | s={scale:.4f} | exp={cam_obj.cfg['exposure']:.0f} g={cam_obj.cfg['gain']:.1f} | "
        f"full={offs['full']:+.2f} s1={offs['seg1']:+.2f} s2={offs['seg2']:+.2f} s3={offs['seg3']:+.2f} | "
        f"{sm_tag} | [w]=TOP"
    )
    cv2.putText(view, hud, (15, 31), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (0, 255, 255), 2)
    return view, metrics


def measure_top_frame(top_obj: TopCam, frame_bgr: np.ndarray):
    """Pure OpenCV Outer Diameter (Width) measurement on full 2448x2048 TOP frame."""
    view = frame_bgr.copy()
    ch, cw = view.shape[:2]
    ppm = top_obj.cfg["ppm"]
    offset_mm = top_obj.cfg["offset_mm"]
    nom_od, tol_od = NOMINALS["outer_dia"]

    cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 2)
    cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 2)

    metrics = {}
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)

    if int(gray.max()) >= 40:
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, TOP_CLOSE_KERNEL)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, OPEN_KERNEL)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if contours:
            c = max(contours, key=cv2.contourArea)
            area = cv2.contourArea(c)
            if area >= top_obj.cfg["min_area_px"] and len(c) >= 5:
                (cx, cy), (ma, MA), _ = cv2.fitEllipse(c)
                dia_px = (ma + MA) / 2.0
                od_mm = (dia_px / ppm) + offset_mm

                ok = abs(od_mm - nom_od) <= tol_od
                box_color = (0, 255, 0) if ok else (0, 80, 255)
                status = "OK" if ok else "NG"

                half = int(round(dia_px / 2.0))
                x1, y1 = int(round(cx)) - half, int(round(cy)) - half
                x2, y2 = int(round(cx)) + half, int(round(cy)) + half

                cv2.drawContours(view, [c], -1, (255, 180, 0), 3)
                cv2.rectangle(view, (x1, y1), (x2, y2), box_color, 4)
                cv2.circle(view, (int(round(cx)), int(round(cy))), 5, (0, 255, 255), -1)

                label = f"OD(W): {od_mm:.3f}mm [{status}]"
                px_label = f"{dia_px:.2f} px"
                cv2.putText(
                    view, label, (max(20, x1 - 40), max(110, y1 - 25)),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.5, box_color, 4
                )
                cv2.putText(
                    view, px_label, (max(20, x1), min(ch - 30, y2 + 55)),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 255), 3
                )

                metrics["outer_dia_mm"] = round(od_mm, 4)
                metrics["outer_dia_px"] = round(dia_px, 2)
                metrics["od_status"] = status

    cv2.rectangle(view, (0, 0), (cw, 95), (15, 15, 15), -1)
    hud = f"TOP VIEW (OpenCV) | ppm={ppm:.4f} | spec={nom_od:.3f}+/-{tol_od:.3f}mm | [t]=AutoCalib | [w]=RIGHT View"
    cv2.putText(view, hud, (25, 65), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 255), 3)
    return view, metrics


# ==============================================================================
# 5. MAIN LOOP (TOGGLE: RIGHT <-> TOP)
# ==============================================================================
def main():
    print(f"Loading YOLO model from: {MODEL_PATH} (device={INFER_DEVICE})")
    model = YOLO(str(MODEL_PATH))

    dev_list = MV_CC_DEVICE_INFO_LIST()
    MvCamera.MV_CC_EnumDevices(MV_GIGE_DEVICE | MV_USB_DEVICE, dev_list)
    if dev_list.nDeviceNum == 0:
        sys.exit("No Hikrobot cameras found.")

    found = {}
    for i in range(dev_list.nDeviceNum):
        info = cast(dev_list.pDeviceInfo[i], POINTER(MV_CC_DEVICE_INFO)).contents
        if info.nTLayerType == MV_GIGE_DEVICE:
            serial = "".join(chr(c) for c in info.SpecialInfo.stGigEInfo.chSerialNumber).rstrip("\x00")
            found[serial] = info
            print(f"  Detected GigE Camera #{i}: Serial = {serial}")

    right_cam = None
    if RIGHT_CAMERA["serial"] in found:
        rc = CalibratedCam("RIGHT", RIGHT_CAMERA)
        if rc.open(found[RIGHT_CAMERA["serial"]]):
            right_cam = rc
    else:
        print(f"  [WARN] RIGHT camera (Serial {RIGHT_CAMERA['serial']}) not connected.")

    top_cam = None
    if TOP_CAMERA["serial"] in found:
        tc = TopCam(TOP_CAMERA)
        if tc.open(found[TOP_CAMERA["serial"]]):
            top_cam = tc
    else:
        print(f"  [WARN] TOP camera (Serial {TOP_CAMERA['serial']}) not connected.")

    if right_cam is None and top_cam is None:
        sys.exit("Neither RIGHT nor TOP configured camera serials matched connected cameras.")

    print("\nControls (click the OpenCV video window first):")
    print("  w / Space : Toggle View -> RIGHT  <->  TOP")
    print("  t         : Auto-calibrate TOP ppm to exact 11.979 mm on master pin")
    print("  z / x     : Decrease / Increase scale_correction +/-0.0020 (RIGHT) OR ppm +/-0.05 (TOP)")
    print("  n / m     : Decrease / Increase FULL length offset by 0.05 mm (RIGHT)")
    print("  d / f     : Decrease / Increase SEG1 (dim-0994-1) offset by 0.05 mm (RIGHT)")
    print("  c / v     : Decrease / Increase SEG2 (dim-0994-2) offset by 0.05 mm (RIGHT)")
    print("  b / g     : Decrease / Increase SEG3 (dim-0994-3) offset by 0.05 mm (RIGHT)")
    print("  [ / ]     : Decrease / Increase RIGHT exposure by 1000 us")
    print("  - / =     : Decrease / Increase RIGHT gain by 0.5 dB")
    print("  r         : Toggle 5-frame median smoothing ON/OFF")
    print("  u         : Toggle RIGHT undistort mode (alpha=0 vs raw mtx)")
    print("  s         : Save current view snapshot + JSON summary")
    print("  q         : Quit & print final aligned config\n")

    win_name = "Part 4611000994 Measurement (RIGHT / TOP - Press [w] to toggle)"
    cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)

    view_mode = "RIGHT" if right_cam is not None else "TOP"
    smoother = BoxSmoother(window=5, jump_px=25)
    smooth_on = True
    snap_idx = 0
    latest_metrics = {}
    last_canvas = None

    def switch_view(target_mode: str):
        nonlocal view_mode
        if target_mode == "TOP" and top_cam is not None:
            view_mode = "TOP"
            top_cam.flush()
            print("View switched -> TOP")
        elif target_mode == "RIGHT" and right_cam is not None:
            view_mode = "RIGHT"
            smoother.clear()
            right_cam.flush()
            print("View switched -> RIGHT")

    try:
        while True:
            if view_mode == "RIGHT" and right_cam is not None:
                frame = right_cam.grab_undistorted()
                if frame is not None:
                    ann, m = measure_right_frame(right_cam, frame, model, smoother, smooth_on)
                    latest_metrics["RIGHT"] = m
                    h_disp = 780
                    w_disp = int(ann.shape[1] * (h_disp / ann.shape[0]))
                    last_canvas = cv2.resize(ann, (w_disp, h_disp))
                    cv2.imshow(win_name, last_canvas)

            elif view_mode == "TOP" and top_cam is not None:
                t_frame = top_cam.grab_frame()
                if t_frame is not None:
                    t_ann, t_m = measure_top_frame(top_cam, t_frame)
                    latest_metrics["TOP"] = t_m
                    h_disp = 780
                    w_disp = int(t_ann.shape[1] * (h_disp / t_ann.shape[0]))
                    last_canvas = cv2.resize(t_ann, (w_disp, h_disp))
                    cv2.imshow(win_name, last_canvas)

            key = cv2.waitKey(30) & 0xFF
            if key == ord("q"):
                break
            elif key in (ord("w"), ord(" ")):
                switch_view("TOP" if view_mode == "RIGHT" else "RIGHT")
            elif key == ord("t") and top_cam is not None:
                dia_px = latest_metrics.get("TOP", {}).get("outer_dia_px")
                if dia_px and dia_px > 0:
                    nom_od = NOMINALS["outer_dia"][0]
                    top_cam.cfg["ppm"] = round(dia_px / nom_od, 4)
                    print(f"[TOP] Auto-calibrated ppm = {top_cam.cfg['ppm']:.4f} (from {dia_px:.2f} px / {nom_od} mm)")
                else:
                    print("[TOP] Switch to TOP view [w] with master pin visible first.")
            elif key == ord("z"):
                if view_mode == "TOP" and top_cam is not None:
                    top_cam.cfg["ppm"] = round(top_cam.cfg["ppm"] - 0.05, 4)
                    print(f"[TOP] ppm = {top_cam.cfg['ppm']:.4f}")
                elif right_cam is not None:
                    right_cam.cfg["scale_correction"] = round(right_cam.cfg["scale_correction"] - 0.0020, 4)
                    print(f"[RIGHT] scale_correction = {right_cam.cfg['scale_correction']:.4f}")
            elif key == ord("x"):
                if view_mode == "TOP" and top_cam is not None:
                    top_cam.cfg["ppm"] = round(top_cam.cfg["ppm"] + 0.05, 4)
                    print(f"[TOP] ppm = {top_cam.cfg['ppm']:.4f}")
                elif right_cam is not None:
                    right_cam.cfg["scale_correction"] = round(right_cam.cfg["scale_correction"] + 0.0020, 4)
                    print(f"[RIGHT] scale_correction = {right_cam.cfg['scale_correction']:.4f}")
            elif key == ord("n") and right_cam is not None:
                right_cam.cfg["offsets"]["full"] = round(right_cam.cfg["offsets"]["full"] - 0.05, 2)
                print(f"[RIGHT] full offset = {right_cam.cfg['offsets']['full']:+.2f} mm")
            elif key == ord("m") and right_cam is not None:
                right_cam.cfg["offsets"]["full"] = round(right_cam.cfg["offsets"]["full"] + 0.05, 2)
                print(f"[RIGHT] full offset = {right_cam.cfg['offsets']['full']:+.2f} mm")
            elif key == ord("d") and right_cam is not None:
                right_cam.cfg["offsets"]["seg1"] = round(right_cam.cfg["offsets"]["seg1"] - 0.05, 2)
                print(f"[RIGHT] seg1 offset = {right_cam.cfg['offsets']['seg1']:+.2f} mm")
            elif key == ord("f") and right_cam is not None:
                right_cam.cfg["offsets"]["seg1"] = round(right_cam.cfg["offsets"]["seg1"] + 0.05, 2)
                print(f"[RIGHT] seg1 offset = {right_cam.cfg['offsets']['seg1']:+.2f} mm")
            elif key == ord("c") and right_cam is not None:
                right_cam.cfg["offsets"]["seg2"] = round(right_cam.cfg["offsets"]["seg2"] - 0.05, 2)
                print(f"[RIGHT] seg2 offset = {right_cam.cfg['offsets']['seg2']:+.2f} mm")
            elif key == ord("v") and right_cam is not None:
                right_cam.cfg["offsets"]["seg2"] = round(right_cam.cfg["offsets"]["seg2"] + 0.05, 2)
                print(f"[RIGHT] seg2 offset = {right_cam.cfg['offsets']['seg2']:+.2f} mm")
            elif key == ord("b") and right_cam is not None:
                right_cam.cfg["offsets"]["seg3"] = round(right_cam.cfg["offsets"]["seg3"] - 0.05, 2)
                print(f"[RIGHT] seg3 offset = {right_cam.cfg['offsets']['seg3']:+.2f} mm")
            elif key == ord("g") and right_cam is not None:
                right_cam.cfg["offsets"]["seg3"] = round(right_cam.cfg["offsets"]["seg3"] + 0.05, 2)
                print(f"[RIGHT] seg3 offset = {right_cam.cfg['offsets']['seg3']:+.2f} mm")
            elif key == ord("[") and right_cam is not None:
                new_exp = max(1000.0, right_cam.cfg["exposure"] - 1000.0)
                right_cam.cfg["exposure"] = new_exp
                right_cam.cam.MV_CC_SetFloatValue("ExposureTime", new_exp)
                print(f"[RIGHT] exposure = {new_exp:.0f} us")
            elif key == ord("]") and right_cam is not None:
                new_exp = min(50000.0, right_cam.cfg["exposure"] + 1000.0)
                right_cam.cfg["exposure"] = new_exp
                right_cam.cam.MV_CC_SetFloatValue("ExposureTime", new_exp)
                print(f"[RIGHT] exposure = {new_exp:.0f} us")
            elif key == ord("-") and right_cam is not None:
                new_gain = max(0.0, round(right_cam.cfg["gain"] - 0.5, 2))
                right_cam.cfg["gain"] = new_gain
                right_cam.cam.MV_CC_SetFloatValue("Gain", new_gain)
                print(f"[RIGHT] gain = {new_gain:.2f} dB")
            elif key == ord("=") and right_cam is not None:
                new_gain = min(20.0, round(right_cam.cfg["gain"] + 0.5, 2))
                right_cam.cfg["gain"] = new_gain
                right_cam.cam.MV_CC_SetFloatValue("Gain", new_gain)
                print(f"[RIGHT] gain = {new_gain:.2f} dB")
            elif key == ord("r"):
                smooth_on = not smooth_on
                smoother.clear()
                print(f"[RIGHT] 5-frame smoothing = {'ON' if smooth_on else 'OFF'}")
            elif key == ord("u") and right_cam is not None:
                cur = right_cam.cfg["use_alpha0"]
                right_cam.cfg["use_alpha0"] = not cur
                smoother.clear()
                print(f"[RIGHT] use_alpha0 = {not cur}")
            elif key == ord("s") and last_canvas is not None:
                snap_idx += 1
                out_img = BASE_DIR / f"align_0994_snap_{snap_idx}_{view_mode.lower()}.png"
                out_json = BASE_DIR / f"align_0994_snap_{snap_idx}.json"
                cv2.imwrite(str(out_img), last_canvas)
                summary = {}
                if right_cam is not None:
                    summary["RIGHT"] = {
                        "exposure": right_cam.cfg["exposure"],
                        "gain": right_cam.cfg["gain"],
                        "scale_correction": right_cam.cfg["scale_correction"],
                        "use_alpha0": right_cam.cfg["use_alpha0"],
                        "offsets": right_cam.cfg["offsets"],
                        "metrics": latest_metrics.get("RIGHT", {}),
                    }
                if top_cam is not None:
                    summary["TOP"] = {
                        "ppm": top_cam.cfg["ppm"],
                        "offset_mm": top_cam.cfg["offset_mm"],
                        "metrics": latest_metrics.get("TOP", {}),
                    }
                out_json.write_text(json.dumps(summary, indent=2))
                print(f"Saved {out_img.name} & {out_json.name}:\n{json.dumps(summary, indent=2)}")
    finally:
        print("\n=== FINAL ALIGNED SETTINGS — PART 4611000994 ===")
        if right_cam is not None:
            print(
                f"  RIGHT: exposure={right_cam.cfg['exposure']:.0f}, "
                f"gain={right_cam.cfg['gain']:.2f}, "
                f"scale_correction={right_cam.cfg['scale_correction']:.4f}, "
                f"use_alpha0={right_cam.cfg['use_alpha0']}, "
                f"offsets={right_cam.cfg['offsets']}"
            )
            right_cam.close()
        if top_cam is not None:
            print(f"  TOP: ppm={top_cam.cfg['ppm']:.4f}, offset_mm={top_cam.cfg['offset_mm']}")
            top_cam.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()