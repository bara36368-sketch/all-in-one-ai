# Local RAG Brain

Offline personal knowledge OS: index `.md`/`.txt` files into chunks,
retrieve them with BM25, and ask questions grounded in the retrieved chunks.
The LLM is optional - with no model the same retrieval results are printed.

## Quick start

```powershell
python rag.py index .\notes
python rag.py search "quantum superposition" --k 5
python rag.py ask "what does the deployment doc say about secrets?" --k 5
python rag.py add .\notes\one-off.md
python rag.py remove .\notes\one-off.md
python rag.py stats
```

## Store location

Priority order: `--store PATH`, then `RAG_STORE`, then
`~\.all-in-one-ai\rag\`.

## What it does

- `index` walks a directory, skips hidden files, `__pycache__` and `.git`,
  tokenizes text to lowercase alphanumeric tokens, and splits it into ~512
  word chunks stored as JSON.
- `search` ranks chunks with BM25 (`k1=1.5`, `b=0.75`); `--algo tfidf` uses
  cosine similarity over tf-idf vectors instead.
- `ask` retrieves the top chunks and asks an LLM (cloud key in `.env`, or
  local androidllm at `127.0.0.1:8080`) to answer **strictly from the
  context**, printing sources. On any failure it falls back to the plain
  search output.
- `add` / `remove` mutate the index for single files.
- `stats` reports files, chunks, and token counts.

## Tests

```
python -m unittest discover -s tests
```
