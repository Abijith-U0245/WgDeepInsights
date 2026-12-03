import os
import sys
import gc
import time
import math
import json
import ctypes
from pathlib import Path

os.environ["OPENCV_OPENCL_DEVICE"] = "disabled"
os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"

import cv2
import numpy as np
from ultralytics import YOLO

cv2.ocl.setUseOpenCL(False)

# Ensure Hikrobot MVS Python SDK (MvImport) is on sys.path
BASE_DIR = Path(__file__).resolve().parent
PARENT_DIR = BASE_DIR.parent
MVS_PYTHON_PATH = r"C:\Program Files (x86)\MVS\Development\Samples\Python\MvImport"
MVS_SAMPLES_PYTHON = r"C:\Program Files (x86)\MVS\Development\Samples\Python"

for p in (str(BASE_DIR), str(PARENT_DIR), MVS_PYTHON_PATH, MVS_SAMPLES_PYTHON):
    if os.path.exists(p) and p not in sys.path:
        sys.path.insert(0, p)

try:
    from MvCameraControl_class import *
except ModuleNotFoundError:
    from MvImport.MvCameraControl_class import *


# ==============================================================================
# 1. FINAL LOCKED CONFIGURATION — PIN 1490 (MATCHED EXPOSURE: VISUAL + MEASUREMENT)
# ==============================================================================
VISUAL_WEIGHTS = next(
    (p for p in [BASE_DIR / "best.pt", PARENT_DIR / "best.pt"] if p.exists()),
    BASE_DIR / "best.pt",
)
DIM_WEIGHTS = next(
    (p for p in [
        BASE_DIR / "Dimension_dimension_best.pt",
        BASE_DIR / "dimension_best.pt",
        BASE_DIR / "Dimension_best.pt",
        PARENT_DIR / "Dimension_dimension_best.pt",
        PARENT_DIR / "dimension_best.pt",
        PARENT_DIR / "Dimension_best.pt",
    ] if p.exists()),
    BASE_DIR / "dimension_best.pt",
)

# Spec sheet: 100631490 (M631490) Pin
NOMINALS = {
    "body_len":  (60.65,  0.25),    # 60.40 - 60.90 mm (L)
    "body_wid":  (11.979, 0.021),   # 11.958 - 12.000 mm (ØA - TOP camera)
    "hole_dia":  (3.2,    0.1),     # 3.10 - 3.30 mm (ØD - 2 holes through)
    "hole_dist": (54.2,   0.2),     # 54.00 - 54.40 mm (C - center-to-center)
}

SLOT_PROFILES = [
    {
        "name": "TOP",
        "mode": "TOP_OPENCV_AND_VIS",
        "serial": "DB0763438",
        "vis_exposure": 5245.0,
        "vis_gain": 3.44,
        "exposure": 5245.0,
        "gain": 3.44,
        "rotate_180": False,
        "ppm": 19.3989,          # Locked from master pin (232.38 px / 11.979 mm)
        "offset_mm": 0.0,
        "min_area_px": 5000,
    },
    {
        "name": "LEFT",
        "mode": "SIDE_BOTH_MODELS",
        "serial": "DB0763412",
        "vis_exposure": 20000.0,
        "vis_gain": 9.5,
        "exposure": 20000.0,
        "gain": 9.5,
        "rotate_180": True,
        "calib_w": 1291,
        "calib_h": 1080,
        "mtx_file": BASE_DIR / "left_camera_matrix.npy",
        "dist_file": BASE_DIR / "left_dist_coeffs.npy",
        "homography_file": BASE_DIR / "left_homography_matrix.npy",
        "scale_correction": 1.0350,
        "use_new_cam_mtx": True,
        "offsets": {"length": 0.10, "width": 0.0, "dist": -0.40, "hole_dia": -0.30},
    },
    {
        "name": "RIGHT",
        "mode": "SIDE_BOTH_MODELS",
        "serial": "DA9884694",
        "vis_exposure": 20000.0,
        "vis_gain": 9.5,
        "exposure": 20000.0,
        "gain": 9.5,
        "rotate_180": True,
        "calib_w": 1291,
        "calib_h": 1080,
        "mtx_file": BASE_DIR / "right_camera_matrix.npy",
        "dist_file": BASE_DIR / "right_dist_coeffs.npy",
        "homography_file": BASE_DIR / "right_homography_matrix.npy",
        "scale_correction": 0.9970,
        "use_new_cam_mtx": True,
        "offsets": {"length": 0.30, "width": 0.0, "dist": -0.27, "hole_dia": -0.20},
    },
]

CONF_THRESH = 0.50
VIS_IOU_THRESH = 0.45
DIM_IOU_THRESH = 0.70  # Matches standalone dimension_best.pt default
IMGSZ = 1280
EXPOSURE_SETTLE_S = 0.015  # Brief settle if ExposureTime/Gain changes before TriggerSoftware
OPEN_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
TOP_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))


# ==============================================================================
# 2. HELPER FUNCTIONS
# ==============================================================================
def decode_c_str(byte_array):
    return "".join(chr(b) for b in byte_array if b != 0).strip()


def format_ipv4(ip_int):
    return (
        f"{(ip_int >> 24) & 0xFF}."
        f"{(ip_int >> 16) & 0xFF}."
        f"{(ip_int >> 8) & 0xFF}."
        f"{ip_int & 0xFF}"
    )


