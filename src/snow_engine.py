"""Three-layer depth snowfall simulation with pre-rendered high-DPI sprites."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Callable

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QRadialGradient

LAYER_FAR = 0
LAYER_MID = 1
LAYER_NEAR = 2

SNOW_INTENSITY_COUNTS: dict[str, int] = {
    "light": 90,
    "medium": 190,
    "heavy": 300,
    "blizzard": 440,
}
WIND_MODES: tuple[str, ...] = ("none", "breeze", "strong", "gust")

_LAYER_PROFILES: dict[int, dict[str, object]] = {
    LAYER_FAR: {
        "ratio": 0.45,
        "crystal_chance": 0.15,
        "dot_sizes": (2.5, 4.5),
        "crystal_sizes": (7.0, 10.0),
        "opacity": (0.32, 0.52),
        "vy": (28.0, 48.0),
        "wind_scale": 0.45,
        "rot_speed": (8.0, 18.0),
        "sway_amp": (4.0, 10.0),
        "sway_freq": (0.4, 0.9),
    },
    LAYER_MID: {
        "ratio": 0.35,
        "crystal_chance": 0.35,
        "dot_sizes": (4.5, 7.0),
        "crystal_sizes": (11.0, 16.0),
        "opacity": (0.56, 0.78),
        "vy": (52.0, 82.0),
        "wind_scale": 0.85,
        "rot_speed": (12.0, 26.0),
        "sway_amp": (8.0, 16.0),
        "sway_freq": (0.5, 1.1),
    },
    LAYER_NEAR: {
        "ratio": 0.20,
        "crystal_chance": 0.55,
        "dot_sizes": (6.5, 9.5),
        "crystal_sizes": (16.0, 23.0),
        "opacity": (0.82, 0.96),
        "vy": (85.0, 125.0),
        "wind_scale": 1.30,
        "rot_speed": (16.0, 34.0),
        "sway_amp": (12.0, 24.0),
        "sway_freq": (0.6, 1.3),
    },
}


class SnowSpriteCache:
    """Pre-rendered high-DPI QPixmap cache for glowing dots and 6-pointed ice crystals."""

    DOT_LOGICAL_SIZES = (3.2, 4.2, 5.2, 6.4, 7.8, 9.2)
    CRYSTAL_LAYER_SIZES = {
        LAYER_FAR: 8.5,
        LAYER_MID: 13.5,
        LAYER_NEAR: 19.5,
    }
    CRYSTAL_STYLE_COUNT = 3

    def __init__(self) -> None:
        self._dpr: float = -1.0
        self.dot_sprites: list[tuple[QPixmap, float]] = []
        self.crystal_sprites: dict[tuple[int, int], tuple[QPixmap, float]] = {}

    def ensure_dpr(self, dpr: float) -> None:
        """Build or rebuild sprite pixmaps if devicePixelRatio changed."""
        safe_dpr = max(1.0, float(dpr))
        if abs(self._dpr - safe_dpr) <= 1e-3 and self.dot_sprites:
            return

        self._dpr = safe_dpr
        self.dot_sprites = [self._build_dot_sprite(sz, safe_dpr) for sz in self.DOT_LOGICAL_SIZES]
        self.crystal_sprites = {}
        for layer, sz in self.CRYSTAL_LAYER_SIZES.items():
            for style in range(self.CRYSTAL_STYLE_COUNT):
                self.crystal_sprites[(layer, style)] = self._build_crystal_sprite(style, sz, safe_dpr)

    @staticmethod
    def _build_dot_sprite(logical_size: float, dpr: float) -> tuple[QPixmap, float]:
        pad_size = logical_size + 2.0
        px_dim = max(6, math.ceil(pad_size * dpr))
        logical_box = px_dim / dpr
        center = logical_box * 0.5
        radius = logical_size * 0.5

        img = QImage(px_dim, px_dim, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)

        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(dpr, dpr)

        grad = QRadialGradient(QPointF(center, center), radius)
        grad.setColorAt(0.0, QColor(255, 255, 255, 255))
        grad.setColorAt(0.36, QColor(244, 250, 255, 225))
        grad.setColorAt(0.70, QColor(224, 242, 255, 110))
        grad.setColorAt(1.0, QColor(210, 235, 255, 0))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(center, center), radius, radius)
        painter.end()

        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        return (pm, logical_box * 0.5)

    @staticmethod
    def _build_crystal_sprite(style: int, logical_size: float, dpr: float) -> tuple[QPixmap, float]:
        pad_size = logical_size + 4.0
        px_dim = max(12, math.ceil(pad_size * dpr))
        logical_box = px_dim / dpr
        center = logical_box * 0.5
        r = logical_size * 0.45

        img = QImage(px_dim, px_dim, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)

        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(dpr, dpr)
        painter.translate(center, center)

        # Subtle icy glow behind the crystal.
        glow = QRadialGradient(QPointF(0.0, 0.0), r * 1.18)
        glow.setColorAt(0.0, QColor(232, 245, 255, 85))
        glow.setColorAt(0.55, QColor(216, 238, 255, 34))
        glow.setColorAt(1.0, QColor(200, 230, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(0.0, 0.0), r * 1.18, r * 1.18)

        stroke_w = max(0.75, r * 0.115)
        pen = QPen(QColor(248, 252, 255, 245), stroke_w)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)

        thin_pen = QPen(QColor(238, 248, 255, 230), max(0.6, stroke_w * 0.78))
        thin_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        thin_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

        cos55 = math.cos(math.radians(55.0))
        sin55 = math.sin(math.radians(55.0))

        for k in range(6):
            painter.save()
            painter.rotate(k * 60.0)
            painter.setPen(pen)
            painter.drawLine(QPointF(0.0, 0.0), QPointF(0.0, -r))

            painter.setPen(thin_pen)
            if style == 0:
                # Dendritic fern crystal.
                for frac, blen in ((0.42, r * 0.28), (0.70, r * 0.22)):
                    by = -r * frac
                    dx = blen * sin55
                    dy = blen * cos55
                    painter.drawLine(QPointF(0.0, by), QPointF(-dx, by - dy))
                    painter.drawLine(QPointF(0.0, by), QPointF(dx, by - dy))
                painter.drawLine(QPointF(0.0, -r * 0.24), QPointF(r * 0.14, -r * 0.12))
            elif style == 1:
                # Star-plate crystal with mid-arm diamond & forked tip.
                mid_y = -r * 0.50
                d_w = r * 0.16
                d_h = r * 0.15
                painter.drawLine(QPointF(0.0, mid_y - d_h), QPointF(d_w, mid_y))
                painter.drawLine(QPointF(d_w, mid_y), QPointF(0.0, mid_y + d_h))
                painter.drawLine(QPointF(0.0, mid_y + d_h), QPointF(-d_w, mid_y))
                painter.drawLine(QPointF(-d_w, mid_y), QPointF(0.0, mid_y - d_h))

                tip_y = -r * 0.76
                flen = r * 0.20
                painter.drawLine(QPointF(0.0, tip_y), QPointF(-flen * sin55, tip_y - flen * cos55))
                painter.drawLine(QPointF(0.0, tip_y), QPointF(flen * sin55, tip_y - flen * cos55))
            else:
                # Delicate filigree 6-arm crystal.
                for frac, blen in ((0.35, r * 0.19), (0.58, r * 0.25), (0.80, r * 0.16)):
                    by = -r * frac
                    dx = blen * sin55
                    dy = blen * cos55
                    painter.drawLine(QPointF(0.0, by), QPointF(-dx, by - dy))
                    painter.drawLine(QPointF(0.0, by), QPointF(dx, by - dy))
                painter.setBrush(QColor(250, 253, 255, 240))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(QPointF(0.0, -r), stroke_w * 0.65, stroke_w * 0.65)
            painter.restore()

        # Tiny bright center star core.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 245))
        painter.drawEllipse(QPointF(0.0, 0.0), stroke_w * 0.9, stroke_w * 0.9)
        painter.end()

        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        return (pm, logical_box * 0.5)


@dataclass(slots=True)
class SnowParticle:
    """State of a single snowflake or snow grain in logical screen coordinates."""

    x: float
    y: float
    vy: float
    layer: int
    is_crystal: bool
    sprite_idx: int
    size: float
    opacity: float
    angle: float
    rot_speed: float
    sway_amp: float
    sway_freq: float
    phase: float
    wind_scale: float


class SnowEngine:
    """Updates and renders a 3-layer depth snowfall across the logical desktop canvas."""

    def __init__(
        self,
        width: float,
        height: float,
        particle_count: int | None = None,
        seed: int | None = None,
        *,
        intensity: str = "medium",
        wind_mode: str = "breeze",
        paused: bool = False,
        power_save: bool = False,
    ) -> None:
        self.width = max(100.0, float(width))
        self.height = max(100.0, float(height))
        self.intensity = intensity if intensity in SNOW_INTENSITY_COUNTS else "medium"
        self.wind_mode = wind_mode if wind_mode in WIND_MODES else "breeze"
        self.paused = bool(paused)
        self.power_save = bool(power_save)
        self._explicit_count: int | None = max(10, int(particle_count)) if particle_count is not None else None
        self.particle_count = self._target_particle_count()
        self._rng = random.Random(seed)
        self._time = 0.0
        self.current_wind = 0.0
        self.sprites = SnowSpriteCache()
        self.particles: list[SnowParticle] = []
        self._init_particles()

    def _target_particle_count(self) -> int:
        base = self._explicit_count if self._explicit_count is not None else SNOW_INTENSITY_COUNTS[self.intensity]
        if self.power_save:
            return max(24, round(base * 0.50))
        return max(10, base)

    def set_paused(self, paused: bool) -> None:
        self.paused = bool(paused)

    def set_intensity(self, intensity: str) -> None:
        if intensity not in SNOW_INTENSITY_COUNTS:
            raise ValueError(f"Unsupported snow intensity: {intensity!r}")
        self.intensity = intensity
        self._explicit_count = None
        self._rebalance_particles()

    def set_power_save(self, enabled: bool) -> None:
        new_val = bool(enabled)
        if self.power_save == new_val:
            return
        self.power_save = new_val
        self._rebalance_particles()

    def set_wind_mode(self, mode: str) -> None:
        if mode not in WIND_MODES:
            raise ValueError(f"Unsupported wind mode: {mode!r}")
        self.wind_mode = mode
        if mode == "none":
            self.current_wind = 0.0

    def _rebalance_particles(self) -> None:
        target = self._target_particle_count()
        self.particle_count = target
        far_target = round(target * float(_LAYER_PROFILES[LAYER_FAR]["ratio"]))
        mid_target = round(target * float(_LAYER_PROFILES[LAYER_MID]["ratio"]))
        near_target = max(0, target - far_target - mid_target)

        by_layer: dict[int, list[SnowParticle]] = {LAYER_FAR: [], LAYER_MID: [], LAYER_NEAR: []}
        for p in self.particles:
            by_layer.setdefault(p.layer, []).append(p)

        updated: list[SnowParticle] = []
        for layer, layer_target in ((LAYER_FAR, far_target), (LAYER_MID, mid_target), (LAYER_NEAR, near_target)):
            bucket = by_layer[layer]
            if len(bucket) > layer_target:
                bucket = bucket[:layer_target]
            elif len(bucket) < layer_target:
                for _ in range(layer_target - len(bucket)):
                    bucket.append(self._spawn_particle(layer, random_y=True))
            updated.extend(bucket)

        updated.sort(key=lambda p: (p.layer, p.is_crystal))
        self.particles = updated

    def resize(self, width: float, height: float) -> None:
        """Adjust canvas bounds while preserving existing particles smoothly."""
        new_w = max(100.0, float(width))
        new_h = max(100.0, float(height))
        if abs(new_w - self.width) < 1.0 and abs(new_h - self.height) < 1.0:
            return
        scale_x = new_w / self.width
        scale_y = new_h / self.height
        self.width = new_w
        self.height = new_h
        for p in self.particles:
            p.x *= scale_x
            p.y *= scale_y

    def _init_particles(self) -> None:
        far_count = round(self.particle_count * float(_LAYER_PROFILES[LAYER_FAR]["ratio"]))
        mid_count = round(self.particle_count * float(_LAYER_PROFILES[LAYER_MID]["ratio"]))
        near_count = max(0, self.particle_count - far_count - mid_count)

        layer_counts = (
            (LAYER_FAR, far_count),
            (LAYER_MID, mid_count),
            (LAYER_NEAR, near_count),
        )
        particles: list[SnowParticle] = []
        for layer, count in layer_counts:
            for _ in range(count):
                particles.append(self._spawn_particle(layer, random_y=True))

        # Keep back-to-front ordering (Far dots/crystals -> Mid -> Near).
        particles.sort(key=lambda p: (p.layer, p.is_crystal))
        self.particles = particles

    def _spawn_particle(self, layer: int, random_y: bool) -> SnowParticle:
        prof = _LAYER_PROFILES[layer]
        is_crystal = self._rng.random() < float(prof["crystal_chance"])

        if is_crystal:
            c_min, c_max = prof["crystal_sizes"]  # type: ignore[misc]
            size = self._rng.uniform(c_min, c_max)
            sprite_idx = self._rng.randrange(SnowSpriteCache.CRYSTAL_STYLE_COUNT)
            rot_min, rot_max = prof["rot_speed"]  # type: ignore[misc]
            rot_speed = self._rng.uniform(rot_min, rot_max) * self._rng.choice((-1.0, 1.0))
        else:
            d_min, d_max = prof["dot_sizes"]  # type: ignore[misc]
            size = self._rng.uniform(d_min, d_max)
            # Pick nearest pre-rendered dot bucket.
            sprite_idx = min(
                range(len(SnowSpriteCache.DOT_LOGICAL_SIZES)),
                key=lambda i: abs(SnowSpriteCache.DOT_LOGICAL_SIZES[i] - size),
            )
            rot_speed = 0.0

        op_min, op_max = prof["opacity"]  # type: ignore[misc]
        vy_min, vy_max = prof["vy"]  # type: ignore[misc]
        sw_amp_min, sw_amp_max = prof["sway_amp"]  # type: ignore[misc]
        sw_f_min, sw_f_max = prof["sway_freq"]  # type: ignore[misc]

        x = self._rng.uniform(-16.0, self.width + 16.0)
        y = self._rng.uniform(0.0, self.height) if random_y else self._rng.uniform(-28.0, -4.0)

        return SnowParticle(
            x=x,
            y=y,
            vy=self._rng.uniform(vy_min, vy_max),
            layer=layer,
            is_crystal=is_crystal,
            sprite_idx=sprite_idx,
            size=size,
            opacity=self._rng.uniform(op_min, op_max),
            angle=self._rng.uniform(0.0, 360.0),
            rot_speed=rot_speed,
            sway_amp=self._rng.uniform(sw_amp_min, sw_amp_max),
            sway_freq=self._rng.uniform(sw_f_min, sw_f_max),
            phase=self._rng.uniform(0.0, math.tau),
            wind_scale=float(prof["wind_scale"]),
        )

    def update(
        self,
        dt: float,
        hit_tester: Callable[[float, float, float, float, int], bool] | None = None,
    ) -> None:
        """Advance particle positions, configurable wind drift, and crystal rotation."""
        if self.paused:
            return
        clamped_dt = min(0.05, max(0.0, float(dt)))
        if clamped_dt <= 0.0:
            return

        self._time += clamped_dt
        if self.wind_mode == "none":
            wind = 0.0
        elif self.wind_mode == "strong":
            wind = 76.0 + 24.0 * math.sin(self._time * 0.37) + 12.0 * math.cos(self._time * 0.89)
        elif self.wind_mode == "gust":
            gust_env = max(0.0, math.sin(self._time * 0.58)) ** 3
            gust_sign = 1.0 if math.sin(self._time * 0.19) >= 0.0 else -1.0
            wind = 26.0 * math.sin(self._time * 0.27) + 115.0 * gust_env * gust_sign
        else:
            wind = 18.0 * math.sin(self._time * 0.23) + 10.0 * math.sin(self._time * 0.61 + 1.4)
        self.current_wind = wind

        vy_scale = 1.18 if self.intensity == "blizzard" else (0.90 if self.intensity == "light" else 1.0)
        margin = 28.0

        for p in self.particles:
            prev_y = p.y
            flutter = p.sway_amp * math.cos(self._time * p.sway_freq + p.phase)
            p.x += (wind * p.wind_scale + flutter) * clamped_dt
            p.y += p.vy * vy_scale * clamped_dt

            if p.is_crystal:
                p.angle = (p.angle + p.rot_speed * clamped_dt) % 360.0

            if p.x < -margin:
                p.x += self.width + margin * 2.0
            elif p.x > self.width + margin:
                p.x -= self.width + margin * 2.0

            if hit_tester is not None and hit_tester(p.x, prev_y, p.y, p.size, p.layer):
                p.y = -self._rng.uniform(8.0, margin)
                p.x = self._rng.uniform(-12.0, self.width + 12.0)
                continue

            if p.y > self.height + margin:
                p.y = -self._rng.uniform(8.0, margin)
                p.x = self._rng.uniform(-12.0, self.width + 12.0)

    def apply_mouse_wind(
        self,
        cx: float,
        cy: float,
        vx: float,
        vy: float,
        dt: float,
        radius: float = 72.0,
    ) -> int:
        """Gently deflect airborne snowflakes near a fast-moving mouse cursor."""
        if self.paused:
            return 0
        speed = math.hypot(vx, vy)
        if speed < 220.0:
            return 0

        safe_dt = min(0.05, max(0.002, float(dt)))
        r2 = radius * radius
        cvx = max(-900.0, min(900.0, vx))
        cvy = max(-900.0, min(900.0, vy))
        affected = 0

        for p in self.particles:
            dx = p.x - cx
            dy = p.y - cy
            dist2 = dx * dx + dy * dy
            if dist2 >= r2:
                continue
            dist = math.sqrt(dist2)
            falloff = (1.0 - dist / radius) ** 2
            push_scale = (0.35 + 0.25 * p.wind_scale) * falloff
            radial_x = (dx / dist) if dist > 1.0 else 0.0
            radial_y = (dy / dist) if dist > 1.0 else -0.5
            p.x += (cvx * 0.24 * push_scale + radial_x * 95.0 * falloff) * safe_dt
            p.y += (cvy * 0.16 * push_scale + radial_y * 65.0 * falloff) * safe_dt
            affected += 1

        return affected

    def paint(self, painter: QPainter, dpr: float = 1.0, alpha_mult: float = 1.0) -> None:
        """Render all snowfall layers using pre-cached high-DPI sprites."""
        a_mult = max(0.0, min(1.0, float(alpha_mult)))
        if a_mult <= 0.01:
            return
        self.sprites.ensure_dpr(dpr)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        for p in self.particles:
            painter.setOpacity(p.opacity * a_mult)
            if p.is_crystal:
                pm, half = self.sprites.crystal_sprites[(p.layer, p.sprite_idx)]
                painter.save()
                painter.translate(p.x, p.y)
                painter.rotate(p.angle)
                painter.drawPixmap(QPointF(-half, -half), pm)
                painter.restore()
            else:
                pm, half = self.sprites.dot_sprites[p.sprite_idx]
                painter.drawPixmap(QPointF(p.x - half, p.y - half), pm)

        painter.setOpacity(1.0)
