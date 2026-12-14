"""Persistent configuration management with debounced atomic saves."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QTimer

from src.gifts import DEFAULT_GIFT_NOTES

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"

SNOW_INTENSITY_OPTIONS: tuple[str, ...] = ("light", "medium", "heavy", "blizzard")
WIND_MODE_OPTIONS: tuple[str, ...] = ("none", "breeze", "strong", "gust")
TREE_HEIGHT_OPTIONS: tuple[int, ...] = (160, 200, 250)
TREE_LIGHT_MODES: tuple[str, ...] = ("warm_gold", "festive_multi")
TREE_POSITION_MODES: tuple[str, ...] = ("bottom_right", "bottom_left", "draggable")
POWER_MODE_OPTIONS: tuple[str, ...] = ("auto", "performance", "eco")


@dataclass(slots=True)
class AppConfig:
    """User-configurable visual and behavior preferences persisted in config.json."""

    snow_paused: bool = False
    snow_intensity: str = "medium"
    wind_mode: str = "breeze"
    show_taskbar_lights: bool = True
    show_taskbar_snow: bool = True
    show_tree: bool = True
    show_snowman: bool = True
    tree_position_mode: str = "bottom_right"
    tree_custom_x: float | None = None
    tree_height: int = 200
    tree_light_mode: str = "warm_gold"
    window_snow_enabled: bool = True
    sound_enabled: bool = True
    power_save_mode: bool = False
    power_mode: str = "auto"
    auto_hide_fullscreen: bool = True
    alt_ghost_tree_enabled: bool = True
    debug_mode: bool = False
    snowman_completed_x: float | None = None
    show_window_icicles: bool = True
    mouse_sweep_enabled: bool = True
    gift_drop_interval_minutes: float = 60.0
    pomodoro_minutes: float = 25.0
    show_pomodoro_widget: bool = True
    pomodoro_x: float | None = None
    pomodoro_y: float | None = None
    pomodoro_label: str = ""
    pomodoro_auto_break: bool = False
    collected_gifts: list[dict[str, int]] = field(default_factory=list)
    gift_notes: list[str] = field(default_factory=lambda: list(DEFAULT_GIFT_NOTES))
    # Atmosphere & snooze features
    sleigh_easter_egg_enabled: bool = True
    corner_frost_enabled: bool = True
    day_night_auto: bool = True
    snooze_until_ts: float = 0.0
    # Ambient soundscape mixer
    ambient_fireplace: float = 0.0
    ambient_wind: float = 0.0
    ambient_musicbox: float = 0.0
    ambient_auto_with_focus: bool = True
    # Gift journal, daily stamps & self notes
    focus_sessions_completed: int = 0
    focus_total_minutes: int = 0
    daily_stamps: list[str] = field(default_factory=list)
    opened_note_history: list[str] = field(default_factory=list)
    next_self_note: str = ""
    # Custom global hotkeys
    hotkey_snowman: str = "Ctrl+Shift+S"
    hotkey_debug: str = "Ctrl+Shift+D"
    hotkey_pomodoro: str = "Ctrl+Shift+P"


def _parse_bool(raw: dict[str, object], key: str, default: bool) -> bool:
    val = raw.get(key)
    return val if isinstance(val, bool) else default


def _parse_optional_float(raw: dict[str, object], key: str) -> float | None:
    val = raw.get(key)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        fval = float(val)
        if math.isfinite(fval):
            return fval
    return None


def _parse_positive_float(raw: dict[str, object], key: str, default: float, min_val: float) -> float:
    val = raw.get(key)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        fval = float(val)
        if math.isfinite(fval) and fval >= min_val:
            return fval
    return default


def load_config(path: Path = CONFIG_PATH) -> AppConfig:
    """Load persisted settings from JSON, falling back to safe defaults on missing/invalid data."""
    cfg = AppConfig()
    if not path.is_file():
        return cfg

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return cfg
    except Exception:
        return cfg

    cfg.snow_paused = _parse_bool(raw, "snow_paused", cfg.snow_paused)

    si = raw.get("snow_intensity")
    if isinstance(si, str) and si in SNOW_INTENSITY_OPTIONS:
        cfg.snow_intensity = si

    wm = raw.get("wind_mode")
    if isinstance(wm, str) and wm in WIND_MODE_OPTIONS:
        cfg.wind_mode = wm

    cfg.show_taskbar_lights = _parse_bool(raw, "show_taskbar_lights", cfg.show_taskbar_lights)
    cfg.show_taskbar_snow = _parse_bool(raw, "show_taskbar_snow", cfg.show_taskbar_snow)
    cfg.show_tree = _parse_bool(raw, "show_tree", cfg.show_tree)
    cfg.show_snowman = _parse_bool(raw, "show_snowman", cfg.show_snowman)

    pm = raw.get("tree_position_mode")
    if isinstance(pm, str) and pm in TREE_POSITION_MODES:
        cfg.tree_position_mode = pm

    cfg.tree_custom_x = _parse_optional_float(raw, "tree_custom_x")

    th = raw.get("tree_height")
    if isinstance(th, (int, float)) and not isinstance(th, bool) and int(th) in TREE_HEIGHT_OPTIONS:
        cfg.tree_height = int(th)

    lm = raw.get("tree_light_mode")
    if isinstance(lm, str) and lm in TREE_LIGHT_MODES:
        cfg.tree_light_mode = lm

    cfg.window_snow_enabled = _parse_bool(raw, "window_snow_enabled", cfg.window_snow_enabled)
    cfg.sound_enabled = _parse_bool(raw, "sound_enabled", cfg.sound_enabled)

    pm_power = raw.get("power_mode")
    if isinstance(pm_power, str) and pm_power in POWER_MODE_OPTIONS:
        cfg.power_mode = pm_power
        cfg.power_save_mode = cfg.power_mode == "eco"
    elif isinstance(raw.get("power_save_mode"), bool):
        cfg.power_save_mode = bool(raw["power_save_mode"])
        cfg.power_mode = "eco" if cfg.power_save_mode else "auto"

    cfg.auto_hide_fullscreen = _parse_bool(raw, "auto_hide_fullscreen", cfg.auto_hide_fullscreen)
    cfg.alt_ghost_tree_enabled = _parse_bool(raw, "alt_ghost_tree_enabled", cfg.alt_ghost_tree_enabled)
    cfg.debug_mode = _parse_bool(raw, "debug_mode", cfg.debug_mode)
    cfg.snowman_completed_x = _parse_optional_float(raw, "snowman_completed_x")
    cfg.show_window_icicles = _parse_bool(raw, "show_window_icicles", cfg.show_window_icicles)
    cfg.mouse_sweep_enabled = _parse_bool(raw, "mouse_sweep_enabled", cfg.mouse_sweep_enabled)

    cfg.gift_drop_interval_minutes = _parse_positive_float(
        raw, "gift_drop_interval_minutes", cfg.gift_drop_interval_minutes, 0.01
    )
    cfg.pomodoro_minutes = _parse_positive_float(raw, "pomodoro_minutes", cfg.pomodoro_minutes, 0.05)
    cfg.show_pomodoro_widget = _parse_bool(raw, "show_pomodoro_widget", cfg.show_pomodoro_widget)
    cfg.pomodoro_x = _parse_optional_float(raw, "pomodoro_x")
    cfg.pomodoro_y = _parse_optional_float(raw, "pomodoro_y")
    raw_pomo_label = raw.get("pomodoro_label")
    if isinstance(raw_pomo_label, str):
        cfg.pomodoro_label = raw_pomo_label.strip()[:24]
    cfg.pomodoro_auto_break = _parse_bool(raw, "pomodoro_auto_break", cfg.pomodoro_auto_break)

    raw_gifts = raw.get("collected_gifts")
    if isinstance(raw_gifts, list):
        parsed_gifts: list[dict[str, int]] = []
        seen_slots: set[int] = set()
        for entry in raw_gifts:
            if not isinstance(entry, dict):
                continue
            sl = entry.get("slot")
            vr = entry.get("variant")
            if (
                isinstance(sl, int)
                and not isinstance(sl, bool)
                and isinstance(vr, int)
                and not isinstance(vr, bool)
                and 0 <= sl < 6
                and sl not in seen_slots
            ):
                seen_slots.add(sl)
                parsed_gifts.append({"slot": sl, "variant": vr % 3})
                if len(parsed_gifts) >= 6:
                    break
        cfg.collected_gifts = parsed_gifts

    raw_notes = raw.get("gift_notes")
    if isinstance(raw_notes, list):
        valid_notes = [n.strip() for n in raw_notes if isinstance(n, str) and n.strip()]
        if valid_notes:
            cfg.gift_notes = valid_notes

    cfg.sleigh_easter_egg_enabled = _parse_bool(raw, "sleigh_easter_egg_enabled", cfg.sleigh_easter_egg_enabled)
    cfg.corner_frost_enabled = _parse_bool(raw, "corner_frost_enabled", cfg.corner_frost_enabled)
    cfg.day_night_auto = _parse_bool(raw, "day_night_auto", cfg.day_night_auto)
    cfg.snooze_until_ts = _parse_positive_float(raw, "snooze_until_ts", 0.0, 0.0)

    for amb_key in ("ambient_fireplace", "ambient_wind", "ambient_musicbox"):
        raw_v = raw.get(amb_key)
        if isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool) and math.isfinite(float(raw_v)):
            setattr(cfg, amb_key, max(0.0, min(1.0, float(raw_v))))
    cfg.ambient_auto_with_focus = _parse_bool(raw, "ambient_auto_with_focus", cfg.ambient_auto_with_focus)

    raw_sess = raw.get("focus_sessions_completed")
    if isinstance(raw_sess, int) and not isinstance(raw_sess, bool) and raw_sess >= 0:
        cfg.focus_sessions_completed = raw_sess
    raw_mins = raw.get("focus_total_minutes")
    if isinstance(raw_mins, int) and not isinstance(raw_mins, bool) and raw_mins >= 0:
        cfg.focus_total_minutes = raw_mins

    raw_stamps = raw.get("daily_stamps")
    if isinstance(raw_stamps, list):
        parsed_stamps: list[str] = []
        seen_stamps: set[str] = set()
        for item in raw_stamps:
            if isinstance(item, str) and len(item) == 10 and item[4] == "-" and item[7] == "-":
                y_s, m_s, d_s = item[:4], item[5:7], item[8:10]
                if y_s.isdigit() and m_s.isdigit() and d_s.isdigit() and item not in seen_stamps:
                    seen_stamps.add(item)
                    parsed_stamps.append(item)
        cfg.daily_stamps = parsed_stamps[-30:]

    raw_hist = raw.get("opened_note_history")
    if isinstance(raw_hist, list):
        parsed_hist: list[str] = []
        seen_hist: set[str] = set()
        for item in raw_hist:
            if isinstance(item, str):
                cleaned_h = item.strip()
                if cleaned_h and cleaned_h not in seen_hist:
                    seen_hist.add(cleaned_h)
                    parsed_hist.append(cleaned_h)
                    if len(parsed_hist) >= 30:
                        break
        cfg.opened_note_history = parsed_hist

    raw_self = raw.get("next_self_note")
    if isinstance(raw_self, str):
        cfg.next_self_note = raw_self.strip()[:40]

    for hk_key in ("hotkey_snowman", "hotkey_debug", "hotkey_pomodoro"):
        raw_hk = raw.get(hk_key)
        if isinstance(raw_hk, str):
            setattr(cfg, hk_key, raw_hk.strip()[:40])

    return cfg


def save_config(cfg: AppConfig, path: Path = CONFIG_PATH) -> None:
    """Persist configuration atomically to disk as UTF-8 JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(path)


