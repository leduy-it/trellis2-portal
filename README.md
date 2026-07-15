# TRELLIS2 Portal

A tiny **client interface** for a TRELLIS2 image-to-3D server. Drop in a 2D
image, get a 3D `.glb` back, and preview it in the browser — turntable, zoom,
pan, download.

The server (TRELLIS2 running behind a NIM/FastAPI wrapper) does the heavy GPU
work. This repo is everything on the **client** side: the web UI, a Python
proxy, CLI tools, the generated assets, and animated previews.

![ref-bunny-03 turntable](gallery/ref-bunny-03.gif)
![dewel turntable](gallery/dewel.gif)
![volt turntable](gallery/volt.gif)

---

## What's in here

| Path | What |
|------|------|
| `client/` | The portal — `server.py` (proxy + static host) and `index.html` (UI). |
| `server/` | **How to stand up the TRELLIS2 server** + the exact API contract. |
| `tools/` | `generate.py` (image → glb from the CLI) and `make_gif.py` (glb → turntable gif). |
| `inputs/` | Source images. Drop your own in here, or drag-drop them in the UI. |
| `assets/` | Generated `.glb` models. |
| `gallery/` | Turntable GIF previews of every asset. |

---

## Quick start (client)

Requires Python 3.9+ and a reachable TRELLIS2 server.

```bash
git clone https://github.com/leduy-it/trellis2-portal.git
cd trellis2-portal
pip install -r requirements.txt

cp .env.example .env          # then edit .env with your endpoint + API key
python3 client/server.py      # → http://127.0.0.1:8899
```

Open **http://127.0.0.1:8899** and you get:

- **Left panel** — every image in `inputs/`. A green dot = a model already exists.
- **Click a thumbnail** → preview instantly (if generated) or hit **Generate 3D**.
- **Drag-drop any image** anywhere → generates a fresh 3D model from it.
- **Drag-drop a `.glb`** → previews it directly, no server needed.
- **Upload image…** button → same as drag-drop, via a file picker.
- **seed / steps** inputs, live **GPU health** pill, and **Download GLB**.

### `.env`

```ini
TRELLIS2_ENDPOINT=https://your-server-host      # no trailing slash
TRELLIS2_API_KEY=your-x-api-key
TRELLIS2_INPUTS=./inputs                         # comma-separated dirs to scan
PORT=8899
```

`.env` is git-ignored — **your API key never gets committed.**

---

## What makes a good input (read this before you generate)

TRELLIS2 infers depth **from shading in the image**. This is the single biggest
factor in whether you get a solid model or a flat cardboard cut-out — and there
is **no text prompt** to override it (the endpoint only takes `image`, `seed`,
`steps`).

| Input style | Result | Measured depth¹ |
|-------------|--------|-----------------|
| Soft-rendered, rounded, shaded (like `volt`, `dewel`, the bunny refs) | **Full 3D** | 43–70 % |
| Flat pixel-art / vector / sticker (like `bunny` pixel sprite) | **Flat card** | ~3 % |

¹ *depth = thinnest axis ÷ longest axis of the mesh bounding box.* The pixel-art
bunny and the rendered bunny reference are the **same subject** — the rendered
one comes out **17× thicker**. Feed the server images with gradient shading,
soft highlights, rounded volume, and a clean background. Avoid flat art.

If you generate the source art with an image model, prompt it toward:
`3D rendered, soft studio lighting, smooth volumetric body, gentle gradient
shading, ambient occlusion` and negative-prompt `flat, vector, sticker, pixel
art, cel shading, hard outline`.

---

## CLI tools

```bash
# image → glb (writes into assets/)
python3 tools/generate.py inputs/ref-bunny-03.png --seed 0 --steps 25

# glb → turntable gif (writes into gallery/)
python3 tools/make_gif.py assets/ref-bunny-03.glb
```

---

## Server setup

The client is useless without a TRELLIS2 server to talk to. See
**[`server/README.md`](server/README.md)** for the full deployment guide,
the exact API contract this client speaks, and the **fp16 gotcha** that will
bite you (a one-line preprocessing fix).

---

## License

MIT — see [LICENSE](LICENSE). Generated assets and reference images are included
for demonstration.
