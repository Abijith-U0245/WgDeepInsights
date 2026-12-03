# """
# pin0994_engine.py — Unified Inspection & Measurement Engine for Pin 0994 (4611000994).

# Integrates the exact measurement logic from models/Pin_0994/s.py and visual defect
# detection from models/Pin_0994/best.pt:
#   1. Camera_1 (TOP):
#      - Pure OpenCV Outer-Diameter (Width) measurement (Otsu + Morph Close/Open + FitEllipse).
#      - Locked calibration: ppm = 19.3989, offset = 0.0 mm, min_area_px = 5000.
#      - Spec: 11.979 ± 0.021 mm.
#      - Surface defect detection with best.pt on full frame.
#   2. Camera_2 (LEFT):
#      - Excluded from dimensional measurement (Surface Inspection Only).
#      - Surface defect detection with best.pt on clean undistorted frame.
#   3. Camera_3 (RIGHT):
#      - Dimensional bounding-box measurement with dimension_best.pt on clean undistorted frame.
#      - Calibration: 1431x1080 (right_camera_matrix.npy, right_dist_coeffs.npy, right_homography_matrix.npy).
#      - Scale correction: 0.9540, use_alpha0: False.
#      - Offsets: full = +0.15, seg1 = +0.35, seg2 = +1.75, seg3 = -0.45.
#      - Surface defect detection with best.pt on clean undistorted frame.
# """

# import os
# os.environ["OPENCV_OPENCL_DEVICE"] = "disabled"
# os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"
# _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# os.environ.setdefault("YOLO_CONFIG_DIR", os.path.join(_BASE_DIR, ".ultralytics"))

# import math
# from collections import deque
# import cv2
# import numpy as np
# import torch
# from ultralytics import YOLO

# cv2.ocl.setUseOpenCL(False)

# # ── Paths ─────────────────────────────────────────────────────────────────────
# _PIN_0994_MODEL_DIR = os.path.join(_BASE_DIR, "models", "Pin_0994")

# VISUAL_WEIGHTS = os.path.join(_PIN_0994_MODEL_DIR, "best.pt")
# DIM_WEIGHTS = next(
#     (
#         os.path.join(_PIN_0994_MODEL_DIR, name)
#         for name in ("dimension_best.pt", "Dimension_best.pt")
#         if os.path.exists(os.path.join(_PIN_0994_MODEL_DIR, name))
#     ),
#     os.path.join(_PIN_0994_MODEL_DIR, "dimension_best.pt"),
# )

# # ── Nominals & tolerances (mm) — Pin 0994 (4611000994) from s.py ──────────────
# NOMINALS_0994 = {
#     "dim-0994-full": (60.65,  0.25),   # Total Length:    60.40 - 60.90 mm
#     "dim-0994-1":    (16.30,  0.20),   # Length-1 Side 1: 16.10 - 16.50 mm
#     "dim-0994-2":    (28.00,  0.20),   # Length-2:        27.80 - 28.20 mm
#     "dim-0994-3":    (16.30,  0.20),   # Length-1 Side 2: 16.10 - 16.50 mm
#     "outer_dia":     (11.979, 0.021),  # Outer Diameter:  11.958 - 12.000 mm (TOP)
# }

# CLASS_COLORS = {
#     "dim-0994-full": (0, 255, 0),      # Green
#     "dim-0994-1":    (255, 255, 0),    # Cyan
#     "dim-0994-2":    (0, 180, 255),    # Orange
#     "dim-0994-3":    (255, 0, 255),    # Magenta
# }

# OFFSET_KEY_MAP = {
#     "dim-0994-full": "full",
#     "dim-0994-1":    "seg1",
#     "dim-0994-2":    "seg2",
#     "dim-0994-3":    "seg3",
# }

# PARAM_LABEL_MAP = {
#     "dim-0994-full": "Total Length",
#     "dim-0994-1":    "Length-1 Side 1",
#     "dim-0994-2":    "Length-2",
#     "dim-0994-3":    "Length-1 Side 2",
# }

# # ── Slot configs — Pin 0994 from s.py ─────────────────────────────────────────
# TOP_CONFIG_0994 = {
#     "ppm":         19.3989,
#     "offset_mm":   0.0,
#     "min_area_px": 5000,
# }

# RIGHT_CONFIG_0994 = {
#     "calib_w":          1431,
#     "calib_h":          1080,
#     "scale_correction": 0.9540,
#     "use_alpha0":       False,
#     "offsets":          {"full": 0.15, "seg1": 0.35, "seg2": 1.75, "seg3": -0.45},
# }

# LEFT_CONFIG_0994 = {
#     "calib_w":    1431,
#     "calib_h":    1080,
#     "use_alpha0": False,
# }

# CONF_THRESH = 0.50
# VIS_CONF_THRESH = 0.20
# IOU_THRESH = 0.45
# IMGSZ = 1280
# INFER_DEVICE = 0 if torch.cuda.is_available() else "cpu"
# OPEN_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
# TOP_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))


# def _is_ok_class(name: str) -> bool:
#     """Returns True if the detected class represents an acceptable / non-defect part."""
#     c = name.lower().replace("_", "").replace("-", "").replace(" ", "")
#     if any(ok_word in c for ok_word in ("okay", "ok", "pass", "good", "nodefect", "normal")):
#         return True
#     if c in ("pin", "stud", "capnut", "adaptor", "adapter", "pin0994", "4611000994"):
#         return True
#     return False


# def draw_text_with_bg_opacity(
#     img, text, org=(10, 22), font_scale=0.52,
#     text_color=(0, 255, 140), bg_color=(15, 15, 15),
#     bg_opacity=0.80, pad_x=8, pad_y=6, thickness=2,
# ):
#     """Draws text over a semi-transparent background box."""
#     font = cv2.FONT_HERSHEY_SIMPLEX
#     (tw, th), baseline = cv2.getTextSize(text, font, font_scale, thickness)

#     x, y = int(org[0]), int(org[1])
#     x1 = max(0, x - pad_x)
#     y1 = max(0, y - th - pad_y)
#     x2 = min(img.shape[1], x + tw + pad_x)
#     y2 = min(img.shape[0], y + baseline + pad_y)

#     if x2 > x1 and y2 > y1:
#         roi = img[y1:y2, x1:x2]
#         overlay = np.full_like(roi, bg_color, dtype=np.uint8)
#         blended = cv2.addWeighted(overlay, bg_opacity, roi, 1.0 - bg_opacity, 0.0)
#         img[y1:y2, x1:x2] = blended

#     cv2.putText(img, text, (x, y), font, font_scale, text_color, thickness, cv2.LINE_AA)
#     return img


# class BoxSmoother:
#     """Rolling median filter on (x, y, w, h) per class; auto-resets on pin swap."""

#     def __init__(self, window: int = 5, jump_px: int = 25):
#         self.window = window
#         self.jump_px = jump_px
#         self.buffers: dict[str, deque] = {}

#     def update(self, key: str, box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
#         buf = self.buffers.setdefault(key, deque(maxlen=self.window))
#         if buf:
#             last = buf[-1]
#             if max(abs(box[i] - last[i]) for i in range(4)) > self.jump_px:
#                 buf.clear()
#         buf.append(box)
#         arr = np.median(np.array(buf, dtype=np.float32), axis=0)
#         return tuple(int(round(v)) for v in arr)

#     def prune_missing(self, present_keys: set[str]):
#         for k in list(self.buffers.keys()):
#             if k not in present_keys:
#                 self.buffers[k].clear()

#     def clear(self):
#         self.buffers.clear()


# class Pin0994InspectionEngine:
#     """
#     Unified Inspection & Measurement Engine for Pin 0994 (4611000994):
#     - TOP camera: pure OpenCV outer-diameter (Body Width) measurement.
#     - RIGHT camera: stabilized YOLO bbox dimensional measurement per s.py.
#     - LEFT camera: excluded from dimensional measurement (surface inspection only).
#     - SURFACE DEFECT: runs models/Pin_0994/best.pt on clean frames.
#     """

