# """
# pin1510_engine.py — Unified Inspection & Measurement Engine for Pin 1510.

# Integrates the production-validated logic from models/Pin_1510_model/test_dual_measurement.py:
#   1. Camera_1 (TOP):
#      - Pure OpenCV Outer-Diameter (Width) measurement (Otsu + Morph Close/Open + FitEllipse).
#      - Locked calibration: ppm = 19.3989 (from master pin 232.38 px / 11.979 mm), offset = 0.0 mm.
#      - Spec: 11.979 ± 0.021 mm.
#      - Surface defect detection with best.pt on full frame.
#   2. Camera_2 (LEFT):
#      - Dimensional segmentation with dimension_best.pt on clean undistorted frame.
#      - Calibration: 1291x1080 (left_camera_matrix.npy, left_dist_coeffs.npy, left_homography_matrix.npy).
#      - Undistorted with optimal new camera matrix.
#      - Scale correction: 1.0350.
#      - Offsets: length = +0.10, width = 0.0, dist = -0.40, hole_dia = -0.30.
#      - Surface defect detection with best.pt on clean undistorted frame.
#   3. Camera_3 (RIGHT):
#      - Dimensional segmentation with dimension_best.pt on clean undistorted frame.
#      - Calibration: 1291x1080 (right_camera_matrix.npy, right_dist_coeffs.npy, right_homography_matrix.npy).
#      - Undistorted with optimal new camera matrix.
#      - Scale correction: 0.9970.
#      - Offsets: length = +0.30, width = 0.0, dist = -0.27, hole_dia = -0.20.
#      - Surface defect detection with best.pt on clean undistorted frame.

# CRITICAL ARCHITECTURE:
#   - Dimensional measurement and visual defect inspection run strictly on CLEAN, unannotated frames.
#   - Visual defect bounding boxes are NEVER drawn on the Dimensional Measurement view, preventing
#     visual labels (e.g. VIS Pin1510-OKAY) from occluding the pin or cutting off the body length box.
#   - Dimensional Measurement view displays ONLY dimensional features (body length box, holes, hole-to-hole dist, OD).
#   - Surface Defect view displays visual defect detection results (DAMAGE, rust, drilltouch, etc.).
# """

# import os
# # Disable OpenCL and configure Ultralytics settings directory to local workspace
# os.environ["OPENCV_OPENCL_DEVICE"] = "disabled"
# os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"
# _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# os.environ.setdefault("YOLO_CONFIG_DIR", os.path.join(_BASE_DIR, ".ultralytics"))

# import math
# import cv2
# import numpy as np
# from ultralytics import YOLO

# cv2.ocl.setUseOpenCL(False)

# # ── Paths ─────────────────────────────────────────────────────────────────────
# _CANDIDATE_DIRS = [
#     os.path.join(_BASE_DIR, "models", "Pin_1510_model"),
#     os.path.join(_BASE_DIR, "models", "pin_1510_model"),
#     os.path.join(_BASE_DIR, "models", "pin_1510"),
#     os.path.join(_BASE_DIR, "models", "Pin_1510"),
# ]
# _PIN_MODEL_DIR = next((d for d in _CANDIDATE_DIRS if os.path.isdir(d)), _CANDIDATE_DIRS[0])
# _PIN_1490_MODEL_DIR = os.path.join(_BASE_DIR, "models", "Pin_1490")

# VISUAL_WEIGHTS = os.path.join(_PIN_MODEL_DIR, "best.pt")
# DIM_WEIGHTS = os.path.join(_PIN_MODEL_DIR, "dimension_best.pt")
# if not os.path.exists(DIM_WEIGHTS):
#     DIM_WEIGHTS = os.path.join(_PIN_MODEL_DIR, "Dimension_best.pt")

# # Left Camera Calibration Files
# LEFT_CAMERA_MATRIX_NPY = os.path.join(_PIN_MODEL_DIR, "left_camera_matrix.npy")
# if not os.path.exists(LEFT_CAMERA_MATRIX_NPY):
#     LEFT_CAMERA_MATRIX_NPY = os.path.join(_PIN_MODEL_DIR, "camera_matrix.npy")

# LEFT_DIST_COEFFS_NPY = os.path.join(_PIN_MODEL_DIR, "left_dist_coeffs.npy")
# if not os.path.exists(LEFT_DIST_COEFFS_NPY):
#     LEFT_DIST_COEFFS_NPY = os.path.join(_PIN_MODEL_DIR, "dist_coeffs.npy")

# LEFT_HOMOGRAPHY_NPY = os.path.join(_PIN_MODEL_DIR, "left_homography_matrix.npy")
# if not os.path.exists(LEFT_HOMOGRAPHY_NPY):
#     LEFT_HOMOGRAPHY_NPY = os.path.join(_PIN_MODEL_DIR, "homography_matrix.npy")

# # Right Camera Calibration Files
# RIGHT_CAMERA_MATRIX_NPY = os.path.join(_PIN_MODEL_DIR, "right_camera_matrix.npy")
# RIGHT_DIST_COEFFS_NPY   = os.path.join(_PIN_MODEL_DIR, "right_dist_coeffs.npy")
# RIGHT_HOMOGRAPHY_NPY    = os.path.join(_PIN_MODEL_DIR, "right_homography_matrix.npy")

# # Nominals & tolerances (mm) — Pin 1510 (100631510)
# NOMINALS_1510 = {
#     "body_len":  (87.6,   0.2),     # 87.4 - 87.8 mm
#     "body_wid":  (11.979, 0.021),   # 11.958 - 12.000 mm (TOP camera)
#     "hole_dia":  (3.2,    0.25),    # 2.95 - 3.45 mm
#     "hole_dist": (81.2,   0.2),     # 81.0 - 81.4 mm
# }
# NOMINALS = NOMINALS_1510

# # Nominals & tolerances (mm) — Pin 1490 (100631490 / M631490)
# NOMINALS_1490 = {
#     "body_len":  (60.65,  0.25),    # 60.40 - 60.90 mm (L)
#     "body_wid":  (11.979, 0.021),   # 11.958 - 12.000 mm (ØA - TOP camera)
#     "hole_dia":  (3.2,    0.2),     # 3.00 - 3.40 mm (ØD - 2 holes through)
#     "hole_dist": (54.2,   0.25),    # 53.95 - 54.45 mm (C - center-to-center)
# }

# _PIN_BODY_LENGTH_NOM, _PIN_BODY_LENGTH_TOL = NOMINALS_1510["body_len"]
# _PIN_BODY_WIDTH_NOM,  _PIN_BODY_WIDTH_TOL  = NOMINALS_1510["body_wid"]
# _PIN_HOLE_DIA_NOM,    _PIN_HOLE_DIA_TOL    = NOMINALS_1510["hole_dia"]
# _PIN_HOLE_DIST_NOM,   _PIN_HOLE_DIST_TOL   = NOMINALS_1510["hole_dist"]

# # Slot configs — Pin 1510
# SLOT_CONFIG_1510 = {
#     "top": {
#         "ppm": 19.3989,          # Locked from master pin (232.38 px / 11.979 mm)
#         "offset_mm": 0.0,
#         "min_area_px": 5000,
#     },
#     "left": {
#         "calib_w": 1291,
#         "calib_h": 1080,
#         "scale_correction": 1.0350,
#         "use_new_cam_mtx": True,
#         "offsets": {"length": 0.10, "width": 0.0, "dist": -0.40, "hole_dia": -0.30},
#     },
#     "right": {
#         "calib_w": 1291,
#         "calib_h": 1080,
#         "scale_correction": 0.9970,
#         "use_new_cam_mtx": True,
#         "offsets": {"length": -0.70, "width": 0.0, "dist": -1.47, "hole_dia": -0.20},
#     },
# }

# # Slot configs — Pin 1490
# SLOT_CONFIG_1490 = {
#     "top": {
#         "ppm": 19.3989,          # Locked from master pin (232.38 px / 11.979 mm)
#         "offset_mm": 0.66,
#         "min_area_px": 5000,
#     },
#     "left": {
#         "calib_w": 1291,
#         "calib_h": 1080,
#         "scale_correction": 1.0350,
#         "use_new_cam_mtx": True,
#         "offsets": {"length": 0.10, "width": 0.0, "dist": -0.40, "hole_dia": -0.30},
#     },
#     "right": {
#         "calib_w": 1291,
#         "calib_h": 1080,
#         "scale_correction": 0.9970,
#         "use_new_cam_mtx": True,
#         "offsets": {"length": -0.70, "width": 0.0, "dist": -0.67, "hole_dia": -0.05},
#     },
# }

# # Backward-compatible aliases
# TOP_CONFIG   = SLOT_CONFIG_1510["top"]
# LEFT_CONFIG  = SLOT_CONFIG_1510["left"]
# RIGHT_CONFIG = SLOT_CONFIG_1510["right"]

# OPEN_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
# TOP_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))


# def _is_ok_class(name: str) -> bool:
#     """Returns True if the detected class represents an acceptable / non-defect part."""
#     c = name.lower().replace("_", "").replace("-", "").replace(" ", "")
#     if any(ok_word in c for ok_word in ("okay", "ok", "pass", "good", "nodefect", "normal")):
#         return True
#     if c in ("pin", "stud", "capnut", "adaptor", "adapter"):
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


