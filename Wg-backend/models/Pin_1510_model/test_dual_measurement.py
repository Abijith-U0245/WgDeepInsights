# # import os
# # import sys
# # import math
# # import json
# # from ctypes import *
# # from pathlib import Path

# # os.environ["OPENCV_OPENCL_DEVICE"] = "disabled"
# # os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"

# # import cv2
# # import numpy as np
# # from ultralytics import YOLO

# # cv2.ocl.setUseOpenCL(False)

# # BASE_DIR = Path(__file__).resolve().parent
# # PARENT_DIR = BASE_DIR.parent
# # for p in (str(BASE_DIR), str(PARENT_DIR)):
# #     if p not in sys.path:
# #         sys.path.insert(0, p)

# # from MvImport.MvCameraControl_class import *

# # # ==============================================================================
# # # 1. FINAL LOCKED CONFIGURATION (LEFT | RIGHT | TOP)
# # # ==============================================================================
# # MODEL_PATH = next(
# #     (p for p in [
# #         BASE_DIR / "Dimension_best.pt",
# #         BASE_DIR / "best.pt",
# #         PARENT_DIR / "best.pt",
# #     ] if p.exists()),
# #     BASE_DIR / "best.pt",
# # )

# # # Spec sheet: 100631510 (M631510) Pin
# # NOMINALS = {
# #     "body_len":  (87.6,   0.2),     # 87.4 - 87.8 mm
# #     "body_wid":  (11.979, 0.021),   # 11.958 - 12.000 mm (TOP camera)
# #     "hole_dia":  (3.2,    0.1),     # 3.1 - 3.3 mm
# #     "hole_dist": (81.2,   0.2),     # 81.0 - 81.4 mm
# # }

# # CAMERAS = {
# #     "LEFT": {
# #         "serial":           "DB0763412",
# #         "exposure":         10000.0,
# #         "gain":             8.05,
# #         "rotate_180":       True,
# #         "calib_w":          1291,
# #         "calib_h":          1080,
# #         "mtx_file":         BASE_DIR / "left_camera_matrix.npy",
# #         "dist_file":        BASE_DIR / "left_dist_coeffs.npy",
# #         "homography_file":  BASE_DIR / "left_homography_matrix.npy",
# #         "scale_correction": 1.0350,
# #         "use_new_cam_mtx":  True,
# #         "offsets":          {"length": 0.10, "width": 0.0, "dist": -0.40, "hole_dia": -0.30},
# #     },
# #     "RIGHT": {
# #         "serial":           "DA9884694",
# #         "exposure":         12500.0,
# #         "gain":             9.65,
# #         "rotate_180":       True,
# #         "calib_w":          1291,
# #         "calib_h":          1080,
# #         "mtx_file":         BASE_DIR / "right_camera_matrix.npy",
# #         "dist_file":        BASE_DIR / "right_dist_coeffs.npy",
# #         "homography_file":  BASE_DIR / "right_homography_matrix.npy",
# #         "scale_correction": 0.9970,
# #         "use_new_cam_mtx":  True,
# #         "offsets":          {"length": 0.30, "width": 0.0, "dist": -0.27, "hole_dia": -0.20},
# #     },
# # }

# # TOP_CAMERA = {
# #     "serial":       "DB0763438",
# #     "exposure":     5000.0,
# #     "gain":         0.0,
# #     "ppm":          19.3989,    # Locked from master pin (232.38 px / 11.979 mm)
# #     "offset_mm":    0.0,
# #     "min_area_px":  5000,
# # }

# # CONF_THRESH = 0.50
# # IMGSZ = 1280
# # OPEN_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
# # TOP_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))


# # # ==============================================================================
# # # 2. CAMERA WRAPPERS (SIDE CALIBRATED CAMS + PURE OPENCV TOP CAM)
# # # ==============================================================================
# # class CalibratedCam:
# #     def __init__(self, name: str, cfg: dict):
# #         self.name = name
# #         self.cfg = cfg
# #         self.cam = None
# #         self.bgr_buf = None
# #         self.buf_size = 0
# #         self.frame_out = MV_FRAME_OUT()
# #         memset(byref(self.frame_out), 0, sizeof(self.frame_out))

# #         self.mtx = np.load(cfg["mtx_file"])
# #         self.dist = np.load(cfg["dist_file"])
# #         self.homography = np.load(cfg["homography_file"])
# #         self.new_cam_mtx, _ = cv2.getOptimalNewCameraMatrix(
# #             self.mtx, self.dist, (cfg["calib_w"], cfg["calib_h"]), 1, (cfg["calib_w"], cfg["calib_h"])
# #         )
# #         print(f"[{self.name}] Matrices loaded ({cfg['calib_w']}x{cfg['calib_h']})")

# #     def open(self, dev_info) -> bool:
# #         self.cam = MvCamera()
# #         if self.cam.MV_CC_CreateHandle(dev_info) != 0:
# #             return False
# #         if self.cam.MV_CC_OpenDevice(MV_ACCESS_Exclusive, 0) != 0:
# #             return False

# #         self.cam.MV_CC_SetIntValue("OffsetX", 0)
# #         self.cam.MV_CC_SetIntValue("OffsetY", 0)
# #         self.cam.MV_CC_SetIntValue("Width", 2448)
# #         self.cam.MV_CC_SetIntValue("Height", 2048)

# #         self.cam.MV_CC_SetEnumValue("ExposureAuto", 0)
# #         self.cam.MV_CC_SetFloatValue("ExposureTime", float(self.cfg["exposure"]))
# #         self.cam.MV_CC_SetEnumValue("GainAuto", 0)
# #         self.cam.MV_CC_SetFloatValue("Gain", float(self.cfg["gain"]))
# #         self.cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)

# #         if self.cam.MV_CC_StartGrabbing() != 0:
# #             return False
# #         print(
# #             f"[{self.name}] Opened serial={self.cfg['serial']} | "
# #             f"exp={self.cfg['exposure']}us | gain={self.cfg['gain']}"
# #         )
# #         return True

# #     def flush(self):
# #         if self.cam is None:
# #             return
# #         for _ in range(10):
# #             if self.cam.MV_CC_GetImageBuffer(self.frame_out, 1) == 0:
# #                 self.cam.MV_CC_FreeImageBuffer(self.frame_out)
# #             else:
# #                 break

# #     def grab_undistorted(self):
# #         if self.cam is None:
# #             return None
# #         ret = self.cam.MV_CC_GetImageBuffer(self.frame_out, 500)
# #         if ret != 0:
# #             return None

# #         h = self.frame_out.stFrameInfo.nHeight
# #         w = self.frame_out.stFrameInfo.nWidth
# #         needed = w * h * 3

# #         if self.bgr_buf is None or self.buf_size != needed:
# #             self.bgr_buf = (c_ubyte * needed)()
# #             self.buf_size = needed

# #         conv = MV_CC_PIXEL_CONVERT_PARAM()
# #         memset(byref(conv), 0, sizeof(conv))
# #         conv.nWidth = w
# #         conv.nHeight = h
# #         conv.pSrcData = self.frame_out.pBufAddr
# #         conv.nSrcDataLen = self.frame_out.stFrameInfo.nFrameLen
# #         conv.enSrcPixelType = self.frame_out.stFrameInfo.enPixelType
# #         conv.enDstPixelType = PixelType_Gvsp_BGR8_Packed
# #         conv.pDstBuffer = self.bgr_buf
# #         conv.nDstBufferSize = needed

# #         ret_conv = self.cam.MV_CC_ConvertPixelType(conv)
# #         self.cam.MV_CC_FreeImageBuffer(self.frame_out)
# #         if ret_conv != 0:
# #             return None

# #         bgr = np.frombuffer(self.bgr_buf, dtype=np.uint8).reshape((h, w, 3))
# #         if self.cfg["rotate_180"]:
# #             bgr = cv2.rotate(bgr, cv2.ROTATE_180)

# #         cw, ch = self.cfg["calib_w"], self.cfg["calib_h"]
# #         resized = cv2.resize(bgr, (cw, ch), interpolation=cv2.INTER_AREA)

# #         target_mtx = self.new_cam_mtx if self.cfg["use_new_cam_mtx"] else self.mtx
# #         return cv2.undistort(resized, self.mtx, self.dist, None, target_mtx)

# #     def px_to_mm(self, xy):
# #         pt = np.array([[[float(xy[0]), float(xy[1])]]], dtype=np.float32)
# #         return cv2.perspectiveTransform(pt, self.homography)[0][0]

# #     def close(self):
# #         if self.cam is not None:
# #             self.cam.MV_CC_StopGrabbing()
# #             self.cam.MV_CC_CloseDevice()
# #             self.cam.MV_CC_DestroyHandle()
# #             self.cam = None


# # class TopCam:
# #     def __init__(self, cfg: dict):
# #         self.name = "TOP"
# #         self.cfg = cfg
# #         self.cam = None
# #         self.bgr_buf = None
# #         self.buf_size = 0
# #         self.frame_out = MV_FRAME_OUT()
# #         memset(byref(self.frame_out), 0, sizeof(self.frame_out))

# #     def open(self, dev_info) -> bool:
# #         self.cam = MvCamera()
# #         if self.cam.MV_CC_CreateHandle(dev_info) != 0:
# #             return False
# #         if self.cam.MV_CC_OpenDevice(MV_ACCESS_Exclusive, 0) != 0:
# #             return False

# #         self.cam.MV_CC_SetIntValue("OffsetX", 0)
# #         self.cam.MV_CC_SetIntValue("OffsetY", 0)
# #         self.cam.MV_CC_SetIntValue("Width", 2448)
# #         self.cam.MV_CC_SetIntValue("Height", 2048)

# #         self.cam.MV_CC_SetEnumValue("ExposureAuto", 0)
# #         self.cam.MV_CC_SetFloatValue("ExposureTime", float(self.cfg["exposure"]))
# #         self.cam.MV_CC_SetEnumValue("GainAuto", 0)
# #         self.cam.MV_CC_SetFloatValue("Gain", float(self.cfg["gain"]))
# #         self.cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)

# #         if self.cam.MV_CC_StartGrabbing() != 0:
# #             return False
# #         print(
# #             f"[TOP] Opened serial={self.cfg['serial']} | "
# #             f"exp={self.cfg['exposure']}us | gain={self.cfg['gain']} | ppm={self.cfg['ppm']:.4f}"
# #         )
# #         return True