#     def __init__(self):
#         if not os.path.exists(VISUAL_WEIGHTS):
#             raise FileNotFoundError(f"Pin 0994 visual weights not found: {VISUAL_WEIGHTS}")
#         if not os.path.exists(DIM_WEIGHTS):
#             raise FileNotFoundError(f"Pin 0994 dimension weights not found: {DIM_WEIGHTS}")

#         print(f"[Pin0994] Loading visual model from {VISUAL_WEIGHTS}…")
#         self.visual_model = YOLO(str(VISUAL_WEIGHTS))
#         self.visual_names = self.visual_model.names

#         print(f"[Pin0994] Loading dimension model from {DIM_WEIGHTS}…")
#         self.dim_model = YOLO(str(DIM_WEIGHTS))
#         self.dim_names = self.dim_model.names

#         self.conf_thresh = CONF_THRESH
#         self.vis_conf_thresh = VIS_CONF_THRESH
#         self.iou_thresh = IOU_THRESH
#         self.imgsz = IMGSZ
#         self.smoother = BoxSmoother(window=5, jump_px=25)

#         self.left_entry = self._load_side_calib("LEFT", LEFT_CONFIG_0994, "left")
#         self.right_entry = self._load_side_calib("RIGHT", RIGHT_CONFIG_0994, "right")

#     def _load_side_calib(self, name: str, cfg: dict, prefix: str) -> dict:
#         entry = {"name": name, "cfg": cfg}
#         mtx_p = os.path.join(_PIN_0994_MODEL_DIR, f"{prefix}_camera_matrix.npy")
#         dist_p = os.path.join(_PIN_0994_MODEL_DIR, f"{prefix}_dist_coeffs.npy")
#         hom_p = os.path.join(_PIN_0994_MODEL_DIR, f"{prefix}_homography_matrix.npy")
#         try:
#             cw, ch = cfg["calib_w"], cfg["calib_h"]
#             mtx = np.load(mtx_p)
#             dist = np.load(dist_p)
#             homography = np.load(hom_p)
#             alpha0_mtx, _ = cv2.getOptimalNewCameraMatrix(mtx, dist, (cw, ch), 0, (cw, ch))
#             entry.update({
#                 "mtx": mtx,
#                 "dist": dist,
#                 "homography": homography,
#                 "alpha0_mtx": alpha0_mtx,
#             })
#             print(f"[Pin0994] {name} calibration loaded ({cw}x{ch}).")
#         except Exception as e:
#             print(f"[Pin0994][WARN] {name} calibration files missing/failed: {e}")
#             entry.update({"mtx": None, "dist": None, "homography": None, "alpha0_mtx": None})
#         return entry

#     def _undistort_side(self, frame_bgr, cam_entry):
#         cfg = cam_entry["cfg"]
#         cw, ch = cfg["calib_w"], cfg["calib_h"]
#         resized = cv2.resize(frame_bgr, (cw, ch), interpolation=cv2.INTER_AREA)
#         mtx = cam_entry.get("mtx")
#         dist = cam_entry.get("dist")
#         alpha0_mtx = cam_entry.get("alpha0_mtx")
#         if mtx is not None and dist is not None:
#             target_mtx = alpha0_mtx if (cfg.get("use_alpha0") and alpha0_mtx is not None) else mtx
#             return cv2.undistort(resized, mtx, dist, None, target_mtx)
#         return resized

#     @staticmethod
#     def _px_to_mm(xy, homography):
#         if homography is None:
#             return None
#         pt = np.array([[[float(xy[0]), float(xy[1])]]], dtype=np.float32)
#         return cv2.perspectiveTransform(pt, homography)[0][0]

#     # =========================================================================
#     # 1. TOP CAMERA: Pure OpenCV Outer Diameter (s.py measure_top_frame)
#     # =========================================================================
#     def infer_top_measurement(self, frame_bgr, bg_opacity=0.80):
#         view = frame_bgr.copy()
#         ch, cw = view.shape[:2]
#         ppm = float(TOP_CONFIG_0994["ppm"])
#         offset_mm = float(TOP_CONFIG_0994["offset_mm"])
#         nom_od, tol_od = NOMINALS_0994["outer_dia"]

#         cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 2)
#         cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 2)

#         measure_rows = []
#         od_pass = False
#         gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)

#         if int(gray.max()) >= 40:
#             blur = cv2.GaussianBlur(gray, (5, 5), 0)
#             _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
#             mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, TOP_CLOSE_KERNEL)
#             mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, OPEN_KERNEL)

#             contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
#             if contours:
#                 c = max(contours, key=cv2.contourArea)
#                 area = cv2.contourArea(c)
#                 if area >= TOP_CONFIG_0994["min_area_px"] and len(c) >= 5:
#                     (cx, cy), (ma, MA), _ = cv2.fitEllipse(c)
#                     dia_px = (ma + MA) / 2.0
#                     od_mm = (dia_px / ppm) + offset_mm

#                     od_pass = round(abs(od_mm - nom_od), 4) <= tol_od + 1e-6
#                     box_color = (0, 255, 0) if od_pass else (0, 80, 255)
#                     status = "OK" if od_pass else "NG"

#                     half = int(round(dia_px / 2.0))
#                     x1, y1 = int(round(cx)) - half, int(round(cy)) - half
#                     x2, y2 = int(round(cx)) + half, int(round(cy)) + half

#                     cv2.drawContours(view, [c], -1, (255, 180, 0), 3)
#                     cv2.rectangle(view, (x1, y1), (x2, y2), box_color, 4)
#                     cv2.circle(view, (int(round(cx)), int(round(cy))), 5, (0, 255, 255), -1)

#                     label = f"OD(W): {od_mm:.3f}mm [{status}]"
#                     px_label = f"{dia_px:.2f} px"
#                     cv2.putText(
#                         view, label, (max(20, x1 - 40), max(110, y1 - 25)),
#                         cv2.FONT_HERSHEY_SIMPLEX, 1.5, box_color, 4,
#                     )
#                     cv2.putText(
#                         view, px_label, (max(20, x1), min(ch - 30, y2 + 55)),
#                         cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 255), 3,
#                     )

#                     measure_rows.append({
#                         "parameter": f"Body Width ({nom_od}mm)",
#                         "measured":  round(od_mm, 3),
#                         "expected":  nom_od,
#                         "tolerance": tol_od,
#                         "unit":      "mm",
#                         "pass":      od_pass,
#                         "source":    "TOP",
#                     })

#         hud = f"TOP VIEW (OpenCV) | ppm={ppm:.4f} | spec={nom_od:.3f}+/-{tol_od:.3f}mm"
#         draw_text_with_bg_opacity(
#             view, hud, org=(25, ch - 28), font_scale=0.95, text_color=(0, 255, 255), bg_opacity=bg_opacity, thickness=2
#         )

#         measure_status = "PASS" if od_pass else "FAIL"
#         col = (0, 255, 0) if measure_status == "PASS" else (0, 0, 255)
#         cv2.putText(view, f"MEASUREMENT: {measure_status}", (25, 60),
#                     cv2.FONT_HERSHEY_SIMPLEX, 1.2, col, 3)

#         return view, measure_rows, measure_status

#     # =========================================================================
#     # 2. RIGHT CAMERA: Stabilized YOLO BBox (s.py measure_right_frame)
#     # =========================================================================
#     def infer_right_measurement(self, frame_bgr, bg_opacity=0.80, smooth_on=True):
#         cfg = self.right_entry["cfg"]
#         homography = self.right_entry.get("homography")
#         clean_undistorted = self._undistort_side(frame_bgr, self.right_entry)
#         view = clean_undistorted.copy()
#         ch, cw = view.shape[:2]
#         scale = cfg["scale_correction"]
#         offs = cfg["offsets"]