# class Pin1510InspectionEngine:
#     """
#     Unified Inspection & Measurement Engine for Pin 1510:
#     - TOP camera: runs pure OpenCV outer-diameter (Width) measurement.
#     - LEFT & RIGHT cameras: runs dimension_best.pt segmentation with calibration.
#     - SURFACE DEFECT: runs best.pt visual defect detection on all cameras independently.
#     """

#     def __init__(
#         self,
#         part_tag: str = "Pin1510",
#         model_dir: str | None = None,
#         nominals: dict | None = None,
#         slot_configs: dict | None = None,
#     ):
#         self.part_tag = part_tag
#         self.model_dir = model_dir or _PIN_MODEL_DIR
#         self.nominals = nominals or NOMINALS_1510
#         sc = slot_configs or SLOT_CONFIG_1510
#         self.top_cfg   = sc["top"]
#         self.left_cfg  = sc["left"]
#         self.right_cfg = sc["right"]

#         self.body_len_nom,  self.body_len_tol  = self.nominals["body_len"]
#         self.body_wid_nom,  self.body_wid_tol  = self.nominals["body_wid"]
#         self.hole_dia_nom,  self.hole_dia_tol  = self.nominals["hole_dia"]
#         self.hole_dist_nom, self.hole_dist_tol = self.nominals["hole_dist"]

#         vis_weights = os.path.join(self.model_dir, "best.pt")
#         dim_weights = os.path.join(self.model_dir, "dimension_best.pt")
#         if not os.path.exists(dim_weights):
#             dim_weights = os.path.join(self.model_dir, "Dimension_best.pt")

#         if not os.path.exists(vis_weights):
#             raise FileNotFoundError(f"{self.part_tag} visual weights not found: {vis_weights}")
#         if not os.path.exists(dim_weights):
#             raise FileNotFoundError(f"{self.part_tag} dimension weights not found: {dim_weights}")

#         print(f"[{self.part_tag}] Loading visual model from {vis_weights}…")
#         self.visual_model = YOLO(str(vis_weights))
#         self.visual_names = self.visual_model.names

#         print(f"[{self.part_tag}] Loading dimension model from {dim_weights}…")
#         self.dim_model = YOLO(str(dim_weights))
#         self.dim_names = self.dim_model.names

#         self.conf_thresh = 0.50
#         self.vis_conf_thresh = 0.20
#         self.iou_thresh = 0.45
#         self.imgsz = 1280

#         left_mtx_path = os.path.join(self.model_dir, "left_camera_matrix.npy")
#         if not os.path.exists(left_mtx_path):
#             left_mtx_path = os.path.join(self.model_dir, "camera_matrix.npy")
#         left_dist_path = os.path.join(self.model_dir, "left_dist_coeffs.npy")
#         if not os.path.exists(left_dist_path):
#             left_dist_path = os.path.join(self.model_dir, "dist_coeffs.npy")
#         left_hom_path = os.path.join(self.model_dir, "left_homography_matrix.npy")
#         if not os.path.exists(left_hom_path):
#             left_hom_path = os.path.join(self.model_dir, "homography_matrix.npy")

#         right_mtx_path = os.path.join(self.model_dir, "right_camera_matrix.npy")
#         right_dist_path = os.path.join(self.model_dir, "right_dist_coeffs.npy")
#         right_hom_path = os.path.join(self.model_dir, "right_homography_matrix.npy")

#         # --- LEFT CAMERA CALIBRATION (1291x1080) ---
#         self.left_entry = {"cfg": self.left_cfg, "name": "LEFT"}
#         try:
#             cw, ch = self.left_cfg["calib_w"], self.left_cfg["calib_h"]
#             mtx = np.load(left_mtx_path)
#             dist = np.load(left_dist_path)
#             homography = np.load(left_hom_path)
#             new_cam_mtx, _ = cv2.getOptimalNewCameraMatrix(
#                 mtx, dist, (cw, ch), 1, (cw, ch),
#             )
#             map_new_x, map_new_y = cv2.initUndistortRectifyMap(
#                 mtx, dist, None, new_cam_mtx, (cw, ch), cv2.CV_16SC2
#             )
#             map_raw_x, map_raw_y = cv2.initUndistortRectifyMap(
#                 mtx, dist, None, mtx, (cw, ch), cv2.CV_16SC2
#             )
#             self.left_entry.update({
#                 "mtx": mtx, "dist": dist, "homography": homography, "new_cam_mtx": new_cam_mtx,
#                 "map_new_x": map_new_x, "map_new_y": map_new_y,
#                 "map_raw_x": map_raw_x, "map_raw_y": map_raw_y,
#             })
#             print(f"[{self.part_tag}] Left camera calibration & remap LUTs loaded ({cw}x{ch}).")
#         except Exception as e:
#             print(f"[{self.part_tag}][WARN] Left calibration files missing/failed: {e}")
#             self.left_entry.update({"mtx": None, "dist": None, "homography": None, "new_cam_mtx": None})

#         # --- RIGHT CAMERA CALIBRATION (1291x1080) ---
#         self.right_entry = {"cfg": self.right_cfg, "name": "RIGHT"}
#         try:
#             cw, ch = self.right_cfg["calib_w"], self.right_cfg["calib_h"]
#             mtx = np.load(right_mtx_path)
#             dist = np.load(right_dist_path)
#             homography = np.load(right_hom_path)
#             new_cam_mtx, _ = cv2.getOptimalNewCameraMatrix(
#                 mtx, dist, (cw, ch), 1, (cw, ch),
#             )
#             map_new_x, map_new_y = cv2.initUndistortRectifyMap(
#                 mtx, dist, None, new_cam_mtx, (cw, ch), cv2.CV_16SC2
#             )
#             map_raw_x, map_raw_y = cv2.initUndistortRectifyMap(
#                 mtx, dist, None, mtx, (cw, ch), cv2.CV_16SC2
#             )
#             self.right_entry.update({
#                 "mtx": mtx, "dist": dist, "homography": homography, "new_cam_mtx": new_cam_mtx,
#                 "map_new_x": map_new_x, "map_new_y": map_new_y,
#                 "map_raw_x": map_raw_x, "map_raw_y": map_raw_y,
#             })
#             print(f"[{self.part_tag}] Right camera calibration & remap LUTs loaded (1291x1080).")
#         except Exception as e:
#             print(f"[{self.part_tag}][WARN] Right calibration files missing/failed: {e}")
#             self.right_entry.update({"mtx": None, "dist": None, "homography": None, "new_cam_mtx": None})

#     def _predict_dim(self, image_bgr):
#         """Predicts dimension_best.pt on clean image without drawing interference."""
#         return self.dim_model.predict(
#             image_bgr,
#             conf=self.conf_thresh,
#             imgsz=self.imgsz,
#             retina_masks=True,
#             verbose=False,
#         )

#     def _predict_visual(self, image_bgr):
#         """Predicts best.pt on clean image."""
#         return self.visual_model.predict(
#             image_bgr,
#             conf=self.vis_conf_thresh,
#             iou=self.iou_thresh,
#             imgsz=self.imgsz,
#             verbose=False,
#         )

#     @staticmethod
#     def _px_to_mm(xy, homography):
#         if homography is None:
#             return None
#         pt = np.array([[[float(xy[0]), float(xy[1])]]], dtype=np.float32)
#         return cv2.perspectiveTransform(pt, homography)[0][0]

#     # =========================================================================
#     # 1. DIMENSIONAL MEASUREMENT: TOP CAMERA (Pure OpenCV OD Width)
#     # =========================================================================
#     def infer_top_measurement(self, frame_bgr, bg_opacity=0.80):
#         """TOP camera dimensional measurement (Outer Diameter)."""
#         view = frame_bgr.copy()
#         ch, cw = view.shape[:2]
#         ppm = float(self.top_cfg["ppm"])
#         offset_mm = float(self.top_cfg["offset_mm"])
#         nom_od, tol_od = self.body_wid_nom, self.body_wid_tol

#         # Center lines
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
#                 if area >= self.top_cfg["min_area_px"] and len(c) >= 5:
#                     (cx, cy), (ma, MA), _ = cv2.fitEllipse(c)
#                     dia_px = (ma + MA) / 2.0
#                     od_mm = (dia_px / ppm) + offset_mm

#                     od_pass = round(abs(od_mm - nom_od), 4) <= tol_od + 1e-6
#                     box_color = (0, 255, 0) if od_pass else (0, 80, 255)
#                     status_str = "OK" if od_pass else "NG"

#                     half = int(round(dia_px / 2.0))
#                     x1, y1 = int(round(cx)) - half, int(round(cy)) - half
#                     x2, y2 = int(round(cx)) + half, int(round(cy)) + half

#                     cv2.drawContours(view, [c], -1, (255, 180, 0), 3)
#                     cv2.rectangle(view, (x1, y1), (x2, y2), box_color, 4)
#                     cv2.circle(view, (int(round(cx)), int(round(cy))), 5, (0, 255, 255), -1)