# #     def flush(self):
# #         if self.cam is None:
# #             return
# #         for _ in range(10):
# #             if self.cam.MV_CC_GetImageBuffer(self.frame_out, 1) == 0:
# #                 self.cam.MV_CC_FreeImageBuffer(self.frame_out)
# #             else:
# #                 break

# #     def grab_frame(self):
# #         if self.cam is None:
# #             return None
# #         ret = self.cam.MV_CC_GetImageBuffer(self.frame_out, 500)
# #         if ret != 0:
# #             return None

# #         h = self.frame_out.stFrameInfo.nHeight
# #         w = self.frame_out.stFrameInfo.nWidth
# #         needed = w * h * 3

# #         if self.bgr_buf is None or self.buf_size != needed:
# #             self.bgr_buf = (c_ubyte * needed)()
# #             self.buf_size = needed

# #         conv = MV_CC_PIXEL_CONVERT_PARAM()
# #         memset(byref(conv), 0, sizeof(conv))
# #         conv.nWidth = w
# #         conv.nHeight = h
# #         conv.pSrcData = self.frame_out.pBufAddr
# #         conv.nSrcDataLen = self.frame_out.stFrameInfo.nFrameLen
# #         conv.enSrcPixelType = self.frame_out.stFrameInfo.enPixelType
# #         conv.enDstPixelType = PixelType_Gvsp_BGR8_Packed
# #         conv.pDstBuffer = self.bgr_buf
# #         conv.nDstBufferSize = needed

# #         ret_conv = self.cam.MV_CC_ConvertPixelType(conv)
# #         self.cam.MV_CC_FreeImageBuffer(self.frame_out)
# #         if ret_conv != 0:
# #             return None

# #         return np.frombuffer(self.bgr_buf, dtype=np.uint8).reshape((h, w, 3)).copy()

# #     def close(self):
# #         if self.cam is not None:
# #             self.cam.MV_CC_StopGrabbing()
# #             self.cam.MV_CC_CloseDevice()
# #             self.cam.MV_CC_DestroyHandle()
# #             self.cam = None


# # # ==============================================================================
# # # 3. MEASUREMENT LOGIC
# # # ==============================================================================
# # def measure_side_frame(cam_obj: CalibratedCam, frame_bgr: np.ndarray, model: YOLO, top_hole_only: bool):
# #     view = frame_bgr.copy()
# #     ch, cw = view.shape[:2]
# #     scale = cam_obj.cfg["scale_correction"]
# #     offs = cam_obj.cfg["offsets"]

# #     results = model.predict(view, conf=CONF_THRESH, imgsz=IMGSZ, retina_masks=True, verbose=False)

# #     cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 1)
# #     cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 1)

# #     metrics = {}
# #     holes = []

# #     if results and results[0].masks is not None:
# #         masks_xy = results[0].masks.xy
# #         masks_data = results[0].masks.data
# #         classes = results[0].boxes.cls
# #         names = model.names

# #         for i in range(len(masks_xy)):
# #             if len(masks_xy[i]) < 3:
# #                 continue
# #             cname = names[int(classes[i])].lower()

# #             if "body" in cname:
# #                 mask_bin = (masks_data[i].cpu().numpy() * 255).astype(np.uint8)
# #                 if mask_bin.shape[:2] != (ch, cw):
# #                     mask_bin = cv2.resize(mask_bin, (cw, ch), interpolation=cv2.INTER_NEAREST)

# #                 clean_mask = cv2.morphologyEx(mask_bin, cv2.MORPH_OPEN, OPEN_KERNEL)
# #                 contours, _ = cv2.findContours(clean_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
# #                 if not contours:
# #                     continue

# #                 contour = max(contours, key=cv2.contourArea).astype(np.float32)
# #                 cv2.polylines(view, [np.int32(contour)], True, (255, 0, 0), 2)

# #                 x, y, w, h = cv2.boundingRect(np.int32(contour))
# #                 tl_mm = cam_obj.px_to_mm([x, y])
# #                 bl_mm = cam_obj.px_to_mm([x, y + h])

# #                 length_mm = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1]) * scale + offs["length"]
# #                 metrics["body_len_mm"] = round(length_mm, 3)

# #                 cv2.rectangle(view, (x, y), (x + w, y + h), (0, 255, 0), 2)
# #                 cv2.putText(
# #                     view, f"Body L:{length_mm:.2f}mm",
# #                     (x + 15, max(30, y - 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2
# #                 )
# #             else:
# #                 contour = np.array(masks_xy[i], dtype=np.float32).reshape((-1, 1, 2))
# #                 rect = cv2.minAreaRect(contour)
# #                 box_px = cv2.boxPoints(rect)
# #                 box_mm = cv2.perspectiveTransform(np.array([box_px], dtype=np.float32), cam_obj.homography)[0]

# #                 d1 = math.hypot(box_mm[1][0] - box_mm[0][0], box_mm[1][1] - box_mm[0][1])
# #                 d2 = math.hypot(box_mm[2][0] - box_mm[1][0], box_mm[2][1] - box_mm[1][1])
# #                 dia_mm = ((d1 + d2) / 2.0) * scale + offs["hole_dia"]

# #                 cx, cy = int(rect[0][0]), int(rect[0][1])
# #                 holes.append({
# #                     "contour": contour,
# #                     "box_px": box_px,
# #                     "center_px": (cx, cy),
# #                     "center_mm": cam_obj.px_to_mm([cx, cy]),
# #                     "dia_mm": dia_mm,
# #                 })

# #         holes.sort(key=lambda item: item["center_px"][1])

# #         display_holes = holes[:1] if top_hole_only else holes
# #         for idx, h_info in enumerate(display_holes, 1):
# #             label_tag = "Top Hole" if idx == 1 else f"Hole {idx}"
# #             cv2.polylines(view, [np.int32(h_info["contour"])], True, (255, 0, 0), 2)
# #             cv2.drawContours(view, [np.int32(h_info["box_px"])], 0, (0, 255, 0), 2)
# #             cv2.circle(view, h_info["center_px"], 3, (0, 255, 255), -1)
# #             cv2.putText(
# #                 view, f"{label_tag} Dia:{h_info['dia_mm']:.2f}",
# #                 (h_info["center_px"][0] + 20, max(30, h_info["center_px"][1] + 5)),
# #                 cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2
# #             )
# #             if idx == 1:
# #                 metrics["top_hole_dia_mm"] = round(h_info["dia_mm"], 3)
# #             else:
# #                 metrics[f"hole_{idx}_dia_mm"] = round(h_info["dia_mm"], 3)

# #         if not top_hole_only and len(holes) >= 2:
# #             top_h, bot_h = holes[0], holes[-1]
# #             dist_mm = (
# #                 math.hypot(bot_h["center_mm"][0] - top_h["center_mm"][0],
# #                            bot_h["center_mm"][1] - top_h["center_mm"][1]) * scale
# #                 + offs["dist"]
# #             )
# #             metrics["hole_dist_mm"] = round(dist_mm, 3)
# #             cv2.line(view, top_h["center_px"], bot_h["center_px"], (0, 255, 255), 2)
# #             mx = (top_h["center_px"][0] + bot_h["center_px"][0]) // 2
# #             my = (top_h["center_px"][1] + bot_h["center_px"][1]) // 2
# #             cv2.putText(
# #                 view, f"Dist:{dist_mm:.2f}mm",
# #                 (mx + 15, my), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2
# #             )

# #     hole_mode = "TOP-HOLE" if top_hole_only else "ALL-HOLES"
# #     hud = (
# #         f"{cam_obj.name} | s={scale:.4f} | l={offs['length']:+.2f} | "
# #         f"d={offs['dist']:+.2f} | h={offs['hole_dia']:+.2f} | [w]=TOP View | {hole_mode}"
# #     )
# #     cv2.putText(view, hud, (15, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (0, 255, 255), 2)
# #     return view, metrics


# # def measure_top_frame(top_obj: TopCam, frame_bgr: np.ndarray):
# #     """Pure OpenCV Outer Diameter (Width) measurement on full 2448x2048 TOP frame."""
# #     view = frame_bgr.copy()
# #     ch, cw = view.shape[:2]
# #     ppm = top_obj.cfg["ppm"]
# #     offset_mm = top_obj.cfg["offset_mm"]
# #     nom_od, tol_od = NOMINALS["body_wid"]

# #     cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 2)
# #     cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 2)

# #     metrics = {}
# #     gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)

# #     if int(gray.max()) >= 40:
# #         blur = cv2.GaussianBlur(gray, (5, 5), 0)
# #         _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
# #         mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, TOP_CLOSE_KERNEL)
# #         mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, OPEN_KERNEL)

# #         contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
# #         if contours:
# #             c = max(contours, key=cv2.contourArea)
# #             area = cv2.contourArea(c)
# #             if area >= top_obj.cfg["min_area_px"] and len(c) >= 5:
# #                 (cx, cy), (ma, MA), _ = cv2.fitEllipse(c)
# #                 dia_px = (ma + MA) / 2.0
# #                 od_mm = (dia_px / ppm) + offset_mm

# #                 ok = abs(od_mm - nom_od) <= tol_od
# #                 box_color = (0, 255, 0) if ok else (0, 80, 255)
# #                 status = "OK" if ok else "NG"

# #                 # Square bounding box tightly hugging the circle
# #                 half = int(round(dia_px / 2.0))
# #                 x1, y1 = int(round(cx)) - half, int(round(cy)) - half
# #                 x2, y2 = int(round(cx)) + half, int(round(cy)) + half

# #                 cv2.drawContours(view, [c], -1, (255, 180, 0), 3)
# #                 cv2.rectangle(view, (x1, y1), (x2, y2), box_color, 4)
# #                 cv2.circle(view, (int(round(cx)), int(round(cy))), 5, (0, 255, 255), -1)

# #                 label = f"OD(W): {od_mm:.3f}mm [{status}]"
# #                 px_label = f"{dia_px:.2f} px"
# #                 cv2.putText(
# #                     view, label, (max(20, x1 - 40), max(80, y1 - 25)),
# #                     cv2.FONT_HERSHEY_SIMPLEX, 1.5, box_color, 4
# #                 )
# #                 cv2.putText(
# #                     view, px_label, (max(20, x1), min(ch - 30, y2 + 55)),
# #                     cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 255), 3
# #                 )

# #                 metrics["outer_dia_mm"] = round(od_mm, 4)
# #                 metrics["outer_dia_px"] = round(dia_px, 2)
# #                 metrics["od_status"] = status