class DebouncedConfigSaver:
    """Coalesces frequent configuration mutations into debounced atomic disk writes."""

    def __init__(
        self,
        cfg: AppConfig,
        path: Path = CONFIG_PATH,
        delay_ms: int = 350,
        parent=None,
    ) -> None:
        self.cfg = cfg
        self.path = path
        self.delay_ms = max(50, int(delay_ms))
        self._parent = parent
        self._dirty = False
        self._timer: QTimer | None = None
        self.write_count: int = 0
        self._ensure_timer()

    def _ensure_timer(self) -> QTimer | None:
        if self._timer is not None:
            return self._timer
        if QCoreApplication.instance() is None:
            return None
        timer = QTimer(self._parent)
        timer.setSingleShot(True)
        timer.setInterval(self.delay_ms)
        timer.timeout.connect(self.flush)
        self._timer = timer
        return timer

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    def schedule(self) -> None:
        """Mark config dirty and schedule a coalesced atomic save."""
        self._dirty = True
        timer = self._ensure_timer()
        if timer is not None:
            timer.start(self.delay_ms)
        else:
            self.flush()

    def flush(self, force: bool = False) -> None:
        """Immediately persist any pending config changes to disk."""
        if self._timer is not None and self._timer.isActive():
            self._timer.stop()
        if not self._dirty and not force:
            return
        save_config(self.cfg, self.path)
        self._dirty = False
        self.write_count += 1
