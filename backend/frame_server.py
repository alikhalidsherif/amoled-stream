#!/usr/bin/env python3
"""
Diamond PenTile AMOLED simulation backend.

Features:
- Procedural test modes
- Real media mode (single image, GIF, video)
- Slideshow mode (directory of media files)

Run:
    python3 backend/frame_server.py
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator, cast
from urllib.parse import parse_qs, unquote, urlparse


REPO_ROOT = Path(__file__).resolve().parent.parent
PNM_EXTS = {".ppm", ".pgm", ".pbm", ".pnm"}
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v"}
PILLOW_IMAGE_EXTS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
}


def clamp_int(value: int, minimum: int, maximum: int) -> int:
    if value < minimum:
        return minimum
    if value > maximum:
        return maximum
    return value


def pillow_available() -> bool:
    return importlib.util.find_spec("PIL") is not None


def ffmpeg_available() -> bool:
    return get_ffmpeg_bin() is not None


def get_ffmpeg_bin() -> str | None:
    system_bin = shutil.which("ffmpeg")
    if system_bin:
        return system_bin

    if importlib.util.find_spec("imageio_ffmpeg") is None:
        return None

    try:
        imageio_ffmpeg = importlib.import_module("imageio_ffmpeg")
        get_exe = getattr(imageio_ffmpeg, "get_ffmpeg_exe", None)
        if callable(get_exe):
            exe = get_exe()
            if exe:
                return str(exe)
    except Exception:
        return None

    return None


def get_ffprobe_bin() -> str | None:
    system_bin = shutil.which("ffprobe")
    if system_bin:
        return system_bin
    return None


def _probe_video_dimensions(
    ffmpeg_bin: str,
    path: Path,
) -> tuple[int, int, float]:
    """
    Try ffprobe first; fall back to ffmpeg -i parsing when ffprobe is absent
    (the imageio-ffmpeg fallback ships ffmpeg only, not ffprobe).
    """
    probe_bin = get_ffprobe_bin()
    if probe_bin:
        probe_cmd = [
            probe_bin,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,r_frame_rate",
            "-of",
            "json",
            str(path),
        ]
        probe = subprocess.run(
            probe_cmd,
            check=True,
            capture_output=True,
            text=True,
        )
        probe_json = json.loads(probe.stdout)
        streams = probe_json.get("streams", [])
        if not streams:
            raise ValueError("No video stream found in file.")
        stream = streams[0]
        width = int(stream.get("width", 0))
        height = int(stream.get("height", 0))
        if width <= 0 or height <= 0:
            raise ValueError("Invalid video dimensions.")
        fps_value = parse_fps(stream.get("r_frame_rate", "12/1"))
        return width, height, fps_value

    # Fallback: parse ffmpeg stderr for "Stream #0:0 ... 1920x1080 ... 29.97 fps"
    probe_cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-i",
        str(path),
    ]
    probe = subprocess.run(probe_cmd, capture_output=True, text=True)
    text = probe.stderr or probe.stdout or ""
    width = 0
    height = 0
    fps_value = 12.0
    for line in text.splitlines():
        if "Video:" not in line:
            continue
        # Width/height: "1920x1080" or "1920x1080 [SAR ...]"
        for token in line.replace("[", " ").replace("]", " ").split():
            if "x" in token:
                parts = token.split("x")
                if len(parts) == 2:
                    try:
                        w = int(parts[0])
                        h = int(parts[1])
                        if w > 0 and h > 0:
                            width = w
                            height = h
                    except ValueError:
                        pass
            if "fps" in token:
                num = token.replace("fps", "").strip()
                fps_value = parse_fps(num)
        if width and height:
            break

    if width <= 0 or height <= 0:
        raise ValueError(
            "ffprobe is unavailable and ffmpeg fallback could not parse video dimensions."
        )
    return width, height, fps_value


def media_type_from_suffix(suffix: str) -> str:
    s = suffix.lower()
    if s in PNM_EXTS:
        return "pnm"
    if s in VIDEO_EXTS:
        return "video"
    if s in PILLOW_IMAGE_EXTS:
        return "image"
    raise ValueError(f"Unsupported media extension: {suffix}")


@dataclass
class LoadedFrame:
    width: int
    height: int
    data: list[int]


@dataclass
class MediaEntry:
    width: int
    height: int
    frames: list[list[int]]
    durations: list[float]
    total_duration: float
    cache_stamp: tuple[int, int]


@dataclass
class SlideEntry:
    media_paths: list[str]
    cache_stamp: tuple[tuple[str, int, int], ...]


class PnmLoader:
    @staticmethod
    def load(path: Path) -> LoadedFrame:
        raw = path.read_bytes()
        if not raw:
            raise ValueError("Empty media file.")

        pos = 0
        magic, pos = _read_token(raw, pos)
        if magic not in {b"P1", b"P2", b"P3", b"P4", b"P5", b"P6"}:
            raise ValueError("Unsupported PNM header.")

        tok_w, pos = _read_token(raw, pos)
        tok_h, pos = _read_token(raw, pos)
        width = int(tok_w)
        height = int(tok_h)
        if width <= 0 or height <= 0:
            raise ValueError("Invalid media dimensions.")

        max_value = 1
        if magic not in {b"P1", b"P4"}:
            tok_max, pos = _read_token(raw, pos)
            max_value = int(tok_max)
            if max_value <= 0:
                raise ValueError("Invalid max value in PNM header.")

        if magic == b"P1":
            return _load_p1_ascii(raw, pos, width, height)
        if magic == b"P2":
            return _load_p2_ascii(raw, pos, width, height, max_value)
        if magic == b"P3":
            return _load_p3_ascii(raw, pos, width, height, max_value)
        if magic == b"P4":
            return _load_p4_binary(raw, pos, width, height)
        if magic == b"P5":
            return _load_p5_binary(raw, pos, width, height, max_value)
        if magic == b"P6":
            return _load_p6_binary(raw, pos, width, height, max_value)

        raise ValueError("Unhandled PNM variant.")


class SlideCache:
    SUPPORTED_EXTS = PNM_EXTS | PILLOW_IMAGE_EXTS | VIDEO_EXTS

    def __init__(self) -> None:
        self._cache: dict[str, SlideEntry] = {}

    def get_active_media_path(
        self,
        slide_root: Path,
        t_seconds: float,
        slide_seconds: float,
    ) -> str:
        key = str(slide_root)
        stamp = compute_dir_cache_stamp(slide_root)

        entry = self._cache.get(key)
        if not entry or entry.cache_stamp != stamp:
            media_paths = self._scan(slide_root)
            if not media_paths:
                raise ValueError("slideshow directory has no supported media files.")
            entry = SlideEntry(media_paths=media_paths, cache_stamp=stamp)
            self._cache[key] = entry

        interval = max(0.25, float(slide_seconds))
        index = int(t_seconds / interval) % len(entry.media_paths)
        return entry.media_paths[index]

    def _scan(self, slide_root: Path) -> list[str]:
        files: list[str] = []
        for child in sorted(slide_root.iterdir()):
            if not child.is_file():
                continue
            suffix = child.suffix.lower()
            if suffix not in self.SUPPORTED_EXTS:
                continue
            if suffix in PILLOW_IMAGE_EXTS and not pillow_available():
                continue
            if suffix in VIDEO_EXTS and not ffmpeg_available():
                continue
            files.append(str(child.resolve()))
        return files


class MediaCache:
    def __init__(self) -> None:
        self._cache: dict[str, MediaEntry] = {}

    def get_frame(
        self,
        media_path: str,
        width: int,
        height: int,
        t_seconds: float,
    ) -> LoadedFrame:
        if not media_path:
            raise ValueError("media_path is required.")

        entry = self._load(media_path)
        frame_data = self._select_frame(entry, t_seconds)

        src_ar = entry.width / max(1, entry.height)
        dst_ar = width / max(1, height)

        if abs(src_ar - dst_ar) > 0.02:
            scaled = aspect_scale_rgb(
                src_data=frame_data,
                src_width=entry.width,
                src_height=entry.height,
                dst_width=width,
                dst_height=height,
            )
        else:
            scaled = nearest_scale_rgb(
                src_data=frame_data,
                src_width=entry.width,
                src_height=entry.height,
                dst_width=width,
                dst_height=height,
            )
        return LoadedFrame(width=width, height=height, data=scaled)

    def _load(self, media_path: str) -> MediaEntry:
        path = resolve_media_path(media_path)
        key = str(path)
        stamp = compute_cache_stamp(path)

        cached = self._cache.get(key)
        if cached and cached.cache_stamp == stamp:
            return cached

        media_type = media_type_from_suffix(path.suffix)

        if media_type == "pnm":
            frame = PnmLoader.load(path)
            entry = MediaEntry(
                width=frame.width,
                height=frame.height,
                frames=[frame.data],
                durations=[1.0],
                total_duration=1.0,
                cache_stamp=stamp,
            )
            self._cache[key] = entry
            return entry

        if media_type == "video":
            entry = self._load_video_with_ffmpeg(path, stamp)
            self._cache[key] = entry
            return entry

        if media_type != "image":
            raise ValueError(f"Unsupported media type for file: {path}")

        entry = self._load_image_with_pillow(path, stamp)
        self._cache[key] = entry
        return entry

    def _load_image_with_pillow(
        self,
        path: Path,
        stamp: tuple[int, int],
    ) -> MediaEntry:
        if not pillow_available():
            raise ValueError(
                "Pillow is required for this image format. "
                "Install with: python3 -m pip install pillow"
            )

        pil_image_module = importlib.import_module("PIL.Image")
        pil_sequence_module = importlib.import_module("PIL.ImageSequence")

        image_open = getattr(pil_image_module, "open")
        iterator_factory = getattr(pil_sequence_module, "Iterator")
        resample_high = getattr(pil_image_module, "LANCZOS", 1)

        max_cache_dim = 640

        with image_open(path) as image:
            if getattr(image, "is_animated", False):
                frames: list[list[int]] = []
                durations: list[float] = []
                last_w = int(getattr(image, "width", 0))
                last_h = int(getattr(image, "height", 0))

                for frame in iterator_factory(image):
                    rgb = frame.convert("RGB")
                    w, h = rgb.size
                    if w > max_cache_dim or h > max_cache_dim:
                        scale = max_cache_dim / max(w, h)
                        rgb = rgb.resize(
                            (max(1, int(w * scale)), max(1, int(h * scale))),
                            resample_high,
                        )
                    last_w, last_h = rgb.size
                    frames.append(list(rgb.tobytes()))
                    info = cast(dict[str, Any], getattr(frame, "info", {}))
                    d_ms = info.get("duration", 83)
                    try:
                        duration = max(0.016, float(d_ms) / 1000.0)
                    except (TypeError, ValueError):
                        duration = 0.083
                    durations.append(duration)

                if not frames:
                    raise ValueError("Animated media has zero frames.")

                return MediaEntry(
                    width=last_w,
                    height=last_h,
                    frames=frames,
                    durations=durations,
                    total_duration=sum(durations),
                    cache_stamp=stamp,
                )

            rgb = image.convert("RGB")
            w, h = rgb.size
            if w > max_cache_dim or h > max_cache_dim:
                scale = max_cache_dim / max(w, h)
                rgb = rgb.resize(
                    (max(1, int(w * scale)), max(1, int(h * scale))),
                    resample_high,
                )
            return MediaEntry(
                width=int(getattr(rgb, "width")),
                height=int(getattr(rgb, "height")),
                frames=[list(rgb.tobytes())],
                durations=[1.0],
                total_duration=1.0,
                cache_stamp=stamp,
            )

    def _load_video_with_ffmpeg(
        self,
        path: Path,
        stamp: tuple[int, int],
    ) -> MediaEntry:
        if not ffmpeg_available():
            raise ValueError(
                "ffmpeg is required for video files. "
                "Install ffmpeg or use GIF/image/PNM inputs."
            )

        ffprobe_bin = get_ffprobe_bin()
        ffmpeg_bin = get_ffmpeg_bin()
        if not ffmpeg_bin:
            raise ValueError("ffmpeg binary is missing.")

        width, height, fps_value = _probe_video_dimensions(ffmpeg_bin, path)
        if width <= 0 or height <= 0:
            raise ValueError("Invalid video dimensions.")
        fps_value = max(4.0, min(24.0, fps_value))

        frame_count_limit = 96
        ffmpeg_cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-vf",
            f"fps={fps_value:.3f}",
            "-frames:v",
            str(frame_count_limit),
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ]

        proc = subprocess.run(ffmpeg_cmd, check=True, capture_output=True)
        raw = proc.stdout

        frame_bytes = width * height * 3
        if frame_bytes <= 0:
            raise ValueError("Invalid extracted frame size.")

        frame_count = len(raw) // frame_bytes
        if frame_count <= 0:
            raise ValueError("Could not decode video frames with ffmpeg.")

        frames: list[list[int]] = []
        for i in range(frame_count):
            start = i * frame_bytes
            end = start + frame_bytes
            frames.append(list(raw[start:end]))

        duration = 1.0 / fps_value
        durations = [duration] * len(frames)

        return MediaEntry(
            width=width,
            height=height,
            frames=frames,
            durations=durations,
            total_duration=sum(durations),
            cache_stamp=stamp,
        )

    @staticmethod
    def _select_frame(entry: MediaEntry, t_seconds: float) -> list[int]:
        if len(entry.frames) == 1:
            return entry.frames[0]

        if entry.total_duration <= 0:
            idx = int(t_seconds * 12.0) % len(entry.frames)
            return entry.frames[idx]

        t_mod = t_seconds % entry.total_duration
        acc = 0.0
        for i, d in enumerate(entry.durations):
            acc += d
            if t_mod < acc:
                return entry.frames[i]

        return entry.frames[-1]


class FrameGenerator:
    MODES = {
        "amoled-art": "AMOLED Art",
        "diagonal-scan": "Diagonal Scan",
        "ring-pulse": "Ring Pulse",
        "rgb-bars": "RGB Bars",
        "checker": "Checker Contrast",
        "media": "External Media",
        "slideshow": "Media Slideshow",
    }

    def __init__(self) -> None:
        self._start_time = time.perf_counter()
        self._frame_index = 0
        self._media_cache = MediaCache()
        self._slide_cache = SlideCache()

    def list_modes(self) -> list[dict[str, str]]:
        return [{"id": key, "name": label} for key, label in self.MODES.items()]

    def next_frame(
        self,
        mode: str,
        width: int,
        height: int,
        media_path: str,
        slide_seconds: float,
    ) -> dict[str, Any]:
        self._frame_index += 1
        t = time.perf_counter() - self._start_time
        mode_key = mode if mode in self.MODES else "amoled-art"

        if mode_key == "media":
            loaded = self._media_cache.get_frame(
                media_path=media_path,
                width=width,
                height=height,
                t_seconds=t,
            )
            return {
                "ok": True,
                "mode": mode_key,
                "frame": self._frame_index,
                "time": round(t, 6),
                "width": loaded.width,
                "height": loaded.height,
                "data": loaded.data,
            }

        if mode_key == "slideshow":
            slide_root = resolve_media_path(media_path)
            if not slide_root.is_dir():
                raise ValueError(
                    "slideshow mode requires media_path to be a directory."
                )

            active_media = self._slide_cache.get_active_media_path(
                slide_root=slide_root,
                t_seconds=t,
                slide_seconds=slide_seconds,
            )

            loaded = self._media_cache.get_frame(
                media_path=active_media,
                width=width,
                height=height,
                t_seconds=t,
            )
            return {
                "ok": True,
                "mode": mode_key,
                "frame": self._frame_index,
                "time": round(t, 6),
                "width": loaded.width,
                "height": loaded.height,
                "active_media": active_media,
                "data": loaded.data,
            }

        if mode_key == "diagonal-scan":
            data = self._mode_diagonal_scan(width, height, t)
        elif mode_key == "ring-pulse":
            data = self._mode_ring_pulse(width, height, t)
        elif mode_key == "rgb-bars":
            data = self._mode_rgb_bars(width, height, t)
        elif mode_key == "checker":
            data = self._mode_checker(width, height, t)
        else:
            data = self._mode_amoled_art(width, height, t)

        return {
            "ok": True,
            "mode": mode_key,
            "frame": self._frame_index,
            "time": round(t, 6),
            "width": width,
            "height": height,
            "data": data,
        }

    @staticmethod
    def _new_frame(width: int, height: int) -> list[int]:
        return [0] * (width * height * 3)

    @staticmethod
    def _put_rgb(
        buffer: list[int], width: int, x: int, y: int, r: int, g: int, b: int
    ) -> None:
        idx = (y * width + x) * 3
        buffer[idx] = clamp_int(r, 0, 255)
        buffer[idx + 1] = clamp_int(g, 0, 255)
        buffer[idx + 2] = clamp_int(b, 0, 255)

    def _mode_amoled_art(self, width: int, height: int, t: float) -> list[int]:
        data = self._new_frame(width, height)
        aspect = width / max(1, height)
        cx = (width - 1) * 0.5
        cy = (height - 1) * 0.5

        for y in range(height):
            ny = (y - cy) / max(1.0, cy)
            for x in range(width):
                nx = (x - cx) / max(1.0, cx)
                wave_a = math.sin((nx * 4.3 + ny * 1.7) * math.pi + t * 1.3)
                wave_b = math.cos((ny * 3.9 - nx * 1.2) * math.pi - t * 1.1)
                wave_c = math.sin((nx * nx + ny * ny * aspect) * 7.5 - t * 2.0)
                ring = math.sqrt(nx * nx + (ny * ny) * aspect)
                ring_pulse = math.sin(ring * 18.0 - t * 3.2)

                r = int((wave_a * 0.5 + 0.5) * 255)
                g = int((wave_b * 0.5 + 0.5) * 255)
                b = int((wave_c * 0.5 + 0.5) * 255)

                if abs((x + y + int(t * 25)) % 28 - 14) < 2:
                    r = 255
                    g = 40
                    b = 255
                elif abs((x - y - int(t * 18)) % 36 - 18) < 2:
                    r = 0
                    g = 255
                    b = 50

                env = int((ring_pulse * 0.22 + 0.78) * 255)
                r = (r * env) // 255
                g = (g * env) // 255
                b = (b * env) // 255
                self._put_rgb(data, width, x, y, r, g, b)

        return data

    def _mode_diagonal_scan(self, width: int, height: int, t: float) -> list[int]:
        data = self._new_frame(width, height)
        offset = int(t * 18) % (width + height)
        for y in range(height):
            for x in range(width):
                d = (x + y + offset) % 42
                if d < 7:
                    rgb = (255, 40, 40)
                elif d < 14:
                    rgb = (40, 255, 40)
                elif d < 21:
                    rgb = (40, 40, 255)
                else:
                    rgb = (0, 0, 0)
                self._put_rgb(data, width, x, y, *rgb)
        return data

    def _mode_ring_pulse(self, width: int, height: int, t: float) -> list[int]:
        data = self._new_frame(width, height)
        cx = (width - 1) * 0.5
        cy = (height - 1) * 0.5
        for y in range(height):
            dy = y - cy
            for x in range(width):
                dx = x - cx
                dist = math.sqrt(dx * dx + dy * dy)
                pulse = math.sin(dist * 0.42 - t * 7.0)
                shell = int((pulse * 0.5 + 0.5) * 255)
                self._put_rgb(data, width, x, y, shell, 255 - shell, (shell * 3) % 256)
        return data

    def _mode_rgb_bars(self, width: int, height: int, t: float) -> list[int]:
        data = self._new_frame(width, height)
        phase = int(t * 6)
        for y in range(height):
            for x in range(width):
                section = ((x + phase) * 6) // max(1, width)
                if section == 0:
                    rgb = (255, 255, 255)
                elif section == 1:
                    rgb = (255, 0, 0)
                elif section == 2:
                    rgb = (0, 255, 0)
                elif section == 3:
                    rgb = (0, 0, 255)
                elif section == 4:
                    rgb = (255, 255, 0)
                else:
                    rgb = (0, 255, 255)
                self._put_rgb(data, width, x, y, *rgb)
        return data

    def _mode_checker(self, width: int, height: int, t: float) -> list[int]:
        data = self._new_frame(width, height)
        shift = int(t * 3)
        for y in range(height):
            for x in range(width):
                tile = ((x + shift) // 8 + (y // 8)) % 2
                v = 255 if tile == 0 else 0
                self._put_rgb(data, width, x, y, v, v, v)
        return data


class SimulatorRequestHandler(SimpleHTTPRequestHandler):
    server_version = "AmoledFrameServer/3.0"

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)

        if parsed.path == "/api/health":
            self._send_json(
                {
                    "ok": True,
                    "service": "amoled-frame-server",
                    "pillow": pillow_available(),
                    "ffmpeg": ffmpeg_available(),
                }
            )
            return

        if parsed.path == "/api/modes":
            server = cast(FrameHTTPServer, self.server)
            self._send_json({"ok": True, "modes": server.frame_generator.list_modes()})
            return

        if parsed.path == "/api/frame":
            self._handle_frame_api(parsed.query)
            return

        if parsed.path == "/api/frame-bin":
            self._handle_frame_bin_api(parsed.query)
            return

        if parsed.path == "/api/assets":
            self._handle_assets_api(parsed.query)
            return

        if parsed.path == "/" or parsed.path == "":
            self.send_response(302)
            self.send_header("Location", "/pentile-amoled.html")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        return super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)

        if parsed.path == "/api/upload":
            self._handle_upload_api()
            return

        self._send_json({"ok": False, "error": "not found"}, status=404)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        now = time.strftime("%H:%M:%S")
        message = format % args
        print(f"[{now}] {self.client_address[0]} {message}")

    def _handle_frame_api(self, query_string: str) -> None:
        query = parse_qs(query_string)
        mode = query.get("mode", ["amoled-art"])[0]
        width = self._query_int(query, "width", 220, 32, 640)
        height = self._query_int(query, "height", 132, 24, 360)
        media_path = unquote(query.get("media_path", [""])[0]).strip()
        slide_seconds = self._query_float(query, "slide_seconds", 3.0, 0.25, 60.0)

        server = cast(FrameHTTPServer, self.server)

        try:
            payload = server.frame_generator.next_frame(
                mode=mode,
                width=width,
                height=height,
                media_path=media_path,
                slide_seconds=slide_seconds,
            )
            self._send_json(payload)
        except ValueError as exc:
            self._send_json(
                {
                    "ok": False,
                    "error": str(exc),
                    "mode": mode,
                    "width": width,
                    "height": height,
                },
                status=400,
            )
        except (
            Exception
        ) as exc:  # pragma: no cover - safety net for runtime decode errors
            self._send_json(
                {
                    "ok": False,
                    "error": f"internal media error: {exc}",
                    "mode": mode,
                    "width": width,
                    "height": height,
                },
                status=500,
            )

    def _handle_frame_bin_api(self, query_string: str) -> None:
        """Binary frame endpoint — returns raw RGB bytes with JSON header.

        Response format:
        - First 2 bytes: header length (big-endian uint16, max 65535)
        - Then: JSON header (utf-8)
        - Then: raw RGB bytes (width * height * 3)

        This avoids JSON serialization of large integer arrays.
        """
        query = parse_qs(query_string)
        mode = query.get("mode", ["amoled-art"])[0]
        width = self._query_int(query, "width", 220, 32, 640)
        height = self._query_int(query, "height", 132, 24, 360)
        media_path = unquote(query.get("media_path", [""])[0]).strip()
        slide_seconds = self._query_float(query, "slide_seconds", 3.0, 0.25, 60.0)

        server = cast(FrameHTTPServer, self.server)

        try:
            payload = server.frame_generator.next_frame(
                mode=mode,
                width=width,
                height=height,
                media_path=media_path,
                slide_seconds=slide_seconds,
            )
            frame_data = payload.pop("data")
            header_json = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            header_len = len(header_json)

            if header_len > 65535:
                self._send_json({"ok": False, "error": "header too large"}, status=500)
                return

            rgb_bytes = bytes(frame_data)

            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(2 + header_len + len(rgb_bytes)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

            self.wfile.write(header_len.to_bytes(2, "big"))
            self.wfile.write(header_json)
            self.wfile.write(rgb_bytes)

        except ValueError as exc:
            self._send_json(
                {
                    "ok": False,
                    "error": str(exc),
                    "mode": mode,
                    "width": width,
                    "height": height,
                },
                status=400,
            )
        except Exception as exc:
            self._send_json(
                {
                    "ok": False,
                    "error": f"internal media error: {exc}",
                    "mode": mode,
                    "width": width,
                    "height": height,
                },
                status=500,
            )

    def _handle_assets_api(self, query_string: str) -> None:
        query = parse_qs(query_string)
        subpath = unquote(query.get("path", [""])[0]).strip()

        base = REPO_ROOT.resolve()
        if subpath:
            target = (base / subpath).resolve()
        else:
            target = base

        try:
            target.relative_to(base)
        except ValueError:
            self._send_json(
                {"ok": False, "error": "path must stay inside project."}, status=400
            )
            return

        if not target.exists():
            self._send_json(
                {"ok": False, "error": f"path not found: {subpath}"}, status=400
            )
            return

        entries: list[dict[str, str]] = []
        if target.is_dir():
            for child in sorted(target.iterdir()):
                if child.name.startswith(".") or child.name.startswith("__"):
                    continue
                kind = "dir" if child.is_dir() else "file"
                suffix = child.suffix.lower() if child.is_file() else ""
                try:
                    if kind == "file":
                        media_type_from_suffix(suffix)
                except ValueError:
                    continue
                rel = str(child.relative_to(base))
                entries.append({"name": child.name, "path": rel, "type": kind})

        self._send_json(
            {"ok": True, "path": str(target.relative_to(base)), "entries": entries}
        )

    def _handle_upload_api(self) -> None:
        content_type = self.headers.get("Content-Type", "")

        if "multipart/form-data" not in content_type:
            self._send_json(
                {"ok": False, "error": "expected multipart/form-data"}, status=400
            )
            return

        boundary_match = re.search(r"boundary=(.+?)(?:;|$)", content_type)
        if not boundary_match:
            self._send_json({"ok": False, "error": "missing boundary"}, status=400)
            return

        boundary = boundary_match.group(1).strip().encode("utf-8")
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length <= 0 or content_length > 50 * 1024 * 1024:
            self._send_json(
                {"ok": False, "error": "file too large (max 50MB)"}, status=400
            )
            return

        body = self.rfile.read(content_length)

        parts = body.split(b"--" + boundary)
        for part in parts:
            if b"Content-Disposition" not in part:
                continue
            header_end = part.find(b"\r\n\r\n")
            if header_end < 0:
                continue
            headers_raw = part[:header_end].decode("utf-8", errors="replace")
            file_data = part[header_end + 4 :]
            if file_data.endswith(b"\r\n"):
                file_data = file_data[:-2]
            if file_data.endswith(b"--"):
                file_data = file_data[:-2]
                if file_data.endswith(b"\r\n"):
                    file_data = file_data[:-2]

            name_match = re.search(r'name="([^"]+)"', headers_raw)
            filename_match = re.search(r'filename="([^"]+)"', headers_raw)

            if not filename_match:
                continue

            filename = filename_match.group(1)
            if "/" in filename or "\\" in filename or ".." in filename:
                self._send_json({"ok": False, "error": "invalid filename"}, status=400)
                return

            safe_ext = Path(filename).suffix.lower()
            if safe_ext not in (PNM_EXTS | PILLOW_IMAGE_EXTS | VIDEO_EXTS):
                self._send_json(
                    {"ok": False, "error": f"unsupported file type: {safe_ext}"},
                    status=400,
                )
                return

            upload_dir = REPO_ROOT / "assets" / "uploads"
            upload_dir.mkdir(parents=True, exist_ok=True)

            dest = upload_dir / filename
            if dest.exists():
                stem = dest.stem
                ext = dest.suffix
                counter = 1
                while dest.exists():
                    dest = upload_dir / f"{stem}_{counter}{ext}"
                    counter += 1

            dest.write_bytes(file_data)

            rel = str(dest.relative_to(REPO_ROOT))
            self._send_json({"ok": True, "path": rel, "filename": dest.name})
            return

        self._send_json({"ok": False, "error": "no file in upload"}, status=400)

    @staticmethod
    def _query_int(
        query: dict[str, list[str]],
        key: str,
        default: int,
        minimum: int,
        maximum: int,
    ) -> int:
        raw = query.get(key, [str(default)])[0]
        try:
            value = int(raw)
        except ValueError:
            return default
        return clamp_int(value, minimum, maximum)

    @staticmethod
    def _query_float(
        query: dict[str, list[str]],
        key: str,
        default: float,
        minimum: float,
        maximum: float,
    ) -> float:
        raw = query.get(key, [str(default)])[0]
        try:
            value = float(raw)
        except ValueError:
            return default
        if value < minimum:
            return minimum
        if value > maximum:
            return maximum
        return value

    def _send_json(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)


class FrameHTTPServer(ThreadingHTTPServer):
    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class: type[SimpleHTTPRequestHandler],
    ):
        super().__init__(server_address, handler_class)
        self.frame_generator = FrameGenerator()


def resolve_media_path(media_path: str) -> Path:
    if not media_path:
        raise ValueError("media_path is empty.")

    candidate = Path(media_path)
    if not candidate.is_absolute():
        candidate = (REPO_ROOT / candidate).resolve()
    else:
        candidate = candidate.resolve()

    root = REPO_ROOT.resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError("media_path must stay inside project directory.") from exc

    if not candidate.exists():
        raise ValueError(f"media_path not found: {candidate}")

    if candidate.is_file():
        media_type_from_suffix(candidate.suffix)

    return candidate


def compute_cache_stamp(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return (int(stat.st_mtime_ns), int(stat.st_size))


def compute_dir_cache_stamp(path: Path) -> tuple[tuple[str, int, int], ...]:
    if not path.is_dir():
        raise ValueError("slideshow path is not a directory.")

    stamps: list[tuple[str, int, int]] = []
    for child in sorted(path.iterdir()):
        if not child.is_file():
            continue
        suffix = child.suffix.lower()
        try:
            media_type_from_suffix(suffix)
        except ValueError:
            continue
        stat = child.stat()
        stamps.append((suffix, int(stat.st_mtime_ns), int(stat.st_size)))
    return tuple(stamps)


def parse_fps(value: str) -> float:
    if not value:
        return 12.0
    if "/" in value:
        num_str, den_str = value.split("/", 1)
        try:
            num = float(num_str)
            den = float(den_str)
            if den == 0:
                return 12.0
            return num / den
        except ValueError:
            return 12.0
    try:
        return float(value)
    except ValueError:
        return 12.0


def nearest_scale_rgb(
    src_data: list[int],
    src_width: int,
    src_height: int,
    dst_width: int,
    dst_height: int,
) -> list[int]:
    if src_width == dst_width and src_height == dst_height:
        return list(src_data)

    out = [0] * (dst_width * dst_height * 3)
    x_ratio = src_width / max(1, dst_width)
    y_ratio = src_height / max(1, dst_height)

    for y in range(dst_height):
        sy = min(src_height - 1, int(y * y_ratio))
        for x in range(dst_width):
            sx = min(src_width - 1, int(x * x_ratio))
            src_idx = (sy * src_width + sx) * 3
            dst_idx = (y * dst_width + x) * 3
            out[dst_idx] = src_data[src_idx]
            out[dst_idx + 1] = src_data[src_idx + 1]
            out[dst_idx + 2] = src_data[src_idx + 2]

    return out


def aspect_scale_rgb(
    src_data: list[int],
    src_width: int,
    src_height: int,
    dst_width: int,
    dst_height: int,
) -> list[int]:
    """Scale src into dst preserving aspect ratio, black-pad the rest."""
    src_ar = src_width / max(1, src_height)
    dst_ar = dst_width / max(1, dst_height)

    if src_ar > dst_ar:
        fit_w = dst_width
        fit_h = max(1, int(dst_width / src_ar))
    else:
        fit_h = dst_height
        fit_w = max(1, int(dst_height * src_ar))

    out = [0] * (dst_width * dst_height * 3)
    x_ratio = src_width / max(1, fit_w)
    y_ratio = src_height / max(1, fit_h)

    x_off = (dst_width - fit_w) // 2
    y_off = (dst_height - fit_h) // 2

    for fy in range(fit_h):
        sy = min(src_height - 1, int(fy * y_ratio))
        dy = fy + y_off
        for fx in range(fit_w):
            sx = min(src_width - 1, int(fx * x_ratio))
            src_idx = (sy * src_width + sx) * 3
            dst_idx = (dy * dst_width + (fx + x_off)) * 3
            out[dst_idx] = src_data[src_idx]
            out[dst_idx + 1] = src_data[src_idx + 1]
            out[dst_idx + 2] = src_data[src_idx + 2]

    return out


def _scale_sample(sample: int, max_value: int) -> int:
    if max_value == 255:
        return clamp_int(sample, 0, 255)
    return clamp_int(int(round((sample / max_value) * 255.0)), 0, 255)


def _skip_ws_and_comments(raw: bytes, pos: int) -> int:
    n = len(raw)
    while pos < n:
        c = raw[pos]
        if c in b" \t\r\n":
            pos += 1
            continue
        if c == ord("#"):
            while pos < n and raw[pos] not in b"\r\n":
                pos += 1
            continue
        break
    return pos


def _read_token(raw: bytes, pos: int) -> tuple[bytes, int]:
    pos = _skip_ws_and_comments(raw, pos)
    if pos >= len(raw):
        raise ValueError("Unexpected end of file.")
    start = pos
    while pos < len(raw) and raw[pos] not in b" \t\r\n#":
        pos += 1
    return raw[start:pos], pos


def _iter_ascii_tokens(raw: bytes, pos: int) -> Iterator[bytes]:
    n = len(raw)
    while True:
        pos = _skip_ws_and_comments(raw, pos)
        if pos >= n:
            return
        start = pos
        while pos < n and raw[pos] not in b" \t\r\n#":
            pos += 1
        yield raw[start:pos]


def _load_p3_ascii(
    raw: bytes, pos: int, width: int, height: int, max_value: int
) -> LoadedFrame:
    tokens = list(_iter_ascii_tokens(raw, pos))
    expected = width * height * 3
    if len(tokens) < expected:
        raise ValueError("ASCII PPM data too short.")
    data = [0] * expected
    for i in range(expected):
        data[i] = _scale_sample(int(tokens[i]), max_value)
    return LoadedFrame(width=width, height=height, data=data)


def _load_p2_ascii(
    raw: bytes, pos: int, width: int, height: int, max_value: int
) -> LoadedFrame:
    tokens = list(_iter_ascii_tokens(raw, pos))
    expected = width * height
    if len(tokens) < expected:
        raise ValueError("ASCII PGM data too short.")
    data = [0] * (width * height * 3)
    for i in range(expected):
        g = _scale_sample(int(tokens[i]), max_value)
        j = i * 3
        data[j] = g
        data[j + 1] = g
        data[j + 2] = g
    return LoadedFrame(width=width, height=height, data=data)


def _load_p1_ascii(raw: bytes, pos: int, width: int, height: int) -> LoadedFrame:
    tokens = list(_iter_ascii_tokens(raw, pos))
    expected = width * height
    if len(tokens) < expected:
        raise ValueError("ASCII PBM data too short.")
    data = [0] * (width * height * 3)
    for i in range(expected):
        value = 0 if int(tokens[i]) == 1 else 255
        j = i * 3
        data[j] = value
        data[j + 1] = value
        data[j + 2] = value
    return LoadedFrame(width=width, height=height, data=data)


def _load_p6_binary(
    raw: bytes, pos: int, width: int, height: int, max_value: int
) -> LoadedFrame:
    pos = _skip_ws_and_comments(raw, pos)
    count = width * height * 3
    bps = 1 if max_value <= 255 else 2
    need = count * bps
    if pos + need > len(raw):
        raise ValueError("Binary PPM data too short.")

    if bps == 1:
        src = raw[pos : pos + count]
        if max_value == 255:
            data = list(src)
        else:
            data = [_scale_sample(v, max_value) for v in src]
        return LoadedFrame(width=width, height=height, data=data)

    data = [0] * count
    p = pos
    for i in range(count):
        sample = (raw[p] << 8) | raw[p + 1]
        p += 2
        data[i] = _scale_sample(sample, max_value)
    return LoadedFrame(width=width, height=height, data=data)


def _load_p5_binary(
    raw: bytes, pos: int, width: int, height: int, max_value: int
) -> LoadedFrame:
    pos = _skip_ws_and_comments(raw, pos)
    count = width * height
    bps = 1 if max_value <= 255 else 2
    need = count * bps
    if pos + need > len(raw):
        raise ValueError("Binary PGM data too short.")

    data = [0] * (count * 3)
    if bps == 1:
        src = raw[pos : pos + count]
        for i, sample in enumerate(src):
            g = _scale_sample(sample, max_value)
            j = i * 3
            data[j] = g
            data[j + 1] = g
            data[j + 2] = g
        return LoadedFrame(width=width, height=height, data=data)

    p = pos
    for i in range(count):
        sample = (raw[p] << 8) | raw[p + 1]
        p += 2
        g = _scale_sample(sample, max_value)
        j = i * 3
        data[j] = g
        data[j + 1] = g
        data[j + 2] = g
    return LoadedFrame(width=width, height=height, data=data)


def _load_p4_binary(raw: bytes, pos: int, width: int, height: int) -> LoadedFrame:
    pos = _skip_ws_and_comments(raw, pos)
    row_bytes = (width + 7) // 8
    need = row_bytes * height
    if pos + need > len(raw):
        raise ValueError("Binary PBM data too short.")

    data = [0] * (width * height * 3)
    p = pos
    for y in range(height):
        row = raw[p : p + row_bytes]
        p += row_bytes
        for x in range(width):
            bit = (row[x // 8] >> (7 - (x % 8))) & 1
            value = 0 if bit == 1 else 255
            idx = (y * width + x) * 3
            data[idx] = value
            data[idx + 1] = value
            data[idx + 2] = value
    return LoadedFrame(width=width, height=height, data=data)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run AMOLED frame backend server.")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind.")
    parser.add_argument("--port", type=int, default=8000, help="Port to bind.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    os.chdir(REPO_ROOT)

    server = FrameHTTPServer((args.host, args.port), SimulatorRequestHandler)

    print(f"AMOLED simulator server running at http://{args.host}:{args.port}")
    print("Open: /pentile-amoled.html")
    print("API: /api/health  /api/modes  /api/frame")
    print("Media mode: mode=media&media_path=assets/demo.ppm")
    print("Slideshow mode: mode=slideshow&media_path=assets/slides&slide_seconds=3")
    if not pillow_available():
        print("Pillow not installed: GIF/PNG/JPG/WebP need pillow.")
    if not ffmpeg_available():
        print("ffmpeg not installed: MP4/WebM/MKV/MOV/AVI need ffmpeg.")

    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nShutting down server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
