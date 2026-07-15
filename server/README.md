# TRELLIS2 Server — setup & API contract

The client in this repo talks to a GPU server that turns a single image into a
GLB. That server is [Microsoft **TRELLIS**](https://github.com/microsoft/TRELLIS)
(image-to-3D via structured 3D latents) wrapped in a small FastAPI/NIM service
that exposes the contract below.

This guide covers: hardware, bringing TRELLIS up, the exact HTTP contract the
client expects, and the **one preprocessing bug** that will cost you an
afternoon if you don't know about it.

---

## 1. Hardware & environment

- **GPU:** NVIDIA with ≥ 16 GB VRAM (24 GB comfortable). CUDA 11.8/12.1.
- **OS:** Ubuntu 22.04 / 24.04.
- **Python:** 3.10–3.11 in a fresh conda/venv.

```bash
git clone https://github.com/microsoft/TRELLIS.git
cd TRELLIS
conda create -n trellis python=3.11 -y && conda activate trellis
# follow TRELLIS' own setup for torch + the CUDA extensions (flexicubes, nvdiffrast, etc.)
./setup.sh --new-env --basic --xformers --flash-attn --diffoctreerast --spconv --mipgaussian --nvdiffrast
pip install fastapi uvicorn[standard] python-multipart pillow trimesh
```

Smoke-test the model loads and runs on one image before wiring HTTP.

---

## 2. The API contract (what the client speaks)

Base URL is whatever you set as `TRELLIS2_ENDPOINT`. **Every** request carries
the header `X-API-Key: <key>`.

### `GET /health`

```json
{ "status": "ok", "nim_ready": true, "busy": false }
```

- `nim_ready` — model weights loaded and warm. The client waits on this.
- `busy` — a generation is in flight. TRELLIS handles **one request at a time**;
  the client polls and retries rather than overlapping calls.

### `POST /v1/generate`  (`multipart/form-data`)

| field | type | default | notes |
|-------|------|---------|-------|
| `image` | file | — | required, ≤ 20 MB, PNG/JPG |
| `seed`  | int  | `0`  | |
| `steps` | int  | `25` | sampler steps |

**Success `200`:**

```json
{ "artifact": { "type": "glb", "base64": "Z2xURgIAAAB..." } }
```

`artifact.base64` decodes to a binary GLB (magic bytes `glTF`). The client
base64-decodes it straight to `<name>.glb`.

**Errors** (client handles each): `401` bad/missing key · `422` missing `image`
field · `400` corrupt image · `503` `{"error_code":"busy"}` GPU busy (retry) ·
`503` model not ready · `502`/`500` inference error.

---

## 3. Minimal server sketch

```python
# app.py — illustrative; adapt to your TRELLIS install
import base64, io, os, threading
from fastapi import FastAPI, UploadFile, Form, Header, HTTPException
from fastapi.responses import JSONResponse
from PIL import Image
import torch, trimesh
from trellis.pipelines import TrellisImageTo3DPipeline
from trellis.utils import postprocessing_utils

API_KEY = os.environ["TRELLIS_API_KEY"]
app = FastAPI()
_lock = threading.Lock()
_state = {"ready": False, "busy": False}

pipe = TrellisImageTo3DPipeline.from_pretrained("microsoft/TRELLIS-image-large")
pipe.cuda()
_state["ready"] = True

def auth(x_api_key: str | None):
    if x_api_key != API_KEY:
        raise HTTPException(401, "unauthorized: missing or invalid X-API-Key")

@app.get("/health")
def health(x_api_key: str = Header(None)):
    auth(x_api_key)
    return {"status": "ok", "nim_ready": _state["ready"], "busy": _state["busy"]}

@app.post("/v1/generate")
async def generate(image: UploadFile, seed: int = Form(0), steps: int = Form(25),
                   x_api_key: str = Header(None)):
    auth(x_api_key)
    if _state["busy"]:
        return JSONResponse(503, {"status": "error", "error_code": "busy",
                                  "message": "GPU busy, retry"})
    with _lock:
        _state["busy"] = True
        try:
            img = Image.open(io.BytesIO(await image.read())).convert("RGB")
            # >>> see the fp16 gotcha in §4 <<<
            with torch.autocast("cuda", dtype=torch.float16):
                out = pipe.run(img, seed=seed,
                               sparse_structure_sampler_params={"steps": steps},
                               slat_sampler_params={"steps": steps})
            glb = postprocessing_utils.to_glb(out["gaussian"][0], out["mesh"][0])
            buf = io.BytesIO(); glb.export(buf, file_type="glb")
            b64 = base64.b64encode(buf.getvalue()).decode()
            return {"artifact": {"type": "glb", "base64": b64}}
        finally:
            _state["busy"] = False
```

Run it:

```bash
TRELLIS_API_KEY=your-key uvicorn app:app --host 0.0.0.0 --port 443 \
  --ssl-keyfile key.pem --ssl-certfile cert.pem
```

(Self-signed TLS is fine — the client sends `verify=False`.)

---

## 4. The fp16 gotcha (real bug we hit)

Symptom — every request fails in ~0.3 s with:

```
RuntimeError: Input type (float) and bias type (c10::Half) should be the same
```

Cause: the model weights are loaded in **fp16** but the preprocessed image
tensor is **fp32**, so the very first conv layer mismatches. It looks like a bad
request but the request is fine — the crash is in the model forward pass.

Fix (any one):

1. Wrap inference in `with torch.autocast("cuda", dtype=torch.float16):` (shown above).
2. Cast the input tensor to half before the forward pass: `x = x.half()`.
3. Load the model in fp32 instead of fp16.

There is **no client-side workaround** — an image always decodes to an fp32
tensor server-side. Fix it here.

---

## 5. Notes

- **One at a time.** TRELLIS is VRAM-heavy; serialise with a lock and surface
  `busy` in `/health`. The client already respects it.
- **Warmup.** After boot, `/health` reports `nim_ready:false` until weights load
  and (ideally) one warmup inference runs. The client waits this out.
- **Cold first call** can take longer than steady-state; budget ~30–90 s per gen.