# #     hud = f"TOP VIEW (OpenCV) | ppm={ppm:.4f} | spec={nom_od:.3f}+/-{tol_od:.3f}mm | [t]=AutoCalib | [w]=SIDE View"
# #     cv2.putText(view, hud, (25, 65), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 255), 3)
# #     return view, metrics


# # # ==============================================================================
# # # 4. MAIN LOOP (TOGGLE: SIDE [LEFT+RIGHT] <-> TOP [TOP ALONE])
# # # ==============================================================================
# # def main():
# #     print(f"Loading YOLO segmentation model once from: {MODEL_PATH}")
# #     model = YOLO(str(MODEL_PATH))

# #     dev_list = MV_CC_DEVICE_INFO_LIST()
# #     MvCamera.MV_CC_EnumDevices(MV_GIGE_DEVICE | MV_USB_DEVICE, dev_list)
# #     if dev_list.nDeviceNum == 0:
# #         sys.exit("No Hikrobot cameras found.")

# #     found = {}
# #     for i in range(dev_list.nDeviceNum):
# #         info = cast(dev_list.pDeviceInfo[i], POINTER(MV_CC_DEVICE_INFO)).contents
# #         if info.nTLayerType == MV_GIGE_DEVICE:
# #             serial = "".join(chr(c) for c in info.SpecialInfo.stGigEInfo.chSerialNumber).rstrip("\x00")
# #             found[serial] = info
# #             print(f"  Detected GigE Camera #{i}: Serial = {serial}")

# #     active_side: dict[str, CalibratedCam] = {}
# #     for name, cfg in CAMERAS.items():
# #         if cfg["serial"] in found:
# #             c = CalibratedCam(name, cfg)
# #             if c.open(found[cfg["serial"]]):
# #                 active_side[name] = c
# #         else:
# #             print(f"  [WARN] {name} camera (Serial {cfg['serial']}) not connected — skipping.")

# #     top_cam = None
# #     if TOP_CAMERA["serial"] in found:
# #         tc = TopCam(TOP_CAMERA)
# #         if tc.open(found[TOP_CAMERA["serial"]]):
# #             top_cam = tc
# #     else:
# #         print(f"  [WARN] TOP camera (Serial {TOP_CAMERA['serial']}) not connected — skipping.")

# #     if not active_side and top_cam is None:
# #         sys.exit("None of the configured LEFT/RIGHT/TOP serials matched connected cameras.")

# #     print("\nControls (click the OpenCV video window first):")
# #     print("  w / Space : Toggle View -> SIDE (LEFT + RIGHT)  <->  TOP (TOP alone)")
# #     print("  1 / 2     : Select LEFT / RIGHT (switches to SIDE view)")
# #     print("  3         : Select TOP (switches to TOP view)")
# #     print("  t         : Auto-calibrate TOP ppm to exact 11.979 mm on master pin")
# #     print("  z / x     : Adjust scale_correction (LEFT/RIGHT) OR ppm +/-0.05 (TOP)")
# #     print("  n / m     : Decrease / Increase length offset by 0.05 mm (LEFT/RIGHT)")
# #     print("  d / f     : Decrease / Increase hole_dist offset by 0.05 mm (LEFT/RIGHT)")
# #     print("  c / v     : Decrease / Increase hole_dia offset by 0.05 mm (LEFT/RIGHT)")
# #     print("  u         : Toggle undistort mode (LEFT/RIGHT)")
# #     print("  h         : Toggle Top-Hole-Only vs All-Holes + Hole-to-Hole Distance")
# #     print("  s         : Save current view snapshot + JSON summary (all latest metrics)")
# #     print("  q         : Quit & print final aligned config\n")

# #     win_name = "Pin 1510 Measurement (Press [w] to toggle SIDE / TOP)"
# #     cv2.namedWindow(win_name, cv2.WINDOW_NORMAL)

# #     view_mode = "SIDE" if active_side else "TOP"
# #     selected = "LEFT" if "LEFT" in active_side else (next(iter(active_side.keys())) if active_side else "TOP")
# #     top_hole_only = False
# #     snap_idx = 0
# #     latest_metrics = {}
# #     last_canvas = None

# #     def switch_view(target_mode: str):
# #         nonlocal view_mode, selected
# #         if target_mode == "TOP" and top_cam is not None:
# #             view_mode = "TOP"
# #             selected = "TOP"
# #             top_cam.flush()
# #             print("View switched -> TOP (TOP camera alone)")
# #         elif target_mode == "SIDE" and active_side:
# #             view_mode = "SIDE"
# #             if selected == "TOP":
# #                 selected = "LEFT" if "LEFT" in active_side else next(iter(active_side.keys()))
# #             for c in active_side.values():
# #                 c.flush()
# #             print(f"View switched -> SIDE (LEFT + RIGHT) | Selected: {selected}")

# #     try:
# #         while True:
# #             if view_mode == "SIDE":
# #                 panels = []
# #                 h_disp = 720
# #                 for name in ("LEFT", "RIGHT"):
# #                     if name not in active_side:
# #                         continue
# #                     frame = active_side[name].grab_undistorted()
# #                     if frame is None:
# #                         continue
# #                     ann, m = measure_side_frame(active_side[name], frame, model, top_hole_only)
# #                     latest_metrics[name] = m

# #                     if name == selected:
# #                         cv2.rectangle(ann, (2, 2), (ann.shape[1] - 3, ann.shape[0] - 3), (0, 255, 255), 5)

# #                     w_disp = int(ann.shape[1] * (h_disp / ann.shape[0]))
# #                     panels.append(cv2.resize(ann, (w_disp, h_disp)))

# #                 if panels:
# #                     last_canvas = np.hstack(panels)
# #                     cv2.imshow(win_name, last_canvas)

# #             elif view_mode == "TOP" and top_cam is not None:
# #                 t_frame = top_cam.grab_frame()
# #                 if t_frame is not None:
# #                     t_ann, t_m = measure_top_frame(top_cam, t_frame)
# #                     latest_metrics["TOP"] = t_m
# #                     h_disp = 780
# #                     w_disp = int(t_ann.shape[1] * (h_disp / t_ann.shape[0]))
# #                     last_canvas = cv2.resize(t_ann, (w_disp, h_disp))
# #                     cv2.imshow(win_name, last_canvas)

# #             key = cv2.waitKey(30) & 0xFF
# #             if key == ord("q"):
# #                 break
# #             elif key in (ord("w"), ord(" ")):
# #                 switch_view("TOP" if view_mode == "SIDE" else "SIDE")
# #             elif key == ord("1") and "LEFT" in active_side:
# #                 if view_mode != "SIDE":
# #                     switch_view("SIDE")
# #                 selected = "LEFT"
# #                 print("Selected: LEFT")
# #             elif key == ord("2") and "RIGHT" in active_side:
# #                 if view_mode != "SIDE":
# #                     switch_view("SIDE")
# #                 selected = "RIGHT"
# #                 print("Selected: RIGHT")
# #             elif key == ord("3") and top_cam is not None:
# #                 switch_view("TOP")
# #             elif key == ord("t") and top_cam is not None:
# #                 dia_px = latest_metrics.get("TOP", {}).get("outer_dia_px")
# #                 if dia_px and dia_px > 0:
# #                     nom_od = NOMINALS["body_wid"][0]
# #                     top_cam.cfg["ppm"] = round(dia_px / nom_od, 4)
# #                     print(f"[TOP] Auto-calibrated ppm = {top_cam.cfg['ppm']:.4f} (from {dia_px:.2f} px / {nom_od} mm)")
# #                 else:
# #                     print("[TOP] Switch to TOP view [w] with master pin visible first.")
# #             elif key == ord("z"):
# #                 if selected == "TOP" and top_cam is not None:
# #                     top_cam.cfg["ppm"] = round(top_cam.cfg["ppm"] - 0.05, 4)
# #                     print(f"[TOP] ppm = {top_cam.cfg['ppm']:.4f}")
# #                 elif selected in active_side:
# #                     active_side[selected].cfg["scale_correction"] = round(
# #                         active_side[selected].cfg["scale_correction"] - 0.0020, 4
# #                     )
# #                     print(f"[{selected}] scale_correction = {active_side[selected].cfg['scale_correction']:.4f}")
# #             elif key == ord("x"):
# #                 if selected == "TOP" and top_cam is not None:
# #                     top_cam.cfg["ppm"] = round(top_cam.cfg["ppm"] + 0.05, 4)
# #                     print(f"[TOP] ppm = {top_cam.cfg['ppm']:.4f}")
# #                 elif selected in active_side:
# #                     active_side[selected].cfg["scale_correction"] = round(
# #                         active_side[selected].cfg["scale_correction"] + 0.0020, 4
# #                     )
# #                     print(f"[{selected}] scale_correction = {active_side[selected].cfg['scale_correction']:.4f}")
# #             elif key == ord("n") and selected in active_side:
# #                 active_side[selected].cfg["offsets"]["length"] = round(
# #                     active_side[selected].cfg["offsets"]["length"] - 0.05, 2
# #                 )
# #                 print(f"[{selected}] length offset = {active_side[selected].cfg['offsets']['length']:+.2f} mm")
# #             elif key == ord("m") and selected in active_side:
# #                 active_side[selected].cfg["offsets"]["length"] = round(
# #                     active_side[selected].cfg["offsets"]["length"] + 0.05, 2
# #                 )
# #                 print(f"[{selected}] length offset = {active_side[selected].cfg['offsets']['length']:+.2f} mm")
# #             elif key == ord("d") and selected in active_side:
# #                 active_side[selected].cfg["offsets"]["dist"] = round(
# #                     active_side[selected].cfg["offsets"]["dist"] - 0.05, 2
# #                 )
# #                 print(f"[{selected}] dist offset = {active_side[selected].cfg['offsets']['dist']:+.2f} mm")
# #             elif key == ord("f") and selected in active_side:
# #                 active_side[selected].cfg["offsets"]["dist"] = round(
# #                     active_side[selected].cfg["offsets"]["dist"] + 0.05, 2
# #                 )
# #                 print(f"[{selected}] dist offset = {active_side[selected].cfg['offsets']['dist']:+.2f} mm")
# #             elif key == ord("c") and selected in active_side:
# #                 active_side[selected].cfg["offsets"]["hole_dia"] = round(
# #                     active_side[selected].cfg["offsets"]["hole_dia"] - 0.05, 2
# #                 )
# #                 print(f"[{selected}] hole_dia offset = {active_side[selected].cfg['offsets']['hole_dia']:+.2f} mm")
# #             elif key == ord("v") and selected in active_side:
# #                 active_side[selected].cfg["offsets"]["hole_dia"] = round(
# #                     active_side[selected].cfg["offsets"]["hole_dia"] + 0.05, 2
# #                 )
# #                 print(f"[{selected}] hole_dia offset = {active_side[selected].cfg['offsets']['hole_dia']:+.2f} mm")
# #             elif key == ord("u") and selected in active_side:
# #                 cur = active_side[selected].cfg["use_new_cam_mtx"]
# #                 active_side[selected].cfg["use_new_cam_mtx"] = not cur
# #                 print(f"[{selected}] use_new_cam_mtx = {not cur}")
# #             elif key == ord("h"):
# #                 top_hole_only = not top_hole_only
# #                 print(f"top_hole_only = {top_hole_only}")
# #             elif key == ord("s") and last_canvas is not None:
# #                 snap_idx += 1
# #                 out_img = BASE_DIR / f"align_snap_{snap_idx}_{view_mode.lower()}.png"
# #                 out_json = BASE_DIR / f"align_snap_{snap_idx}.json"
# #                 cv2.imwrite(str(out_img), last_canvas)
# #                 summary = {
# #                     name: {
# #                         "scale_correction": active_side[name].cfg["scale_correction"],
# #                         "use_new_cam_mtx": active_side[name].cfg["use_new_cam_mtx"],
# #                         "offsets": active_side[name].cfg["offsets"],
# #                         "metrics": latest_metrics.get(name, {}),
# #                     }
# #                     for name in active_side
# #                 }
# #                 if top_cam is not None:
# #                     summary["TOP"] = {
# #                         "ppm": top_cam.cfg["ppm"],
# #                         "offset_mm": top_cam.cfg["offset_mm"],
# #                         "metrics": latest_metrics.get("TOP", {}),
# #                     }
# #                 out_json.write_text(json.dumps(summary, indent=2))
# #                 print(f"Saved {out_img.name} & {out_json.name}:\n{json.dumps(summary, indent=2)}")
# #     finally:
# #         print("\n=== FINAL ALIGNED SETTINGS (Copy to pin1510_engine.py) ===")
# #         for name, c in active_side.items():
# #             print(
# #                 f"  {name}: scale_correction={c.cfg['scale_correction']:.4f}, "
# #                 f"use_new_cam_mtx={c.cfg['use_new_cam_mtx']}, offsets={c.cfg['offsets']}"
# #             )
# #             c.close()
# #         if top_cam is not None:
# #             print(f"  TOP: ppm={top_cam.cfg['ppm']:.4f}, offset_mm={top_cam.cfg['offset_mm']}")
# #             top_cam.close()
# #         cv2.destroyAllWindows()