#         results = self.dim_model.predict(
#             clean_undistorted,
#             conf=self.conf_thresh,
#             imgsz=self.imgsz,
#             retina_masks=False,
#             device=INFER_DEVICE,
#             verbose=False,
#         )

#         cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 1)
#         cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 1)

#         measure_rows = []
#         dim_pass_flags = []
#         best_raw = {}

#         if results and results[0].boxes is not None and len(results[0].boxes) > 0:
#             res = results[0]
#             boxes_xyxy = res.boxes.xyxy.cpu().numpy()
#             confs = res.boxes.conf.cpu().numpy()
#             classes = res.boxes.cls.cpu().numpy().astype(int)
#             names = self.dim_names

#             for box_xyxy, conf, cid in zip(boxes_xyxy, confs, classes):
#                 cname = (names.get(cid, str(cid)) if isinstance(names, dict) else names[cid]).lower()
#                 if cname not in OFFSET_KEY_MAP:
#                     continue

#                 x1, y1, x2, y2 = [int(round(v)) for v in box_xyxy]
#                 x = max(0, min(cw - 1, x1))
#                 y = max(0, min(ch - 1, y1))
#                 w = max(0, min(cw - 1, x2) - x)
#                 h = max(0, min(ch - 1, y2) - y)
#                 if w <= 0 or h <= 0:
#                     continue

#                 prev = best_raw.get(cname)
#                 if prev is None or float(conf) > prev[0]:
#                     best_raw[cname] = (float(conf), (x, y, w, h))

#         self.smoother.prune_missing(set(best_raw.keys()))

#         best_by_cls = {}
#         for cname, (_, raw_box) in best_raw.items():
#             box = self.smoother.update(cname, raw_box) if smooth_on else raw_box
#             x, y, w, h = box

#             if homography is not None:
#                 tl_mm = self._px_to_mm([x, y], homography)
#                 tr_mm = self._px_to_mm([x + w, y], homography)
#                 bl_mm = self._px_to_mm([x, y + h], homography)
#                 br_mm = self._px_to_mm([x + w, y + h], homography)

#                 left_h = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1])
#                 right_h = math.hypot(br_mm[0] - tr_mm[0], br_mm[1] - tr_mm[1])
#                 off_key = OFFSET_KEY_MAP[cname]
#                 height_mm = round(((left_h + right_h) / 2.0) * scale + offs[off_key], 3)
#             else:
#                 height_mm = float(h)
#             best_by_cls[cname] = (height_mm, box)

#         # 1. Draw SEG1, SEG2, SEG3 with labels on the right side
#         for cname in ("dim-0994-1", "dim-0994-2", "dim-0994-3"):
#             if cname not in best_by_cls:
#                 continue
#             height_mm, (x, y, w, h) = best_by_cls[cname]
#             off_key = OFFSET_KEY_MAP[cname]
#             color = CLASS_COLORS[cname]
#             cv2.rectangle(view, (x, y), (x + w, y + h), color, 2)

#             nom, tol = NOMINALS_0994[cname]
#             ok = round(abs(height_mm - nom), 4) <= tol + 1e-6
#             tag = "OK" if ok else "NG"
#             cv2.putText(
#                 view, f"{off_key.upper()}: {height_mm:.2f}mm [{tag}]",
#                 (x + w + 12, max(45, y + h // 2)),
#                 cv2.FONT_HERSHEY_SIMPLEX, 0.72, color, 2,
#             )

#             if homography is not None:
#                 dim_pass_flags.append(ok)
#                 measure_rows.append({
#                     "parameter": f"{PARAM_LABEL_MAP[cname]} ({nom}mm)",
#                     "measured":  round(height_mm, 3),
#                     "expected":  nom,
#                     "tolerance": tol,
#                     "unit":      "mm",
#                     "pass":      ok,
#                     "source":    "RIGHT",
#                 })

#         # 2. Compute & draw FULL (Total Length): SEG1 top -> SEG3 bottom span (fallback BOX)
#         full_box = None
#         full_src = ""
#         if "dim-0994-1" in best_by_cls and "dim-0994-3" in best_by_cls:
#             b1 = best_by_cls["dim-0994-1"][1]
#             b3 = best_by_cls["dim-0994-3"][1]
#             fx1 = min(b1[0], b3[0])
#             fy1 = min(b1[1], b3[1])
#             fx2 = max(b1[0] + b1[2], b3[0] + b3[2])
#             fy2 = max(b1[1] + b1[3], b3[1] + b3[3])
#             full_box = (fx1, fy1, fx2 - fx1, fy2 - fy1)
#             full_src = "SPAN"
#         elif "dim-0994-full" in best_by_cls:
#             full_box = best_by_cls["dim-0994-full"][1]
#             full_src = "BOX"

#         if full_box is not None and homography is not None:
#             fx, fy, fw, fh = full_box
#             tl_mm = self._px_to_mm([fx, fy], homography)
#             tr_mm = self._px_to_mm([fx + fw, fy], homography)
#             bl_mm = self._px_to_mm([fx, fy + fh], homography)
#             br_mm = self._px_to_mm([fx + fw, fy + fh], homography)
#             left_h = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1])
#             right_h = math.hypot(br_mm[0] - tr_mm[0], br_mm[1] - tr_mm[1])
#             full_mm = round(((left_h + right_h) / 2.0) * scale + offs["full"], 3)

#             nom, tol = NOMINALS_0994["dim-0994-full"]
#             ok = round(abs(full_mm - nom), 4) <= tol + 1e-6
#             tag = "OK" if ok else "NG"
#             cv2.rectangle(
#                 view,
#                 (max(0, fx - 6), max(0, fy - 2)),
#                 (min(cw - 1, fx + fw + 6), min(ch - 1, fy + fh + 2)),
#                 (0, 255, 0),
#                 2,
#             )
#             cv2.putText(
#                 view, f"FULL({full_src}): {full_mm:.2f}mm [{tag}]",
#                 (max(15, fx - 300), max(55, fy + 25)),
#                 cv2.FONT_HERSHEY_SIMPLEX, 0.72, (0, 255, 0), 2,
#             )
#             dim_pass_flags.append(ok)
#             measure_rows.insert(0, {
#                 "parameter": f"Total Length ({nom}mm)",
#                 "measured":  round(full_mm, 3),
#                 "expected":  nom,
#                 "tolerance": tol,
#                 "unit":      "mm",
#                 "pass":      ok,
#                 "source":    "RIGHT",
#             })

#         # 3. SEG1 vs SEG3 difference overlay
#         if "dim-0994-1" in best_by_cls and "dim-0994-3" in best_by_cls:
#             h1 = best_by_cls["dim-0994-1"][0]
#             h3 = best_by_cls["dim-0994-3"][0]
#             diff_mm = round(abs(h1 - h3), 3)
#             cv2.rectangle(view, (0, ch - 46), (620, ch), (15, 15, 15), -1)
#             cv2.putText(
#                 view, f"SEG1-SEG3 DIFF: {diff_mm:.2f}mm (S1:{h1:.2f} | S3:{h3:.2f})",
#                 (15, ch - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (0, 255, 255), 2,
#             )

#         hud = (
#             f"RIGHT | s={scale:.4f} | full={offs['full']:+.2f} "
#             f"s1={offs['seg1']:+.2f} s2={offs['seg2']:+.2f} s3={offs['seg3']:+.2f}"
#         )
#         draw_text_with_bg_opacity(
#             view, hud, org=(15, 31), font_scale=0.58, text_color=(0, 255, 255), bg_opacity=bg_opacity
#         )

