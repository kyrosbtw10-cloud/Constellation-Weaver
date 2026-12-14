"""
Constellation Weaver
====================

A minimalist, neon-vector 2D arcade game built with Pygame.
Weave glowing tethers between Star Nodes to form closed polygons, vaporizing
trapped Void Drifters and shattering multi-core Void Leviathan bosses.

All visuals, UI elements, and stereo PCM audio effects are generated
procedurally in Python without any external image, font, or sound assets.
"""

from __future__ import annotations

import argparse
import array
import math
import random
import sys
from typing import List, Optional, Sequence, Tuple

import pygame

__version__ = "1.0.0"

# --- Color Palette ---
BG_COLOR = (10, 13, 24)           # #0A0D18 Deep midnight cosmos
DUST_COLOR = (28, 37, 65)         # #1C2541 Subtle parallax dust motes
CYAN_PLAYER = (0, 245, 212)       # #00F5D4 Luminous cyan player & active thread
GOLD_NODE = (254, 228, 64)        # #FEE440 Warm gold standard Star Nodes
SUPERNOVA_ORANGE = (255, 145, 36) # #FF9124 Solar amber Supernova Star Nodes
STASIS_BLUE = (64, 178, 255)      # #40B2FF Cryo blue Stasis Star Nodes
MAGENTA_ENEMY = (241, 91, 181)    # #F15BB5 Crimson-magenta Void Drifters
CRIMSON_BOSS = (255, 56, 100)     # #FF3864 Void Leviathan hull & orbital cores
VIOLET_FLASH = (155, 93, 229)     # #9B5DE5 Electric violet polygon collapse
WHITE = (240, 244, 255)
DIM_TEXT = (140, 155, 190)

# --- Display & Audio Constants ---
WIDTH, HEIGHT = 1100, 720
DEFAULT_FPS = 60
ARENA_MARGIN = 75
SAMPLE_RATE = 44100

Color = Tuple[int, int, int]
Point = Tuple[float, float]


def scale_color(color: Color, factor: float) -> Color:
    """Pre-multiply RGB components by a normalized brightness factor."""
    f = max(0.0, min(1.0, factor))
    return (int(color[0] * f), int(color[1] * f), int(color[2] * f))


def draw_glow_circle(
    surface: pygame.Surface,
    color: Color,
    pos: Point,
    radius: float,
    layers: int = 4,
    max_intensity: float = 0.45,
) -> None:
    """Render a soft additive neon bloom circle onto a BLEND_ADD glow surface."""
    ix, iy = int(pos[0]), int(pos[1])
    for i in range(layers, 0, -1):
        ratio = i / layers
        r = max(1, int(radius * (1.0 + ratio * 1.6)))
        intensity = max_intensity * ((1.0 - ratio * 0.75) ** 1.6)
        pygame.draw.circle(surface, scale_color(color, intensity), (ix, iy), r)


def draw_glow_line(
    surface: pygame.Surface,
    color: Color,
    start: Point,
    end: Point,
    width: int = 2,
    layers: int = 3,
    max_intensity: float = 0.4,
) -> None:
    """Render a soft additive neon bloom line onto a BLEND_ADD glow surface."""
    p1 = (int(start[0]), int(start[1]))
    p2 = (int(end[0]), int(end[1]))
    for i in range(layers, 0, -1):
        w = width + i * 4
        intensity = max_intensity * (1.0 / (i + 0.5))
        pygame.draw.line(surface, scale_color(color, intensity), p1, p2, w)


def dist_point_to_segment(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    """Return shortest Euclidean distance from point P to line segment AB."""
    abx, aby = bx - ax, by - ay
    apx, apy = px - ax, py - ay
    ab_len_sq = abx * abx + aby * aby
    if ab_len_sq <= 1e-9:
        return math.hypot(apx, apy)
    t = max(0.0, min(1.0, (apx * abx + apy * aby) / ab_len_sq))
    closest_x = ax + t * abx
    closest_y = ay + t * aby
    return math.hypot(px - closest_x, py - closest_y)


def point_in_polygon(px: float, py: float, polygon: Sequence[Point]) -> bool:
    """Even-odd ray-casting test checking whether (px, py) lies inside polygon."""
    inside = False
    n = len(polygon)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > py) != (yj > py)) and (
            px < (xj - xi) * (py - yi) / ((yj - yi) if abs(yj - yi) > 1e-12 else 1e-12) + xi
        ):
            inside = not inside
        j = i
    return inside


