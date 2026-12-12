## 1. Release

V4 Intelligence adds optional OpenCLIP search, similar photos, SIFT and RANSAC verification, visual clock evidence, resumable indexing and doctor. Reviewed V3 and its vendored MapLibre files are the base.

## 2. File tree

- Root contains `pyproject.toml`, `setup.py`, `publish.example.toml`, README, HANDOFF, LICENSE, .gitignore and `.github/workflows/test.yml`.
- `src/photo_atlas/` retains the V3 modules and adds `model.py`, `intelligence.py`, `geometry.py` and `visual.py`.
- `static/` contains the local viewer, new `ai.js`, shared `map.js` and `vendor/`. The public gallery stays in `public/`.
- `tests/` covers atlas, recovery, publisher, viewer and intelligence.

## 3. Install, test and demo

In a fresh, activated Python 3.12 environment at repo root

```sh
python -m pip install -e ".[test]"
python -m pip install "numpy>=1.26,<3" "opencv-python-headless>=4.10,<5"
python -m playwright install chromium
python -m pytest -q
photo-atlas doctor
photo-atlas demo
```

Expect 44 passes with ExifTool, otherwise 43 and one skip. Tests use synthetic images, a stub encoder and real SIFT. No model download. Base demo starts with 10 of 23 mapped, AI controls hidden. Approve +03:00:06 for 20 mapped and three Unknown. Stop with Ctrl+C.

Follow README’s optional AI block for the correct Torch wheels, then run `photo-atlas demo --ai`. In the separate sign demo, try “trail sign”, Similar photos and Show → Visual matches. Compare points, ignore and restore a pair. Check Camera clocks before approving. Four supporting pairs on my CPU run. Repeating the demo should reuse 23 embeddings.

## 4. Dependencies

Python 3.11+, setuptools 77+, Pillow 12.2–13.x, pillow-heif 1.3–1.x, ExifRead 3.5–3.x, optional ExifTool (tested 13.68). MapLibre GL JS 6.17.0, OpenFreeMap, Public Sans. AI uses Torch 2.10 and torchvision 0.25 in SETUP, open-clip-torch 3.3.0, NumPy 1.26–2.x, OpenCV headless 4.10–4.x, safetensors 0.5–0.x and certifi 2024.7+. Tests use pytest 8.4–9.x and Playwright 1.52–1.x.

## 5. Decisions

- One SHA-256-checked LAION ViT-L/14 checkpoint handles image and text retrieval locally.
- Cache normalized vectors, compressed descriptors and pair outcomes in SQLite. Reimports invalidate changed previews and dependent pairs.
- Score in blocks of 64 against verified anchors. Check eight global and five same-trip candidates, deduplicated.
- Require mutual RootSIFT matches, RANSAC, broad coverage and a landmark margin. Ignore generic evidence for location and clock decisions.
- Three independent visual pairs spanning ten minutes can suggest a quarter-hour offset. Only burst timing refines seconds and drift.
- Keep AI-only pins private until confirmed. Strong matches can withhold additional photos near exclusion zones.

## 6. Limits and checks

42 pytest cases passed locally. macOS denied both standalone Chromium launches. I exercised the local and public UIs in the in-app browser, including mobile, filters, reload, comparison, pause and resume. Real CPU inference and retrieval across 10,001 synthetic 768-dimensional vectors passed separately. CUDA, MPS, Windows and CI remain unverified. Scores are heuristic. Similar landmarks and distant viewpoints can fool matching. Review pins and photos. Search ranks all indexed photos within filters, 100 at a time.

## 7. Regenerate the public site

Mark photos public and configure `~/.photo-atlas/publish.toml`. From the repo run

```sh
photo-atlas export exports/photo-atlas
python -m http.server 8000 --directory exports --bind 127.0.0.1
```

Check http://127.0.0.1:8000/photo-atlas/ and replace the site’s entire `photo-atlas/` folder. For the AI demo use `photo-atlas --library ~/.photo-atlas/demo-ai/library export exports/demo-atlas`. Never publish the library or private config.

Also: I put some of my travel photos on a map so I can look back through a trip by place.

## 8. Suggested commit

`Add optional local photo search, verified visual matches and clock evidence`