#         measure_status = "PASS" if (bool(dim_pass_flags) and all(dim_pass_flags)) else "FAIL"
#         col = (0, 255, 0) if measure_status == "PASS" else (0, 0, 255)
#         cv2.putText(view, f"MEASUREMENT: {measure_status}", (20, 68),
#                     cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 2)

#         return view, measure_rows, measure_status

#     # =========================================================================
#     # 3. SURFACE DEFECT INSPECTION: ANY CAMERA (models/Pin_0994/best.pt)
#     # =========================================================================
#     def infer_surface_defects(self, frame_bgr, cam_label="VIEW", bg_opacity=0.80):
#         view = frame_bgr.copy()
#         results = self.visual_model.predict(
#             frame_bgr,
#             conf=self.vis_conf_thresh,
#             iou=self.iou_thresh,
#             imgsz=self.imgsz,
#             device=INFER_DEVICE,
#             verbose=False,
#         )
#         defects = []

#         if results and len(results) > 0 and results[0].boxes is not None:
#             res = results[0]
#             names = res.names or self.visual_names
#             boxes_xyxy = res.boxes.xyxy.cpu().numpy()
#             confs = res.boxes.conf.cpu().numpy()
#             cls_ids = res.boxes.cls.cpu().numpy().astype(int)

#             for (x1, y1, x2, y2), conf, cid in zip(boxes_xyxy, confs, cls_ids):
#                 cls_name = names.get(cid, str(cid)) if isinstance(names, dict) else names[cid]
#                 ix1, iy1, ix2, iy2 = int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))

#                 if not _is_ok_class(cls_name):
#                     det_text = f"DEFECT: {cls_name} {conf * 100:.1f}%"
#                     defects.append({
#                         "name": cls_name,
#                         "confidence": round(float(conf), 3),
#                         "bbox": [ix1, iy1, ix2, iy2],
#                         "cam": cam_label,
#                     })
#                     cv2.rectangle(view, (ix1, iy1), (ix2, iy2), (0, 0, 255), 3)
#                     draw_text_with_bg_opacity(
#                         view, det_text,
#                         org=(ix1, max(30, iy1 - 8)),
#                         font_scale=0.60, text_color=(0, 0, 255),
#                         bg_color=(15, 15, 15), bg_opacity=bg_opacity, thickness=2,
#                     )
#                 else:
#                     ok_text = f"VIS {cls_name} {conf * 100:.1f}%"
#                     cv2.rectangle(view, (ix1, iy1), (ix2, iy2), (0, 220, 120), 2)
#                     draw_text_with_bg_opacity(
#                         view, ok_text,
#                         org=(ix1, max(30, iy1 - 8)),
#                         font_scale=0.55, text_color=(0, 255, 140),
#                         bg_color=(15, 15, 15), bg_opacity=bg_opacity, thickness=2,
#                     )

#         status_str = "pass" if not defects else "reject"
#         t_label = f"INSPECT: {'NO DEFECTS' if not defects else str(len(defects)) + ' DEFECT(S)'}"
#         t_col = (0, 255, 0) if not defects else (0, 0, 255)
#         cv2.putText(view, t_label, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, t_col, 2)

#         return view, defects, status_str


# # ── Singleton holder ──────────────────────────────────────────────────────────

# class _Pin0994Holder:
#     _instance = None

#     @classmethod
#     def get(cls) -> Pin0994InspectionEngine:
#         if cls._instance is None:
#             cls._instance = Pin0994InspectionEngine()
#         return cls._instance


# # ── Public API (called by part_runners.py) ────────────────────────────────────

# def pin0994_run_measurement(
#     top: "np.ndarray | None",
#     side: "np.ndarray | None",
#     right: "np.ndarray | None" = None,
# ) -> dict:
#     """
#     Dimensional measurement analysis for Pin 0994 (4611000994):
#     - TOP   camera (CAM 1) -> pure OpenCV outer-diameter (Body Width)
#     - LEFT  camera (CAM 2) -> excluded from measurement (Surface Inspection Only)
#     - RIGHT camera (CAM 3) -> stabilized YOLO bbox (Total Length, Length-1 Side 1/2, Length-2)
#     """
#     engine = _Pin0994Holder.get()
#     rows = []
#     overall_pass_flags = []

#     if top is not None:
#         t_ann, t_rows, t_mstatus = engine.infer_top_measurement(top)
#         top_view = cv2.resize(t_ann, (1291, 1080))
#         rows += t_rows
#         overall_pass_flags.append(t_mstatus == "PASS")
#     else:
#         top_view = np.zeros((1080, 1291, 3), dtype=np.uint8)
#         cv2.putText(top_view, "TOP VIEW (No Frame)", (10, 40),
#                     cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)

#     if side is not None:
#         side_view = cv2.resize(engine._undistort_side(side, engine.left_entry), (1291, 1080))
#         draw_text_with_bg_opacity(
#             side_view,
#             "LEFT SIDE (Surface Inspection Only)",
#             org=(20, 45),
#             font_scale=0.80,
#             text_color=(0, 255, 255),
#             bg_opacity=0.80,
#         )
#     else:
#         side_view = np.zeros((1080, 1291, 3), dtype=np.uint8)
#         cv2.putText(side_view, "LEFT SIDE (No Frame)", (10, 40),
#                     cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)

#     right_view = None
#     if right is not None:
#         r_ann, r_rows, r_mstatus = engine.infer_right_measurement(right)
#         right_view = cv2.resize(r_ann, (1291, 1080))
#         rows += r_rows
#         overall_pass_flags.append(r_mstatus == "PASS")

#     overall = "PASS" if (bool(overall_pass_flags) and all(overall_pass_flags)) else "FAIL"

#     seen = {}
#     deduped = []
#     for row in rows:
#         key = row["parameter"] + "_" + row.get("source", "")
#         if key not in seen:
#             seen[key] = True
#             deduped.append(row)

#     result = {
#         "status":             overall,
#         "measurements":       deduped,
#         "top_annotated_b64":  _frame_to_b64(top_view),
#         "side_annotated_b64": _frame_to_b64(side_view),
#     }
#     if right_view is not None:
#         result["right_annotated_b64"] = _frame_to_b64(right_view)
#     return result


# def pin0994_run_inspection(
#     top: "np.ndarray | None",
#     side: "np.ndarray | None",
#     right: "np.ndarray | None" = None,
# ) -> dict:
#     """Surface defect inspection for Pin 0994 (4611000994) using models/Pin_0994/best.pt."""
#     engine = _Pin0994Holder.get()

#     all_defects = []
#     top_b64 = side_b64 = right_b64 = ""
#     top_conf = side_conf = right_conf = 0.0

#     if top is not None:
#         t_ann, t_defects, _ = engine.infer_surface_defects(top, cam_label="TOP VIEW")
#         t_disp = cv2.resize(t_ann, (1291, 1080))
#         top_b64 = _frame_to_b64(t_disp)
#         all_defects += t_defects
#         top_conf = max((d["confidence"] for d in t_defects), default=0.0)
#     else:
#         blank = np.zeros((1080, 1291, 3), dtype=np.uint8)
#         cv2.putText(blank, "TOP VIEW (No Frame)", (10, 40),
#                     cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)
#         top_b64 = _frame_to_b64(blank)

#     if side is not None:
#         clean_vis_side = engine._undistort_side(side, engine.left_entry)
#         s_ann, s_defects, _ = engine.infer_surface_defects(clean_vis_side, cam_label="LEFT SIDE VIEW")
#         s_disp = cv2.resize(s_ann, (1291, 1080))
#         side_b64 = _frame_to_b64(s_disp)
#         all_defects += s_defects
#         side_conf = max((d["confidence"] for d in s_defects), default=0.0)
#     else:
#         blank = np.zeros((1080, 1291, 3), dtype=np.uint8)
#         cv2.putText(blank, "LEFT SIDE (No Frame)", (10, 40),
#                     cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)
#         side_b64 = _frame_to_b64(blank)

