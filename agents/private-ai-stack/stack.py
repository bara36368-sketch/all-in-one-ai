"""Private AI Stack - turnkey Ollama + Open WebUI + RAG scaffolder.

Generates a docker-compose.yml, .env.example, models.txt (GGUF picks by RAM
tier), a README, and start scripts for a self-hosted private AI stack for
SMBs that can't send data to the cloud. Everything is local: Ollama for
inference, Open WebUI as the interface, RAG docs staged under rag/.

Commands:
  stack check
  stack plan [--port 8080]
  stack init [--out-dir DIR] [--ram-gb 8] [--port 8080] [--force]
  stack status
  stack rag-add <doc> [--out-dir DIR]
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

COMPONENTS = [
    {"name": "ollama", "image": "ollama/ollama:latest", "port": 11434,
     "volumes": ["ollama:/root/.ollama"]},
    {"name": "open-webui", "image": "ghcr.io/open-webui/open-webui:main", "port": 8080,
     "volumes": ["open-webui:/app/backend/data"]},
]

RAM_TIERS = [
    {"ram": 4, "models": ["qwen3:0.6b", "llama3.2:1b", "gemma3:1b"]},
    {"ram": 8, "models": ["qwen3:0.6b", "llama3.2:1b", "gemma3:1b",
                          "qwen3:1.7b", "llama3.2:3b"]},
    {"ram": 16, "models": ["qwen3:1.7b", "llama3.2:3b", "gemma3:4b",
                           "qwen3:4b", "phi3:mini"]},
    {"ram": 32, "models": ["llama3.2:3b", "gemma3:4b", "qwen3:4b",
                           "qwen3:14b", "llama3.3:70b"]},
]


def models_for_ram(ram_gb):
    """Model names whose 4-bit weights fit the highest RAM tier <= ram_gb."""
    tier = RAM_TIERS[0]
    for t in RAM_TIERS:
        if ram_gb >= t["ram"]:
            tier = t
    return list(tier["models"])


def plan_text(port):
    """Render the components/ports/volumes plan."""
    lines = ["Private AI Stack plan", ""]
    for c in COMPONENTS:
        p = port if c["name"] == "open-webui" else c["port"]
        lines.append(f"- {c['name']}: image={c['image']}, port={p}")
        lines.append(f"    volumes: {', '.join(c['volumes'])}")
    lines.append("")
    lines.append(f"web UI: http://localhost:{port}")
    lines.append("ollama: http://localhost:11434")
    return "\n".join(lines)


def compose_text(port):
    """docker-compose.yml template with the given web UI port."""
    return (
        "services:\n"
        "  ollama:\n"
        "    image: ollama/ollama:latest\n"
        "    ports:\n"
        "      - \"11434:11434\"\n"
        "    volumes:\n"
        "      - ollama:/root/.ollama\n"
        "    restart: unless-stopped\n"
        "  open-webui:\n"
        "    image: ghcr.io/open-webui/open-webui:main\n"
        "    ports:\n"
        f"      - \"{port}:8080\"\n"
        "    volumes:\n"
        "      - open-webui:/app/backend/data\n"
        "    environment:\n"
        "      - OLLAMA_BASE_URL=http://ollama:11434\n"
        "    depends_on:\n"
        "      - ollama\n"
        "    restart: unless-stopped\n"
        "volumes:\n"
        "  ollama:\n"
        "  open-webui:\n"
    )


def env_example_text():
    """.env.example template."""
    return (
        "# Private AI Stack - copy to .env and adjust\n"
        "WEBUI_PORT=8080\n"
        "OLLAMA_HOST=0.0.0.0\n"
        "# Optional: bind the stack to a local network or VPN.\n"
    )


def models_text(ram_gb):
    """models.txt content: recommended GGUF pulls for a RAM tier."""
    lines = [f"# Recommended models for <= {ram_gb} GB RAM (4-bit GGUF)"]
    lines.append("# pull with:  ollama pull <name>")
    lines.append("")
    lines += models_for_ram(ram_gb)
    return "\n".join(lines) + "\n"


def readme_text():
    return (
        "# Private AI Stack\n\n"
        "Local Ollama + Open WebUI + RAG for private SMBs. Nothing leaves "
        "the machine.\n\n"
        "## Quick start\n\n"
        "```\n"
        "docker compose up -d\n"
        "docker compose exec ollama ollama pull qwen3:1.7b\n"
        "```\n\n"
        "Open the UI at http://localhost:8080. Add your docs to `rag/` and "
        "reference them in prompts, or wire this stack to the `rag-brain` "
        "agent for retrieval.\n"
    )


def start_sh_text(port):
    return (
        "#!/usr/bin/env sh\n"
        "set -e\n"
        "echo 'starting private ai stack...'\n"
        "docker compose up -d\n"
        f"echo 'web UI: http://localhost:{port}'\n"
    )


def start_ps1_text(port):
    return (
        "$ErrorActionPreference = 'Stop'\n"
        "Write-Host 'starting private ai stack...'\n"
        "docker compose up -d\n"
        f"Write-Host 'web UI: http://localhost:{port}'\n"
    )


def cmd_plan(args):
    print(plan_text(args.port))
    return 0


def cmd_init(args):
    target = Path(args.out_dir) if args.out_dir else Path.cwd() / "private-ai-stack"
    if target.exists() and any(target.iterdir()) and not args.force:
        print(f"refusing to overwrite non-empty directory {target} (use --force)")
        return 1
    target.mkdir(parents=True, exist_ok=True)
    (target / "scripts").mkdir(exist_ok=True)
    (target / "rag").mkdir(exist_ok=True)
    (target / "docker-compose.yml").write_text(compose_text(args.port), encoding="utf-8")
    (target / ".env.example").write_text(env_example_text(), encoding="utf-8")
    (target / "models.txt").write_text(models_text(args.ram_gb), encoding="utf-8")
    (target / "README.md").write_text(readme_text(), encoding="utf-8")
    (target / "scripts" / "start.sh").write_text(start_sh_text(args.port), encoding="utf-8")
    (target / "scripts" / "start.ps1").write_text(start_ps1_text(args.port), encoding="utf-8")
    print(f"scaffolded private AI stack in {target}")
    print(f"  start:  docker compose up -d")
    print(f"  web UI: http://localhost:{args.port}")
    return 0


def docker_compose_available(which_fn=None):
    """True when `docker-compose` or the `docker compose` plugin exists."""
    which = which_fn or shutil.which
    if which("docker-compose"):
        return True
    if not which("docker"):
        return False
    try:
        subprocess.run(["docker", "compose", "version"],
                       capture_output=True, timeout=10)
        return True
    except Exception:
        return False


def cmd_check(args, which_fn=None):
    which = which_fn or shutil.which
    docker = bool(which("docker"))
    compose = docker_compose_available(which_fn=which_fn)
    ollama = bool(which("ollama"))
    print(f"{'docker':15} {'found' if docker else 'not found'}")
    print(f"{'docker-compose':15} {'found' if compose else 'not found'}")
    print(f"{'ollama':15} {'found' if ollama else 'not found'}")
    return 0


def cmd_status(args, which_fn=None):
    which = which_fn or shutil.which
    if not which("docker") and not which("docker-compose"):
        print("docker not found - start the stack with: docker compose up -d "
              "(or install Docker)")
        return 1
    try:
        proc = subprocess.run(["docker", "compose", "ps"],
                              capture_output=True, text=True, timeout=30)
        print(proc.stdout or proc.stderr or "(docker compose ps returned no output)")
        return proc.returncode
    except Exception as e:
        print(f"docker compose ps failed: {e}")
        return 1


def cmd_rag_add(args):
    doc = Path(args.doc)
    if not doc.is_file():
        print(f"file not found: {args.doc}")
        return 1
    target_dir = Path(args.out_dir) if args.out_dir else Path.cwd() / "rag"
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / doc.name
    dest.write_bytes(doc.read_bytes())
    print(f"staged {doc.name} into {dest}")
    print("hint: point rag-brain at this folder (`rag index <dir>`) or pull "
          "the model and reference the doc in the chat.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="stack", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="detect docker / docker-compose / ollama")
    p.add_argument("--which", dest="which_tool", help="(reserved)")

    p = sub.add_parser("plan", help="print components, ports, volumes")
    p.add_argument("--port", type=int, default=8080)

    p = sub.add_parser("init", help="scaffold the stack files")
    p.add_argument("--out-dir", help="output directory "
                                     "(default: ./private-ai-stack)")
    p.add_argument("--ram-gb", type=int, default=8, help="device RAM tier")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--force", action="store_true", help="overwrite existing dir")

    p = sub.add_parser("status", help="run docker compose ps if docker is present")
    p.add_argument("--which", dest="which_tool", help="(reserved)")

    p = sub.add_parser("rag-add", help="stage a document into rag/")
    p.add_argument("doc")
    p.add_argument("--out-dir", help="target dir for rag/ (default: ./rag)")

    args = parser.parse_args(argv)

    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "plan":
        return cmd_plan(args)
    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "rag-add":
        return cmd_rag_add(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
