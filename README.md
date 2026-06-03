# AMOLED Stream

A backend-streamed Diamond PenTile AMOLED subpixel lattice simulator with Python HTTP server, procedural test patterns, media playback, and binary frame transfer.

Built for display enthusiasts who want to see and manipulate actual subpixel structure with server-side content generation.

## Features

- **True Diamond PenTile geometry** — staggered lattice with configurable pitch, black matrix, and shape ratios
- **Procedural test patterns** — AMOLED Art, Diagonal Scan, Ring Pulse, RGB Bars, Checker Contrast
- **Media playback** — images (Pillow), GIFs, videos (ffmpeg) with frame-by-frame decode
- **Slideshow mode** — directory-based media rotation with configurable interval
- **Binary frame transfer** — `/api/frame-bin` endpoint returns raw RGB bytes (~3x smaller than JSON)
- **JSON frame endpoint** — `/api/frame` for compatibility
- **File upload** — drag-and-drop upload to server assets directory
- **File browser** — server-side directory listing with media type filtering
- **Bloom/glow effect** — Gaussian blur with additive color mixing
- **Brightness controls** — separate active and off-pixel brightness sliders
- **Aspect-ratio preservation** — `aspect_scale_rgb` with black letterbox/pillarbox
- **Auto-density scaling** — adapts to any screen size while keeping subpixels visible

## Quick Start

### Docker

```bash
docker compose up -d
# Open http://localhost:8050/pentile-amoled.html
```

### Direct

```bash
pip install -r backend/requirements.txt
python backend/frame_server.py --port 8000
# Open http://localhost:8000/pentile-amoled.html
```

## API

### Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/api/health` | GET | Service health check |
| `/api/modes` | GET | List available modes |
| `/api/frame` | GET | Get frame as JSON with pixel array |
| `/api/frame-bin` | GET | Get frame as raw RGB bytes |
| `/api/assets` | GET | List files in assets directory |
| `/api/upload` | POST | Upload media file |

### Frame Parameters

| Parameter | Default | Description |
|---|---|---|
| `mode` | `amoled-art` | Rendering mode |
| `width` | 220 | Frame width (32-640) |
| `height` | 132 | Frame height (24-360) |
| `media_path` | `""` | Path to media file |
| `slide_seconds` | 3.0 | Slideshow interval (0.25-60) |

### Binary Frame Format

```
[2 bytes: header length (big-endian uint16)]
[JSON header: {ok, mode, frame, time, width, height, ...}]
[raw RGB bytes: width * height * 3]
```

## Architecture

```
oled/
├── pentile-amoled.html           Entry page
├── Dockerfile                    python:3.12-slim
├── docker-compose.yml            npm-network, volume mounts
├── backend/
│   ├── frame_server.py           HTTP backend + frame generator
│   └── requirements.txt          pillow, imageio-ffmpeg
├── src/
│   ├── config.js                 Engine defaults
│   ├── frame-buffer.js           Pixel buffer
│   ├── diamond-pentile-geometry.js  Subpixel lattice builder
│   ├── amoled-renderer.js        Canvas 2D renderer + bloom
│   ├── patterns.js               Local fallback test pattern
│   ├── backend-client.js         HTTP client + binary frame decoder
│   └── app.js                    UI wiring + controls
└── assets/                       Media files, uploads, slideshows
```

## Modes

| Mode | Description |
|---|---|
| `amoled-art` | Animated abstract pattern with rings and waves |
| `diagonal-scan` | Scanning RGB diagonal bands |
| `ring-pulse` | Pulsing concentric rings |
| `rgb-bars` | Scrolling RGB color bars |
| `checker` | Moving checkerboard contrast pattern |
| `media` | Single image/GIF/video playback |
| `slideshow` | Directory-based media rotation |

## Modular Components

Grab these files for a standalone PenTile display element:

```
src/diamond-pentile-geometry.js  — Zero-dependency lattice builder
src/frame-buffer.js             — Zero-dependency pixel buffer
src/amoled-renderer.js          — Canvas 2D renderer with bloom
```

## Tech Stack

- **Backend**: Python 3.12, Pillow, imageio-ffmpeg, http.server
- **Frontend**: Vanilla JS (no frameworks), Canvas 2D API
- **Docker**: python:3.12-slim + pip install
- **Networking**: Docker bridge network for Cloudflare tunnel

## License

MIT
