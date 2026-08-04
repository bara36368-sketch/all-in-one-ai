"""AI 3D Asset - text/photo to 3D asset orchestrator for e-commerce and games.

Pipeline:
  1. check     detect blender, trimesh/pymeshlab, xatlas, an image-gen CLI
  2. prompt    LLM expands a text idea into a detailed 3D prompt (+ .md file)
  3. plan      print the toolchain and write blender retopo.py + export.py
  4. scaffold  write the full blender-pipeline folder regardless of tools

Model: cloud key in .env or local androidllm at 127.0.0.1:8080.
Blender is only needed to run the generated scripts, not to plan.
"""
import argparse
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

IMAGE_GEN_CLIS = ("stablediffusion", "stable-diffusion", "comfy", "comfyui",
                  "fooocus", "sd", "a1111")

BLENDER_RETOPO = '''"""AI 3D Asset - Blender cleanup: decimate + retopo-friendly prep."""
import bpy
import sys

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
src = argv[0] if argv else "raw.obj"
out = argv[1] if len(argv) > 1 else "cleaned.glb"

if src.endswith(".obj"):
    bpy.ops.wm.obj_import(filepath=src)
    obj = bpy.context.selected_objects[0]
elif src.endswith(".ply"):
    bpy.ops.wm.ply_import(filepath=src)
    obj = bpy.context.selected_objects[0]
else:
    bpy.ops.wm.open_mainfile(filepath=src)
    obj = bpy.context.active_object

mod = obj.modifiers.new(name="decimate", type="DECIMATE")
mod.ratio = 0.5
bpy.ops.object.modifier_apply(modifier="decimate")

bpy.ops.object.shade_smooth()

if out.endswith(".glb"):
    bpy.ops.export_scene.gltf(filepath=out, export_format="GLB")
else:
    bpy.ops.export_scene.fbx(filepath=out)
'''

BLENDER_EXPORT = '''"""AI 3D Asset - export the cleaned mesh to GLB or FBX."""
import bpy
import sys

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
src = argv[0] if argv else "cleaned.glb"
fmt = argv[1] if len(argv) > 1 else "glb"

if src.endswith(".glb"):
    bpy.ops.wm.open_mainfile(filepath=src)
else:
    bpy.ops.wm.obj_import(filepath=src)

if fmt == "fbx":
    bpy.ops.export_scene.fbx(filepath="asset.fbx")
else:
    bpy.ops.export_scene.gltf(filepath="asset.glb", export_format="GLB")
'''

BLENDER_BAKE = '''"""AI 3D Asset - unwrap and bake PBR maps (BaseColor/Roughness/Normal)."""
import bpy

obj = bpy.context.active_object
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.uv.unwrap(method="ANGLE_BASED", margin=0.002)
bpy.ops.object.mode_set(mode="OBJECT")

for name in ("BaseColor", "Roughness", "Normal"):
    img = bpy.data.images.new(name=name, width=2048, height=2048)
    node = obj.data.materials[0].node_tree.nodes.new("ShaderNodeTexImage")
    node.image = img

bpy.context.scene.render.bake_type = "COMBINED"
bpy.ops.object.bake(type="COMBINED", save_mode="EXTERNAL")
'''

PIPELINE_README = '''# AI 3D Asset - Blender pipeline

## Steps
1. capture - text-to-3D (tripo/meshy/instantmesh) or photogrammetry
2. cleanup - retopo.py: decimate + smooth + re-export
3. texture - bake.py: unwrap + bake PBR maps
4. export  - export.py: write GLB or FBX

## Windows commands
    blender --background --python retopo.py -- raw.obj cleaned.glb
    blender --background --python export.py -- cleaned.glb fbx

## Files
- retopo.py  decimate + shade smooth + re-export
- bake.py    uv unwrap + PBR texture bake
- export.py  glb/fbx export
'''


def build_router():
    env = load_env()
    providers = []
    cloud = (
        ("openrouter", env.get("OPENROUTER_KEY"), "https://openrouter.ai/api/v1",
         "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free"),
        ("groq", env.get("GROQ_KEY"), "https://api.groq.com/openai",
         "meta-llama/llama-3.3-70b-versatile"),
        ("nvidia", env.get("NVIDIA_NIM_KEY"), "https://integrate.api.nvidia.com/v1",
         "nvidia/nemotron-3-ultra-550b-a55b"),
        ("cerebras", env.get("CEREBRAS_KEY"), "https://api.cerebras.ai/v1", "zai-glm-4.7"),
        ("google", env.get("GEMINI_KEY"), "https://generativelanguage.googleapis.com/v1beta/openai",
         "gemini-3.5-flash"),
    )
    for name, key, url, model in cloud:
        if key:
            providers.append(OpenAIProvider(url, api_key=key, model=model, name=name))
    providers.append(AndroidLLM("http://127.0.0.1:8080", model="auto", name="androidllm"))
    if not any(not isinstance(p, AndroidLLM) for p in providers):
        print("[ai3d] no cloud key found in .env - using local androidllm only",
              file=sys.stderr)
    return Router(providers)


def slugify(text):
    slug = re.sub(r"[^0-9a-z]+", "-", text.lower()).strip("-")
    return slug or "asset"


def detect(which_fn=None, import_fn=None):
    """Return blender path, python-module booleans, and an image-gen CLI path."""
    which = which_fn or shutil.which

    def can_import(name):
        if import_fn is not None:
            return bool(import_fn(name))
        try:
            __import__(name)
            return True
        except Exception:
            return False

    img = None
    for cli in IMAGE_GEN_CLIS:
        found = which(cli)
        if found:
            img = found
            break
    return {
        "blender": which("blender"),
        "trimesh": can_import("trimesh"),
        "pymeshlab": can_import("pymeshlab"),
        "xatlas": can_import("xatlas"),
        "imagegen": img,
    }


