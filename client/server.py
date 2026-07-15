#!/usr/bin/env python3
"""
TRELLIS2 Portal — client interface.

A small local web app that lists source images in a panel, sends them to a
TRELLIS2 image-to-3D server, decodes the returned GLB, and previews it with
<model-viewer>.

Config (via environment or a .env file next to this repo root):
    TRELLIS2_ENDPOINT   e.g. https://your-server:443
    TRELLIS2_API_KEY    the X-API-Key for that server
    TRELLIS2_INPUTS     comma-separated dirs to scan for input images
                        (default: ./inputs)
    PORT                default 8899

Run:  python3 client/server.py
Open: http://127.0.0.1:8899
"""
from __future__ import annotations

import base64
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import requests
import urllib3

urllib3.disable_warnings()

# --- load .env (simple parser, no dependency) ---
ROOT = Path(__file__).resolve().parent.parent
_envfile = ROOT / ".env"
if _envfile.is_file():
    for line in _envfile.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

ENDPOINT = os.environ.get("TRELLIS2_ENDPOINT", "").rstrip("/")
API_KEY = os.environ.get("TRELLIS2_API_KEY", "")
PORT = int(os.environ.get("PORT", "8899"))
INPUT_DIRS = [Path(p.strip()) for p in
              os.environ.get("TRELLIS2_INPUTS", str(ROOT / "inputs")).split(",") if p.strip()]
MODELS_DIR = ROOT / "assets"
MODELS_DIR.mkdir(exist_ok=True)
UPLOADS_DIR = ROOT / "inputs" / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

if not ENDPOINT or not API_KEY:
    print("!! TRELLIS2_ENDPOINT / TRELLIS2_API_KEY not set. Copy .env.example -> .env and fill them in.")

_gpu_lock = threading.Lock()  # the server generates one asset at a time


def _safe_stem(filename: str) -> str:
    stem = Path(filename or "upload").stem or "upload"
    stem = "".join(c if c.isalnum() or c in "-_" else "-" for c in stem)
    return stem[:40] or "upload"


def registry() -> dict[str, Path]:
    """name -> source image path, scanned from the configured input dirs."""
    reg: dict[str, Path] = {}
    for d in INPUT_DIRS:
        if not d.exists():
            continue
        # a dir of <name>/base.png (pet-style) ...
        for sub in sorted(d.iterdir()):
            base = sub / "base.png"
            if base.is_file():
                reg[sub.name] = base
        # ... or a flat dir of images
        for f in sorted(list(d.glob("*.png")) + list(d.glob("*.jpg")) + list(d.glob("*.jpeg"))):
            reg.setdefault(f.stem, f)
    # user-uploaded (drag-drop) images
    for f in sorted(UPLOADS_DIR.glob("*.png")):
        reg.setdefault(f.stem, f)
    return reg


def health() -> dict:
    try:
        r = requests.get(f"{ENDPOINT}/health", headers={"X-API-Key": API_KEY},
                         verify=False, timeout=10)
        return r.json()
    except Exception as e:
        return {"status": "unreachable", "error": str(e)}


def list_assets() -> list[dict]:
    return [{"name": n, "has_model": (MODELS_DIR / f"{n}.glb").exists()}
            for n in registry()]


def generate(name: str, seed: int = 0, steps: int = 25) -> tuple[bool, str]:
    """Generate from a known input by name. Returns (ok, message)."""
    img = registry().get(name)
    if not img or not img.is_file():
        return False, f"no source image for '{name}'"
    return generate_from_bytes(name, img.read_bytes(), seed, steps)


