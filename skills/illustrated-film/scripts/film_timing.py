"""Read illustrated-film revisions and numbered archives without guessing speech from captions."""

from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
import math
import re


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def plain(text):
    return text.replace("｜", "")


@dataclass(frozen=True)
class Shot:
    scene: int
    page: int | str
    first: int
    stop: int


@dataclass(frozen=True)
class Take:
    scene: int
    role: str
    text: str
    start: float
    end: float
    source: str


def subtitles(path):
    def ms(value):
        h, m, s, f = map(int, re.split("[:,.]", value))
        return ((h * 60 + m) * 60 + s) * 1000 + f

    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        _, interval, *lines = block.splitlines()
        a, b = interval.split(" --> ")
        yield ms(a), ms(b), "".join(lines)


class Timing:
    def __init__(self, root, rate=48000, manifest=None, base=None):
        self.root = root
        self.hashes = {}
        self.expected = {}
        self.pending = []
        require(bool(manifest) == bool(base), "Supply --manifest and --base together")
        self.manifest = read(manifest) if manifest else None
        self.base = base.resolve() if base else None
        if manifest:
            self.hashes["manifest"] = digest(manifest)
        self.shots, self.takes, self.cues = [], [], []
        self.rate = rate
        t = self.get("timeline")
        self.fps = float(Fraction(str(t["fps"])))
        require(self.fps > 0 and rate > 0, "Invalid fps or sample rate")
        self.native = "scenes" in t
        if self.native:
            self.standard(t)
        else:
            self.archive(t)
        last = 0
        for i, s in enumerate(self.shots, 1):
            require(
                type(s.first) is int
                and type(s.stop) is int
                and last == s.first < s.stop,
                f"Shot {i}: invalid cut or discontinuity",
            )
            last = s.stop
        require(last and last == t.get("frames", last), "Total frame count mismatch")
        self.frames = last
        for name, rows in (("take", self.takes), ("caption", self.cues)):
            prev = 0
            for i, row in enumerate(rows, 1):
                a, b = self.bounds[row.scene]
                require(
                    a / self.fps <= row.start < row.end <= b / self.fps
                    and prev <= row.start,
                    f"{name} {i}: overlap, out of order or outside scene",
                )
                prev = row.end
        # A reused take list can have the right text but stale time ranges.
        offset = 0
        for i, x in enumerate(self.takes, 1):
            text = ""
            first = offset
            while offset < len(self.cues) and len(text) < len(plain(x.text)):
                text += self.cues[offset].text
                offset += 1
            slack = (0.5 if self.native else 1) / self.fps + 1e-6
            require(
                text
                and text == plain(x.text)
                and self.cues[first].scene == x.scene
                and self.cues[offset - 1].scene == x.scene
                and self.cues[first].start >= x.start - slack
                and self.cues[offset - 1].end <= x.end + slack,
                f"Take {i}: caption outside recording",
            )
        require(offset == len(self.cues), "Captions without recordings")
        require(all(x.role.strip() for x in self.takes), "Empty speaker")
        for name, expected in self.expected.items():
            if expected and name in self.hashes:
                require(expected == self.hashes[name], f"Stale {name}")

    def get(self, name, default=None):
        path = self.root / (name + ".json")
        if default is not None and not path.exists():
            return default
        self.verify_file(path.name, path)
        return read(path)

    def standard(self, t):
        visual = self.get("visual_review")
        template = self.get("dialogue-template", {})
        quality = self.get("quality_report", {})
        plan = self.get("plan")
        for obj in (visual, template, quality):
            require(obj.get("fps", self.fps) == self.fps, "Wrong revision fps")
            for key, name in (
                ("video", "film.mp4"),
                ("dry", "dry.wav"),
                ("plan", "plan.json"),
                ("timeline", "timeline.json"),
                ("subtitles", "film.srt"),
                ("visual_review", "visual_review.json"),
                ("dialogue_template", "dialogue-template.json"),
            ):
                value = obj.get(key + "_sha256")
                if value:
                    require(
                        self.expected.setdefault(name, value) == value,
                        f"Conflicting {name} evidence",
                    )
        self.bounds = {
            i: (s["start"], s["start"] + s["frames"])
            for i, s in enumerate(t["scenes"], 1)
        }
        require(len(plan["scenes"]) == len(self.bounds), "Scene count mismatch")
        planned = [
            (i, j, shot["page"])
            for i, scene in enumerate(plan["scenes"], 1)
            for j, shot in enumerate(scene["shots"], 1)
        ]
        observed = [(x["scene"], x["shot"], x["page"]) for x in visual["shots"]]
        if planned != observed:
            # Some pre-template renders carry an independent, hash-bound final cut list.
            require(
                not template
                and all("lines" in s for s in t["scenes"])
                and visual.get("plan_sha256") == self.hashes["plan.json"]
                and visual.get("video_sha256"),
                "Source pages or shot order changed",
            )
            self.pending.append(
                "Legacy recut: review final shots against original plan"
            )
        for x in visual["shots"]:
            s = Shot(x["scene"], x["page"], x["start_frame"], x["end_exclusive"])
            a, b = self.bounds[s.scene]
            require(a <= s.first < s.stop <= b, "Cut outside scene")
            self.shots.append(s)
        require(
            {s.scene for s in self.shots} == self.bounds.keys(),
            "Missing scene coverage",
        )
        words = self.get("transcript")["word_timestamps"]
        recorded = visual.get("dialogue_takes", template.get("cues", []))
        keys = ("role", "text", "start", "end")
        if template:
            require(
                [[x[k] for k in keys] for x in recorded]
                == [[x[k] for k in keys] for x in template["cues"]],
                "Stale dialogue template",
            )
        for i, scene in enumerate(t["scenes"], 1):
            script = plan["scenes"][i - 1]["lines"]
            require(
                "".join(plain(x["text"]) for x in script)
                == "".join(x["text"] for x in scene["cues"]),
                f"Scene {i}: caption text changed",
            )
            for line in script:
                idx = len(self.takes)
                require(idx < len(recorded), f"Missing take {idx + 1}")
                row = recorded[idx]
                require(
                    (line["role"], line["text"]) == (row["role"], row["text"]),
                    f"Take {idx + 1}: role or line changed",
                )
                self.takes.append(
                    Take(
                        i,
                        row["role"],
                        row["text"],
                        row["start"] / self.fps,
                        row["end"] / self.fps,
                        "frames",
                    )
                )
            for x in scene["cues"]:
                n = len(self.cues)
                require(n < len(words), f"Missing transcript cue {n + 1}")
                w = words[n]
                # Current renderer uses ceil of scene-relative seconds. Older exports round globally.
                if "first" in x:
                    ok = all(
                        abs((w[k] * self.fps - scene["start"]) - x[j] + 0.5) <= 0.500001
                        for k, j in (("start", "first"), ("end", "last"))
                    )
                else:
                    ok = all(
                        abs(w[k] * self.fps - x[k]) <= 0.500001
                        for k in ("start", "end")
                    )
                require(
                    ok and w["word"] == x["text"], f"Cue {n + 1}: transcript mismatch"
                )
                self.cues.append(
                    Take(i, "", x["text"], w["start"], w["end"], "seconds")
                )
        require(
            len(self.cues) == len(words) and len(self.takes) == len(recorded),
            "Unexpected transcript cues or recordings",
        )

    def archive(self, t):
        self.shots = [
            Shot(i, x["page"], x["start_frame"], x["start_frame"] + x["frames"])
            for i, x in enumerate(t["shots"], 1)
        ]
        self.bounds = {s.scene: (s.first, s.stop) for s in self.shots}
        self.cues = [
            Take(
                x["page"],
                "",
                x["text"],
                x["start"] / self.fps,
                x["end"] / self.fps,
                "frames",
            )
            for x in self.get("cues")
        ]
        used = 0
        for i, row in enumerate(self.get("ranges"), 1):
            ids = row["ids"]
            require(
                ids and ids == list(range(used + 1, used + 1 + len(ids))),
                f"Take {i}: wrong cue ids",
            )
            matched = self.cues[used : used + len(ids)]
            used += len(ids)
            require(
                len(matched) == len(ids)
                and all(x.scene == row["page"] for x in matched)
                and "".join(x.text for x in matched) == plain(row["text"]),
                f"Take {i}: caption mismatch",
            )
            self.takes.append(
                Take(
                    row["page"],
                    row["role"],
                    row["text"],
                    row["start"] / self.rate,
                    row["end"] / self.rate,
                    "samples",
                )
            )
        tail = self.cues[used:]
        if tail:
            cards = self.get("cards", [])
            require(
                len(tail) == len(cards), "Unmapped captions without matching end cards"
            )
            for i, (x, card) in enumerate(
                zip(tail, cards), len(self.shots) - len(cards) + 1
            ):
                require(
                    x.scene == i
                    and x.text == "".join(card)
                    and not any(v.scene == i for v in self.takes),
                    "Unmapped dialogue or wrong card",
                )
                self.takes.append(Take(i, "N", x.text, x.start, x.end, "card-only"))
                self.pending.append(f"Card {i}: speech timing unknown")
        if (self.root / "voices.json").exists():
            voices = self.get("voices")
            require(
                [(v["page"], v["role"], v["settings"]["text"]) for v in voices]
                == [(x.scene, x.role, plain(x.text)) for x in self.takes],
                "Voice request order, speaker or text mismatch",
            )

    def verify_file(self, name, path):
        self.hashes[name] = digest(path)
        require(
            not self.expected.get(name) or self.expected[name] == self.hashes[name],
            f"Stale {name}",
        )
        if self.manifest is not None:
            relative = path.resolve().relative_to(self.base).as_posix()
            require(
                self.manifest.get(relative) == self.hashes[name],
                f"Missing or stale manifest entry: {relative}",
            )
        if name == "film.srt":
            expected = [
                (round(x.start * 1000), round(x.end * 1000), x.text) for x in self.cues
            ]
            require(list(subtitles(path)) == expected, "SRT text or timing mismatch")

    def windows(self, guard):
        # Keep the entire take protected, including silences within it. A cut closes a window.
        require(math.isfinite(guard) and guard >= 0, "Invalid guard")
        margin = guard + (0.5 / self.fps if self.native else 0)
        for i, s in enumerate(self.shots, 1):
            a, b = s.first / self.fps, s.stop / self.fps
            for j, take in enumerate(self.takes):
                if take.source == "card-only" or not a < take.end <= b:
                    continue
                nxt = self.takes[j + 1].start if j + 1 < len(self.takes) else math.inf
                low = math.ceil((take.end + margin) * self.rate - 1e-6)
                high = math.floor(min(b - guard, nxt - margin) * self.rate + 1e-6)
                if low < high:
                    yield i, j + 1, low, high