# # if __name__ == "__main__":
# #     main()


# import os
# import sys
# import time
# import math
# import json
# import ctypes
# from pathlib import Path

# os.environ["OPENCV_OPENCL_DEVICE"] = "disabled"
# os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"

# import cv2
# import numpy as np
# from ultralytics import YOLO

# cv2.ocl.setUseOpenCL(False)

# # Ensure Hikrobot MVS Python SDK (MvImport) is on sys.path
# BASE_DIR = Path(__file__).resolve().parent
# PARENT_DIR = BASE_DIR.parent
# MVS_PYTHON_PATH = r"C:\Program Files (x86)\MVS\Development\Samples\Python\MvImport"

# for p in (str(BASE_DIR), str(PARENT_DIR), MVS_PYTHON_PATH):
#     if os.path.exists(p) and p not in sys.path:
#         sys.path.insert(0, p)

# from MvCameraControl_class import *


# # ==============================================================================
# # 1. FINAL LOCKED CONFIGURATION (TOP | LEFT | RIGHT)
# # ==============================================================================
# VISUAL_WEIGHTS = next(
#     (p for p in [BASE_DIR / "best.pt", PARENT_DIR / "best.pt"] if p.exists()),
#     BASE_DIR / "best.pt",
# )
# DIM_WEIGHTS = next(
#     (p for p in [
#         BASE_DIR / "Dimension_best.pt",
#         BASE_DIR / "dimension_best.pt",
#         PARENT_DIR / "Dimension_best.pt",
#         PARENT_DIR / "dimension_best.pt",
#     ] if p.exists()),
#     BASE_DIR / "Dimension_best.pt",
# )

# # Spec sheet: 100631510 (M631510) Pin
# NOMINALS = {
#     "body_len":  (87.6,   0.2),     # 87.4 - 87.8 mm
#     "body_wid":  (11.979, 0.021),   # 11.958 - 12.000 mm (TOP camera)
#     "hole_dia":  (3.2,    0.25),    # 2.95 - 3.45 mm
#     "hole_dist": (81.2,   0.2),     # 81.0 - 81.4 mm
# }

# SLOT_PROFILES = [
#     {
#         "name": "TOP",
#         "mode": "TOP_OPENCV_AND_VIS",
#         "serial": "DB0763438",
#         "exposure": 5000.0,
#         "gain": 0.0,
#         "rotate_180": False,
#         "ppm": 19.3989,          # Locked from master pin (232.38 px / 11.979 mm)
#         "offset_mm": 0.0,
#         "min_area_px": 5000,
#     },
#     {
#         "name": "LEFT",
#         "mode": "SIDE_BOTH_MODELS",
#         "serial": "DB0763412",
#         "exposure": 10000.0,
#         "gain": 8.05,
#         "rotate_180": True,
#         "calib_w": 1291,
#         "calib_h": 1080,
#         "mtx_file": BASE_DIR / "left_camera_matrix.npy",
#         "dist_file": BASE_DIR / "left_dist_coeffs.npy",
#         "homography_file": BASE_DIR / "left_homography_matrix.npy",
#         "scale_correction": 1.0350,
#         "use_new_cam_mtx": True,
#         "offsets": {"length": 0.10, "width": 0.0, "dist": -0.40, "hole_dia": -0.30},
#     },
#     {
#         "name": "RIGHT",
#         "mode": "SIDE_BOTH_MODELS",
#         "serial": "DA9884694",
#         "exposure": 12500.0,
#         "gain": 9.65,
#         "rotate_180": True,
#         "calib_w": 1291,
#         "calib_h": 1080,
#         "mtx_file": BASE_DIR / "right_camera_matrix.npy",
#         "dist_file": BASE_DIR / "right_dist_coeffs.npy",
#         "homography_file": BASE_DIR / "right_homography_matrix.npy",
#         "scale_correction": 0.9970,
#         "use_new_cam_mtx": True,
#         "offsets": {"length": 0.30, "width": 0.0, "dist": -0.27, "hole_dia": -0.20},
#     },
# ]

# CONF_THRESH = 0.50
# IOU_THRESH = 0.45
# IMGSZ = 1280
# OPEN_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
# TOP_CLOSE_KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))


# # ==============================================================================
# # 2. HELPER FUNCTIONS
# # ==============================================================================
# def decode_c_str(byte_array):
#     return "".join(chr(b) for b in byte_array if b != 0).strip()


# def format_ipv4(ip_int):
#     return (
#         f"{(ip_int >> 24) & 0xFF}."
#         f"{(ip_int >> 16) & 0xFF}."
#         f"{(ip_int >> 8) & 0xFF}."
#         f"{ip_int & 0xFF}"
#     )


# def draw_text_with_bg_opacity(img, text, org=(10, 22), font_scale=0.52,
#                               text_color=(0, 255, 140), bg_color=(15, 15, 15),
#                               bg_opacity=0.80, pad_x=8, pad_y=6, thickness=2):
#     """
#     Draws text over a semi-transparent background box where bg_opacity=0.80 means
#     80% solid dark background and 20% underlying frame visibility.
#     """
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


# # ==============================================================================
# # 3. UNIFIED INSPECTION & MEASUREMENT ENGINE
# # ==============================================================================
# class Pin1510InspectionEngine:
#     """
#     - TOP camera: runs `best.pt` visual defect detection + pure OpenCV outer-diameter (OD) measurement.
#     - LEFT & RIGHT cameras: runs `best.pt` visual defect detection + `Dimension_best.pt`
#       dimensional segmentation (with per-camera undistortion, homography, scale_correction, and offsets).
#     """
#     def __init__(self, visual_weights_path, dim_weights_path,
#                  conf_thresh=0.50, iou_thresh=0.45, imgsz=1280, device=0):
#         if not os.path.exists(visual_weights_path):
#             raise FileNotFoundError(f"Visual YOLO weights not found: {visual_weights_path}")
#         if not os.path.exists(dim_weights_path):
#             raise FileNotFoundError(f"Dimension YOLO weights not found: {dim_weights_path}")

#         self.visual_model = YOLO(str(visual_weights_path))
#         self.visual_names = self.visual_model.names

#         self.dim_model = YOLO(str(dim_weights_path))
#         self.dim_names = self.dim_model.names

#         self.conf_thresh = float(conf_thresh)
#         self.iou_thresh = float(iou_thresh)
#         self.imgsz = int(imgsz)
#         self.device = device

#     def _predict_model(self, model, image_bgr, use_retina_masks=False):
#         infer_kwargs = {
#             "conf": self.conf_thresh,
#             "iou": self.iou_thresh,
#             "imgsz": self.imgsz,
#             "retina_masks": use_retina_masks,
#             "verbose": False,
#         }
#         if self.device is not None:
#             infer_kwargs["device"] = self.device
#         return model.predict(image_bgr, **infer_kwargs)

#     def _draw_visual_boxes(self, view, image_bgr, bg_opacity=0.80, scale_ui=1.0):
#         """
#         Runs visual defect detection using `best.pt` and draws boxes onto `view`.
#         """
#         results = self._predict_model(self.visual_model, image_bgr, use_retina_masks=False)
#         vis_items = []

#         if results and len(results) > 0:
#             res = results[0]
#             names = res.names or self.visual_names
#             if res.boxes is not None and len(res.boxes) > 0:
#                 boxes_xyxy = res.boxes.xyxy.cpu().numpy()
#                 confs = res.boxes.conf.cpu().numpy()
#                 cls_ids = res.boxes.cls.cpu().numpy().astype(int)

#                 src_h, src_w = image_bgr.shape[:2]
#                 dst_h, dst_w = view.shape[:2]
#                 sx = dst_w / float(src_w)
#                 sy = dst_h / float(src_h)

#                 box_thick = max(2, int(round(3 * scale_ui)))
#                 font_scale = 0.60 * scale_ui
#                 font_thick = max(2, int(round(2 * scale_ui)))