def generate_from_bytes(name: str, data: bytes, seed: int = 0, steps: int = 25) -> tuple[bool, str]:
    """Blocking generate from raw image bytes, with busy/not-ready retry."""
    with _gpu_lock:
        deadline = time.time() + 300
        while time.time() < deadline:
            h = health()
            if h.get("status") == "unreachable":
                return False, f"server unreachable: {h.get('error')}"
            if not h.get("nim_ready"):
                time.sleep(6); continue
            if h.get("busy"):
                time.sleep(6); continue
            try:
                r = requests.post(
                    f"{ENDPOINT}/v1/generate",
                    headers={"X-API-Key": API_KEY},
                    files={"image": (f"{name}.png", data, "image/png")},
                    data={"seed": seed, "steps": steps},
                    verify=False, timeout=300,
                )
            except Exception as e:
                return False, f"request failed: {e}"

            if r.status_code == 200:
                d = r.json()
                art = d.get("artifact") or {}
                b64 = art.get("base64") or d.get("glb") or d.get("glb_base64")
                if not b64:
                    return False, f"no base64 GLB in response (keys={list(d)})"
                raw = base64.b64decode(b64)
                if raw[:4] != b"glTF":
                    return False, "decoded data is not a valid GLB"
                (MODELS_DIR / f"{name}.glb").write_bytes(raw)
                return True, f"{name}.glb ({len(raw)/1e6:.2f} MB)"

            try:
                body = r.json()
            except Exception:
                body = {"message": r.text[:200]}
            if body.get("error_code") == "busy":
                time.sleep(6); continue
            return False, f"HTTP {r.status_code}: {body.get('message', body)}"
        return False, "timed out waiting for GPU to be free"


INDEX_HTML = Path(__file__).resolve().parent / "index.html"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        route = urlparse(self.path).path
        if route in ("/", "/index.html"):
            return self._send(200, INDEX_HTML.read_text(), "text/html; charset=utf-8")
        if route == "/api/assets":
            return self._send(200, {"assets": list_assets()})
        if route == "/api/health":
            return self._send(200, health())
        if route.startswith("/api/thumb/"):
            f = registry().get(route[len("/api/thumb/"):])
            if f and f.is_file():
                ctype = "image/jpeg" if f.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                return self._send(200, f.read_bytes(), ctype)
            return self._send(404, {"error": "not found"})
        if route.startswith("/assets/"):
            f = MODELS_DIR / route[len("/assets/"):]
            if f.is_file() and f.suffix == ".glb":
                return self._send(200, f.read_bytes(), "model/gltf-binary")
            return self._send(404, {"error": "not found"})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        route = urlparse(self.path).path
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}") if n else {}

        if route == "/api/generate":
            name = body.get("name")
            ok, msg = generate(name, int(body.get("seed", 0)), int(body.get("steps", 25)))
            return self._send(200 if ok else 502,
                              {"ok": ok, "message": msg,
                               "model": f"/assets/{name}.glb" if ok else None})

        if route == "/api/generate_upload":
            # body: {filename, image_b64 (data-URL or raw base64), seed, steps}
            raw = body.get("image_b64", "")
            if "," in raw:
                raw = raw.split(",", 1)[1]
            try:
                img_bytes = base64.b64decode(raw)
            except Exception as e:
                return self._send(400, {"ok": False, "message": f"bad image data: {e}"})
            # normalise to RGB PNG (strip alpha — a flat green/RGBA plane hurts reconstruction)
            name = _safe_stem(body.get("filename", "upload"))
            from io import BytesIO
            from PIL import Image
            im = Image.open(BytesIO(img_bytes)).convert("RGB")
            out = BytesIO(); im.save(out, "PNG")
            png = out.getvalue()
            (UPLOADS_DIR / f"{name}.png").write_bytes(png)  # keep for thumbnail + re-use
            ok, msg = generate_from_bytes(name, png, int(body.get("seed", 0)), int(body.get("steps", 25)))
            return self._send(200 if ok else 502,
                              {"ok": ok, "message": msg, "name": name,
                               "model": f"/assets/{name}.glb" if ok else None})

        return self._send(404, {"error": "not found"})


if __name__ == "__main__":
    print(f"TRELLIS2 Portal → http://127.0.0.1:{PORT}")
    print(f"  endpoint : {ENDPOINT or '(unset)'}")
    print(f"  inputs   : {', '.join(str(d) for d in INPUT_DIRS)}")
    print(f"  assets   : {MODELS_DIR}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