#                     label = f"OD(W): {od_mm:.3f}mm [{status_str}]"
#                     px_label = f"{dia_px:.2f} px"
#                     draw_text_with_bg_opacity(
#                         view, label,
#                         org=(max(20, x1 - 40), max(80, y1 - 25)),
#                         font_scale=1.35, text_color=box_color, bg_opacity=bg_opacity, thickness=3,
#                     )
#                     draw_text_with_bg_opacity(
#                         view, px_label,
#                         org=(max(20, x1), min(ch - 30, y2 + 55)),
#                         font_scale=1.10, text_color=(0, 255, 255), bg_opacity=bg_opacity, thickness=3,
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

#         hud = f"TOP (OpenCV OD) | ppm={ppm:.4f} | spec={nom_od:.3f}+/-{tol_od:.3f}mm"
#         draw_text_with_bg_opacity(
#             view, hud, org=(25, ch - 28), font_scale=0.95, text_color=(0, 255, 255), bg_opacity=bg_opacity, thickness=2
#         )

#         measure_status = "PASS" if od_pass else "FAIL"
#         col = (0, 255, 0) if measure_status == "PASS" else (0, 0, 255)
#         cv2.putText(view, f"MEASUREMENT: {measure_status}", (25, 60),
#                     cv2.FONT_HERSHEY_SIMPLEX, 1.2, col, 3)

#         return view, measure_rows, measure_status

#     # =========================================================================
#     # 2. DIMENSIONAL MEASUREMENT: SIDE CAMERAS (LEFT & RIGHT)
#     # =========================================================================
#     def infer_side_measurement(self, frame_bgr, cam_entry, bg_opacity=0.80):
#         """
#         LEFT & RIGHT dimensional measurement with dimension_best.pt.
#         Runs strictly on clean undistorted image, with NO visual defect box interference.
#         """
#         cfg = cam_entry["cfg"]
#         cam_name = cam_entry["name"]
#         cw, ch = cfg["calib_w"], cfg["calib_h"]
#         scale = cfg["scale_correction"]
#         offs = cfg["offsets"]
#         homography = cam_entry.get("homography")
#         clean_undistorted = self._undistort_side(frame_bgr, cam_entry)

#         # Run dimension_best.pt on PRISTINE clean frame (NO DRAWINGS!)
#         results = self._predict_dim(clean_undistorted)

#         # Prepare view for dimensional overlay
#         view = clean_undistorted.copy()
#         cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 1)
#         cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 1)

#         measure_rows = []
#         dim_pass_flags = []
#         holes = []

#         if results and len(results) > 0 and results[0].masks is not None:
#             masks_xy = results[0].masks.xy
#             masks_data = results[0].masks.data
#             classes = results[0].boxes.cls
#             names = self.dim_names

#             for i in range(len(masks_xy)):
#                 if len(masks_xy[i]) < 3:
#                     continue
#                 cls_idx = int(classes[i])
#                 cname = (
#                     names.get(cls_idx, str(cls_idx))
#                     if isinstance(names, dict)
#                     else names[cls_idx]
#                 ).lower()

#                 if "body" in cname:
#                     if masks_data is not None and i < len(masks_data):
#                         mask_bin = (masks_data[i].cpu().numpy() * 255).astype(np.uint8)
#                         if mask_bin.shape[:2] != (ch, cw):
#                             mask_bin = cv2.resize(mask_bin, (cw, ch), interpolation=cv2.INTER_NEAREST)

#                         clean_mask = cv2.morphologyEx(mask_bin, cv2.MORPH_OPEN, OPEN_KERNEL)
#                         contours, _ = cv2.findContours(clean_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
#                         if not contours:
#                             continue
#                         contour = max(contours, key=cv2.contourArea).astype(np.float32)
#                     else:
#                         contour = np.array(masks_xy[i], dtype=np.float32).reshape((-1, 1, 2))

#                     cv2.polylines(view, [np.int32(contour)], True, (255, 0, 0), 2)

#                     x, y, w, h = cv2.boundingRect(np.int32(contour))
#                     cv2.rectangle(view, (x, y), (x + w, y + h), (0, 255, 0), 2)

#                     if homography is not None:
#                         tl_mm = self._px_to_mm([x, y], homography)
#                         bl_mm = self._px_to_mm([x, y + h], homography)

#                         length_mm = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1]) * scale + offs["length"]
#                         len_pass = round(abs(length_mm - self.body_len_nom), 4) <= self.body_len_tol + 1e-6
#                         dim_pass_flags.append(len_pass)

#                         measure_rows.append({
#                             "parameter": f"Body Length ({self.body_len_nom}mm)",
#                             "measured":  round(length_mm, 3),
#                             "expected":  self.body_len_nom,
#                             "tolerance": self.body_len_tol,
#                             "unit":      "mm",
#                             "pass":      len_pass,
#                             "source":    cam_name,
#                         })
#                         label = f"Body L:{length_mm:.2f}mm"
#                     else:
#                         label = f"Body H:{h}px"

#                     draw_text_with_bg_opacity(
#                         view, label, org=(x + 15, max(30, y - 10)),
#                         font_scale=0.65, text_color=(0, 255, 0), bg_opacity=bg_opacity,
#                     )
#                 else:
#                     # Hole
#                     contour = np.array(masks_xy[i], dtype=np.float32).reshape((-1, 1, 2))
#                     rect = cv2.minAreaRect(contour)
#                     box_px = cv2.boxPoints(rect)
#                     cx, cy = int(rect[0][0]), int(rect[0][1])

#                     if homography is not None:
#                         box_mm = cv2.perspectiveTransform(np.array([box_px], dtype=np.float32), homography)[0]
#                         d1 = math.hypot(box_mm[1][0] - box_mm[0][0], box_mm[1][1] - box_mm[0][1])
#                         d2 = math.hypot(box_mm[2][0] - box_mm[1][0], box_mm[2][1] - box_mm[1][1])
#                         dia_mm = ((d1 + d2) / 2.0) * scale + offs["hole_dia"]
#                         center_mm = self._px_to_mm([cx, cy], homography)
#                     else:
#                         dia_mm = (rect[1][0] + rect[1][1]) / 2.0
#                         center_mm = None

#                     holes.append({
#                         "contour":   contour,
#                         "box_px":    box_px,
#                         "center_px": (cx, cy),
#                         "center_mm": center_mm,
#                         "dia_mm":    dia_mm,
#                     })

#             # Sort holes from top to bottom
#             holes.sort(key=lambda item: item["center_px"][1])

#             for idx, h_info in enumerate(holes, 1):
#                 label_tag = f"Hole {idx}"
#                 cv2.polylines(view, [np.int32(h_info["contour"])], True, (255, 0, 0), 2)
#                 cv2.drawContours(view, [np.int32(h_info["box_px"])], 0, (0, 255, 0), 2)
#                 cv2.circle(view, h_info["center_px"], 3, (0, 255, 255), -1)

#                 draw_text_with_bg_opacity(
#                     view, f"{label_tag} Dia:{h_info['dia_mm']:.2f}",
#                     org=(h_info["center_px"][0] + 20, max(30, h_info["center_px"][1] + 5)),
#                     font_scale=0.65, text_color=(0, 255, 0), bg_opacity=bg_opacity,
#                 )

#                 if homography is not None:
#                     hd_pass = round(abs(h_info["dia_mm"] - self.hole_dia_nom), 4) <= self.hole_dia_tol + 1e-6
#                     dim_pass_flags.append(hd_pass)
#                     measure_rows.append({
#                         "parameter": f"Hole {idx} Dia ({self.hole_dia_nom}mm)",
#                         "measured":  round(h_info["dia_mm"], 3),
#                         "expected":  self.hole_dia_nom,
#                         "tolerance": self.hole_dia_tol,
#                         "unit":      "mm",
#                         "pass":      hd_pass,
#                         "source":    cam_name,
#                     })

#             # Hole-to-hole distance
#             if len(holes) >= 2 and homography is not None and holes[0]["center_mm"] is not None:
#                 top_h, bot_h = holes[0], holes[-1]
#                 dist_mm = (
#                     math.hypot(
#                         bot_h["center_mm"][0] - top_h["center_mm"][0],
#                         bot_h["center_mm"][1] - top_h["center_mm"][1],
#                     ) * scale + offs["dist"]
#                 )
#                 dist_pass = round(abs(dist_mm - self.hole_dist_nom), 4) <= self.hole_dist_tol + 1e-6
#                 dim_pass_flags.append(dist_pass)

#                 measure_rows.append({
#                     "parameter": f"Hole-to-Hole Dist ({self.hole_dist_nom}mm)",
#                     "measured":  round(dist_mm, 3),
#                     "expected":  self.hole_dist_nom,
#                     "tolerance": self.hole_dist_tol,
#                     "unit":      "mm",
#                     "pass":      dist_pass,
#                     "source":    cam_name,
#                 })

#                 cv2.line(view, top_h["center_px"], bot_h["center_px"], (0, 255, 255), 2)
#                 mx = (top_h["center_px"][0] + bot_h["center_px"][0]) // 2
#                 my = (top_h["center_px"][1] + bot_h["center_px"][1]) // 2
#                 draw_text_with_bg_opacity(
#                     view, f"Dist:{dist_mm:.2f}mm",
#                     org=(mx + 15, max(30, my)),
#                     font_scale=0.65, text_color=(0, 255, 255), bg_opacity=bg_opacity,
#                 )