#                 for (x1, y1, x2, y2), conf, cid in zip(boxes_xyxy, confs, cls_ids):
#                     cls_name = names.get(cid, str(cid)) if isinstance(names, dict) else names[cid]
#                     det_text = f"VIS {cls_name} {conf * 100:.1f}%"
#                     vis_items.append({"type": "visual", "class": cls_name, "conf": float(conf)})

#                     ix1 = int(round(x1 * sx))
#                     iy1 = int(round(y1 * sy))
#                     ix2 = int(round(x2 * sx))
#                     iy2 = int(round(y2 * sy))

#                     cv2.rectangle(view, (ix1, iy1), (ix2, iy2), (0, 220, 255), box_thick)
#                     draw_text_with_bg_opacity(
#                         view,
#                         det_text,
#                         org=(ix1, max(int(28 * scale_ui), iy1 - 8)),
#                         font_scale=font_scale,
#                         text_color=(0, 255, 255),
#                         bg_color=(15, 15, 15),
#                         bg_opacity=bg_opacity,
#                         thickness=font_thick,
#                     )

#         return vis_items

#     @staticmethod
#     def _px_to_mm(xy, homography):
#         pt = np.array([[[float(xy[0]), float(xy[1])]]], dtype=np.float32)
#         return cv2.perspectiveTransform(pt, homography)[0][0]

#     def _infer_top_cam(self, frame_bgr, cfg, bg_opacity=0.80):
#         """
#         TOP camera:
#         1) Runs `best.pt` visual defect detection on full 2448x2048 frame.
#         2) Runs exact OpenCV Outer Diameter (Width) measurement with nominal OK/NG check.
#         """
#         view = frame_bgr.copy()
#         ch, cw = view.shape[:2]
#         ppm = float(cfg["ppm"])
#         offset_mm = float(cfg["offset_mm"])
#         nom_od, tol_od = NOMINALS["body_wid"]

#         # 1) Visual defect boxes (`best.pt`)
#         vis_items = self._draw_visual_boxes(view, frame_bgr, bg_opacity=bg_opacity, scale_ui=1.6)

#         # 2) Pure OpenCV Outer Diameter measurement
#         cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 2)
#         cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 2)

#         dim_items = []
#         metrics = {}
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
#                 if area >= cfg["min_area_px"] and len(c) >= 5:
#                     (cx, cy), (ma, MA), _ = cv2.fitEllipse(c)
#                     dia_px = (ma + MA) / 2.0
#                     od_mm = (dia_px / ppm) + offset_mm

#                     ok = abs(od_mm - nom_od) <= tol_od
#                     box_color = (0, 255, 0) if ok else (0, 80, 255)
#                     status = "OK" if ok else "NG"

#                     half = int(round(dia_px / 2.0))
#                     x1, y1 = int(round(cx)) - half, int(round(cy)) - half
#                     x2, y2 = int(round(cx)) + half, int(round(cy)) + half

#                     cv2.drawContours(view, [c], -1, (255, 180, 0), 3)
#                     cv2.rectangle(view, (x1, y1), (x2, y2), box_color, 4)
#                     cv2.circle(view, (int(round(cx)), int(round(cy))), 5, (0, 255, 255), -1)

#                     label = f"OD(W): {od_mm:.3f}mm [{status}]"
#                     px_label = f"{dia_px:.2f} px"
#                     draw_text_with_bg_opacity(
#                         view, label,
#                         org=(max(20, x1 - 40), max(80, y1 - 25)),
#                         font_scale=1.35, text_color=box_color, bg_opacity=bg_opacity, thickness=3
#                     )
#                     draw_text_with_bg_opacity(
#                         view, px_label,
#                         org=(max(20, x1), min(ch - 30, y2 + 55)),
#                         font_scale=1.10, text_color=(0, 255, 255), bg_opacity=bg_opacity, thickness=3
#                     )

#                     metrics["outer_dia_mm"] = round(od_mm, 4)
#                     metrics["outer_dia_px"] = round(dia_px, 2)
#                     metrics["od_status"] = status
#                     dim_items.append({
#                         "type": "outer_diameter",
#                         "outer_dia_mm": metrics["outer_dia_mm"],
#                         "status": status,
#                     })

#         hud = f"TOP (OpenCV+VIS) | ppm={ppm:.4f} | spec={nom_od:.3f}+/-{tol_od:.3f}mm"
#         draw_text_with_bg_opacity(
#             view, hud, org=(25, ch - 28), font_scale=0.95, text_color=(0, 255, 255), bg_opacity=bg_opacity, thickness=2
#         )

#         all_items = vis_items + dim_items
#         summary = {
#             "count": len(all_items),
#             "visual_count": len(vis_items),
#             "dim_count": len(dim_items),
#             "metrics": metrics,
#         }
#         return view, all_items, summary

#     def _infer_side_cam(self, frame_bgr, cam_entry, top_hole_only=False, bg_opacity=0.80):
#         """
#         LEFT & RIGHT cameras:
#         1) Resizes to calib_w x calib_h and undistorts using per-camera calibration matrices.
#         2) Runs `best.pt` visual defect detection.
#         3) Runs `Dimension_best.pt` segmentation with morphological mask cleanup,
#            homography projection, scale_correction, and per-camera offsets.
#         """
#         cfg = cam_entry["cfg"]
#         cw, ch = cfg["calib_w"], cfg["calib_h"]
#         scale = cfg["scale_correction"]
#         offs = cfg["offsets"]
#         homography = cam_entry["homography"]

#         resized = cv2.resize(frame_bgr, (cw, ch), interpolation=cv2.INTER_AREA)
#         target_mtx = cam_entry["new_cam_mtx"] if cfg["use_new_cam_mtx"] else cam_entry["mtx"]
#         view = cv2.undistort(resized, cam_entry["mtx"], cam_entry["dist"], None, target_mtx)

#         # 1) Visual defect boxes (`best.pt`) on calibrated view
#         vis_items = self._draw_visual_boxes(view, view, bg_opacity=bg_opacity, scale_ui=1.0)

#         # 2) Dimensional segmentation (`Dimension_best.pt`)
#         results = self._predict_model(self.dim_model, view, use_retina_masks=True)

#         cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 1)
#         cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 1)

#         dim_items = []
#         metrics = {}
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
#                     mask_bin = (masks_data[i].cpu().numpy() * 255).astype(np.uint8)
#                     if mask_bin.shape[:2] != (ch, cw):
#                         mask_bin = cv2.resize(mask_bin, (cw, ch), interpolation=cv2.INTER_NEAREST)

#                     clean_mask = cv2.morphologyEx(mask_bin, cv2.MORPH_OPEN, OPEN_KERNEL)
#                     contours, _ = cv2.findContours(clean_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
#                     if not contours:
#                         continue

#                     contour = max(contours, key=cv2.contourArea).astype(np.float32)
#                     cv2.polylines(view, [np.int32(contour)], True, (255, 0, 0), 2)

#                     x, y, w, h = cv2.boundingRect(np.int32(contour))
#                     tl_mm = self._px_to_mm([x, y], homography)
#                     bl_mm = self._px_to_mm([x, y + h], homography)

#                     length_mm = math.hypot(bl_mm[0] - tl_mm[0], bl_mm[1] - tl_mm[1]) * scale + offs["length"]
#                     metrics["body_len_mm"] = round(length_mm, 3)
#                     dim_items.append({"type": "body", "body_len_mm": metrics["body_len_mm"]})

#                     cv2.rectangle(view, (x, y), (x + w, y + h), (0, 255, 0), 2)
#                     draw_text_with_bg_opacity(
#                         view,
#                         f"Body L:{length_mm:.2f}mm",
#                         org=(x + 15, max(30, y - 10)),
#                         font_scale=0.65,
#                         text_color=(0, 255, 0),
#                         bg_opacity=bg_opacity,
#                     )
#                 else:
#                     contour = np.array(masks_xy[i], dtype=np.float32).reshape((-1, 1, 2))
#                     rect = cv2.minAreaRect(contour)
#                     box_px = cv2.boxPoints(rect)
#                     box_mm = cv2.perspectiveTransform(np.array([box_px], dtype=np.float32), homography)[0]

#                     d1 = math.hypot(box_mm[1][0] - box_mm[0][0], box_mm[1][1] - box_mm[0][1])
#                     d2 = math.hypot(box_mm[2][0] - box_mm[1][0], box_mm[2][1] - box_mm[1][1])
#                     dia_mm = ((d1 + d2) / 2.0) * scale + offs["hole_dia"]

#                     cx, cy = int(rect[0][0]), int(rect[0][1])
#                     holes.append({
#                         "contour": contour,
#                         "box_px": box_px,
#                         "center_px": (cx, cy),
#                         "center_mm": self._px_to_mm([cx, cy], homography),
#                         "dia_mm": dia_mm,
#                     })

#             holes.sort(key=lambda item: item["center_px"][1])

#             display_holes = holes[:1] if top_hole_only else holes
#             for idx, h_info in enumerate(display_holes, 1):
#                 label_tag = "Top Hole" if idx == 1 else f"Hole {idx}"
#                 cv2.polylines(view, [np.int32(h_info["contour"])], True, (255, 0, 0), 2)
#                 cv2.drawContours(view, [np.int32(h_info["box_px"])], 0, (0, 255, 0), 2)
#                 cv2.circle(view, h_info["center_px"], 3, (0, 255, 255), -1)
#                 draw_text_with_bg_opacity(
#                     view,
#                     f"{label_tag} Dia:{h_info['dia_mm']:.2f}",
#                     org=(h_info["center_px"][0] + 20, max(30, h_info["center_px"][1] + 5)),
#                     font_scale=0.65,
#                     text_color=(0, 255, 0),
#                     bg_opacity=bg_opacity,
#                 )
#                 dia_rounded = round(h_info["dia_mm"], 3)
#                 if idx == 1:
#                     metrics["top_hole_dia_mm"] = dia_rounded
#                 else:
#                     metrics[f"hole_{idx}_dia_mm"] = dia_rounded
#                 dim_items.append({"type": "hole", "hole_index": idx, "dia_mm": dia_rounded})

#             if not top_hole_only and len(holes) >= 2:
#                 top_h, bot_h = holes[0], holes[-1]
#                 dist_mm = (
#                     math.hypot(
#                         bot_h["center_mm"][0] - top_h["center_mm"][0],
#                         bot_h["center_mm"][1] - top_h["center_mm"][1],
#                     ) * scale
#                     + offs["dist"]
#                 )
#                 metrics["hole_dist_mm"] = round(dist_mm, 3)
#                 dim_items.append({"type": "hole_distance", "hole_dist_mm": metrics["hole_dist_mm"]})

