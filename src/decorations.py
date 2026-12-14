"""Desktop festive decorations: alpha-masked sprites, taskbar fairy lights, tree & snowman visuals."""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QCoreApplication, QPointF, QRectF, Qt, QUrl
from PyQt6.QtGui import (
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)

from src.snow_physics import draw_icicle_shape
from src.ui_motion import clamp

TREE_POSITION_MODES = ("bottom_right", "bottom_left", "draggable")
TREE_LIGHT_MODES = ("warm_gold", "festive_multi")


def _extract_alpha_bytes(argb_image: QImage) -> bytes:
    """Extract a tight width*height alpha byte buffer, stripping 32-bit scanline padding."""
    alpha_img = argb_image.convertToFormat(QImage.Format.Format_Alpha8)
    w = alpha_img.width()
    h = alpha_img.height()
    bpl = alpha_img.bytesPerLine()
    ptr = alpha_img.constBits()
    ptr.setsize(h * bpl)
    raw = bytes(ptr)
    if bpl == w:
        return raw
    return b"".join(raw[row * bpl : row * bpl + w] for row in range(h))


def _build_fallback_tree_image(w: int = 272, h: int = 360) -> QImage:
    """Procedural storybook pine tree fallback when assets/tree.png is missing."""
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)

    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    cx = w * 0.5

    # Trunk
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(92, 60, 38, 255))
    painter.drawRoundedRect(QRectF(cx - 14.0, h - 38.0, 28.0, 38.0), 4.0, 4.0)

    # Layered pine tiers (bottom to top)
    tiers = [
        (h - 30.0, 126.0, 118.0, QColor(34, 78, 52), QColor(24, 58, 38)),
        (h - 102.0, 102.0, 106.0, QColor(40, 88, 58), QColor(26, 64, 42)),
        (h - 172.0, 78.0, 94.0, QColor(46, 98, 66), QColor(30, 72, 46)),
        (h - 236.0, 54.0, 82.0, QColor(54, 108, 72), QColor(36, 78, 50)),
    ]
    for base_y, half_w, tier_h, col_top, col_bot in tiers:
        path = QPainterPath()
        path.moveTo(QPointF(cx, base_y - tier_h))
        path.quadTo(QPointF(cx + half_w * 0.52, base_y - tier_h * 0.35), QPointF(cx + half_w, base_y))
        path.quadTo(QPointF(cx, base_y + 10.0), QPointF(cx - half_w, base_y))
        path.quadTo(QPointF(cx - half_w * 0.52, base_y - tier_h * 0.35), QPointF(cx, base_y - tier_h))
        grad = QLinearGradient(QPointF(cx, base_y - tier_h), QPointF(cx, base_y + 8.0))
        grad.setColorAt(0.0, col_top)
        grad.setColorAt(1.0, col_bot)
        painter.setBrush(grad)
        painter.drawPath(path)

    # Ornaments & warm fairy dots
    rng = random.Random(7)
    for frac_y in (0.28, 0.42, 0.56, 0.70, 0.82):
        y = h * frac_y
        span = w * 0.36 * frac_y
        for j in range(5):
            ox = cx + rng.uniform(-span, span)
            oy = y + rng.uniform(-10.0, 10.0)
            if j % 2 == 0:
                painter.setBrush(QColor(255, 212, 110, 235))
                painter.drawEllipse(QPointF(ox, oy), 4.0, 4.0)
            else:
                painter.setBrush(QColor(196, 52, 58, 245))
                painter.drawEllipse(QPointF(ox, oy), 5.0, 5.0)

    # Golden star topper
    star = QPainterPath()
    sy = 26.0
    for k in range(10):
        ang = math.radians(-90.0 + k * 36.0)
        rad = 22.0 if k % 2 == 0 else 9.0
        px = cx + math.cos(ang) * rad
        py = sy + math.sin(ang) * rad
        if k == 0:
            star.moveTo(QPointF(px, py))
        else:
            star.lineTo(QPointF(px, py))
    star.closeSubpath()
    painter.setBrush(QColor(246, 198, 76, 255))
    painter.drawPath(star)
    painter.end()
    return img


def _build_fallback_snowman_image(w: int = 97, h: int = 110) -> QImage:
    """Procedural storybook snowman fallback when assets/snowman.png is missing."""
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)

    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    cx = w * 0.5

    # Twig arms
    twig_pen = QPen(QColor(110, 74, 44, 255), 2.5)
    twig_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(twig_pen)
    painter.drawLine(QPointF(cx - 22.0, 62.0), QPointF(cx - 42.0, 44.0))
    painter.drawLine(QPointF(cx + 22.0, 62.0), QPointF(cx + 42.0, 44.0))

    # Body & head snow spheres
    for cy, rx, ry in ((80.0, 29.0, 27.0), (44.0, 20.0, 19.0)):
        grad = QRadialGradient(QPointF(cx - rx * 0.25, cy - ry * 0.25), max(rx, ry) * 1.15)
        grad.setColorAt(0.0, QColor(255, 255, 255, 255))
        grad.setColorAt(0.75, QColor(238, 246, 254, 255))
        grad.setColorAt(1.0, QColor(204, 222, 240, 255))
        painter.setPen(QPen(QColor(170, 192, 214, 180), 1.0))
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(cx, cy), rx, ry)

    # Red scarf
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(198, 52, 48, 255))
    painter.drawRoundedRect(QRectF(cx - 19.0, 56.0, 38.0, 10.0), 4.0, 4.0)
    painter.drawRoundedRect(QRectF(cx + 3.0, 62.0, 10.0, 22.0), 3.0, 3.0)

    # Top hat + red ribbon
    painter.setBrush(QColor(34, 36, 42, 255))
    painter.drawRoundedRect(QRectF(cx - 21.0, 24.0, 42.0, 5.5), 2.5, 2.5)
    painter.drawRoundedRect(QRectF(cx - 14.0, 6.0, 28.0, 20.0), 3.0, 3.0)
    painter.setBrush(QColor(198, 52, 48, 255))
    painter.drawRect(QRectF(cx - 14.0, 20.0, 28.0, 4.0))

    # Eyes, buttons, carrot nose
    painter.setBrush(QColor(32, 34, 40, 255))
    painter.drawEllipse(QPointF(cx - 6.5, 40.0), 2.2, 2.2)
    painter.drawEllipse(QPointF(cx + 6.5, 40.0), 2.2, 2.2)
    for by in (72.0, 81.0, 90.0):
        painter.drawEllipse(QPointF(cx, by), 2.3, 2.3)

    nose = QPainterPath()
    nose.moveTo(QPointF(cx, 44.0))
    nose.lineTo(QPointF(cx + 12.0, 46.5))
    nose.lineTo(QPointF(cx, 49.0))
    nose.closeSubpath()
    painter.setBrush(QColor(232, 118, 36, 255))
    painter.drawPath(nose)
    painter.end()
    return img


