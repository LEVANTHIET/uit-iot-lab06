"""Thuật toán phát hiện khuôn mặt 3 tầng MTCNN tách mô-đun sạch gọn."""

from typing import Any

import cv2
import numpy as np


def _build_scales(height: int, width: int, minsize: float, factor: float) -> list[float]:
    """Tạo kim tự tháp tỷ lệ ảnh cho tầng PNet."""
    scales: list[float] = []
    min_dim = float(min(height, width))
    scale_base = 12.0 / float(minsize)
    min_dim *= scale_base
    power = 0
    while min_dim >= 12.0:
        scales.append(scale_base * float(np.power(factor, power)))
        min_dim *= factor
        power += 1
    return scales


def nms_boxes(boxes: np.ndarray, threshold: float, method: str) -> np.ndarray:
    """Loại bỏ các khung bao trùng lắp bằng Non-Maximum Suppression."""
    if boxes.size == 0:
        return np.empty((0,), dtype=np.int32)
    x1, y1, x2, y2, scores = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3], boxes[:, 4]
    areas = (x2 - x1 + 1.0) * (y2 - y1 + 1.0)
    order = np.argsort(scores)
    kept: list[int] = []
    while order.size > 0:
        idx = int(order[-1])
        kept.append(idx)
        rest = order[:-1]
        xx1 = np.maximum(x1[idx], x1[rest])
        yy1 = np.maximum(y1[idx], y1[rest])
        xx2 = np.minimum(x2[idx], x2[rest])
        yy2 = np.minimum(y2[idx], y2[rest])
        inter = np.maximum(0.0, xx2 - xx1 + 1.0) * np.maximum(0.0, yy2 - yy1 + 1.0)
        denom = np.minimum(areas[idx], areas[rest]) if method == "Min" else (areas[idx] + areas[rest] - inter)
        order = rest[np.where((inter / denom) <= threshold)]
    return np.asarray(kept, dtype=np.int32)


def calibrate_boxes(boxes: np.ndarray, reg: np.ndarray) -> np.ndarray:
    """Hiệu chỉnh tọa độ khung bao bằng hệ số hồi quy."""
    if reg.ndim > 2 and reg.shape[1] == 1:
        reg = np.reshape(reg, (reg.shape[2], reg.shape[3]))
    width = boxes[:, 2] - boxes[:, 0] + 1.0
    height = boxes[:, 3] - boxes[:, 1] + 1.0
    calibrated = boxes.copy()
    calibrated[:, 0] = boxes[:, 0] + reg[:, 0] * width
    calibrated[:, 1] = boxes[:, 1] + reg[:, 1] * height
    calibrated[:, 2] = boxes[:, 2] + reg[:, 2] * width
    calibrated[:, 3] = boxes[:, 3] + reg[:, 3] * height
    return calibrated


def square_boxes(boxes: np.ndarray) -> np.ndarray:
    """Quy đổi các khung bao về hình vuông cân đối quanh tâm."""
    squared = boxes.copy()
    widths = squared[:, 2] - squared[:, 0]
    heights = squared[:, 3] - squared[:, 1]
    side = np.maximum(widths, heights)
    squared[:, 0] = squared[:, 0] + widths * 0.5 - side * 0.5
    squared[:, 1] = squared[:, 1] + heights * 0.5 - side * 0.5
    squared[:, 2:4] = squared[:, 0:2] + np.transpose(np.tile(side, (2, 1)))
    return squared


def compute_pad_indices(boxes: np.ndarray, width: int, height: int) -> tuple[np.ndarray, ...]:
    """Tính tọa độ đệm biên khi cắt các khung nằm sát mép ảnh."""
    tmpw = (boxes[:, 2] - boxes[:, 0] + 1).astype(np.int32)
    tmph = (boxes[:, 3] - boxes[:, 1] + 1).astype(np.int32)
    numbox = boxes.shape[0]
    dx, dy = np.ones((numbox,), dtype=np.int32), np.ones((numbox,), dtype=np.int32)
    edx, edy = tmpw.copy(), tmph.copy()
    x, y = boxes[:, 0].astype(np.int32), boxes[:, 1].astype(np.int32)
    ex, ey = boxes[:, 2].astype(np.int32), boxes[:, 3].astype(np.int32)

    over_x = np.where(ex > width)
    edx.flat[over_x] = np.expand_dims(-ex[over_x] + width + tmpw[over_x], 1)
    ex[over_x] = width

    over_y = np.where(ey > height)
    edy.flat[over_y] = np.expand_dims(-ey[over_y] + height + tmph[over_y], 1)
    ey[over_y] = height

    under_x = np.where(x < 1)
    dx.flat[under_x] = np.expand_dims(2 - x[under_x], 1)
    x[under_x] = 1

    under_y = np.where(y < 1)
    dy.flat[under_y] = np.expand_dims(2 - y[under_y], 1)
    y[under_y] = 1
    return dy, edy, dx, edx, y, ey, x, ex, tmpw, tmph


