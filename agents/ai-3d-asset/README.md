# AI 3D Asset

Text/photo to 3D asset orchestrator for e-commerce and games. Describe an
object and the agent turns it into a detailed 3D brief, then plans (and
generates) the Blender pipeline — cleanup, texturing, export — so you go from
idea to `.glb`/`.fbx` without writing Blender scripts by hand.

Pipeline: **check -> prompt -> plan -> scaffold**

## Quick start

```
python ai3d_asset.py check                              # detect blender + python modules
python ai3d_asset.py prompt "low poly office chair"     # LLM brief -> <slug>.prompt.md
python ai3d_asset.py plan "low poly office chair"       # toolchain + writes retopo.py/export.py
python ai3d_asset.py scaffold ./pipeline                # full folder (scripts + README)
```

`prompt` writes a markdown brief (Subject, Style, Materials, Lighting, Camera,
Suggested tool) via the shared router; if the LLM is unreachable it falls back
to a built-in template. `plan` writes `retopo.py` (decimate + smooth) and
`export.py` (glb/fbx) into the out-dir. `scaffold` writes the complete
Blender-pipeline folder regardless of installed tools.

## Tooling

| Tool | Used for |
|---|---|
| Blender (`blender`) | run generated scripts: cleanup + export |
| `trimesh` / `pymeshlab` | python-side mesh processing (optional) |
| `xatlas` | UV unwrapping (optional) |
| image-gen CLI (comfy/sd/fooocus/...) | color/texture pass (optional) |

Run the generated scripts in batch:

```
blender --background --python retopo.py -- raw.obj cleaned.glb
blender --background --python export.py -- cleaned.glb fbx
```

## Model

Cloud key in `.env` or local androidllm at `127.0.0.1:8080` — same router as
the other agents (`shared/`).

## Tests

```
python -m unittest discover -s tests -v
```