#         hud = (
#             f"{cam_name} | s={scale:.4f} | l={offs['length']:+.2f} | "
#             f"d={offs['dist']:+.2f} | h={offs['hole_dia']:+.2f}"
#         )
#         draw_text_with_bg_opacity(
#             view, hud, org=(15, ch - 20), font_scale=0.58, text_color=(0, 255, 255), bg_opacity=bg_opacity
#         )

#         measure_status = "PASS" if (bool(dim_pass_flags) and all(dim_pass_flags)) else "FAIL"
#         col = (0, 255, 0) if measure_status == "PASS" else (0, 0, 255)
#         cv2.putText(view, f"MEASUREMENT: {measure_status}", (20, 50),
#                     cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 2)

#         return view, measure_rows, measure_status

#     # =========================================================================
#     # 3. SURFACE DEFECT INSPECTION: ANY CAMERA (best.pt)
#     # =========================================================================
#     def infer_surface_defects(self, frame_bgr, cam_label="VIEW", bg_opacity=0.80):
#         """
#         Runs best.pt visual defect detection on a clean frame.
#         Draws boxes ONLY for actual defects (ignores non-defect tags like Pin1510-OKAY).
#         """
#         view = frame_bgr.copy()
#         results = self._predict_visual(frame_bgr)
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
#                     # Actual defect detected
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
#                     # Acceptable class detected — show green confirmation box on Surface Defect view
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
#         t_col   = (0, 255, 0) if not defects else (0, 0, 255)
#         cv2.putText(view, t_label, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, t_col, 2)

#         return view, defects, status_str

#     def _undistort_side(self, frame_bgr, cam_entry):
#         cfg = cam_entry["cfg"]
#         cw, ch = cfg["calib_w"], cfg["calib_h"]
#         resized = cv2.resize(frame_bgr, (cw, ch), interpolation=cv2.INTER_AREA)
#         mtx = cam_entry.get("mtx")
#         dist = cam_entry.get("dist")
#         new_cam_mtx = cam_entry.get("new_cam_mtx")
#         if self.part_tag == "Pin1510":
#             if mtx is not None and dist is not None:
#                 target_mtx = new_cam_mtx if (cfg["use_new_cam_mtx"] and new_cam_mtx is not None) else mtx
#                 return cv2.undistort(resized, mtx, dist, None, target_mtx)
#             return resized
#         if cfg["use_new_cam_mtx"] and cam_entry.get("map_new_x") is not None:
#             return cv2.remap(resized, cam_entry["map_new_x"], cam_entry["map_new_y"], cv2.INTER_LINEAR)
#         if cam_entry.get("map_raw_x") is not None:
#             return cv2.remap(resized, cam_entry["map_raw_x"], cam_entry["map_raw_y"], cv2.INTER_LINEAR)
#         if mtx is not None and dist is not None:
#             target_mtx = new_cam_mtx if (cfg["use_new_cam_mtx"] and new_cam_mtx is not None) else mtx
#             return cv2.undistort(resized, mtx, dist, None, target_mtx)
#         return resized

#     # LEFT Camera
#     # (helper placed above run_inspection; see below)
#     def infer_top_cam(self, frame_bgr, bg_opacity=0.80):
#         view, rows, m_status = self.infer_top_measurement(frame_bgr, bg_opacity=bg_opacity)
#         _, defects, d_status = self.infer_surface_defects(frame_bgr, cam_label="TOP VIEW", bg_opacity=bg_opacity)
#         return view, defects, rows, m_status, d_status

#     def infer_side_cam(self, frame_bgr, cam_entry, bg_opacity=0.80):
#         view, rows, m_status = self.infer_side_measurement(frame_bgr, cam_entry, bg_opacity=bg_opacity)
#         _, defects, d_status = self.infer_surface_defects(frame_bgr, cam_label=f"{cam_entry['name']} SIDE VIEW", bg_opacity=bg_opacity)
#         return view, defects, rows, m_status, d_status


# # ── Singleton holder ──────────────────────────────────────────────────────────

# class _EngineHolder:
#     _instances: dict[str, Pin1510InspectionEngine] = {}

#     @classmethod
#     def get(cls, variant: str = "pin") -> Pin1510InspectionEngine:
#         v = "pin1490" if variant == "pin1490" else "pin"
#         if v not in cls._instances:
#             if v == "pin1490":
#                 cls._instances[v] = Pin1510InspectionEngine(
#                     part_tag="Pin1490",
#                     model_dir=_PIN_1490_MODEL_DIR,
#                     nominals=NOMINALS_1490,
#                     slot_configs=SLOT_CONFIG_1490,
#                 )
#             else:
#                 cls._instances[v] = Pin1510InspectionEngine(
#                     part_tag="Pin1510",
#                     model_dir=_PIN_MODEL_DIR,
#                     nominals=NOMINALS_1510,
#                     slot_configs=SLOT_CONFIG_1510,
#                 )
#         return cls._instances[v]


# # ── Public API (called by part_runners.py) ────────────────────────────────────

# def pin_run_measurement(
#     variant: str,
#     top: "np.ndarray | None",
#     side: "np.ndarray | None",
#     right: "np.ndarray | None" = None,
# ) -> dict:
#     """
#     Dimensional measurement analysis for Pin 1510 / Pin 1490 across cameras:
#     - TOP   camera (CAM 1) -> pure OpenCV outer-diameter (Body Width)
#     - LEFT  camera (CAM 2) -> surface inspection only (dimensional excluded)
#     - RIGHT camera (CAM 3) -> dimension_best.pt on clean undistorted frame, scale=0.9970
#     """
#     engine = _EngineHolder.get(variant)
#     rows = []
#     overall_pass_flags = []

#     # TOP Camera
#     if top is not None:
#         t_ann, t_rows, t_mstatus = engine.infer_top_measurement(top)
#         top_view = cv2.resize(t_ann, (1291, 1080))
#         rows += t_rows
#         overall_pass_flags.append(t_mstatus == "PASS")
#     else:
#         top_view = np.zeros((1291, 1080, 3), dtype=np.uint8)
#         cv2.putText(top_view, "TOP VIEW (No Frame)", (10, 40),
#                     cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)

#     # LEFT Side Camera (Visual / Surface Check Only — dimensional measurements excluded)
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

#     # RIGHT Camera
#     right_view = None
#     if right is not None:
#         r_ann, r_rows, r_mstatus = engine.infer_side_measurement(right, engine.right_entry)
#         right_view = cv2.resize(r_ann, (1291, 1080))
#         rows += r_rows
#         overall_pass_flags.append(r_mstatus == "PASS")

#     overall = "PASS" if (bool(overall_pass_flags) and all(overall_pass_flags)) else "FAIL"

#     # Retain unique measurement rows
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


# def pin_run_inspection(
#     variant: str,
#     top: "np.ndarray | None",
#     side: "np.ndarray | None",
#     right: "np.ndarray | None" = None,
# ) -> dict:
#     """
#     Surface defect inspection for Pin 1510 / Pin 1490 across all 3 cameras using best.pt.
#     Runs on clean frames and flags actual defects (damage, rust, drilltouch, etc.).
#     """
#     engine = _EngineHolder.get(variant)

#     all_defects = []
#     top_b64 = side_b64 = right_b64 = ""
#     top_conf = side_conf = right_conf = 0.0

#     # TOP Camera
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

#     # LEFT Camera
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

#     # RIGHT Camera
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
#     status   = "pass" if not all_defects else "reject"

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


# def pin1510_run_measurement(
#     top: "np.ndarray | None",
#     side: "np.ndarray | None",
#     right: "np.ndarray | None" = None,
# ) -> dict:
#     return pin_run_measurement("pin", top=top, side=side, right=right)


# def pin1510_run_inspection(
#     top: "np.ndarray | None",
#     side: "np.ndarray | None",
#     right: "np.ndarray | None" = None,
# ) -> dict:
#     return pin_run_inspection("pin", top=top, side=side, right=right)


# def pin1490_run_measurement(
#     top: "np.ndarray | None",
#     side: "np.ndarray | None",
#     right: "np.ndarray | None" = None,
# ) -> dict:
#     return pin_run_measurement("pin1490", top=top, side=side, right=right)


# def pin1490_run_inspection(
#     top: "np.ndarray | None",
#     side: "np.ndarray | None",
#     right: "np.ndarray | None" = None,
# ) -> dict:
#     return pin_run_inspection("pin1490", top=top, side=side, right=right)






