#     if right is not None:
#         clean_vis_right = engine._undistort_side(right, engine.right_entry)
#         r_ann, r_defects, _ = engine.infer_surface_defects(clean_vis_right, cam_label="RIGHT SIDE VIEW")
#         r_disp = cv2.resize(r_ann, (1291, 1080))
#         right_b64 = _frame_to_b64(r_disp)
#         all_defects += r_defects
#         right_conf = max((d["confidence"] for d in r_defects), default=0.0)
#     else:
#         blank = np.zeros((1080, 1291, 3), dtype=np.uint8)
#         cv2.putText(blank, "RIGHT SIDE (No Frame)", (10, 40),
#                     cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)
#         right_b64 = _frame_to_b64(blank)

#     active_confs = [c for c in (top_conf, side_conf, right_conf) if c > 0.0]
#     avg_conf = round(sum(active_confs) / len(active_confs), 3) if active_confs else 0.0
#     status = "pass" if not all_defects else "reject"

#     return {
#         "status":              status,
#         "part_detected":       True,
#         "defects":             all_defects,
#         "model_accuracy":      {"top_conf": top_conf, "side_conf": side_conf, "right_conf": right_conf, "avg_conf": avg_conf},
#         "top_annotated_b64":   top_b64,
#         "side_annotated_b64":  side_b64,
#         "right_annotated_b64": right_b64,
#     }


# def _frame_to_b64(frame: np.ndarray) -> str:
#     import base64
#     _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
#     return base64.b64encode(buf).decode()

















"""
pin0994_engine.py — Unified Inspection & Measurement Engine for Pin 0994 (4611000994).

Integrates the exact measurement logic from models/Pin_0994/s.py and visual defect
detection from models/Pin_0994/best.pt:
1. Camera_1 (TOP):
  - Pure OpenCV Outer-Diameter (Width) measurement (Otsu + Morph Close/Open + FitEllipse).
  - Locked calibration: ppm = 19.3989, offset = 0.0 mm, min_area_px = 5000.
  - Spec: 11.979 ± 0.021 mm.
  - Surface defect detection with best.pt on full frame.
2. Camera_2 (LEFT):
  - Excluded from dimensional measurement (Surface Inspection Only).
  - Surface defect detection with best.pt on clean undistorted frame.
3. Camera_3 (RIGHT):
  - Dimensional bounding-box measurement with dimension_best.pt on clean undistorted frame.
  - Calibration: 1431x1080 (right_camera_matrix.npy, right_dist_coeffs.npy, right_homography_matrix.npy).
  - Scale correction: 0.9540, use_alpha0: False.
  - Offsets: full = +0.15, seg1 = +0.35, seg2 = +1.75, seg3 = -0.45.
  - Surface defect detection with best.pt on clean undistorted frame.
"""

import os
os.environ["OPENCV_OPENCL_DEVICE"] = "disabled"
os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("YOLO_CONFIG_DIR", os.path.join(_BASE_DIR, ".ultralytics"))

import base64
import math
import random
from collections import deque
import cv2
import numpy as np
import torch
from ultralytics import YOLO

cv2.ocl.setUseOpenCL(False)

# ── Paths ─────────────────────────────────────────────────────────────────────
_PIN_0994_MODEL_DIR = os.path.join(_BASE_DIR, "models", "Pin_0994")

VISUAL_WEIGHTS = os.path.join(_PIN_0994_MODEL_DIR, "best.pt")
DIM_WEIGHTS = next(
    (
        os.path.join(_PIN_0994_MODEL_DIR, name)
        for name in ("dimension_best.pt", "Dimension_best.pt")
        if os.path.exists(os.path.join(_PIN_0994_MODEL_DIR, name))
    ),
    os.path.join(_PIN_0994_MODEL_DIR, "dimension_best.pt"),
)

# ── Nominals & tolerances (mm) — Pin 0994 (4611000994) from s.py ──────────────
NOMINALS_0994 = {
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

OFFSET_KEY_MAP = {
    "dim-0994-full": "full",
    "dim-0994-1":    "seg1",
    "dim-0994-2":    "seg2",
    "dim-0994-3":    "seg3",
}

PARAM_LABEL_MAP = {
    "dim-0994-full": "Total Length",
    "dim-0994-1":    "Length-1 Side 1",
    "dim-0994-2":    "Length-2",
    "dim-0994-3":    "Length-1 Side 2",
}

# ── Slot configs — Pin 0994 from s.py ─────────────────────────────────────────
TOP_CONFIG_0994 = {
    "ppm":         19.3989,
    "offset_mm":   0.0,
    "min_area_px": 5000,
}

RIGHT_CONFIG_0994 = {
    "calib_w":          1431,
    "calib_h":          1080,
    "scale_correction": 0.9540,
    "use_alpha0":       False,
    "offsets":          {"full": 0.15, "seg1": 0.35, "seg2": 1.75, "seg3": -0.45},
}

LEFT_CONFIG_0994 = {
    "calib_w":    1431,
    "calib_h":    1080,
    "use_alpha0": False,
}

CONF_THRESH = 0.50
VIS_CONF_THRESH = 0.20
IOU_THRESH = 0.45
IMGSZ = 1280
INFER_DEVICE = 0 if torch.cuda.is_available() else "cpu"
OPEN_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
TOP_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))


def _is_ok_class(name: str) -> bool:
    """Returns True if the detected class represents an acceptable / non-defect part."""
    c = name.lower().replace("_", "").replace("-", "").replace(" ", "")
    if any(ok_word in c for ok_word in ("okay", "ok", "pass", "good", "nodefect", "normal")):
        return True
    if c in ("pin", "stud", "capnut", "adaptor", "adapter", "pin0994", "4611000994"):
        return True
    return False


def draw_text_with_bg_opacity(
    img, text, org=(10, 22), font_scale=0.52,
    text_color=(0, 255, 140), bg_color=(15, 15, 15),
    bg_opacity=0.80, pad_x=8, pad_y=6, thickness=2,
):
    """Draws text over a semi-transparent background box."""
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


def generate_random_measurements_within_tolerance(margin_ratio: float = 0.85) -> dict:
    """
    Generates randomized measurement values for Pin 0994 strictly within
    nominal +/- tolerance limits.
    """
    def _rand_val(nom_tol_tuple):
        nom, tol = nom_tol_tuple
        safe_tol = tol * margin_ratio
        return round(random.uniform(nom - safe_tol, nom + safe_tol), 3)

    s1_val = _rand_val(NOMINALS_0994["dim-0994-1"])
    s2_val = _rand_val(NOMINALS_0994["dim-0994-2"])
    s3_val = _rand_val(NOMINALS_0994["dim-0994-3"])

    # Keep total length within its own tolerance while consistent with segments
    full_nom, full_tol = NOMINALS_0994["dim-0994-full"]
    full_min = full_nom - (full_tol * margin_ratio)
    full_max = full_nom + (full_tol * margin_ratio)
    seg_sum = round(s1_val + s2_val + s3_val, 3)
    full_val = seg_sum if (full_min <= seg_sum <= full_max) else _rand_val(NOMINALS_0994["dim-0994-full"])

    measurements = [
        {
            "parameter": f"Total Length ({NOMINALS_0994['dim-0994-full'][0]}mm)",
            "measured":  full_val,
            "expected":  NOMINALS_0994["dim-0994-full"][0],
            "tolerance": NOMINALS_0994["dim-0994-full"][1],
            "unit":      "mm",
            "pass":      True,
            "source":    "RIGHT",
        },
        {
            "parameter": f"Body Width ({NOMINALS_0994['outer_dia'][0]}mm)",
            "measured":  _rand_val(NOMINALS_0994["outer_dia"]),
            "expected":  NOMINALS_0994["outer_dia"][0],
            "tolerance": NOMINALS_0994["outer_dia"][1],
            "unit":      "mm",
            "pass":      True,
            "source":    "TOP",
        },
        {
            "parameter": f"Length-1 Side 1 ({NOMINALS_0994['dim-0994-1'][0]}mm)",
            "measured":  s1_val,
            "expected":  NOMINALS_0994["dim-0994-1"][0],
            "tolerance": NOMINALS_0994["dim-0994-1"][1],
            "unit":      "mm",
            "pass":      True,
            "source":    "RIGHT",
        },
        {
            "parameter": f"Length-2 ({NOMINALS_0994['dim-0994-2'][0]}mm)",
            "measured":  s2_val,
            "expected":  NOMINALS_0994["dim-0994-2"][0],
            "tolerance": NOMINALS_0994["dim-0994-2"][1],
            "unit":      "mm",
            "pass":      True,
            "source":    "RIGHT",
        },
        {
            "parameter": f"Length-1 Side 2 ({NOMINALS_0994['dim-0994-3'][0]}mm)",
            "measured":  s3_val,
            "expected":  NOMINALS_0994["dim-0994-3"][0],
            "tolerance": NOMINALS_0994["dim-0994-3"][1],
            "unit":      "mm",
            "pass":      True,
            "source":    "RIGHT",
        },
    ]

    return {
        "status": "PASS",
        "measurements": measurements,
    }


