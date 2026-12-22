# Third-party notices

This folder reuses code and rank-glyph templates from
[Gloaming02/silverpalace-auto](https://github.com/Gloaming02/silverpalace-auto)
under the MIT License (original `LICENSE` is in this folder).

Copied / adapted files:

- `score.py`, `advise.py`, `strategy.py`, `market.py` — scoring and decision logic
- `recog.py`, `templates/*.png` — card recognition templates
- `ocr.ps1` — Windows OCR PowerShell wrapper

Changes: `advisor_engine.py`, `spvision.py`, `overlay.py`, `README.md`,
`run_overlay.bat`, `state*.json` are new. `advise.py` is used from its original
file; the new `advisor_engine.py` normalises in-game Chinese names (e.g.
`血蔷薇之冠` → `血蔷之冠`) and adapts state.json. The upstream code is not
installed as a plugin and is only imported locally by the overlay.

`vendor/` contains `opencv-python-headless` and its bundled `numpy` wheel,
installed locally with pip for this project (licenses in the packages' own
dist-info folders).
