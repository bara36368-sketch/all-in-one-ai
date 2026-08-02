"""Language registry: detection + per-language expert knowledge.

Five first-class languages: Python, TypeScript, Rust, Go, SQL.
Each profile carries detection rules, canonical toolchain, lint/test
commands, and the expert rules injected into the model prompt so the
agent is genuinely good at that language.
"""

LANGUAGES = {
    "python": {
        "label": "Python",
        "extensions": {".py", ".pyw"},
        "aliases": {"py"},
        "tools": {
            "formatter": "ruff format / black",
            "linter": "ruff check",
            "typecheck": "mypy --strict",
            "test": "pytest",
            "pkg": "uv / pip",
        },
        "expertise": [
            "Prefer type hints everywhere; run mypy --strict clean.",
            "Use dataclasses or @dataclass(frozen=True) for data containers.",
            "async/await over threading; use asyncio.gather with care for exceptions.",
            "Context managers (with) for resources; try/finally for cleanup.",
            "PEP 8 naming: snake_case funcs/vars, PascalCase classes, UPPER_CASE constants.",
            "Prefer pathlib.Path over os.path.",
            "Sequence/collection access: use list[str], dict[str, Any] generics (3.9+).",
            "Prefer explicit error handling (raise typed exceptions) over bare except.",
            "Comprehensions and generator expressions over map/filter for clarity.",
            "Use functools.cache for memoization; profile before optimizing.",
        ],
    },
    "typescript": {
        "label": "TypeScript",
        "extensions": {".ts", ".tsx", ".mts", ".cts"},
        "aliases": {"ts", "node", "js"},
        "tools": {
            "formatter": "prettier",
            "linter": "eslint",
            "typecheck": "tsc --noEmit",
            "test": "vitest / jest",
            "pkg": "pnpm / npm",
        },
        "expertise": [
            "Strict mode is non-negotiable: noUnusedLocals, noImplicitAny, strictNullChecks.",
            "Model data with interfaces; use type aliases for unions/intersections.",
            "Use zod for runtime validation of external/API data, then derive types.",
            "Prefer discriminated unions over optional-field flags.",
            "async/await; never ignore rejected promises (handle or annotate).",
            "Use readonly arrays (ReadonlyArray<T> / as const) for immutability.",
            "Exhaustive switch: add a default that asserts never.",
            "Avoid any; use unknown + narrowing; prefer satisfies over casting.",
            "Prefer explicit return types on exported functions.",
            "Functional style: prefer pure functions, avoid mutation where readable.",
        ],
    },
    "rust": {
        "label": "Rust",
        "extensions": {".rs"},
        "aliases": {"rust", "cargo"},
        "tools": {
            "formatter": "cargo fmt",
            "linter": "cargo clippy -- -D warnings",
            "typecheck": "cargo check",
            "test": "cargo test",
            "pkg": "cargo",
        },
        "expertise": [
            "Borrow checker first: prefer &T over clones, lifetimes explicit when needed.",
            "Ownership: one owner, move semantics; use Rc/Arc + RefCell/Mutex only when necessary.",
            "Prefer Result over panics; main() returns Result and uses ? everywhere.",
            "Use thiserror/anyhow patterns for error types in apps vs libs.",
            "enums (ADTs) + match for state modeling; exhaustive match with wildcard when needed.",
            "Clippy must pass with -D warnings; no unwrap() in non-test code (use expect with reason).",
            "Idiomatic iterator chains over indexed loops.",
            "Prefer &[T] and &str as parameter types; impl Trait for return.",
            "Struct-of-traits design; keep trait objects small, use generics where possible.",
            "Document public items with ///; run cargo doc to verify.",
        ],
    },
    "go": {
        "label": "Go",
        "extensions": {".go"},
        "aliases": {"golang", "go"},
        "tools": {
            "formatter": "gofmt / gofmt -s",
            "linter": "golangci-lint / go vet",
            "typecheck": "go build",
            "test": "go test ./...",
            "pkg": "go mod",
        },
        "expertise": [
            "gofmt/goimports output is the style; never hand-format differently.",
            "Error handling is explicit: if err != nil { return ... } — never ignore errors.",
            "Prefer error wrapping with %w for context; errors.Is/As for checking.",
            "Zero-value semantics: design types so zero value is usable.",
            "Prefer interfaces small and consumer-defined; accept interfaces, return structs.",
            "Use context.Context as first param in functions that block/IO.",
            "goroutines: always know how they exit; use sync.WaitGroup or errgroup for fan-out.",
            "Prefer channels for signaling, mutex for shared state; keep ownership clear.",
            "Use table-driven tests + t.Run subtests; assert with testing or testify.",
            "Prefer composing small structs over deep inheritance (none anyway).",
        ],
    },
    "sql": {
        "label": "SQL",
        "extensions": {".sql"},
        "aliases": {"postgres", "pg", "sqlite", "mysql"},
        "tools": {
            "formatter": "sqlfluff",
            "linter": "sqlfluff lint",
            "typecheck": "EXPLAIN ANALYZE",
            "test": "pgTAP / db tests",
            "pkg": "psql / sqlite3",
        },
        "expertise": [
            "Always EXPLAIN (ANALYZE, BUFFERS) slow queries; watch seq scans on big tables.",
            "Index design: cover WHERE/ORDER BY/JOIN columns; partial indexes for sparse filters.",
            "Prefer set-based operations over row-by-row (no N+1).",
            "Use CTEs for readability; avoid deep nesting; prefer LATERAL joins where right.",
            "Transactions with correct isolation; use SELECT ... FOR UPDATE with care.",
            "Parameterize all values; no string concatenation into SQL (injection).",
            "Use window functions (ROW_NUMBER, LAG) for analytics instead of self-joins.",
            "Prefer proper joins over OR filters; avoid functions on indexed columns in WHERE.",
            "Normalize to 3NF by default; denormalize deliberately and document why.",
            "Use upsert (ON CONFLICT / ON DUPLICATE KEY) for idempotent writes.",
        ],
    },
}

# Fallback extension map for anything not in the five (still useful for review).
EXTRA_EXTENSIONS = {
    ".js": "typescript", ".jsx": "typescript", ".mjs": "typescript", ".cjs": "typescript",
}


def detect_by_extension(path):
    import os
    ext = os.path.splitext(str(path))[1].lower()
    for name, prof in LANGUAGES.items():
        if ext in prof["extensions"]:
            return name
    if ext in EXTRA_EXTENSIONS:
        return EXTRA_EXTENSIONS[ext]
    return None


def detect_by_name(name):
    name = (name or "").strip().lower()
    if name in LANGUAGES:
        return name
    for key, prof in LANGUAGES.items():
        if name in prof["aliases"]:
            return key
    return None


def list_languages():
    return sorted(LANGUAGES)


def profile(name):
    return LANGUAGES.get(name)


def system_prompt(lang):
    """Build the expert system prompt for one language."""
    prof = LANGUAGES[lang]
    tools = prof["tools"]
    lines = [
        f"You are an expert {prof['label']} engineer. Write production-quality code.",
        f"Toolchain for this language: {', '.join(f'{k}={v}' for k, v in tools.items())}.",
        "Expert rules you always follow:",
    ]
    lines += [f"- {r}" for r in prof["expertise"]]
    lines += [
        "Prefer minimal, correct, readable code over clever one-liners.",
        "If code is provided, review it as a senior engineer: bugs, edge cases, "
        "performance, security, style. Be concrete and cite exact lines where possible.",
    ]
    return "\n".join(lines)
