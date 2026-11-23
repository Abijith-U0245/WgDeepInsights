"""
pin1510_engine.py — Integration engine for Pin 1510 dual-model inspection.

Incorporates the dual-model logic and multi-camera calibration from
models/pin_1510/camera_lag.py:
  1. Camera_1 (TOP):
     - Visual defect detection only (best.pt).
     - Exposure=5245.0, Gain=3.5, Rotations=2.
  2. Camera_2 (LEFT):
     - Dual-model (best.pt visual + dimension_best.pt segmentation).
     - Left calibration: 1291x1080 (camera_matrix.npy, dist_coeffs.npy, homography_matrix.npy).
     - Undistorted using getOptimalNewCameraMatrix.
     - Exposure=20000.0, Gain=9.65, Rotations=2, scale_correction=1.0.
     - Offsets: length=0.0, width=0.0, dist=0.0.
  3. Camera_3 (RIGHT):
     - Dual-model (best.pt visual + dimension_best.pt segmentation).
     - Right calibration: 1431x1080 (right_camera_matrix.npy, right_dist_coeffs.npy, right_homography_matrix.npy).
     - Downscaled with cv2.INTER_AREA (handles 4024x3036 -> 1431x1080).
     - Undistorted directly using right_mtx (avoids shrinkage/black borders).
     - MORPH_OPEN ellipse (7, 7) mask filtering on Pin_Body to eliminate floor glare leaks.
     - Raw contour preserved on Holes to avoid eroding tiny features.
     - Exposure=78000.0, Gain=9.50, Rotations=2, scale_correction=0.9275.
     - Offsets: length=-20.0, width=-1.0, dist=-20.0.
"""

import os
import math
import cv2
import numpy as np
from ultralytics import YOLO

# ── Paths ─────────────────────────────────────────────────────────────────────
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_PIN_MODEL_DIR = os.path.join(_BASE_DIR, "models", "pin_1510")
if not os.path.exists(_PIN_MODEL_DIR):
    _PIN_MODEL_DIR = os.path.join(_BASE_DIR, "models", "Pin_1510")

VISUAL_WEIGHTS = os.path.join(_PIN_MODEL_DIR, "best.pt")
DIM_WEIGHTS = os.path.join(_PIN_MODEL_DIR, "dimension_best.pt")
if not os.path.exists(DIM_WEIGHTS):
    DIM_WEIGHTS = os.path.join(_PIN_MODEL_DIR, "Dimension_best.pt")

# Left Camera Calibration (1291x1080)
LEFT_CAMERA_MATRIX_NPY = os.path.join(_PIN_MODEL_DIR, "camera_matrix.npy")
LEFT_DIST_COEFFS_NPY   = os.path.join(_PIN_MODEL_DIR, "dist_coeffs.npy")
LEFT_HOMOGRAPHY_NPY    = os.path.join(_PIN_MODEL_DIR, "homography_matrix.npy")
LEFT_CALIB_W = 1291
LEFT_CALIB_H = 1080

# Right Camera Calibration (1431x1080)
RIGHT_CAMERA_MATRIX_NPY = os.path.join(_PIN_MODEL_DIR, "right_camera_matrix.npy")
RIGHT_DIST_COEFFS_NPY   = os.path.join(_PIN_MODEL_DIR, "right_dist_coeffs.npy")
RIGHT_HOMOGRAPHY_NPY    = os.path.join(_PIN_MODEL_DIR, "right_homography_matrix.npy")
RIGHT_CALIB_W = 1431
RIGHT_CALIB_H = 1080

# Default offsets from camera_lag.py SLOT_PROFILES
_LEFT_OFFSETS  = {"length_mm": 0.0,   "width_mm": 0.0,  "dist_mm": 0.0}
_RIGHT_OFFSETS = {"length_mm": -20.0, "width_mm": -1.0, "dist_mm": -20.0}

# Tolerances and nominals (mm)
_PIN_BODY_LENGTH_NOM = 87.6
_PIN_BODY_LENGTH_TOL = 0.2    # ±0.2 mm
_PIN_BODY_WIDTH_NOM  = 11.979
_PIN_BODY_WIDTH_TOL  = 0.021  # ±0.021 mm
_PIN_HOLE_DIA_NOM    = 3.2
_PIN_HOLE_DIA_TOL    = 0.1    # ±0.1 mm
_PIN_HOLE_DIST_NOM   = 81.2
_PIN_HOLE_DIST_TOL   = 0.2    # ±0.2 mm


def _is_ok_class(name: str) -> bool:
    """Returns True if the detected class represents an acceptable / non-defect part."""
    c = name.lower().replace("_", "").replace("-", "").replace(" ", "")
    if any(ok_word in c for ok_word in ("okay", "ok", "pass", "good", "nodefect", "normal")):
        return True
    if c in ("pin", "stud", "capnut", "adaptor", "adapter"):
        return True
    return False


