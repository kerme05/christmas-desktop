"""Window-linked snow heightmap accumulation, drag inertia shedding, and shatter/splash physics."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Callable

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

TASKBAR_SURFACE_ID = -1
SAMPLE_STEP = 5.0
MAX_SNOW_HEIGHT = 15.0
MAX_TASKBAR_SNOW_HEIGHT = 21.0
MIN_SURFACE_Y = 8.0
GRAVITY = 880.0
DRAG_SPEED_THRESHOLD = 180.0
DRAG_ACCEL_THRESHOLD = 4200.0
DRAG_ACCEL_MIN_SPEED = 115.0
MIN_SHATTER_SNOW_AREA = 55.0
MIN_SHATTER_PEAK_HEIGHT = 1.4
MAX_CLUMPS = 220
MAX_SPRAY = 380
MOUSE_SWEEP_SPEED_THRESHOLD = 320.0
MOUSE_SWEEP_RADIUS = 32.0
MOUSE_SWEEP_COOLDOWN = 0.045
DEFAULT_ICICLE_STILL_THRESHOLD = 35.0
MAX_FALLING_ICICLES = 40
MAX_ICE_SHARDS = 160


@dataclass(slots=True)
class SurfaceInput:
    """Logical screen coordinates and unoccluded top-edge spans of a tracked surface."""

    surface_id: int
    x_left: float
    x_right: float
    y_top: float
    visible_spans: list[tuple[float, float]]
    is_static: bool = False


def build_clump_polygon(width: float, height: float, rng: random.Random) -> list[tuple[float, float]]:
    """Generate 8-10 control points forming an organic plump snow clump."""
    hw = max(3.5, width * 0.5)
    hh = max(2.2, height * 0.5)
    pts = [
        (-hw * rng.uniform(0.86, 1.02), hh * rng.uniform(0.30, 0.72)),
        (-hw * rng.uniform(0.95, 1.12), -hh * rng.uniform(0.05, 0.35)),
        (-hw * rng.uniform(0.45, 0.72), -hh * rng.uniform(0.75, 1.08)),
        (0.0, -hh * rng.uniform(0.85, 1.15)),
        (hw * rng.uniform(0.45, 0.72), -hh * rng.uniform(0.72, 1.06)),
        (hw * rng.uniform(0.95, 1.12), -hh * rng.uniform(0.05, 0.35)),
        (hw * rng.uniform(0.86, 1.02), hh * rng.uniform(0.30, 0.72)),
        (hw * rng.uniform(0.32, 0.55), hh * rng.uniform(0.65, 0.96)),
        (-hw * rng.uniform(0.32, 0.55), hh * rng.uniform(0.65, 0.96)),
    ]
    return pts


@dataclass(slots=True)
class SnowClump:
    """Rigid-like irregular snow chunk falling under gravity and wind."""

    x: float
    y: float
    vx: float
    vy: float
    width: float
    height: float
    angle: float
    rot_speed: float
    delay: float
    spawn_y: float
    source_id: int
    local_points: list[tuple[float, float]]


@dataclass(slots=True)
class SnowSprayParticle:
    """Small sparkling snow particle ejected during fast drag or impact splash."""

    x: float
    y: float
    vx: float
    vy: float
    radius: float
    life: float
    max_life: float
    initial_alpha: float


@dataclass(slots=True)
class WindowIcicle:
    """Translucent ice-blue icicle slowly growing under a stationary window edge."""

    anchor_side: str  # "left" | "right"
    inset: float
    length: float
    target_length: float
    base_width: float
    growth_rate: float
    shimmer_phase: float

    def world_x(self, x_left: float, x_right: float) -> float:
        return (x_right - self.inset) if self.anchor_side == "right" else (x_left + self.inset)


@dataclass(slots=True)
class FallingIcicle:
    """Detached icicle plummeting with slight rotation after window move/minimize."""

    x: float
    y: float
    vx: float
    vy: float
    length: float
    base_width: float
    angle: float
    rot_speed: float
    spawn_y: float
    source_id: int


@dataclass(slots=True)
class IceShardParticle:
    """Crisp crystalline ice shard produced when a falling icicle shatters on impact."""

    x: float
    y: float
    vx: float
    vy: float
    size: float
    angle: float
    rot_speed: float
    life: float
    max_life: float


def draw_icicle_shape(
    painter: QPainter,
    x: float,
    y_top: float,
    length: float,
    base_width: float,
    alpha_scale: float = 1.0,
    shimmer: float = 0.0,
) -> None:
    """Render a slender translucent glacial-blue icicle with a crisp white left specular facet."""
    if length < 1.0 or base_width < 1.0 or alpha_scale <= 0.02:
        return
    hw = base_width * 0.5
    tip_y = y_top + length

    path = QPainterPath()
    path.moveTo(QPointF(x - hw, y_top))
    path.cubicTo(
        QPointF(x + hw * 0.35, y_top - 0.6),
        QPointF(x + hw * 0.70, y_top - 0.3),
        QPointF(x + hw, y_top),
    )
    path.cubicTo(
        QPointF(x + hw * 0.78, y_top + length * 0.32),
        QPointF(x + hw * 0.36, y_top + length * 0.72),
        QPointF(x + 0.35, tip_y),
    )
    path.quadTo(QPointF(x, tip_y + 0.6), QPointF(x - 0.35, tip_y))
    path.cubicTo(
        QPointF(x - hw * 0.36, y_top + length * 0.72),
        QPointF(x - hw * 0.78, y_top + length * 0.32),
        QPointF(x - hw, y_top),
    )
    path.closeSubpath()

    grad = QLinearGradient(QPointF(x, y_top), QPointF(x, tip_y))
    grad.setColorAt(0.0, QColor(238, 249, 255, int(min(255, (218 + 18 * shimmer) * alpha_scale))))
    grad.setColorAt(0.45, QColor(178, 222, 252, int(min(255, 188 * alpha_scale))))
    grad.setColorAt(0.85, QColor(215, 242, 255, int(min(255, 138 * alpha_scale))))
    grad.setColorAt(1.0, QColor(242, 252, 255, int(min(255, 96 * alpha_scale))))

    painter.setPen(QPen(QColor(145, 200, 240, int(118 * alpha_scale)), 0.7))
    painter.setBrush(grad)
    painter.drawPath(path)

    spec_pen = QPen(QColor(255, 255, 255, int(min(255, (175 + 45 * shimmer) * alpha_scale))), 0.95)
    spec_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(spec_pen)
    painter.drawLine(
        QPointF(x - hw * 0.42, y_top + min(1.5, length * 0.12)),
        QPointF(x - hw * 0.12, y_top + length * 0.72),
    )


@dataclass(slots=True)
class SnowPile:
    """1D smoothed heightmap tracking snow accumulation along one surface's top edge."""

    surface_id: int
    x_left: float
    x_right: float
    y_top: float
    visible_spans: list[tuple[float, float]]
    is_static: bool = False
    heights: list[float] = field(default_factory=list)
    baseline_heights: list[float] | None = None
    vx: float = 0.0
    vy: float = 0.0
    prev_vx: float = 0.0
    prev_vy: float = 0.0
    initialized: bool = True
    phase_seed: float = 0.0
    still_time: float = 0.0
    icicles: list[WindowIcicle] = field(default_factory=list)
    icicles_spawned: bool = False
    _last_sweep_time: float = -10.0
    _cached_pm: QPixmap | None = None
    _cache_key: tuple[object, ...] | None = None
    _cache_age: float = 0.0
    _cache_dirty: bool = True

    def max_height(self) -> float:
        return MAX_TASKBAR_SNOW_HEIGHT if self.is_static else MAX_SNOW_HEIGHT

    def __post_init__(self) -> None:
        if not self.heights:
            n = self._target_bin_count(self.x_right - self.x_left)
            self.heights = [0.0] * n

    @staticmethod
    def _target_bin_count(width: float) -> int:
        return max(2, math.ceil(max(1.0, width) / SAMPLE_STEP) + 1)

    def step_size(self) -> float:
        n = len(self.heights)
        return max(1.0, self.x_right - self.x_left) / max(1, n - 1)

    def resize_bounds(self, new_left: float, new_right: float, new_y: float) -> None:
        """Update top-edge position and linearly resample heightmap if width changed."""
        old_w = max(1.0, self.x_right - self.x_left)
        new_w = max(1.0, new_right - new_left)
        if abs(new_w - old_w) > 2.0 and self.heights:
            old_n = len(self.heights)
            new_n = self._target_bin_count(new_w)
            if new_n != old_n:
                resampled: list[float] = []
                for j in range(new_n):
                    pos = (j / max(1, new_n - 1)) * (old_n - 1)
                    i0 = min(old_n - 1, int(math.floor(pos)))
                    i1 = min(old_n - 1, i0 + 1)
                    frac = pos - i0
                    resampled.append(self.heights[i0] * (1.0 - frac) + self.heights[i1] * frac)
                self.heights = resampled

        self.x_left = new_left
        self.x_right = new_right
        self.y_top = new_y
        if abs(new_w - old_w) > 2.0:
            self._cache_dirty = True

    def _is_x_visible(self, x: float) -> bool:
        for s1, s2 in self.visible_spans:
            if s1 - 0.5 <= x <= s2 + 0.5:
                return True
        return False

    def _apply_corner_taper(self) -> None:
        if self.is_static or len(self.heights) < 6:
            return
        self.heights[0] = 0.0
        self.heights[1] = min(self.heights[1], MAX_SNOW_HEIGHT * 0.45)
        self.heights[2] = min(self.heights[2], MAX_SNOW_HEIGHT * 0.85)
        self.heights[-1] = 0.0
        self.heights[-2] = min(self.heights[-2], MAX_SNOW_HEIGHT * 0.45)
        self.heights[-3] = min(self.heights[-3], MAX_SNOW_HEIGHT * 0.85)

    def deposit_gaussian(self, x_world: float, amount: float, radius_px: float) -> None:
        """Deposit a soft Gaussian mound of snow centered at `x_world`."""
        if not self.visible_spans or not self.heights:
            return
        max_h = self.max_height()
        step = self.step_size()
        n = len(self.heights)
        rad = max(2.0, radius_px)
        i_start = max(0, int(math.floor((x_world - rad - self.x_left) / step)))
        i_end = min(n - 1, int(math.ceil((x_world + rad - self.x_left) / step)))

        for i in range(i_start, i_end + 1):
            bx = self.x_left + i * step
            if not self._is_x_visible(bx):
                continue
            d = (bx - x_world) / rad
            gain = amount * math.exp(-2.6 * d * d)
            if gain > 0.001:
                self.heights[i] = min(max_h, self.heights[i] + gain)

        self._apply_corner_taper()
        self._cache_dirty = True

    def ambient_dust(self, dt: float) -> None:
        """Slowly dust visible spans with gentle multi-sine thickness modulation."""
        if not self.visible_spans or not self.heights:
            return
        max_h = self.max_height()
        step = self.step_size()
        base_rate = 0.14 if self.is_static else 0.56
        base = self.baseline_heights if (self.is_static and self.baseline_heights is not None and len(self.baseline_heights) == len(self.heights)) else None

        for i, h in enumerate(self.heights):
            cap = min(max_h * 0.95, base[i] + 4.5) if base is not None else (max_h * 0.92)
            if h >= cap:
                continue
            bx = self.x_left + i * step
            if not self._is_x_visible(bx):
                continue
            wave = 0.65 + 0.35 * math.sin(bx * 0.031 + self.phase_seed) * math.cos(
                bx * 0.013 - self.phase_seed * 0.7
            )
            self.heights[i] = min(cap, h + base_rate * wave * dt)

        self._apply_corner_taper()

    def relax_smooth(self, dt: float) -> None:
        """Apply neighbor diffusion so snow forms smooth, organic drifts without erasing taskbar hills."""
        n = len(self.heights)
        if n < 3:
            return
        max_h = self.max_height()
        alpha = min(0.32, 6.5 * dt)
        src = self.heights
        if self.is_static and self.baseline_heights is not None and len(self.baseline_heights) == n:
            base = self.baseline_heights
            deltas = [max(0.0, src[i] - base[i]) for i in range(n)]
            dst = src.copy()
            for i in range(1, n - 1):
                avg_d = 0.5 * (deltas[i - 1] + deltas[i + 1])
                new_d = max(0.0, deltas[i] + alpha * (avg_d - deltas[i]))
                dst[i] = min(max_h, max(base[i], base[i] + new_d))
            self.heights = dst
        else:
            dst = src.copy()
            for i in range(1, n - 1):
                avg = 0.5 * (src[i - 1] + src[i + 1])
                dst[i] = min(max_h, max(0.0, src[i] + alpha * (avg - src[i])))
            self.heights = dst
            self._apply_corner_taper()
        self._cache_age += dt
        if self._cache_age >= 0.22:
            self._cache_dirty = True

    def visible_snow_metrics(self) -> tuple[float, float]:
        """Return `(visible_area, visible_peak_height)` across currently visible spans."""
        if not self.visible_spans or not self.heights:
            return (0.0, 0.0)
        step = self.step_size()
        area = 0.0
        peak = 0.0
        for i, h in enumerate(self.heights):
            if h <= 0.0:
                continue
            bx = self.x_left + i * step
            if self._is_x_visible(bx):
                area += h * step
                if h > peak:
                    peak = h
        return (area, peak)


