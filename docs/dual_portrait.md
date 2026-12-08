# Dual portrait: two portraits of one person drawn side by side

An addition to the pencil drawing (`app/documentary/drawing/`, `app/documentary/render/drawing_layer.py`). The single portrait is untouched and is the fallback. Switch and values: `config/parameters/drawing.json`, key `drawing.dual` (`enabled` false gives exactly the old behaviour).

## What existed (inventory, read from the code)
| Part | File | What it does |
|---|---|---|
| Portrait drawing | `drawing/portrait.py` (`PortraitDrawing`), `drawing/portrait_colour.py` (`ColourPortraitDrawing`) | Makes once per photo a 4:5 progress video of the paper (704x880, `base_seconds` of drawing time, 10 fps) and `pen.npy` (the pencil's position per frame). Nothing is drawn at film time. |
| Choosing photos | `drawing/portraits.py` (`portrait_pool`), owner's `draw_priority` on `VisualAsset` | The owner's chosen photos in priority order, each with the moment the film may show its person (no spoiler) and a refusal (injury, not a photo). |
| Planning | `drawing/plan.py` (`plan_drawing`, `_simulate`) | Number of portraits and speed so that every gap of 8 s or more has a portrait; one portrait at a time, each started once. Result: `segments` (start, end, mode window/full, portrait, from, speed). |
| Stage and script | `mvp/pipeline.py` (`stage_portraits`), `drawing/script.py` (`build`), `drawing/service.py` (`check`, making) | Record of the plan, waits for made portraits, builds the script's `drawing` block. |
| Layer | `render/drawing_layer.py` (`DrawingLayer`) | Per frame: the progress frame the plan asks for, in a corner window (60 %) or the whole screen over a gap (100 %, the 4:5 portrait in the middle, sides a blurred copy), plus the tiny pencil. Then the engine puts the corner logo and the drifting copyright watermark on top. |
| Rights | `visuals/rights.py` (`usable`, `credit_on_screen`) | Render profile and the owner's approval of news photos. The single path never asked it (the owner chose the photo). |

## What changed (all additive)
* `drawing/pairing.py` (new): `look_of` (small grey look at the drawing window), `difference` (0 same picture, 1 nothing in common), `detail_of` (share of edge pixels the artist has to work), `paces`, `choose`.
* `Portrait` (plan.py) got optional `person`, `pairable`, `look`, `detail` (all default empty: a plain `Portrait(code, priority, earned)` behaves as before).
* `_simulate` runs a *unit*: one portrait (as before) or a pair. A pair starts together, each member with its own speed; the unit ends when both are done. A member that finishes records its own `finished` and stays at its last frame.
* `portraits.py`: `pair_facts` (person, rights gate, look, detail) and `record_of`/`from_record` (the planner's record keeps them so `service.check` plans the same way).
* `DrawingLayer.apply`: a segment with `second` draws two portraits (two corner windows, or one half of the screen each over a gap). Single segments take the same code path as before (golden-hash tests).
* `script.py`: a photo drawn twice is made once; the "illustration" label moves beside two windows.

## Rules
* **Pair**: two photos of the same single person (`people_shown`), both `pairable`: `rights.usable` (render profile; a news photo only with the owner's approval) and no credit that must be on screen (`credit_on_screen`: creative commons etc.; the drawing carries no credit, so such a photo is drawn alone as before). Two photos with `difference` below `min_difference` are the same picture and never a pair.
* **Selection order** (owner's priority kept): the first photo not drawn yet is the anchor; its partner is (1) a photo not drawn before, else (2) one drawn before; when every photo has been drawn (3) the best two are drawn again. A photo drawn before is never excluded. With one usable photo, or no valid partner, the single portrait is drawn. No photo is ever invented or shown twice side by side.
* **Independent drawing**: each portrait is its own progress video with its own strokes. Pace comes from the photo's own detail: the more detailed portrait takes the unit's whole time, the other finishes earlier by its own ratio, at most `pace_spread` (25 %) earlier. Nothing is slowed down to match; equal detail finishes together.
* **Layout over a gap**: each paper as high as the screen and inside its half (4:5, never stretched or cropped), one soft paper-tone background across the whole width (a lightened, blurred copy of both papers, no seam, no border). In the corner window: two windows of the usual size side by side.
* **Branding and attribution**: the corner logo and the drifting copyright watermark are separate layers applied after the drawing and are untouched. The old blurred side areas are gone because the portraits fill them; no watermark was removed from the drawing layer (it had none).

## Test and evidence
`scripts/dual_portrait_demo.py` renders a short film from real case photos through the real planner, layer, logo and watermark (see its docstring). Tests: `tests/test_dual_portrait.py`.