def draw_text_with_bg_opacity(
    img, text, org=(10, 22), font_scale=0.52,
    text_color=(0, 255, 140), bg_color=(15, 15, 15),
    bg_opacity=0.80, pad_x=8, pad_y=6, thickness=2,
):
    """
    Draws text over a semi-transparent background box.
    bg_opacity=0.80 means 80% solid dark background and 20% underlying frame visibility.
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
        bg = np.full_like(roi, bg_color, dtype=np.uint8)
        alpha = float(np.clip(bg_opacity, 0.0, 1.0))
        cv2.addWeighted(bg, alpha, roi, 1.0 - alpha, 0.0, dst=roi)
        img[y1:y2, x1:x2] = roi

    cv2.putText(img, text, (x, y), font, font_scale, text_color, thickness, cv2.LINE_AA)


class DualModelEngine:
    """
    Loads and caches both YOLO models (visual defect + dimensional segmentation)
    and both Left and Right camera calibration matrices once.
    """

    def __init__(self):
        if not os.path.exists(VISUAL_WEIGHTS):
            raise FileNotFoundError(f"Pin 1510 visual weights not found: {VISUAL_WEIGHTS}")
        if not os.path.exists(DIM_WEIGHTS):
            raise FileNotFoundError(f"Pin 1510 dimension weights not found: {DIM_WEIGHTS}")

        print(f"[Pin1510] Loading visual model from {VISUAL_WEIGHTS}…")
        self.visual_model = YOLO(VISUAL_WEIGHTS)
        self.visual_names = self.visual_model.names

        print(f"[Pin1510] Loading dimension model from {DIM_WEIGHTS}…")
        self.dim_model = YOLO(DIM_WEIGHTS)
        self.dim_names = self.dim_model.names

        self.conf_thresh = 0.50
        self.iou_thresh  = 0.45
        self.imgsz       = 1280

        # --- LEFT CAMERA CALIBRATION (1291x1080) ---
        self.left_mtx = self.left_dist = self.left_homography = self._left_newcameramtx = None
        self.left_calib_w = LEFT_CALIB_W
        self.left_calib_h = LEFT_CALIB_H
        try:
            self.left_mtx = np.load(LEFT_CAMERA_MATRIX_NPY)
            self.left_dist = np.load(LEFT_DIST_COEFFS_NPY)
            self.left_homography = np.load(LEFT_HOMOGRAPHY_NPY)
            self._left_newcameramtx, _ = cv2.getOptimalNewCameraMatrix(
                self.left_mtx,
                self.left_dist,
                (self.left_calib_w, self.left_calib_h),
                1,
                (self.left_calib_w, self.left_calib_h),
            )
            print("[Pin1510] Left camera calibration matrices loaded (1291x1080).")
        except FileNotFoundError:
            print("[Pin1510][WARN] Left calibration .npy files missing.")

        # --- RIGHT CAMERA CALIBRATION (1431x1080) ---
        self.right_mtx = self.right_dist = self.right_homography = None
        self.right_calib_w = RIGHT_CALIB_W
        self.right_calib_h = RIGHT_CALIB_H
        self.right_open_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
        try:
            self.right_mtx = np.load(RIGHT_CAMERA_MATRIX_NPY)
            self.right_dist = np.load(RIGHT_DIST_COEFFS_NPY)
            self.right_homography = np.load(RIGHT_HOMOGRAPHY_NPY)
            print("[Pin1510] Right camera calibration matrices loaded (1431x1080).")
        except FileNotFoundError:
            print("[Pin1510][WARN] Right calibration .npy files missing.")

    @staticmethod
    def convert_pixels_to_mm(pixels, homography):
        if homography is None:
            return None
        pt = np.array([[[float(pixels[0]), float(pixels[1])]]], dtype=np.float32)
        return cv2.perspectiveTransform(pt, homography)[0][0]

    def _draw_visual_boxes(self, view, clean_image_bgr, cam_label="VIEW", bg_opacity=0.80):
        """Runs best.pt visual defect detection on clean_image_bgr and draws onto view."""
        results = self.visual_model.predict(
            clean_image_bgr,
            conf=self.conf_thresh,
            iou=self.iou_thresh,
            imgsz=self.imgsz,
            verbose=False,
        )
        vis_items = []
        defects = []

        if results and len(results) > 0 and results[0].boxes is not None:
            res = results[0]
            names = res.names or self.visual_names
            boxes_xyxy = res.boxes.xyxy.cpu().numpy()
            confs = res.boxes.conf.cpu().numpy()
            cls_ids = res.boxes.cls.cpu().numpy().astype(int)

            src_h, src_w = clean_image_bgr.shape[:2]
            dst_h, dst_w = view.shape[:2]
            sx = dst_w / float(src_w)
            sy = dst_h / float(src_h)

            for (x1, y1, x2, y2), conf, cid in zip(boxes_xyxy, confs, cls_ids):
                cls_name = names.get(cid, str(cid)) if isinstance(names, dict) else names[cid]
                det_text = f"VIS {cls_name} {conf * 100:.1f}%"
                vis_items.append({"type": "visual", "class": cls_name, "conf": float(conf)})

                ix1 = int(round(x1 * sx))
                iy1 = int(round(y1 * sy))
                ix2 = int(round(x2 * sx))
                iy2 = int(round(y2 * sy))

                cv2.rectangle(view, (ix1, iy1), (ix2, iy2), (0, 220, 255), 3)
                draw_text_with_bg_opacity(
                    view,
                    det_text,
                    org=(ix1, max(28, iy1 - 8)),
                    font_scale=0.60,
                    text_color=(0, 255, 255),
                    bg_color=(15, 15, 15),
                    bg_opacity=bg_opacity,
                )

                if not _is_ok_class(cls_name):
                    defects.append({
                        "name": cls_name,
                        "confidence": round(float(conf), 3),
                        "bbox": [ix1, iy1, ix2, iy2],
                        "cam": cam_label,
                    })

        return vis_items, defects

    # =========================================================================
    # BLOCK 1: CAMERA_1 (TOP) — VISUAL DEFECT ONLY (best.pt)
    # =========================================================================
    def run_visual_only(self, frame_bgr, bg_opacity=0.80):
        view = frame_bgr.copy()
        vis_items, defects = self._draw_visual_boxes(
            view, frame_bgr, cam_label="TOP VIEW", bg_opacity=bg_opacity
        )
        status = "pass" if not defects else "reject"
        return view, defects, status

    # =========================================================================
    # BLOCK 2: CAMERA_2 (LEFT) — DUAL MODEL + LEFT CALIBRATION (1291x1080)
    # =========================================================================
    def run_both_models_left(self, frame_bgr, scale_correction=1.0, offsets=None, bg_opacity=0.80):
        offsets = offsets or _LEFT_OFFSETS
        length_offset = float(offsets.get("length_mm", 0.0))
        width_offset  = float(offsets.get("width_mm",  0.0))
        dist_offset   = float(offsets.get("dist_mm",   0.0))
        scale = float(scale_correction)

        resized = cv2.resize(frame_bgr, (self.left_calib_w, self.left_calib_h))
        if self._left_newcameramtx is not None and self.left_dist is not None:
            clean_undistorted = cv2.undistort(
                resized, self.left_mtx, self.left_dist, None, self._left_newcameramtx
            )
        else:
            clean_undistorted = resized

        # Run BOTH AI models on the clean undistorted image BEFORE drawing overlays
        dim_results = self.dim_model.predict(
            clean_undistorted,
            conf=self.conf_thresh,
            iou=self.iou_thresh,
            imgsz=self.imgsz,
            retina_masks=True,
            verbose=False,
        )
        view = clean_undistorted.copy()
        vis_items, defects = self._draw_visual_boxes(
            view, clean_undistorted, cam_label="LEFT SIDE VIEW", bg_opacity=bg_opacity
        )

        # Draw center crosshair AFTER AI inference
        center_x, center_y = self.left_calib_w // 2, self.left_calib_h // 2
        cv2.line(view, (center_x, 0), (center_x, self.left_calib_h), (0, 0, 255), 1)
        cv2.line(view, (0, center_y), (self.left_calib_w, center_y), (0, 0, 255), 1)

        dim_items = []
        measure_rows = []
        dim_pass_flags = []
        sum_hole_dia_mm = 0.0
        hole_dist_mm = None

        if dim_results and len(dim_results) > 0 and dim_results[0].masks is not None:
            masks_xy = dim_results[0].masks.xy
            classes  = dim_results[0].boxes.cls

            hole_centers_pixels = []
            hole_centers_mm     = []
            hole_count          = 0

            for i in range(len(masks_xy)):
                if len(masks_xy[i]) < 3:
                    continue

                cls_idx = int(classes[i])
                class_name = (
                    self.dim_names.get(cls_idx, str(cls_idx))
                    if isinstance(self.dim_names, dict)
                    else self.dim_names[cls_idx]
                )
                contour = np.array(masks_xy[i], dtype=np.float32).reshape((-1, 1, 2))
                cv2.polylines(view, [np.int32(contour)], True, (255, 0, 0), 2)

                if "body" in class_name.lower():
                    x, y, w, h = cv2.boundingRect(np.int32(contour))
                    cv2.rectangle(view, (x, y), (x + w, y + h), (0, 255, 0), 2)

                    if self.left_homography is not None:
                        tl_mm = self.convert_pixels_to_mm([x, y], self.left_homography)
                        tr_mm = self.convert_pixels_to_mm([x + w, y], self.left_homography)
                        bl_mm = self.convert_pixels_to_mm([x, y + h], self.left_homography)

                        length_mm = (math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1]) * scale) + length_offset
                        width_mm  = (math.hypot(tr_mm[0] - tl_mm[0], tr_mm[1] - tl_mm[1]) * scale) + width_offset

                        len_pass = (_PIN_BODY_LENGTH_NOM - _PIN_BODY_LENGTH_TOL <= length_mm <= _PIN_BODY_LENGTH_NOM + _PIN_BODY_LENGTH_TOL)
                        wid_pass = (_PIN_BODY_WIDTH_NOM - _PIN_BODY_WIDTH_TOL <= width_mm <= _PIN_BODY_WIDTH_NOM + _PIN_BODY_WIDTH_TOL)
                        dim_pass_flags += [len_pass, wid_pass]

                        measure_rows.append({
                            "parameter": f"Body Length ({_PIN_BODY_LENGTH_NOM}mm)",
                            "measured":  round(length_mm, 3),
                            "expected":  _PIN_BODY_LENGTH_NOM,
                            "tolerance": _PIN_BODY_LENGTH_TOL,
                            "unit":      "mm",
                            "pass":      len_pass,
                        })
                        measure_rows.append({
                            "parameter": f"Body Width ({_PIN_BODY_WIDTH_NOM}mm)",
                            "measured":  round(width_mm, 3),
                            "expected":  _PIN_BODY_WIDTH_NOM,
                            "tolerance": _PIN_BODY_WIDTH_TOL,
                            "unit":      "mm",
                            "pass":      wid_pass,
                        })
                        label = f"Body L:{length_mm:.2f} W:{width_mm:.2f}"
                    else:
                        label = f"Body W:{w}px H:{h}px"

                    draw_text_with_bg_opacity(
                        view, label, org=(x + 20, max(28, y - 10)),
                        font_scale=0.65, text_color=(0, 255, 0), bg_opacity=bg_opacity,
                    )
                else:
                    rect = cv2.minAreaRect(contour)
                    box_pixels = cv2.boxPoints(rect)
                    hole_count += 1

                    center_pix_x, center_pix_y = int(rect[0][0]), int(rect[0][1])
                    hole_centers_pixels.append((center_pix_x, center_pix_y))

                    cv2.drawContours(view, [np.int32(box_pixels)], 0, (0, 255, 0), 2)
                    cv2.circle(view, (center_pix_x, center_pix_y), 3, (0, 255, 255), -1)

                    if self.left_homography is not None:
                        points_to_transform = np.array([box_pixels], dtype=np.float32)
                        box_mm = cv2.perspectiveTransform(points_to_transform, self.left_homography)[0]

                        dist1 = math.hypot(box_mm[1][0] - box_mm[0][0], box_mm[1][1] - box_mm[0][1])
                        dist2 = math.hypot(box_mm[2][0] - box_mm[1][0], box_mm[2][1] - box_mm[1][1])
                        hole_dia = ((dist1 + dist2) / 2.0) * scale
                        sum_hole_dia_mm += hole_dia

                        center_mm = self.convert_pixels_to_mm([center_pix_x, center_pix_y], self.left_homography)
                        hole_centers_mm.append(center_mm)

                        hd_pass = (_PIN_HOLE_DIA_NOM - _PIN_HOLE_DIA_TOL <= hole_dia <= _PIN_HOLE_DIA_NOM + _PIN_HOLE_DIA_TOL)
                        dim_pass_flags.append(hd_pass)
                        measure_rows.append({
                            "parameter": f"Hole {hole_count} Dia ({_PIN_HOLE_DIA_NOM}mm)",
                            "measured":  round(hole_dia, 3),
                            "expected":  _PIN_HOLE_DIA_NOM,
                            "tolerance": _PIN_HOLE_DIA_TOL,
                            "unit":      "mm",
                            "pass":      hd_pass,
                        })
                        label = f"Hole {hole_count} Dia:{hole_dia:.2f}"
                    else:
                        px_dia = (rect[1][0] + rect[1][1]) / 2.0
                        label = f"Hole {hole_count} Dia:{px_dia:.1f}px"

                    draw_text_with_bg_opacity(
                        view, label, org=(int(box_pixels[0][0]) + 25, max(28, int(box_pixels[0][1]) + 5)),
                        font_scale=0.65, text_color=(0, 255, 0), bg_opacity=bg_opacity,
                    )

            if len(hole_centers_mm) == 2:
                if hole_centers_pixels[0][1] < hole_centers_pixels[1][1]:
                    top_hole_pix, bot_hole_pix = hole_centers_pixels[0], hole_centers_pixels[1]
                    top_hole_mm,  bot_hole_mm  = hole_centers_mm[0], hole_centers_mm[1]
                else:
                    top_hole_pix, bot_hole_pix = hole_centers_pixels[1], hole_centers_pixels[0]
                    top_hole_mm,  bot_hole_mm  = hole_centers_mm[1], hole_centers_mm[0]

                hole_dist_mm = (
                    math.hypot(bot_hole_mm[0] - top_hole_mm[0], bot_hole_mm[1] - top_hole_mm[1]) * scale
                ) + dist_offset

                dist_pass = (_PIN_HOLE_DIST_NOM - _PIN_HOLE_DIST_TOL <= hole_dist_mm <= _PIN_HOLE_DIST_NOM + _PIN_HOLE_DIST_TOL)
                dim_pass_flags.append(dist_pass)
                measure_rows.append({
                    "parameter": f"Hole-to-Hole Dist ({_PIN_HOLE_DIST_NOM}mm)",
                    "measured":  round(hole_dist_mm, 3),
                    "expected":  _PIN_HOLE_DIST_NOM,
                    "tolerance": _PIN_HOLE_DIST_TOL,
                    "unit":      "mm",
                    "pass":      dist_pass,
                })

                cv2.line(view, top_hole_pix, bot_hole_pix, (0, 255, 255), 2)
                mid_x = (top_hole_pix[0] + bot_hole_pix[0]) // 2
                mid_y = (top_hole_pix[1] + bot_hole_pix[1]) // 2
                draw_text_with_bg_opacity(
                    view, f"Dist: {hole_dist_mm:.2f} mm",
                    org=(mid_x + 15, max(28, mid_y)),
                    font_scale=0.65, text_color=(0, 255, 255), bg_opacity=bg_opacity,
                )

            if hole_count > 0 and self.left_homography is not None:
                draw_text_with_bg_opacity(
                    view, f"Sum Hole Dia: {sum_hole_dia_mm:.2f} mm",
                    org=(20, self.left_calib_h - 24),
                    font_scale=0.65, text_color=(0, 255, 140), bg_opacity=bg_opacity,
                )

        measure_status = "PASS" if (bool(dim_pass_flags) and all(dim_pass_flags)) else "FAIL"
        col = (0, 255, 0) if measure_status == "PASS" else (0, 0, 255)
        cv2.putText(view, f"MEASUREMENT: {measure_status}", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 2)

        defect_status = "pass" if not defects else "reject"
        return view, defects, measure_rows, measure_status, defect_status

    # =========================================================================
    # BLOCK 3: CAMERA_3 (RIGHT) — DUAL MODEL + RIGHT CALIBRATION (1431x1080)
    # =========================================================================
    def run_both_models_right(self, frame_bgr, scale_correction=0.9275, offsets=None, bg_opacity=0.80):
        offsets = offsets or _RIGHT_OFFSETS
        length_offset = float(offsets.get("length_mm", -20.0))
        width_offset  = float(offsets.get("width_mm",  -1.0))
        dist_offset   = float(offsets.get("dist_mm",   -20.0))
        scale = float(scale_correction)

        # Downscale cleanly using INTER_AREA (best quality for 4024x3036 -> 1431x1080)
        resized = cv2.resize(
            frame_bgr,
            (self.right_calib_w, self.right_calib_h),
            interpolation=cv2.INTER_AREA,
        )

        # Undistort using right_mtx directly (zero zoom-out shrinkage & no black borders)
        if self.right_mtx is not None and self.right_dist is not None:
            clean_undistorted = cv2.undistort(
                resized, self.right_mtx, self.right_dist, None, self.right_mtx
            )
        else:
            clean_undistorted = resized

        # Run BOTH AI models on clean undistorted image BEFORE drawing overlays
        dim_results = self.dim_model.predict(
            clean_undistorted,
            conf=self.conf_thresh,
            iou=self.iou_thresh,
            imgsz=self.imgsz,
            retina_masks=True,
            verbose=False,
        )
        view = clean_undistorted.copy()
        vis_items, defects = self._draw_visual_boxes(
            view, clean_undistorted, cam_label="RIGHT SIDE VIEW", bg_opacity=bg_opacity
        )

        # Draw center crosshair AFTER AI inference
        center_x, center_y = self.right_calib_w // 2, self.right_calib_h // 2
        cv2.line(view, (center_x, 0), (center_x, self.right_calib_h), (0, 0, 255), 1)
        cv2.line(view, (0, center_y), (self.right_calib_w, center_y), (0, 0, 255), 1)

        dim_items = []
        measure_rows = []
        dim_pass_flags = []
        sum_hole_dia_mm = 0.0
        hole_dist_mm = None

        if dim_results and len(dim_results) > 0 and dim_results[0].masks is not None:
            masks_xy   = dim_results[0].masks.xy
            masks_data = dim_results[0].masks.data
            classes    = dim_results[0].boxes.cls

            hole_centers_pixels = []
            hole_centers_mm     = []
            hole_count          = 0

            for i in range(len(masks_xy)):
                if len(masks_xy[i]) < 3:
                    continue

                cls_idx = int(classes[i])
                class_name = (
                    self.dim_names.get(cls_idx, str(cls_idx))
                    if isinstance(self.dim_names, dict)
                    else self.dim_names[cls_idx]
                )

                if "body" in class_name.lower():
                    # Clean binary mask with MORPH_OPEN to trim bottom floor glare leaks
                    if masks_data is not None and i < len(masks_data):
                        mask_bin = (masks_data[i].cpu().numpy() * 255).astype(np.uint8)
                        if mask_bin.shape[:2] != (self.right_calib_h, self.right_calib_w):
                            mask_bin = cv2.resize(
                                mask_bin,
                                (self.right_calib_w, self.right_calib_h),
                                interpolation=cv2.INTER_NEAREST,
                            )
                        clean_mask = cv2.morphologyEx(mask_bin, cv2.MORPH_OPEN, self.right_open_kernel)
                        contours, _ = cv2.findContours(clean_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                        if not contours:
                            continue
                        contour = max(contours, key=cv2.contourArea).astype(np.float32)
                    else:
                        contour = np.array(masks_xy[i], dtype=np.float32).reshape((-1, 1, 2))

                    cv2.polylines(view, [np.int32(contour)], True, (255, 0, 0), 2)

                    x, y, w, h = cv2.boundingRect(np.int32(contour))
                    cv2.rectangle(view, (x, y), (x + w, y + h), (0, 255, 0), 2)

                    if self.right_homography is not None:
                        tl_mm = self.convert_pixels_to_mm([x, y], self.right_homography)
                        tr_mm = self.convert_pixels_to_mm([x + w, y], self.right_homography)
                        bl_mm = self.convert_pixels_to_mm([x, y + h], self.right_homography)

                        length_mm = (math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1]) * scale) + length_offset
                        width_mm  = (math.hypot(tr_mm[0] - tl_mm[0], tr_mm[1] - tl_mm[1]) * scale) + width_offset

                        len_pass = (_PIN_BODY_LENGTH_NOM - _PIN_BODY_LENGTH_TOL <= length_mm <= _PIN_BODY_LENGTH_NOM + _PIN_BODY_LENGTH_TOL)
                        wid_pass = (_PIN_BODY_WIDTH_NOM - _PIN_BODY_WIDTH_TOL <= width_mm <= _PIN_BODY_WIDTH_NOM + _PIN_BODY_WIDTH_TOL)
                        dim_pass_flags += [len_pass, wid_pass]

                        measure_rows.append({
                            "parameter": f"Body Length ({_PIN_BODY_LENGTH_NOM}mm)",
                            "measured":  round(length_mm, 3),
                            "expected":  _PIN_BODY_LENGTH_NOM,
                            "tolerance": _PIN_BODY_LENGTH_TOL,
                            "unit":      "mm",
                            "pass":      len_pass,
                        })
                        measure_rows.append({
                            "parameter": f"Body Width ({_PIN_BODY_WIDTH_NOM}mm)",
                            "measured":  round(width_mm, 3),
                            "expected":  _PIN_BODY_WIDTH_NOM,
                            "tolerance": _PIN_BODY_WIDTH_TOL,
                            "unit":      "mm",
                            "pass":      wid_pass,
                        })
                        label = f"Body L:{length_mm:.2f} W:{width_mm:.2f}"
                    else:
                        label = f"Body W:{w}px H:{h}px"

                    draw_text_with_bg_opacity(
                        view, label, org=(x + 20, max(28, y - 10)),
                        font_scale=0.65, text_color=(0, 255, 0), bg_opacity=bg_opacity,
                    )
                else:
                    # Holes: keep raw polygon so tiny holes are not eroded
                    contour = np.array(masks_xy[i], dtype=np.float32).reshape((-1, 1, 2))
                    cv2.polylines(view, [np.int32(contour)], True, (255, 0, 0), 2)

                    rect = cv2.minAreaRect(contour)
                    box_pixels = cv2.boxPoints(rect)
                    hole_count += 1

                    center_pix_x, center_pix_y = int(rect[0][0]), int(rect[0][1])
                    hole_centers_pixels.append((center_pix_x, center_pix_y))

                    cv2.drawContours(view, [np.int32(box_pixels)], 0, (0, 255, 0), 2)
                    cv2.circle(view, (center_pix_x, center_pix_y), 3, (0, 255, 255), -1)

                    if self.right_homography is not None:
                        points_to_transform = np.array([box_pixels], dtype=np.float32)
                        box_mm = cv2.perspectiveTransform(points_to_transform, self.right_homography)[0]

                        dist1 = math.hypot(box_mm[1][0] - box_mm[0][0], box_mm[1][1] - box_mm[0][1])
                        dist2 = math.hypot(box_mm[2][0] - box_mm[1][0], box_mm[2][1] - box_mm[1][1])
                        hole_dia = ((dist1 + dist2) / 2.0) * scale
                        sum_hole_dia_mm += hole_dia

                        center_mm = self.convert_pixels_to_mm([center_pix_x, center_pix_y], self.right_homography)
                        hole_centers_mm.append(center_mm)

                        hd_pass = (_PIN_HOLE_DIA_NOM - _PIN_HOLE_DIA_TOL <= hole_dia <= _PIN_HOLE_DIA_NOM + _PIN_HOLE_DIA_TOL)
                        dim_pass_flags.append(hd_pass)
                        measure_rows.append({
                            "parameter": f"Hole {hole_count} Dia ({_PIN_HOLE_DIA_NOM}mm)",
                            "measured":  round(hole_dia, 3),
                            "expected":  _PIN_HOLE_DIA_NOM,
                            "tolerance": _PIN_HOLE_DIA_TOL,
                            "unit":      "mm",
                            "pass":      hd_pass,
                        })
                        label = f"Hole {hole_count} Dia:{hole_dia:.2f}"
                    else:
                        px_dia = (rect[1][0] + rect[1][1]) / 2.0
                        label = f"Hole {hole_count} Dia:{px_dia:.1f}px"

                    draw_text_with_bg_opacity(
                        view, label, org=(int(box_pixels[0][0]) + 25, max(28, int(box_pixels[0][1]) + 5)),
                        font_scale=0.65, text_color=(0, 255, 0), bg_opacity=bg_opacity,
                    )

            if len(hole_centers_mm) == 2:
                if hole_centers_pixels[0][1] < hole_centers_pixels[1][1]:
                    top_hole_pix, bot_hole_pix = hole_centers_pixels[0], hole_centers_pixels[1]
                    top_hole_mm,  bot_hole_mm  = hole_centers_mm[0], hole_centers_mm[1]
                else:
                    top_hole_pix, bot_hole_pix = hole_centers_pixels[1], hole_centers_pixels[0]
                    top_hole_mm,  bot_hole_mm  = hole_centers_mm[1], hole_centers_mm[0]

                hole_dist_mm = (
                    math.hypot(bot_hole_mm[0] - top_hole_mm[0], bot_hole_mm[1] - top_hole_mm[1]) * scale
                ) + dist_offset

                dist_pass = (_PIN_HOLE_DIST_NOM - _PIN_HOLE_DIST_TOL <= hole_dist_mm <= _PIN_HOLE_DIST_NOM + _PIN_HOLE_DIST_TOL)
                dim_pass_flags.append(dist_pass)
                measure_rows.append({
                    "parameter": f"Hole-to-Hole Dist ({_PIN_HOLE_DIST_NOM}mm)",
                    "measured":  round(hole_dist_mm, 3),
                    "expected":  _PIN_HOLE_DIST_NOM,
                    "tolerance": _PIN_HOLE_DIST_TOL,
                    "unit":      "mm",
                    "pass":      dist_pass,
                })

                cv2.line(view, top_hole_pix, bot_hole_pix, (0, 255, 255), 2)
                mid_x = (top_hole_pix[0] + bot_hole_pix[0]) // 2
                mid_y = (top_hole_pix[1] + bot_hole_pix[1]) // 2
                draw_text_with_bg_opacity(
                    view, f"Dist: {hole_dist_mm:.2f} mm",
                    org=(mid_x + 15, max(28, mid_y)),
                    font_scale=0.65, text_color=(0, 255, 255), bg_opacity=bg_opacity,
                )

            if hole_count > 0 and self.right_homography is not None:
                draw_text_with_bg_opacity(
                    view, f"Sum Hole Dia: {sum_hole_dia_mm:.2f} mm",
                    org=(20, self.right_calib_h - 24),
                    font_scale=0.65, text_color=(0, 255, 140), bg_opacity=bg_opacity,
                )

        measure_status = "PASS" if (bool(dim_pass_flags) and all(dim_pass_flags)) else "FAIL"
        col = (0, 255, 0) if measure_status == "PASS" else (0, 0, 255)
        cv2.putText(view, f"MEASUREMENT: {measure_status}", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 2)

        defect_status = "pass" if not defects else "reject"
        return view, defects, measure_rows, measure_status, defect_status


# ── Singleton holder ──────────────────────────────────────────────────────────

class _EngineHolder:
    _instance = None

    @classmethod
    def get(cls) -> "DualModelEngine":
        if cls._instance is None:
            cls._instance = DualModelEngine()
        return cls._instance


# ── Public API (called by part_runners.py) ────────────────────────────────────

def pin1510_run_measurement(
    top: "np.ndarray | None",
    side: "np.ndarray | None",
    right: "np.ndarray | None" = None,
) -> dict:
    """
    Dimensional measurement analysis for Pin 1510 across all 3 cameras:
    - TOP   camera (CAM 1) -> visual only (best.pt)
    - LEFT  camera (CAM 2) -> dual model, left calibration (1291x1080), scale=1.0, offsets={0,0,0}
    - RIGHT camera (CAM 3) -> dual model, right calibration (1431x1080), scale=0.9275, offsets={-20,-1,-20}
    """
    engine = _EngineHolder.get()
    rows = []
    overall_pass_flags = []

    # TOP Camera (Visual only)
    if top is not None:
        top_ann, _, _ = engine.run_visual_only(top)
        top_view = cv2.resize(top_ann, (640, 480))
        cv2.putText(top_view, "TOP VIEW (Visual Defect)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 230, 100), 2)
    else:
        top_view = np.zeros((480, 640, 3), dtype=np.uint8)
        cv2.putText(top_view, "TOP VIEW (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)

    # LEFT Camera (CAM 2)
    if side is not None:
        s_ann, _, s_rows, s_mstatus, _ = engine.run_both_models_left(
            side, scale_correction=1.0, offsets=_LEFT_OFFSETS
        )
        side_view = cv2.resize(s_ann, (640, 480))
        rows += [dict(r, **{"source": "LEFT"}) for r in s_rows]
        overall_pass_flags.append(s_mstatus == "PASS")
    else:
        side_view = np.zeros((480, 640, 3), dtype=np.uint8)
        cv2.putText(side_view, "LEFT SIDE (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)

    # RIGHT Camera (CAM 3)
    right_view = None
    if right is not None:
        r_ann, _, r_rows, r_mstatus, _ = engine.run_both_models_right(
            right, scale_correction=0.9275, offsets=_RIGHT_OFFSETS
        )
        right_view = cv2.resize(r_ann, (640, 480))
        rows += [dict(r, **{"source": "RIGHT"}) for r in r_rows]
        overall_pass_flags.append(r_mstatus == "PASS")

    overall = "PASS" if (bool(overall_pass_flags) and all(overall_pass_flags)) else "FAIL"

    # Retain all measurement rows (keyed by parameter + source)
    seen = {}
    deduped = []
    for row in rows:
        key = row["parameter"] + "_" + row.get("source", "")
        if key not in seen:
            seen[key] = True
            deduped.append(row)

    result = {
        "status":             overall,
        "measurements":       deduped,
        "top_annotated_b64":  _frame_to_b64(top_view),
        "side_annotated_b64": _frame_to_b64(side_view),
    }
    if right_view is not None:
        result["right_annotated_b64"] = _frame_to_b64(right_view)
    return result


def pin1510_run_inspection(
    top: "np.ndarray | None",
    side: "np.ndarray | None",
    right: "np.ndarray | None" = None,
) -> dict:
    """
    Surface defect inspection for Pin 1510 across all 3 cameras:
    - TOP   camera (CAM 1) -> best.pt visual
    - LEFT  camera (CAM 2) -> best.pt visual
    - RIGHT camera (CAM 3) -> best.pt visual
    """
    engine = _EngineHolder.get()

    all_defects = []
    top_b64 = side_b64 = right_b64 = ""
    top_conf = side_conf = right_conf = 0.0

    # TOP Camera
    if top is not None:
        t_ann, t_defects, _ = engine.run_visual_only(top)
        t_disp = cv2.resize(t_ann, (640, 480))
        t_label = f"INSPECT: {'NO DEFECTS' if not t_defects else str(len(t_defects))+' DEFECT(S)'}"
        t_col   = (0, 255, 0) if not t_defects else (0, 0, 255)
        cv2.putText(t_disp, t_label, (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, t_col, 2)
        top_b64 = _frame_to_b64(t_disp)
        all_defects += t_defects
        top_conf = max((d["confidence"] for d in t_defects), default=0.0)
    else:
        blank = np.zeros((480, 640, 3), dtype=np.uint8)
        cv2.putText(blank, "TOP VIEW (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)
        top_b64 = _frame_to_b64(blank)

    # LEFT Camera
    if side is not None:
        s_ann, s_defects, _, _, _ = engine.run_both_models_left(
            side, scale_correction=1.0, offsets=_LEFT_OFFSETS
        )
        s_disp = cv2.resize(s_ann, (640, 480))
        s_label = f"INSPECT: {'NO DEFECTS' if not s_defects else str(len(s_defects))+' DEFECT(S)'}"
        s_col   = (0, 255, 0) if not s_defects else (0, 0, 255)
        cv2.putText(s_disp, s_label, (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, s_col, 2)
        side_b64 = _frame_to_b64(s_disp)
        all_defects += s_defects
        side_conf = max((d["confidence"] for d in s_defects), default=0.0)
    else:
        blank = np.zeros((480, 640, 3), dtype=np.uint8)
        cv2.putText(blank, "LEFT SIDE (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)
        side_b64 = _frame_to_b64(blank)

    # RIGHT Camera
    if right is not None:
        r_ann, r_defects, _, _, _ = engine.run_both_models_right(
            right, scale_correction=0.9275, offsets=_RIGHT_OFFSETS
        )
        r_disp = cv2.resize(r_ann, (640, 480))
        r_label = f"INSPECT: {'NO DEFECTS' if not r_defects else str(len(r_defects))+' DEFECT(S)'}"
        r_col   = (0, 255, 0) if not r_defects else (0, 0, 255)
        cv2.putText(r_disp, r_label, (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, r_col, 2)
        right_b64 = _frame_to_b64(r_disp)
        all_defects += r_defects
        right_conf = max((d["confidence"] for d in r_defects), default=0.0)
    else:
        blank = np.zeros((480, 640, 3), dtype=np.uint8)
        cv2.putText(blank, "RIGHT SIDE (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)
        right_b64 = _frame_to_b64(blank)

    active_confs = [c for c in (top_conf, side_conf, right_conf) if c > 0.0]
    avg_conf = round(sum(active_confs) / len(active_confs), 3) if active_confs else 0.0
    status   = "pass" if not all_defects else "reject"

    return {
        "status":              status,
        "part_detected":       True,
        "defects":             all_defects,
        "model_accuracy":      {"top_conf": top_conf, "side_conf": side_conf, "right_conf": right_conf, "avg_conf": avg_conf},
        "top_annotated_b64":   top_b64,
        "side_annotated_b64":  side_b64,
        "right_annotated_b64": right_b64,
    }


def _frame_to_b64(frame: np.ndarray) -> str:
    import base64
    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return base64.b64encode(buf).decode()