def generate_pnet_boxes(
    imap: np.ndarray,
    reg: np.ndarray,
    scale: float,
    threshold: float,
) -> np.ndarray:
    """Chuyển bản đồ xác suất PNet thành danh sách khung ứng viên."""
    imap_t = np.transpose(imap)
    dx1, dy1 = np.transpose(reg[:, :, 0]), np.transpose(reg[:, :, 1])
    dx2, dy2 = np.transpose(reg[:, :, 2]), np.transpose(reg[:, :, 3])
    ys, xs = np.where(imap_t >= threshold)
    if ys.shape[0] == 1:
        dx1, dy1 = np.flipud(dx1), np.flipud(dy1)
        dx2, dy2 = np.flipud(dx2), np.flipud(dy2)
    scores = imap_t[(ys, xs)]
    reg_vals = np.transpose(np.vstack([dx1[(ys, xs)], dy1[(ys, xs)], dx2[(ys, xs)], dy2[(ys, xs)]]))
    if reg_vals.size == 0:
        reg_vals = np.empty((0, 4))
    coords = np.transpose(np.vstack([ys, xs]))
    q1 = np.fix((2.0 * coords + 1.0) / scale)
    q2 = np.fix((2.0 * coords + 12.0) / scale)
    return np.hstack([q1, q2, np.expand_dims(scores, 1), reg_vals])


def _extract_stage_patches(
    img_rgb: np.ndarray,
    boxes: np.ndarray,
    width: int,
    height: int,
    target_size: int,
) -> np.ndarray | None:
    """Cắt và chuẩn hóa các vùng ứng viên về cùng kích thước cho RNet hoặc ONet."""
    dy, edy, dx, edx, y, ey, x, ex, tmpw, tmph = compute_pad_indices(boxes, width, height)
    numbox = boxes.shape[0]
    batch = np.zeros((target_size, target_size, 3, numbox), dtype=np.float32)
    for k in range(numbox):
        patch = np.zeros((int(tmph[k]), int(tmpw[k]), 3), dtype=np.float32)
        src = img_rgb[y[k] - 1 : ey[k], x[k] - 1 : ex[k], :]
        patch[dy[k] - 1 : edy[k], dx[k] - 1 : edx[k], :] = src
        if patch.shape[0] == 0 or patch.shape[1] == 0:
            return None
        batch[:, :, :, k] = cv2.resize(
            patch, (target_size, target_size), interpolation=cv2.INTER_AREA
        )
    normalized = (batch - 127.5) * 0.0078125
    return np.transpose(normalized, (3, 1, 0, 2))