def _feather_bottom_alpha(img: QImage, feather_px: int) -> QImage:
    """Attenuate alpha smoothly across the bottom `feather_px` rows to eliminate flat bottom cuts."""
    rgba = img.convertToFormat(QImage.Format.Format_RGBA8888)
    w = rgba.width()
    h = rgba.height()
    if feather_px <= 0 or h <= feather_px:
        return rgba
    bpl = rgba.bytesPerLine()
    ptr = rgba.bits()
    ptr.setsize(h * bpl)
    buf = bytearray(ptr)
    for offset in range(feather_px):
        row = h - feather_px + offset
        factor = max(0.06, 1.0 - (offset + 0.7) / (feather_px + 0.3))
        row_start = row * bpl
        for x in range(w):
            a_idx = row_start + x * 4 + 3
            buf[a_idx] = int(round(buf[a_idx] * factor))
    return QImage(bytes(buf), w, h, bpl, QImage.Format.Format_RGBA8888).copy()


class AlphaSprite:
    """PNG sprite with pre-parsed 1-byte-per-pixel alpha mask for O(1) hit-testing."""

    def __init__(
        self,
        pixmap: QPixmap,
        width: int,
        height: int,
        alpha_bytes: bytes,
        used_fallback: bool,
    ) -> None:
        self.pixmap = pixmap
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self.alpha_bytes = alpha_bytes
        self.used_fallback = used_fallback

    @classmethod
    def from_png_or_fallback(
        cls,
        path: Path,
        fallback_builder: Callable[[int, int], QImage],
        fallback_size: tuple[int, int],
        feather_bottom_px: int = 0,
    ) -> AlphaSprite:
        used_fallback = False
        img = QImage(str(path)) if path.exists() else QImage()
        if img.isNull() or img.width() <= 0 or img.height() <= 0:
            used_fallback = True
            img = fallback_builder(fallback_size[0], fallback_size[1])

        if feather_bottom_px > 0:
            img = _feather_bottom_alpha(img, feather_bottom_px)

        argb = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        alpha_bytes = _extract_alpha_bytes(argb)
        pixmap = QPixmap.fromImage(argb)
        return cls(
            pixmap=pixmap,
            width=argb.width(),
            height=argb.height(),
            alpha_bytes=alpha_bytes,
            used_fallback=used_fallback,
        )

    def is_opaque(
        self,
        local_x: float,
        local_y: float,
        draw_w: float,
        draw_h: float,
        threshold: int = 20,
    ) -> bool:
        """Return True iff the pixel at `(local_x, local_y)` has alpha > threshold."""
        if local_x < 0.0 or local_y < 0.0 or local_x >= draw_w or local_y >= draw_h:
            return False
        ix = min(self.width - 1, max(0, int((local_x / max(1.0, draw_w)) * self.width)))
        iy = min(self.height - 1, max(0, int((local_y / max(1.0, draw_h)) * self.height)))
        return self.alpha_bytes[iy * self.width + ix] > threshold

    def sample_opaque_points(
        self,
        y_min_frac: float = 0.06,
        y_max_frac: float = 0.88,
        threshold: int = 35,
        stride: int = 2,
    ) -> list[tuple[float, float]]:
        """Collect normalized `(u, v)` coordinates of opaque pixels inside vertical range."""
        pts: list[tuple[float, float]] = []
        y0 = max(0, int(self.height * y_min_frac))
        y1 = min(self.height, int(self.height * y_max_frac))
        for iy in range(y0, y1, max(1, stride)):
            row_off = iy * self.width
            for ix in range(0, self.width, max(1, stride)):
                if self.alpha_bytes[row_off + ix] > threshold:
                    pts.append((ix / self.width, iy / self.height))
        return pts

    def sample_top_edge_points(self, count: int = 26, min_dist: float = 14.0) -> list[tuple[float, float]]:
        """Sample upward-facing canopy silhouette points for delicate micro-snow garnish."""
        candidates: list[tuple[float, float]] = []
        y0 = max(4, int(self.height * 0.10))
        y1 = min(self.height - 2, int(self.height * 0.86))
        for iy in range(y0, y1, 2):
            row_off = iy * self.width
            above_off = max(0, iy - 4) * self.width
            for ix in range(2, self.width - 2, 2):
                if self.alpha_bytes[row_off + ix] > 130 and self.alpha_bytes[above_off + ix] < 35:
                    candidates.append((ix / self.width, iy / self.height))

        random.Random(42).shuffle(candidates)
        chosen: list[tuple[float, float]] = []
        min_d2 = min_dist * min_dist
        for u, v in candidates:
            px = u * self.width
            py = v * self.height
            if all(((px - cu * self.width) ** 2 + (py - cv * self.height) ** 2) >= min_d2 for cu, cv in chosen):
                chosen.append((u, v))
                if len(chosen) >= count:
                    break
        return chosen


class SoundPlayer:
    """Non-blocking optional sound effect player for files in assets/sfx/."""

    def __init__(self, sfx_dir: Path, parent=None, enabled: bool = True) -> None:
        self.sfx_dir = sfx_dir
        self._parent = parent
        self.enabled: bool = bool(enabled)
        self._player = None
        self._audio = None
        self._unavailable = False

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def _ensure_player(self) -> bool:
        if self._unavailable:
            return False
        if self._player is not None:
            return True
        if QCoreApplication.instance() is None:
            return False
        try:
            from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer

            self._audio = QAudioOutput(self._parent)
            self._player = QMediaPlayer(self._parent)
            self._player.setAudioOutput(self._audio)
            return True
        except Exception:
            self._unavailable = True
            return False

    def play(self, filename: str, volume: float = 0.45) -> bool:
        """Play `assets/sfx/<filename>` if enabled and present; cleanly no-op otherwise."""
        if not self.enabled:
            return False
        path = self.sfx_dir / filename
        if not path.is_file():
            return False
        if not self._ensure_player():
            return False
        try:
            assert self._audio is not None and self._player is not None
            self._audio.setVolume(max(0.0, min(1.0, float(volume))))
            self._player.setSource(QUrl.fromLocalFile(str(path.resolve())))
            self._player.setPosition(0)
            self._player.play()
            return True
        except Exception:
            return False