#                 cv2.line(view, top_h["center_px"], bot_h["center_px"], (0, 255, 255), 2)
#                 mx = (top_h["center_px"][0] + bot_h["center_px"][0]) // 2
#                 my = (top_h["center_px"][1] + bot_h["center_px"][1]) // 2
#                 draw_text_with_bg_opacity(
#                     view,
#                     f"Dist:{dist_mm:.2f}mm",
#                     org=(mx + 15, max(30, my)),
#                     font_scale=0.65,
#                     text_color=(0, 255, 255),
#                     bg_opacity=bg_opacity,
#                 )

#         hud = (
#             f"{cam_entry['name']} | s={scale:.4f} | l={offs['length']:+.2f} | "
#             f"d={offs['dist']:+.2f} | h={offs['hole_dia']:+.2f}"
#         )
#         draw_text_with_bg_opacity(
#             view, hud, org=(15, ch - 20), font_scale=0.58, text_color=(0, 255, 255), bg_opacity=bg_opacity
#         )

#         all_items = vis_items + dim_items
#         summary = {
#             "count": len(all_items),
#             "visual_count": len(vis_items),
#             "dim_count": len(dim_items),
#             "metrics": metrics,
#         }
#         return view, all_items, summary

#     def process_frame(self, frame_bgr, cam_entry, top_hole_only=False, bg_opacity=0.80):
#         t0 = time.perf_counter()
#         if cam_entry["mode"] == "TOP_OPENCV_AND_VIS":
#             view, items, summary = self._infer_top_cam(frame_bgr, cam_entry["cfg"], bg_opacity=bg_opacity)
#         else:
#             view, items, summary = self._infer_side_cam(
#                 frame_bgr, cam_entry, top_hole_only=top_hole_only, bg_opacity=bg_opacity
#             )
#         infer_ms = (time.perf_counter() - t0) * 1000.0
#         return view, items, summary, infer_ms


# # ==============================================================================
# # 4. 2-FPS NO-QUEUE SEQUENTIAL HIKROBOT GRABBER
# # ==============================================================================
# class HikrobotSequentialGrabber:
#     def __init__(self, slot_profiles, target_fps=2.0):
#         self.slot_profiles = slot_profiles
#         self.target_fps = float(target_fps)
#         self.frame_interval = 1.0 / self.target_fps if self.target_fps > 0 else 0.5
#         self.allocated = []

#     def discover_devices(self, retries=3, retry_delay_s=0.5):
#         for attempt in range(1, retries + 1):
#             device_list = MV_CC_DEVICE_INFO_LIST()
#             tlayer_type = MV_GIGE_DEVICE | MV_USB_DEVICE

#             ret = MvCamera.MV_CC_EnumDevices(tlayer_type, device_list)
#             if ret != 0:
#                 raise RuntimeError(f"Device enumeration SDK error. Code: 0x{ret:x}")

#             if device_list.nDeviceNum > 0:
#                 discovered = []
#                 for idx in range(device_list.nDeviceNum):
#                     dev_info = ctypes.cast(
#                         device_list.pDeviceInfo[idx], ctypes.POINTER(MV_CC_DEVICE_INFO)
#                     ).contents

#                     if dev_info.nTLayerType == MV_GIGE_DEVICE:
#                         gige = dev_info.SpecialInfo.stGigEInfo
#                         sn = decode_c_str(gige.chSerialNumber)
#                         model = decode_c_str(gige.chModelName)
#                         ip = format_ipv4(gige.nCurrentIp)
#                     elif dev_info.nTLayerType == MV_USB_DEVICE:
#                         usb = dev_info.SpecialInfo.stUsb3VInfo
#                         sn = decode_c_str(usb.chSerialNumber)
#                         model = decode_c_str(usb.chModelName)
#                         ip = "USB3"
#                     else:
#                         continue

#                     discovered.append({
#                         "index": idx,
#                         "serial": sn,
#                         "model": model,
#                         "ip": ip,
#                         "dev_info": dev_info,
#                     })

#                 discovered.sort(key=lambda d: (d["ip"], d["serial"]))
#                 return discovered

#             if attempt < retries:
#                 print(
#                     f"[WARN] EnumDevices returned 0 cameras "
#                     f"(attempt {attempt}/{retries}); retrying in {retry_delay_s}s..."
#                 )
#                 time.sleep(retry_delay_s)

#         raise RuntimeError(
#             "No Hikrobot cameras found. Close Hikrobot MVS Client or any lingering Python processes, "
#             "and check GigE switch power/cables and network adapter IP/subnet."
#         )

#     def open_configured_cameras(self):
#         discovered = self.discover_devices()
#         by_serial = {d["serial"]: d for d in discovered if d["serial"]}

#         print(f"[DISCOVERED] {len(discovered)} Hikrobot camera(s):")
#         for d in discovered:
#             print(f"  - SN: {d['serial']} | Model: {d['model']} | IP: {d['ip']}")

#         for profile in self.slot_profiles:
#             slot_name = profile["name"]
#             target_sn = profile["serial"]

#             if target_sn not in by_serial:
#                 print(f"[WARN] {slot_name} camera (SN: {target_sn}) not connected — skipping slot.")
#                 continue

#             dev = by_serial[target_sn]
#             cam = MvCamera()

#             ret = cam.MV_CC_CreateHandle(dev["dev_info"])
#             if ret != 0:
#                 raise RuntimeError(f"[{slot_name}] CreateHandle failed: 0x{ret:x}")

#             ret = cam.MV_CC_OpenDevice(MV_ACCESS_Exclusive, 0)
#             if ret != 0:
#                 raise RuntimeError(f"[{slot_name}] OpenDevice failed: 0x{ret:x}")

#             if dev["dev_info"].nTLayerType == MV_GIGE_DEVICE:
#                 pkt_size = cam.MV_CC_GetOptimalPacketSize()
#                 if int(pkt_size) > 0:
#                     cam.MV_CC_SetIntValue("GevSCPSPacketSize", int(pkt_size))

#             # Full sensor resolution & 1-node no-queue software trigger
#             cam.MV_CC_SetIntValue("OffsetX", 0)
#             cam.MV_CC_SetIntValue("OffsetY", 0)
#             cam.MV_CC_SetIntValue("Width", 2448)
#             cam.MV_CC_SetIntValue("Height", 2048)

#             cam.MV_CC_SetImageNodeNum(1)

#             cam.MV_CC_SetEnumValue("ExposureAuto", 0)
#             cam.MV_CC_SetEnumValue("GainAuto", 0)
#             cam.MV_CC_SetEnumValue("AcquisitionMode", MV_ACQ_MODE_CONTINUOUS)
#             cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_ON)
#             cam.MV_CC_SetEnumValue("TriggerSource", MV_TRIGGER_SOURCE_SOFTWARE)

#             cam.MV_CC_SetFloatValue("ExposureTime", float(profile["exposure"]))
#             cam.MV_CC_SetFloatValue("Gain", float(profile["gain"]))

#             ret = cam.MV_CC_StartGrabbing()
#             if ret != 0:
#                 raise RuntimeError(f"[{slot_name}] StartGrabbing failed: 0x{ret:x}")

#             entry = {
#                 "name": slot_name,
#                 "mode": profile["mode"],
#                 "serial": dev["serial"],
#                 "model": dev["model"],
#                 "ip": dev["ip"],
#                 "cam": cam,
#                 "cfg": profile,
#                 "bgr_buf": None,
#                 "buf_size": 0,
#             }

#             if profile["mode"] == "SIDE_BOTH_MODELS":
#                 mtx = np.load(profile["mtx_file"])
#                 dist = np.load(profile["dist_file"])
#                 homography = np.load(profile["homography_file"])
#                 new_cam_mtx, _ = cv2.getOptimalNewCameraMatrix(
#                     mtx, dist,
#                     (profile["calib_w"], profile["calib_h"]),
#                     1,
#                     (profile["calib_w"], profile["calib_h"]),
#                 )
#                 entry["mtx"] = mtx
#                 entry["dist"] = dist
#                 entry["homography"] = homography
#                 entry["new_cam_mtx"] = new_cam_mtx

#             self.allocated.append(entry)
#             print(
#                 f"[ALLOCATED] {slot_name} -> SN: {dev['serial']} "
#                 f"({dev['model']} @ {dev['ip']}) | Mode: {profile['mode']} | "
#                 f"Exp: {profile['exposure']}us | Gain: {profile['gain']}"
#             )

#         if not self.allocated:
#             raise RuntimeError("None of the configured LEFT/RIGHT/TOP serials matched connected cameras.")

#     def _drain_stale_buffer(self, cam):
#         if hasattr(cam, "MV_CC_ClearImageBuffer"):
#             cam.MV_CC_ClearImageBuffer()
#             return

#         while True:
#             st_stale = MV_FRAME_OUT()
#             ctypes.memset(ctypes.byref(st_stale), 0, ctypes.sizeof(st_stale))
#             ret = cam.MV_CC_GetImageBuffer(st_stale, 0)
#             if ret == 0:
#                 cam.MV_CC_FreeImageBuffer(st_stale)
#             else:
#                 break

#     def capture_single_frame(self, entry, timeout_ms=1500):
#         cam = entry["cam"]
#         name = entry["name"]

#         self._drain_stale_buffer(cam)

#         ret = cam.MV_CC_SetCommandValue("TriggerSoftware")
#         if ret != 0:
#             print(f"[ERROR] [{name}] TriggerSoftware failed: 0x{ret:x}")
#             return None

#         st_out_frame = MV_FRAME_OUT()
#         ctypes.memset(ctypes.byref(st_out_frame), 0, ctypes.sizeof(st_out_frame))

#         ret = cam.MV_CC_GetImageBuffer(st_out_frame, timeout_ms)
#         if ret != 0:
#             print(f"[ERROR] [{name}] GetImageBuffer failed: 0x{ret:x}")
#             return None

#         width = st_out_frame.stFrameInfo.nWidth
#         height = st_out_frame.stFrameInfo.nHeight
#         pixel_type = st_out_frame.stFrameInfo.enPixelType
#         bgr_buf_size = width * height * 3

#         if entry["bgr_buf"] is None or entry["buf_size"] != bgr_buf_size:
#             entry["bgr_buf"] = (ctypes.c_ubyte * bgr_buf_size)()
#             entry["buf_size"] = bgr_buf_size

