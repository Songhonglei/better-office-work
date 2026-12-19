# Compose Director - Cinematic Pipeline

## When To Use

Render the cinematic piece with careful attention to grade, audio dynamics, and frame treatment. This is not a generic export step.

## Runtime Routing (MANDATORY first step)

Read `edit_decisions.render_runtime`. Cinematic work routes to:

- **`render_runtime="remotion"`** — default for video-led trailers using `CinematicRenderer`. Keeps video clips and transitions in one React-based pass. `edit_decisions.overlays` are not supported by `CinematicRenderer`; `video_compose` returns a clear error when the list is non-empty.
- **`render_runtime="hyperframes"`** — for kinetic title cards, HTML/GSAP-driven trailers, launch-reel-style compositions, or explicit Three.js world fly-throughs. See `skills/core/hyperframes.md`. `hyperframes check` must pass before render.
- **`render_runtime="ffmpeg"`** — source-footage concat and the exact frame path for an approved documentary montage.

For a Blender world film, FFmpeg is the approved packager for the numbered
Blender image sequence and audio. It must not synthesize camera motion or replace
missing Blender frames with pan/zoom effects.

### Fast Full-Song Beat Montage (BMTS-Lite)

When the approved brief calls for a quick montage from one supplied music track
and already-selected video clips—with no reference matching, narration, titles,
or semantic clip selection—use `bgm_montage_lite` as the complete render path.
Pass the source audio, all intended source clips, the project directory, and the
requested aspect ratio (`auto` by default). The tool returns the MP4, timeline,
audiomap, and an OpenMontage render report after stream, dimension, duration,
and full-decode checks.

This is distinct from the professional reference-guided BGM Montage integration:
Lite does not need a reference video or API key and intentionally retains BMTS-Lite
source reuse and automatic framing. Do not add semantic selection, strict reuse
limits, Agent visual-review dependencies, or a second rendering engine to this
route. Use the existing composition runtimes for authored scenes and mixed-media
work; the professional BGM Montage route remains the choice for reference-style
matching and its stricter quality gates.

`delivery_promise.motion_required=true` means the locked runtime is a commitment. Silent swap to another runtime (including FFmpeg Ken Burns) is a CRITICAL governance violation. If the locked runtime fails, escalate per AGENT_GUIDE.md > "Escalate Blockers Explicitly."

**Pass `proposal_packet` to `video_compose.execute()`** so the tool's `runtime_swap_detected` check compares directly against `proposal_packet.production_plan.render_runtime`. Without it the swap check is skipped in-tool and only the reviewer skill catches the drift.

## Prerequisites

| Layer | Resource | Purpose |
|-------|----------|---------|
| Schema | `schemas/artifacts/render_report.schema.json` | Artifact validation |
| Prior artifacts | `state.artifacts["edit"]["edit_decisions"]`, `state.artifacts["assets"]["asset_manifest"]` | Edit plan and media assets |
| Tools | `video_compose`, `audio_mixer`, `video_stitch`, `video_trimmer`, `color_grade`, `audio_enhance` | Render and finishing |
| Playbook | Active style playbook | Finish consistency |

## Process

### 0. Check Hard Requirements Before Rendering

When the proposal uses the exact FFmpeg documentary workflow, pass
`options.exact_timeline` and `options.documentary_manifest`. Keep its timeline
receipt with the master, run the independent media sync check, and collect
listening and visual reviews for the same master hash. See section 8 of
`docs/local-workflow.md`.

If the approved brief or scene plan makes motion a hard requirement, verify that the render path still preserves that promise.

- If Remotion is required and unavailable or failing, stop and bubble the issue to the user immediately.
- Do not switch to an FFmpeg-only still-image fallback for a motion-led trailer, teaser, or agent video.
- Do not convert the piece into an animatic unless the user explicitly approves that downgrade.
- If the render engine changes materially, tell the user before rendering and explain why.

**Mandatory Remotion preflight (run before every render when the scene plan includes any Remotion scene type — title cards, stat cards, anime/hero_title, end-tag, overlays):**

```bash
python -c "
from tools.tool_registry import registry
registry.discover()
info = registry.get('video_compose').get_info()
print('Render engines:', info.get('render_engines'))
print('Remotion note:', info.get('remotion_note'))
"
```

If Remotion is not in the available render engines, stop and report to the user per the Decision Communication Contract. Do not substitute a reduced-fidelity render path without approval.

### 1. Use Frame Treatment Deliberately

Only use letterbox, 24fps intent, or heavy grading if they help the piece. Do not apply them because the pipeline name says cinematic.

### 2. Preserve Audio Dynamics

The mix should allow:

- quiet moments,
- impact moments,
- clear dialogue or narration,
- controlled music swells.

### 3. Verify The Final Mood

Check:

- opening frame,
- reveal beat,
- final landing,
- subtitle readability where relevant.

### 4. Use Render Metadata

Recommended metadata keys:

- `frame_treatment`
- `grade_profile`
- `mix_notes`
- `variant_outputs`

### 5. Verify Narration, Picture And Captions Together

For illustrated-film exports, review [illustrated motion](../../core/illustrated-motion.md) and `motion.json` alongside sync. Rendering automatically converts eligible same-page dissolves to single-source camera moves. Verify the original targets and holds survive. Review `motion-frames/` strips for arrival and hold framing, inspect any `subject_crop` or `scene_reframe` findings and watch representative passages with dialogue. Report unresolved findings separately.

For narrated/captioned work, follow `skills/core/subtitle-sync.md` and run
`scripts/verify_media_sync.py` against the **final encoded MP4**, its independently
prepared full-timeline dry narration, the actual SRT and measured transcript.
For declared production narration, pass the documented mixed audio and measured
subtitle source to `video_compose`. Confirm the voice matches the approved sample
and performance brief. Record intelligibility, names and numbers, breaths and
emotional transitions separately from the automated sync result.
For fixed-slot narration include the per-segment manifest. Retain the numerical
report plus `artifacts/sync-review.json` with encoded cue boundary frame checks,
semantic shot anchors and actual playback findings. Configure/inspect caption
entrance/linger so text is readable on time and clears in intended gaps.

Do not treat equal final durations, an existing SRT, coverage `1.0` or a generic
render-review pass as sync acceptance. Weak/missing alignment evidence is
unverified; measured drift is a failure. Correct and rerender before claiming a
synchronized final. This scoped gate does not apply to the narration-free,
caption-free BMTS-Lite route above.

## Common Pitfalls

- Flattening the audio so the piece loses dynamics.
- Applying letterbox to footage that needs every pixel.
- Letting grading or sharpening damage faces or text.
- Silently swapping a blocked Remotion render for a lower-fidelity still-image export.