def draw_text_with_bg_opacity(img, text, org=(10, 22), font_scale=0.52,
                              text_color=(0, 255, 140), bg_color=(15, 15, 15),
                              bg_opacity=0.80, pad_x=8, pad_y=6, thickness=2):
    """
    Draws text over a semi-transparent background box where bg_opacity=0.80 means
    80% solid dark background and 20% underlying frame visibility.
    """
    font = cv2.FONT_HERSHEY_SIMPLEX
    (tw, th), baseline = cv2.getTextSize(text, font, font_scale, thickness)

    x, y = int(org[0]), int(org[1])
    x1 = max(0, x - pad_x)
    y1 = max(0, y - th - pad_y)
    x2 = min(img.shape[1], x + tw + pad_x)
    y2 = min(img.shape[0], y + baseline + pad_y)

    if x2 > x1 and y2 > y1:
        roi = img[y1:y2, x1:x2]
        overlay = np.full_like(roi, bg_color, dtype=np.uint8)
        blended = cv2.addWeighted(overlay, bg_opacity, roi, 1.0 - bg_opacity, 0.0)
        img[y1:y2, x1:x2] = blended

    cv2.putText(img, text, (x, y), font, font_scale, text_color, thickness, cv2.LINE_AA)
    return img


# ==============================================================================
# 3. UNIFIED DUAL-CAPTURE INSPECTION & MEASUREMENT ENGINE (PIN 1490)
# ==============================================================================
class Pin1490InspectionEngine:
    """
    - Visual frame (`vis_frame`, captured at `vis_exposure`/`vis_gain`): runs `best.pt`.
    - Measurement frame (`dim_frame`, captured at `exposure`/`gain`):
      - TOP camera: runs exact OpenCV outer-diameter (OD) measurement.
      - LEFT & RIGHT cameras: runs `dimension_best.pt` dimensional segmentation.
    """
    def __init__(self, visual_weights_path, dim_weights_path,
                 conf_thresh=0.50, vis_iou_thresh=0.45, dim_iou_thresh=0.70,
                 imgsz=1280, device=0):
        if not os.path.exists(visual_weights_path):
            raise FileNotFoundError(f"Visual YOLO weights not found: {visual_weights_path}")
        if not os.path.exists(dim_weights_path):
            raise FileNotFoundError(f"Dimension YOLO weights not found: {dim_weights_path}")

        self.visual_model = YOLO(str(visual_weights_path))
        self.visual_names = self.visual_model.names

        self.dim_model = YOLO(str(dim_weights_path))
        self.dim_names = self.dim_model.names

        self.conf_thresh = float(conf_thresh)
        self.vis_iou_thresh = float(vis_iou_thresh)
        self.dim_iou_thresh = float(dim_iou_thresh)
        self.imgsz = int(imgsz)
        self.device = device

    def _predict_model(self, model, image_bgr, iou_thresh, use_retina_masks=False):
        infer_kwargs = {
            "conf": self.conf_thresh,
            "iou": iou_thresh,
            "imgsz": self.imgsz,
            "retina_masks": use_retina_masks,
            "verbose": False,
        }
        if self.device is not None:
            infer_kwargs["device"] = self.device
        return model.predict(image_bgr, **infer_kwargs)

    def _undistort_side(self, frame_bgr, cam_entry, dst_buf):
        cfg = cam_entry["cfg"]
        cw, ch = cfg["calib_w"], cfg["calib_h"]
        resized = cv2.resize(frame_bgr, (cw, ch), interpolation=cv2.INTER_AREA)
        if cfg["use_new_cam_mtx"]:
            cv2.remap(resized, cam_entry["map_new_x"], cam_entry["map_new_y"], cv2.INTER_LINEAR, dst=dst_buf)
        else:
            cv2.remap(resized, cam_entry["map_raw_x"], cam_entry["map_raw_y"], cv2.INTER_LINEAR, dst=dst_buf)
        return dst_buf

    def _draw_visual_boxes(self, target_canvas, vis_input_bgr, bg_opacity=0.80, scale_ui=1.0):
        """
        Runs `best.pt` on the clean `vis_input_bgr` and draws detected boxes onto `target_canvas`.
        """
        results = self._predict_model(
            self.visual_model, vis_input_bgr, iou_thresh=self.vis_iou_thresh, use_retina_masks=False
        )
        vis_items = []

        if results and len(results) > 0:
            res = results[0]
            names = res.names or self.visual_names
            if res.boxes is not None and len(res.boxes) > 0:
                boxes_xyxy = res.boxes.xyxy.cpu().numpy()
                confs = res.boxes.conf.cpu().numpy()
                cls_ids = res.boxes.cls.cpu().numpy().astype(int)

                src_h, src_w = vis_input_bgr.shape[:2]
                dst_h, dst_w = target_canvas.shape[:2]
                sx = dst_w / float(src_w)
                sy = dst_h / float(src_h)

                box_thick = max(2, int(round(3 * scale_ui)))
                font_scale = 0.60 * scale_ui
                font_thick = max(2, int(round(2 * scale_ui)))

                for (x1, y1, x2, y2), conf, cid in zip(boxes_xyxy, confs, cls_ids):
                    cls_name = names.get(cid, str(cid)) if isinstance(names, dict) else names[cid]
                    det_text = f"VIS {cls_name} {conf * 100:.1f}%"
                    vis_items.append({"type": "visual", "class": cls_name, "conf": float(conf)})

                    ix1 = int(round(x1 * sx))
                    iy1 = int(round(y1 * sy))
                    ix2 = int(round(x2 * sx))
                    iy2 = int(round(y2 * sy))

                    cv2.rectangle(target_canvas, (ix1, iy1), (ix2, iy2), (0, 220, 255), box_thick)
                    draw_text_with_bg_opacity(
                        target_canvas,
                        det_text,
                        org=(ix1, max(int(28 * scale_ui), iy1 - 8)),
                        font_scale=font_scale,
                        text_color=(0, 255, 255),
                        bg_color=(15, 15, 15),
                        bg_opacity=bg_opacity,
                        thickness=font_thick,
                    )

        return vis_items

    @staticmethod
    def _px_to_mm(xy, homography):
        pt = np.array([[[float(xy[0]), float(xy[1])]]], dtype=np.float32)
        return cv2.perspectiveTransform(pt, homography)[0][0]

    def _infer_top_cam(self, dim_frame_bgr, vis_frame_bgr, cfg, bg_opacity=0.80):
        """
        TOP camera:
        1) Runs exact OpenCV Outer Diameter (Width) measurement on clean `dim_frame_bgr`.
        2) Runs `best.pt` visual defect detection on clean `vis_frame_bgr`.
        """
        view = dim_frame_bgr
        ch, cw = view.shape[:2]
        ppm = float(cfg["ppm"])
        offset_mm = float(cfg["offset_mm"])
        nom_od, tol_od = NOMINALS["body_wid"]

        # Convert grayscale BEFORE drawing colored overlays on `view`
        gray = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)

        cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 2)
        cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 2)

        dim_items = []
        metrics = {}

        if int(gray.max()) >= 40:
            cv2.GaussianBlur(gray, (5, 5), 0, dst=gray)
            _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            cv2.morphologyEx(mask, cv2.MORPH_CLOSE, TOP_CLOSE_KERNEL, dst=mask)
            cv2.morphologyEx(mask, cv2.MORPH_OPEN, OPEN_KERNEL, dst=mask)

            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            if contours:
                c = max(contours, key=cv2.contourArea)
                area = cv2.contourArea(c)
                if area >= cfg["min_area_px"] and len(c) >= 5:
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
                    draw_text_with_bg_opacity(
                        view, label,
                        org=(max(20, x1 - 40), max(80, y1 - 25)),
                        font_scale=1.35, text_color=box_color, bg_opacity=bg_opacity, thickness=3
                    )
                    draw_text_with_bg_opacity(
                        view, px_label,
                        org=(max(20, x1), min(ch - 30, y2 + 55)),
                        font_scale=1.10, text_color=(0, 255, 255), bg_opacity=bg_opacity, thickness=3
                    )

                    metrics["outer_dia_mm"] = round(od_mm, 4)
                    metrics["outer_dia_px"] = round(dia_px, 2)
                    metrics["od_status"] = status
                    dim_items.append({
                        "type": "outer_diameter",
                        "outer_dia_mm": metrics["outer_dia_mm"],
                        "status": status,
                    })

        # 2) Visual defect boxes (`best.pt`) on CLEAN visual frame
        vis_input = vis_frame_bgr if vis_frame_bgr is not None else dim_frame_bgr
        vis_items = self._draw_visual_boxes(view, vis_input, bg_opacity=bg_opacity, scale_ui=1.6)

        hud = (
            f"PIN 1490 TOP (OD exp={cfg['exposure']:.0f} | VIS exp={cfg['vis_exposure']:.0f}) | "
            f"ppm={ppm:.4f} | spec={nom_od:.3f}+/-{tol_od:.3f}mm"
        )
        draw_text_with_bg_opacity(
            view, hud, org=(25, ch - 28), font_scale=0.90, text_color=(0, 255, 255), bg_opacity=bg_opacity, thickness=2
        )

        all_items = vis_items + dim_items
        summary = {
            "count": len(all_items),
            "visual_count": len(vis_items),
            "dim_count": len(dim_items),
            "metrics": metrics,
        }
        return view, all_items, summary

    def _infer_side_cam(self, dim_frame_bgr, vis_frame_bgr, cam_entry, top_hole_only=False, bg_opacity=0.80):
        """
        LEFT & RIGHT cameras:
        1) Undistorts `dim_frame_bgr` -> runs `dimension_best.pt` on CLEAN image.
        2) Undistorts `vis_frame_bgr` -> runs `best.pt` on CLEAN image.
        3) Renders all dimensional & visual annotations onto `view`.
        """
        cfg = cam_entry["cfg"]
        cw, ch = cfg["calib_w"], cfg["calib_h"]
        scale = cfg["scale_correction"]
        offs = cfg["offsets"]
        homography = cam_entry["homography"]

        clean_dim = self._undistort_side(dim_frame_bgr, cam_entry, cam_entry["dim_undist_buf"])
        clean_vis = (
            self._undistort_side(vis_frame_bgr, cam_entry, cam_entry["vis_undist_buf"])
            if vis_frame_bgr is not None
            else clean_dim
        )

        view = clean_dim

        # 1) Dimensional segmentation (`dimension_best.pt`) on CLEAN measurement image
        results = self._predict_model(
            self.dim_model, clean_dim, iou_thresh=self.dim_iou_thresh, use_retina_masks=True
        )

        cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 1)
        cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 1)

        dim_items = []
        metrics = {}
        holes = []

        if results and len(results) > 0 and results[0].masks is not None:
            masks_xy = results[0].masks.xy
            masks_data = results[0].masks.data
            classes = results[0].boxes.cls
            names = self.dim_names

            for i in range(len(masks_xy)):
                if len(masks_xy[i]) < 3:
                    continue
                cls_idx = int(classes[i])
                cname = (
                    names.get(cls_idx, str(cls_idx))
                    if isinstance(names, dict)
                    else names[cls_idx]
                ).lower()

                if "body" in cname:
                    mask_bin = (masks_data[i].cpu().numpy() * 255).astype(np.uint8)
                    if mask_bin.shape[:2] != (ch, cw):
                        mask_bin = cv2.resize(mask_bin, (cw, ch), interpolation=cv2.INTER_NEAREST)

                    clean_mask = cv2.morphologyEx(mask_bin, cv2.MORPH_OPEN, OPEN_KERNEL)
                    contours, _ = cv2.findContours(clean_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    if not contours:
                        continue

                    contour = max(contours, key=cv2.contourArea).astype(np.float32)
                    cv2.polylines(view, [np.int32(contour)], True, (255, 0, 0), 2)

                    x, y, w, h = cv2.boundingRect(np.int32(contour))
                    tl_mm = self._px_to_mm([x, y], homography)
                    bl_mm = self._px_to_mm([x, y + h], homography)

                    length_mm = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1]) * scale + offs["length"]
                    metrics["body_len_mm"] = round(length_mm, 3)
                    dim_items.append({"type": "body", "body_len_mm": metrics["body_len_mm"]})

                    cv2.rectangle(view, (x, y), (x + w, y + h), (0, 255, 0), 2)
                    draw_text_with_bg_opacity(
                        view,
                        f"Body L:{length_mm:.2f}mm",
                        org=(x + 15, max(30, y - 10)),
                        font_scale=0.65,
                        text_color=(0, 255, 0),
                        bg_opacity=bg_opacity,
                    )
                else:
                    contour = np.array(masks_xy[i], dtype=np.float32).reshape((-1, 1, 2))
                    rect = cv2.minAreaRect(contour)
                    box_px = cv2.boxPoints(rect)
                    box_mm = cv2.perspectiveTransform(np.array([box_px], dtype=np.float32), homography)[0]

                    d1 = math.hypot(box_mm[1][0] - box_mm[0][0], box_mm[1][1] - box_mm[0][1])
                    d2 = math.hypot(box_mm[2][0] - box_mm[1][0], box_mm[2][1] - box_mm[1][1])
                    dia_mm = ((d1 + d2) / 2.0) * scale + offs["hole_dia"]

                    cx, cy = int(rect[0][0]), int(rect[0][1])
                    holes.append({
                        "contour": contour,
                        "box_px": box_px,
                        "center_px": (cx, cy),
                        "center_mm": self._px_to_mm([cx, cy], homography),
                        "dia_mm": dia_mm,
                    })

            holes.sort(key=lambda item: item["center_px"][1])

            display_holes = holes[:1] if top_hole_only else holes
            for idx, h_info in enumerate(display_holes, 1):
                label_tag = "Top Hole" if idx == 1 else f"Hole {idx}"
                cv2.polylines(view, [np.int32(h_info["contour"])], True, (255, 0, 0), 2)
                cv2.drawContours(view, [np.int32(h_info["box_px"])], 0, (0, 255, 0), 2)
                cv2.circle(view, h_info["center_px"], 3, (0, 255, 255), -1)
                draw_text_with_bg_opacity(
                    view,
                    f"{label_tag} Dia:{h_info['dia_mm']:.2f}",
                    org=(h_info["center_px"][0] + 20, max(30, h_info["center_px"][1] + 5)),
                    font_scale=0.65,
                    text_color=(0, 255, 0),
                    bg_opacity=bg_opacity,
                )
                dia_rounded = round(h_info["dia_mm"], 3)
                if idx == 1:
                    metrics["top_hole_dia_mm"] = dia_rounded
                else:
                    metrics[f"hole_{idx}_dia_mm"] = dia_rounded
                dim_items.append({"type": "hole", "hole_index": idx, "dia_mm": dia_rounded})

            if not top_hole_only and len(holes) >= 2:
                top_h, bot_h = holes[0], holes[-1]
                dist_mm = (
                    math.hypot(
                        bot_h["center_mm"][0] - top_h["center_mm"][0],
                        bot_h["center_mm"][1] - top_h["center_mm"][1],
                    ) * scale
                    + offs["dist"]
                )
                metrics["hole_dist_mm"] = round(dist_mm, 3)
                dim_items.append({"type": "hole_distance", "hole_dist_mm": metrics["hole_dist_mm"]})

                cv2.line(view, top_h["center_px"], bot_h["center_px"], (0, 255, 255), 2)
                mx = (top_h["center_px"][0] + bot_h["center_px"][0]) // 2
                my = (top_h["center_px"][1] + bot_h["center_px"][1]) // 2
                draw_text_with_bg_opacity(
                    view,
                    f"Dist:{dist_mm:.2f}mm",
                    org=(mx + 15, max(30, my)),
                    font_scale=0.65,
                    text_color=(0, 255, 255),
                    bg_opacity=bg_opacity,
                )

        # 2) Visual defect boxes (`best.pt`) on CLEAN visual image
        vis_items = self._draw_visual_boxes(view, clean_vis, bg_opacity=bg_opacity, scale_ui=1.0)

        hud = (
            f"PIN 1490 {cam_entry['name']} | DIM({cfg['exposure']:.0f}us/{cfg['gain']}g) "
            f"VIS({cfg['vis_exposure']:.0f}us/{cfg['vis_gain']}g) | "
            f"s={scale:.4f} l={offs['length']:+.2f} d={offs['dist']:+.2f} h={offs['hole_dia']:+.2f}"
        )
        draw_text_with_bg_opacity(
            view, hud, org=(15, ch - 20), font_scale=0.52, text_color=(0, 255, 255), bg_opacity=bg_opacity
        )

        all_items = vis_items + dim_items
        summary = {
            "count": len(all_items),
            "visual_count": len(vis_items),
            "dim_count": len(dim_items),
            "metrics": metrics,
        }
        return view, all_items, summary

    def process_dual_frames(self, dim_frame_bgr, vis_frame_bgr, cam_entry, top_hole_only=False, bg_opacity=0.80):
        t0 = time.perf_counter()
        if cam_entry["mode"] == "TOP_OPENCV_AND_VIS":
            view, items, summary = self._infer_top_cam(
                dim_frame_bgr, vis_frame_bgr, cam_entry["cfg"], bg_opacity=bg_opacity
            )
        else:
            view, items, summary = self._infer_side_cam(
                dim_frame_bgr, vis_frame_bgr, cam_entry, top_hole_only=top_hole_only, bg_opacity=bg_opacity
            )
        infer_ms = (time.perf_counter() - t0) * 1000.0
        return view, items, summary, infer_ms


