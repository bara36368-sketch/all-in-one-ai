"""Local RAG Brain - offline personal knowledge OS.

Indexes local .md/.txt files into ~512-word chunks, retrieves them with BM25
(or tf-idf), and answers questions grounded in the retrieved chunks via an
optional LLM. Works fully offline: the LLM is best-effort and degrades to
plain search results when no model is reachable.

Store location (first match wins):
  --store PATH, then RAG_STORE, then ~/.all-in-one-ai/rag

Commands:
  rag index <dir>
  rag search <query> [--k 5] [--algo bm25|tfidf]
  rag ask <query> [--k 5]
  rag add <file>
  rag remove <file>
  rag stats
"""
import argparse
import datetime
import json
import math
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.env import load_env
from shared.providers import AndroidLLM, OpenAIProvider
from shared.router import Router

STORE_VERSION = 1
CHUNK_WORDS = 512
K1 = 1.5
B = 0.75
TOKEN_RE = re.compile(r"[a-z0-9]+")
SKIP_DIRS = {"__pycache__", ".git"}
TEXT_EXTS = {".md", ".txt"}


def tokenize(text):
    """Lowercase alphanumeric tokens from a text string."""
    return TOKEN_RE.findall(text.lower())


def chunk_text(text, size=CHUNK_WORDS):
    """Split text into word chunks of at most `size` tokens."""
    words = text.split()
    chunks = []
    for i in range(0, len(words), size):
        chunks.append(" ".join(words[i:i + size]))
    return chunks


def default_store():
    env_path = os.environ.get("RAG_STORE")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".all-in-one-ai" / "rag"


def resolve_store(flag):
    """Resolve the store directory: flag, then env, then default."""
    if flag:
        return Path(flag).expanduser()
    return default_store()


def index_path(store):
    return Path(store) / "index.json"


def load_index(store):
    """Load the index; missing or corrupt files degrade to empty."""
    p = index_path(store)
    if not p.is_file():
        return {"version": STORE_VERSION, "files": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"version": STORE_VERSION, "files": {}}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("version", STORE_VERSION)
    data.setdefault("files", {})
    return data


def save_index(store, data):
    p = index_path(store)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def file_chunks(path):
    """Read a file and split it into chunk records (text + tokens)."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    return [{"text": chunk, "tokens": tokenize(chunk)} for chunk in chunk_text(text)]


def index_file(index, path):
    """Add or update one file's chunks; returns the store key."""
    p = Path(path)
    stats = p.stat()
    key = str(p.resolve())
    index["files"][key] = {
        "path": key,
        "size": stats.st_size,
        "mtime": stats.st_mtime,
        "chunks": file_chunks(p),
    }
    return key