#         st_convert = MV_CC_PIXEL_CONVERT_PARAM()
#         ctypes.memset(ctypes.byref(st_convert), 0, ctypes.sizeof(st_convert))
#         st_convert.nWidth = width
#         st_convert.nHeight = height
#         st_convert.pSrcData = st_out_frame.pBufAddr
#         st_convert.nSrcDataLen = st_out_frame.stFrameInfo.nFrameLen
#         st_convert.enSrcPixelType = pixel_type
#         st_convert.enDstPixelType = PixelType_Gvsp_BGR8_Packed
#         st_convert.pDstBuffer = entry["bgr_buf"]
#         st_convert.nDstBufferSize = bgr_buf_size

#         ret = cam.MV_CC_ConvertPixelType(st_convert)
#         cam.MV_CC_FreeImageBuffer(st_out_frame)
#         if ret != 0:
#             print(f"[ERROR] [{name}] ConvertPixelType failed: 0x{ret:x}")
#             return None

#         full_frame_bgr = (
#             np.frombuffer(entry["bgr_buf"], dtype=np.uint8)
#             .reshape((height, width, 3))
#             .copy()
#         )

#         if entry["cfg"].get("rotate_180", False):
#             full_frame_bgr = cv2.rotate(full_frame_bgr, cv2.ROTATE_180)

#         return full_frame_bgr

#     def capture_all_sequentially(self, engine=None, top_hole_only=False, bg_opacity=0.80):
#         results = {}
#         total_items_across_cams = 0

#         for entry in self.allocated:
#             name = entry["name"]
#             t0 = time.perf_counter()
#             frame = self.capture_single_frame(entry)
#             elapsed_ms = (time.perf_counter() - t0) * 1000.0

#             if frame is not None:
#                 annotated_frame = frame
#                 items = []
#                 summary = {"count": 0, "visual_count": 0, "dim_count": 0, "metrics": {}}
#                 infer_ms = 0.0

#                 if engine is not None:
#                     annotated_frame, items, summary, infer_ms = engine.process_frame(
#                         frame,
#                         cam_entry=entry,
#                         top_hole_only=top_hole_only,
#                         bg_opacity=bg_opacity,
#                     )

#                 total_items_across_cams += summary["count"]
#                 h, w, _ = annotated_frame.shape
#                 print(
#                     f"[2FPS] {name} [SN:{entry['serial']}]: {w}x{h} | "
#                     f"cap={elapsed_ms:.1f}ms | proc={infer_ms:.1f}ms | "
#                     f"vis={summary['visual_count']} dim={summary['dim_count']} | "
#                     f"metrics={summary['metrics']}"
#                 )
#                 results[name] = {
#                     "frame": frame,
#                     "annotated": annotated_frame,
#                     "items": items,
#                     "summary": summary,
#                     "elapsed_ms": elapsed_ms,
#                     "infer_ms": infer_ms,
#                     "meta": entry,
#                 }
#             else:
#                 print(f"[FAILED] {name} [SN:{entry['serial']}]")

#         print(f"[CYCLE ADD-UP] Total items across cameras: {total_items_across_cams}")
#         return results

#     def show_combined_single_window(self, results, tile_w=640, tile_h=480,
#                                     cols=2, bg_opacity=0.80,
#                                     window_name="Pin 1510 3-Cam 2FPS Inspection"):
#         items = list(results.items())
#         n_cams = max(1, len(items))
#         actual_cols = min(cols, n_cams)
#         rows = math.ceil(n_cams / actual_cols)

#         canvas_h = rows * tile_h
#         canvas_w = actual_cols * tile_w
#         canvas = np.zeros((canvas_h, canvas_w, 3), dtype=np.uint8)

#         total_add_up = 0

#         for idx, (slot_name, res_item) in enumerate(items):
#             r = idx // actual_cols
#             c = idx % actual_cols
#             y0 = r * tile_h
#             x0 = c * tile_w

#             vis_src = res_item.get("annotated", res_item["frame"])
#             meta = res_item["meta"]
#             summary = res_item.get("summary", {})
#             item_count = int(summary.get("count", 0))
#             total_add_up += item_count

#             h, w, _ = vis_src.shape
#             scale = min(tile_w / float(w), tile_h / float(h))
#             fit_w = max(1, int(w * scale))
#             fit_h = max(1, int(h * scale))
#             resized = cv2.resize(vis_src, (fit_w, fit_h), interpolation=cv2.INTER_AREA)

#             tile = np.zeros((tile_h, tile_w, 3), dtype=np.uint8)
#             ox = (tile_w - fit_w) // 2
#             oy = (tile_h - fit_h) // 2
#             tile[oy:oy + fit_h, ox:ox + fit_w] = resized

#             mode_tag = "TOP(OD+VIS)" if meta["mode"] == "TOP_OPENCV_AND_VIS" else "SIDE(DIM+VIS)"
#             label = (
#                 f"{slot_name} | {mode_tag} | SN:{meta['serial']} | "
#                 f"Cnt:{item_count} | {res_item.get('infer_ms', 0.0):.1f}ms"
#             )
#             draw_text_with_bg_opacity(
#                 tile,
#                 label,
#                 org=(12, 26),
#                 font_scale=0.48,
#                 text_color=(0, 255, 140),
#                 bg_color=(12, 12, 12),
#                 bg_opacity=bg_opacity,
#             )

#             canvas[y0:y0 + tile_h, x0:x0 + tile_w] = tile

#         draw_text_with_bg_opacity(
#             canvas,
#             f"2 FPS NO-QUEUE | TOTAL ADD-UP ITEMS: {total_add_up} | [h]=Toggle Holes | [s]=Save | [q]=Quit",
#             org=(16, canvas_h - 16),
#             font_scale=0.55,
#             text_color=(0, 255, 255),
#             bg_color=(12, 12, 12),
#             bg_opacity=bg_opacity,
#         )

#         cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
#         cv2.resizeWindow(window_name, canvas_w, canvas_h)
#         cv2.imshow(window_name, canvas)
#         return canvas

#     def close_all(self):
#         for entry in self.allocated:
#             cam = entry["cam"]
#             cam.MV_CC_StopGrabbing()
#             cam.MV_CC_CloseDevice()
#             cam.MV_CC_DestroyHandle()
#             print(f"[CLOSED] {entry['name']} (SN: {entry['serial']})")
#         cv2.destroyAllWindows()


# # ==============================================================================
# # 5. MAIN ENTRY POINT
# # ==============================================================================
# if __name__ == "__main__":
#     output_dir = BASE_DIR / "video_2fps_dual_model_captures"
#     os.makedirs(output_dir, exist_ok=True)

#     engine = Pin1510InspectionEngine(
#         visual_weights_path=VISUAL_WEIGHTS,
#         dim_weights_path=DIM_WEIGHTS,
#         conf_thresh=CONF_THRESH,
#         iou_thresh=IOU_THRESH,
#         imgsz=IMGSZ,
#         device=0,
#     )

#     grabber = HikrobotSequentialGrabber(
#         slot_profiles=SLOT_PROFILES,
#         target_fps=2.0,
#     )

#     try:
#         grabber.open_configured_cameras()
#         print("\n[RUNNING 2 FPS NO-QUEUE | TOP=OPENCV+VIS | LEFT&RIGHT=DIM+VIS] 'h'=Toggle Holes | 's'=Save | 'q'/ESC=Quit")

#         latest_results = {}
#         latest_canvas = None
#         top_hole_only = False

#         while True:
#             cycle_start = time.perf_counter()

#             latest_results = grabber.capture_all_sequentially(
#                 engine=engine,
#                 top_hole_only=top_hole_only,
#                 bg_opacity=0.80,
#             )
#             latest_canvas = grabber.show_combined_single_window(
#                 latest_results,
#                 tile_w=640,
#                 tile_h=480,
#                 cols=2,
#                 bg_opacity=0.80,
#             )

#             elapsed = time.perf_counter() - cycle_start
#             sleep_remaining = max(0.0, grabber.frame_interval - elapsed)
#             sleep_deadline = time.perf_counter() + sleep_remaining

#             should_exit = False
#             while True:
#                 key = cv2.waitKey(5) & 0xFF
#                 if key in (ord("q"), 27):
#                     should_exit = True
#                     break
#                 elif key == ord("h"):
#                     top_hole_only = not top_hole_only
#                     print(f"[MODE] top_hole_only = {top_hole_only}")
#                 elif key == ord("s") and latest_results:
#                     ts = int(time.time() * 1000)
#                     metrics_dump = {}
#                     for slot_name, item in latest_results.items():
#                         sn = item["meta"]["serial"]
#                         img = item.get("annotated", item["frame"])
#                         path = output_dir / f"{slot_name}_{sn}_{ts}.png"
#                         cv2.imwrite(str(path), img)
#                         metrics_dump[slot_name] = item["summary"]["metrics"]
#                         print(f"[SAVED] {path} ({img.shape[1]}x{img.shape[0]})")

#                     if latest_canvas is not None:
#                         grid_path = output_dir / f"COMBINED_GRID_{ts}.png"
#                         cv2.imwrite(str(grid_path), latest_canvas)

#                     json_path = output_dir / f"metrics_{ts}.json"
#                     json_path.write_text(json.dumps(metrics_dump, indent=2))
#                     print(f"[SAVED] {json_path}:\n{json.dumps(metrics_dump, indent=2)}")

#                 if time.perf_counter() >= sleep_deadline:
#                     break

#             if should_exit:
#                 break

#     finally:
#         grabber.close_all()


import os
import sys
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

for p in (str(BASE_DIR), str(PARENT_DIR), MVS_PYTHON_PATH):
    if os.path.exists(p) and p not in sys.path:
        sys.path.insert(0, p)

from MvCameraControl_class import *


# ==============================================================================
# 1. FINAL LOCKED CONFIGURATION (DUAL-EXPOSURE: VISUAL + MEASUREMENT)
# ==============================================================================
VISUAL_WEIGHTS = next(
    (p for p in [BASE_DIR / "best.pt", PARENT_DIR / "best.pt"] if p.exists()),
    BASE_DIR / "best.pt",
)
DIM_WEIGHTS = next(
    (p for p in [
        BASE_DIR / "Dimension_best.pt",
        BASE_DIR / "dimension_best.pt",
        PARENT_DIR / "Dimension_best.pt",
        PARENT_DIR / "dimension_best.pt",
    ] if p.exists()),
    BASE_DIR / "Dimension_best.pt",
)

