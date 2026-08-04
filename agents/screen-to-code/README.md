# Screen-to-Code

Turns a screenshot / UI mock into working code plus a technical spec. The
image is base64-encoded into a data URI and sent as a multimodal message
through the same router as the other agents; the model is asked for a fenced
code block plus spec bullets. Both are written next to the image.

## Quick start

```
python screentocode.py convert mock.png --lang html
python screentocode.py convert mock.png --lang react --out-dir ./out
python screentocode.py convert mock.png --lang flutter
python screentocode.py check mock.png              # image + provider health
python screentocode.py data-uri mock.png           # print data-URI length
```

`--lang` choices: `python`, `html`, `react`, `flutter`.

Outputs in `<out-dir>/` (default: next to the image):
- `<stem>.<ext>` - generated code (`py`/`html`/`jsx`/`dart`)
- `<stem>.spec.md` - spec bullets (layout, components, styling, state, assumptions)
- `<stem>.raw.md` - if the model returns no fenced code block, the raw response is saved here with a warning instead of failing.

## Image support

Image support depends on the provider. OpenAI-compatible multimodal cloud
models accept the `image_url` message shape used here. The local androidllm
fallback may not accept images - `check` will report it DOWN/unhealthy, and
`convert` will fail with a clear message telling you to add a cloud key or
start a multimodal-capable server.

## Model

Cloud key in `.env` or local androidllm at `127.0.0.1:8080` - same router as
the other agents (`shared/`).

## Tests

```
python -m unittest discover -s tests -v
```
