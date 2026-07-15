#!/usr/bin/env python3
"""
image → glb from the command line.

    python3 tools/generate.py inputs/ref-bunny-03.png --seed 0 --steps 25

Reads TRELLIS2_ENDPOINT / TRELLIS2_API_KEY from the environment or the repo's
.env file. Writes the GLB into assets/<image-stem>.glb.
"""
from __future__ import annotations

import argparse
import base64
import os
import sys
import time
from pathlib import Path

import requests
import urllib3

urllib3.disable_warnings()

ROOT = Path(__file__).resolve().parent.parent


def load_env():
    envf = ROOT / ".env"
    if envf.is_file():
        for line in envf.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def main():
    load_env()
    ap = argparse.ArgumentParser(description="TRELLIS2 image → glb")
    ap.add_argument("image", type=Path)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--steps", type=int, default=25)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    endpoint = os.environ.get("TRELLIS2_ENDPOINT", "").rstrip("/")
    key = os.environ.get("TRELLIS2_API_KEY", "")
    if not endpoint or not key:
        sys.exit("TRELLIS2_ENDPOINT / TRELLIS2_API_KEY not set (see .env.example)")
    if not args.image.is_file():
        sys.exit(f"no such image: {args.image}")

    out = args.out or (ROOT / "assets" / f"{args.image.stem}.glb")
    out.parent.mkdir(parents=True, exist_ok=True)

    # wait until the GPU is ready and free
    for _ in range(60):
        try:
            h = requests.get(f"{endpoint}/health", headers={"X-API-Key": key},
                             verify=False, timeout=10).json()
        except Exception as e:
            sys.exit(f"server unreachable: {e}")
        if h.get("nim_ready") and not h.get("busy"):
            break
        print(f"waiting… ready={h.get('nim_ready')} busy={h.get('busy')}")
        time.sleep(6)

    print(f"generating {args.image.name} (seed={args.seed} steps={args.steps})…")
    t0 = time.time()
    with open(args.image, "rb") as f:
        r = requests.post(f"{endpoint}/v1/generate", headers={"X-API-Key": key},
                          files={"image": (args.image.name, f, "image/png")},
                          data={"seed": args.seed, "steps": args.steps},
                          verify=False, timeout=300)
    if r.status_code != 200:
        sys.exit(f"HTTP {r.status_code}: {r.text[:200]}")
    b64 = r.json()["artifact"]["base64"]
    raw = base64.b64decode(b64)
    if raw[:4] != b"glTF":
        sys.exit("decoded data is not a valid GLB")
    out.write_bytes(raw)
    print(f"✓ {out}  ({len(raw)/1e6:.2f} MB, {time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