def template_prompt(text):
    return (
        f"# 3D Asset Brief: {text}\n\n"
        "## Subject\n"
        f"{text}\n\n"
        "## Style\n"
        "Clean topology, PBR-ready, game-engine friendly, no floating geometry.\n\n"
        "## Materials\n"
        "BaseColor, Roughness, Metalness, Normal maps at 2K, UV unwrapped.\n\n"
        "## Lighting\n"
        "Three-point studio lighting, neutral background, soft shadows.\n\n"
        "## Camera\n"
        "Turntable orbit, 45-degree elevation, asset centered and framed.\n\n"
        "## Suggested tool\n"
        "Blender geometry nodes for cleanup, xatlas for UVs, export to GLB/FBX."
    )


def expand_prompt(text, router):
    name, resp = router.route(
        [
            {"role": "system",
             "content": "You expand a one-line idea into a detailed 3D asset brief. "
                        "Cover Subject, Style, Materials, Lighting, Camera and a "
                        "Suggested tool."},
            {"role": "user", "content": f"Idea: {text}\n\nWrite the brief as markdown."},
        ],
        max_tokens=2048, temperature=0.5)
    content = resp["choices"][0]["message"]["content"] if isinstance(resp, dict) else None
    return name, content


def build_toolchain(text, out_dir=None):
    out_dir = Path(out_dir) if out_dir else Path(slugify(text) + "_3d")
    return {
        "subject": text,
        "out_dir": out_dir,
        "slug": slugify(text),
        "steps": [
            ("capture", f"text-to-3D ({text}) via tripo/meshy/instantmesh, or "
                        f"photogrammetry (meshroom/colmap) when photo sets are given"),
            ("cleanup", f'blender --background --python "{out_dir / "retopo.py"}" '
                        f'-- "{out_dir / "raw.obj"}" "{out_dir / "cleaned.glb"}"'),
            ("texture", "uv-unwrap + bake PBR maps (xatlas or blender bake.py); "
                        "image-gen CLI for a color pass"),
            ("export", f'blender --background --python "{out_dir / "export.py"}" '
                       f'-- "{out_dir / "cleaned.glb"}" fbx'),
        ],
        "commands": {
            "retopo": (f'blender --background --python "{out_dir / "retopo.py"}" '
                       f'-- "{out_dir / "raw.obj"}" "{out_dir / "cleaned.glb"}"'),
            "export": (f'blender --background --python "{out_dir / "export.py"}" '
                       f'-- "{out_dir / "cleaned.glb"}" fbx'),
        },
    }


def render_toolchain(tc):
    lines = [f"3D toolchain for '{tc['subject']}' -> {tc['out_dir']}", ""]
    for i, (name, desc) in enumerate(tc["steps"], 1):
        lines.append(f"{i}) {name}")
        lines.append(f"   {desc}")
    lines.append("")
    lines.append("generated scripts in out-dir: retopo.py (decimate + retopo), "
                 "export.py (glb/fbx); open retopo.py in Blender for a GUI pass.")
    return "\n".join(lines)


def scaffold_files():
    return {
        "retopo.py": BLENDER_RETOPO,
        "export.py": BLENDER_EXPORT,
        "bake.py": BLENDER_BAKE,
        "README.md": PIPELINE_README,
    }


def write_scaffold(out_dir, names=None):
    files = scaffold_files()
    out_dir.mkdir(parents=True, exist_ok=True)
    chosen = names or tuple(files)
    for name in chosen:
        (out_dir / name).write_text(files[name], encoding="utf-8")


def cmd_check(args):
    tools = detect()
    for key in ("blender", "trimesh", "pymeshlab", "xatlas", "imagegen"):
        val = tools.get(key)
        if val is True:
            print(f"{key:10} available (python import)")
        elif val:
            print(f"{key:10} found at {val}")
        else:
            print(f"{key:10} not found")
    return 0


def cmd_prompt(args):
    out_dir = Path(args.out_dir) if args.out_dir else Path.cwd() / (slugify(args.text) + "_prompt")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{slugify(args.text)}.prompt.md"
    try:
        router = build_router()
        name, content = expand_prompt(args.text, router)
        text = content or template_prompt(args.text)
        print(f"[via {name}]")
    except Exception as e:
        text = template_prompt(args.text)
        print(f"[ai3d] LLM unavailable ({e}) - using built-in template", file=sys.stderr)
    path.write_text(text.strip() + "\n", encoding="utf-8")
    print(f"[ai3d] prompt written to {path}")
    return 0


def cmd_plan(args):
    tc = build_toolchain(args.text, args.out_dir)
    out_dir = tc["out_dir"]
    out_dir.mkdir(parents=True, exist_ok=True)
    write_scaffold(out_dir, names=("retopo.py", "export.py"))
    print(render_toolchain(tc))
    return 0


def cmd_scaffold(args):
    out_dir = Path(args.out_dir)
    write_scaffold(out_dir)
    print(f"[ai3d] blender pipeline scaffold written to {out_dir}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="ai3d-asset", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="detect local tools")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("prompt", help="LLM-expand a text idea into a 3D prompt")
    p.add_argument("text")
    p.add_argument("--out-dir", help="output directory")
    p.set_defaults(fn=cmd_prompt)

    p = sub.add_parser("plan", help="print toolchain + write blender scripts")
    p.add_argument("text")
    p.add_argument("--out-dir", help="output directory")
    p.set_defaults(fn=cmd_plan)

    p = sub.add_parser("scaffold", help="write full blender-pipeline folder")
    p.add_argument("out_dir", metavar="out-dir")
    p.set_defaults(fn=cmd_scaffold)

    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
