# Subtitle Sync Skill

## When to Use

Read this skill whenever narration/dialogue and captions share a timeline,
including generated historical stories, redubs, and voice revisions. Use
`subtitle_gen` for formatting measured transcript timestamps. This skill owns
audio/video/caption synchronization across production stages and renderers.

For the corrected local Cinematic route, also read `docs/local-workflow.md`.
`scripts/align_narration.py` uses NumPy + FFmpeg to build the measured timeline;
the reusable Token Plan video/speech clients require requests + python-dotenv
from `requirements.txt`. Credentials stay in local config, not in source or captions.

## Dependencies And Setup

Run commands from the OpenMontage root (in the monorepo, first
`cd better-open-montage`). Use a project virtual environment; do not assume
another checkout's `.venv` or this Mac's portable runtime exists.

| Scope | Required dependency | Purpose / boundary |
|-------|---------------------|--------------------|
| Offline synchronization verifier | Python 3.10+, `numpy>=1.24` from `requirements-sync.txt` | PCM sample counts, FFT waveform matching and JSON/SRT checks; CPU only |
| Audio decoding / video probing | `ffmpeg` **and** `ffprobe` on `PATH` | Both binaries are invoked by `scripts/verify_media_sync.py`; FFmpeg needs decoders for the supplied media |
| Core pipeline / `subtitle_gen` | `requirements.txt` | Registry/BaseTool dependencies; subtitle formatting itself is pure Python and does not transcribe speech |
| Remotion render, only when selected | Supported Node.js/npm from `remotion-composer/package.json`, packages from `package-lock.json`, and a usable Chrome/Chromium runtime | Install with `npm ci --prefix remotion-composer`; not required for offline sync checks |
| Word/phrase alignment, choose an available route | Native TTS timestamps, an authorized cloud ASR, or local `faster-whisper` / an available forced aligner | Local ASR needs its model files; cloud routes need network, access and the correct provider credential. The verifier does not run ASR or create timestamps |
| Narration generation, only when needed | Selected TTS tool's declared packages / voice model / credential | Piper, for example, needs `piper-tts` plus voice `.onnx` and matching config. Expressive cloud TTS has provider-specific requirements; no TTS engine is required to verify existing media |
| Final qualitative review | A video/audio player and image viewer accessible to the reviewer | Needed to assess burned captions, semantic picture/voice alignment and delivery emotion |
| Optional upstream patch preparation | Git and Python 3.10+ standard library | `scripts/prepare_upstream_update.py` uses an existing official checkout; no extra Python package, automatic download or push |