class SoundBank:
    """Pure-Python procedural 16-bit stereo PCM audio synthesizer for Pygame."""

    def __init__(self, start_muted: bool = False) -> None:
        self.enabled = False
        self.muted = start_muted
        self.hum_channel: Optional[pygame.mixer.Channel] = None
        self.hum_volume = 0.0

        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=SAMPLE_RATE, size=-16, channels=2, buffer=512)
            pygame.mixer.set_num_channels(16)
            self.enabled = True
        except pygame.error:
            self.enabled = False
            return

        pentatonic_freqs = [523.25, 587.33, 659.25, 783.99, 880.00, 1046.50, 1174.66, 1318.51]
        self.node_chimes = [self._synth_chime(f) for f in pentatonic_freqs]
        self.tether_hum = self._synth_tether_hum()
        self.collapse_empty = self._synth_collapse_empty()
        self.collapse_boom = self._synth_collapse_boom(heavy=False)
        self.collapse_mega = self._synth_collapse_boom(heavy=True)
        self.supernova_blast = self._synth_supernova()
        self.stasis_pulse = self._synth_stasis()
        self.thread_snap = self._synth_snap()
        self.player_hit = self._synth_hit()
        self.boss_spawn = self._synth_boss_spawn()
        self.core_shatter = self._synth_core_shatter()
        self.boss_defeat = self._synth_boss_defeat()

        self.hum_channel = pygame.mixer.Channel(0)
        self.hum_channel.set_volume(0.0)
        self.hum_channel.play(self.tether_hum, loops=-1)

    @staticmethod
    def _pack_stereo(samples_l: Sequence[float], samples_r: Sequence[float]) -> pygame.mixer.Sound:
        buf = array.array("h")
        for l_val, r_val in zip(samples_l, samples_r):
            clamped_l = max(-32767, min(32767, int(l_val * 32767.0)))
            clamped_r = max(-32767, min(32767, int(r_val * 32767.0)))
            buf.append(clamped_l)
            buf.append(clamped_r)
        return pygame.mixer.Sound(buffer=buf.tobytes())

    def _synth_chime(self, freq: float) -> pygame.mixer.Sound:
        duration = 0.42
        total = int(SAMPLE_RATE * duration)
        left, right = [], []
        for i in range(total):
            t = i / SAMPLE_RATE
            attack = min(1.0, t / 0.006)
            env = attack * math.exp(-t * 7.8)
            overtone_env = attack * math.exp(-t * 14.0)

            s1 = math.sin(math.tau * freq * t)
            s2 = 0.35 * math.sin(math.tau * (freq * 2.0) * t + 0.4) * overtone_env
            s3 = 0.15 * math.sin(math.tau * (freq * 3.01) * t) * overtone_env
            shimmer = math.sin(math.tau * (freq * 1.003) * t) * 0.25

            left.append((s1 + s2 + s3 + shimmer) * env * 0.32)
            right.append((s1 + s2 + s3 - shimmer) * env * 0.32)
        return self._pack_stereo(left, right)

    def _synth_tether_hum(self) -> pygame.mixer.Sound:
        duration = 1.0
        total = int(SAMPLE_RATE * duration)
        left, right = [], []
        for i in range(total):
            t = i / SAMPLE_RATE
            lfo = 0.82 + 0.18 * math.sin(math.tau * 3.0 * t)
            root = math.sin(math.tau * 110.0 * t)
            fifth = 0.45 * math.sin(math.tau * 165.0 * t)
            octave = 0.22 * math.sin(math.tau * 220.0 * t + math.sin(math.tau * 2.0 * t) * 0.5)
            air_l = 0.12 * math.sin(math.tau * 331.0 * t)
            air_r = 0.12 * math.sin(math.tau * 329.0 * t)

            base = (root + fifth + octave) * lfo * 0.24
            left.append(base + air_l * lfo)
            right.append(base + air_r * lfo)
        return self._pack_stereo(left, right)

    def _synth_collapse_empty(self) -> pygame.mixer.Sound:
        duration = 0.45
        total = int(SAMPLE_RATE * duration)
        freqs = (523.25, 659.25, 987.77)
        left, right = [], []
        for i in range(total):
            t = i / SAMPLE_RATE
            env = min(1.0, t / 0.015) * math.exp(-t * 6.5)
            sig_l = sum(math.sin(math.tau * f * t + idx * 0.5) for idx, f in enumerate(freqs)) / 3.0
            sig_r = sum(math.sin(math.tau * (f * 1.004) * t) for f in freqs) / 3.0
            left.append(sig_l * env * 0.30)
            right.append(sig_r * env * 0.30)
        return self._pack_stereo(left, right)

    def _synth_collapse_boom(self, heavy: bool = False) -> pygame.mixer.Sound:
        duration = 0.85 if heavy else 0.65
        total = int(SAMPLE_RATE * duration)
        chord = (261.63, 329.63, 392.00, 493.88, 587.33)
        phase = 0.0
        rng = random.Random(42)
        left, right = [], []

        for i in range(total):
            t = i / SAMPLE_RATE
            sub_freq = (145.0 if heavy else 125.0) * math.exp(-t * 6.2) + 34.0
            phase += math.tau * sub_freq / SAMPLE_RATE
            sub_env = min(1.0, t / 0.008) * math.exp(-t * (3.6 if heavy else 4.8))
            sub = math.tanh(math.sin(phase) * (1.8 if heavy else 1.4)) * sub_env * 0.55

            chord_env = min(1.0, t / 0.03) * math.exp(-t * 4.2)
            ch_l = sum(math.sin(math.tau * f * t + k) for k, f in enumerate(chord)) / len(chord)
            ch_r = sum(math.sin(math.tau * (f * 1.005) * t - k) for k, f in enumerate(chord)) / len(chord)

            noise_env = math.exp(-t * 16.0)
            spark = (rng.uniform(-1.0, 1.0) * 0.28) * noise_env

            left.append(sub + ch_l * chord_env * 0.36 + spark)
            right.append(sub + ch_r * chord_env * 0.36 - spark)
        return self._pack_stereo(left, right)

    def _synth_supernova(self) -> pygame.mixer.Sound:
        duration = 0.78
        total = int(SAMPLE_RATE * duration)
        phase = 0.0
        rng = random.Random(19)
        left, right = [], []
        for i in range(total):
            t = i / SAMPLE_RATE
            freq = 190.0 * math.exp(-t * 5.4) + 32.0
            phase += math.tau * freq / SAMPLE_RATE
            env = min(1.0, t / 0.006) * math.exp(-t * 3.4)

            blast = math.tanh(math.sin(phase) * 2.5) * 0.58
            brass = (
                math.sin(math.tau * 220.0 * t) * 0.24
                + math.sin(math.tau * 330.0 * t) * 0.18
            ) * math.exp(-t * 4.5)
            flare = rng.uniform(-1.0, 1.0) * 0.32 * math.exp(-t * 11.0)

            left.append((blast + brass + flare) * env * 0.52)
            right.append((blast + brass - flare) * env * 0.52)
        return self._pack_stereo(left, right)

    def _synth_stasis(self) -> pygame.mixer.Sound:
        duration = 0.56
        total = int(SAMPLE_RATE * duration)
        bells = (1567.98, 1318.51, 1046.50, 783.99)
        left, right = [], []
        for i in range(total):
            t = i / SAMPLE_RATE
            sig_l, sig_r = 0.0, 0.0
            for idx, f in enumerate(bells):
                delay = idx * 0.045
                if t >= delay:
                    lt = t - delay
                    env = min(1.0, lt / 0.005) * math.exp(-lt * 8.5)
                    sig_l += math.sin(math.tau * f * lt) * env
                    sig_r += math.sin(math.tau * (f * 1.006) * lt) * env
            left.append(sig_l * 0.14)
            right.append(sig_r * 0.14)
        return self._pack_stereo(left, right)

    def _synth_snap(self) -> pygame.mixer.Sound:
        duration = 0.32
        total = int(SAMPLE_RATE * duration)
        phase = 0.0
        rng = random.Random(99)
        left, right = [], []

        for i in range(total):
            t = i / SAMPLE_RATE
            freq = 920.0 * math.exp(-t * 11.5) + 75.0
            phase += math.tau * freq / SAMPLE_RATE
            env = min(1.0, t / 0.003) * math.exp(-t * 10.5)

            zap = math.tanh(math.sin(phase) * 2.6) * 0.55
            crackle = rng.uniform(-1.0, 1.0) * 0.45 * math.exp(-t * 14.0)

            left.append((zap + crackle) * env * 0.42)
            right.append((zap - crackle) * env * 0.42)
        return self._pack_stereo(left, right)

    def _synth_hit(self) -> pygame.mixer.Sound:
        duration = 0.38
        total = int(SAMPLE_RATE * duration)
        phase = 0.0
        left, right = [], []
        for i in range(total):
            t = i / SAMPLE_RATE
            freq = 160.0 * math.exp(-t * 7.5) + 45.0
            phase += math.tau * freq / SAMPLE_RATE
            env = min(1.0, t / 0.005) * math.exp(-t * 7.5)
            dissonance = math.sin(phase) + 0.5 * math.sin(phase * 1.414)
            left.append(dissonance * env * 0.35)
            right.append(dissonance * env * 0.35)
        return self._pack_stereo(left, right)

    def _synth_boss_spawn(self) -> pygame.mixer.Sound:
        duration = 1.25
        total = int(SAMPLE_RATE * duration)
        phase1, phase2 = 0.0, 0.0
        left, right = [], []
        for i in range(total):
            t = i / SAMPLE_RATE
            env = min(1.0, t / 0.18) * math.exp(-max(0.0, t - 0.45) * 2.6)
            pitch = 42.0 + 36.0 * math.sin(min(math.pi, (t / duration) * math.pi))
            phase1 += math.tau * pitch / SAMPLE_RATE
            phase2 += math.tau * (pitch * 1.498) / SAMPLE_RATE

            horn = math.tanh(math.sin(phase1) * 2.4) * 0.55 + math.sin(phase2) * 0.30
            shimmer = math.sin(math.tau * 220.0 * t) * 0.08 * math.sin(math.tau * 5.0 * t)
            left.append((horn + shimmer) * env * 0.48)
            right.append((horn - shimmer) * env * 0.48)
        return self._pack_stereo(left, right)

    def _synth_core_shatter(self) -> pygame.mixer.Sound:
        duration = 0.62
        total = int(SAMPLE_RATE * duration)
        phase = 0.0
        rng = random.Random(77)
        left, right = [], []
        for i in range(total):
            t = i / SAMPLE_RATE
            freq = 210.0 * math.exp(-t * 8.5) + 42.0
            phase += math.tau * freq / SAMPLE_RATE
            env = min(1.0, t / 0.004) * math.exp(-t * 5.2)

            body = math.tanh(math.sin(phase) * 2.2) * 0.52
            glass = (
                math.sin(math.tau * 1480.0 * t) * 0.25
                + math.sin(math.tau * 2190.0 * t) * 0.18
                + rng.uniform(-1.0, 1.0) * 0.35
            ) * math.exp(-t * 14.0)

            left.append((body + glass) * env * 0.48)
            right.append((body - glass) * env * 0.48)
        return self._pack_stereo(left, right)

    def _synth_boss_defeat(self) -> pygame.mixer.Sound:
        duration = 1.45
        total = int(SAMPLE_RATE * duration)
        chord = (130.81, 196.00, 261.63, 329.63, 392.00, 523.25, 659.25)
        phase = 0.0
        rng = random.Random(108)
        left, right = [], []
        for i in range(total):
            t = i / SAMPLE_RATE
            sub_freq = 110.0 * math.exp(-t * 3.8) + 28.0
            phase += math.tau * sub_freq / SAMPLE_RATE
            sub_env = min(1.0, t / 0.01) * math.exp(-t * 2.4)
            sub = math.tanh(math.sin(phase) * 2.2) * sub_env * 0.55

            fanfare_env = min(1.0, t / 0.06) * math.exp(-t * 2.1)
            ch_l = sum(math.sin(math.tau * f * t + idx * 0.3) for idx, f in enumerate(chord)) / len(chord)
            ch_r = sum(math.sin(math.tau * (f * 1.004) * t - idx * 0.3) for idx, f in enumerate(chord)) / len(chord)

            sparkle = rng.uniform(-1.0, 1.0) * 0.22 * math.exp(-t * 6.5)
            left.append(sub + ch_l * fanfare_env * 0.45 + sparkle)
            right.append(sub + ch_r * fanfare_env * 0.45 - sparkle)
        return self._pack_stereo(left, right)

    def toggle_mute(self) -> None:
        self.muted = not self.muted
        if self.enabled and self.hum_channel and self.muted:
            self.hum_channel.set_volume(0.0)

    def update_tether_hum(self, dt: float, active: bool, chain_len: int = 0) -> None:
        if not self.enabled or not self.hum_channel:
            return
        if self.muted or not active:
            target_vol = 0.0
        else:
            target_vol = min(0.52, 0.22 + chain_len * 0.05)

        rate = 1.0 - math.pow(0.001, dt)
        self.hum_volume += (target_vol - self.hum_volume) * rate
        self.hum_channel.set_volume(self.hum_volume)

    def play_node_chime(self, chain_index: int) -> None:
        if self.enabled and not self.muted:
            idx = min(len(self.node_chimes) - 1, max(0, chain_index))
            self.node_chimes[idx].play()

    def play_collapse(self, caught_count: int) -> None:
        if not self.enabled or self.muted:
            return
        if caught_count <= 0:
            self.collapse_empty.play()
        elif caught_count == 1:
            self.collapse_boom.play()
        else:
            self.collapse_mega.play()

    def play_supernova(self) -> None:
        if self.enabled and not self.muted:
            self.supernova_blast.play()

    def play_stasis(self) -> None:
        if self.enabled and not self.muted:
            self.stasis_pulse.play()

    def play_snap(self) -> None:
        if self.enabled and not self.muted:
            self.thread_snap.play()

    def play_hit(self) -> None:
        if self.enabled and not self.muted:
            self.player_hit.play()

    def play_boss_spawn(self) -> None:
        if self.enabled and not self.muted:
            self.boss_spawn.play()

    def play_core_shatter(self) -> None:
        if self.enabled and not self.muted:
            self.core_shatter.play()

    def play_boss_defeat(self) -> None:
        if self.enabled and not self.muted:
            self.boss_defeat.play()


