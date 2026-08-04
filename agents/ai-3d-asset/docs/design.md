# AI 3D Asset - design notes

## Goal
A zero-setup path from a text idea (or photo set) to a renderable 3D asset for
e-commerce/game catalogs. The agent does the creative prompting and generates
the concrete Blender pipeline, so a non-Blender user never writes a script.
No GPU or Blender install is required to plan — only to run the scripts.

## Architecture
```
check(text)     which() for blender + image-gen CLIs; try/except import of
                trimesh / pymeshlab / xatlas
prompt(text)    LLM expands idea -> detailed brief .md; template fallback
plan(text)      toolchain (capture/cleanup/texture/export) + writes retopo.py
                and export.py into the out-dir
scaffold(dir)   write retopo.py, export.py, bake.py, README.md unconditionally
```

## Design decisions
- **Detection never raises on missing tools.** `detect` is injectable
  (`which_fn`, `import_fn`) and falls back to real `shutil.which`/`__import__`
  wrapped in `try/except` — `check` works on a bare machine.
- **`scaffold` is tool-independent.** It writes the whole folder (scripts +
  README) whether or not Blender/trimesh/xatlas exist, so a new machine can
  commit the pipeline first and install tools later.
- **Generated scripts follow the `blender --python <x> -- <args>` contract**:
  `sys.argv` after `--` carries the input mesh and output path. `retopo.py`
  applies a DECIMATE modifier and re-exports GLB/FBX; `export.py` converts
  between them; `bake.py` unwraps UVs and bakes PBR maps.
- **LLM calls are guarded.** `prompt` catches router/translation failures and
  writes the deterministic template brief, so a down model never blocks
  progress.
- **Slug is the filename contract.** `slugify` normalizes the idea to an
  ASCII kebab-case token used for the out-dir and the `.prompt.md` file.
- Reuses `shared/` router: 5 cloud defaults + androidllm fallback.

## Failure modes
- LLM down: `prompt` emits the template brief with a stderr note.
- Blender absent: planning/scaffolding still works; only running the scripts
  needs it (documented in README).
- Blank / non-ASCII idea: slug falls back to `asset`.

## Test coverage
- detect: injected `which_fn` + `import_fn`; missing blender not fatal;
  image-gen CLI pick; `check` runs on this machine.
- slugify: kebab-case, empty, unicode dropped.
- prompt: template fallback on build_router failure writes a valid .md.
- plan: writes retopo.py (decimate/glb) + export.py (export/glb); default
  out-dir derived from the slug.
- scaffold: creates all four files; independent of installed tools; README
  documents the pipeline.
