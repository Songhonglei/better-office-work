"""Resolve audience before browser access. Only store hashes of protected cuts locally."""
import argparse
import os
import re
from pathlib import Path

from production_common import file_hash

# Supplemental signals only. The agent must review the actual work and prior moderation.
SIGNALS = re.compile(
    r"文艺竞赛版|未删减|裸露|露点|裸体|全裸|床戏|性爱|色情|成人向|成人内容|"
    r"血腥暴力|敏感画面|审核风险|禁止播放|审核未通过|仅自己可见|仅我可见"
)


def classify(risk, material):
    if risk not in ("standard", "sensitive", "uncertain"):
        raise ValueError("CONTENT_RISK must be standard, sensitive or uncertain")
    if SIGNALS.search(material):
        return "sensitive"
    return risk


def resolve(source, upload, risk, copy, directory=None):
    if directory is None:
        data = Path(os.environ.get("WB_SKILLS_DATA") or Path.home() / "space/skills-data")
        directory = data / "video-multi-release/private-only"
    paths = {Path(p).resolve() for p in (source, upload)}
    risk = classify(risk, "\n".join([copy, *(p.name for p in paths)]))
    markers = [directory / file_hash(p) for p in paths]
    if any(m.exists() for m in markers):
        risk = "sensitive"
    if risk == "sensitive":
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        for marker in markers:
            marker.touch(mode=0o600, exist_ok=True)
    return risk


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("upload", type=Path)
    args = parser.parse_args()
    print(resolve(args.source, args.upload, os.environ.get("CONTENT_RISK") or "uncertain",
                  os.environ.get("RELEASE_COPY", "")))