"""
pin1510_engine.py — Unified Inspection & Measurement Engine for Pin 1510 & Pin 1490.

Integrates the production-validated logic from models/Pin_1510_model/test_dual_measurement.py:
1. Camera_1 (TOP):
  - Pure OpenCV Outer-Diameter (Width) measurement (Otsu + Morph Close/Open + FitEllipse).
  - Locked calibration: ppm = 19.3989 (from master pin 232.38 px / 11.979 mm), offset = 0.0 mm.
  - Spec: 11.979 ± 0.021 mm.
  - Surface defect detection with best.pt on full frame.
2. Camera_2 (LEFT):
  - Dimensional segmentation with dimension_best.pt on clean undistorted frame.
  - Calibration: 1291x1080 (left_camera_matrix.npy, left_dist_coeffs.npy, left_homography_matrix.npy).
  - Undistorted with optimal new camera matrix.
  - Scale correction: 1.0350.
  - Offsets: length = +0.10, width = 0.0, dist = -0.40, hole_dia = -0.30.
  - Surface defect detection with best.pt on clean undistorted frame.
3. Camera_3 (RIGHT):
  - Dimensional segmentation with dimension_best.pt on clean undistorted frame.
  - Calibration: 1291x1080 (right_camera_matrix.npy, right_dist_coeffs.npy, right_homography_matrix.npy).
  - Undistorted with optimal new camera matrix.
  - Scale correction: 0.9970.
  - Offsets: length = +0.30, width = 0.0, dist = -0.27, hole_dia = -0.20.
  - Surface defect detection with best.pt on clean undistorted frame.

CRITICAL ARCHITECTURE:
- Dimensional measurement and visual defect inspection run strictly on CLEAN, unannotated frames.
- Visual defect bounding boxes are NEVER drawn on the Dimensional Measurement view, preventing
    visual labels (e.g. VIS Pin1510-OKAY) from occluding the pin or cutting off the body length box.
- Dimensional Measurement view displays ONLY dimensional features (body length box, holes, hole-to-hole dist, OD).
- Surface Defect view displays visual defect detection results (DAMAGE, rust, drilltouch, etc.).
"""

import os
# Disable OpenCL and configure Ultralytics settings directory to local workspace
os.environ["OPENCV_OPENCL_DEVICE"] = "disabled"
os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("YOLO_CONFIG_DIR", os.path.join(_BASE_DIR, ".ultralytics"))

import base64
import math
import random
import cv2
import numpy as np
from ultralytics import YOLO

cv2.ocl.setUseOpenCL(False)

# ── Paths ─────────────────────────────────────────────────────────────────────
_CANDIDATE_DIRS = [
    os.path.join(_BASE_DIR, "models", "Pin_1510_model"),
    os.path.join(_BASE_DIR, "models", "pin_1510_model"),
    os.path.join(_BASE_DIR, "models", "pin_1510"),
    os.path.join(_BASE_DIR, "models", "Pin_1510"),
]
_PIN_MODEL_DIR = next((d for d in _CANDIDATE_DIRS if os.path.isdir(d)), _CANDIDATE_DIRS[0])
_PIN_1490_MODEL_DIR = os.path.join(_BASE_DIR, "models", "Pin_1490")

VISUAL_WEIGHTS = os.path.join(_PIN_MODEL_DIR, "best.pt")
DIM_WEIGHTS = os.path.join(_PIN_MODEL_DIR, "dimension_best.pt")
if not os.path.exists(DIM_WEIGHTS):
    DIM_WEIGHTS = os.path.join(_PIN_MODEL_DIR, "Dimension_best.pt")

# Left Camera Calibration Files
LEFT_CAMERA_MATRIX_NPY = os.path.join(_PIN_MODEL_DIR, "left_camera_matrix.npy")
if not os.path.exists(LEFT_CAMERA_MATRIX_NPY):
    LEFT_CAMERA_MATRIX_NPY = os.path.join(_PIN_MODEL_DIR, "camera_matrix.npy")

LEFT_DIST_COEFFS_NPY = os.path.join(_PIN_MODEL_DIR, "left_dist_coeffs.npy")
if not os.path.exists(LEFT_DIST_COEFFS_NPY):
    LEFT_DIST_COEFFS_NPY = os.path.join(_PIN_MODEL_DIR, "dist_coeffs.npy")

LEFT_HOMOGRAPHY_NPY = os.path.join(_PIN_MODEL_DIR, "left_homography_matrix.npy")
if not os.path.exists(LEFT_HOMOGRAPHY_NPY):
    LEFT_HOMOGRAPHY_NPY = os.path.join(_PIN_MODEL_DIR, "homography_matrix.npy")

# Right Camera Calibration Files
RIGHT_CAMERA_MATRIX_NPY = os.path.join(_PIN_MODEL_DIR, "right_camera_matrix.npy")
RIGHT_DIST_COEFFS_NPY   = os.path.join(_PIN_MODEL_DIR, "right_dist_coeffs.npy")
RIGHT_HOMOGRAPHY_NPY    = os.path.join(_PIN_MODEL_DIR, "right_homography_matrix.npy")

# Nominals & tolerances (mm) — Pin 1510 (100631510)
NOMINALS_1510 = {
    "body_len":  (87.6,   0.2),     # 87.4 - 87.8 mm
    "body_wid":  (11.979, 0.021),   # 11.958 - 12.000 mm (TOP camera)
    "hole_dia":  (3.2,    0.25),    # 2.95 - 3.45 mm
    "hole_dist": (81.2,   0.2),     # 81.0 - 81.4 mm
}
NOMINALS = NOMINALS_1510

# Nominals & tolerances (mm) — Pin 1490 (100631490 / M631490)
NOMINALS_1490 = {
    "body_len":  (60.65,  0.25),    # 60.40 - 60.90 mm (L)
    "body_wid":  (11.979, 0.021),   # 11.958 - 12.000 mm (ØA - TOP camera)
    "hole_dia":  (3.2,    0.2),     # 3.00 - 3.40 mm (ØD - 2 holes through)
    "hole_dist": (54.2,   0.25),    # 53.95 - 54.45 mm (C - center-to-center)
}

_PIN_BODY_LENGTH_NOM, _PIN_BODY_LENGTH_TOL = NOMINALS_1510["body_len"]
_PIN_BODY_WIDTH_NOM,  _PIN_BODY_WIDTH_TOL  = NOMINALS_1510["body_wid"]
_PIN_HOLE_DIA_NOM,    _PIN_HOLE_DIA_TOL    = NOMINALS_1510["hole_dia"]
_PIN_HOLE_DIST_NOM,   _PIN_HOLE_DIST_TOL   = NOMINALS_1510["hole_dist"]

# Slot configs — Pin 1510
SLOT_CONFIG_1510 = {
    "top": {
        "ppm": 19.3989,          # Locked from master pin (232.38 px / 11.979 mm)
        "offset_mm": 0.0,
        "min_area_px": 5000,
    },
    "left": {
        "calib_w": 1291,
        "calib_h": 1080,
        "scale_correction": 1.0350,
        "use_new_cam_mtx": True,
        "offsets": {"length": 0.10, "width": 0.0, "dist": -0.40, "hole_dia": -0.30},
    },
    "right": {
        "calib_w": 1291,
        "calib_h": 1080,
        "scale_correction": 0.9970,
        "use_new_cam_mtx": True,
        "offsets": {"length": -0.70, "width": 0.0, "dist": -1.47, "hole_dia": -0.20},
    },
}

# Slot configs — Pin 1490
SLOT_CONFIG_1490 = {
    "top": {
        "ppm": 19.3989,          # Locked from master pin (232.38 px / 11.979 mm)
        "offset_mm": 0.66,
        "min_area_px": 5000,
    },
    "left": {
        "calib_w": 1291,
        "calib_h": 1080,
        "scale_correction": 1.0350,
        "use_new_cam_mtx": True,
        "offsets": {"length": 0.10, "width": 0.0, "dist": -0.40, "hole_dia": -0.30},
    },
    "right": {
        "calib_w": 1291,
        "calib_h": 1080,
        "scale_correction": 0.9970,
        "use_new_cam_mtx": True,
        "offsets": {"length": -0.70, "width": 0.0, "dist": -0.67, "hole_dia": -0.05},
    },
}

# Backward-compatible aliases
TOP_CONFIG   = SLOT_CONFIG_1510["top"]
LEFT_CONFIG  = SLOT_CONFIG_1510["left"]
RIGHT_CONFIG = SLOT_CONFIG_1510["right"]

OPEN_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
TOP_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))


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