Minimal offline-check installation (macOS example):

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-sync.txt
brew install ffmpeg  # only if ffmpeg/ffprobe are absent
.venv/bin/python -c "import sys, numpy; print(sys.version); print(numpy.__version__)"
ffmpeg -version
ffprobe -version
.venv/bin/python scripts/verify_media_sync.py --help
.venv/bin/python -m unittest tests.tools.test_media_sync -v
```

For the full pipeline additionally install `requirements.txt`. Install GPU/ASR/
provider extras only for the chosen tools, reading registry `dependencies`,
`install_instructions` and Layer 3 skills first. **Neither PyTorch/MPS, Node.js,
a cloud key nor network access is required to run the offline verifier on existing
media.** Dependency installation/model download may need network access.

The minimal `tests.tools.test_media_sync` regression uses Python's `unittest` (no pytest dependency) and generate
a real MP4 using FFmpeg's `color` filter, `libx264` encoder and AAC encoder.
Missing FFmpeg causes that integration test to **skip**, not pass. Use a build
with these features for full regression coverage; missing codecs are failures.
Full subtitle burn-in may additionally need `libass`/fonts depending on renderer.

Verified for this change on native macOS: Python 3.12.13, NumPy 2.5.4 / 2.5.5,
FFmpeg/ffprobe 9.0.2; the production render used Node.js 22.23.4. These are tested
versions, not pinned minimum versions or proof that every optional tool is ready.
Keep credentials in local environment/config, never in reports or source commits.

## Tool

| Tool | Capability |
|------|-----------|
| `subtitle_gen` | Generate SRT, VTT, or caption JSON from word-level timestamps |

## Output Formats

| Format | Extension | Use Case |
|--------|-----------|----------|
| SRT | `.srt` | Universal — works with FFmpeg, players, YouTube upload |
| VTT | `.vtt` | Web-native — HTML5 video, browser playback |
| Caption JSON | `.caption.json` | Programmatic — word-level data for custom renderers |

## Cue Length by Format

### Vertical Short-form (TikTok, Reels, Shorts)

- **Max 3-4 words per cue** — screen is narrow, text must be large enough to read
- **Max 20 characters per line** — prevents wrapping on narrow screens
- Subtitles are **mandatory** (most viewers watch muted)

### Horizontal Standard (YouTube, web)

- **Max 6-8 words per cue** — wider screen accommodates more text
- **Max 42 characters per line** — standard broadcast limit

### General Rules

- Average viewer reads ~15 characters/second
- Minimum display time: 0.5 seconds per cue
- Maximum display time: 5 seconds per cue

## Styling for Burn-in (ASS force_style)

When burning subtitles via `video_compose`, these parameters are passed as ASS
`force_style`. Use the correct ASS color format: `&HAABBGGRR` (not hex RGB).

### Vertical Video (1080x1920)

```
font: Arial
font_size: 18
bold: true
primary_color: &H00FFFFFF      # white (ASS format: alpha=00, BGR=FFFFFF)
outline_color: &H00000000      # black
outline_width: 3               # thick outline for readability on varied backgrounds
shadow: 2
margin_v: 50                   # pixels from bottom edge
alignment: 2                   # bottom center
```

### Horizontal Video (1920x1080)

```
font: Arial
font_size: 22
bold: true
primary_color: &H00FFFFFF
outline_color: &H00000000
outline_width: 2
shadow: 1
margin_v: 40
alignment: 2
```

### Common Mistakes

- **Wrong color format:** `&HFFFFFF` breaks positioning. Always use full 8-char `&H00FFFFFF`.
- **Font too large on vertical:** `font_size: 28` fills the center of a 9:16 frame. Use 18 max.
- **Too many words per cue on vertical:** 5+ words creates multi-line blocks that cover the face.
- **MarginV too large:** Values over 200 push text off-screen. Stay under 100 for most cases.

## Timing Best Practices

### Alignment with Speech

- Cue start must match measured word/phrase onset
- Choose and record an explicit end hold (zero by default for strict sync;
  a short reading hold may suit other briefs). Never silently add renderer linger.
- Never let a cue linger into the next speaker's turn

### Word Boundary Grouping

The `subtitle_gen` tool groups words respecting `max_words_per_cue` and
`max_chars_per_line`. Evenly distributing a segment by word/character count is
**approximate draft timing**, not verified alignment. Obtain native TTS word
events, ASR timestamps, or forced alignment to the actual voice recording. If
cue edges split a measured phrase, obtain finer alignment; do not invent word
precision. Check recognized text against the approved script; document deliberate
normalization such as `33` versus `三十三`, and correct omissions/repetitions.

## Synchronization Contract (narrated/captioned work)

### 1. Measure the audio that will actually be used

- Preserve raw voice and native timing events. After synthesis, speed changes,
  trimming, padding, resampling, or export, **decode and count PCM samples**.
  A provider's requested duration, FFmpeg filter argument, `ffprobe` header,
  or streamed WAV frame count alone is insufficient. Streamed WAVs can carry
  placeholder lengths; re-export to a valid WAV before alignment/mixing.
- Choose audio-driven edits, or a fixed-slot edit with sample-exact padding.
  For fixed slots, pad each processed segment to `round(rate * slot_seconds)`
  samples, then read it back and assert the count **before concatenation**.
  An overlong spoken segment requires a deliberate script/voice/edit adjustment;
  never trim words to fit silently. Verify the concatenated count as well.
- Regression example: six requested 5-second clips decoded as roughly 4.3 seconds
  each. Captions still used 5-second scene starts, producing cumulative drift.
  Padding only the final mix to 30 seconds hid the defect; it did not fix it.

### 2. Keep one explicit global timebase

- Store source path, decoded sample count/rate, insertion offset, trims, speed,
  and timestamp provenance. JSON transcript times are **global seconds**;
  Remotion caption times are typically **milliseconds**; cuts may use frames.
  Convert once at the boundary and account for frame quantization.
- Transform every word boundary with the same edit as the voice, e.g.
  `global_time = insertion_offset + (source_time - trimmed_start) / speed`.
  Add intentional silence to audio and timestamps consistently. Derive segment
  starts from verified lengths, not nominal scene numbers or character counts.
- Changing voice, speaking rate, pauses, trims, scene placement, or crossfades
  invalidates downstream alignment. Rebuild captions/edit anchors, mix and render,
  then rerun verification. Preserve the previous version for comparison.

### 3. Match delivery and visual beats

- Record the actual voice provider/model/voice, rate and supported performance
  instructions. Audition pronunciation, pauses and the intended emotional arc
  using a short representative excerpt ahead of expensive shots when possible.
  Natural storytelling requires performance direction;
  EQ, compression or loudness normalization cannot create expressive phrasing.
- Use the approved provider/model and the user's available plan. Do not assume
  a free default voice can satisfy an expressive narration brief, or prescribe
  this project's vendor for all future videos. Reuse existing approvals.
- Anchor meaningful shots/actions to the measured spoken clauses. Record each
  anchor's clause, global time, shot/action and intended transition. Review the
  opening, middle and ending plus **every semantic shot change**. Equal total
  lengths do not establish that the correct image accompanies the sentence.
- Caption text comes from the approved script. Keep raw TTS/ASR responses; record
  confirmed equivalences and reviewed cue-edge changes separately. For local
  narration revisions, use the [measured props workflow](../../docs/local-workflow.md#审定稿字幕与镜头时间轴)
  to build shot and caption frame ranges from the same cue timing.

- In Remotion, inspect caption entrance and exit behavior. For strict timed
  captions, `CaptionOverlay` supports `lingerMs: 0, animateEntrance: false`.
  Other renderers need equivalent controls. Inspect the encoded output, not
  just caption props; a spring can delay legibility even with a correct cue start.

### 4. Verify the encoded deliverable and retain evidence

Run from the repository root using the project's Python environment:

```bash
python scripts/verify_media_sync.py \
  --video projects/<id>/renders/final.mp4 \
  --reference-audio projects/<id>/assets/audio/narration-timeline.wav \
  --subtitles projects/<id>/assets/subtitles.srt \
  --transcript projects/<id>/artifacts/narration-transcript.json \
  --timing-source asr \
  --output projects/<id>/artifacts/media-sync-check.json