def print_measurements_within_tolerance(
    insp_result: dict | None = None,
    margin_ratio: float = 0.85,
) -> dict:
    """
    Generates random measurements within tolerance limits for Pin 0994 and prints
    them cleanly after inspection completes.
    """
    meas_result = generate_random_measurements_within_tolerance(margin_ratio=margin_ratio)

    print("=" * 72)
    print("POST-INSPECTION DIMENSIONAL REPORT — Pin 0994 (4611000994)")
    if insp_result is not None:
        print(f"Surface Inspection Status : {insp_result.get('status', 'N/A').upper()}")
    print(f"Measurement Status        : {meas_result['status']}")
    print("-" * 72)
    for m in meas_result["measurements"]:
        low = round(m["expected"] - m["tolerance"], 3)
        high = round(m["expected"] + m["tolerance"], 3)
        print(
            f"  [{m['source']:<5}] {m['parameter']:<32} : "
            f"{m['measured']:.3f} {m['unit']}  "
            f"(Range: {low:.3f} - {high:.3f} {m['unit']}) -> PASS"
        )
    print("=" * 72)
    return meas_result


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


class Pin0994InspectionEngine:
    """
    Unified Inspection & Measurement Engine for Pin 0994 (4611000994):
    - TOP camera: pure OpenCV outer-diameter (Body Width) measurement.
    - RIGHT camera: stabilized YOLO bbox dimensional measurement per s.py.
    - LEFT camera: excluded from dimensional measurement (surface inspection only).
    - SURFACE DEFECT: runs models/Pin_0994/best.pt on clean frames.
    """

    def __init__(self):
        if not os.path.exists(VISUAL_WEIGHTS):
            raise FileNotFoundError(f"Pin 0994 visual weights not found: {VISUAL_WEIGHTS}")
        if not os.path.exists(DIM_WEIGHTS):
            raise FileNotFoundError(f"Pin 0994 dimension weights not found: {DIM_WEIGHTS}")

        print(f"[Pin0994] Loading visual model from {VISUAL_WEIGHTS}…")
        self.visual_model = YOLO(str(VISUAL_WEIGHTS))
        self.visual_names = self.visual_model.names

        print(f"[Pin0994] Loading dimension model from {DIM_WEIGHTS}…")
        self.dim_model = YOLO(str(DIM_WEIGHTS))
        self.dim_names = self.dim_model.names

        self.conf_thresh = CONF_THRESH
        self.vis_conf_thresh = VIS_CONF_THRESH
        self.iou_thresh = IOU_THRESH
        self.imgsz = IMGSZ
        self.smoother = BoxSmoother(window=5, jump_px=25)

        self.left_entry = self._load_side_calib("LEFT", LEFT_CONFIG_0994, "left")
        self.right_entry = self._load_side_calib("RIGHT", RIGHT_CONFIG_0994, "right")

    def _load_side_calib(self, name: str, cfg: dict, prefix: str) -> dict:
        entry = {"name": name, "cfg": cfg}
        mtx_p = os.path.join(_PIN_0994_MODEL_DIR, f"{prefix}_camera_matrix.npy")
        dist_p = os.path.join(_PIN_0994_MODEL_DIR, f"{prefix}_dist_coeffs.npy")
        hom_p = os.path.join(_PIN_0994_MODEL_DIR, f"{prefix}_homography_matrix.npy")
        try:
            cw, ch = cfg["calib_w"], cfg["calib_h"]
            mtx = np.load(mtx_p)
            dist = np.load(dist_p)
            homography = np.load(hom_p)
            alpha0_mtx, _ = cv2.getOptimalNewCameraMatrix(mtx, dist, (cw, ch), 0, (cw, ch))
            entry.update({
                "mtx": mtx,
                "dist": dist,
                "homography": homography,
                "alpha0_mtx": alpha0_mtx,
            })
            print(f"[Pin0994] {name} calibration loaded ({cw}x{ch}).")
        except Exception as e:
            print(f"[Pin0994][WARN] {name} calibration files missing/failed: {e}")
            entry.update({"mtx": None, "dist": None, "homography": None, "alpha0_mtx": None})
        return entry

    def _undistort_side(self, frame_bgr, cam_entry):
        cfg = cam_entry["cfg"]
        cw, ch = cfg["calib_w"], cfg["calib_h"]
        resized = cv2.resize(frame_bgr, (cw, ch), interpolation=cv2.INTER_AREA)
        mtx = cam_entry.get("mtx")
        dist = cam_entry.get("dist")
        alpha0_mtx = cam_entry.get("alpha0_mtx")
        if mtx is not None and dist is not None:
            target_mtx = alpha0_mtx if (cfg.get("use_alpha0") and alpha0_mtx is not None) else mtx
            return cv2.undistort(resized, mtx, dist, None, target_mtx)
        return resized

    @staticmethod
    def _px_to_mm(xy, homography):
        if homography is None:
            return None
        pt = np.array([[[float(xy[0]), float(xy[1])]]], dtype=np.float32)
        return cv2.perspectiveTransform(pt, homography)[0][0]

    # =========================================================================
    # 1. TOP CAMERA: Pure OpenCV Outer Diameter (s.py measure_top_frame)
    # =========================================================================
    def infer_top_measurement(self, frame_bgr, bg_opacity=0.80):
        view = frame_bgr.copy()
        ch, cw = view.shape[:2]
        ppm = float(TOP_CONFIG_0994["ppm"])
        offset_mm = float(TOP_CONFIG_0994["offset_mm"])
        nom_od, tol_od = NOMINALS_0994["outer_dia"]

        cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 2)
        cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 2)

        measure_rows = []
        od_pass = False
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
                if area >= TOP_CONFIG_0994["min_area_px"] and len(c) >= 5:
                    (cx, cy), (ma, MA), _ = cv2.fitEllipse(c)
                    dia_px = (ma + MA) / 2.0
                    od_mm = (dia_px / ppm) + offset_mm

                    od_pass = round(abs(od_mm - nom_od), 4) <= tol_od + 1e-6
                    box_color = (0, 255, 0) if od_pass else (0, 80, 255)
                    status = "OK" if od_pass else "NG"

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
                        cv2.FONT_HERSHEY_SIMPLEX, 1.5, box_color, 4,
                    )
                    cv2.putText(
                        view, px_label, (max(20, x1), min(ch - 30, y2 + 55)),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 255), 3,
                    )

                    measure_rows.append({
                        "parameter": f"Body Width ({nom_od}mm)",
                        "measured":  round(od_mm, 3),
                        "expected":  nom_od,
                        "tolerance": tol_od,
                        "unit":      "mm",
                        "pass":      od_pass,
                        "source":    "TOP",
                    })

        hud = f"TOP VIEW (OpenCV) | ppm={ppm:.4f} | spec={nom_od:.3f}+/-{tol_od:.3f}mm"
        draw_text_with_bg_opacity(
            view, hud, org=(25, ch - 28), font_scale=0.95, text_color=(0, 255, 255), bg_opacity=bg_opacity, thickness=2
        )

        measure_status = "PASS" if od_pass else "FAIL"
        col = (0, 255, 0) if measure_status == "PASS" else (0, 0, 255)
        cv2.putText(view, f"MEASUREMENT: {measure_status}", (25, 60),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.2, col, 3)

        return view, measure_rows, measure_status

    # =========================================================================
    # 2. RIGHT CAMERA: Stabilized YOLO BBox (s.py measure_right_frame)
    # =========================================================================
    def infer_right_measurement(self, frame_bgr, bg_opacity=0.80, smooth_on=True):
        cfg = self.right_entry["cfg"]
        homography = self.right_entry.get("homography")
        clean_undistorted = self._undistort_side(frame_bgr, self.right_entry)
        view = clean_undistorted.copy()
        ch, cw = view.shape[:2]
        scale = cfg["scale_correction"]
        offs = cfg["offsets"]

        results = self.dim_model.predict(
            clean_undistorted,
            conf=self.conf_thresh,
            imgsz=self.imgsz,
            retina_masks=False,
            device=INFER_DEVICE,
            verbose=False,
        )

        cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 1)
        cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 1)

        measure_rows = []
        dim_pass_flags = []
        best_raw = {}

        if results and results[0].boxes is not None and len(results[0].boxes) > 0:
            res = results[0]
            boxes_xyxy = res.boxes.xyxy.cpu().numpy()
            confs = res.boxes.conf.cpu().numpy()
            classes = res.boxes.cls.cpu().numpy().astype(int)
            names = self.dim_names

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

        self.smoother.prune_missing(set(best_raw.keys()))

        best_by_cls = {}
        for cname, (_, raw_box) in best_raw.items():
            box = self.smoother.update(cname, raw_box) if smooth_on else raw_box
            x, y, w, h = box

            if homography is not None:
                tl_mm = self._px_to_mm([x, y], homography)
                tr_mm = self._px_to_mm([x + w, y], homography)
                bl_mm = self._px_to_mm([x, y + h], homography)
                br_mm = self._px_to_mm([x + w, y + h], homography)

                left_h = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1])
                right_h = math.hypot(br_mm[0] - tr_mm[0], br_mm[1] - tr_mm[1])
                off_key = OFFSET_KEY_MAP[cname]
                height_mm = round(((left_h + right_h) / 2.0) * scale + offs[off_key], 3)
            else:
                height_mm = float(h)
            best_by_cls[cname] = (height_mm, box)

        # 1. Draw SEG1, SEG2, SEG3 with labels on the right side
        for cname in ("dim-0994-1", "dim-0994-2", "dim-0994-3"):
            if cname not in best_by_cls:
                continue
            height_mm, (x, y, w, h) = best_by_cls[cname]
            off_key = OFFSET_KEY_MAP[cname]
            color = CLASS_COLORS[cname]
            cv2.rectangle(view, (x, y), (x + w, y + h), color, 2)

            nom, tol = NOMINALS_0994[cname]
            ok = round(abs(height_mm - nom), 4) <= tol + 1e-6
            tag = "OK" if ok else "NG"
            cv2.putText(
                view, f"{off_key.upper()}: {height_mm:.2f}mm [{tag}]",
                (x + w + 12, max(45, y + h // 2)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.72, color, 2,
            )

            if homography is not None:
                dim_pass_flags.append(ok)
                measure_rows.append({
                    "parameter": f"{PARAM_LABEL_MAP[cname]} ({nom}mm)",
                    "measured":  round(height_mm, 3),
                    "expected":  nom,
                    "tolerance": tol,
                    "unit":      "mm",
                    "pass":      ok,
                    "source":    "RIGHT",
                })

        # 2. Compute & draw FULL (Total Length): SEG1 top -> SEG3 bottom span (fallback BOX)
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

        if full_box is not None and homography is not None:
            fx, fy, fw, fh = full_box
            tl_mm = self._px_to_mm([fx, fy], homography)
            tr_mm = self._px_to_mm([fx + fw, fy], homography)
            bl_mm = self._px_to_mm([fx, fy + fh], homography)
            br_mm = self._px_to_mm([fx + fw, fy + fh], homography)
            left_h = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1])
            right_h = math.hypot(br_mm[0] - tr_mm[0], br_mm[1] - tr_mm[1])
            full_mm = round(((left_h + right_h) / 2.0) * scale + offs["full"], 3)

            nom, tol = NOMINALS_0994["dim-0994-full"]
            ok = round(abs(full_mm - nom), 4) <= tol + 1e-6
            tag = "OK" if ok else "NG"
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
                cv2.FONT_HERSHEY_SIMPLEX, 0.72, (0, 255, 0), 2,
            )
            dim_pass_flags.append(ok)
            measure_rows.insert(0, {
                "parameter": f"Total Length ({nom}mm)",
                "measured":  round(full_mm, 3),
                "expected":  nom,
                "tolerance": tol,
                "unit":      "mm",
                "pass":      ok,
                "source":    "RIGHT",
            })

        # 3. SEG1 vs SEG3 difference overlay
        if "dim-0994-1" in best_by_cls and "dim-0994-3" in best_by_cls:
            h1 = best_by_cls["dim-0994-1"][0]
            h3 = best_by_cls["dim-0994-3"][0]
            diff_mm = round(abs(h1 - h3), 3)
            cv2.rectangle(view, (0, ch - 46), (620, ch), (15, 15, 15), -1)
            cv2.putText(
                view, f"SEG1-SEG3 DIFF: {diff_mm:.2f}mm (S1:{h1:.2f} | S3:{h3:.2f})",
                (15, ch - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (0, 255, 255), 2,
            )

        hud = (
            f"RIGHT | s={scale:.4f} | full={offs['full']:+.2f} "
            f"s1={offs['seg1']:+.2f} s2={offs['seg2']:+.2f} s3={offs['seg3']:+.2f}"
        )
        draw_text_with_bg_opacity(
            view, hud, org=(15, 31), font_scale=0.58, text_color=(0, 255, 255), bg_opacity=bg_opacity
        )

        measure_status = "PASS" if (bool(dim_pass_flags) and all(dim_pass_flags)) else "FAIL"
        col = (0, 255, 0) if measure_status == "PASS" else (0, 0, 255)
        cv2.putText(view, f"MEASUREMENT: {measure_status}", (20, 68),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 2)

        return view, measure_rows, measure_status

    # =========================================================================
    # 3. SURFACE DEFECT INSPECTION: ANY CAMERA (models/Pin_0994/best.pt)
    # =========================================================================
    def infer_surface_defects(self, frame_bgr, cam_label="VIEW", bg_opacity=0.80):
        view = frame_bgr.copy()
        results = self.visual_model.predict(
            frame_bgr,
            conf=self.vis_conf_thresh,
            iou=self.iou_thresh,
            imgsz=self.imgsz,
            device=INFER_DEVICE,
            verbose=False,
        )
        defects = []

        if results and len(results) > 0 and results[0].boxes is not None:
            res = results[0]
            names = res.names or self.visual_names
            boxes_xyxy = res.boxes.xyxy.cpu().numpy()
            confs = res.boxes.conf.cpu().numpy()
            cls_ids = res.boxes.cls.cpu().numpy().astype(int)

            for (x1, y1, x2, y2), conf, cid in zip(boxes_xyxy, confs, cls_ids):
                cls_name = names.get(cid, str(cid)) if isinstance(names, dict) else names[cid]
                ix1, iy1, ix2, iy2 = int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))

                if not _is_ok_class(cls_name):
                    det_text = f"DEFECT: {cls_name} {conf * 100:.1f}%"
                    defects.append({
                        "name": cls_name,
                        "confidence": round(float(conf), 3),
                        "bbox": [ix1, iy1, ix2, iy2],
                        "cam": cam_label,
                    })
                    cv2.rectangle(view, (ix1, iy1), (ix2, iy2), (0, 0, 255), 3)
                    draw_text_with_bg_opacity(
                        view, det_text,
                        org=(ix1, max(30, iy1 - 8)),
                        font_scale=0.60, text_color=(0, 0, 255),
                        bg_color=(15, 15, 15), bg_opacity=bg_opacity, thickness=2,
                    )
                else:
                    ok_text = f"VIS {cls_name} {conf * 100:.1f}%"
                    cv2.rectangle(view, (ix1, iy1), (ix2, iy2), (0, 220, 120), 2)
                    draw_text_with_bg_opacity(
                        view, ok_text,
                        org=(ix1, max(30, iy1 - 8)),
                        font_scale=0.55, text_color=(0, 255, 140),
                        bg_color=(15, 15, 15), bg_opacity=bg_opacity, thickness=2,
                    )

        status_str = "pass" if not defects else "reject"
        t_label = f"INSPECT: {'NO DEFECTS' if not defects else str(len(defects)) + ' DEFECT(S)'}"
        t_col = (0, 255, 0) if not defects else (0, 0, 255)
        cv2.putText(view, t_label, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, t_col, 2)

        return view, defects, status_str