# ==============================================================================
# 4. 2-FPS DUAL-CAPTURE SEQUENTIAL HIKROBOT GRABBER
# ==============================================================================
class HikrobotSequentialGrabber:
    def __init__(self, slot_profiles, target_fps=2.0):
        self.slot_profiles = slot_profiles
        self.target_fps = float(target_fps)
        self.frame_interval = 1.0 / self.target_fps if self.target_fps > 0 else 0.5
        self.allocated = []

    def discover_devices(self, retries=3, retry_delay_s=0.5):
        for attempt in range(1, retries + 1):
            device_list = MV_CC_DEVICE_INFO_LIST()
            tlayer_type = MV_GIGE_DEVICE | MV_USB_DEVICE

            ret = MvCamera.MV_CC_EnumDevices(tlayer_type, device_list)
            if ret != 0:
                raise RuntimeError(f"Device enumeration SDK error. Code: 0x{ret:x}")

            if device_list.nDeviceNum > 0:
                discovered = []
                for idx in range(device_list.nDeviceNum):
                    dev_info = ctypes.cast(
                        device_list.pDeviceInfo[idx], ctypes.POINTER(MV_CC_DEVICE_INFO)
                    ).contents

                    if dev_info.nTLayerType == MV_GIGE_DEVICE:
                        gige = dev_info.SpecialInfo.stGigEInfo
                        sn = decode_c_str(gige.chSerialNumber)
                        model = decode_c_str(gige.chModelName)
                        ip = format_ipv4(gige.nCurrentIp)
                    elif dev_info.nTLayerType == MV_USB_DEVICE:
                        usb = dev_info.SpecialInfo.stUsb3VInfo
                        sn = decode_c_str(usb.chSerialNumber)
                        model = decode_c_str(usb.chModelName)
                        ip = "USB3"
                    else:
                        continue

                    discovered.append({
                        "index": idx,
                        "serial": sn,
                        "model": model,
                        "ip": ip,
                        "dev_info": dev_info,
                    })

                discovered.sort(key=lambda d: (d["ip"], d["serial"]))
                return discovered

            if attempt < retries:
                print(
                    f"[WARN] EnumDevices returned 0 cameras "
                    f"(attempt {attempt}/{retries}); retrying in {retry_delay_s}s..."
                )
                time.sleep(retry_delay_s)

        raise RuntimeError(
            "No Hikrobot cameras found. Close Hikrobot MVS Client or any lingering Python processes, "
            "and check GigE switch power/cables and network adapter IP/subnet."
        )

    def open_configured_cameras(self):
        MvCamera.MV_CC_Initialize()
        discovered = self.discover_devices()
        by_serial = {d["serial"]: d for d in discovered if d["serial"]}

        print(f"[DISCOVERED] {len(discovered)} Hikrobot camera(s):")
        for d in discovered:
            print(f"  - SN: {d['serial']} | Model: {d['model']} | IP: {d['ip']}")

        for profile in self.slot_profiles:
            slot_name = profile["name"]
            target_sn = profile["serial"]

            if target_sn not in by_serial:
                print(f"[WARN] {slot_name} camera (SN: {target_sn}) not connected — skipping slot.")
                continue

            dev = by_serial[target_sn]
            cam = MvCamera()

            ret = cam.MV_CC_CreateHandle(dev["dev_info"])
            if ret != 0:
                raise RuntimeError(f"[{slot_name}] CreateHandle failed: 0x{ret:x}")

            ret = cam.MV_CC_OpenDevice(MV_ACCESS_Exclusive, 0)
            if ret != 0:
                raise RuntimeError(f"[{slot_name}] OpenDevice failed: 0x{ret:x}")

            if dev["dev_info"].nTLayerType == MV_GIGE_DEVICE:
                pkt_size = cam.MV_CC_GetOptimalPacketSize()
                if int(pkt_size) > 0:
                    cam.MV_CC_SetIntValue("GevSCPSPacketSize", int(pkt_size))

            # Full sensor resolution & 1-node no-queue software trigger
            cam.MV_CC_SetIntValue("OffsetX", 0)
            cam.MV_CC_SetIntValue("OffsetY", 0)
            cam.MV_CC_SetIntValue("Width", 2448)
            cam.MV_CC_SetIntValue("Height", 2048)

            cam.MV_CC_SetImageNodeNum(1)

            cam.MV_CC_SetEnumValue("ExposureAuto", 0)
            cam.MV_CC_SetEnumValue("GainAuto", 0)
            cam.MV_CC_SetEnumValue("AcquisitionMode", MV_ACQ_MODE_CONTINUOUS)
            cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_ON)
            cam.MV_CC_SetEnumValue("TriggerSource", MV_TRIGGER_SOURCE_SOFTWARE)

            cam.MV_CC_SetFloatValue("ExposureTime", float(profile["exposure"]))
            cam.MV_CC_SetFloatValue("Gain", float(profile["gain"]))

            ret = cam.MV_CC_StartGrabbing()
            if ret != 0:
                raise RuntimeError(f"[{slot_name}] StartGrabbing failed: 0x{ret:x}")

            entry = {
                "name": slot_name,
                "mode": profile["mode"],
                "serial": dev["serial"],
                "model": dev["model"],
                "ip": dev["ip"],
                "cam": cam,
                "cfg": profile,
                "vis_bgr_buf": None,
                "dim_bgr_buf": None,
                "buf_size": 0,
                "last_exp": float(profile["exposure"]),
                "last_gain": float(profile["gain"]),
            }

            if profile["mode"] == "SIDE_BOTH_MODELS":
                cw, ch = profile["calib_w"], profile["calib_h"]
                mtx = np.load(profile["mtx_file"])
                dist = np.load(profile["dist_file"])
                homography = np.load(profile["homography_file"])
                new_cam_mtx, _ = cv2.getOptimalNewCameraMatrix(
                    mtx, dist, (cw, ch), 1, (cw, ch)
                )
                map_new_x, map_new_y = cv2.initUndistortRectifyMap(
                    mtx, dist, None, new_cam_mtx, (cw, ch), cv2.CV_16SC2
                )
                map_raw_x, map_raw_y = cv2.initUndistortRectifyMap(
                    mtx, dist, None, mtx, (cw, ch), cv2.CV_16SC2
                )
                entry["mtx"] = mtx
                entry["dist"] = dist
                entry["homography"] = homography
                entry["new_cam_mtx"] = new_cam_mtx
                entry["map_new_x"] = map_new_x
                entry["map_new_y"] = map_new_y
                entry["map_raw_x"] = map_raw_x
                entry["map_raw_y"] = map_raw_y
                entry["dim_undist_buf"] = np.empty((ch, cw, 3), dtype=np.uint8)
                entry["vis_undist_buf"] = np.empty((ch, cw, 3), dtype=np.uint8)

            self.allocated.append(entry)
            print(
                f"[ALLOCATED] {slot_name} -> SN: {dev['serial']} ({dev['model']} @ {dev['ip']}) | "
                f"VIS(exp={profile['vis_exposure']}us, gain={profile['vis_gain']}) | "
                f"DIM(exp={profile['exposure']}us, gain={profile['gain']})"
            )

        if not self.allocated:
            raise RuntimeError("None of the configured LEFT/RIGHT/TOP serials matched connected cameras.")

    def _drain_stale_buffer(self, cam):
        if hasattr(cam, "MV_CC_ClearImageBuffer"):
            cam.MV_CC_ClearImageBuffer()
            return

        while True:
            st_stale = MV_FRAME_OUT()
            ctypes.memset(ctypes.byref(st_stale), 0, ctypes.sizeof(st_stale))
            ret = cam.MV_CC_GetImageBuffer(st_stale, 0)
            if ret == 0:
                cam.MV_CC_FreeImageBuffer(st_stale)
            else:
                break

    def _apply_exposure_gain(self, entry, exposure_us: float, gain_db: float):
        cam = entry["cam"]
        exp_f = float(exposure_us)
        gain_f = float(gain_db)
        changed = False

        if entry.get("last_exp") != exp_f:
            cam.MV_CC_SetFloatValue("ExposureTime", exp_f)
            entry["last_exp"] = exp_f
            changed = True

        if entry.get("last_gain") != gain_f:
            cam.MV_CC_SetFloatValue("Gain", gain_f)
            entry["last_gain"] = gain_f
            changed = True

        if changed and EXPOSURE_SETTLE_S > 0:
            time.sleep(EXPOSURE_SETTLE_S)

    def capture_single_frame(self, entry, buf_key="dim_bgr_buf", exposure_us=None, gain_db=None, timeout_ms=1500):
        cam = entry["cam"]
        name = entry["name"]

        if exposure_us is not None and gain_db is not None:
            self._apply_exposure_gain(entry, exposure_us, gain_db)

        self._drain_stale_buffer(cam)

        ret = cam.MV_CC_SetCommandValue("TriggerSoftware")
        if ret != 0:
            print(f"[ERROR] [{name}] TriggerSoftware failed: 0x{ret:x}")
            return None

        st_out_frame = MV_FRAME_OUT()
        ctypes.memset(ctypes.byref(st_out_frame), 0, ctypes.sizeof(st_out_frame))

        ret = cam.MV_CC_GetImageBuffer(st_out_frame, timeout_ms)
        if ret != 0:
            print(f"[ERROR] [{name}] GetImageBuffer failed: 0x{ret:x}")
            return None

        width = int(st_out_frame.stFrameInfo.nWidth)
        height = int(st_out_frame.stFrameInfo.nHeight)
        pixel_type = st_out_frame.stFrameInfo.enPixelType
        bgr_buf_size = width * height * 3

        if entry[buf_key] is None or entry["buf_size"] != bgr_buf_size:
            entry[buf_key] = (ctypes.c_ubyte * bgr_buf_size)()
            entry["buf_size"] = bgr_buf_size

        st_convert = MV_CC_PIXEL_CONVERT_PARAM()
        ctypes.memset(ctypes.byref(st_convert), 0, ctypes.sizeof(st_convert))
        st_convert.nWidth = width
        st_convert.nHeight = height
        st_convert.pSrcData = st_out_frame.pBufAddr
        st_convert.nSrcDataLen = st_out_frame.stFrameInfo.nFrameLen
        st_convert.enSrcPixelType = pixel_type
        st_convert.enDstPixelType = PixelType_Gvsp_BGR8_Packed
        st_convert.pDstBuffer = entry[buf_key]
        st_convert.nDstBufferSize = bgr_buf_size

        ret = cam.MV_CC_ConvertPixelType(st_convert)
        cam.MV_CC_FreeImageBuffer(st_out_frame)
        if ret != 0:
            print(f"[ERROR] [{name}] ConvertPixelType failed: 0x{ret:x}")
            return None

        full_frame_bgr = np.frombuffer(entry[buf_key], dtype=np.uint8).reshape((height, width, 3))

        if entry["cfg"].get("rotate_180", False):
            full_frame_bgr = cv2.rotate(full_frame_bgr, cv2.ROTATE_180)

        return full_frame_bgr

    def capture_all_sequentially(self, engine=None, top_hole_only=False, bg_opacity=0.80):
        """
        For each camera:
          1) Capture visual frame at `vis_exposure` / `vis_gain` (for `best.pt`).
          2) Capture measurement frame at `exposure` / `gain`
             (for `dimension_best.pt` on LEFT/RIGHT and OpenCV OD on TOP).
        """
        results = {}
        total_items_across_cams = 0

        for entry in self.allocated:
            name = entry["name"]
            cfg = entry["cfg"]
            t0 = time.perf_counter()

            # Step 1: Capture Visual Frame
            vis_frame = self.capture_single_frame(
                entry,
                buf_key="vis_bgr_buf",
                exposure_us=cfg["vis_exposure"],
                gain_db=cfg["vis_gain"],
            )

            # Step 2: Capture Measurement Frame
            dim_frame = self.capture_single_frame(
                entry,
                buf_key="dim_bgr_buf",
                exposure_us=cfg["exposure"],
                gain_db=cfg["gain"],
            )

            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            if dim_frame is not None:
                annotated_frame = dim_frame
                items = []
                summary = {"count": 0, "visual_count": 0, "dim_count": 0, "metrics": {}}
                infer_ms = 0.0

                if engine is not None:
                    annotated_frame, items, summary, infer_ms = engine.process_dual_frames(
                        dim_frame_bgr=dim_frame,
                        vis_frame_bgr=vis_frame,
                        cam_entry=entry,
                        top_hole_only=top_hole_only,
                        bg_opacity=bg_opacity,
                    )

                total_items_across_cams += summary["count"]
                h, w, _ = annotated_frame.shape
                print(
                    f"[2FPS] PIN 1490 {name} [SN:{entry['serial']}]: {w}x{h} | "
                    f"dual_cap={elapsed_ms:.1f}ms | proc={infer_ms:.1f}ms | "
                    f"vis={summary['visual_count']} dim={summary['dim_count']} | "
                    f"metrics={summary['metrics']}"
                )
                results[name] = {
                    "frame": dim_frame,
                    "vis_frame": vis_frame,
                    "annotated": annotated_frame,
                    "items": items,
                    "summary": summary,
                    "elapsed_ms": elapsed_ms,
                    "infer_ms": infer_ms,
                    "meta": entry,
                }
            else:
                print(f"[FAILED] {name} [SN:{entry['serial']}]")

        print(f"[CYCLE ADD-UP] Total items across cameras: {total_items_across_cams}")
        return results

    def show_combined_single_window(self, results, tile_w=640, tile_h=480,
                                    cols=2, bg_opacity=0.80,
                                    window_name="Pin 1490 3-Cam Inspection"):
        items = list(results.items())
        n_cams = max(1, len(items))
        actual_cols = min(cols, n_cams)
        rows = math.ceil(n_cams / actual_cols)

        canvas_h = rows * tile_h
        canvas_w = actual_cols * tile_w
        canvas = np.zeros((canvas_h, canvas_w, 3), dtype=np.uint8)

        total_add_up = 0

        for idx, (slot_name, res_item) in enumerate(items):
            r = idx // actual_cols
            c = idx % actual_cols
            y0 = r * tile_h
            x0 = c * tile_w

            vis_src = res_item.get("annotated", res_item["frame"])
            meta = res_item["meta"]
            summary = res_item.get("summary", {})
            item_count = int(summary.get("count", 0))
            total_add_up += item_count

            h, w, _ = vis_src.shape
            scale = min(tile_w / float(w), tile_h / float(h))
            fit_w = max(1, int(w * scale))
            fit_h = max(1, int(h * scale))
            resized = cv2.resize(vis_src, (fit_w, fit_h), interpolation=cv2.INTER_AREA)

            tile = np.zeros((tile_h, tile_w, 3), dtype=np.uint8)
            ox = (tile_w - fit_w) // 2
            oy = (tile_h - fit_h) // 2
            tile[oy:oy + fit_h, ox:ox + fit_w] = resized

            mode_tag = "TOP(OD+VIS)" if meta["mode"] == "TOP_OPENCV_AND_VIS" else "SIDE(DIM+VIS)"
            label = (
                f"{slot_name} | {mode_tag} | SN:{meta['serial']} | "
                f"Cnt:{item_count} | {res_item.get('infer_ms', 0.0):.1f}ms"
            )
            draw_text_with_bg_opacity(
                tile,
                label,
                org=(12, 26),
                font_scale=0.48,
                text_color=(0, 255, 140),
                bg_color=(12, 12, 12),
                bg_opacity=bg_opacity,
            )

            canvas[y0:y0 + tile_h, x0:x0 + tile_w] = tile

        draw_text_with_bg_opacity(
            canvas,
            f"PIN 1490 2FPS | TOTAL ITEMS: {total_add_up} | [h]=Toggle Holes | [s]=Save | [q]=Quit",
            org=(16, canvas_h - 16),
            font_scale=0.55,
            text_color=(0, 255, 255),
            bg_color=(12, 12, 12),
            bg_opacity=bg_opacity,
        )

        cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(window_name, canvas_w, canvas_h)
        cv2.imshow(window_name, canvas)
        return canvas

    def close_all(self):
        for entry in self.allocated:
            cam = entry["cam"]
            cam.MV_CC_StopGrabbing()
            cam.MV_CC_CloseDevice()
            cam.MV_CC_DestroyHandle()
            print(f"[CLOSED] {entry['name']} (SN: {entry['serial']})")
        cv2.destroyAllWindows()
        MvCamera.MV_CC_Finalize()