def _run_pnet_stage(
    img_rgb: np.ndarray,
    pnet_fn: Any,
    scales: list[float],
    threshold: float,
) -> np.ndarray:
    """Tầng 1: Quét PNet qua các tỷ lệ kim tự tháp ảnh."""
    height, width = img_rgb.shape[:2]
    total_boxes = np.empty((0, 9))
    for scale in scales:
        hs, ws = int(np.ceil(height * scale)), int(np.ceil(width * scale))
        resized = cv2.resize(img_rgb, (ws, hs), interpolation=cv2.INTER_AREA)
        norm = np.expand_dims((resized.astype(np.float32) - 127.5) * 0.0078125, 0)
        out0, out1 = pnet_fn(np.transpose(norm, (0, 2, 1, 3)))
        reg = np.transpose(out0, (0, 2, 1, 3))[0]
        imap = np.transpose(out1, (0, 2, 1, 3))[0, :, :, 1]
        boxes = generate_pnet_boxes(imap.copy(), reg.copy(), scale, threshold)
        pick = nms_boxes(boxes.copy(), 0.5, "Union")
        if boxes.size > 0 and pick.size > 0:
            total_boxes = np.append(total_boxes, boxes[pick, :], axis=0)
    if total_boxes.shape[0] == 0:
        return np.empty((0, 5))
    pick = nms_boxes(total_boxes.copy(), 0.7, "Union")
    total_boxes = total_boxes[pick, :]
    regw = total_boxes[:, 2] - total_boxes[:, 0]
    regh = total_boxes[:, 3] - total_boxes[:, 1]
    refined = np.transpose(
        np.vstack([
            total_boxes[:, 0] + total_boxes[:, 5] * regw,
            total_boxes[:, 1] + total_boxes[:, 6] * regh,
            total_boxes[:, 2] + total_boxes[:, 7] * regw,
            total_boxes[:, 3] + total_boxes[:, 8] * regh,
            total_boxes[:, 4],
        ])
    )
    refined = square_boxes(refined)
    refined[:, 0:4] = np.fix(refined[:, 0:4])
    return refined


def _run_rnet_stage(
    img_rgb: np.ndarray,
    boxes: np.ndarray,
    rnet_fn: Any,
    threshold: float,
    width: int,
    height: int,
) -> np.ndarray:
    """Tầng 2: Sàng lọc khung ứng viên bằng RNet 24x24."""
    batch = _extract_stage_patches(img_rgb, boxes.copy(), width, height, target_size=24)
    if batch is None:
        return np.empty((0, 5))
    out0, out1 = rnet_fn(batch)
    reg_t, prob_t = np.transpose(out0), np.transpose(out1)
    scores = prob_t[1, :]
    passed = np.where(scores > threshold)[0]
    if passed.size == 0:
        return np.empty((0, 5))
    filtered = np.hstack([boxes[passed, 0:4].copy(), np.expand_dims(scores[passed].copy(), 1)])
    pick = nms_boxes(filtered, 0.7, "Union")
    filtered = filtered[pick, :]
    filtered = calibrate_boxes(filtered.copy(), np.transpose(reg_t[:, passed][:, pick]))
    return square_boxes(filtered.copy())


def _run_onet_stage(
    img_rgb: np.ndarray,
    boxes: np.ndarray,
    onet_fn: Any,
    threshold: float,
    width: int,
    height: int,
) -> np.ndarray:
    """Tầng 3: Xác nhận và tinh chỉnh khung khuôn mặt cuối bằng ONet 48x48."""
    fixed = np.fix(boxes).astype(np.int32)
    batch = _extract_stage_patches(img_rgb, fixed.copy(), width, height, target_size=48)
    if batch is None:
        return np.empty((0, 5))
    out0, _landmarks, out2 = onet_fn(batch)
    reg_t, prob_t = np.transpose(out0), np.transpose(out2)
    scores = prob_t[1, :]
    passed = np.where(scores > threshold)[0]
    if passed.size == 0:
        return np.empty((0, 5))
    filtered = np.hstack([fixed[passed, 0:4].copy(), np.expand_dims(scores[passed].copy(), 1)])
    calibrated = calibrate_boxes(filtered.copy(), np.transpose(reg_t[:, passed]))
    pick = nms_boxes(calibrated.copy(), 0.7, "Min")
    return calibrated[pick, :]


def detect_faces(
    img_rgb: np.ndarray,
    pnet_fn: Any,
    rnet_fn: Any,
    onet_fn: Any,
    minsize: float = 20.0,
    threshold: tuple[float, float, float] = (0.6, 0.7, 0.7),
    factor: float = 0.709,
) -> np.ndarray:
    """Phát hiện tọa độ các khuôn mặt [x1, y1, x2, y2, score] trên ảnh RGB."""
    height, width = img_rgb.shape[:2]
    scales = _build_scales(height, width, minsize=minsize, factor=factor)
    boxes = _run_pnet_stage(img_rgb, pnet_fn, scales, threshold[0])
    if boxes.shape[0] == 0:
        return np.empty((0, 5))
    boxes = _run_rnet_stage(img_rgb, boxes, rnet_fn, threshold[1], width, height)
    if boxes.shape[0] == 0:
        return np.empty((0, 5))
    return _run_onet_stage(img_rgb, boxes, onet_fn, threshold[2], width, height)