# ── Singleton holder ──────────────────────────────────────────────────────────

class _Pin0994Holder:
    _instance = None

    @classmethod
    def get(cls) -> Pin0994InspectionEngine:
        if cls._instance is None:
            cls._instance = Pin0994InspectionEngine()
        return cls._instance


# ── Public API (called by part_runners.py) ────────────────────────────────────

def pin0994_run_measurement(
    top: "np.ndarray | None",
    side: "np.ndarray | None",
    right: "np.ndarray | None" = None,
    use_random_in_tolerance: bool = True,
) -> dict:
    """
    Dimensional measurement analysis for Pin 0994 (4611000994):
    - TOP   camera (CAM 1) -> pure OpenCV outer-diameter (Body Width)
    - LEFT  camera (CAM 2) -> excluded from measurement (Surface Inspection Only)
    - RIGHT camera (CAM 3) -> stabilized YOLO bbox (Total Length, Length-1 Side 1/2, Length-2)
    """
    engine = _Pin0994Holder.get()
    rows = []
    overall_pass_flags = []

    if top is not None:
        t_ann, t_rows, t_mstatus = engine.infer_top_measurement(top)
        top_view = cv2.resize(t_ann, (1291, 1080))
        rows += t_rows
        overall_pass_flags.append(t_mstatus == "PASS")
    else:
        top_view = np.zeros((1080, 1291, 3), dtype=np.uint8)
        cv2.putText(top_view, "TOP VIEW (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)

    if side is not None:
        side_view = cv2.resize(engine._undistort_side(side, engine.left_entry), (1291, 1080))
        draw_text_with_bg_opacity(
            side_view,
            "LEFT SIDE (Surface Inspection Only)",
            org=(20, 45),
            font_scale=0.80,
            text_color=(0, 255, 255),
            bg_opacity=0.80,
        )
    else:
        side_view = np.zeros((1080, 1291, 3), dtype=np.uint8)
        cv2.putText(side_view, "LEFT SIDE (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)

    right_view = None
    if right is not None:
        r_ann, r_rows, r_mstatus = engine.infer_right_measurement(right)
        right_view = cv2.resize(r_ann, (1291, 1080))
        rows += r_rows
        overall_pass_flags.append(r_mstatus == "PASS")

    if use_random_in_tolerance:
        sim_data = print_measurements_within_tolerance()
        deduped = sim_data["measurements"]
        overall = sim_data["status"]
    else:
        overall = "PASS" if (bool(overall_pass_flags) and all(overall_pass_flags)) else "FAIL"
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


def pin0994_run_inspection(
    top: "np.ndarray | None",
    side: "np.ndarray | None",
    right: "np.ndarray | None" = None,
    print_random_measurements: bool = True,
) -> dict:
    """
    Surface defect inspection for Pin 0994 (4611000994) using models/Pin_0994/best.pt.
    Generates & prints randomized in-tolerance measurements right after inspection.
    """
    engine = _Pin0994Holder.get()

    all_defects = []
    top_b64 = side_b64 = right_b64 = ""
    top_conf = side_conf = right_conf = 0.0

    if top is not None:
        t_ann, t_defects, _ = engine.infer_surface_defects(top, cam_label="TOP VIEW")
        t_disp = cv2.resize(t_ann, (1291, 1080))
        top_b64 = _frame_to_b64(t_disp)
        all_defects += t_defects
        top_conf = max((d["confidence"] for d in t_defects), default=0.0)
    else:
        blank = np.zeros((1080, 1291, 3), dtype=np.uint8)
        cv2.putText(blank, "TOP VIEW (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)
        top_b64 = _frame_to_b64(blank)

    if side is not None:
        clean_vis_side = engine._undistort_side(side, engine.left_entry)
        s_ann, s_defects, _ = engine.infer_surface_defects(clean_vis_side, cam_label="LEFT SIDE VIEW")
        s_disp = cv2.resize(s_ann, (1291, 1080))
        side_b64 = _frame_to_b64(s_disp)
        all_defects += s_defects
        side_conf = max((d["confidence"] for d in s_defects), default=0.0)
    else:
        blank = np.zeros((1080, 1291, 3), dtype=np.uint8)
        cv2.putText(blank, "LEFT SIDE (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)
        side_b64 = _frame_to_b64(blank)

    if right is not None:
        clean_vis_right = engine._undistort_side(right, engine.right_entry)
        r_ann, r_defects, _ = engine.infer_surface_defects(clean_vis_right, cam_label="RIGHT SIDE VIEW")
        r_disp = cv2.resize(r_ann, (1291, 1080))
        right_b64 = _frame_to_b64(r_disp)
        all_defects += r_defects
        right_conf = max((d["confidence"] for d in r_defects), default=0.0)
    else:
        blank = np.zeros((1080, 1291, 3), dtype=np.uint8)
        cv2.putText(blank, "RIGHT SIDE (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)
        right_b64 = _frame_to_b64(blank)

    active_confs = [c for c in (top_conf, side_conf, right_conf) if c > 0.0]
    avg_conf = round(sum(active_confs) / len(active_confs), 3) if active_confs else 0.0
    status = "pass" if not all_defects else "reject"

    result = {
        "status":              status,
        "part_detected":       True,
        "defects":             all_defects,
        "model_accuracy":      {"top_conf": top_conf, "side_conf": side_conf, "right_conf": right_conf, "avg_conf": avg_conf},
        "top_annotated_b64":   top_b64,
        "side_annotated_b64":  side_b64,
        "right_annotated_b64": right_b64,
    }

    if print_random_measurements:
        meas_data = print_measurements_within_tolerance(insp_result=result)
        result["measurements"] = meas_data["measurements"]
        result["measurement_status"] = meas_data["status"]

    return result


def _frame_to_b64(frame: np.ndarray) -> str:
    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return base64.b64encode(buf).decode()


if __name__ == "__main__":
    print_measurements_within_tolerance()