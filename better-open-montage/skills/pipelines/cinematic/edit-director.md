# Edit Director - Cinematic Pipeline

## When To Use

This stage turns the beat map into a paced cinematic timeline. Rhythm and restraint matter more than effect count.

## Prerequisites

| Layer | Resource | Purpose |
|-------|----------|---------|
| Schema | `schemas/artifacts/edit_decisions.schema.json` | Artifact validation |
| Prior artifacts | `state.artifacts["assets"]["asset_manifest"]`, `state.artifacts["scene_plan"]["scene_plan"]`, `state.artifacts["script"]["script"]` | Assets, hero frames, beat map |
| Playbook | Active style playbook | Typography and transition consistency |

## Process

### 1. Cut By Emotion First

Cuts should follow:

- emotional emphasis,
- reveal timing,
- musical turns,
- visual contrast.

Do not optimize only for information density.

### 2. Protect Strong Moments

If a look, line, or gesture is doing the work, let it live. Do not over-cover it with extra inserts.

For illustrated books, follow [illustrated motion](../../core/illustrated-motion.md). Keep each wide shot, close-up, reaction and return cue. Move a single viewport between crops of the same drawing. Mark vulnerable faces and props with source-relative `keep_in_frame` bounds including breathing room. Check placement at arrival and hold end. Mark intentional same-page scene cuts explicitly. Protect deliberate transitions before rendering.

### 3. Use Sound To Push The Edit

Ambience, impacts, dropouts, and music changes should help create momentum between scenes.

For narrated/captioned work, follow `skills/core/subtitle-sync.md`. Derive cuts,
voice placement and subtitle offsets from decoded audio and measured speech,
not nominal equal scene slots. Record clause-to-shot semantic anchors. A voice,
rate, trim or placement revision invalidates captions, mix and prior sync review;
rebuild them together before the next render.

For an approved FFmpeg documentary workflow, compile the selected shots and
measured captions with `scripts/documentary.py compile`. Run `preflight` on that
frame plan and inspect the contact sheet for faces and archival context. Review
the two timecodes for each `picture_repeats` finding and replace unintended reuse.
Record every editorial title in `title_cues` and resolve holds under three seconds
before the first fade frame. See `docs/local-workflow.md` for the frame fields.
Resolve missing or cropped required shots before compose.

### 4. Use Metadata For Timing Logic

Recommended metadata keys:

- `beat_timing`
- `audio_turns`
- `title_card_windows`
- `reframe_notes`

### 5. Quality Gate

- the emotional arc is intact,
- reveals land clearly,
- title cards are sparse and timed with intent,
- strong moments are not buried under coverage.

## Common Pitfalls

- Overcutting emotional material.
- Using speed ramps or flashy transitions by default.
- Letting title cards replace editorial clarity.
