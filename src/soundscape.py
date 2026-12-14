"""Procedural seamless ambient soundscape synthesizer and 3-track QtMultimedia mixer."""

from __future__ import annotations

import math
from pathlib import Path
import time
import wave

import numpy as np
from PyQt6.QtCore import QUrl

try:
    from PyQt6.QtMultimedia import QSoundEffect
except Exception:  # pragma: no cover
    QSoundEffect = None  # type: ignore[misc, assignment]

from src.ui_motion import clamp

AMBIENT_TRACKS: tuple[str, ...] = ("fireplace", "wind", "musicbox")
SAMPLE_RATE: int = 22050


def _write_crossfaded_wav(path: Path, samples: np.ndarray, fade_secs: float = 0.25) -> Path:
    """Apply seamless head/tail overlap crossfade and save 16-bit mono PCM WAV."""
    n = len(samples)
    fade_n = min(int(SAMPLE_RATE * fade_secs), max(64, n // 8))
    if n > fade_n * 2:
        t = np.linspace(0.0, math.pi * 0.5, fade_n, dtype=np.float32)
        fade_in = np.sin(t)
        fade_out = np.cos(t)
        head = samples[:fade_n].copy()
        tail = samples[-fade_n:].copy()
        blended = head * fade_in + tail * fade_out
        out = samples[fade_n:].copy()
        out[-fade_n:] = blended
    else:
        out = samples.copy()

    peak = float(np.max(np.abs(out))) if len(out) else 1.0
    if peak > 0.92:
        out = out * (0.92 / peak)

    pcm = np.clip(out * 32767.0, -32767.0, 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".wav.tmp")
    with wave.open(str(tmp_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    tmp_path.replace(path)
    return path


def _synth_fireplace(duration_secs: float = 5.5) -> np.ndarray:
    rng = np.random.default_rng(1201)
    n = int(SAMPLE_RATE * duration_secs)
    white = rng.standard_normal(n).astype(np.float32)

    # Exponential smoothing low-pass to get warm cozy fire rumble
    brown = np.zeros(n, dtype=np.float32)
    state = 0.0
    for i in range(n):
        state = state * 0.965 + float(white[i]) * 0.085
        brown[i] = state
    mid = np.zeros(n, dtype=np.float32)
    mstate = 0.0
    for i in range(n):
        mstate = mstate * 0.84 + float(white[i]) * 0.14
        mid[i] = mstate

    # Subtle gentle wood crackle impulses
    crackle = np.zeros(n, dtype=np.float32)
    crack_len = int(SAMPLE_RATE * 0.018)
    tc = np.arange(crack_len, dtype=np.float32) / SAMPLE_RATE
    for pos in rng.integers(int(SAMPLE_RATE * 0.1), n - crack_len - 1, size=34):
        burst = np.exp(-tc * rng.uniform(190.0, 340.0)) * np.sin(2.0 * math.pi * rng.uniform(1400.0, 2900.0) * tc)
        crackle[pos : pos + crack_len] += burst.astype(np.float32) * float(rng.uniform(0.14, 0.36))

    mix = brown * 0.65 + mid * 0.25 + crackle * 0.42
    return mix.astype(np.float32)


def _synth_wind(duration_secs: float = 6.0) -> np.ndarray:
    rng = np.random.default_rng(1202)
    n = int(SAMPLE_RATE * duration_secs)
    white = rng.standard_normal(n).astype(np.float32)

    # Two-stage pink/breeze filter with slow cyclic wind swell (integer cycles for seamless loop)
    lp1 = np.zeros(n, dtype=np.float32)
    lp2 = np.zeros(n, dtype=np.float32)
    s1 = 0.0
    s2 = 0.0
    for i in range(n):
        s1 = s1 * 0.935 + float(white[i]) * 0.095
        s2 = s2 * 0.88 + s1 * 0.12
        lp1[i] = s1
        lp2[i] = s2

    t = np.arange(n, dtype=np.float32) / SAMPLE_RATE
    lfo = 0.55 + 0.45 * np.sin(2.0 * math.pi * (2.0 / duration_secs) * t)
    whistle = np.sin(2.0 * math.pi * 240.0 * t + 0.8 * np.sin(2.0 * math.pi * (1.0 / duration_secs) * t)) * lp2 * 0.32
    mix = (lp1 * 0.35 + lp2 * 0.55 + whistle) * (0.45 + 0.55 * lfo)
    return mix.astype(np.float32)


def _synth_musicbox(duration_secs: float = 6.0) -> np.ndarray:
    n = int(SAMPLE_RATE * duration_secs)
    out = np.zeros(n, dtype=np.float32)
    # Warm C major pentatonic gentle holiday lullaby arpeggio
    freqs = (523.25, 659.25, 783.99, 1046.50, 880.00, 783.99, 659.25, 587.33, 523.25, 659.25, 783.99, 659.25)
    step = duration_secs / len(freqs)
    note_len = int(SAMPLE_RATE * 1.45)
    tn = np.arange(note_len, dtype=np.float32) / SAMPLE_RATE
    attack = np.minimum(1.0, tn / 0.008)

    for idx, f in enumerate(freqs):
        start = int(idx * step * SAMPLE_RATE)
        tone = (
            np.sin(2.0 * math.pi * f * tn) * 0.65 * np.exp(-tn * 2.4)
            + np.sin(2.0 * math.pi * f * 2.0 * tn) * 0.22 * np.exp(-tn * 4.5)
            + np.sin(2.0 * math.pi * f * 3.0 * tn) * 0.08 * np.exp(-tn * 7.2)
        ) * attack * 0.34
        end = start + note_len
        if end <= n:
            out[start:end] += tone.astype(np.float32)
        else:
            fit = n - start
            out[start:n] += tone[:fit].astype(np.float32)
            wrap = end - n
            out[:wrap] += tone[fit:].astype(np.float32)

    return out.astype(np.float32)


def ensure_ambient_wavs(sfx_dir: Path) -> dict[str, Path]:
    """Synthesize missing seamless ambient WAV loops on disk and return their paths."""
    specs = {
        "fireplace": ("_ambient_fireplace.wav", _synth_fireplace),
        "wind": ("_ambient_wind.wav", _synth_wind),
        "musicbox": ("_ambient_musicbox.wav", _synth_musicbox),
    }
    paths: dict[str, Path] = {}
    for key, (fname, synth_fn) in specs.items():
        target = sfx_dir / fname
        if not target.is_file() or target.stat().st_size < 1024:
            samples = synth_fn()
            _write_crossfaded_wav(target, samples)
        paths[key] = target
    return paths


class AmbientSoundscapeMixer:
    """3-track desktop ambient soundscape mixer with smooth focus/fullscreen/snooze envelopes."""

    def __init__(
        self,
        sfx_dir: Path,
        parent=None,
        volumes: dict[str, float] | None = None,
        auto_with_focus: bool = True,
        sound_enabled: bool = True,
    ) -> None:
        self.sfx_dir = Path(sfx_dir)
        self._parent = parent
        self.volumes: dict[str, float] = {
            k: clamp(float((volumes or {}).get(k, 0.0)), 0.0, 1.0) for k in AMBIENT_TRACKS
        }
        self.auto_with_focus: bool = bool(auto_with_focus)
        self.sound_enabled: bool = bool(sound_enabled)
        self.preview_active: bool = False
        self._focus_running: bool = False
        self._fullscreen_hidden: bool = False
        self._snoozed: bool = False
        self._envelope: float = 0.0
        self._effects: dict[str, object] = {}
        self.wav_paths: dict[str, Path] = {}
        self.backend_available: bool = True

        try:
            self.wav_paths = ensure_ambient_wavs(self.sfx_dir)
            if QSoundEffect is not None:
                for key in AMBIENT_TRACKS:
                    eff = QSoundEffect(self._parent)
                    eff.setSource(QUrl.fromLocalFile(str(self.wav_paths[key])))
                    eff.setLoopCount(QSoundEffect.Loop.Infinite)
                    eff.setVolume(0.0)
                    self._effects[key] = eff
            else:
                self.backend_available = False
        except Exception:
            self.backend_available = False
            self._effects.clear()

    def set_track_volume(self, track: str, vol: float) -> None:
        if track in self.volumes:
            self.volumes[track] = clamp(float(vol), 0.0, 1.0)

    def set_auto_with_focus(self, enabled: bool) -> None:
        self.auto_with_focus = bool(enabled)

    def set_preview_active(self, active: bool) -> None:
        self.preview_active = bool(active)

    def set_context(
        self,
        focus_running: bool,
        sound_enabled: bool,
        fullscreen_hidden: bool,
        snoozed: bool,
    ) -> None:
        self._focus_running = bool(focus_running)
        self.sound_enabled = bool(sound_enabled)
        self._fullscreen_hidden = bool(fullscreen_hidden)
        self._snoozed = bool(snoozed)

    def desired_envelope(self) -> float:
        """Compute target master mix envelope `[0.0, 1.0]` based on active gating context."""
        if not self.sound_enabled or self._fullscreen_hidden or self._snoozed:
            return 0.0
        has_any_vol = any(v > 0.01 for v in self.volumes.values())
        if not has_any_vol:
            return 0.0
        if self.preview_active:
            return 1.0
        if self.auto_with_focus:
            return 1.0 if self._focus_running else 0.0
        return 1.0

    @property
    def master_envelope(self) -> float:
        return self._envelope

    def effective_track_volume(self, track: str) -> float:
        return clamp(self.volumes.get(track, 0.0) * self._envelope * 0.55, 0.0, 1.0)

    def update(self, dt: float) -> None:
        safe_dt = clamp(float(dt), 0.0, 0.1)
        target = self.desired_envelope()
        speed = 2.6 if target > self._envelope else 4.2
        if self._envelope < target:
            self._envelope = min(target, self._envelope + speed * safe_dt)
        elif self._envelope > target:
            self._envelope = max(target, self._envelope - speed * safe_dt)

        if not self._effects:
            return

        for key, eff in self._effects.items():
            eff_vol = self.effective_track_volume(key)
            try:
                if eff_vol > 0.005:
                    eff.setVolume(eff_vol)  # type: ignore[attr-defined]
                    if not eff.isPlaying():  # type: ignore[attr-defined]
                        eff.play()  # type: ignore[attr-defined]
                else:
                    eff.setVolume(0.0)  # type: ignore[attr-defined]
                    if eff.isPlaying():  # type: ignore[attr-defined]
                        eff.stop()  # type: ignore[attr-defined]
            except Exception:
                pass

    def stop_all(self) -> None:
        self.preview_active = False
        self._envelope = 0.0
        for eff in self._effects.values():
            try:
                eff.stop()  # type: ignore[attr-defined]
            except Exception:
                pass