# ==============================================================================
# 5. MAIN ENTRY POINT
# ==============================================================================
if __name__ == "__main__":
    output_dir = BASE_DIR / "pin1490_2fps_captures"
    os.makedirs(output_dir, exist_ok=True)

    engine = Pin1490InspectionEngine(
        visual_weights_path=VISUAL_WEIGHTS,
        dim_weights_path=DIM_WEIGHTS,
        conf_thresh=CONF_THRESH,
        vis_iou_thresh=VIS_IOU_THRESH,
        dim_iou_thresh=DIM_IOU_THRESH,
        imgsz=IMGSZ,
        device=0,
    )

    grabber = HikrobotSequentialGrabber(
        slot_profiles=SLOT_PROFILES,
        target_fps=2.0,
    )

    try:
        grabber.open_configured_cameras()
        print("\n[RUNNING PIN 1490 2 FPS | VIS + DIM] 'h'=Toggle Holes | 's'=Save | 'q'/ESC=Quit")

        latest_results = {}
        latest_canvas = None
        top_hole_only = False
        cycle_count = 0

        while True:
            cycle_start = time.perf_counter()
            cycle_count += 1
            if cycle_count % 50 == 0:
                gc.collect()

            latest_results = grabber.capture_all_sequentially(
                engine=engine,
                top_hole_only=top_hole_only,
                bg_opacity=0.80,
            )
            latest_canvas = grabber.show_combined_single_window(
                latest_results,
                tile_w=640,
                tile_h=480,
                cols=2,
                bg_opacity=0.80,
            )

            elapsed = time.perf_counter() - cycle_start
            sleep_remaining = max(0.0, grabber.frame_interval - elapsed)
            sleep_deadline = time.perf_counter() + sleep_remaining

            should_exit = False
            while True:
                key = cv2.waitKey(5) & 0xFF
                if key in (ord("q"), 27):
                    should_exit = True
                    break
                elif key == ord("h"):
                    top_hole_only = not top_hole_only
                    print(f"[MODE] top_hole_only = {top_hole_only}")
                elif key == ord("s") and latest_results:
                    ts = int(time.time() * 1000)
                    metrics_dump = {}
                    for slot_name, item in latest_results.items():
                        sn = item["meta"]["serial"]
                        img = item.get("annotated", item["frame"])
                        path = output_dir / f"pin1490_{slot_name}_{sn}_{ts}.png"
                        cv2.imwrite(str(path), img)

                        if item.get("vis_frame") is not None:
                            vis_path = output_dir / f"pin1490_{slot_name}_{sn}_{ts}_vis_raw.png"
                            cv2.imwrite(str(vis_path), item["vis_frame"])

                        metrics_dump[slot_name] = item["summary"]["metrics"]
                        print(f"[SAVED] {path} ({img.shape[1]}x{img.shape[0]})")

                    if latest_canvas is not None:
                        grid_path = output_dir / f"PIN1490_COMBINED_GRID_{ts}.png"
                        cv2.imwrite(str(grid_path), latest_canvas)

                    json_path = output_dir / f"pin1490_metrics_{ts}.json"
                    json_path.write_text(json.dumps(metrics_dump, indent=2))
                    print(f"[SAVED] {json_path}:\n{json.dumps(metrics_dump, indent=2)}")

                if time.perf_counter() >= sleep_deadline:
                    break

            if should_exit:
                break

    finally:
        grabber.close_all()