class Particle:
    """Fading neon spark particle emitted during captures, blasts, and tether snaps."""

    def __init__(
        self, x: float, y: float, vx: float, vy: float, color: Color, radius: float, life: float
    ) -> None:
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.color = color
        self.radius = radius
        self.life = life
        self.max_life = life

    def update(self, dt: float) -> bool:
        self.x += self.vx * dt
        self.y += this_vy = self.vy * dt
        self.vx *= math.pow(0.18, dt)
        self.vy *= math.pow(0.18, dt)
        self.life -= dt
        return self.life > 0.0

    def draw(self, screen: pygame.Surface, glow_surf: pygame.Surface) -> None:
        alpha = max(0.0, self.life / self.max_life)
        r = max(1, int(self.radius * alpha))
        pos = (int(self.x), int(self.y))
        pygame.draw.circle(screen, scale_color(self.color, 0.3 + 0.7 * alpha), pos, r)
        if r >= 2:
            draw_glow_circle(glow_surf, self.color, pos, r * 1.5, layers=2, max_intensity=0.35 * alpha)


class Shockwave:
    """Expanding radial shockwave ring emitted by Supernova and Stasis Star Nodes."""

    def __init__(
        self, x: float, y: float, max_radius: float, color: Color, duration: float = 0.52
    ) -> None:
        self.x = x
        self.y = y
        self.max_radius = max_radius
        self.color = color
        self.duration = duration
        self.timer = duration

    def update(self, dt: float) -> bool:
        self.timer -= dt
        return self.timer > 0.0

    def draw(self, screen: pygame.Surface, glow_surf: pygame.Surface) -> None:
        progress = 1.0 - max(0.0, self.timer / self.duration)
        ease_out = 1.0 - (1.0 - progress) ** 3
        fade = 1.0 - progress

        pos = (int(self.x), int(self.y))
        outer_r = max(6, int(self.max_radius * ease_out))
        inner_r = max(4, int(self.max_radius * ease_out * 0.78))

        pygame.draw.circle(screen, scale_color(self.color, fade), pos, outer_r, 3)
        pygame.draw.circle(screen, scale_color(WHITE, fade * 0.75), pos, inner_r, 1)
        pygame.draw.circle(glow_surf, scale_color(self.color, fade * 0.45), pos, outer_r, 8)


class CollapsingPolygon:
    """Flash and inward collapse animation when a constellation loop closes."""

    def __init__(
        self, points: Sequence[Point], enemies_caught: int, color: Color = VIOLET_FLASH
    ) -> None:
        self.points = list(points)
        self.cx = sum(p[0] for p in points) / len(points)
        self.cy = sum(p[1] for p in points) / len(points)
        self.duration = 0.45 if enemies_caught > 0 else 0.28
        self.timer = self.duration
        self.enemies_caught = enemies_caught
        self.color = color

    def update(self, dt: float) -> bool:
        self.timer -= dt
        return self.timer > 0.0

    def draw(self, screen: pygame.Surface, glow_surf: pygame.Surface) -> None:
        progress = 1.0 - max(0.0, self.timer / self.duration)
        ease_in = progress * progress
        fade = 1.0 - progress

        shrunk = [
            (
                p[0] + (self.cx - p[0]) * ease_in * 0.85,
                p[1] + (self.cy - p[1]) * ease_in * 0.85,
            )
            for p in self.points
        ]

        if len(shrunk) >= 3:
            fill_intensity = (0.55 if self.enemies_caught > 0 else 0.25) * fade
            pygame.draw.polygon(glow_surf, scale_color(self.color, fill_intensity), shrunk)
            pygame.draw.polygon(screen, scale_color(CYAN_PLAYER, fade), shrunk, 3)
            for i in range(len(shrunk)):
                p1 = shrunk[i]
                p2 = shrunk[(i + 1) % len(shrunk)]
                draw_glow_line(glow_surf, self.color, p1, p2, width=3, layers=3, max_intensity=0.5 * fade)