def walk_files(root):
    """Yield text files under root, skipping hidden, cache, and .git entries."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS]
        for name in filenames:
            if name.startswith("."):
                continue
            if Path(name).suffix.lower() not in TEXT_EXTS:
                continue
            yield Path(dirpath) / name


def all_chunks(index):
    """Flatten the index into (key, chunk_index, tokens, text) tuples."""
    out = []
    for key, rec in index["files"].items():
        for i, chunk in enumerate(rec["chunks"]):
            out.append((key, i, chunk["tokens"], chunk["text"]))
    return out


def compute_idf(chunks, term):
    """Standard IDF for a term across all chunks."""
    n = len(chunks)
    df = sum(1 for _, _, tokens, _ in chunks if term in tokens)
    if df == 0:
        return 0.0
    return math.log(1.0 + (n - df + 0.5) / (df + 0.5))


def bm25_score(query_terms, chunk_tokens, n, avgdl, idf_cache):
    """BM25 score for one chunk against the query."""
    dl = len(chunk_tokens)
    freq = {}
    for t in chunk_tokens:
        freq[t] = freq.get(t, 0) + 1
    score = 0.0
    seen = set()
    for t in query_terms:
        if t in seen:
            continue
        seen.add(t)
        tf = freq.get(t, 0)
        if not tf:
            continue
        idf = idf_cache.get(t, 0.0)
        if not idf:
            continue
        denom = tf + K1 * (1 - B + B * dl / avgdl) if avgdl else tf + K1
        score += idf * tf * (K1 + 1) / denom
    return score


def tfidf_score(query_terms, chunk_tokens, idf_cache):
    """Cosine similarity of query and chunk tf-idf vectors."""
    qw = {}
    for t in query_terms:
        qw[t] = qw.get(t, 0) + 1
    cw = {}
    for t in chunk_tokens:
        cw[t] = cw.get(t, 0) + 1
    dot = 0.0
    for t, qf in qw.items():
        idf = idf_cache.get(t, 0.0)
        if idf and t in cw:
            dot += (qf * idf) * (cw[t] * idf)
    qnorm = math.sqrt(sum((f * idf_cache.get(t, 0.0)) ** 2 for t, f in qw.items()))
    cnorm = math.sqrt(sum((f * idf_cache.get(t, 0.0)) ** 2 for t, f in cw.items()))
    if not qnorm or not cnorm:
        return 0.0
    return dot / (qnorm * cnorm)


def retrieve(index, query, k=5, algo="bm25"):
    """Rank chunks for a query; returns (key, score, snippet) tuples."""
    query_terms = tokenize(query)
    if not query_terms:
        return []
    chunks = all_chunks(index)
    if not chunks:
        return []
    n = len(chunks)
    idf_cache = {}
    for t in set(query_terms):
        idf_cache[t] = compute_idf(chunks, t)
    avgdl = sum(len(c[2]) for c in chunks) / n if n else 0.0
    scored = []
    for key, _cidx, tokens, text in chunks:
        if algo == "tfidf":
            score = tfidf_score(query_terms, tokens, idf_cache)
        else:
            score = bm25_score(query_terms, tokens, n, avgdl, idf_cache)
        scored.append((score, key, text))
    scored.sort(key=lambda x: x[0], reverse=True)
    out = []
    for score, key, text in scored[:k]:
        if score <= 0:
            break
        snippet = " ".join(text.split()[:60])
        out.append((key, score, snippet))
    return out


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
    return Router(providers)


def cmd_index(args):
    store = resolve_store(args.store)
    index = load_index(store)
    root = Path(args.dir)
    if not root.is_dir():
        print(f"not a directory: {args.dir}")
        return 1
    added = 0
    for path in walk_files(root):
        index_file(index, path)
        added += 1
    save_index(store, index)
    print(f"indexed {added} file(s) into {index_path(store)}")
    return 0


def cmd_search(args):
    store = resolve_store(args.store)
    index = load_index(store)
    results = retrieve(index, args.query, k=args.k, algo=args.algo)
    if not results:
        print("no results")
        return 0
    for key, score, snippet in results:
        print(f"{Path(key).name}  score={score:.4f}")
        print(f"  {snippet}...")
    return 0


def cmd_ask(args):
    store = resolve_store(args.store)
    index = load_index(store)
    results = retrieve(index, args.query, k=args.k)
    if not results:
        print("no relevant chunks found - add files with `rag index <dir>` first")
        return 1
    context = "\n\n".join(f"[{Path(key).name}]\n{snippet}" for key, _score, snippet in results)
    try:
        router = build_router()
        messages = [
            {"role": "system", "content": "You answer strictly from the provided context chunks. "
                                          "If the context doesn't contain the answer, say so."},
            {"role": "user", "content": f"Question: {args.query}\n\nContext:\n{context}"},
        ]
        name, resp = router.route(messages, max_tokens=512, temperature=0.2)
        print(f"[answer via {name}]")
        print(resp["choices"][0]["message"]["content"])
    except Exception as e:
        print(f"(LLM unavailable: {e} - showing retrieval results instead)")
        for key, score, snippet in results:
            print(f"{Path(key).name}  score={score:.4f}")
            print(f"  {snippet}...")
        return 1
    print("\n[sources]")
    for key, _score, _snippet in results:
        print(f"  {key}")
    return 0


def cmd_add(args):
    store = resolve_store(args.store)
    index = load_index(store)
    p = Path(args.file)
    if not p.is_file():
        print(f"file not found: {args.file}")
        return 1
    if p.suffix.lower() not in TEXT_EXTS:
        print(f"unsupported type '{p.suffix}' (expected .md or .txt)")
        return 1
    key = index_file(index, p)
    save_index(store, index)
    print(f"added {Path(key).name} ({len(index['files'][key]['chunks'])} chunk(s))")
    return 0


def cmd_remove(args):
    store = resolve_store(args.store)
    index = load_index(store)
    key = str(Path(args.file).resolve())
    if key not in index["files"]:
        print(f"not indexed: {args.file}")
        return 1
    del index["files"][key]
    save_index(store, index)
    print(f"removed {Path(key).name}")
    return 0


def cmd_stats(args):
    store = resolve_store(args.store)
    index = load_index(store)
    files = len(index["files"])
    chunks = sum(len(rec["chunks"]) for rec in index["files"].values())
    tokens = sum(len(c["tokens"]) for rec in index["files"].values() for c in rec["chunks"])
    print(f"files: {files}")
    print(f"chunks: {chunks}")
    print(f"tokens: {tokens}")
    print(f"store: {index_path(store)}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="rag", description=__doc__)
    parser.add_argument("--store", help="store directory "
                        "(default: ~/.all-in-one-ai/rag or RAG_STORE)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("index", help="index a directory of .md/.txt files")
    p.add_argument("dir")

    p = sub.add_parser("search", help="retrieve chunks")
    p.add_argument("query")
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--algo", choices=("bm25", "tfidf"), default="bm25")

    p = sub.add_parser("ask", help="grounded LLM answer over retrieved chunks")
    p.add_argument("query")
    p.add_argument("--k", type=int, default=5)

    p = sub.add_parser("add", help="index a single file")
    p.add_argument("file")

    p = sub.add_parser("remove", help="drop a file from the index")
    p.add_argument("file")

    sub.add_parser("stats", help="index statistics")

    args = parser.parse_args(argv)

    if args.cmd == "index":
        return cmd_index(args)
    if args.cmd == "search":
        return cmd_search(args)
    if args.cmd == "ask":
        return cmd_ask(args)
    if args.cmd == "add":
        return cmd_add(args)
    if args.cmd == "remove":
        return cmd_remove(args)
    if args.cmd == "stats":
        return cmd_stats(args)
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    sys.exit(main())
