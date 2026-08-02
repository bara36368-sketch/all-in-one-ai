"""Read .env from the agent working directory or the monorepo root.

Returns a dict; never raises. Keys are case-insensitive.
"""
import os
from pathlib import Path


def load_env(start_dir=None):
    env = {}
    candidates = []
    if start_dir:
        candidates.append(Path(start_dir))
    candidates.append(Path.cwd())
    here = Path(__file__).resolve().parent
    for _ in range(4):
        if here not in candidates:
            candidates.append(here)
        here = here.parent
    seen = set()
    for base in candidates:
        p = base / ".env"
        try:
            resolved = p.resolve()
        except OSError:
            continue
        if resolved in seen or not p.is_file():
            continue
        seen.add(resolved)
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip().strip('"').strip("'")
            v = v.strip().strip('"').strip("'")
            if k and k not in env:
                env[k] = v
    return env


def get(key, default=None, env=None):
    e = env if env is not None else load_env()
    return e.get(key, os.environ.get(key, default))
