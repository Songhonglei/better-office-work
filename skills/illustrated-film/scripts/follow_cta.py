"""Prepare a separate closing narration plan offline using the local preference."""
import argparse
import copy
import json
import re
from pathlib import Path


def read_text(path):
    if not path.exists():
        return ""
    value = json.loads(path.read_text(encoding="utf-8")).get("follow_cta", "")
    if not isinstance(value, str):
        raise ValueError("follow_cta must be a string")
    return value.strip()


def prepare(plan, text):
    result = copy.deepcopy(plan)
    if not text.strip():
        return result
    cues = [s.strip() for s in re.split(r"｜|(?<=[，。！？；])", text) if s.strip()]
    if not cues or any(len(s) > 25 or not re.search(r"\w", s) or "\n" in s for s in cues):
        raise ValueError("请用中文标点或 ｜ 分隔引导词，每条字幕最多 25 字。")
    lines = result["scenes"][-1]["lines"]
    previous = [l for scene in result["scenes"] for l in scene["lines"]]
    ending = re.sub(r"\W", "", "".join(l["text"] for l in lines))
    if ending.endswith(re.sub(r"\W", "", text)):
        return result
    if any(l.get("follow_cta") for l in previous):
        raise ValueError("已有不同的片尾引导，请核对后在修订稿中替换。")
    narrator = next((l for l in reversed(previous) if l["role"] == "N"), None)
    if narrator is None or "N" not in result["voices"]:
        raise ValueError("请先确定旁白 N 的声线。")
    lines[-1]["pause"] = max(1.0, lines[-1].get("pause", 0.26))
    style = {k: narrator[k] for k in ("seed", "tempo") if k in narrator}
    lines.append(dict(role="N", text="｜".join(cues), follow_cta=True, **style))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    text = read_text(Path.home() / ".config/illustrated-film/preferences.json")
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    candidate = prepare(plan, text)
    if candidate == plan:
        print("未配置引导词或已有相同结尾，未写入。")
    else:
        with args.output.open("x", encoding="utf-8") as file:
            json.dump(candidate, file, ensure_ascii=False, indent=2)
            file.write("\n")
        print("已另存片尾候选计划，未调用配音。")
