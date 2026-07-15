#!/usr/bin/env python3
"""
glb → turntable GIF (headless, no GPU/OpenGL needed).

    python3 tools/make_gif.py assets/ref-bunny-03.glb
    python3 tools/make_gif.py assets/*.glb --frames 14

Renders the mesh geometry as a shaded clay turntable with matplotlib and writes
gallery/<name>.gif. Geometry-only (no textures) — the point is to show the 3D
form and prove depth at a glance.
"""
from __future__ import annotations

import argparse
import warnings
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import trimesh  # noqa: E402
from matplotlib.colors import to_rgba  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402
from PIL import Image  # noqa: E402

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent.parent


def turntable(glb: Path, out: Path, frames: int = 14, px: int = 300,
              color=(0.62, 0.75, 0.95)):
    m = trimesh.load(glb, force="mesh")
    v = np.asarray(m.vertices, float)
    v -= (v.max(0) + v.min(0)) / 2
    v /= np.abs(v).max()
    v = v[:, [0, 2, 1]]                 # GLB is Y-up; matplotlib is Z-up
    faces = np.asarray(m.faces)
    n = np.asarray(m.face_normals)[:, [0, 2, 1]]
    base = np.array(to_rgba(color)[:3])
    imgs = []
    for i in range(frames):
        a = 2 * np.pi * i / frames
        R = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
        vr, nr = v @ R.T, n @ R.T
        tris = vr[faces]
        order = tris[:, :, 1].mean(1).argsort()          # painter's sort
        shade = np.clip(nr @ np.array([0.4, -0.6, 0.7]) * 0.5 + 0.6, 0.3, 1.0)
        col = np.concatenate([shade[:, None] * base, np.ones((len(shade), 1))], 1)
        fig = plt.figure(figsize=(px / 100, px / 100), dpi=100)
        ax = fig.add_axes([0, 0, 1, 1], projection="3d")
        ax.add_collection3d(Poly3DCollection(tris[order], facecolors=col[order], edgecolors="none"))
        ax.set_xlim(-.85, .85); ax.set_ylim(-.85, .85); ax.set_zlim(-.95, .95)
        ax.set_box_aspect((1, 1, 1.1)); ax.axis("off"); ax.view_init(elev=12, azim=-70)
        fig.canvas.draw()
        buf = np.frombuffer(fig.canvas.buffer_rgba(), np.uint8).reshape(
            fig.canvas.get_width_height()[::-1] + (4,))
        imgs.append(Image.fromarray(buf[..., :3]))
        plt.close(fig)
    out.parent.mkdir(parents=True, exist_ok=True)
    imgs[0].save(out, save_all=True, append_images=imgs[1:], duration=100, loop=0, optimize=True)
    print(f"✓ {out}  ({len(faces)} faces, {frames}f)")


def main():
    ap = argparse.ArgumentParser(description="glb → turntable gif")
    ap.add_argument("glb", nargs="+", type=Path)
    ap.add_argument("--frames", type=int, default=14)
    ap.add_argument("--px", type=int, default=300)
    args = ap.parse_args()
    for g in args.glb:
        turntable(g, ROOT / "gallery" / f"{g.stem}.gif", args.frames, args.px)


if __name__ == "__main__":
    main()
