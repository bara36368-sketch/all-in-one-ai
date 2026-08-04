"""Screen-to-Code - screenshot / UI mock to code plus a technical spec.

Sends the image as a base64 data-URI in a multimodal message to the same
router as the other agents, asks for a fenced code block plus spec bullets,
and writes both next to the image (or to --out-dir). Image support depends
on the provider: OpenAI-compatible multimodal models work; the local
androidllm may not accept image_url content.

Commands:
  screentocode convert <image> --lang python|html|react|flutter [--out-dir OUT]
  screentocode check <image>
  screentocode data-uri <image>

Model: cloud key in .env or local androidllm at 127.0.0.1:8080.
"""
import argparse
import base64
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

LANG_EXT = {"python": ".py", "html": ".html", "react": ".jsx", "flutter": ".dart"}
LANG_NAME = {"python": "Python", "html": "HTML", "react": "React (JSX)", "flutter": "Flutter (Dart)"}
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp"}


def data_uri(image):
    """Return the image as a data URI: data:<mime>;base64,..."""
    p = Path(image)
    mime = MIME.get(p.suffix.lower(), "image/png")
    return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode("ascii")


def build_spec_prompt(lang):
    """Prompt that requests a fenced code block + spec bullets for a target lang."""
    return (
        f"Turn this screenshot/UI mock into production-quality {LANG_NAME[lang]} code. "
        f"Output exactly one fenced code block with the full implementation, followed by "
        f"short spec bullets covering: layout structure, components, styling approach, "
        f"interactions/state, and any assumptions you made."
    )


def build_image_message(spec_prompt, image_uri):
    """Multimodal message: text prompt + image_url with a base64 data URI."""
    return [{
        "role": "user",
        "content": [
            {"type": "text", "text": spec_prompt},
            {"type": "image_url", "image_url": {"url": image_uri}},
        ],
    }]


def extract_code_and_spec(text):
    """Split LLM output into (code, spec). None code when no fenced block."""
    blocks = re.findall(r"```(\w*)\n(.*?)```", text, flags=re.DOTALL)
    if not blocks:
        return None, text.strip()
    code = blocks[0][1].strip()
    body = re.sub(r"```.*?```", "", text, flags=re.DOTALL).strip()
    return code, body or None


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
        print("[screentocode] no cloud key found in .env - using local androidllm only",
              file=sys.stderr)
    return Router(providers)


def ask(router, system, user, max_tokens=1024, temperature=0.7):
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    name, resp = router.route(messages, max_tokens=max_tokens, temperature=temperature)
    return name, resp["choices"][0]["message"]["content"]


def cmd_convert(args):
    p = Path(args.image)
    if not p.is_file():
        print("image not found:", args.image)
        return 1
    uri = data_uri(args.image)
    messages = build_image_message(build_spec_prompt(args.lang), uri)
    router = build_router()
    try:
        name, resp = router.route(messages, max_tokens=args.max_tokens, temperature=0.4)
        text = resp["choices"][0]["message"]["content"]
    except Exception as e:
        print(f"LLM unavailable: {e} - start androidllm or set a cloud key in .env")
        return 1

    out_dir = Path(args.out_dir) if args.out_dir else p.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = p.stem
    code, spec = extract_code_and_spec(text)
    if code:
        code_path = out_dir / (stem + LANG_EXT[args.lang])
        code_path.write_text(code + "\n", encoding="utf-8")
        print(f"[via {name}] code written to {code_path}")
    else:
        raw_path = out_dir / (stem + ".raw.md")
        raw_path.write_text(text, encoding="utf-8")
        print(f"[warning] no fenced code block found - raw response saved to {raw_path}",
              file=sys.stderr)
    if spec:
        spec_path = out_dir / (stem + ".spec.md")
        spec_path.write_text(spec + "\n", encoding="utf-8")
        print(f"spec written to {spec_path}")
    return 0


def cmd_check(args):
    if not Path(args.image).is_file():
        print("image not found:", args.image)
        return 1
    print(f"image: {args.image} ({Path(args.image).stat().st_size} bytes)")
    router = build_router()
    ok = False
    for prov in router.providers:
        try:
            healthy = bool(prov.health())
        except Exception:
            healthy = False
        print(f"  {prov.name:12} {'OK ' if healthy else 'DOWN'}")
        ok = ok or healthy
    if not ok:
        print("no provider reachable - start androidllm or set a cloud key in .env")
        return 1
    return 0


def cmd_data_uri(args):
    p = Path(args.image)
    if not p.is_file():
        print("image not found:", args.image)
        return 1
    uri = data_uri(args.image)
    payload = uri.split(",", 1)[1] if "," in uri else uri
    print(f"data uri length: {len(uri)} (base64 payload: {len(payload)} chars)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="screentocode", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("convert", help="convert a screenshot / UI mock to code + spec")
    p.add_argument("image")
    p.add_argument("--lang", required=True, choices=("python", "html", "react", "flutter"))
    p.add_argument("--out-dir", help="write output here instead of next to the image")
    p.add_argument("--max-tokens", type=int, default=2048)

    p = sub.add_parser("check", help="image exists? provider reachable?")
    p.add_argument("image")

    p = sub.add_parser("data-uri", help="print the image's data-URI length")
    p.add_argument("image")

    args = parser.parse_args(argv)

    if args.cmd == "convert":
        return cmd_convert(args)
    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "data-uri":
        return cmd_data_uri(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