class StarNode:
    """Star Node anchor supporting NORMAL, SUPERNOVA, and STASIS tactical variants."""

    def __init__(self, x: float, y: float, node_type: str = "NORMAL") -> None:
        self.x = x
        self.y = y
        self.target_x = x
        self.target_y = y
        self.node_type = node_type
        self.base_radius = 7
        self.pulse_phase = random.uniform(0, math.tau)
        self.spin_phase = random.uniform(0, math.tau)
        self.in_range = False
        self.is_chained = False
        self.is_anchor = False
        self.stasis_radius = 155.0

    @property
    def pos(self) -> Point:
        return (self.x, self.y)

    @property
    def primary_color(self) -> Color:
        if self.node_type == "SUPERNOVA":
            return SUPERNOVA_ORANGE
        if self.node_type == "STASIS":
            return STASIS_BLUE
        return GOLD_NODE

    def set_target(self, tx: float, ty: float) -> None:
        self.target_x = tx
        self.target_y = ty

    def update(self, dt: float, player_pos: Point, tether_range: float) -> None:
        self.pulse_phase = (self.pulse_phase + dt * 3.2) % math.tau
        self.spin_phase = (self.spin_phase + dt * 1.4) % math.tau
        lerp_rate = 1.0 - math.pow(0.04, dt)
        self.x += (self.target_x - self.x) * lerp_rate
        self.y += (self.target_y - self.y) * lerp_rate

        dist = math.hypot(self.x - player_pos[0], self.y - player_pos[1])
        self.in_range = dist <= tether_range

    def draw(self, screen: pygame.Surface, glow_surf: pygame.Surface) -> None:
        pos = (int(self.x), int(self.y))
        pulse = math.sin(self.pulse_phase)
        color = self.primary_color

        if self.node_type == "STASIS":
            field_r = int(self.stasis_radius + pulse * 3.0)
            pygame.draw.circle(screen, scale_color(STASIS_BLUE, 0.24), pos, field_r, 1)
            pygame.draw.circle(glow_surf, scale_color(STASIS_BLUE, 0.08), pos, field_r, 6)
            for i in range(6):
                ang = self.spin_phase * 0.5 + i * (math.tau / 6.0)
                mx = int(self.x + math.cos(ang) * field_r)
                my = int(self.y + math.sin(ang) * field_r)
                pygame.draw.circle(screen, scale_color(STASIS_BLUE, 0.55), (mx, my), 2)

        if self.node_type == "SUPERNOVA":
            corona_r = int(17 + pulse * 3.5)
            pygame.draw.circle(screen, scale_color(SUPERNOVA_ORANGE, 0.45), pos, corona_r, 1)

        glow_radius = self.base_radius * (2.0 if self.is_chained else 1.45)
        glow_intensity = 0.60 if self.is_chained else 0.36
        draw_glow_circle(glow_surf, color, pos, glow_radius, layers=4, max_intensity=glow_intensity)

        if self.in_range:
            ring_r = int(22 + pulse * 4)
            ring_color = CYAN_PLAYER if self.is_anchor else color
            pygame.draw.circle(screen, scale_color(ring_color, 0.7), pos, ring_r, 1)
            draw_glow_circle(glow_surf, ring_color, pos, ring_r * 0.7, layers=2, max_intensity=0.22)

        if self.is_anchor:
            anchor_r = int(16 + pulse * 2.5)
            pygame.draw.circle(screen, CYAN_PLAYER, pos, anchor_r, 2)

        r = self.base_radius + (2 if self.is_chained else 0)

        if self.node_type == "SUPERNOVA":
            star_pts = []
            for i in range(16):
                ang = self.spin_phase + i * (math.tau / 16.0)
                rad = (r + 5) if i % 2 == 0 else (r - 2)
                star_pts.append((self.x + math.cos(ang) * rad, self.y + math.sin(ang) * rad))
            pygame.draw.polygon(screen, SUPERNOVA_ORANGE, star_pts)
            pygame.draw.circle(screen, GOLD_NODE, pos, max(3, r // 2 + 1))
            pygame.draw.circle(screen, WHITE, pos, max(2, r // 2))
        elif self.node_type == "STASIS":
            crystal_pts = []
            for i in range(12):
                ang = -self.spin_phase + i * (math.tau / 12.0)
                rad = (r + 4) if i % 2 == 0 else (r - 2)
                crystal_pts.append((self.x + math.cos(ang) * rad, self.y + math.sin(ang) * rad))
            pygame.draw.polygon(screen, STASIS_BLUE, crystal_pts)
            pygame.draw.circle(screen, WHITE, pos, max(2, r // 2))
        else:
            diamond = [
                (pos[0], pos[1] - r - 3),
                (pos[0] + r + 3, pos[1]),
                (pos[0], pos[1] + r + 3),
                (pos[0] - r - 3, pos[1]),
            ]
            pygame.draw.polygon(screen, GOLD_NODE, diamond)
            pygame.draw.circle(screen, WHITE, pos, max(2, r // 2))


class Player:
    """Luminous player spark with smooth inertia drift and motion trail."""

    def __init__(self, x: float, y: float) -> None:
        self.x = x
        self.y = y
        self.vx = 0.0
        self.vy = 0.0
        self.radius = 8
        self.trail: List[Point] = []
        self.stun_timer = 0.0
        self.invuln_timer = 0.0
        self.tether_range = 78.0
        self.auto_link_range = 42.0

    @property
    def pos(self) -> Point:
        return (self.x, self.y)

    def reset(self, x: float, y: float) -> None:
        self.x = x
        self.y = y
        self.vx = 0.0
        self.vy = 0.0
        self.trail.clear()
        self.stun_timer = 0.0
        self.invuln_timer = 0.0

    def update(
        self, dt: float, keys: pygame.key.ScancodeWrapper, mouse_pos: Point, mouse_active: bool
    ) -> None:
        if self.stun_timer > 0.0:
            self.stun_timer = max(0.0, self.stun_timer - dt)
        if self.invuln_timer > 0.0:
            self.invuln_timer = max(0.0, self.invuln_timer - dt)

        ax, ay = 0.0, 0.0
        if self.stun_timer <= 0.0:
            if keys[pygame.K_a] or keys[pygame.K_LEFT]:
                ax -= 1.0
            if keys[pygame.K_d] or keys[pygame.K_RIGHT]:
                ax += 1.0
            if keys[pygame.K_w] or keys[pygame.K_UP]:
                ay -= 1.0
            if keys[pygame.K_s] or keys[pygame.K_DOWN]:
                ay += 1.0

            if ax != 0.0 or ay != 0.0:
                mag = math.hypot(ax, ay)
                ax = (ax / mag) * 2400.0
                ay = (ay / mag) * 2400.0
            elif mouse_active:
                dx = mouse_pos[0] - self.x
                dy = mouse_pos[1] - self.y
                ax = dx * 16.0
                ay = dy * 16.0

        self.vx += ax * dt
        self.vy += ay * dt

        damping = math.pow(0.015 if self.stun_timer > 0.0 else 0.025, dt)
        self.vx *= damping
        self.vy *= damping

        speed = math.hypot(self.vx, self.vy)
        max_speed = 680.0
        if speed > max_speed:
            scale = max_speed / speed
            self.vx *= scale
            self.vy *= scale

        self.x += self.vx * dt
        self.y += self.vy * dt

        pad = 24
        if self.x < pad:
            self.x = pad
            self.vx = abs(self.vx) * 0.5
        elif self.x > WIDTH - pad:
            self.x = WIDTH - pad
            self.vx = -abs(self.vx) * 0.5

        if self.y < pad:
            self.y = pad
            self.vy = abs(self.vy) * 0.5
        elif self.y > HEIGHT - pad:
            self.y = HEIGHT - pad
            self.vy = -abs(self.vy) * 0.5

        self.trail.append((self.x, self.y))
        if len(self.trail) > 14:
            self.trail.pop(0)

    def draw(self, screen: pygame.Surface, glow_surf: pygame.Surface) -> None:
        if self.invuln_timer > 0.0 and int(self.invuln_timer * 18) % 2 == 0:
            return

        color = (120, 140, 160) if self.stun_timer > 0.0 else CYAN_PLAYER

        for i in range(1, len(self.trail)):
            frac = i / len(self.trail)
            w = max(1, int(self.radius * 1.3 * frac))
            pygame.draw.line(screen, scale_color(color, frac * 0.55), self.trail[i - 1], self.trail[i], w)

        pos = (int(self.x), int(self.y))
        draw_glow_circle(glow_surf, color, pos, self.radius * 2.1, layers=4, max_intensity=0.5)
        pygame.draw.circle(screen, color, pos, self.radius)
        pygame.draw.circle(screen, WHITE, pos, max(2, self.radius // 2))


class Enemy:
    """Void Drifter (or Leviathan-spawned Void Orb) that patrols and homes on active tethers."""

    def __init__(
        self,
        x: float,
        y: float,
        speed_scale: float = 1.0,
        seeker: bool = False,
        is_boss_orb: bool = False,
        vx: Optional[float] = None,
        vy: Optional[float] = None,
    ) -> None:
        self.x = x
        self.y = y
        angle = random.uniform(0, math.tau)
        base_speed = (145.0 if is_boss_orb else random.uniform(75.0, 120.0)) * speed_scale
        self.vx = vx if vx is not None else math.cos(angle) * base_speed
        self.vy = vy if vy is not None else math.sin(angle) * base_speed
        self.base_speed = base_speed
        self.radius = 9 if is_boss_orb else (10 if seeker else 11)
        self.seeker = seeker
        self.is_boss_orb = is_boss_orb
        self.spin = random.uniform(0, math.tau)
        self.spin_speed = random.uniform(2.5, 4.5) * (1 if random.random() < 0.5 else -1)
        self.slow_multiplier = 1.0
        self.chill_timer = 0.0

    @property
    def pos(self) -> Point:
        return (self.x, self.y)

    def update(
        self, dt: float, tether_target: Optional[Point] = None, in_stasis_field: bool = False
    ) -> None:
        if self.chill_timer > 0.0:
            self.chill_timer = max(0.0, self.chill_timer - dt)

        if in_stasis_field:
            self.slow_multiplier = 0.38
        elif self.chill_timer > 0.0:
            self.slow_multiplier = 0.45
        else:
            self.slow_multiplier = 1.0

        eff_dt = dt * self.slow_multiplier
        self.spin = (self.spin + self.spin_speed * eff_dt) % math.tau

        if tether_target is not None:
            tx, ty = tether_target
            dx = tx - self.x
            dy = ty - self.y
            dist = math.hypot(dx, dy)
            if dist > 1.0:
                pull = 175.0 if (self.seeker or self.is_boss_orb) else 65.0
                self.vx += (dx / dist) * pull * eff_dt
                self.vy += (dy / dist) * pull * eff_dt

        speed = math.hypot(self.vx, self.vy)
        if speed > 1e-5:
            target_speed = self.base_speed * (1.15 if (self.seeker and tether_target) else 1.0)
            self.vx = (self.vx / speed) * target_speed
            self.vy = (self.vy / speed) * target_speed

        self.x += self.vx * eff_dt
        self.y += self.vy * eff_dt

        margin = 28
        if self.x < margin:
            self.x = margin
            self.vx = abs(self.vx)
        elif self.x > WIDTH - margin:
            self.x = WIDTH - margin
            self.vx = -abs(self.vx)

        if self.y < margin:
            self.y = margin
            self.vy = abs(self.vy)
        elif self.y > HEIGHT - margin:
            self.y = HEIGHT - margin
            self.vy = -abs(self.vy)

    def draw(self, screen: pygame.Surface, glow_surf: pygame.Surface) -> None:
        pos = (int(self.x), int(self.y))
        color = CRIMSON_BOSS if self.is_boss_orb else MAGENTA_ENEMY
        draw_glow_circle(glow_surf, color, pos, self.radius * 1.9, layers=3, max_intensity=0.45)

        if self.slow_multiplier < 0.99:
            pygame.draw.circle(screen, STASIS_BLUE, pos, self.radius + 5, 1)
            draw_glow_circle(glow_surf, STASIS_BLUE, pos, self.radius * 1.5, layers=2, max_intensity=0.25)

        if self.is_boss_orb:
            pygame.draw.circle(screen, CRIMSON_BOSS, pos, self.radius)
            pygame.draw.circle(screen, GOLD_NODE, pos, max(3, self.radius // 2))
            return

        sides = 3 if self.seeker else 4
        verts = []
        for i in range(sides):
            ang = self.spin + (i * math.tau / sides)
            verts.append((self.x + math.cos(ang) * (self.radius + 3), self.y + math.sin(ang) * (self.radius + 3)))
        pygame.draw.polygon(screen, color, verts)
        pygame.draw.polygon(screen, WHITE, verts, 1)


class OrbitalCore:
    """Vulnerable energy core orbiting the Void Leviathan; destroyed by polygon enclosure."""

    def __init__(self, angle_offset: float, base_orbit_radius: float) -> None:
        self.angle_offset = angle_offset
        self.base_orbit_radius = base_orbit_radius
        self.x = 0.0
        self.y = 0.0
        self.radius = 13
        self.alive = True
        self.spin = random.uniform(0, math.tau)

    @property
    def pos(self) -> Point:
        return (self.x, self.y)

    def update(
        self, dt: float, center_x: float, center_y: float, orbit_angle: float, breath_offset: float
    ) -> None:
        self.spin = (self.spin - dt * 3.6) % math.tau
        r = self.base_orbit_radius + breath_offset
        ang = orbit_angle + self.angle_offset
        self.x = center_x + math.cos(ang) * r
        self.y = center_y + math.sin(ang) * r

    def draw(self, screen: pygame.Surface, glow_surf: pygame.Surface, boss_pos: Point) -> None:
        if not self.alive:
            return
        pos = (int(self.x), int(self.y))

        draw_glow_line(glow_surf, CRIMSON_BOSS, boss_pos, self.pos, width=2, layers=2, max_intensity=0.35)
        pygame.draw.line(screen, scale_color(CRIMSON_BOSS, 0.7), boss_pos, self.pos, 2)

        draw_glow_circle(glow_surf, GOLD_NODE, pos, self.radius * 1.9, layers=4, max_intensity=0.5)
        pygame.draw.circle(screen, scale_color(GOLD_NODE, 0.55), pos, self.radius + 6, 1)

        tri = []
        for i in range(3):
            a = self.spin + i * (math.tau / 3.0)
            tri.append((self.x + math.cos(a) * (self.radius + 3), self.y + math.sin(a) * (self.radius + 3)))
        pygame.draw.polygon(screen, CRIMSON_BOSS, tri)
        pygame.draw.polygon(screen, GOLD_NODE, tri, 2)
        pygame.draw.circle(screen, WHITE, pos, 4)


class VoidLeviathan:
    """Multi-core cosmic boss spawning every 3 waves."""

    def __init__(self, wave_tier: int) -> None:
        self.wave_tier = wave_tier
        self.max_cores = min(6, 2 + wave_tier)
        self.orbit_radius = 86.0
        self.radius = 32

        self.x = WIDTH * 0.5
        self.y = 140.0
        self.target_x = WIDTH * 0.5
        self.target_y = HEIGHT * 0.5
        self.retarget_timer = 2.0

        self.orbit_angle = 0.0
        self.orbit_speed = 0.72 + min(0.45, wave_tier * 0.08)
        self.breath_phase = 0.0
        self.hull_spin = 0.0
        self.stagger_timer = 0.0

        self.attack_timer = 3.6
        self.charge_duration = 1.1
        self.is_charging = False

        self.cores = [
            OrbitalCore(i * (math.tau / self.max_cores), self.orbit_radius)
            for i in range(self.max_cores)
        ]

    @property
    def pos(self) -> Point:
        return (self.x, self.y)

    @property
    def alive_cores(self) -> List[OrbitalCore]:
        return [c for c in self.cores if c.alive]

    def _pick_new_waypoint(self) -> None:
        pad_x = 230
        pad_y = 195
        self.target_x = random.uniform(pad_x, WIDTH - pad_x)
        self.target_y = random.uniform(pad_y, HEIGHT - pad_y)
        self.retarget_timer = random.uniform(3.2, 4.8)

    def update(self, dt: float, player_pos: Point) -> List[Enemy]:
        if self.stagger_timer > 0.0:
            self.stagger_timer = max(0.0, self.stagger_timer - dt)

        speed_factor = 0.35 if self.stagger_timer > 0.0 else 1.0
        eff_dt = dt * speed_factor

        self.orbit_angle = (self.orbit_angle + self.orbit_speed * eff_dt) % math.tau
        self.breath_phase = (self.breath_phase + eff_dt * 2.2) % math.tau
        self.hull_spin = (self.hull_spin + eff_dt * 0.85) % math.tau

        self.retarget_timer -= eff_dt
        if self.retarget_timer <= 0.0 or math.hypot(self.target_x - self.x, self.target_y - self.y) < 35.0:
            self._pick_new_waypoint()

        dx = self.target_x - self.x
        dy = self.target_y - self.y
        dist = math.hypot(dx, dy)
        if dist > 1.0:
            move_speed = 72.0 + min(38.0, self.wave_tier * 8.0)
            self.x += (dx / dist) * move_speed * eff_dt
            self.y += (dy / dist) * move_speed * eff_dt

        breath_offset = math.sin(self.breath_phase) * 12.0
        for core in self.cores:
            if core.alive:
                core.update(eff_dt, self.x, self.y, self.orbit_angle, breath_offset)

        spawned_orbs: List[Enemy] = []
        if self.stagger_timer <= 0.0:
            self.attack_timer -= dt
            self.is_charging = 0.0 < self.attack_timer <= self.charge_duration

            if self.attack_timer <= 0.0:
                self.attack_timer = max(3.2, 4.8 - self.wave_tier * 0.25)
                self.is_charging = False
                aim = math.atan2(player_pos[1] - self.y, player_pos[0] - self.x)
                orb_count = 1 if self.wave_tier == 1 else 2
                spread = 0.28
                for k in range(orb_count):
                    offset = 0.0 if orb_count == 1 else (k - 0.5) * spread
                    ang = aim + offset
                    spd = 140.0 + self.wave_tier * 12.0
                    spawned_orbs.append(
                        Enemy(
                            self.x + math.cos(ang) * (self.radius + 8),
                            self.y + math.sin(ang) * (self.radius + 8),
                            speed_scale=1.0,
                            seeker=True,
                            is_boss_orb=True,
                            vx=math.cos(ang) * spd,
                            vy=math.sin(ang) * spd,
                        )
                    )
        else:
            self.is_charging = False

        return spawned_orbs

    def draw(self, screen: pygame.Surface, glow_surf: pygame.Surface) -> None:
        pos = (int(self.x), int(self.y))
        breath_r = int(self.orbit_radius + math.sin(self.breath_phase) * 12.0)

        pygame.draw.circle(screen, scale_color(CRIMSON_BOSS, 0.25), pos, breath_r, 1)

        for core in self.cores:
            core.draw(screen, glow_surf, self.pos)

        draw_glow_circle(glow_surf, CRIMSON_BOSS, pos, self.radius * 2.2, layers=5, max_intensity=0.55)
        draw_glow_circle(glow_surf, VIOLET_FLASH, pos, self.radius * 1.3, layers=3, max_intensity=0.45)

        outer_pts = []
        for i in range(12):
            ang = self.hull_spin + i * (math.tau / 12.0)
            r = self.radius + 8 if i % 2 == 0 else self.radius - 7
            outer_pts.append((self.x + math.cos(ang) * r, self.y + math.sin(ang) * r))
        pygame.draw.polygon(screen, (28, 12, 32), outer_pts)
        pygame.draw.polygon(screen, CRIMSON_BOSS, outer_pts, 2)

        inner_pts = []
        for i in range(6):
            ang = -self.hull_spin * 1.5 + i * (math.tau / 6.0)
            inner_pts.append((self.x + math.cos(ang) * (self.radius * 0.55), self.y + math.sin(ang) * (self.radius * 0.55)))
        pygame.draw.polygon(screen, VIOLET_FLASH, inner_pts, 2)

        eye_r = 9 if not self.is_charging else int(11 + 3 * math.sin(self.breath_phase * 6.0))
        pygame.draw.circle(screen, CRIMSON_BOSS, pos, eye_r)
        pygame.draw.circle(screen, WHITE, pos, 4)

        if self.stagger_timer > 0.0:
            pygame.draw.circle(screen, SUPERNOVA_ORANGE, pos, self.radius + 14, 2)
        elif self.is_charging:
            charge_frac = 1.0 - (self.attack_timer / self.charge_duration)
            ring_r = int(self.radius + 18 * (1.0 - charge_frac))
            pygame.draw.circle(screen, GOLD_NODE, pos, max(10, ring_r), 2)


class Game:
    """Main Constellation Weaver game loop, state machine, and renderer."""

    def __init__(self, fps: int = DEFAULT_FPS, start_muted: bool = False) -> None:
        pygame.mixer.pre_init(frequency=SAMPLE_RATE, size=-16, channels=2, buffer=512)
        pygame.init()
        pygame.display.set_caption("Constellation Weaver")
        self.screen = pygame.display.set_mode((WIDTH, HEIGHT))
        self.glow_surf = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        self.clock = pygame.time.Clock()
        self.target_fps = fps
        self.sfx = SoundBank(start_muted=start_muted)

        self.font_title = pygame.font.SysFont("consolas", 54, bold=True)
        self.font_large = pygame.font.SysFont("consolas", 30, bold=True)
        self.font_hud = pygame.font.SysFont("consolas", 22, bold=True)
        self.font_small = pygame.font.SysFont("consolas", 16)

        self.dust = [
            {
                "x": random.uniform(0, WIDTH),
                "y": random.uniform(0, HEIGHT),
                "depth": random.choice([0.25, 0.55]),
                "size": random.choice([1, 2]),
            }
            for _ in range(95)
        ]

        self.state = "TITLE"  # TITLE | PLAYING | GAME_OVER
        self.player = Player(WIDTH / 2, HEIGHT / 2)
        self.mouse_pos: Point = (WIDTH / 2, HEIGHT / 2)
        self.mouse_active = False

        self.nodes: List[StarNode] = []
        self.chain: List[StarNode] = []
        self.enemies: List[Enemy] = []
        self.particles: List[Particle] = []
        self.collapses: List[CollapsingPolygon] = []
        self.shockwaves: List[Shockwave] = []
        self.boss: Optional[VoidLeviathan] = None
        self.boss_banner_timer = 0.0

        self.score = 0
        self.combo = 1
        self.largest_polygon_combo = 0
        self.leviathans_banished = 0
        self.stability = 3
        self.max_stability = 3

        self.wave = 1
        self.wave_timer = 0.0
        self.wave_interval = 15.0
        self.enemy_spawn_timer = 0.0

        self.hit_stop_timer = 0.0
        self.shake_timer = 0.0
        self.shake_intensity = 0.0
        self.title_pulse = 0.0

        self._init_ambient_nodes(7)

    def _generate_node_positions(self, count: int) -> List[Point]:
        positions: List[Point] = []
        attempts = 0
        while len(positions) < count and attempts < 600:
            attempts += 1
            cand_x = random.uniform(ARENA_MARGIN + 30, WIDTH - ARENA_MARGIN - 30)
            cand_y = random.uniform(ARENA_MARGIN + 30, HEIGHT - ARENA_MARGIN - 30)
            if all(math.hypot(cand_x - px, cand_y - py) >= 135 for px, py in positions):
                positions.append((cand_x, cand_y))
        return positions

    def _assign_node_types(self, count: int) -> List[str]:
        if count <= 2:
            return ["NORMAL"] * count
        special_count = max(2, count // 3)
        supernova_n = max(1, special_count // 2)
        stasis_n = max(1, special_count - supernova_n)
        normal_n = max(0, count - supernova_n - stasis_n)
        types = (["SUPERNOVA"] * supernova_n) + (["STASIS"] * stasis_n) + (["NORMAL"] * normal_n)
        random.shuffle(types)
        return types

    def _init_ambient_nodes(self, count: int) -> None:
        positions = self._generate_node_positions(count)
        types = self._assign_node_types(len(positions))
        self.nodes = [StarNode(x, y, node_type=t) for (x, y), t in zip(positions, types)]

    def start_new_game(self) -> None:
        self.state = "PLAYING"
        self.score = 0
        self.combo = 1
        self.largest_polygon_combo = 0
        self.leviathans_banished = 0
        self.stability = self.max_stability
        self.wave = 1
        self.wave_timer = 0.0
        self.enemy_spawn_timer = 1.5
        self.hit_stop_timer = 0.0
        self.shake_timer = 0.0
        self.boss = None
        self.boss_banner_timer = 0.0

        self.player.reset(WIDTH / 2, HEIGHT / 2)
        self.chain.clear()
        self.enemies.clear()
        self.particles.clear()
        self.collapses.clear()
        self.shockwaves.clear()

        self._init_ambient_nodes(7)
        for _ in range(4):
            self._spawn_enemy()
        self.sfx.play_node_chime(0)

    def _spawn_enemy(self) -> None:
        x, y = 35.0, 35.0
        for _ in range(20):
            side = random.randint(0, 3)
            if side == 0:
                x, y = random.uniform(35, WIDTH - 35), 35.0
            elif side == 1:
                x, y = random.uniform(35, WIDTH - 35), HEIGHT - 35.0
            elif side == 2:
                x, y = 35.0, random.uniform(35, HEIGHT - 35)
            else:
                x, y = WIDTH - 35.0, random.uniform(35, HEIGHT - 35)

            if math.hypot(x - self.player.x, y - self.player.y) > 180:
                break

        speed_scale = 1.0 + (self.wave - 1) * 0.12
        seeker = self.wave >= 2 and random.random() < min(0.65, 0.25 + (self.wave - 2) * 0.1)
        self.enemies.append(Enemy(x, y, speed_scale=speed_scale, seeker=seeker))

    def _spawn_burst(
        self, x: float, y: float, color: Color, count: int = 32, speed_max: float = 280.0
    ) -> None:
        for _ in range(count):
            ang = random.uniform(0, math.tau)
            spd = random.uniform(45.0, speed_max)
            life = random.uniform(0.35, 0.85)
            rad = random.uniform(2.0, 4.5)
            self.particles.append(Particle(x, y, math.cos(ang) * spd, math.sin(ang) * spd, color, rad, life))

    def _trigger_shake(self, duration: float, intensity: float) -> None:
        self.shake_timer = max(self.shake_timer, duration)
        self.shake_intensity = max(self.shake_intensity, intensity)

    def _sync_node_flags(self) -> None:
        chained_set = set(self.chain)
        anchor = self.chain[0] if self.chain else None
        for node in self.nodes:
            node.is_chained = node in chained_set
            node.is_anchor = node is anchor

    def _attempt_tether_action(self, manual_trigger: bool = False) -> None:
        if self.player.stun_timer > 0.0:
            return

        max_r = self.player.tether_range if manual_trigger else self.player.auto_link_range
        closest_node: Optional[StarNode] = None
        closest_dist = max_r
        for node in self.nodes:
            d = math.hypot(node.x - self.player.x, node.y - self.player.y)
            if d <= closest_dist:
                closest_dist = d
                closest_node = node

        if closest_node is None:
            return

        if not self.chain:
            if manual_trigger:
                self.chain.append(closest_node)
                self.sfx.play_node_chime(0)
                self._spawn_burst(closest_node.x, closest_node.y, closest_node.primary_color, count=12, speed_max=140.0)
                self._sync_node_flags()
            return

        if closest_node is self.chain[-1]:
            return
        if len(self.chain) >= 2 and closest_node is self.chain[-2]:
            return

        if closest_node in self.chain:
            idx = self.chain.index(closest_node)
            loop_nodes = self.chain[idx:]
            if len(loop_nodes) >= 3:
                self._close_polygon(loop_nodes)
            return

        self.chain.append(closest_node)
        self.sfx.play_node_chime(len(self.chain) - 1)
        self._spawn_burst(closest_node.x, closest_node.y, closest_node.primary_color, count=14, speed_max=160.0)
        self._sync_node_flags()

    def _close_polygon(self, loop_nodes: List[StarNode]) -> None:
        poly_points = [n.pos for n in loop_nodes]
        survivors: List[Enemy] = []
        vaporized: List[Enemy] = []

        for enemy in self.enemies:
            if point_in_polygon(enemy.x, enemy.y, poly_points):
                vaporized.append(enemy)
            else:
                survivors.append(enemy)

        supernova_nodes = [n for n in loop_nodes if n.node_type == "SUPERNOVA"]
        stasis_nodes = [n for n in loop_nodes if n.node_type == "STASIS"]

        for sn_node in supernova_nodes:
            blast_radius = 235.0
            self.shockwaves.append(Shockwave(sn_node.x, sn_node.y, blast_radius, SUPERNOVA_ORANGE, duration=0.55))
            self._spawn_burst(sn_node.x, sn_node.y, SUPERNOVA_ORANGE, count=36, speed_max=360.0)
            self._spawn_burst(sn_node.x, sn_node.y, GOLD_NODE, count=18, speed_max=240.0)

            still_alive: List[Enemy] = []
            for enemy in survivors:
                if math.hypot(enemy.x - sn_node.x, enemy.y - sn_node.y) <= blast_radius:
                    vaporized.append(enemy)
                else:
                    still_alive.append(enemy)
            survivors = still_alive

            if self.boss is not None:
                if math.hypot(self.boss.x - sn_node.x, self.boss.y - sn_node.y) <= blast_radius + self.boss.radius:
                    self.boss.stagger_timer = max(self.boss.stagger_timer, 2.2)

        for st_node in stasis_nodes:
            frost_radius = 220.0
            self.shockwaves.append(Shockwave(st_node.x, st_node.y, frost_radius, STASIS_BLUE, duration=0.50))
            self._spawn_burst(st_node.x, st_node.y, STASIS_BLUE, count=28, speed_max=240.0)
            for enemy in survivors:
                if math.hypot(enemy.x - st_node.x, enemy.y - st_node.y) <= frost_radius:
                    enemy.chill_timer = max(enemy.chill_timer, 3.2)

        self.enemies = survivors
        caught_enemies = len(vaporized)

        shattered_cores: List[OrbitalCore] = []
        if self.boss is not None:
            for core in self.boss.alive_cores:
                if point_in_polygon(core.x, core.y, poly_points):
                    core.alive = False
                    shattered_cores.append(core)

        total_targets = caught_enemies + len(shattered_cores)
        if shattered_cores:
            collapse_color = CRIMSON_BOSS
        elif supernova_nodes:
            collapse_color = SUPERNOVA_ORANGE
        elif stasis_nodes:
            collapse_color = STASIS_BLUE
        else:
            collapse_color = VIOLET_FLASH

        self.collapses.append(CollapsingPolygon(poly_points, total_targets, color=collapse_color))

        if shattered_cores:
            self.sfx.play_core_shatter()
            for core in shattered_cores:
                self._spawn_burst(core.x, core.y, CRIMSON_BOSS, count=36, speed_max=340.0)
                self._spawn_burst(core.x, core.y, GOLD_NODE, count=20, speed_max=240.0)
        elif supernova_nodes:
            self.sfx.play_supernova()
        else:
            self.sfx.play_collapse(caught_enemies)

        if stasis_nodes:
            self.sfx.play_stasis()

        if total_targets > 0:
            geometric_mult = total_targets * total_targets
            base_pts = 100 * caught_enemies + 350 * len(shattered_cores)
            self.score += base_pts * geometric_mult * self.combo
            self.combo += total_targets
            self.largest_polygon_combo = max(self.largest_polygon_combo, total_targets)

            for enemy in vaporized:
                burst_col = SUPERNOVA_ORANGE if supernova_nodes else MAGENTA_ENEMY
                self._spawn_burst(enemy.x, enemy.y, burst_col, count=34, speed_max=320.0)
                self._spawn_burst(enemy.x, enemy.y, VIOLET_FLASH, count=14, speed_max=210.0)

            self.hit_stop_timer = 0.05 if (shattered_cores or supernova_nodes) else 0.04
            base_shake = 7.5 if supernova_nodes else 5.5
            self._trigger_shake(
                0.28 if (shattered_cores or supernova_nodes) else 0.24,
                min(16.0, base_shake + total_targets * 2.5),
            )
        else:
            self.score += 15 * len(loop_nodes)
            self._trigger_shake(0.14 if supernova_nodes else 0.08, 5.0 if supernova_nodes else 2.5)

        if self.boss is not None and len(self.boss.alive_cores) == 0:
            self._defeat_boss()

        self.chain.clear()
        self._sync_node_flags()

    def _defeat_boss(self) -> None:
        assert self.boss is not None
        bx, by = self.boss.pos
        tier = self.boss.wave_tier
        self.sfx.play_boss_defeat()

        for radius_scale in (1.0, 0.65):
            ring = [
                (bx + math.cos(a) * 120 * radius_scale, by + math.sin(a) * 120 * radius_scale)
                for a in [i * (math.tau / 8.0) for i in range(8)]
            ]
            self.collapses.append(CollapsingPolygon(ring, 5, color=CRIMSON_BOSS))

        self._spawn_burst(bx, by, CRIMSON_BOSS, count=55, speed_max=400.0)
        self._spawn_burst(bx, by, GOLD_NODE, count=40, speed_max=320.0)
        self._spawn_burst(bx, by, CYAN_PLAYER, count=30, speed_max=260.0)

        self.enemies = [e for e in self.enemies if not e.is_boss_orb]

        self.score += 1000 * tier * self.combo
        self.leviathans_banished += 1
        if self.stability < self.max_stability:
            self.stability += 1

        self.hit_stop_timer = 0.075
        self._trigger_shake(0.45, 18.0)
        self.boss = None

    def _snap_tether(self, impact_pos: Optional[Point] = None) -> None:
        self.sfx.play_snap()
        if self.chain:
            pts = [n.pos for n in self.chain] + [self.player.pos]
            for i in range(len(pts) - 1):
                mx = (pts[i][0] + pts[i + 1][0]) * 0.5
                my = (pts[i][1] + pts[i + 1][1]) * 0.5
                self._spawn_burst(mx, my, CYAN_PLAYER, count=16, speed_max=220.0)
        if impact_pos:
            self._spawn_burst(impact_pos[0], impact_pos[1], MAGENTA_ENEMY, count=28, speed_max=260.0)

        self.chain.clear()
        self._sync_node_flags()
        self.combo = 1
        self.player.stun_timer = 0.55
        self._trigger_shake(0.22, 9.0)
        self._damage_stability(play_sound=False)

    def _damage_stability(self, play_sound: bool = True) -> None:
        if self.player.invuln_timer > 0.0:
            return
        if play_sound:
            self.sfx.play_hit()
        self.stability -= 1
        self.player.invuln_timer = 1.25
        if self.stability <= 0:
            self.stability = 0
            self.state = "GAME_OVER"

    def _escalate_wave(self) -> None:
        self.wave += 1
        target_node_count = min(12, 7 + (self.wave - 1))
        new_positions = self._generate_node_positions(target_node_count)
        new_types = self._assign_node_types(len(new_positions))

        for i, node in enumerate(self.nodes):
            if i < len(new_positions):
                node.set_target(*new_positions[i])
                node.node_type = new_types[i]

        for i in range(len(self.nodes), len(new_positions)):
            nx, ny = new_positions[i]
            new_node = StarNode(WIDTH / 2, HEIGHT / 2, node_type=new_types[i])
            new_node.set_target(nx, ny)
            self.nodes.append(new_node)

        if self.wave % 3 == 0:
            self.boss = VoidLeviathan(wave_tier=self.wave // 3)
            self.boss_banner_timer = 2.6
            self.sfx.play_boss_spawn()
            self._trigger_shake(0.35, 11.0)
        else:
            for _ in range(min(4, 1 + self.wave // 2)):
                self._spawn_enemy()

    def _get_tether_midpoint(self) -> Optional[Point]:
        if not self.chain:
            return None
        pts = [n.pos for n in self.chain] + [self.player.pos]
        sx = sum(p[0] for p in pts) / len(pts)
        sy = sum(p[1] for p in pts) / len(pts)
        return (sx, sy)

    def update(self, dt: float) -> None:
        self.title_pulse = (self.title_pulse + dt * 2.4) % math.tau

        if self.boss_banner_timer > 0.0:
            self.boss_banner_timer = max(0.0, self.boss_banner_timer - dt)

        is_tether_active = self.state == "PLAYING" and len(self.chain) > 0
        self.sfx.update_tether_hum(dt, active=is_tether_active, chain_len=len(self.chain))

        for mote in self.dust:
            mote["x"] -= (14.0 * mote["depth"] + self.player.vx * 0.03 * mote["depth"]) * dt
            mote["y"] += (6.0 * mote["depth"] - self.player.vy * 0.03 * mote["depth"]) * dt
            mote["x"] %= WIDTH
            mote["y"] %= HEIGHT

        if self.shake_timer > 0.0:
            self.shake_timer = max(0.0, self.shake_timer - dt)

        if self.hit_stop_timer > 0.0:
            self.hit_stop_timer = max(0.0, self.hit_stop_timer - dt)
            return

        self.particles = [p for p in self.particles if p.update(dt)]
        self.collapses = [c for c in self.collapses if c.update(dt)]
        self.shockwaves = [s for s in self.shockwaves if s.update(dt)]

        if self.state == "TITLE":
            for node in self.nodes:
                node.update(dt, (WIDTH / 2, HEIGHT / 2), 0.0)
            if random.random() < dt * 8.0 and self.nodes:
                n = random.choice(self.nodes)
                self._spawn_burst(n.x, n.y, n.primary_color, count=2, speed_max=45.0)
            return

        if self.state == "GAME_OVER":
            for node in self.nodes:
                node.update(dt, self.player.pos, 0.0)
            return

        keys = pygame.key.get_pressed()
        self.player.update(dt, keys, self.mouse_pos, self.mouse_active)

        for node in self.nodes:
            node.update(dt, self.player.pos, self.player.tether_range)

        if self.chain:
            self._attempt_tether_action(manual_trigger=False)

        if self.boss is None:
            self.wave_timer += dt
            if self.wave_timer >= self.wave_interval:
                self.wave_timer -= self.wave_interval
                self._escalate_wave()

        self.enemy_spawn_timer -= dt
        max_enemies = 4 if self.boss is not None else min(16, 4 + self.wave * 2)
        if self.enemy_spawn_timer <= 0.0:
            if len(self.enemies) < max_enemies:
                self._spawn_enemy()
            self.enemy_spawn_timer = max(1.4, 3.6 - self.wave * 0.25)

        active_segments: List[Tuple[Point, Point]] = []
        if self.chain:
            pts = [n.pos for n in self.chain] + [self.player.pos]
            active_segments = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]

        if self.boss is not None:
            new_orbs = self.boss.update(dt, self.player.pos)
            self.enemies.extend(new_orbs)

            hazards = [(self.boss.x, self.boss.y, self.boss.radius - 4)] + [
                (c.x, c.y, c.radius) for c in self.boss.alive_cores
            ]

            for hx, hy, hr in hazards:
                if active_segments:
                    snapped = False
                    for p1, p2 in active_segments:
                        if dist_point_to_segment(hx, hy, p1[0], p1[1], p2[0], p2[1]) <= hr:
                            self._snap_tether(impact_pos=(hx, hy))
                            active_segments.clear()
                            snapped = True
                            break
                    if snapped:
                        break

                if math.hypot(hx - self.player.x, hy - self.player.y) <= hr + self.player.radius - 2:
                    if self.chain:
                        self._snap_tether(impact_pos=(hx, hy))
                        active_segments.clear()
                    elif self.player.invuln_timer <= 0.0:
                        self._spawn_burst(self.player.x, self.player.y, CRIMSON_BOSS, count=26, speed_max=230.0)
                        self._trigger_shake(0.20, 8.0)
                        self._damage_stability(play_sound=True)

        stasis_fields = [(n.x, n.y, n.stasis_radius) for n in self.nodes if n.node_type == "STASIS"]
        tether_target = self._get_tether_midpoint()

        for enemy in self.enemies:
            in_stasis = any(math.hypot(enemy.x - sx, enemy.y - sy) <= sr for sx, sy, sr in stasis_fields)
            enemy.update(dt, tether_target=tether_target, in_stasis_field=in_stasis)

            if active_segments:
                snapped = False
                for p1, p2 in active_segments:
                    if dist_point_to_segment(enemy.x, enemy.y, p1[0], p1[1], p2[0], p2[1]) <= enemy.radius + 2:
                        self._snap_tether(impact_pos=enemy.pos)
                        active_segments.clear()
                        snapped = True
                        break
                if snapped:
                    break

            if math.hypot(enemy.x - self.player.x, enemy.y - self.player.y) <= enemy.radius + self.player.radius - 2:
                if self.chain:
                    self._snap_tether(impact_pos=enemy.pos)
                    active_segments.clear()
                elif self.player.invuln_timer <= 0.0:
                    self._spawn_burst(self.player.x, self.player.y, MAGENTA_ENEMY, count=24, speed_max=220.0)
                    self._trigger_shake(0.18, 7.0)
                    self._damage_stability(play_sound=True)

    def _draw_hud(self) -> None:
        score_surf = self.font_hud.render(f"SCORE  {self.score:,}", True, WHITE)
        self.screen.blit(score_surf, (24, 20))

        combo_color = CYAN_PLAYER if self.combo > 1 else DIM_TEXT
        combo_surf = self.font_small.render(f"COMBO  x{self.combo}", True, combo_color)
        self.screen.blit(combo_surf, (24, 50))

        wave_color = CRIMSON_BOSS if self.boss is not None else GOLD_NODE
        wave_surf = self.font_small.render(f"WAVE {self.wave}", True, wave_color)
        self.screen.blit(wave_surf, (150, 50))

        bar_w = 195
        bar_h = 3
        pygame.draw.rect(self.screen, DUST_COLOR, (24, 74, bar_w, bar_h))
        if self.boss is not None:
            pygame.draw.rect(self.screen, CRIMSON_BOSS, (24, 74, bar_w, bar_h))
        else:
            progress = min(1.0, self.wave_timer / self.wave_interval)
            pygame.draw.rect(self.screen, GOLD_NODE, (24, 74, int(bar_w * progress), bar_h))

        if self.boss is not None:
            boss_lbl = self.font_small.render("VOID LEVIATHAN CORES", True, CRIMSON_BOSS)
            bx = WIDTH // 2 - boss_lbl.get_width() // 2
            self.screen.blit(boss_lbl, (bx, 20))

            total_c = len(self.boss.cores)
            spacing = 28
            start_x = WIDTH // 2 - ((total_c - 1) * spacing) // 2
            cy = 52
            for idx, core in enumerate(self.boss.cores):
                cx = start_x + idx * spacing
                r = 8
                diamond = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
                if core.alive:
                    pygame.draw.polygon(self.screen, CRIMSON_BOSS, diamond)
                    pygame.draw.polygon(self.screen, GOLD_NODE, diamond, 1)
                    draw_glow_circle(self.glow_surf, CRIMSON_BOSS, (cx, cy), r * 1.4, layers=2, max_intensity=0.35)
                else:
                    pygame.draw.polygon(self.screen, DUST_COLOR, diamond, 1)

        label = self.font_small.render("STABILITY", True, DIM_TEXT)
        self.screen.blit(label, (WIDTH - 24 - label.get_width(), 20))

        for i in range(self.max_stability):
            cx = WIDTH - 36 - (self.max_stability - 1 - i) * 32
            cy = 54
            r = 10
            diamond = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
            if i < self.stability:
                pygame.draw.polygon(self.screen, CYAN_PLAYER, diamond)
                draw_glow_circle(self.glow_surf, CYAN_PLAYER, (cx, cy), r * 1.4, layers=2, max_intensity=0.35)
            else:
                pygame.draw.polygon(self.screen, DUST_COLOR, diamond, 2)

        audio_txt = "SFX: MUTED [M]" if self.sfx.muted else "SFX: ON [M]"
        audio_surf = self.font_small.render(audio_txt, True, DIM_TEXT)
        self.screen.blit(audio_surf, (WIDTH - 24 - audio_surf.get_width(), 78))

    def _draw_overlay_text(self) -> None:
        if self.state == "TITLE":
            for i in range(len(self.nodes)):
                n1 = self.nodes[i]
                n2 = self.nodes[(i + 1) % len(self.nodes)]
                pygame.draw.line(self.screen, scale_color(CYAN_PLAYER, 0.2), n1.pos, n2.pos, 1)

            title = self.font_title.render("CONSTELLATION WEAVER", True, WHITE)
            title_glow = self.font_title.render("CONSTELLATION WEAVER", True, scale_color(CYAN_PLAYER, 0.45))
            tx = WIDTH // 2 - title.get_width() // 2
            ty = HEIGHT // 2 - 105
            self.glow_surf.blit(title_glow, (tx + 2, ty + 2))
            self.screen.blit(title, (tx, ty))

            sub = self.font_small.render(
                "LINK STAR NODES INTO CLOSED POLYGONS TO VAPORIZE VOID DRIFTERS", True, GOLD_NODE
            )
            self.screen.blit(sub, (WIDTH // 2 - sub.get_width() // 2, ty + 68))

            legend_items = [
                ("GOLD: STAR NODE", GOLD_NODE),
                ("ORANGE: SUPERNOVA BLAST", SUPERNOVA_ORANGE),
                ("BLUE: STASIS SLOW FIELD", STASIS_BLUE),
            ]
            total_w = sum(self.font_small.size(txt)[0] for txt, _ in legend_items) + 56
            lx = WIDTH // 2 - total_w // 2
            ly = ty + 104
            for txt, col in legend_items:
                surf = self.font_small.render(txt, True, col)
                self.screen.blit(surf, (lx, ly))
                lx += surf.get_width() + 28

            blink = 0.55 + 0.45 * math.sin(self.title_pulse * 1.8)
            prompt = self.font_hud.render("CLICK OR PRESS SPACE TO BEGIN", True, scale_color(CYAN_PLAYER, blink))
            self.screen.blit(prompt, (WIDTH // 2 - prompt.get_width() // 2, ty + 162))

        elif self.state == "PLAYING" and self.boss_banner_timer > 0.0:
            fade = min(1.0, self.boss_banner_timer / 0.6)
            banner = self.font_large.render("VOID LEVIATHAN EMERGES", True, scale_color(CRIMSON_BOSS, fade))
            sub = self.font_small.render(
                "ENCLOSE ITS ORBITAL CORES WITH CONSTELLATION POLYGONS", True, scale_color(GOLD_NODE, fade)
            )
            self.screen.blit(banner, (WIDTH // 2 - banner.get_width() // 2, HEIGHT - 108))
            self.screen.blit(sub, (WIDTH // 2 - sub.get_width() // 2, HEIGHT - 72))

        elif self.state == "GAME_OVER":
            panel = pygame.Surface((480, 275), pygame.SRCALPHA)
            panel.fill((10, 13, 24, 215))
            px = WIDTH // 2 - 240
            py = HEIGHT // 2 - 138
            self.screen.blit(panel, (px, py))
            pygame.draw.rect(self.screen, scale_color(MAGENTA_ENEMY, 0.7), (px, py, 480, 275), 2)

            over = self.font_large.render("TETHER SHATTERED", True, MAGENTA_ENEMY)
            self.screen.blit(over, (WIDTH // 2 - over.get_width() // 2, py + 24))

            sc = self.font_hud.render(f"FINAL SCORE: {self.score:,}", True, WHITE)
            self.screen.blit(sc, (WIDTH // 2 - sc.get_width() // 2, py + 78))

            best = self.font_small.render(
                f"LARGEST POLYGON CAPTURE: {self.largest_polygon_combo} TARGETS", True, GOLD_NODE
            )
            self.screen.blit(best, (WIDTH // 2 - best.get_width() // 2, py + 120))

            bosses = self.font_small.render(
                f"VOID LEVIATHANS BANISHED: {self.leviathans_banished}", True, CRIMSON_BOSS
            )
            self.screen.blit(bosses, (WIDTH // 2 - bosses.get_width() // 2, py + 150))

            restart = self.font_hud.render("PRESS [R] TO WEAVE AGAIN", True, CYAN_PLAYER)
            self.screen.blit(restart, (WIDTH // 2 - restart.get_width() // 2, py + 205))

    def draw(self) -> None:
        self.screen.fill(BG_COLOR)
        self.glow_surf.fill((0, 0, 0, 0))

        for mote in self.dust:
            shade = 0.65 if mote["depth"] < 0.4 else 1.0
            pygame.draw.circle(
                self.screen,
                scale_color(DUST_COLOR, shade),
                (int(mote["x"]), int(mote["y"])),
                int(mote["size"]),
            )

        for col in self.collapses:
            col.draw(self.screen, self.glow_surf)

        for sw in self.shockwaves:
            sw.draw(self.screen, self.glow_surf)

        if self.state == "PLAYING" and self.chain:
            pts = [n.pos for n in self.chain] + [self.player.pos]
            for i in range(len(pts) - 1):
                is_live_tail = i == len(pts) - 2
                line_col = CYAN_PLAYER if not is_live_tail else scale_color(CYAN_PLAYER, 0.85)
                draw_glow_line(self.glow_surf, CYAN_PLAYER, pts[i], pts[i + 1], width=2, layers=3, max_intensity=0.45)
                pygame.draw.line(self.screen, line_col, pts[i], pts[i + 1], 2)

        for node in self.nodes:
            node.draw(self.screen, self.glow_surf)

        if self.state in ("PLAYING", "GAME_OVER"):
            if self.boss is not None:
                self.boss.draw(self.screen, self.glow_surf)
            for enemy in self.enemies:
                enemy.draw(self.screen, self.glow_surf)
            self.player.draw(self.screen, self.glow_surf)

        for p in self.particles:
            p.draw(self.screen, self.glow_surf)

        if self.state in ("PLAYING", "GAME_OVER"):
            self._draw_hud()
        self._draw_overlay_text()

        self.screen.blit(self.glow_surf, (0, 0), special_flags=pygame.BLEND_ADD)

        if self.shake_timer > 0.0:
            mag = self.shake_intensity * (self.shake_timer / 0.25)
            ox = int(random.uniform(-mag, mag))
            oy = int(random.uniform(-mag, mag))
            frame_copy = self.screen.copy()
            self.screen.fill(BG_COLOR)
            self.screen.blit(frame_copy, (ox, oy))

        pygame.display.flip()

    def run(self) -> None:
        while True:
            dt = min(0.05, self.clock.tick(self.target_fps) / 1000.0)

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    pygame.quit()
                    sys.exit()

                elif event.type == pygame.MOUSEMOTION:
                    self.mouse_pos = event.pos
                    self.mouse_active = True

                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    self.mouse_pos = event.pos
                    self.mouse_active = True
                    if self.state == "TITLE":
                        self.start_new_game()
                    elif self.state == "PLAYING":
                        self._attempt_tether_action(manual_trigger=True)

                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        pygame.quit()
                        sys.exit()
                    elif event.key == pygame.K_m:
                        self.sfx.toggle_mute()
                    elif event.key == pygame.K_SPACE:
                        if self.state == "TITLE":
                            self.start_new_game()
                        elif self.state == "PLAYING":
                            self._attempt_tether_action(manual_trigger=True)
                    elif event.key == pygame.K_r and self.state == "GAME_OVER":
                        self.start_new_game()
                    elif event.key in (
                        pygame.K_w, pygame.K_a, pygame.K_s, pygame.K_d,
                        pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT,
                    ):
                        self.mouse_active = False

            self.update(dt)
            self.draw()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Constellation Weaver — Minimalist Neon Vector Arcade Game"
    )
    parser.add_argument("--mute", action="store_true", help="Start with procedural audio muted")
    parser.add_argument("--fps", type=int, default=DEFAULT_FPS, help="Target frame rate (default: 60)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    game = Game(fps=max(30, args.fps), start_muted=args.mute)
    game.run()


if __name__ == "__main__":
    main()