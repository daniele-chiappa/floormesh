"""Fit a drawing onto site coordinates from anchor points.

A similarity transform (uniform scale, rotation, translation, no reflection)
is fitted by least squares (Umeyama's method) between anchor positions in the
drawing and their known site coordinates. SVG drawings are y-down: the importer
flips them before fitting, so the fitted transform never needs a reflection.
"""

from dataclasses import dataclass

import numpy as np

from floormesh.mapping.shapes import Affine2D


class CalibrationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Calibrated:
    transform: Affine2D
    residual: float
    """Largest distance, in meters, between a transformed anchor and its site position."""


def fit_similarity(
    source: list[tuple[float, float]], target: list[tuple[float, float]]
) -> Calibrated:
    if len(source) != len(target):
        raise CalibrationError("every anchor needs both drawing and site coordinates")
    if len(source) < 2:
        raise CalibrationError(f"calibration needs at least 2 anchors, got {len(source)}")
    src = np.asarray(source, dtype=np.float64)
    dst = np.asarray(target, dtype=np.float64)
    src_mean, dst_mean = src.mean(axis=0), dst.mean(axis=0)
    src_c, dst_c = src - src_mean, dst - dst_mean
    variance = float((src_c**2).sum() / len(src))
    if variance <= 1e-12:
        raise CalibrationError("anchors must not all be at the same point")

    covariance = dst_c.T @ src_c / len(src)
    u, singular, vt = np.linalg.svd(covariance)
    sign = np.eye(2)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        sign[1, 1] = -1.0  # never reflect
    rotation = u @ sign @ vt
    scale = float(np.trace(np.diag(singular) @ sign)) / variance
    translation = dst_mean - scale * rotation @ src_mean

    matrix = np.eye(3)
    matrix[:2, :2] = scale * rotation
    matrix[:2, 2] = translation
    transform = Affine2D(matrix)
    residual = max(
        float(np.hypot(*(np.array(transform.point(*s)) - d))) for s, d in zip(src, dst, strict=True)
    )
    return Calibrated(transform=transform, residual=residual)