```

Input contract:

- Reference audio is **dry narration on the complete global timeline**, including
  insertion silence and the intended total video length. Build it from approved
  measured voice/edit data, never by extracting the final mix (a circular check).
- Transcript JSON: `{"word_timestamps":[{"word":"一句话","start":0.76,"end":2.52}]}`.
  Supply real global-second alignment and declare `asr`, `native-tts`, or
  `forced-alignment`. `approximate` yields `inconclusive`; this flag does not
  authenticate provenance. Retain the actual source response and script check.
- For fixed-slot projects also pass `--segments-json <manifest.json>` with
  `{"segments":[{"id":"s1","path":"../assets/audio/s1.wav","expected_duration_seconds":5}]}`.
  Paths resolve relative to the manifest. This tests every segment's decoded
  length, catching accumulation that a final-duration check misses.
- Engineering defaults: audio lag ≤ one video frame, caption onset/end error
  ≤150 ms, correlation ≥0.75 over five speech windows. These are configurable
  project tolerances, **not a guarantee of ASR accuracy or perceptual quality**.
  Record any override and its reason; do not loosen limits just to pass.
  `--end-hold-ms` declares an intentional caption hold. Weak correlation is
  inconclusive (mix changes may reduce similarity); inspect or realign rather
  than treating it as success. Large shifts outside the search range may also
  be inconclusive. The script never changes inputs or calls paid APIs.

An exit code of zero / `automated_status: pass` means the numerical checks passed.
It is **not final three-way acceptance**. Complete these review steps:

1. Fully decode the MP4 with FFmpeg to detect stream errors.
2. Extract/view actual encoded frames immediately before and after cue starts
   and ends, covering at least opening/middle/ending and all changed transitions.
   Confirm the intended text is visible/readable in active cues and cleared in gaps.
3. Play the final mix/video across those anchors (the complete short for a short
   deliverable): check intelligibility, clipped words, pronunciation, emotional
   delivery, and shot/voice meaning. Visible speakers also require lip-sync review;
   waveform matching alone cannot verify mouth movement.
4. Save `artifacts/sync-review.json` alongside the numerical report: final media
   SHA-256, report path, `status` (`pass`/`fail`/`unverified`), inspected cue/frame
   times and paths, semantic anchors, listening method/results and unresolved
   issues. Only record `pass` when both measurements and actual review pass.
   If playback is unavailable, label listening/emotion unverified; do not invent
   an audition. A materially changed MP4 requires new receipts and review.

SRT presence, subtitle coverage `1.0`, a completed render, or a generic
`final_review.status: pass` **cannot substitute for synchronization evidence**.
Fix failures before claiming a synchronized final. If only draft delivery is
possible, clearly identify the missing checks and unresolved timing risk.

## Quality Checklist

- [ ] Every spoken word appears in a subtitle cue
- [ ] No cue exceeds the character limit for the target format
- [ ] Subtitles are in the bottom 20% of frame — never covering the face
- [ ] Text is readable on mobile at native resolution
- [ ] Decoded segment lengths and global offsets verified after processing
- [ ] Measured transcript/script agree; timing is not evenly estimated
- [ ] Final MP4 numerical sync report passes; thresholds/provenance retained
- [ ] Encoded caption boundary frames and semantic shot anchors reviewed
- [ ] Actual final playback checked, or unavailable listening explicitly marked
- [ ] Cues don't overlap each other
- [ ] Outline/shadow provides sufficient contrast against all backgrounds

## Revision and review tools

For cached continuous TTS + ASR, use `scripts/narration_revision.py prepare` from
`docs/local-workflow.md`. It creates immutable aligned files and an active input
hash manifest. `mix` rebuilds audio with the registered `audio_mixer`; rendering
an opted-in project rejects a stale mix, subtitle source or atelier caption props.
The agent still chooses providers, emotional direction, scene anchors and approval
scope. This tool neither generates cloud media nor grants approval.

Offer the voice early, including the opening, emotional turn and ending. Reuse an
already approved delivery style; when a user revises it, rebuild downstream files
from the new revision. Do not commit expensive, tightly timed visual generation
before voice direction is settled when this would create avoidable retiming.

Native timestamps and independent ASR can disagree: native events may include
leading pauses (up to344ms in the cached literary trial). The revision manifest
compares phrase edges; differences over150ms flag waveform review, not an
automatic correction. Inspect decoded activity and record the chosen source and
reason. Neither native timing nor ASR is universally superior.

`scripts/review_caption_frames.py` extracts actual encoded cue edges and writes
expected text for each frame. A touching next cue replaces its predecessor;
it is not an empty gap. Extracted frames remain `unverified` until viewed.
OCR is optional, may mistake scenery for text, and cannot certify absence by
itself. Python + NumPy + FFmpeg/ffprobe suffice; macOS Vision/Swift are optional
platform-specific aids and are not dependencies of the portable workflow.

Automatic `video_compose` review now returns `unverified` for missing visual or
listening evidence. A rendered file, measured signal and an existing SRT do not
prove narration/music presence, intelligibility or burned-caption visibility.
Preserve `technical_status`, `visual_status` and `listening_status` separately;
`revise` is for an observed defect, not merely unavailable listening.