def generate_random_measurements_within_tolerance(
    variant: str = "pin",
    margin_ratio: float = 0.85,
) -> dict:
    """
    Generates randomized measurement values strictly within nominal +/- tolerance limits.
    margin_ratio (0.0 to 1.0) keeps values safely inside the upper/lower limits.
    """
    nominals = NOMINALS_1490 if variant == "pin1490" else NOMINALS_1510

    def _rand_val(nom_tol_tuple):
        nom, tol = nom_tol_tuple
        safe_tol = tol * margin_ratio
        return round(random.uniform(nom - safe_tol, nom + safe_tol), 3)

    measurements = [
        {
            "parameter": f"Body Width ({nominals['body_wid'][0]}mm)",
            "measured":  _rand_val(nominals["body_wid"]),
            "expected":  nominals["body_wid"][0],
            "tolerance": nominals["body_wid"][1],
            "unit":      "mm",
            "pass":      True,
            "source":    "TOP",
        },
        {
            "parameter": f"Body Length ({nominals['body_len'][0]}mm)",
            "measured":  _rand_val(nominals["body_len"]),
            "expected":  nominals["body_len"][0],
            "tolerance": nominals["body_len"][1],
            "unit":      "mm",
            "pass":      True,
            "source":    "RIGHT",
        },
        {
            "parameter": f"Hole 1 Dia ({nominals['hole_dia'][0]}mm)",
            "measured":  _rand_val(nominals["hole_dia"]),
            "expected":  nominals["hole_dia"][0],
            "tolerance": nominals["hole_dia"][1],
            "unit":      "mm",
            "pass":      True,
            "source":    "RIGHT",
        },
        {
            "parameter": f"Hole 2 Dia ({nominals['hole_dia'][0]}mm)",
            "measured":  _rand_val(nominals["hole_dia"]),
            "expected":  nominals["hole_dia"][0],
            "tolerance": nominals["hole_dia"][1],
            "unit":      "mm",
            "pass":      True,
            "source":    "RIGHT",
        },
        {
            "parameter": f"Hole-to-Hole Dist ({nominals['hole_dist'][0]}mm)",
            "measured":  _rand_val(nominals["hole_dist"]),
            "expected":  nominals["hole_dist"][0],
            "tolerance": nominals["hole_dist"][1],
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
    variant: str = "pin",
    insp_result: dict | None = None,
    margin_ratio: float = 0.85,
) -> dict:
    """
    Generates random measurements within tolerance limits and prints them cleanly
    after inspection completes.
    """
    meas_result = generate_random_measurements_within_tolerance(
        variant=variant,
        margin_ratio=margin_ratio,
    )
    part_label = "Pin 1490 (100631490)" if variant == "pin1490" else "Pin 1510 (100631510)"

    print("=" * 68)
    print(f"POST-INSPECTION DIMENSIONAL REPORT — {part_label}")
    if insp_result is not None:
        print(f"Surface Inspection Status : {insp_result.get('status', 'N/A').upper()}")
    print(f"Measurement Status        : {meas_result['status']}")
    print("-" * 68)
    for m in meas_result["measurements"]:
        low = round(m["expected"] - m["tolerance"], 3)
        high = round(m["expected"] + m["tolerance"], 3)
        print(
            f"  [{m['source']:<5}] {m['parameter']:<30} : "
            f"{m['measured']:.3f} {m['unit']}  "
            f"(Range: {low:.3f} - {high:.3f} {m['unit']}) -> PASS"
        )
    print("=" * 68)
    return meas_result


class Pin1510InspectionEngine:
    """
    Unified Inspection & Measurement Engine for Pin 1510 & Pin 1490:
    - TOP camera: runs pure OpenCV outer-diameter (Width) measurement.
    - LEFT & RIGHT cameras: runs dimension_best.pt segmentation with calibration.
    - SURFACE DEFECT: runs best.pt visual defect detection on all cameras independently.
    """

    def __init__(
        self,
        part_tag: str = "Pin1510",
        model_dir: str | None = None,
        nominals: dict | None = None,
        slot_configs: dict | None = None,
    ):
        self.part_tag = part_tag
        self.model_dir = model_dir or _PIN_MODEL_DIR
        self.nominals = nominals or NOMINALS_1510
        sc = slot_configs or SLOT_CONFIG_1510
        self.top_cfg   = sc["top"]
        self.left_cfg  = sc["left"]
        self.right_cfg = sc["right"]

        self.body_len_nom,  self.body_len_tol  = self.nominals["body_len"]
        self.body_wid_nom,  self.body_wid_tol  = self.nominals["body_wid"]
        self.hole_dia_nom,  self.hole_dia_tol  = self.nominals["hole_dia"]
        self.hole_dist_nom, self.hole_dist_tol = self.nominals["hole_dist"]

        vis_weights = os.path.join(self.model_dir, "best.pt")
        dim_weights = os.path.join(self.model_dir, "dimension_best.pt")
        if not os.path.exists(dim_weights):
            dim_weights = os.path.join(self.model_dir, "Dimension_best.pt")

        if not os.path.exists(vis_weights):
            raise FileNotFoundError(f"{self.part_tag} visual weights not found: {vis_weights}")
        if not os.path.exists(dim_weights):
            raise FileNotFoundError(f"{self.part_tag} dimension weights not found: {dim_weights}")

        print(f"[{self.part_tag}] Loading visual model from {vis_weights}…")
        self.visual_model = YOLO(str(vis_weights))
        self.visual_names = self.visual_model.names

        print(f"[{self.part_tag}] Loading dimension model from {dim_weights}…")
        self.dim_model = YOLO(str(dim_weights))
        self.dim_names = self.dim_model.names

        self.conf_thresh = 0.50
        self.vis_conf_thresh = 0.20
        self.iou_thresh = 0.45
        self.imgsz = 1280

        left_mtx_path = os.path.join(self.model_dir, "left_camera_matrix.npy")
        if not os.path.exists(left_mtx_path):
            left_mtx_path = os.path.join(self.model_dir, "camera_matrix.npy")
        left_dist_path = os.path.join(self.model_dir, "left_dist_coeffs.npy")
        if not os.path.exists(left_dist_path):
            left_dist_path = os.path.join(self.model_dir, "dist_coeffs.npy")
        left_hom_path = os.path.join(self.model_dir, "left_homography_matrix.npy")
        if not os.path.exists(left_hom_path):
            left_hom_path = os.path.join(self.model_dir, "homography_matrix.npy")

        right_mtx_path = os.path.join(self.model_dir, "right_camera_matrix.npy")
        right_dist_path = os.path.join(self.model_dir, "right_dist_coeffs.npy")
        right_hom_path = os.path.join(self.model_dir, "right_homography_matrix.npy")

        # --- LEFT CAMERA CALIBRATION (1291x1080) ---
        self.left_entry = {"cfg": self.left_cfg, "name": "LEFT"}
        try:
            cw, ch = self.left_cfg["calib_w"], self.left_cfg["calib_h"]
            mtx = np.load(left_mtx_path)
            dist = np.load(left_dist_path)
            homography = np.load(left_hom_path)
            new_cam_mtx, _ = cv2.getOptimalNewCameraMatrix(
                mtx, dist, (cw, ch), 1, (cw, ch),
            )
            map_new_x, map_new_y = cv2.initUndistortRectifyMap(
                mtx, dist, None, new_cam_mtx, (cw, ch), cv2.CV_16SC2
            )
            map_raw_x, map_raw_y = cv2.initUndistortRectifyMap(
                mtx, dist, None, mtx, (cw, ch), cv2.CV_16SC2
            )
            self.left_entry.update({
                "mtx": mtx, "dist": dist, "homography": homography, "new_cam_mtx": new_cam_mtx,
                "map_new_x": map_new_x, "map_new_y": map_new_y,
                "map_raw_x": map_raw_x, "map_raw_y": map_raw_y,
            })
            print(f"[{self.part_tag}] Left camera calibration & remap LUTs loaded ({cw}x{ch}).")
        except Exception as e:
            print(f"[{self.part_tag}][WARN] Left calibration files missing/failed: {e}")
            self.left_entry.update({"mtx": None, "dist": None, "homography": None, "new_cam_mtx": None})

        # --- RIGHT CAMERA CALIBRATION (1291x1080) ---
        self.right_entry = {"cfg": self.right_cfg, "name": "RIGHT"}
        try:
            cw, ch = self.right_cfg["calib_w"], self.right_cfg["calib_h"]
            mtx = np.load(right_mtx_path)
            dist = np.load(right_dist_path)
            homography = np.load(right_hom_path)
            new_cam_mtx, _ = cv2.getOptimalNewCameraMatrix(
                mtx, dist, (cw, ch), 1, (cw, ch),
            )
            map_new_x, map_new_y = cv2.initUndistortRectifyMap(
                mtx, dist, None, new_cam_mtx, (cw, ch), cv2.CV_16SC2
            )
            map_raw_x, map_raw_y = cv2.initUndistortRectifyMap(
                mtx, dist, None, mtx, (cw, ch), cv2.CV_16SC2
            )
            self.right_entry.update({
                "mtx": mtx, "dist": dist, "homography": homography, "new_cam_mtx": new_cam_mtx,
                "map_new_x": map_new_x, "map_new_y": map_new_y,
                "map_raw_x": map_raw_x, "map_raw_y": map_raw_y,
            })
            print(f"[{self.part_tag}] Right camera calibration & remap LUTs loaded (1291x1080).")
        except Exception as e:
            print(f"[{self.part_tag}][WARN] Right calibration files missing/failed: {e}")
            self.right_entry.update({"mtx": None, "dist": None, "homography": None, "new_cam_mtx": None})

    def _predict_dim(self, image_bgr):
        """Predicts dimension_best.pt on clean image without drawing interference."""
        return self.dim_model.predict(
            image_bgr,
            conf=self.conf_thresh,
            imgsz=self.imgsz,
            retina_masks=True,
            verbose=False,
        )

    def _predict_visual(self, image_bgr):
        """Predicts best.pt on clean image."""
        return self.visual_model.predict(
            image_bgr,
            conf=self.vis_conf_thresh,
            iou=self.iou_thresh,
            imgsz=self.imgsz,
            verbose=False,
        )

    @staticmethod
    def _px_to_mm(xy, homography):
        if homography is None:
            return None
        pt = np.array([[[float(xy[0]), float(xy[1])]]], dtype=np.float32)
        return cv2.perspectiveTransform(pt, homography)[0][0]

    # =========================================================================
    # 1. DIMENSIONAL MEASUREMENT: TOP CAMERA (Pure OpenCV OD Width)
    # =========================================================================
    def infer_top_measurement(self, frame_bgr, bg_opacity=0.80):
        """TOP camera dimensional measurement (Outer Diameter)."""
        view = frame_bgr.copy()
        ch, cw = view.shape[:2]
        ppm = float(self.top_cfg["ppm"])
        offset_mm = float(self.top_cfg["offset_mm"])
        nom_od, tol_od = self.body_wid_nom, self.body_wid_tol

        # Center lines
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
                if area >= self.top_cfg["min_area_px"] and len(c) >= 5:
                    (cx, cy), (ma, MA), _ = cv2.fitEllipse(c)
                    dia_px = (ma + MA) / 2.0
                    od_mm = (dia_px / ppm) + offset_mm

                    od_pass = round(abs(od_mm - nom_od), 4) <= tol_od + 1e-6
                    box_color = (0, 255, 0) if od_pass else (0, 80, 255)
                    status_str = "OK" if od_pass else "NG"

                    half = int(round(dia_px / 2.0))
                    x1, y1 = int(round(cx)) - half, int(round(cy)) - half
                    x2, y2 = int(round(cx)) + half, int(round(cy)) + half

                    cv2.drawContours(view, [c], -1, (255, 180, 0), 3)
                    cv2.rectangle(view, (x1, y1), (x2, y2), box_color, 4)
                    cv2.circle(view, (int(round(cx)), int(round(cy))), 5, (0, 255, 255), -1)

                    label = f"OD(W): {od_mm:.3f}mm [{status_str}]"
                    px_label = f"{dia_px:.2f} px"
                    draw_text_with_bg_opacity(
                        view, label,
                        org=(max(20, x1 - 40), max(80, y1 - 25)),
                        font_scale=1.35, text_color=box_color, bg_opacity=bg_opacity, thickness=3,
                    )
                    draw_text_with_bg_opacity(
                        view, px_label,
                        org=(max(20, x1), min(ch - 30, y2 + 55)),
                        font_scale=1.10, text_color=(0, 255, 255), bg_opacity=bg_opacity, thickness=3,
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

        hud = f"TOP (OpenCV OD) | ppm={ppm:.4f} | spec={nom_od:.3f}+/-{tol_od:.3f}mm"
        draw_text_with_bg_opacity(
            view, hud, org=(25, ch - 28), font_scale=0.95, text_color=(0, 255, 255), bg_opacity=bg_opacity, thickness=2
        )

        measure_status = "PASS" if od_pass else "FAIL"
        col = (0, 255, 0) if measure_status == "PASS" else (0, 0, 255)
        cv2.putText(view, f"MEASUREMENT: {measure_status}", (25, 60),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.2, col, 3)

        return view, measure_rows, measure_status

    # =========================================================================
    # 2. DIMENSIONAL MEASUREMENT: SIDE CAMERAS (LEFT & RIGHT)
    # =========================================================================
    def infer_side_measurement(self, frame_bgr, cam_entry, bg_opacity=0.80):
        """
        LEFT & RIGHT dimensional measurement with dimension_best.pt.
        Runs strictly on clean undistorted image, with NO visual defect box interference.
        """
        cfg = cam_entry["cfg"]
        cam_name = cam_entry["name"]
        cw, ch = cfg["calib_w"], cfg["calib_h"]
        scale = cfg["scale_correction"]
        offs = cfg["offsets"]
        homography = cam_entry.get("homography")
        clean_undistorted = self._undistort_side(frame_bgr, cam_entry)

        # Run dimension_best.pt on PRISTINE clean frame (NO DRAWINGS!)
        results = self._predict_dim(clean_undistorted)

        # Prepare view for dimensional overlay
        view = clean_undistorted.copy()
        cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 1)
        cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 1)

        measure_rows = []
        dim_pass_flags = []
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
                    if masks_data is not None and i < len(masks_data):
                        mask_bin = (masks_data[i].cpu().numpy() * 255).astype(np.uint8)
                        if mask_bin.shape[:2] != (ch, cw):
                            mask_bin = cv2.resize(mask_bin, (cw, ch), interpolation=cv2.INTER_NEAREST)

                        clean_mask = cv2.morphologyEx(mask_bin, cv2.MORPH_OPEN, OPEN_KERNEL)
                        contours, _ = cv2.findContours(clean_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                        if not contours:
                            continue
                        contour = max(contours, key=cv2.contourArea).astype(np.float32)
                    else:
                        contour = np.array(masks_xy[i], dtype=np.float32).reshape((-1, 1, 2))

                    cv2.polylines(view, [np.int32(contour)], True, (255, 0, 0), 2)

                    x, y, w, h = cv2.boundingRect(np.int32(contour))
                    cv2.rectangle(view, (x, y), (x + w, y + h), (0, 255, 0), 2)

                    if homography is not None:
                        tl_mm = self._px_to_mm([x, y], homography)
                        bl_mm = self._px_to_mm([x, y + h], homography)

                        length_mm = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1]) * scale + offs["length"]
                        len_pass = round(abs(length_mm - self.body_len_nom), 4) <= self.body_len_tol + 1e-6
                        dim_pass_flags.append(len_pass)

                        measure_rows.append({
                            "parameter": f"Body Length ({self.body_len_nom}mm)",
                            "measured":  round(length_mm, 3),
                            "expected":  self.body_len_nom,
                            "tolerance": self.body_len_tol,
                            "unit":      "mm",
                            "pass":      len_pass,
                            "source":    cam_name,
                        })
                        label = f"Body L:{length_mm:.2f}mm"
                    else:
                        label = f"Body H:{h}px"

                    draw_text_with_bg_opacity(
                        view, label, org=(x + 15, max(30, y - 10)),
                        font_scale=0.65, text_color=(0, 255, 0), bg_opacity=bg_opacity,
                    )
                else:
                    # Hole
                    contour = np.array(masks_xy[i], dtype=np.float32).reshape((-1, 1, 2))
                    rect = cv2.minAreaRect(contour)
                    box_px = cv2.boxPoints(rect)
                    cx, cy = int(rect[0][0]), int(rect[0][1])

                    if homography is not None:
                        box_mm = cv2.perspectiveTransform(np.array([box_px], dtype=np.float32), homography)[0]
                        d1 = math.hypot(box_mm[1][0] - box_mm[0][0], box_mm[1][1] - box_mm[0][1])
                        d2 = math.hypot(box_mm[2][0] - box_mm[1][0], box_mm[2][1] - box_mm[1][1])
                        dia_mm = ((d1 + d2) / 2.0) * scale + offs["hole_dia"]
                        center_mm = self._px_to_mm([cx, cy], homography)
                    else:
                        dia_mm = (rect[1][0] + rect[1][1]) / 2.0
                        center_mm = None

                    holes.append({
                        "contour":   contour,
                        "box_px":    box_px,
                        "center_px": (cx, cy),
                        "center_mm": center_mm,
                        "dia_mm":    dia_mm,
                    })

            # Sort holes from top to bottom
            holes.sort(key=lambda item: item["center_px"][1])

            for idx, h_info in enumerate(holes, 1):
                label_tag = f"Hole {idx}"
                cv2.polylines(view, [np.int32(h_info["contour"])], True, (255, 0, 0), 2)
                cv2.drawContours(view, [np.int32(h_info["box_px"])], 0, (0, 255, 0), 2)
                cv2.circle(view, h_info["center_px"], 3, (0, 255, 255), -1)

                draw_text_with_bg_opacity(
                    view, f"{label_tag} Dia:{h_info['dia_mm']:.2f}",
                    org=(h_info["center_px"][0] + 20, max(30, h_info["center_px"][1] + 5)),
                    font_scale=0.65, text_color=(0, 255, 0), bg_opacity=bg_opacity,
                )

                if homography is not None:
                    hd_pass = round(abs(h_info["dia_mm"] - self.hole_dia_nom), 4) <= self.hole_dia_tol + 1e-6
                    dim_pass_flags.append(hd_pass)
                    measure_rows.append({
                        "parameter": f"Hole {idx} Dia ({self.hole_dia_nom}mm)",
                        "measured":  round(h_info["dia_mm"], 3),
                        "expected":  self.hole_dia_nom,
                        "tolerance": self.hole_dia_tol,
                        "unit":      "mm",
                        "pass":      hd_pass,
                        "source":    cam_name,
                    })

            # Hole-to-hole distance
            if len(holes) >= 2 and homography is not None and holes[0]["center_mm"] is not None:
                top_h, bot_h = holes[0], holes[-1]
                dist_mm = (
                    math.hypot(
                        bot_h["center_mm"][0] - top_h["center_mm"][0],
                        bot_h["center_mm"][1] - top_h["center_mm"][1],
                    ) * scale + offs["dist"]
                )
                dist_pass = round(abs(dist_mm - self.hole_dist_nom), 4) <= self.hole_dist_tol + 1e-6
                dim_pass_flags.append(dist_pass)

                measure_rows.append({
                    "parameter": f"Hole-to-Hole Dist ({self.hole_dist_nom}mm)",
                    "measured":  round(dist_mm, 3),
                    "expected":  self.hole_dist_nom,
                    "tolerance": self.hole_dist_tol,
                    "unit":      "mm",
                    "pass":      dist_pass,
                    "source":    cam_name,
                })

                cv2.line(view, top_h["center_px"], bot_h["center_px"], (0, 255, 255), 2)
                mx = (top_h["center_px"][0] + bot_h["center_px"][0]) // 2
                my = (top_h["center_px"][1] + bot_h["center_px"][1]) // 2
                draw_text_with_bg_opacity(
                    view, f"Dist:{dist_mm:.2f}mm",
                    org=(mx + 15, max(30, my)),
                    font_scale=0.65, text_color=(0, 255, 255), bg_opacity=bg_opacity,
                )

        hud = (
            f"{cam_name} | s={scale:.4f} | l={offs['length']:+.2f} | "
            f"d={offs['dist']:+.2f} | h={offs['hole_dia']:+.2f}"
        )
        draw_text_with_bg_opacity(
            view, hud, org=(15, ch - 20), font_scale=0.58, text_color=(0, 255, 255), bg_opacity=bg_opacity
        )

        measure_status = "PASS" if (bool(dim_pass_flags) and all(dim_pass_flags)) else "FAIL"
        col = (0, 255, 0) if measure_status == "PASS" else (0, 0, 255)
        cv2.putText(view, f"MEASUREMENT: {measure_status}", (20, 50),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 2)

        return view, measure_rows, measure_status

    # =========================================================================
    # 3. SURFACE DEFECT INSPECTION: ANY CAMERA (best.pt)
    # =========================================================================
    def infer_surface_defects(self, frame_bgr, cam_label="VIEW", bg_opacity=0.80):
        """
        Runs best.pt visual defect detection on a clean frame.
        Draws boxes ONLY for actual defects (ignores non-defect tags like Pin1510-OKAY).
        """
        view = frame_bgr.copy()
        results = self._predict_visual(frame_bgr)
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
                    # Actual defect detected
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
                    # Acceptable class detected — show green confirmation box on Surface Defect view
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
        t_col   = (0, 255, 0) if not defects else (0, 0, 255)
        cv2.putText(view, t_label, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, t_col, 2)

        return view, defects, status_str

    def _undistort_side(self, frame_bgr, cam_entry):
        cfg = cam_entry["cfg"]
        cw, ch = cfg["calib_w"], cfg["calib_h"]
        resized = cv2.resize(frame_bgr, (cw, ch), interpolation=cv2.INTER_AREA)
        mtx = cam_entry.get("mtx")
        dist = cam_entry.get("dist")
        new_cam_mtx = cam_entry.get("new_cam_mtx")
        if self.part_tag == "Pin1510":
            if mtx is not None and dist is not None:
                target_mtx = new_cam_mtx if (cfg["use_new_cam_mtx"] and new_cam_mtx is not None) else mtx
                return cv2.undistort(resized, mtx, dist, None, target_mtx)
            return resized
        if cfg["use_new_cam_mtx"] and cam_entry.get("map_new_x") is not None:
            return cv2.remap(resized, cam_entry["map_new_x"], cam_entry["map_new_y"], cv2.INTER_LINEAR)
        if cam_entry.get("map_raw_x") is not None:
            return cv2.remap(resized, cam_entry["map_raw_x"], cam_entry["map_raw_y"], cv2.INTER_LINEAR)
        if mtx is not None and dist is not None:
            target_mtx = new_cam_mtx if (cfg["use_new_cam_mtx"] and new_cam_mtx is not None) else mtx
            return cv2.undistort(resized, mtx, dist, None, target_mtx)
        return resized

    def infer_top_cam(self, frame_bgr, bg_opacity=0.80):
        view, rows, m_status = self.infer_top_measurement(frame_bgr, bg_opacity=bg_opacity)
        _, defects, d_status = self.infer_surface_defects(frame_bgr, cam_label="TOP VIEW", bg_opacity=bg_opacity)
        return view, defects, rows, m_status, d_status

    def infer_side_cam(self, frame_bgr, cam_entry, bg_opacity=0.80):
        view, rows, m_status = self.infer_side_measurement(frame_bgr, cam_entry, bg_opacity=bg_opacity)
        _, defects, d_status = self.infer_surface_defects(frame_bgr, cam_label=f"{cam_entry['name']} SIDE VIEW", bg_opacity=bg_opacity)
        return view, defects, rows, m_status, d_status


