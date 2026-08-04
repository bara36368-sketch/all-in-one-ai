# Local RAG Brain - design notes

## Goal
A personal knowledge OS that runs on a phone/edge box: chunk local text
files, retrieve with classic sparse ranking, and ground LLM answers. No
embeddings, no vector DB, no heavy deps - the whole retrieval is pure
stdlib math.

## Architecture
```
index.json   {"version": 1, "files": {path: {size, mtime, chunks: [{text, tokens}]}}}
retrieve()   tokenize query -> BM25 (or tf-idf) -> top-k (key, score, snippet)
ask()        retrieve -> LLM prompt "answer strictly from context" -> sources
```
Files are keyed by their absolute resolved path so `add` and `remove` match
the same record regardless of how the store was populated.

## Design decisions
- **Chunk by whitespace (~512 words), tokenize per chunk.** Words keep the
  text readable for grounding; the lowercase token list drives ranking.
- **BM25 with k1=1.5, b=0.75** (standard defaults). IDF is computed lazily
  per query term over the full chunk corpus, so no precomputed term stats are
  needed at index time.
- **tf-idf is a first-class alternative** (`--algo tfidf`, cosine similarity)
  to satisfy the tf-idf + BM25 requirement while keeping BM25 as the default.
  Both share the same `tokenize` + `compute_idf` primitives.
- **`ask` degrades, never fails.** Any LLM/router exception prints the
  retrieval results and returns 1; offline use is the primary scenario.
- **Hidden-file hygiene** mirrors the monorepo's stdlib-only spirit: skip
  dot-prefixed entries, `__pycache__`, `.git`.
- **Store layout matches `memory-layer`**: a single JSON index with
  corrupt-file degradation to empty.

## Failure modes
- Empty index / empty query -> empty result list (no crash, no division by
  zero; avgdl is guarded).
- Corrupt index -> empty store.
- LLM down -> retrieval-only output with sources listed.

## Test coverage
- Tokenizer: case, punctuation, empties.
- Chunking: sizes and boundary at 512 words.
- Indexing: store created, hidden/`__pycache__`/`.git` skipped, empty dir,
  non-directory rejected, single-file add (and bad-extension/missing-file
  rejects), remove present/absent, stats.
- Retrieval: BM25 ranking, k limit, no-match, empty query, empty index,
  tf-idf path, term-frequency ordering.