class FairyLightString:
    """Warm alternating 4-color draped fairy lights along the taskbar snow ledge."""

    BULB_COLORS = (
        QColor(255, 92, 96),   # Ruby Red
        QColor(255, 192, 68),  # Warm Amber
        QColor(78, 214, 140),  # Emerald Green
        QColor(108, 204, 255), # Ice Blue
    )
    SPAN_WIDTH = 72.0
    BULB_SPACING = 36.0
    SAG_DEPTH = 6.5

    def __init__(self) -> None:
        self._time = 0.0
        self._dpr = -1.0
        self._sprites: list[tuple[QPixmap, float]] = []
        self._wire_cache_key: tuple[float, float] | None = None
        self._wire_pixmap: QPixmap | None = None

    def update(self, dt: float) -> None:
        self._time += max(0.0, float(dt))

    def _ensure_sprites(self, dpr: float) -> None:
        safe_dpr = max(1.0, float(dpr))
        if abs(self._dpr - safe_dpr) <= 1e-3 and self._sprites:
            return
        self._dpr = safe_dpr
        self._sprites = [self._render_bulb_sprite(col, safe_dpr) for col in self.BULB_COLORS]

    @staticmethod
    def _render_bulb_sprite(color: QColor, dpr: float) -> tuple[QPixmap, float]:
        logical_box = 28.0
        px_dim = max(16, math.ceil(logical_box * dpr))
        actual_box = px_dim / dpr
        cx = actual_box * 0.5
        cy = actual_box * 0.5 + 1.5

        img = QImage(px_dim, px_dim, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)

        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(dpr, dpr)

        glow = QRadialGradient(QPointF(cx, cy), 11.5)
        glow.setColorAt(0.0, QColor(255, 252, 238, 225))
        glow.setColorAt(0.24, QColor(color.red(), color.green(), color.blue(), 190))
        glow.setColorAt(0.55, QColor(color.red(), color.green(), color.blue(), 75))
        glow.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(cx, cy), 11.5, 11.5)

        # Tiny socket cap at top of bulb
        painter.setBrush(QColor(46, 52, 58, 220))
        painter.drawRoundedRect(QRectF(cx - 1.6, cy - 5.2, 3.2, 2.4), 0.8, 0.8)

        # Crisp bulb glass + bright filament core
        painter.setBrush(QColor(color.red(), color.green(), color.blue(), 245))
        painter.drawEllipse(QPointF(cx, cy), 2.7, 3.2)
        painter.setBrush(QColor(255, 254, 246, 235))
        painter.drawEllipse(QPointF(cx - 0.3, cy - 0.5), 1.2, 1.4)
        painter.end()

        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        return (pm, actual_box * 0.5)

    def _ensure_wire_pixmap(self, screen_width: float, dpr: float) -> None:
        safe_dpr = max(1.0, float(dpr))
        key = (round(screen_width, 1), round(safe_dpr, 2))
        if self._wire_cache_key == key and self._wire_pixmap is not None:
            return
        self._wire_cache_key = key

        span_count = max(1, math.ceil(screen_width / self.SPAN_WIDTH))
        wire_h_log = self.SAG_DEPTH + 6.0
        px_w = max(16, math.ceil(screen_width * safe_dpr))
        px_h = max(12, math.ceil(wire_h_log * safe_dpr))
        img = QImage(px_w, px_h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)

        wp = QPainter(img)
        wp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        wp.scale(safe_dpr, safe_dpr)

        wire = QPainterPath()
        wire.moveTo(QPointF(0.0, 2.0))
        for i in range(span_count):
            x0 = i * self.SPAN_WIDTH
            x1 = (i + 1) * self.SPAN_WIDTH
            xm = 0.5 * (x0 + x1)
            wire.quadTo(QPointF(xm, 2.0 + self.SAG_DEPTH * 2.0), QPointF(x1, 2.0))

        wire_pen = QPen(QColor(38, 46, 54, 175), 1.25)
        wire_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        wp.setPen(wire_pen)
        wp.setBrush(Qt.BrushStyle.NoBrush)
        wp.drawPath(wire)
        wp.end()

        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(safe_dpr)
        self._wire_pixmap = pm

    def paint(
        self,
        painter: QPainter,
        screen_width: float,
        taskbar_y: float,
        dpr: float = 1.0,
        glow_mult: float = 1.0,
    ) -> None:
        if screen_width <= 20.0:
            return
        self._ensure_sprites(dpr)
        self._ensure_wire_pixmap(screen_width, dpr)

        base_y = taskbar_y + 1.0
        span_count = max(1, math.ceil(screen_width / self.SPAN_WIDTH))
        g_mult = clamp(glow_mult, 0.25, 1.25)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if self._wire_pixmap is not None:
            painter.drawPixmap(QPointF(0.0, base_y - 2.0), self._wire_pixmap)

        bulb_idx = 0
        for i in range(span_count):
            x0 = i * self.SPAN_WIDTH
            for t in (0.25, 0.75):
                bx = x0 + t * self.SPAN_WIDTH
                if bx > screen_width - 6.0:
                    continue
                by = base_y + 4.0 * self.SAG_DEPTH * t * (1.0 - t)
                pm, half = self._sprites[bulb_idx % len(self._sprites)]
                breath = 0.68 + 0.32 * (0.5 + 0.5 * math.sin(self._time * 2.1 + bulb_idx * 0.85))
                painter.setOpacity(clamp(breath * g_mult, 0.22, 1.0))
                painter.drawPixmap(QPointF(bx - half, by - half + 2.0), pm)
                bulb_idx += 1

        painter.setOpacity(1.0)
        painter.restore()