# Spec sheet: 100631510 (M631510) Pin
NOMINALS = {
    "body_len":  (87.6,   0.2),     # 87.4 - 87.8 mm
    "body_wid":  (11.979, 0.021),   # 11.958 - 12.000 mm (TOP camera)
    "hole_dia":  (3.2,    0.25),    # 2.95 - 3.45 mm
    "hole_dist": (81.2,   0.2),     # 81.0 - 81.4 mm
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
DIM_IOU_THRESH = 0.70  # Matches standalone Dimension_best.pt default
IMGSZ = 1280
EXPOSURE_SETTLE_S = 0.015  # Brief settle after switching ExposureTime/Gain before TriggerSoftware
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
# 3. UNIFIED DUAL-EXPOSURE INSPECTION & MEASUREMENT ENGINE
# ==============================================================================
class Pin1510InspectionEngine:
    """
    - Visual frame (`vis_frame`, captured at visual exposure/gain): runs `best.pt`.
    - Measurement frame (`dim_frame`, captured at measurement exposure/gain):
        * TOP camera: runs exact OpenCV outer-diameter (OD) measurement.
        * LEFT & RIGHT cameras: runs `Dimension_best.pt` dimensional segmentation.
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

    def _undistort_side(self, frame_bgr, cam_entry):
        cfg = cam_entry["cfg"]
        cw, ch = cfg["calib_w"], cfg["calib_h"]
        resized = cv2.resize(frame_bgr, (cw, ch), interpolation=cv2.INTER_AREA)
        target_mtx = cam_entry["new_cam_mtx"] if cfg["use_new_cam_mtx"] else cam_entry["mtx"]
        return cv2.undistort(resized, cam_entry["mtx"], cam_entry["dist"], None, target_mtx)

    def _draw_visual_boxes(self, target_canvas, vis_input_bgr, bg_opacity=0.80, scale_ui=1.0):
        """
        Runs `best.pt` on the clean `vis_input_bgr` (captured at visual exposure/gain)
        and draws detected boxes onto `target_canvas`.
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
        1) Runs exact OpenCV Outer Diameter (Width) measurement on clean `dim_frame_bgr` (exp=5000, gain=0.0).
        2) Runs `best.pt` visual defect detection on clean `vis_frame_bgr` (exp=5245, gain=3.44).
        """
        view = dim_frame_bgr.copy()
        ch, cw = view.shape[:2]
        ppm = float(cfg["ppm"])
        offset_mm = float(cfg["offset_mm"])
        nom_od, tol_od = NOMINALS["body_wid"]

        cv2.line(view, (cw // 2, 0), (cw // 2, ch), (0, 0, 255), 2)
        cv2.line(view, (0, ch // 2), (cw, ch // 2), (0, 0, 255), 2)

        # 1) Pure OpenCV Outer Diameter measurement on CLEAN measurement frame
        dim_items = []
        metrics = {}
        gray = cv2.cvtColor(dim_frame_bgr, cv2.COLOR_BGR2GRAY)

        if int(gray.max()) >= 40:
            blur = cv2.GaussianBlur(gray, (5, 5), 0)
            _, mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, TOP_CLOSE_KERNEL)
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, OPEN_KERNEL)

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

        # 2) Visual defect boxes (`best.pt`) on CLEAN visual-exposure frame
        vis_input = vis_frame_bgr if vis_frame_bgr is not None else dim_frame_bgr
        vis_items = self._draw_visual_boxes(view, vis_input, bg_opacity=bg_opacity, scale_ui=1.6)

        hud = (
            f"TOP (OD exp={cfg['exposure']:.0f} | VIS exp={cfg['vis_exposure']:.0f}) | "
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
        1) Undistorts `dim_frame_bgr` (exp=10000/12500) -> runs `Dimension_best.pt` on CLEAN image.
        2) Undistorts `vis_frame_bgr` (exp=20000, gain=9.5) -> runs `best.pt` on CLEAN image.
        3) Renders all dimensional & visual annotations onto `view`.
        """
        cfg = cam_entry["cfg"]
        cw, ch = cfg["calib_w"], cfg["calib_h"]
        scale = cfg["scale_correction"]
        offs = cfg["offsets"]
        homography = cam_entry["homography"]

        clean_dim = self._undistort_side(dim_frame_bgr, cam_entry)
        clean_vis = self._undistort_side(vis_frame_bgr, cam_entry) if vis_frame_bgr is not None else clean_dim

        view = clean_dim.copy()

        # 1) Dimensional segmentation (`Dimension_best.pt`) on CLEAN measurement image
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

        # 2) Visual defect boxes (`best.pt`) on CLEAN visual-exposure image
        vis_items = self._draw_visual_boxes(view, clean_vis, bg_opacity=bg_opacity, scale_ui=1.0)

        hud = (
            f"{cam_entry['name']} | DIM({cfg['exposure']:.0f}us/{cfg['gain']}g) "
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
# 4. 2-FPS DUAL-EXPOSURE SEQUENTIAL HIKROBOT GRABBER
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
                "bgr_buf": None,
                "buf_size": 0,
                "last_exp": float(profile["exposure"]),
                "last_gain": float(profile["gain"]),
            }

            if profile["mode"] == "SIDE_BOTH_MODELS":
                mtx = np.load(profile["mtx_file"])
                dist = np.load(profile["dist_file"])
                homography = np.load(profile["homography_file"])
                new_cam_mtx, _ = cv2.getOptimalNewCameraMatrix(
                    mtx, dist,
                    (profile["calib_w"], profile["calib_h"]),
                    1,
                    (profile["calib_w"], profile["calib_h"]),
                )
                entry["mtx"] = mtx
                entry["dist"] = dist
                entry["homography"] = homography
                entry["new_cam_mtx"] = new_cam_mtx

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

    def capture_single_frame(self, entry, exposure_us=None, gain_db=None, timeout_ms=1500):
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

        width = st_out_frame.stFrameInfo.nWidth
        height = st_out_frame.stFrameInfo.nHeight
        pixel_type = st_out_frame.stFrameInfo.enPixelType
        bgr_buf_size = width * height * 3

        if entry["bgr_buf"] is None or entry["buf_size"] != bgr_buf_size:
            entry["bgr_buf"] = (ctypes.c_ubyte * bgr_buf_size)()
            entry["buf_size"] = bgr_buf_size

        st_convert = MV_CC_PIXEL_CONVERT_PARAM()
        ctypes.memset(ctypes.byref(st_convert), 0, ctypes.sizeof(st_convert))
        st_convert.nWidth = width
        st_convert.nHeight = height
        st_convert.pSrcData = st_out_frame.pBufAddr
        st_convert.nSrcDataLen = st_out_frame.stFrameInfo.nFrameLen
        st_convert.enSrcPixelType = pixel_type
        st_convert.enDstPixelType = PixelType_Gvsp_BGR8_Packed
        st_convert.pDstBuffer = entry["bgr_buf"]
        st_convert.nDstBufferSize = bgr_buf_size

        ret = cam.MV_CC_ConvertPixelType(st_convert)
        cam.MV_CC_FreeImageBuffer(st_out_frame)
        if ret != 0:
            print(f"[ERROR] [{name}] ConvertPixelType failed: 0x{ret:x}")
            return None

        full_frame_bgr = (
            np.frombuffer(entry["bgr_buf"], dtype=np.uint8)
            .reshape((height, width, 3))
            .copy()
        )

        if entry["cfg"].get("rotate_180", False):
            full_frame_bgr = cv2.rotate(full_frame_bgr, cv2.ROTATE_180)

        return full_frame_bgr

    def capture_all_sequentially(self, engine=None, top_hole_only=False, bg_opacity=0.80):
        """
        For each camera:
          1) Capture visual frame at `vis_exposure` / `vis_gain` (for `best.pt`).
          2) Switch to measurement `exposure` / `gain` and capture measurement frame
             (for `Dimension_best.pt` on LEFT/RIGHT and OpenCV OD on TOP).
        """
        results = {}
        total_items_across_cams = 0

        for entry in self.allocated:
            name = entry["name"]
            cfg = entry["cfg"]
            t0 = time.perf_counter()

            # Step 1: Capture Visual Frame (higher exposure/gain for defect detection)
            vis_frame = self.capture_single_frame(
                entry,
                exposure_us=cfg["vis_exposure"],
                gain_db=cfg["vis_gain"],
            )

            # Step 2: Switch to Measurement Exposure/Gain and capture Measurement Frame
            dim_frame = self.capture_single_frame(
                entry,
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
                    f"[2FPS] {name} [SN:{entry['serial']}]: {w}x{h} | "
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
                                    window_name="Pin 1510 3-Cam Dual-Exposure Inspection"):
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
            f"DUAL-EXPOSURE 2FPS | TOTAL ITEMS: {total_add_up} | [h]=Toggle Holes | [s]=Save | [q]=Quit",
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


# ==============================================================================
# 5. MAIN ENTRY POINT
# ==============================================================================
if __name__ == "__main__":
    output_dir = BASE_DIR / "video_2fps_dual_exposure_captures"
    os.makedirs(output_dir, exist_ok=True)

    engine = Pin1510InspectionEngine(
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
        print("\n[RUNNING DUAL-EXPOSURE 2 FPS | VIS EXP -> DIM EXP] 'h'=Toggle Holes | 's'=Save | 'q'/ESC=Quit")

        latest_results = {}
        latest_canvas = None
        top_hole_only = False

        while True:
            cycle_start = time.perf_counter()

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
                        path = output_dir / f"{slot_name}_{sn}_{ts}.png"
                        cv2.imwrite(str(path), img)

                        if item.get("vis_frame") is not None:
                            vis_path = output_dir / f"{slot_name}_{sn}_{ts}_vis_raw.png"
                            cv2.imwrite(str(vis_path), item["vis_frame"])

                        metrics_dump[slot_name] = item["summary"]["metrics"]
                        print(f"[SAVED] {path} ({img.shape[1]}x{img.shape[0]})")

                    if latest_canvas is not None:
                        grid_path = output_dir / f"COMBINED_GRID_{ts}.png"
                        cv2.imwrite(str(grid_path), latest_canvas)

                    json_path = output_dir / f"metrics_{ts}.json"
                    json_path.write_text(json.dumps(metrics_dump, indent=2))
                    print(f"[SAVED] {json_path}:\n{json.dumps(metrics_dump, indent=2)}")

                if time.perf_counter() >= sleep_deadline:
                    break

            if should_exit:
                break

    finally:
        grabber.close_all()