class SnowPhysicsEngine:
    """Manages window-linked heightmaps, drag shedding, minimize shatter, and splash physics."""

    def __init__(
        self,
        screen_height: float = 1080.0,
        seed: int | None = None,
        icicle_still_threshold: float = DEFAULT_ICICLE_STILL_THRESHOLD,
    ) -> None:
        self.screen_height = max(100.0, float(screen_height))
        self.icicle_still_threshold = max(0.5, float(icicle_still_threshold))
        self._rng = random.Random(seed)
        self.piles: dict[int, SnowPile] = {}
        self.clumps: list[SnowClump] = []
        self.spray: list[SnowSprayParticle] = []
        self.falling_icicles: list[FallingIcicle] = []
        self.ice_shards: list[IceShardParticle] = []

        self.window_snow_enabled: bool = True
        self.taskbar_snow_enabled: bool = True
        self.window_icicles_enabled: bool = True
        self.mouse_sweep_enabled: bool = True
        self.snow_paused: bool = False
        self.snow_rate_scale: float = 1.0

        self._support_anchors: list[tuple[float, float, float]] = []
        self._rounded_anchors: list[tuple[float, float, float]] = []
        self._taskbar_cleared: bool = False
        self._last_taskbar_y: float = max(100.0, float(screen_height) - 48.0)
        self._time: float = 0.0

        # Telemetry counters for debugging & verification.
        self.drag_shed_events: int = 0
        self.total_drag_shed_clumps: int = 0
        self.shatter_events: int = 0
        self.last_shatter_clump_count: int = 0
        self.impact_splash_events: int = 0
        self.taskbar_impact_events: int = 0
        self.mouse_sweep_events: int = 0
        self.mouse_sweep_particles: int = 0
        self.icicle_grow_count: int = 0
        self.icicle_detach_events: int = 0
        self.icicle_shatter_events: int = 0

    def set_screen_height(self, screen_height: float) -> None:
        self.screen_height = max(100.0, float(screen_height))

    def _build_taskbar_baseline(self, tb: SnowPile) -> list[float]:
        """Generate an undulating 8-18px snow baseline with extra cradle mounds under anchors."""
        step = tb.step_size()
        out: list[float] = []
        for idx in range(len(tb.heights)):
            bx = tb.x_left + idx * step
            h = (
                11.8
                + 3.1 * math.sin(bx * 0.0047 + 0.4)
                + 2.1 * math.sin(bx * 0.0113 + 2.1)
                + 1.15 * math.cos(bx * 0.0217 - 0.8)
                + 0.55 * math.sin(bx * 0.0389 + 1.5)
            )
            for ax, arad, aboost in self._support_anchors:
                d = (bx - ax) / max(12.0, arad)
                if abs(d) < 2.6:
                    h += aboost * math.exp(-1.9 * d * d)
            out.append(max(8.0, min(18.4, h)))
        return out

    def _seed_taskbar_baseline(self, tb: SnowPile) -> None:
        base = self._build_taskbar_baseline(tb)
        tb.baseline_heights = base
        tb.heights = base.copy()
        tb._cache_dirty = True

    def set_taskbar_support_anchors(self, anchors: list[tuple[float, float, float]]) -> None:
        """Update tree/snowman support positions that gently raise taskbar snow cradles underneath."""
        rounded = [(round(float(x), 1), round(float(r), 1), round(float(b), 1)) for x, r, b in anchors]
        if rounded == self._rounded_anchors:
            return
        self._rounded_anchors = rounded
        self._support_anchors = [(float(x), float(r), float(b)) for x, r, b in anchors]
        tb = self.piles.get(TASKBAR_SURFACE_ID)
        if tb is not None and not self._taskbar_cleared:
            old_base = tb.baseline_heights or [0.0] * len(tb.heights)
            new_base = self._build_taskbar_baseline(tb)
            if len(old_base) == len(tb.heights):
                for i in range(len(tb.heights)):
                    excess = max(0.0, tb.heights[i] - old_base[i])
                    tb.heights[i] = min(MAX_TASKBAR_SNOW_HEIGHT, new_base[i] + excess)
            else:
                tb.heights = new_base.copy()
            tb.baseline_heights = new_base
            tb._cache_dirty = True

    def set_window_snow_enabled(self, enabled: bool) -> None:
        new_val = bool(enabled)
        self.window_snow_enabled = new_val
        if not new_val:
            for sid in [k for k in self.piles if k != TASKBAR_SURFACE_ID]:
                self.piles.pop(sid, None)

    def set_taskbar_snow_enabled(self, enabled: bool) -> None:
        new_val = bool(enabled)
        self.taskbar_snow_enabled = new_val
        tb = self.piles.get(TASKBAR_SURFACE_ID)
        if tb is not None:
            if new_val:
                if max(tb.heights, default=0.0) < 0.5 or self._taskbar_cleared:
                    self._taskbar_cleared = False
                    self._seed_taskbar_baseline(tb)
                tb._cache_dirty = True
            else:
                tb.visible_spans = []

    def set_window_icicles_enabled(self, enabled: bool) -> None:
        new_val = bool(enabled)
        self.window_icicles_enabled = new_val
        if not new_val:
            for pile in self.piles.values():
                pile.icicles.clear()
                pile.icicles_spawned = False
                pile.still_time = 0.0

    def set_mouse_sweep_enabled(self, enabled: bool) -> None:
        self.mouse_sweep_enabled = bool(enabled)

    def set_snow_paused(self, paused: bool) -> None:
        self.snow_paused = bool(paused)

    def set_snow_intensity(self, intensity: str) -> None:
        rate_map = {"light": 0.60, "medium": 1.0, "heavy": 1.35, "blizzard": 1.75}
        self.snow_rate_scale = rate_map.get(intensity, 1.0)

    def clear_all_snow(self) -> None:
        """Remove all accumulated snow drifts, icicles, clumps, and spray particles immediately."""
        self._taskbar_cleared = True
        for pile in self.piles.values():
            pile.heights = [0.0] * len(pile.heights)
            pile.baseline_heights = None
            pile.icicles.clear()
            pile.still_time = 0.0
            pile.icicles_spawned = False
            pile._cache_dirty = True
        self.clumps.clear()
        self.spray.clear()
        self.falling_icicles.clear()
        self.ice_shards.clear()

    def sync_surfaces(
        self,
        surfaces: list[SurfaceInput],
        taskbar_surface: SurfaceInput | None,
        vanished_checker: Callable[[int], bool],
        dt: float,
    ) -> None:
        """Synchronize heightmaps with active windows, handle drag shedding & vanish shatter."""
        safe_dt = min(0.05, max(0.004, float(dt)))

        if taskbar_surface is not None:
            self._last_taskbar_y = taskbar_surface.y_top

        if taskbar_surface is not None and self.taskbar_snow_enabled:
            tb = self.piles.get(TASKBAR_SURFACE_ID)
            if tb is None:
                tb = SnowPile(
                    surface_id=TASKBAR_SURFACE_ID,
                    x_left=taskbar_surface.x_left,
                    x_right=taskbar_surface.x_right,
                    y_top=taskbar_surface.y_top,
                    visible_spans=list(taskbar_surface.visible_spans),
                    is_static=True,
                    phase_seed=0.75,
                )
                if not self._taskbar_cleared:
                    self._seed_taskbar_baseline(tb)
                self.piles[TASKBAR_SURFACE_ID] = tb
            else:
                prev_len = len(tb.heights)
                tb.resize_bounds(taskbar_surface.x_left, taskbar_surface.x_right, taskbar_surface.y_top)
                tb.visible_spans = list(taskbar_surface.visible_spans)
                if not self._taskbar_cleared and (tb.baseline_heights is None or len(tb.heights) != prev_len):
                    tb.baseline_heights = self._build_taskbar_baseline(tb)
                    if len(tb.heights) != prev_len:
                        tb.heights = tb.baseline_heights.copy()
                    tb._cache_dirty = True
        elif taskbar_surface is None:
            self.piles.pop(TASKBAR_SURFACE_ID, None)
        else:
            tb = self.piles.get(TASKBAR_SURFACE_ID)
            if tb is not None:
                tb.visible_spans = []

        incoming_map: dict[int, SurfaceInput] = {}
        if self.window_snow_enabled:
            for s in surfaces:
                if s.surface_id != TASKBAR_SURFACE_ID and s.y_top >= MIN_SURFACE_Y and (s.x_right - s.x_left) > 8.0:
                    incoming_map[s.surface_id] = s

        for sid in list(self.piles.keys()):
            if sid == TASKBAR_SURFACE_ID:
                continue
            if not self.window_snow_enabled:
                self.piles.pop(sid, None)
                continue
            if sid not in incoming_map:
                pile = self.piles[sid]
                if vanished_checker(sid):
                    self._detach_pile_icicles(pile, 0.0, 0.0)
                    area, peak = pile.visible_snow_metrics()
                    if area >= MIN_SHATTER_SNOW_AREA and peak >= MIN_SHATTER_PEAK_HEIGHT:
                        self._shatter_pile_into_clumps(pile)
                    self.piles.pop(sid, None)
                else:
                    # Window is still open (e.g., maximized to y=0 or dragged above top); hide without shattering.
                    if pile.icicles:
                        self._detach_pile_icicles(pile, 0.0, 0.0)
                    pile.visible_spans = []
                    pile.still_time = 0.0
                    pile.icicles_spawned = False

        for sid, surf in incoming_map.items():
            pile = self.piles.get(sid)
            if pile is None:
                self.piles[sid] = SnowPile(
                    surface_id=sid,
                    x_left=surf.x_left,
                    x_right=surf.x_right,
                    y_top=surf.y_top,
                    visible_spans=list(surf.visible_spans),
                    is_static=False,
                    phase_seed=self._rng.uniform(0.0, math.tau),
                )
                continue

            dx = surf.x_left - pile.x_left
            dy = surf.y_top - pile.y_top
            width_delta = abs((surf.x_right - surf.x_left) - (pile.x_right - pile.x_left))

            if math.hypot(dx, dy) > 900.0:
                # Ignore abrupt restore/teleport jumps without false shedding.
                pile.vx = 0.0
                pile.vy = 0.0
                pile.prev_vx = 0.0
                pile.prev_vy = 0.0
                pile.still_time = 0.0
                pile.icicles_spawned = False
                if pile.icicles:
                    self._detach_pile_icicles(pile, 0.0, 0.0)
                pile.resize_bounds(surf.x_left, surf.x_right, surf.y_top)
                pile.visible_spans = list(surf.visible_spans)
                continue

            inst_vx = dx / safe_dt
            inst_vy = dy / safe_dt
            vx = 0.55 * pile.vx + 0.45 * inst_vx
            vy = 0.55 * pile.vy + 0.45 * inst_vy
            speed = math.hypot(vx, vy)
            accel = math.hypot(vx - pile.vx, vy - pile.vy) / safe_dt

            moved_or_resized = math.hypot(dx, dy) > 2.0 or width_delta > 3.0
            pile.resize_bounds(surf.x_left, surf.x_right, surf.y_top)
            pile.visible_spans = list(surf.visible_spans)

            if moved_or_resized:
                pile.still_time = 0.0
                pile.icicles_spawned = False
                if pile.icicles:
                    self._detach_pile_icicles(pile, vx, vy)
            elif self.window_icicles_enabled and pile.visible_spans:
                _, peak_h = pile.visible_snow_metrics()
                if peak_h >= 1.8:
                    pile.still_time += safe_dt
                if pile.still_time >= self.icicle_still_threshold:
                    if not pile.icicles_spawned:
                        self._spawn_window_icicles(pile)
                        pile.icicles_spawned = True
                    else:
                        surviving_icicles: list[WindowIcicle] = []
                        for ic in pile.icicles:
                            wx = ic.world_x(pile.x_left, pile.x_right)
                            if pile._is_x_visible(wx):
                                ic.length = min(ic.target_length, ic.length + ic.growth_rate * safe_dt)
                                surviving_icicles.append(ic)
                        pile.icicles = surviving_icicles

            if (speed >= DRAG_SPEED_THRESHOLD or (accel >= DRAG_ACCEL_THRESHOLD and speed >= DRAG_ACCEL_MIN_SPEED)) and (
                pile.visible_snow_metrics()[1] >= 1.2
            ):
                self._shed_snow_on_drag(pile, vx, vy, speed, accel, safe_dt)

            pile.prev_vx = pile.vx
            pile.prev_vy = pile.vy
            pile.vx = vx
            pile.vy = vy

        for sid, pile in self.piles.items():
            if sid == TASKBAR_SURFACE_ID and not self.taskbar_snow_enabled:
                continue
            if sid != TASKBAR_SURFACE_ID and not self.window_snow_enabled:
                continue
            if pile.visible_spans:
                if not self.snow_paused:
                    pile.ambient_dust(safe_dt * self.snow_rate_scale)
                pile.relax_smooth(safe_dt)

    def _shed_snow_on_drag(
        self,
        pile: SnowPile,
        vx: float,
        vy: float,
        speed: float,
        accel: float,
        dt: float,
    ) -> None:
        intensity = max(
            0.0,
            min(1.0, max((speed - DRAG_SPEED_THRESHOLD) / 680.0, (accel - DRAG_ACCEL_THRESHOLD) / 5000.0)),
        )
        strip_rate = 1.4 + 2.8 * intensity
        strip_frac = min(0.45, strip_rate * dt)

        step = pile.step_size()
        shed_bucket = 0.0
        max_local_h = 0.0
        spawned_clumps = 0
        spawned_spray = 0
        threshold = self._rng.uniform(22.0, 50.0)

        for i, h in enumerate(pile.heights):
            if h < 1.0:
                continue
            bx = pile.x_left + i * step
            if not pile._is_x_visible(bx):
                continue

            lost = h * strip_frac
            pile.heights[i] = max(0.0, h - lost)
            shed_bucket += lost * step
            if h > max_local_h:
                max_local_h = h

            if shed_bucket >= threshold and len(self.clumps) < MAX_CLUMPS:
                cw = self._rng.uniform(10.0, 22.0)
                ch = max(3.2, min(11.0, max_local_h * self._rng.uniform(0.65, 1.05)))
                cvx = max(-520.0, min(520.0, -vx * self._rng.uniform(0.24, 0.52))) + self._rng.uniform(-55.0, 55.0)
                cvy = max(-260.0, min(180.0, -vy * self._rng.uniform(0.18, 0.42))) - self._rng.uniform(35.0, 105.0)
                self.clumps.append(
                    SnowClump(
                        x=bx,
                        y=pile.y_top - ch * 0.5,
                        vx=cvx,
                        vy=cvy,
                        width=cw,
                        height=ch,
                        angle=self._rng.uniform(-12.0, 12.0),
                        rot_speed=self._rng.uniform(-140.0, 140.0),
                        delay=0.0,
                        spawn_y=pile.y_top,
                        source_id=pile.surface_id,
                        local_points=build_clump_polygon(cw, ch, self._rng),
                    )
                )
                spawned_clumps += 1
                self.total_drag_shed_clumps += 1

                for _ in range(self._rng.randint(2, 4)):
                    if len(self.spray) >= MAX_SPRAY:
                        break
                    self.spray.append(
                        SnowSprayParticle(
                            x=bx + self._rng.uniform(-6.0, 6.0),
                            y=pile.y_top - self._rng.uniform(1.0, max(2.0, max_local_h)),
                            vx=cvx * self._rng.uniform(0.65, 1.35) + self._rng.uniform(-85.0, 85.0),
                            vy=cvy * self._rng.uniform(0.55, 1.25) - self._rng.uniform(20.0, 90.0),
                            radius=self._rng.uniform(1.6, 3.4),
                            life=self._rng.uniform(0.38, 0.78),
                            max_life=0.78,
                            initial_alpha=self._rng.uniform(195.0, 245.0),
                        )
                    )
                    spawned_spray += 1

                shed_bucket = 0.0
                max_local_h = 0.0
                threshold = self._rng.uniform(22.0, 50.0)
            elif lost > 0.35 and self._rng.random() < (0.28 + 0.35 * intensity) and len(self.spray) < MAX_SPRAY:
                svx = max(-480.0, min(480.0, -vx * self._rng.uniform(0.20, 0.48))) + self._rng.uniform(-75.0, 75.0)
                svy = max(-240.0, min(160.0, -vy * self._rng.uniform(0.12, 0.36))) - self._rng.uniform(25.0, 85.0)
                self.spray.append(
                    SnowSprayParticle(
                        x=bx,
                        y=pile.y_top - self._rng.uniform(1.0, max(2.0, h)),
                        vx=svx,
                        vy=svy,
                        radius=self._rng.uniform(1.5, 3.1),
                        life=self._rng.uniform(0.32, 0.68),
                        max_life=0.68,
                        initial_alpha=self._rng.uniform(180.0, 240.0),
                    )
                )
                spawned_spray += 1

        if spawned_clumps > 0 or spawned_spray >= 2:
            self.drag_shed_events += 1
            pile._cache_dirty = True

    def _shatter_pile_into_clumps(self, pile: SnowPile) -> None:
        """Break a vanished window's snow bar into 6-14 falling irregular snow clumps."""
        step = pile.step_size()
        snowed_spans: list[tuple[float, float]] = []

        for s1, s2 in pile.visible_spans:
            i_start = max(0, int(math.floor((s1 - pile.x_left) / step)))
            i_end = min(len(pile.heights) - 1, int(math.ceil((s2 - pile.x_left) / step)))
            cur_start: float | None = None
            cur_end: float | None = None
            for i in range(i_start, i_end + 1):
                bx = min(s2, max(s1, pile.x_left + i * step))
                if pile.heights[i] > 0.55:
                    if cur_start is None:
                        cur_start = bx
                    cur_end = bx
                else:
                    if cur_start is not None and cur_end is not None and (cur_end - cur_start) >= 6.0:
                        snowed_spans.append((cur_start, cur_end))
                    cur_start = None
                    cur_end = None
            if cur_start is not None and cur_end is not None and (cur_end - cur_start) >= 6.0:
                snowed_spans.append((cur_start, cur_end))

        if not snowed_spans:
            return

        total_w = sum(b - a for a, b in snowed_spans)
        if total_w < 12.0:
            return

        target_k = max(6, min(14, round(total_w / 70.0) + self._rng.randint(-1, 1)))

        # Allocate integer slices >= 1 to largest spans until reaching target_k.
        span_counts = [1 for _ in snowed_spans]
        if len(snowed_spans) > target_k:
            # Keep the widest spans if there are more fragments than target_k.
            snowed_spans.sort(key=lambda sp: sp[1] - sp[0], reverse=True)
            snowed_spans = snowed_spans[:target_k]
            span_counts = [1] * len(snowed_spans)
        else:
            remaining = target_k - len(snowed_spans)
            while remaining > 0:
                best_idx = max(
                    range(len(snowed_spans)),
                    key=lambda idx: (snowed_spans[idx][1] - snowed_spans[idx][0]) / span_counts[idx],
                )
                span_counts[best_idx] += 1
                remaining -= 1

        slices: list[tuple[float, float]] = []
        for (a, b), count in zip(snowed_spans, span_counts):
            if count == 1:
                slices.append((a, b))
                continue
            avg = (b - a) / count
            cuts = [a]
            for c_idx in range(1, count):
                base_c = a + c_idx * avg
                jitter = avg * 0.24 * self._rng.uniform(-1.0, 1.0)
                cuts.append(max(cuts[-1] + 4.0, min(b - (count - c_idx) * 4.0, base_c + jitter)))
            cuts.append(b)
            for c_idx in range(count):
                slices.append((cuts[c_idx], cuts[c_idx + 1]))

        created = 0
        for sx1, sx2 in slices:
            if len(self.clumps) >= MAX_CLUMPS:
                break
            cw = max(8.0, sx2 - sx1)
            i0 = max(0, int(math.floor((sx1 - pile.x_left) / step)))
            i1 = min(len(pile.heights) - 1, int(math.ceil((sx2 - pile.x_left) / step)))
            local_heights = [pile.heights[idx] for idx in range(i0, i1 + 1)]
            peak_h = max(local_heights) if local_heights else 4.0
            ch = max(3.5, min(MAX_SNOW_HEIGHT, peak_h * 0.92))

            self.clumps.append(
                SnowClump(
                    x=0.5 * (sx1 + sx2),
                    y=pile.y_top - ch * 0.45,
                    vx=self._rng.uniform(-22.0, 22.0),
                    vy=self._rng.uniform(8.0, 28.0),
                    width=cw,
                    height=ch,
                    angle=self._rng.uniform(-4.0, 4.0),
                    rot_speed=self._rng.uniform(-38.0, 38.0),
                    delay=self._rng.uniform(0.0, 0.14),
                    spawn_y=pile.y_top,
                    source_id=pile.surface_id,
                    local_points=build_clump_polygon(cw, ch, self._rng),
                )
            )
            created += 1

        if created > 0:
            self.shatter_events += 1
            self.last_shatter_clump_count = created

    def spawn_tree_shake_snow(self, points: list[tuple[float, float]]) -> int:
        """Spawn 40-60 falling snow clumps and grains sampled from non-transparent tree pixels."""
        if not points:
            return 0
        spawned = 0
        for idx, (px, py) in enumerate(points):
            if idx % 4 == 0 and len(self.clumps) < MAX_CLUMPS:
                cw = self._rng.uniform(6.5, 12.5)
                ch = self._rng.uniform(3.8, 7.2)
                self.clumps.append(
                    SnowClump(
                        x=px,
                        y=py,
                        vx=self._rng.uniform(-65.0, 65.0),
                        vy=self._rng.uniform(-45.0, 25.0),
                        width=cw,
                        height=ch,
                        angle=self._rng.uniform(-18.0, 18.0),
                        rot_speed=self._rng.uniform(-140.0, 140.0),
                        delay=self._rng.uniform(0.0, 0.14),
                        spawn_y=py,
                        source_id=-999,
                        local_points=build_clump_polygon(cw, ch, self._rng),
                    )
                )
                spawned += 1
            elif len(self.spray) < MAX_SPRAY:
                max_l = self._rng.uniform(0.65, 1.35)
                self.spray.append(
                    SnowSprayParticle(
                        x=px + self._rng.uniform(-3.0, 3.0),
                        y=py + self._rng.uniform(-3.0, 3.0),
                        vx=self._rng.uniform(-68.0, 68.0),
                        vy=self._rng.uniform(-42.0, 32.0),
                        radius=self._rng.uniform(1.6, 3.4),
                        life=max_l,
                        max_life=max_l,
                        initial_alpha=self._rng.uniform(205.0, 250.0),
                    )
                )
                spawned += 1
        return spawned

    def _pile_is_active(self, pile: SnowPile) -> bool:
        if not pile.visible_spans:
            return False
        if pile.surface_id == TASKBAR_SURFACE_ID:
            return self.taskbar_snow_enabled
        return self.window_snow_enabled

    def _spawn_window_icicles(self, pile: SnowPile) -> None:
        win_w = pile.x_right - pile.x_left
        if win_w < 80.0:
            return
        candidates: list[tuple[str, float]] = [
            ("left", self._rng.uniform(14.0, 28.0)),
            ("right", self._rng.uniform(14.0, 28.0)),
        ]
        if win_w >= 260.0:
            side = self._rng.choice(("left", "right"))
            candidates.append((side, self._rng.uniform(52.0, 90.0)))

        created: list[WindowIcicle] = []
        for side, inset in candidates:
            ic = WindowIcicle(
                anchor_side=side,
                inset=inset,
                length=0.8,
                target_length=self._rng.uniform(12.5, 22.0),
                base_width=self._rng.uniform(3.4, 5.2),
                growth_rate=self._rng.uniform(2.0, 3.0),
                shimmer_phase=self._rng.uniform(0.0, math.tau),
            )
            wx = ic.world_x(pile.x_left, pile.x_right)
            if pile._is_x_visible(wx):
                created.append(ic)
                if len(created) >= 3:
                    break
        pile.icicles = created
        self.icicle_grow_count += len(created)

    def _detach_pile_icicles(self, pile: SnowPile, win_vx: float, win_vy: float) -> None:
        if not pile.icicles:
            return
        for ic in pile.icicles:
            if ic.length < 2.2 or len(self.falling_icicles) >= MAX_FALLING_ICICLES:
                continue
            wx = ic.world_x(pile.x_left, pile.x_right)
            self.falling_icicles.append(
                FallingIcicle(
                    x=wx,
                    y=pile.y_top + ic.length * 0.5,
                    vx=max(-340.0, min(340.0, win_vx * 0.22)) + self._rng.uniform(-22.0, 22.0),
                    vy=max(-60.0, min(80.0, win_vy * 0.14)) + self._rng.uniform(18.0, 52.0),
                    length=ic.length,
                    base_width=ic.base_width,
                    angle=self._rng.uniform(-6.0, 6.0),
                    rot_speed=self._rng.uniform(-165.0, 165.0),
                    spawn_y=pile.y_top,
                    source_id=pile.surface_id,
                )
            )
            self.icicle_detach_events += 1
        pile.icicles.clear()

    def _spawn_ice_shards(self, hit_x: float, hit_y: float) -> None:
        count = self._rng.randint(4, 6)
        for _ in range(count):
            if len(self.ice_shards) >= MAX_ICE_SHARDS:
                break
            ang = self._rng.uniform(-math.pi * 0.90, -math.pi * 0.10)
            spd = self._rng.uniform(68.0, 195.0)
            max_l = self._rng.uniform(0.35, 0.72)
            self.ice_shards.append(
                IceShardParticle(
                    x=hit_x + self._rng.uniform(-5.0, 5.0),
                    y=hit_y - self._rng.uniform(1.0, 4.0),
                    vx=math.cos(ang) * spd,
                    vy=math.sin(ang) * spd,
                    size=self._rng.uniform(2.0, 4.0),
                    angle=self._rng.uniform(0.0, 360.0),
                    rot_speed=self._rng.uniform(-280.0, 280.0),
                    life=max_l,
                    max_life=max_l,
                )
            )

    def apply_mouse_sweep(
        self,
        prev_x: float,
        prev_y: float,
        curr_x: float,
        curr_y: float,
        vx: float,
        vy: float,
        now_time: float,
    ) -> int:
        """Sweep snow along a window top edge when the global cursor swipes rapidly across it."""
        if not self.mouse_sweep_enabled or not self.window_snow_enabled:
            return 0
        speed = math.hypot(vx, vy)
        if speed < MOUSE_SWEEP_SPEED_THRESHOLD:
            return 0
        if math.hypot(curr_x - prev_x, curr_y - prev_y) > 480.0:
            return 0

        total_spawned = 0
        intensity = max(0.0, min(1.0, (speed - MOUSE_SWEEP_SPEED_THRESHOLD) / 900.0))

        for sid, pile in self.piles.items():
            if sid == TASKBAR_SURFACE_ID or not pile.visible_spans or not pile.heights:
                continue
            if (now_time - pile._last_sweep_time) < MOUSE_SWEEP_COOLDOWN:
                continue

            band_y = pile.y_top - 4.0
            dy_seg = curr_y - prev_y
            if abs(dy_seg) > 1e-3:
                t = max(0.0, min(1.0, (band_y - prev_y) / dy_seg))
            else:
                t = 0.5
            hit_x = prev_x + t * (curr_x - prev_x)
            seg_y = prev_y + t * dy_seg
            if abs(seg_y - band_y) > 22.0:
                continue

            near_visible = any(
                (s1 - MOUSE_SWEEP_RADIUS) <= hit_x <= (s2 + MOUSE_SWEEP_RADIUS)
                for s1, s2 in pile.visible_spans
            )
            if not near_visible:
                continue

            step = pile.step_size()
            i_start = max(0, int(math.floor((hit_x - MOUSE_SWEEP_RADIUS - pile.x_left) / step)))
            i_end = min(len(pile.heights) - 1, int(math.ceil((hit_x + MOUSE_SWEEP_RADIUS - pile.x_left) / step)))
            cut_ratio = 0.22 + 0.36 * intensity
            removed_area = 0.0
            local_peak = 0.0

            for i in range(i_start, i_end + 1):
                h = pile.heights[i]
                if h <= 0.15:
                    continue
                bx = pile.x_left + i * step
                if not pile._is_x_visible(bx):
                    continue
                d = (bx - hit_x) / MOUSE_SWEEP_RADIUS
                lost = h * cut_ratio * math.exp(-2.2 * d * d)
                if lost > 0.02:
                    pile.heights[i] = max(0.0, h - lost)
                    removed_area += lost * step
                    if h > local_peak:
                        local_peak = h

            if removed_area >= 1.2:
                pile._cache_dirty = True
                pile._last_sweep_time = now_time

                spawn_n = max(8, min(18, round(8 + 7 * intensity + min(3.0, removed_area / 28.0))))
                dir_x = vx / max(1.0, speed)
                dir_y = vy / max(1.0, speed)
                base_spd = max(125.0, min(420.0, speed * 0.34))

                spawned_here = 0
                for _ in range(spawn_n):
                    if len(self.spray) >= MAX_SPRAY:
                        break
                    svx = dir_x * base_spd * self._rng.uniform(0.75, 1.35) + self._rng.uniform(-48.0, 48.0)
                    svy = dir_y * base_spd * self._rng.uniform(0.25, 0.65) - self._rng.uniform(35.0, 115.0)
                    max_l = self._rng.uniform(0.36, 0.78)
                    self.spray.append(
                        SnowSprayParticle(
                            x=hit_x + self._rng.uniform(-16.0, 16.0),
                            y=pile.y_top - self._rng.uniform(1.0, max(2.5, local_peak)),
                            vx=svx,
                            vy=svy,
                            radius=self._rng.uniform(1.5, 3.2),
                            life=max_l,
                            max_life=max_l,
                            initial_alpha=self._rng.uniform(195.0, 248.0),
                        )
                    )
                    spawned_here += 1

                if spawned_here > 0:
                    self.mouse_sweep_events += 1
                    self.mouse_sweep_particles += spawned_here
                    total_spawned += spawned_here

        return total_spawned

    def try_catch_flake(self, x: float, prev_y: float, curr_y: float, size: float, layer: int) -> bool:
        """Check whether a falling snowflake hits any visible snow surface top edge."""
        if self.snow_paused or curr_y < MIN_SURFACE_Y:
            return False

        # Sort top-to-bottom so the highest visible window catches the flake first.
        candidates = sorted(
            (p for p in self.piles.values() if self._pile_is_active(p)),
            key=lambda p: p.y_top,
        )
        for pile in candidates:
            if prev_y <= pile.y_top + 1.5 and curr_y >= pile.y_top - 1.0:
                if pile._is_x_visible(x):
                    amount = (1.35 + size * 0.16) * (0.85 if pile.is_static else 1.0)
                    radius = 13.0 + size * 0.9
                    pile.deposit_gaussian(x, amount=amount, radius_px=radius)
                    return True
        return False

    def _spawn_impact_splash(self, hit_x: float, hit_y: float, width: float, height: float) -> None:
        count = max(7, min(18, round(width * 0.18 + height * 0.9)))
        for _ in range(count):
            if len(self.spray) >= MAX_SPRAY:
                break
            ang = self._rng.uniform(-math.pi * 0.92, -math.pi * 0.08)
            spd = self._rng.uniform(75.0, 235.0)
            max_l = self._rng.uniform(0.32, 0.72)
            self.spray.append(
                SnowSprayParticle(
                    x=hit_x + self._rng.uniform(-width * 0.35, width * 0.35),
                    y=hit_y - self._rng.uniform(0.5, 3.5),
                    vx=math.cos(ang) * spd,
                    vy=math.sin(ang) * spd,
                    radius=self._rng.uniform(1.5, 3.5),
                    life=max_l,
                    max_life=max_l,
                    initial_alpha=self._rng.uniform(200.0, 250.0),
                )
            )

    def update(self, dt: float, wind_vx: float = 0.0) -> None:
        """Advance falling snow clumps, icicles, crystal shards, and impact splashes."""
        safe_dt = min(0.05, max(0.0, float(dt)))
        if safe_dt <= 0.0:
            return
        self._time += safe_dt

        impact_targets = sorted(
            (p for p in self.piles.values() if self._pile_is_active(p)),
            key=lambda p: p.y_top,
        )

        surviving_clumps: list[SnowClump] = []
        for clump in self.clumps:
            if clump.delay > 0.0:
                clump.delay = max(0.0, clump.delay - safe_dt)
                surviving_clumps.append(clump)
                continue

            prev_bottom = clump.y + clump.height * 0.5
            clump.vy += GRAVITY * safe_dt
            clump.vx += (wind_vx * 0.25 - clump.vx * 0.35) * safe_dt
            clump.x += clump.vx * safe_dt
            clump.y += clump.vy * safe_dt
            clump.angle = (clump.angle + clump.rot_speed * safe_dt) % 360.0
            curr_bottom = clump.y + clump.height * 0.5

            hit = False
            if clump.vy > 0.0:
                for target in impact_targets:
                    if target.surface_id == clump.source_id and target.y_top <= clump.spawn_y + 10.0:
                        continue
                    if prev_bottom <= target.y_top + 6.0 and curr_bottom >= target.y_top:
                        half_w = clump.width * 0.42
                        for s1, s2 in target.visible_spans:
                            if clump.x + half_w >= s1 and clump.x - half_w <= s2:
                                hit_x = min(s2 - 2.0, max(s1 + 2.0, clump.x))
                                self._spawn_impact_splash(hit_x, target.y_top, clump.width, clump.height)
                                target.deposit_gaussian(
                                    hit_x,
                                    amount=min(5.5, clump.height * 0.48),
                                    radius_px=max(16.0, clump.width * 0.55),
                                )
                                self.impact_splash_events += 1
                                if target.surface_id == TASKBAR_SURFACE_ID:
                                    self.taskbar_impact_events += 1
                                hit = True
                                break
                    if hit:
                        break

            if not hit and clump.y - clump.height <= self.screen_height + 60.0:
                surviving_clumps.append(clump)

        self.clumps = surviving_clumps

        surviving_spray: list[SnowSprayParticle] = []
        for sp in self.spray:
            sp.life -= safe_dt
            if sp.life <= 0.0:
                continue
            sp.vy += GRAVITY * 0.55 * safe_dt
            sp.vx *= max(0.0, 1.0 - 0.8 * safe_dt)
            sp.x += sp.vx * safe_dt
            sp.y += sp.vy * safe_dt
            if sp.y <= self.screen_height + 30.0:
                surviving_spray.append(sp)

        self.spray = surviving_spray

        surviving_icicles: list[FallingIcicle] = []
        window_icicle_targets = [p for p in impact_targets if p.surface_id != TASKBAR_SURFACE_ID]
        for ic in self.falling_icicles:
            prev_tip = ic.y + ic.length * 0.45
            ic.vy += GRAVITY * safe_dt
            ic.x += ic.vx * safe_dt
            ic.y += ic.vy * safe_dt
            ic.angle = (ic.angle + ic.rot_speed * safe_dt) % 360.0
            curr_tip = ic.y + ic.length * 0.45

            hit = False
            if ic.vy > 0.0:
                for target in window_icicle_targets:
                    if target.surface_id == ic.source_id and target.y_top <= ic.spawn_y + 10.0:
                        continue
                    if prev_tip <= target.y_top + 6.0 and curr_tip >= target.y_top:
                        if target._is_x_visible(ic.x):
                            self._spawn_ice_shards(ic.x, target.y_top)
                            self.icicle_shatter_events += 1
                            hit = True
                            break
                if not hit and prev_tip <= self._last_taskbar_y + 6.0 and curr_tip >= self._last_taskbar_y:
                    self._spawn_ice_shards(ic.x, self._last_taskbar_y)
                    self.icicle_shatter_events += 1
                    hit = True

            if not hit and ic.y - ic.length <= self.screen_height + 40.0:
                surviving_icicles.append(ic)
        self.falling_icicles = surviving_icicles

        surviving_shards: list[IceShardParticle] = []
        for sh in self.ice_shards:
            sh.life -= safe_dt
            if sh.life <= 0.0:
                continue
            sh.vy += GRAVITY * 0.65 * safe_dt
            sh.vx *= max(0.0, 1.0 - 1.2 * safe_dt)
            sh.x += sh.vx * safe_dt
            sh.y += sh.vy * safe_dt
            sh.angle = (sh.angle + sh.rot_speed * safe_dt) % 360.0
            if sh.y <= self.screen_height + 24.0:
                surviving_shards.append(sh)
        self.ice_shards = surviving_shards

    def paint(self, painter: QPainter, dpr: float = 1.0) -> None:
        """Render window/taskbar snow drifts, icicles, falling clumps, shards, and splash spray."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        for pile in self.piles.values():
            if self._pile_is_active(pile):
                self._paint_pile(painter, pile, dpr=dpr)

        if self.window_icicles_enabled:
            for sid, pile in self.piles.items():
                if sid == TASKBAR_SURFACE_ID or not pile.visible_spans or not pile.icicles:
                    continue
                for ic in pile.icicles:
                    if ic.length < 1.2:
                        continue
                    wx = ic.world_x(pile.x_left, pile.x_right)
                    if not pile._is_x_visible(wx):
                        continue
                    shimmer = 0.5 + 0.5 * math.sin(self._time * 2.2 + ic.shimmer_phase)
                    draw_icicle_shape(painter, wx, pile.y_top - 0.5, ic.length, ic.base_width, 0.92, shimmer)

        for clump in self.clumps:
            self._paint_clump(painter, clump)

        for ic in self.falling_icicles:
            painter.save()
            painter.translate(ic.x, ic.y)
            painter.rotate(ic.angle)
            draw_icicle_shape(painter, 0.0, -ic.length * 0.5, ic.length, ic.base_width, 0.95, 0.6)
            painter.restore()

        for sh in self.ice_shards:
            frac = max(0.0, min(1.0, sh.life / max(0.01, sh.max_life)))
            alpha = int(round(235 * frac))
            if alpha <= 4:
                continue
            painter.save()
            painter.translate(sh.x, sh.y)
            painter.rotate(sh.angle)
            s = sh.size
            diamond = QPainterPath()
            diamond.moveTo(QPointF(0.0, -s))
            diamond.lineTo(QPointF(s * 0.55, 0.0))
            diamond.lineTo(QPointF(0.0, s))
            diamond.lineTo(QPointF(-s * 0.55, 0.0))
            diamond.closeSubpath()
            painter.setPen(QPen(QColor(235, 249, 255, alpha), 0.6))
            painter.setBrush(QColor(186, 228, 255, int(alpha * 0.85)))
            painter.drawPath(diamond)
            painter.restore()

        for sp in self.spray:
            frac = max(0.0, min(1.0, sp.life / sp.max_life))
            alpha = int(round(sp.initial_alpha * frac))
            if alpha <= 2:
                continue
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(225, 242, 255, int(alpha * 0.35)))
            painter.drawEllipse(QPointF(sp.x, sp.y), sp.radius * 1.65, sp.radius * 1.65)
            painter.setBrush(QColor(250, 253, 255, alpha))
            painter.drawEllipse(QPointF(sp.x, sp.y), sp.radius, sp.radius)

        painter.restore()

    @staticmethod
    def _sample_height_at(pile: SnowPile, x: float) -> float:
        step = pile.step_size()
        pos = max(0.0, min(float(len(pile.heights) - 1), (x - pile.x_left) / step))
        i0 = int(math.floor(pos))
        i1 = min(len(pile.heights) - 1, i0 + 1)
        frac = pos - i0
        return pile.heights[i0] * (1.0 - frac) + pile.heights[i1] * frac

    def _paint_pile(self, painter: QPainter, pile: SnowPile, dpr: float = 1.0) -> None:
        safe_dpr = max(1.0, float(dpr))
        pile_w = max(4.0, pile.x_right - pile.x_left)
        max_cap = pile.max_height()
        top_pad = max_cap + 5.0
        cache_key = (
            round(pile_w, 1),
            pile.is_static,
            tuple((round(a - pile.x_left, 1), round(b - pile.x_left, 1)) for a, b in pile.visible_spans),
            round(safe_dpr, 2),
        )
        if not pile._cache_dirty and pile._cached_pm is not None and pile._cache_key == cache_key:
            painter.drawPixmap(QPointF(pile.x_left, pile.y_top - top_pad), pile._cached_pm)
            return

        cache_h_log = top_pad + 4.0
        px_w = max(8, math.ceil(pile_w * safe_dpr))
        px_h = max(8, math.ceil(cache_h_log * safe_dpr))
        img = QImage(px_w, px_h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)

        cp = QPainter(img)
        cp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cp.scale(safe_dpr, safe_dpr)

        step = pile.step_size()
        local_y_top = top_pad
        y_base = local_y_top + 0.6

        for s1, s2 in pile.visible_spans:
            if s2 - s1 < 4.0:
                continue

            pts: list[tuple[float, float]] = [(s1 - pile.x_left, self._sample_height_at(pile, s1))]
            i_start = max(0, int(math.floor((s1 - pile.x_left) / step)) + 1)
            i_end = min(len(pile.heights) - 1, int(math.ceil((s2 - pile.x_left) / step)) - 1)
            for i in range(i_start, i_end + 1):
                bx = pile.x_left + i * step
                if s1 < bx < s2:
                    pts.append((bx - pile.x_left, pile.heights[i]))
            pts.append((s2 - pile.x_left, self._sample_height_at(pile, s2)))

            max_h = max(h for _, h in pts)
            if max_h < 0.25 or len(pts) < 2:
                continue

            lx1 = s1 - pile.x_left
            lx2 = s2 - pile.x_left

            fill_path = QPainterPath()
            fill_path.moveTo(QPointF(pts[0][0], y_base))
            fill_path.lineTo(QPointF(pts[0][0], local_y_top - pts[0][1]))

            crest_path = QPainterPath()
            crest_path.moveTo(QPointF(pts[0][0], local_y_top - pts[0][1]))

            for idx in range(1, len(pts) - 1):
                x0, h0 = pts[idx]
                x1, h1 = pts[idx + 1]
                mx = 0.5 * (x0 + x1)
                my = local_y_top - 0.5 * (h0 + h1)
                ctrl = QPointF(x0, local_y_top - h0)
                mid = QPointF(mx, my)
                fill_path.quadTo(ctrl, mid)
                crest_path.quadTo(ctrl, mid)

            last_pt = QPointF(pts[-1][0], local_y_top - pts[-1][1])
            fill_path.lineTo(last_pt)
            crest_path.lineTo(last_pt)
            fill_path.lineTo(QPointF(pts[-1][0], y_base))
            fill_path.closeSubpath()

            cp.save()
            cp.setClipRect(QRectF(lx1, 0.0, lx2 - lx1, cache_h_log))

            shadow_pen = QPen(QColor(22, 44, 78, 52), 2.2)
            shadow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            cp.setPen(shadow_pen)
            cp.drawLine(QPointF(lx1, local_y_top + 0.8), QPointF(lx2, local_y_top + 0.8))

            grad = QLinearGradient(QPointF(0.0, local_y_top - max_h), QPointF(0.0, y_base))
            grad.setColorAt(0.0, QColor(255, 255, 255, 254))
            grad.setColorAt(0.42, QColor(245, 250, 255, 248))
            grad.setColorAt(0.84, QColor(206, 226, 247, 240))
            grad.setColorAt(1.0, QColor(178, 206, 236, 234))

            cp.setPen(QPen(QColor(150, 185, 222, 95), 0.8))
            cp.setBrush(grad)
            cp.drawPath(fill_path)

            crest_pen = QPen(QColor(255, 255, 255, 246), 1.35)
            crest_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            cp.setPen(crest_pen)
            cp.setBrush(Qt.BrushStyle.NoBrush)
            cp.drawPath(crest_path)

            cp.restore()

        cp.end()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(safe_dpr)
        pile._cached_pm = pm
        pile._cache_key = cache_key
        pile._cache_age = 0.0
        pile._cache_dirty = False
        painter.drawPixmap(QPointF(pile.x_left, pile.y_top - top_pad), pm)

    @staticmethod
    def _paint_clump(painter: QPainter, clump: SnowClump) -> None:
        pts = clump.local_points
        if len(pts) < 3:
            return

        path = QPainterPath()
        n = len(pts)
        start_x = 0.5 * (pts[-1][0] + pts[0][0])
        start_y = 0.5 * (pts[-1][1] + pts[0][1])
        path.moveTo(QPointF(start_x, start_y))
        for i in range(n):
            p0 = pts[i]
            p1 = pts[(i + 1) % n]
            mx = 0.5 * (p0[0] + p1[0])
            my = 0.5 * (p0[1] + p1[1])
            path.quadTo(QPointF(p0[0], p0[1]), QPointF(mx, my))
        path.closeSubpath()

        painter.save()
        painter.translate(clump.x, clump.y)
        painter.rotate(clump.angle)

        grad = QLinearGradient(QPointF(0.0, -clump.height * 0.55), QPointF(0.0, clump.height * 0.6))
        grad.setColorAt(0.0, QColor(255, 255, 255, 252))
        grad.setColorAt(0.65, QColor(240, 247, 255, 246))
        grad.setColorAt(1.0, QColor(212, 229, 247, 240))

        painter.setPen(QPen(QColor(135, 170, 210, 110), 0.85))
        painter.setBrush(grad)
        painter.drawPath(path)
        painter.restore()

    def get_stats(self) -> dict[str, object]:
        """Return snow physics diagnostics for inspection and testing."""
        window_piles = []
        taskbar_max_h = 0.0
        for sid, pile in self.piles.items():
            area, peak = pile.visible_snow_metrics()
            if sid == TASKBAR_SURFACE_ID:
                taskbar_max_h = round(peak, 2)
            else:
                window_piles.append(
                    {
                        "hwnd": sid,
                        "hwnd_hex": f"0x{sid:08X}",
                        "y_top": round(pile.y_top, 1),
                        "x_left": round(pile.x_left, 1),
                        "x_right": round(pile.x_right, 1),
                        "max_h": round(peak, 2),
                        "area": round(area, 1),
                        "visible_spans": [[round(a, 1), round(b, 1)] for a, b in pile.visible_spans],
                    }
                )
        window_piles.sort(key=lambda d: float(d["y_top"]))
        return {
            "pile_count": len(self.piles),
            "window_snow_enabled": self.window_snow_enabled,
            "taskbar_snow_enabled": self.taskbar_snow_enabled,
            "window_icicles_enabled": self.window_icicles_enabled,
            "mouse_sweep_enabled": self.mouse_sweep_enabled,
            "snow_paused": self.snow_paused,
            "window_piles": window_piles,
            "taskbar_max_h": taskbar_max_h,
            "active_clumps": len(self.clumps),
            "active_spray": len(self.spray),
            "active_window_icicles": sum(len(p.icicles) for sid, p in self.piles.items() if sid != TASKBAR_SURFACE_ID),
            "active_falling_icicles": len(self.falling_icicles),
            "active_ice_shards": len(self.ice_shards),
            "drag_shed_events": self.drag_shed_events,
            "total_drag_shed_clumps": self.total_drag_shed_clumps,
            "shatter_events": self.shatter_events,
            "last_shatter_clump_count": self.last_shatter_clump_count,
            "impact_splash_events": self.impact_splash_events,
            "taskbar_impact_events": self.taskbar_impact_events,
            "mouse_sweep_events": self.mouse_sweep_events,
            "mouse_sweep_particles": self.mouse_sweep_particles,
            "icicle_grow_count": self.icicle_grow_count,
            "icicle_detach_events": self.icicle_detach_events,
            "icicle_shatter_events": self.icicle_shatter_events,
        }
