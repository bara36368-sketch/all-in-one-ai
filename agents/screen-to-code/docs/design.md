# Screen-to-Code - design notes

## Goal
A one-shot path from "screenshot of a mock" to "code + spec". The heavy lift
is done by a multimodal model; the agent owns the plumbing: reading the
image, building the OpenAI multimodal message shape, parsing fenced output,
and writing code and spec deterministically.

## Architecture
```
convert <image> --lang L
   |
   +-> data_uri(image)                mime-by-extension + base64 data URI
   +-> build_spec_prompt(L)           asks for fenced code + spec bullets
   +-> build_image_message(...)       [{text}, {image_url data uri}]  role=user
   +-> router.route(messages)         same shared/ routing as other agents
   +-> extract_code_and_spec(text)    first fenced block = code; rest = spec
   +-> write <stem>.<ext> + <stem>.spec.md   (or .raw.md on no fence)
```

## Design decisions
- **Data URI, not multipart.** OpenAI-compatible endpoints accept
  `data:image/png;base64,...` inside `image_url.url` - no upload step, no
  provider-specific multipart encoding, works with plain `urllib`.
- **MIME map by extension** (png/jpg/gif/webp/bmp) so the data URI prefix is
  correct; unknown extensions fall back to `image/png`.
- **First fenced block is the code, everything else is the spec.** The prompt
  asks for exactly one code block followed by bullets; parsing strips code
  blocks and keeps the remainder as the spec. No fences -> raw response is
  saved with a warning (never silently lost), mirroring the port agent's
  `port_output.md` fallback.
- **`--lang` is required** so the output extension and display name are never
  ambiguous. `--max-tokens` lives on the `convert` subparser, not the root,
  matching pyrust-port.
- **Image support is a provider concern.** The router does not guarantee
  every endpoint can see images, so `check` reports per-provider health and
  `convert` surfaces failures with an actionable message instead of dying
  mysteriously.

## Failure modes
- Missing image file: exit 1 with a clear message (also in `data-uri`/`check`).
- All providers down: `convert` exits 1 with the "start androidllm / add a
  cloud key" notice; `check` prints per-provider DOWN lines.
- Model returns no fenced block: raw text saved, warning to stderr, exit 0.

## Test coverage
- Data URI: correct base64 payload + prefix for a tiny PNG byte blob; raises
  FileNotFoundError for a missing file.
- Message builder: exact OpenAI multimodal shape (types and image_url.url).
- Spec prompt: mentions the target language and fenced block.
- Extension map: py/html/jsx/dart.
- Parser: fenced code + spec extraction; no-fence fallback returns `None`.