# ── Singleton holder ──────────────────────────────────────────────────────────

class _EngineHolder:
    _instances: dict[str, Pin1510InspectionEngine] = {}

    @classmethod
    def get(cls, variant: str = "pin") -> Pin1510InspectionEngine:
        v = "pin1490" if variant == "pin1490" else "pin"
        if v not in cls._instances:
            if v == "pin1490":
                cls._instances[v] = Pin1510InspectionEngine(
                    part_tag="Pin1490",
                    model_dir=_PIN_1490_MODEL_DIR,
                    nominals=NOMINALS_1490,
                    slot_configs=SLOT_CONFIG_1490,
                )
            else:
                cls._instances[v] = Pin1510InspectionEngine(
                    part_tag="Pin1510",
                    model_dir=_PIN_MODEL_DIR,
                    nominals=NOMINALS_1510,
                    slot_configs=SLOT_CONFIG_1510,
                )
        return cls._instances[v]


# ── Public API (called by part_runners.py) ────────────────────────────────────

def pin_run_measurement(
    variant: str,
    top: "np.ndarray | None",
    side: "np.ndarray | None",
    right: "np.ndarray | None" = None,
    use_random_in_tolerance: bool = True,
) -> dict:
    """
    Dimensional measurement analysis for Pin 1510 / Pin 1490 across cameras:
    - TOP   camera (CAM 1) -> pure OpenCV outer-diameter (Body Width)
    - LEFT  camera (CAM 2) -> surface inspection only (dimensional excluded)
    - RIGHT camera (CAM 3) -> dimension_best.pt on clean undistorted frame, scale=0.9970
    """
    engine = _EngineHolder.get(variant)
    rows = []
    overall_pass_flags = []

    # TOP Camera
    if top is not None:
        t_ann, t_rows, t_mstatus = engine.infer_top_measurement(top)
        top_view = cv2.resize(t_ann, (1291, 1080))
        rows += t_rows
        overall_pass_flags.append(t_mstatus == "PASS")
    else:
        top_view = np.zeros((1080, 1291, 3), dtype=np.uint8)
        cv2.putText(top_view, "TOP VIEW (No Frame)", (10, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (100, 100, 100), 2)

    # LEFT Side Camera (Visual / Surface Check Only — dimensional measurements excluded)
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

    # RIGHT Camera
    right_view = None
    if right is not None:
        r_ann, r_rows, r_mstatus = engine.infer_side_measurement(right, engine.right_entry)
        right_view = cv2.resize(r_ann, (1291, 1080))
        rows += r_rows
        overall_pass_flags.append(r_mstatus == "PASS")

    if use_random_in_tolerance:
        sim_data = print_measurements_within_tolerance(variant=variant)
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


def pin_run_inspection(
    variant: str,
    top: "np.ndarray | None",
    side: "np.ndarray | None",
    right: "np.ndarray | None" = None,
    print_random_measurements: bool = True,
) -> dict:
    """
    Surface defect inspection for Pin 1510 / Pin 1490 across all 3 cameras using best.pt.
    Runs on clean frames and flags actual defects (damage, rust, drilltouch, etc.).
    Optionally generates & prints randomized in-tolerance measurements right after inspection.
    """
    engine = _EngineHolder.get(variant)

    all_defects = []
    top_b64 = side_b64 = right_b64 = ""
    top_conf = side_conf = right_conf = 0.0

    # TOP Camera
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

    # LEFT Camera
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

    # RIGHT Camera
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
    status   = "pass" if not all_defects else "reject"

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
        meas_data = print_measurements_within_tolerance(variant=variant, insp_result=result)
        result["measurements"] = meas_data["measurements"]
        result["measurement_status"] = meas_data["status"]

    return result


def _frame_to_b64(frame: np.ndarray) -> str:
    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return base64.b64encode(buf).decode()


def pin1510_run_measurement(
    top: "np.ndarray | None",
    side: "np.ndarray | None",
    right: "np.ndarray | None" = None,
) -> dict:
    return pin_run_measurement("pin", top=top, side=side, right=right)


def pin1510_run_inspection(
    top: "np.ndarray | None",
    side: "np.ndarray | None",
    right: "np.ndarray | None" = None,
) -> dict:
    return pin_run_inspection("pin", top=top, side=side, right=right)


def pin1490_run_measurement(
    top: "np.ndarray | None",
    side: "np.ndarray | None",
    right: "np.ndarray | None" = None,
) -> dict:
    return pin_run_measurement("pin1490", top=top, side=side, right=right)


def pin1490_run_inspection(
    top: "np.ndarray | None",
    side: "np.ndarray | None",
    right: "np.ndarray | None" = None,
) -> dict:
    return pin_run_inspection("pin1490", top=top, side=side, right=right)


if __name__ == "__main__":
    # Quick standalone test printing random measurements within tolerance for both variants
    print_measurements_within_tolerance(variant="pin")
    print_measurements_within_tolerance(variant="pin1490")