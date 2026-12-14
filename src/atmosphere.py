"""Atmosphere effects: hourly/eve reindeer sleigh flyby, idle corner frost & cursor melt, daylight light modulation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math
import random

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

from src.ui_motion import clamp, ease_out_cubic, lerp


class DaylightAtmosphere:
    """Computes smooth time-of-day glow, warm reflection, and snowfall clarity multipliers."""

    def __init__(self, enabled: bool = True, override_hour: float | None = None) -> None:
        self.enabled: bool = bool(enabled)
        self.override_hour: float | None = override_hour

    @staticmethod
    def _smoothstep(t: float) -> float:
        u = clamp(t, 0.0, 1.0)
        return u * u * (3.0 - 2.0 * u)

    def evaluate(
        self,
        now_dt: datetime | None = None,
        override_hour: float | None = None,
    ) -> tuple[float, float, float, str]:
        """Return `(glow_mult, warm_mult, snow_alpha_mult, phase_label)`."""
        if not self.enabled:
            return (1.0, 1.0, 1.0, "constant")

        ov = self.override_hour if override_hour is None else override_hour
        if ov is not None:
            hour = float(ov) % 24.0
        else:
            dt = now_dt if now_dt is not None else datetime.now()
            hour = dt.hour + dt.minute / 60.0 + dt.second / 3600.0

        day_vals = (0.55, 0.42, 0.92)
        night_vals = (1.08, 1.15, 1.00)

        if 8.0 <= hour < 16.5:
            return (*day_vals, "day")
        if 16.5 <= hour < 19.5:
            t = self._smoothstep((hour - 16.5) / 3.0)
            return (
                lerp(day_vals[0], night_vals[0], t),
                lerp(day_vals[1], night_vals[1], t),
                lerp(day_vals[2], night_vals[2], t),
                "dusk",
            )
        if 5.5 <= hour < 8.0:
            t = self._smoothstep((hour - 5.5) / 2.5)
            return (
                lerp(night_vals[0], day_vals[0], t),
                lerp(night_vals[1], day_vals[1], t),
                lerp(night_vals[2], day_vals[2], t),
                "dawn",
            )
        return (*night_vals, "night")


@dataclass(slots=True)
class _SleighSpark:
    x: float
    y: float
    vx: float
    vy: float
    size: float
    life: float
    max_life: float
    phase: float


class ReindeerSleighController:
    """Delicate silhouette sleigh + 3 reindeer gliding across upper sky on hourly / Dec 24-25 triggers."""

    FLIGHT_DURATION: float = 8.5

    def __init__(self, enabled: bool = True, seed: int | None = None) -> None:
        self.enabled: bool = bool(enabled)
        self._rng = random.Random(seed)
        self.active: bool = False
        self.elapsed: float = 0.0
        self.sleigh_x: float = -220.0
        self.sleigh_y: float = 90.0
        self.sparkles: list[_SleighSpark] = []
        self._trail_accum: float = 0.0
        self._last_slot: tuple[int, int, int, int, int] | None = None

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            self.active = False
            self.sparkles.clear()

    def trigger_flyby(self, screen_width: float = 1920.0) -> None:
        """Start an 8.5s golden sleigh flyby across the upper edge of the screen."""
        self.active = True
        self.elapsed = 0.0
        self.sleigh_x = -200.0
        self.sleigh_y = 92.0
        self._trail_accum = 0.0
        self.sparkles.clear()

    def update(
        self,
        dt: float,
        screen_width: float,
        screen_height: float,
        now_dt: datetime | None = None,
    ) -> None:
        safe_dt = clamp(float(dt), 0.0, 0.08)

        if self.enabled and not self.active:
            cur = now_dt if now_dt is not None else datetime.now()
            is_hourly = cur.minute == 0 and cur.second < 15
            is_eve_half = cur.month == 12 and cur.day in (24, 25) and cur.minute in (0, 30) and cur.second < 15
            if is_hourly or is_eve_half:
                slot = (cur.year, cur.month, cur.day, cur.hour, 0 if cur.minute < 30 else 1)
                if slot != self._last_slot:
                    self._last_slot = slot
                    self.trigger_flyby(screen_width)

        if self.active:
            self.elapsed += safe_dt
            p = self.elapsed / self.FLIGHT_DURATION
            if p >= 1.0:
                self.active = False
            else:
                self.sleigh_x = lerp(-180.0, screen_width + 180.0, p)
                base_y = clamp(screen_height * 0.105, 58.0, 128.0)
                self.sleigh_y = base_y + math.sin(p * math.pi * 2.4) * clamp(screen_height * 0.018, 10.0, 22.0)

                self._trail_accum += safe_dt
                while self._trail_accum >= 0.055:
                    self._trail_accum -= 0.055
                    life = self._rng.uniform(0.75, 1.35)
                    self.sparkles.append(
                        _SleighSpark(
                            x=self.sleigh_x - 36.0 + self._rng.uniform(-10.0, 10.0),
                            y=self.sleigh_y + 4.0 + self._rng.uniform(-6.0, 6.0),
                            vx=self._rng.uniform(-28.0, -8.0),
                            vy=self._rng.uniform(10.0, 28.0),
                            size=self._rng.uniform(2.2, 4.2),
                            life=life,
                            max_life=life,
                            phase=self._rng.uniform(0.0, math.tau),
                        )
                    )

        for i in range(len(self.sparkles) - 1, -1, -1):
            sp = self.sparkles[i]
            sp.life -= safe_dt
            if sp.life <= 0.0:
                self.sparkles.pop(i)
                continue
            sp.vy += 12.0 * safe_dt
            sp.x += sp.vx * safe_dt
            sp.y += sp.vy * safe_dt
            sp.phase += safe_dt * 6.5

    def paint(
        self,
        painter: QPainter,
        screen_width: float,
        screen_height: float,
        glow_mult: float = 1.0,
    ) -> None:
        if not self.active and not self.sparkles:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Draw trailing golden sparkles
        for sp in self.sparkles:
            frac = clamp(sp.life / sp.max_life, 0.0, 1.0)
            twinkle = 0.65 + 0.35 * math.sin(sp.phase)
            a = frac * twinkle * clamp(0.75 + glow_mult * 0.25, 0.45, 1.0)
            if a <= 0.03:
                continue

            halo = QRadialGradient(QPointF(sp.x, sp.y), sp.size * 2.4)
            halo.setColorAt(0.0, QColor(255, 244, 198, int(135 * a)))
            halo.setColorAt(1.0, QColor(255, 206, 100, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(QPointF(sp.x, sp.y), sp.size * 2.4, sp.size * 2.4)

            star = QPainterPath()
            r = sp.size
            star.moveTo(QPointF(sp.x, sp.y - r))
            star.lineTo(QPointF(sp.x + r * 0.32, sp.y - r * 0.32))
            star.lineTo(QPointF(sp.x + r, sp.y))
            star.lineTo(QPointF(sp.x + r * 0.32, sp.y + r * 0.32))
            star.lineTo(QPointF(sp.x, sp.y + r))
            star.lineTo(QPointF(sp.x - r * 0.32, sp.y + r * 0.32))
            star.lineTo(QPointF(sp.x - r, sp.y))
            star.lineTo(QPointF(sp.x - r * 0.32, sp.y - r * 0.32))
            star.closeSubpath()
            painter.setBrush(QColor(255, 240, 165, int(235 * a)))
            painter.drawPath(star)

        if self.active:
            p = clamp(self.elapsed / self.FLIGHT_DURATION, 0.0, 1.0)
            edge_fade = min(clamp(p / 0.12, 0.0, 1.0), clamp((1.0 - p) / 0.12, 0.0, 1.0))
            alpha = edge_fade * clamp(0.72 + glow_mult * 0.25, 0.45, 0.96)
            if alpha > 0.02:
                self._paint_sleigh_and_reindeer(painter, self.sleigh_x, self.sleigh_y, alpha)

        painter.restore()

    def _paint_sleigh_and_reindeer(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        alpha: float,
    ) -> None:
        painter.save()
        painter.translate(cx, cy)

        # Warm moonlight/golden aura behind sleigh team
        aura = QRadialGradient(QPointF(22.0, 0.0), 86.0)
        aura.setColorAt(0.0, QColor(255, 224, 138, int(52 * alpha)))
        aura.setColorAt(0.55, QColor(255, 198, 92, int(22 * alpha)))
        aura.setColorAt(1.0, QColor(255, 190, 80, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(aura)
        painter.drawEllipse(QPointF(22.0, 0.0), 86.0, 32.0)

        # Reins connecting sleigh to 3 reindeer
        rein_pen = QPen(QColor(255, 226, 148, int(155 * alpha)), 1.0)
        painter.setPen(rein_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        reins = QPainterPath()
        reins.moveTo(QPointF(-2.0, -3.0))
        reins.quadTo(QPointF(30.0, 4.0), QPointF(88.0, -6.0))
        painter.drawPath(reins)

        # Sleigh runner
        runner_pen = QPen(QColor(255, 218, 128, int(235 * alpha)), 1.65)
        runner_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(runner_pen)
        runner = QPainterPath()
        runner.moveTo(QPointF(-46.0, 10.0))
        runner.lineTo(QPointF(-4.0, 10.0))
        runner.cubicTo(QPointF(4.0, 10.0), QPointF(8.0, 4.0), QPointF(3.0, 1.0))
        painter.drawPath(runner)
        painter.drawLine(QPointF(-38.0, 6.0), QPointF(-38.0, 10.0))
        painter.drawLine(QPointF(-14.0, 6.0), QPointF(-14.0, 10.0))

        # Sleigh silhouette + gift sack + Santa cap silhouette
        sleigh_col = QColor(255, 226, 146, int(235 * alpha))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(sleigh_col)
        body = QPainterPath()
        body.moveTo(QPointF(-44.0, -4.0))
        body.cubicTo(QPointF(-38.0, -10.0), QPointF(-28.0, -4.0), QPointF(-18.0, 0.0))
        body.lineTo(QPointF(-4.0, -2.0))
        body.lineTo(QPointF(-6.0, 7.0))
        body.lineTo(QPointF(-42.0, 7.0))
        body.closeSubpath()
        painter.drawPath(body)

        # Cozy sack & driver head
        painter.setBrush(QColor(244, 198, 98, int(225 * alpha)))
        painter.drawEllipse(QPointF(-33.0, -3.0), 6.5, 5.2)
        painter.setBrush(sleigh_col)
        painter.drawEllipse(QPointF(-16.0, -5.5), 4.2, 4.2)

        # 3 Reindeer striding ahead
        phase_base = self.elapsed * 7.2
        for idx, (dx, dy) in enumerate(((26.0, -2.0), (56.0, -4.0), (88.0, -6.5))):
            stride = math.sin(phase_base - idx * 0.9)
            self._paint_reindeer(painter, dx, dy + stride * 1.4, stride, alpha, is_leader=(idx == 2))

        painter.restore()

    @staticmethod
    def _paint_reindeer(
        painter: QPainter,
        cx: float,
        cy: float,
        stride: float,
        alpha: float,
        is_leader: bool = False,
    ) -> None:
        painter.save()
        painter.translate(cx, cy)
        col = QColor(255, 230, 158, int(235 * alpha))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)

        # Torso & neck/head silhouette
        painter.drawEllipse(QPointF(0.0, 0.0), 8.2, 3.6)
        head = QPainterPath()
        head.moveTo(QPointF(5.5, -1.5))
        head.lineTo(QPointF(9.5, -7.2))
        head.lineTo(QPointF(13.2, -6.2))
        head.lineTo(QPointF(12.2, -3.8))
        head.lineTo(QPointF(8.2, 0.5))
        head.closeSubpath()
        painter.drawPath(head)

        # Antlers & legs
        leg_pen = QPen(col, 1.2)
        leg_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(leg_pen)
        painter.drawLine(QPointF(9.5, -7.0), QPointF(8.0, -11.5))
        painter.drawLine(QPointF(9.5, -7.0), QPointF(11.4, -10.8))

        fl_dx = 4.2 + stride * 3.0
        bl_dx = -4.2 - stride * 3.0
        painter.drawLine(QPointF(4.8, 2.5), QPointF(fl_dx, 8.0 - stride * 1.5))
        painter.drawLine(QPointF(-5.0, 2.5), QPointF(bl_dx, 8.0 + stride * 1.5))

        if is_leader:
            nose_glow = QRadialGradient(QPointF(13.4, -5.2), 5.5)
            nose_glow.setColorAt(0.0, QColor(255, 96, 106, int(230 * alpha)))
            nose_glow.setColorAt(1.0, QColor(255, 80, 96, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(nose_glow)
            painter.drawEllipse(QPointF(13.4, -5.2), 5.5, 5.5)
            painter.setBrush(QColor(255, 110, 118, int(250 * alpha)))
            painter.drawEllipse(QPointF(13.4, -5.2), 1.7, 1.7)

        painter.restore()


@dataclass(slots=True)
class _FrostMistParticle:
    x: float
    y: float
    vx: float
    vy: float
    size: float
    life: float
    max_life: float


@dataclass(slots=True)
class _FrostCluster:
    corner: str
    growth: float
    branches: list[tuple[float, float, list[tuple[float, float]]]]


class CornerFrostEffect:
    """Delicate translucent crystalline frost in screen corners after idle, melting smoothly under cursor."""

    MELT_RADIUS: float = 95.0
    MAX_ALPHA: float = 0.36

    def __init__(self, enabled: bool = True, idle_delay: float = 60.0, seed: int | None = None) -> None:
        self.enabled: bool = bool(enabled)
        self._idle_delay: float = max(0.5, float(idle_delay))
        self._idle_seconds: float = 0.0
        self._rng = random.Random(seed if seed is not None else 1225)
        self._prev_cursor: tuple[float, float] | None = None
        self._power_save: bool = False
        self._mist: list[_FrostMistParticle] = []
        self._clusters: list[_FrostCluster] = self._build_clusters()

    def _build_clusters(self) -> list[_FrostCluster]:
        corner_angles = {
            "top_left": (10.0, 80.0),
            "top_right": (100.0, 170.0),
            "bottom_left": (280.0, 350.0),
            "bottom_right": (190.0, 260.0),
        }
        clusters: list[_FrostCluster] = []
        for corner, (a_start, a_end) in corner_angles.items():
            branches: list[tuple[float, float, list[tuple[float, float]]]] = []
            count = 7
            for i in range(count):
                frac = i / max(1, count - 1)
                ang = math.radians(lerp(a_start, a_end, frac) + self._rng.uniform(-4.0, 4.0))
                length = self._rng.uniform(44.0, 86.0)
                sub_twigs = [
                    (0.38, self._rng.uniform(10.0, 18.0)),
                    (0.65, self._rng.uniform(8.0, 16.0)),
                    (0.84, self._rng.uniform(5.0, 11.0)),
                ]
                branches.append((ang, length, sub_twigs))
            clusters.append(_FrostCluster(corner=corner, growth=0.0, branches=branches))
        return clusters

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            self._idle_seconds = 0.0
            for cl in self._clusters:
                cl.growth = 0.0
            self._mist.clear()

    def set_idle_delay(self, seconds: float) -> None:
        self._idle_delay = max(0.2, float(seconds))

    def set_power_save(self, eco: bool) -> None:
        self._power_save = bool(eco)

    @staticmethod
    def _cluster_origin(corner: str, screen_w: float, screen_h: float) -> tuple[float, float]:
        if corner == "top_left":
            return (6.0, 6.0)
        if corner == "top_right":
            return (screen_w - 6.0, 6.0)
        if corner == "bottom_left":
            return (6.0, screen_h - 6.0)
        return (screen_w - 6.0, screen_h - 6.0)

    def get_cluster_growths(self) -> dict[str, float]:
        return {cl.corner: round(cl.growth, 4) for cl in self._clusters}

    def update(
        self,
        dt: float,
        cursor_x: float,
        cursor_y: float,
        screen_width: float,
        screen_height: float,
    ) -> None:
        safe_dt = clamp(float(dt), 0.0, 0.08)

        for i in range(len(self._mist) - 1, -1, -1):
            mp = self._mist[i]
            mp.life -= safe_dt
            if mp.life <= 0.0:
                self._mist.pop(i)
                continue
            mp.vy += 18.0 * safe_dt
            mp.x += mp.vx * safe_dt
            mp.y += mp.vy * safe_dt

        if not self.enabled:
            return

        if cursor_x > -5000.0 and cursor_y > -5000.0:
            if self._prev_cursor is not None:
                dist_moved = math.hypot(cursor_x - self._prev_cursor[0], cursor_y - self._prev_cursor[1])
                if dist_moved < 4.0:
                    self._idle_seconds += safe_dt
                else:
                    self._idle_seconds = 0.0
            self._prev_cursor = (cursor_x, cursor_y)
        else:
            self._idle_seconds += safe_dt

        can_grow = (not self._power_save) and (self._idle_seconds >= self._idle_delay)
        for cl in self._clusters:
            ox, oy = self._cluster_origin(cl.corner, screen_width, screen_height)
            # Melt zone center shifted slightly inward into corner crystal body
            inward_x = ox + (34.0 if "left" in cl.corner else -34.0)
            inward_y = oy + (34.0 if "top" in cl.corner else -34.0)
            dist = math.hypot(cursor_x - inward_x, cursor_y - inward_y) if cursor_x > -5000.0 else 9999.0

            if dist <= self.MELT_RADIUS:
                if cl.growth > 0.12 and len(self._mist) < 28:
                    for _ in range(2):
                        life = self._rng.uniform(0.35, 0.65)
                        self._mist.append(
                            _FrostMistParticle(
                                x=cursor_x + self._rng.uniform(-16.0, 16.0),
                                y=cursor_y + self._rng.uniform(-16.0, 16.0),
                                vx=self._rng.uniform(-14.0, 14.0),
                                vy=self._rng.uniform(12.0, 32.0),
                                size=self._rng.uniform(1.8, 3.4),
                                life=life,
                                max_life=life,
                            )
                        )
                cl.growth = max(0.0, cl.growth - safe_dt / 0.35)
            elif can_grow:
                cl.growth = min(1.0, cl.growth + safe_dt / 8.0)
            elif self._power_save:
                cl.growth = max(0.0, cl.growth - safe_dt / 2.5)

    def paint(self, painter: QPainter, screen_width: float, screen_height: float) -> None:
        has_frost = any(cl.growth > 0.02 for cl in self._clusters)
        if not has_frost and not self._mist:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        for cl in self._clusters:
            g = clamp(cl.growth, 0.0, 1.0)
            if g <= 0.02:
                continue
            ox, oy = self._cluster_origin(cl.corner, screen_width, screen_height)
            a = self.MAX_ALPHA * ease_out_cubic(g)

            # Soft icy corner glaze
            inward_x = ox + (22.0 if "left" in cl.corner else -22.0)
            inward_y = oy + (22.0 if "top" in cl.corner else -22.0)
            glaze = QRadialGradient(QPointF(inward_x, inward_y), 78.0 * g + 16.0)
            glaze.setColorAt(0.0, QColor(210, 236, 255, int(68 * a / self.MAX_ALPHA)))
            glaze.setColorAt(1.0, QColor(198, 228, 255, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glaze)
            painter.drawEllipse(QPointF(inward_x, inward_y), 78.0 * g + 16.0, 78.0 * g + 16.0)

            stem_pen = QPen(QColor(228, 246, 255, int(235 * a)), 1.25)
            stem_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            twig_pen = QPen(QColor(245, 252, 255, int(195 * a)), 0.9)
            twig_pen.setCapStyle(Qt.PenCapStyle.RoundCap)

            for ang, length, twigs in cl.branches:
                cur_len = length * (0.25 + 0.75 * g)
                ex = ox + math.cos(ang) * cur_len
                ey = oy + math.sin(ang) * cur_len
                painter.setPen(stem_pen)
                painter.drawLine(QPointF(ox, oy), QPointF(ex, ey))

                painter.setPen(twig_pen)
                for frac, tlen in twigs:
                    if g < frac * 0.75:
                        continue
                    bx = ox + math.cos(ang) * (cur_len * frac)
                    by = oy + math.sin(ang) * (cur_len * frac)
                    tl = tlen * clamp((g - frac * 0.4) / 0.6, 0.2, 1.0)
                    for side in (-1.0, 1.0):
                        ta = ang + side * math.radians(42.0)
                        painter.drawLine(
                            QPointF(bx, by),
                            QPointF(bx + math.cos(ta) * tl, by + math.sin(ta) * tl),
                        )

        for mp in self._mist:
            frac = clamp(mp.life / mp.max_life, 0.0, 1.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(225, 244, 255, int(125 * frac)))
            painter.drawEllipse(QPointF(mp.x, mp.y), mp.size, mp.size)

        painter.restore()