class TaskbarIcicleDecoration:
    """Staggered translucent mini-icicles hanging softly below the taskbar snow edge."""

    def __init__(self) -> None:
        self._cache_key: tuple[float, float, float | None] | None = None
        self._pixmap: QPixmap | None = None

    @staticmethod
    def _pick_positions(
        screen_width: float,
        avoid_ranges: tuple[tuple[float, float], ...] = (),
    ) -> list[tuple[float, float, float, float]]:
        """Choose 4-6 well-spaced wire-peak anchors (between fairy bulbs) returning `(x, len, width, phase)`."""
        span = FairyLightString.SPAN_WIDTH  # 72.0px; bulbs sit at +18px and +54px
        max_x = max(120.0, screen_width - 135.0)
        candidates = [k * span for k in range(1, int(max_x // span) + 1)]
        filtered: list[float] = []
        for x in candidates:
            if any(lo <= x <= hi for lo, hi in avoid_ranges):
                continue
            filtered.append(x)
        if not filtered:
            return []

        target_n = 5 if len(filtered) >= 10 else max(4, min(6, len(filtered)))
        target_n = min(target_n, len(filtered))
        specs: list[tuple[float, float, float, float]] = []
        rng = random.Random(2025)
        for i in range(target_n):
            idx = min(len(filtered) - 1, round((i + 0.5) * len(filtered) / target_n))
            px = filtered[idx]
            if any(abs(px - existing[0]) < span * 1.4 for existing in specs):
                continue
            length = rng.uniform(11.5, 18.5)
            width = rng.uniform(3.2, 4.5)
            phase = rng.uniform(0.0, math.tau)
            specs.append((px, length, width, phase))
        return specs

    def _ensure_pixmap(self, screen_width: float, dpr: float, tree_center_x: float | None) -> None:
        safe_dpr = max(1.0, float(dpr))
        rounded_tree = round(tree_center_x, 0) if tree_center_x is not None else None
        key = (round(screen_width, 1), round(safe_dpr, 2), rounded_tree)
        if self._cache_key == key and self._pixmap is not None:
            return
        self._cache_key = key

        avoid = ((tree_center_x - 52.0, tree_center_x + 52.0),) if tree_center_x is not None else ()
        specs = self._pick_positions(screen_width, avoid_ranges=avoid)
        if not specs:
            self._pixmap = None
            return

        h_log = 24.0
        px_w = max(16, math.ceil(screen_width * safe_dpr))
        px_h = max(16, math.ceil(h_log * safe_dpr))
        img = QImage(px_w, px_h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)

        ip = QPainter(img)
        ip.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        ip.scale(safe_dpr, safe_dpr)
        for px, length, width, _phase in specs:
            draw_icicle_shape(ip, px, 0.5, length, width, alpha_scale=0.86, shimmer=0.45)
        ip.end()

        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(safe_dpr)
        self._pixmap = pm

    def paint(
        self,
        painter: QPainter,
        screen_width: float,
        taskbar_y: float,
        dpr: float = 1.0,
        tree_center_x: float | None = None,
    ) -> None:
        if screen_width <= 80.0:
            return
        self._ensure_pixmap(screen_width, dpr, tree_center_x)
        if self._pixmap is not None:
            painter.drawPixmap(QPointF(0.0, taskbar_y + 0.5), self._pixmap)


@dataclass(slots=True)
class CanopySnowDot:
    u: float
    v: float
    radius: float
    alpha: int


@dataclass(slots=True)
class TreeLightPoint:
    u: float
    v: float
    radius: float
    is_star: bool
    phase: float
    freq: float
    color_idx: int
    warm_variant: str = "gold"  # "gold" | "amber_white" | "warm_red"


class ChristmasTreeDecoration:
    """Interactive cartoon Christmas tree with 5-layer snow grounding and additive dynamic lights."""

    RIGHT_MARGIN = 155.0
    LEFT_MARGIN = 36.0
    SWAY_DURATION = 0.85
    SINK_PX = 2.2
    PIVOT_OFFSET = -2.0

    def __init__(
        self,
        asset_path: Path,
        target_height: int = 200,
        light_mode: str = "warm_gold",
        lights_json_path: Path | None = None,
        seed: int | None = None,
    ) -> None:
        self.sprite = AlphaSprite.from_png_or_fallback(
            asset_path,
            _build_fallback_tree_image,
            (281, 380),
            feather_bottom_px=4,
        )
        self._rng = random.Random(seed)
        self.target_height = max(120, int(target_height))
        self.draw_h = float(self.target_height)
        self.draw_w = self.draw_h * (self.sprite.width / self.sprite.height)

        self.light_mode = light_mode if light_mode in TREE_LIGHT_MODES else "warm_gold"
        self._light_time = 0.0

        self.position_mode: str = "bottom_right"
        self.center_x: float = 1200.0
        self.bottom_y: float = 1020.0
        self._screen_width: float = 1707.0
        self._taskbar_y: float = 1018.0
        self._custom_center_x: float | None = None
        self.current_opacity: float = 1.0
        self.ghost_active: bool = False

        self._sway_active = False
        self._sway_elapsed = 0.0
        self._sway_dir = 1.0

        self._canopy_points = self.sprite.sample_opaque_points(0.08, 0.86, threshold=35, stride=2)
        if not self._canopy_points:
            self._canopy_points = [(0.5, 0.5)]

        edge_pts = self.sprite.sample_top_edge_points(count=12, min_dist=18.0)
        self._micro_snow = [
            CanopySnowDot(
                u=u,
                v=v,
                radius=self._rng.uniform(1.0, 1.8),
                alpha=self._rng.randint(95, 145),
            )
            for u, v in edge_pts
        ]

        resolved_lights = lights_json_path or (asset_path.parent / "tree_lights.json")
        self._light_points = self._load_or_build_lights(resolved_lights)
        self._glow_dpr: float = -1.0
        self._glow_sprites: dict[str, QPixmap] = {}
        self._base_cache_key: tuple[float, float, float] | None = None
        self._ao_pixmap: QPixmap | None = None
        self._mound_pixmap: QPixmap | None = None

    def _load_or_build_lights(self, lights_json_path: Path) -> list[TreeLightPoint]:
        star_dict: dict[str, float] | None = None
        bulb_dicts: list[dict[str, float]] = []

        if lights_json_path.is_file():
            try:
                raw = json.loads(lights_json_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    st = raw.get("star")
                    if isinstance(st, dict) and "u" in st and "v" in st:
                        star_dict = st
                    bs = raw.get("bulbs")
                    if isinstance(bs, list):
                        bulb_dicts = [b for b in bs if isinstance(b, dict) and "u" in b and "v" in b]
            except Exception:
                pass

        if star_dict is None:
            star_dict = {"u": 0.5, "v": 0.075, "radius": 0.065}
        if len(bulb_dicts) < 8:
            bulb_dicts = self._build_fallback_arc_bulbs()

        points: list[TreeLightPoint] = [
            TreeLightPoint(
                u=float(star_dict["u"]),
                v=float(star_dict["v"]),
                radius=float(star_dict.get("radius", 0.065)),
                is_star=True,
                phase=0.0,
                freq=1.8,
                color_idx=1,
            )
        ]
        n_bulbs = len(bulb_dicts)
        red_count = 3 if n_bulbs >= 14 else (2 if n_bulbs >= 6 else 0)
        red_indices: set[int] = set()
        if red_count > 0:
            order_by_v = sorted(range(n_bulbs), key=lambda i: float(bulb_dicts[i]["v"]))
            fracs = (0.26, 0.56, 0.82)[:red_count]
            for f in fracs:
                pos = min(n_bulbs - 1, max(0, round(f * (n_bulbs - 1))))
                while pos in red_indices and pos + 1 < n_bulbs:
                    pos += 1
                red_indices.add(order_by_v[pos])

        non_red_seq = 0
        for idx, b in enumerate(bulb_dicts):
            if idx in red_indices:
                variant = "warm_red"
            else:
                variant = "gold" if (non_red_seq % 5) in (0, 2, 3) else "amber_white"
                non_red_seq += 1
            points.append(
                TreeLightPoint(
                    u=float(b["u"]),
                    v=float(b["v"]),
                    radius=float(b.get("radius", 0.036)),
                    is_star=False,
                    phase=(idx * 1.37) % math.tau,
                    freq=1.7 + (idx % 5) * 0.18,
                    color_idx=idx % len(FairyLightString.BULB_COLORS),
                    warm_variant=variant,
                )
            )
        return points

    def _build_fallback_arc_bulbs(self) -> list[dict[str, float]]:
        bulbs: list[dict[str, float]] = []
        w, h = self.sprite.width, self.sprite.height
        for row_idx, v_base in enumerate((0.26, 0.42, 0.58, 0.74)):
            y_px = min(h - 1, max(0, int(round(v_base * h))))
            row_off = y_px * w
            xs = [ix for ix in range(w) if self.sprite.alpha_bytes[row_off + ix] > 120]
            if len(xs) < 8:
                continue
            x_l, x_r = float(xs[0]), float(xs[-1])
            span = x_r - x_l
            x_start = x_l + span * 0.14
            x_end = x_r - span * 0.14
            if x_end <= x_start:
                continue
            for j in range(4):
                t = (j + 0.5) / 4.0
                u = (x_start + t * (x_end - x_start)) / w
                v = min(0.86, v_base + 0.03 * math.sin(math.pi * t) + (0.01 if (row_idx + j) % 2 == 0 else -0.008))
                bulbs.append({"u": u, "v": v, "radius": 0.036})
        return bulbs

    def set_target_height(self, height: int) -> None:
        self.target_height = max(120, int(height))
        self.draw_h = float(self.target_height)
        self.draw_w = self.draw_h * (self.sprite.width / self.sprite.height)
        self.update_layout(self._screen_width, self._taskbar_y)

    def set_light_mode(self, mode: str) -> None:
        if mode not in TREE_LIGHT_MODES:
            raise ValueError(f"Unsupported tree light mode: {mode!r}")
        self.light_mode = mode

    def set_position_mode(self, mode: str) -> None:
        if mode not in TREE_POSITION_MODES:
            raise ValueError(f"Unsupported tree position mode: {mode!r}")
        if mode == "draggable" and self._custom_center_x is None:
            self._custom_center_x = self.center_x
        self.position_mode = mode

    def set_custom_x(self, cx: float, screen_width: float) -> None:
        half_w = self.draw_w * 0.5
        self._custom_center_x = max(half_w + 8.0, min(screen_width - half_w - 8.0, float(cx)))
        self.center_x = self._custom_center_x

    def update_layout(self, screen_width: float, taskbar_y: float) -> None:
        self._screen_width = max(100.0, float(screen_width))
        self._taskbar_y = float(taskbar_y)
        half_w = self.draw_w * 0.5
        self.bottom_y = self._taskbar_y + self.PIVOT_OFFSET
        if self.position_mode == "bottom_left":
            self.center_x = min(self._screen_width - half_w - 8.0, self.LEFT_MARGIN + half_w)
        elif self.position_mode == "draggable" and self._custom_center_x is not None:
            self.center_x = max(half_w + 8.0, min(self._screen_width - half_w - 8.0, self._custom_center_x))
        else:
            self.center_x = max(half_w + 8.0, self._screen_width - self.RIGHT_MARGIN - half_w)

    def update(self, dt: float, ghost_active: bool = False) -> None:
        safe_dt = max(0.0, float(dt))
        self._light_time += safe_dt
        self.ghost_active = bool(ghost_active)
        target_op = 0.30 if self.ghost_active else 1.0
        self.current_opacity += (target_op - self.current_opacity) * min(1.0, 14.0 * safe_dt)
        if abs(target_op - self.current_opacity) < 0.005:
            self.current_opacity = target_op
        if self._sway_active:
            self._sway_elapsed += safe_dt
            if self._sway_elapsed >= self.SWAY_DURATION:
                self._sway_active = False
                self._sway_elapsed = 0.0

    def sway_angle(self) -> float:
        if not self._sway_active:
            return 0.0
        t = self._sway_elapsed
        return self._sway_dir * 7.5 * math.exp(-4.6 * t) * math.sin(math.tau * 3.2 * t)

    def is_swaying(self) -> bool:
        return self._sway_active

    def _top_local_y(self) -> float:
        sink_below_pivot = self.SINK_PX - self.PIVOT_OFFSET
        return -(self.draw_h - sink_below_pivot)

    def trigger_shake(self) -> list[tuple[float, float]]:
        """Trigger damped sway animation and return 40-60 sampled canopy snow points."""
        self._sway_dir = -self._sway_dir
        self._sway_elapsed = 0.0
        self._sway_active = True

        count = self._rng.randint(44, 58)
        ang_rad = math.radians(self.sway_angle())
        ca = math.cos(ang_rad)
        sa = math.sin(ang_rad)
        top_y = self._top_local_y()

        sampled: list[tuple[float, float]] = []
        for _ in range(count):
            u, v = self._rng.choice(self._canopy_points)
            lx = u * self.draw_w - self.draw_w * 0.5
            ly = top_y + v * self.draw_h
            wx = self.center_x + (lx * ca - ly * sa)
            wy = self.bottom_y + (lx * sa + ly * ca)
            sampled.append((wx, wy))
        return sampled

    def bounding_rect(self) -> tuple[float, float, float, float]:
        left = self.center_x - self.draw_w * 0.5
        top = self.bottom_y + self._top_local_y()
        return (left, top, left + self.draw_w, top + self.draw_h)

    def expanded_bounding_rect(self, pad: float = 26.0) -> tuple[float, float, float, float]:
        l, t, r, b = self.bounding_rect()
        return (l - pad, t - pad, r + pad, b + pad)

    def hit_test(self, lx: float, ly: float, threshold: int = 20) -> bool:
        """Pixel-exact hit test against alpha > threshold under current sway rotation."""
        dx = lx - self.center_x
        dy = ly - self.bottom_y
        if abs(dx) > self.draw_w * 0.72 or dy < -self.draw_h * 1.08 or dy > 10.0:
            return False

        ang = self.sway_angle()
        if abs(ang) > 1e-4:
            rad = math.radians(-ang)
            ca = math.cos(rad)
            sa = math.sin(rad)
            rx = dx * ca - dy * sa
            ry = dx * sa + dy * ca
        else:
            rx, ry = dx, dy

        u = rx + self.draw_w * 0.5
        v = ry - self._top_local_y()
        return self.sprite.is_opaque(u, v, self.draw_w, self.draw_h, threshold=threshold)

    def get_probe_points(self) -> tuple[tuple[float, float], tuple[float, float]]:
        """Return `(opaque_point, transparent_corner_point)` inside bounding box for tests."""
        left, top, _, _ = self.bounding_rect()
        transparent_corner = (left + 8.0, top + 8.0)

        u, v = self._canopy_points[len(self._canopy_points) // 2]
        opaque_pt = (left + u * self.draw_w, top + v * self.draw_h)
        if not self.hit_test(*opaque_pt):
            opaque_pt = (self.center_x, top + self.draw_h * 0.52)
        return (opaque_pt, transparent_corner)

    def _ensure_glow_sprites(self, dpr: float) -> None:
        safe_dpr = max(1.0, float(dpr))
        if abs(self._glow_dpr - safe_dpr) <= 1e-3 and self._glow_sprites:
            return
        self._glow_dpr = safe_dpr
        self._glow_sprites = {
            "star": self._build_glow_pixmap(QColor(255, 222, 112), safe_dpr),
            "warm_gold": self._build_glow_pixmap(QColor(255, 190, 74), safe_dpr),
            "amber_white": self._build_glow_pixmap(QColor(255, 236, 186), safe_dpr),
            "warm_red": self._build_glow_pixmap(QColor(220, 108, 102), safe_dpr, intensity=0.82),
        }
        for idx, col in enumerate(FairyLightString.BULB_COLORS):
            self._glow_sprites[f"festive_{idx}"] = self._build_glow_pixmap(col, safe_dpr)

    @staticmethod
    def _build_glow_pixmap(color: QColor, dpr: float, intensity: float = 1.0) -> QPixmap:
        logical_dim = 48.0
        px_dim = max(32, math.ceil(logical_dim * dpr))
        actual = px_dim / dpr
        c = actual * 0.5
        r = c * 0.92

        img = QImage(px_dim, px_dim, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.scale(dpr, dpr)
        p.setPen(Qt.PenStyle.NoPen)

        outer = QRadialGradient(QPointF(c, c), r)
        outer.setColorAt(0.0, QColor(color.red(), color.green(), color.blue(), int(175 * intensity)))
        outer.setColorAt(0.45, QColor(color.red(), color.green(), color.blue(), int(75 * intensity)))
        outer.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        p.setBrush(outer)
        p.drawEllipse(QPointF(c, c), r, r)

        core = QRadialGradient(QPointF(c, c), r * 0.44)
        core.setColorAt(0.0, QColor(255, 252, 236, int(195 * intensity)))
        core.setColorAt(0.60, QColor(color.red(), color.green(), color.blue(), int(82 * intensity)))
        core.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        p.setBrush(core)
        p.drawEllipse(QPointF(c, c), r * 0.44, r * 0.44)
        p.end()

        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        return pm

    def _ensure_ground_caches(self, dpr: float) -> None:
        safe_dpr = max(1.0, float(dpr))
        key = (round(self.draw_w, 1), round(self.draw_h, 1), round(safe_dpr, 2))
        if self._base_cache_key == key and self._ao_pixmap is not None and self._mound_pixmap is not None:
            return
        self._base_cache_key = key

        # Pre-render dual AO & trunk contact shadow pixmap
        ao_rx = self.draw_w * 0.44
        ao_ry = max(7.0, self.draw_h * 0.052)
        ao_w_log = ao_rx * 2.2
        ao_h_log = ao_ry * 2.4
        px_w = max(24, math.ceil(ao_w_log * safe_dpr))
        px_h = max(16, math.ceil(ao_h_log * safe_dpr))
        img_ao = QImage(px_w, px_h, QImage.Format.Format_ARGB32_Premultiplied)
        img_ao.fill(Qt.GlobalColor.transparent)
        p_ao = QPainter(img_ao)
        p_ao.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p_ao.scale(safe_dpr, safe_dpr)
        p_ao.setPen(Qt.PenStyle.NoPen)
        cx_l = (px_w / safe_dpr) * 0.5
        cy_l = (px_h / safe_dpr) * 0.5

        ao_grad = QRadialGradient(QPointF(0.0, 0.0), ao_rx)
        ao_grad.setColorAt(0.0, QColor(34, 54, 86, 54))
        ao_grad.setColorAt(0.55, QColor(42, 66, 102, 24))
        ao_grad.setColorAt(1.0, QColor(42, 66, 102, 0))
        p_ao.save()
        p_ao.translate(cx_l, cy_l)
        p_ao.scale(1.0, ao_ry / max(1.0, ao_rx))
        p_ao.setBrush(ao_grad)
        p_ao.drawEllipse(QPointF(0.0, 0.0), ao_rx, ao_rx)
        p_ao.restore()

        cs_rx = self.draw_w * 0.16
        cs_ry = max(3.6, self.draw_h * 0.026)
        cs_grad = QRadialGradient(QPointF(0.0, 0.0), cs_rx)
        cs_grad.setColorAt(0.0, QColor(22, 36, 58, 105))
        cs_grad.setColorAt(0.60, QColor(28, 46, 72, 42))
        cs_grad.setColorAt(1.0, QColor(28, 46, 72, 0))
        p_ao.save()
        p_ao.translate(cx_l, cy_l)
        p_ao.scale(1.0, cs_ry / max(1.0, cs_rx))
        p_ao.setBrush(cs_grad)
        p_ao.drawEllipse(QPointF(0.0, 0.0), cs_rx, cs_rx)
        p_ao.restore()
        p_ao.end()
        pm_ao = QPixmap.fromImage(img_ao)
        pm_ao.setDevicePixelRatio(safe_dpr)
        self._ao_pixmap = pm_ao

        # Pre-render stationary foreground snow mound burying the trunk base invisibly into taskbar snow.
        mound_hw = max(44.0, self.draw_w * 0.42)
        mound_peak = max(14.0, self.draw_h * 0.075)
        m_w_log = mound_hw * 2.2
        m_h_log = mound_peak + 10.0
        m_px_w = max(32, math.ceil(m_w_log * safe_dpr))
        m_px_h = max(20, math.ceil(m_h_log * safe_dpr))
        img_m = QImage(m_px_w, m_px_h, QImage.Format.Format_ARGB32_Premultiplied)
        img_m.fill(Qt.GlobalColor.transparent)
        p_m = QPainter(img_m)
        p_m.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p_m.scale(safe_dpr, safe_dpr)

        mcx = (m_px_w / safe_dpr) * 0.5
        base_y = (m_px_h / safe_dpr) - 2.5
        crest_y = base_y - mound_peak
        x_l = mcx - mound_hw
        x_r = mcx + mound_hw

        mound_path = QPainterPath()
        mound_path.moveTo(QPointF(x_l, base_y))
        mound_path.cubicTo(QPointF(mcx - mound_hw * 0.55, base_y - 1.2), QPointF(mcx - mound_hw * 0.35, crest_y), QPointF(mcx, crest_y))
        mound_path.cubicTo(QPointF(mcx + mound_hw * 0.35, crest_y), QPointF(mcx + mound_hw * 0.55, base_y - 1.2), QPointF(x_r, base_y))
        mound_path.closeSubpath()

        crest_path = QPainterPath()
        crest_path.moveTo(QPointF(x_l + 6.0, base_y - 0.5))
        crest_path.cubicTo(QPointF(mcx - mound_hw * 0.55, base_y - 1.2), QPointF(mcx - mound_hw * 0.35, crest_y), QPointF(mcx, crest_y))
        crest_path.cubicTo(QPointF(mcx + mound_hw * 0.35, crest_y), QPointF(mcx + mound_hw * 0.55, base_y - 1.2), QPointF(x_r - 6.0, base_y - 0.5))

        grad = QLinearGradient(QPointF(0.0, crest_y), QPointF(0.0, base_y))
        grad.setColorAt(0.0, QColor(255, 255, 255, 254))
        grad.setColorAt(0.42, QColor(245, 250, 255, 248))
        grad.setColorAt(0.84, QColor(206, 226, 247, 240))
        grad.setColorAt(1.0, QColor(178, 206, 236, 235))
        p_m.setPen(Qt.PenStyle.NoPen)
        p_m.setBrush(grad)
        p_m.drawPath(mound_path)

        crest_grad = QLinearGradient(QPointF(x_l + 6.0, base_y), QPointF(x_r - 6.0, base_y))
        crest_grad.setColorAt(0.0, QColor(255, 255, 255, 0))
        crest_grad.setColorAt(0.22, QColor(255, 255, 255, 235))
        crest_grad.setColorAt(0.50, QColor(255, 255, 255, 246))
        crest_grad.setColorAt(0.78, QColor(255, 255, 255, 235))
        crest_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        crest_pen = QPen(crest_grad, 1.35)
        crest_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p_m.setPen(crest_pen)
        p_m.setBrush(Qt.BrushStyle.NoBrush)
        p_m.drawPath(crest_path)

        for dx_f, dy_off, rx, ry in ((-0.32, -4.5, 5.4, 3.1), (0.34, -4.0, 4.9, 2.9), (-0.10, -6.0, 4.2, 2.5)):
            tx = mcx + mound_hw * dx_f
            ty_p = base_y + dy_off
            t_grad = QLinearGradient(QPointF(0.0, ty_p - ry), QPointF(0.0, ty_p + ry))
            t_grad.setColorAt(0.0, QColor(255, 255, 255, 248))
            t_grad.setColorAt(0.70, QColor(232, 244, 254, 215))
            t_grad.setColorAt(1.0, QColor(214, 231, 248, 0))
            p_m.setPen(Qt.PenStyle.NoPen)
            p_m.setBrush(t_grad)
            p_m.drawEllipse(QPointF(tx, ty_p), rx, ry)
        p_m.end()
        pm_m = QPixmap.fromImage(img_m)
        pm_m.setDevicePixelRatio(safe_dpr)
        self._mound_pixmap = pm_m

    def _paint_dynamic_lights(
        self,
        painter: QPainter,
        top_local_y: float,
        dpr: float,
        glow_mult: float = 1.0,
    ) -> None:
        self._ensure_glow_sprites(dpr)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        g_mult = clamp(glow_mult, 0.25, 1.25)

        for lp in self._light_points:
            lx = lp.u * self.draw_w - self.draw_w * 0.5
            ly = top_local_y + lp.v * self.draw_h
            breath = 0.65 + 0.35 * (0.5 + 0.5 * math.sin(self._light_time * lp.freq + lp.phase))

            if lp.is_star:
                glow_r = max(8.0, lp.radius * self.draw_w * 1.38)
                pm = self._glow_sprites["star"]
            elif self.light_mode == "warm_gold":
                if lp.warm_variant == "warm_red":
                    glow_r = max(5.0, lp.radius * self.draw_w * 1.04)
                    pm = self._glow_sprites["warm_red"]
                elif lp.warm_variant == "amber_white":
                    glow_r = max(5.6, lp.radius * self.draw_w * 1.22)
                    pm = self._glow_sprites["amber_white"]
                else:
                    glow_r = max(5.6, lp.radius * self.draw_w * 1.18)
                    pm = self._glow_sprites["warm_gold"]
            else:
                glow_r = max(5.5, lp.radius * self.draw_w * 1.18)
                pm = self._glow_sprites[f"festive_{lp.color_idx}"]

            painter.setOpacity(clamp(breath * g_mult, 0.15, 1.0) * self.current_opacity)
            painter.drawPixmap(
                QRectF(lx - glow_r, ly - glow_r, glow_r * 2.0, glow_r * 2.0),
                pm,
                QRectF(0.0, 0.0, pm.width(), pm.height()),
            )

        painter.setOpacity(self.current_opacity)

    def paint(
        self,
        painter: QPainter,
        dpr: float = 1.0,
        show_snow_mound: bool = True,
        glow_mult: float = 1.0,
        warm_mult: float = 1.0,
    ) -> None:
        self._ensure_ground_caches(dpr)
        painter.save()
        painter.setOpacity(self.current_opacity)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        cx = self.center_x
        ty = self._taskbar_y
        pivot_y = self.bottom_y
        top_local_y = self._top_local_y()

        # Layer 2: Pre-rendered dual AO + trunk contact shadow on taskbar snow.
        if self._ao_pixmap is not None:
            ao_w = self._ao_pixmap.width() / self._ao_pixmap.devicePixelRatio()
            ao_h = self._ao_pixmap.height() / self._ao_pixmap.devicePixelRatio()
            painter.drawPixmap(QPointF(cx - ao_w * 0.5, ty + 2.5 - ao_h * 0.5), self._ao_pixmap)

        # Layer 3: Soft warm amber snow reflection beneath tree.
        breath = 0.85 + 0.15 * math.sin(self._light_time * 1.9)
        w_mult = clamp(warm_mult, 0.2, 1.25)
        warm_rx = self.draw_w * 0.48
        warm_ry = max(9.5, self.draw_h * 0.068)
        warm_grad = QRadialGradient(QPointF(0.0, 0.0), warm_rx)
        warm_grad.setColorAt(0.0, QColor(255, 198, 102, int(clamp(44 * breath * w_mult, 0, 90) * self.current_opacity)))
        warm_grad.setColorAt(0.55, QColor(255, 174, 68, int(clamp(18 * breath * w_mult, 0, 50) * self.current_opacity)))
        warm_grad.setColorAt(1.0, QColor(255, 170, 60, 0))
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.translate(cx, ty + 2.0)
        painter.scale(1.0, warm_ry / max(1.0, warm_rx))
        painter.setBrush(warm_grad)
        painter.drawEllipse(QPointF(0.0, 0.0), warm_rx, warm_rx)
        painter.restore()

        # Layer 4: Sunk tree sprite + additive breathing lights locked to sway transform.
        painter.save()
        painter.translate(cx, pivot_y)
        ang = self.sway_angle()
        if abs(ang) > 1e-4:
            painter.rotate(ang)

        painter.drawPixmap(
            QRectF(-self.draw_w * 0.5, top_local_y, self.draw_w, self.draw_h),
            self.sprite.pixmap,
            QRectF(0.0, 0.0, self.sprite.width, self.sprite.height),
        )

        painter.setPen(Qt.PenStyle.NoPen)
        for dot in self._micro_snow:
            sx = dot.u * self.draw_w - self.draw_w * 0.5
            sy = top_local_y + dot.v * self.draw_h
            painter.setBrush(QColor(246, 251, 255, dot.alpha))
            painter.drawEllipse(QPointF(sx, sy), dot.radius * 1.25, dot.radius * 0.78)

        self._paint_dynamic_lights(painter, top_local_y, dpr, glow_mult=glow_mult)
        painter.restore()

        # Layer 5: Stationary pre-rendered foreground snow mound burying the trunk base.
        if show_snow_mound and self._mound_pixmap is not None:
            m_w = self._mound_pixmap.width() / self._mound_pixmap.devicePixelRatio()
            m_h = self._mound_pixmap.height() / self._mound_pixmap.devicePixelRatio()
            painter.drawPixmap(QPointF(cx - m_w * 0.5, ty + 3.1 - m_h), self._mound_pixmap)

        painter.restore()


class CompletedSnowmanDecoration:
    """Completed snowman standing on the taskbar with appear pop and click Q-bounce."""

    APPEAR_DURATION = 0.38
    BOUNCE_DURATION = 0.65

    def __init__(self, sprite: AlphaSprite, center_x: float, bottom_y: float) -> None:
        self.sprite = sprite
        self.draw_w = float(sprite.width)
        self.draw_h = float(sprite.height)
        self.center_x = float(center_x)
        self.bottom_y = float(bottom_y)

        self._appear_elapsed = 0.0
        self._bounce_active = False
        self._bounce_elapsed = 0.0

    def update_layout(self, screen_width: float, taskbar_y: float) -> None:
        half_w = self.draw_w * 0.5
        self.center_x = max(half_w + 10.0, min(screen_width - half_w - 10.0, self.center_x))
        self.bottom_y = taskbar_y + 2.0

    def trigger_bounce(self) -> None:
        self._bounce_active = True
        self._bounce_elapsed = 0.0

    def is_bouncing(self) -> bool:
        return self._bounce_active

    def update(self, dt: float) -> None:
        safe_dt = max(0.0, float(dt))
        if self._appear_elapsed < self.APPEAR_DURATION:
            self._appear_elapsed = min(self.APPEAR_DURATION, self._appear_elapsed + safe_dt)
        if self._bounce_active:
            self._bounce_elapsed += safe_dt
            if self._bounce_elapsed >= self.BOUNCE_DURATION:
                self._bounce_active = False
                self._bounce_elapsed = 0.0

    def _current_transform_params(self) -> tuple[float, float, float]:
        """Return `(offset_y, scale_x, scale_y)` around bottom-center pivot."""
        sx = 1.0
        sy = 1.0
        offset_y = 0.0

        if self._appear_elapsed < self.APPEAR_DURATION:
            p = self._appear_elapsed / self.APPEAR_DURATION
            overshoot = 1.0 + 0.14 * math.exp(-7.0 * p) * math.sin(math.pi * 2.2 * p)
            base = 0.45 + 0.55 * (1.0 - (1.0 - p) ** 3)
            s = base * overshoot
            sx *= s
            sy *= s

        if self._bounce_active:
            p = self._bounce_elapsed / self.BOUNCE_DURATION
            hop = 18.0 * abs(math.sin(math.pi * p)) * math.exp(-1.5 * p)
            squash = 0.14 * math.sin(math.pi * 2.5 * p) * math.exp(-2.8 * p)
            offset_y -= hop
            sx *= 1.0 - squash
            sy *= 1.0 + squash

        return (offset_y, sx, sy)

    def hit_test(self, lx: float, ly: float, threshold: int = 20) -> bool:
        offset_y, sx, sy = self._current_transform_params()
        dx = (lx - self.center_x) / max(0.2, sx)
        dy = (ly - (self.bottom_y + offset_y)) / max(0.2, sy)
        u = dx + self.draw_w * 0.5
        v = dy + self.draw_h
        return self.sprite.is_opaque(u, v, self.draw_w, self.draw_h, threshold=threshold)

    def get_opaque_probe(self) -> tuple[float, float]:
        return (self.center_x, self.bottom_y - self.draw_h * 0.45)

    def paint(self, painter: QPainter) -> None:
        offset_y, sx, sy = self._current_transform_params()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        # Subtle cool ground contact shadow grounding the snowman onto taskbar snow.
        hop_atten = max(0.35, 1.0 - abs(offset_y) / 28.0)
        shadow_rx = self.draw_w * 0.34 * hop_atten
        shadow_ry = 4.5 * hop_atten
        shadow_grad = QRadialGradient(QPointF(0.0, 0.0), max(1.0, shadow_rx))
        shadow_grad.setColorAt(0.0, QColor(24, 42, 72, int(68 * hop_atten)))
        shadow_grad.setColorAt(0.65, QColor(32, 54, 88, int(26 * hop_atten)))
        shadow_grad.setColorAt(1.0, QColor(32, 54, 88, 0))
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.translate(self.center_x, self.bottom_y - 1.5)
        painter.scale(1.0, shadow_ry / max(1.0, shadow_rx))
        painter.setBrush(shadow_grad)
        painter.drawEllipse(QPointF(0.0, 0.0), shadow_rx, shadow_rx)
        painter.restore()

        painter.translate(self.center_x, self.bottom_y + offset_y)
        painter.scale(sx, sy)
        painter.drawPixmap(
            QRectF(-self.draw_w * 0.5, -self.draw_h, self.draw_w, self.draw_h),
            self.sprite.pixmap,
            QRectF(0.0, 0.0, self.sprite.width, self.sprite.height),
        )
        painter.restore()


@dataclass(slots=True)
class CelebrationSparkle:
    """Floating stardust or miniature snowflake sparkle emitted on snowman build/bounce."""

    x: float
    y: float
    vx: float
    vy: float
    size: float
    kind: str
    color: QColor
    life: float
    max_life: float
    angle: float
    rot_speed: float

    def update(self, dt: float) -> bool:
        self.life -= dt
        if self.life <= 0.0:
            return False
        self.vy += 120.0 * dt
        self.vx *= max(0.0, 1.0 - 1.4 * dt)
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.angle = (self.angle + self.rot_speed * dt) % 360.0
        return True

    def paint(self, painter: QPainter) -> None:
        frac = max(0.0, min(1.0, self.life / max(0.01, self.max_life)))
        alpha = int(round(245 * frac))
        if alpha <= 2:
            return
        painter.save()
        painter.translate(self.x, self.y)
        painter.rotate(self.angle)
        col = QColor(self.color.red(), self.color.green(), self.color.blue(), alpha)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)

        if self.kind == "star":
            r_out = self.size
            r_in = self.size * 0.34
            path = QPainterPath()
            for k in range(8):
                ang = k * (math.pi * 0.25)
                rad = r_out if k % 2 == 0 else r_in
                pt = QPointF(math.cos(ang) * rad, math.sin(ang) * rad)
                if k == 0:
                    path.moveTo(pt)
                else:
                    path.lineTo(pt)
            path.closeSubpath()
            painter.drawPath(path)
        else:
            painter.drawEllipse(QPointF(0.0, 0.0), self.size * 0.55, self.size * 0.55)
        painter.restore()
