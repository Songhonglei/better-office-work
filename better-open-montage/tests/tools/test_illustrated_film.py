"""Offline tests for the illustrated cinematic extension."""

from unittest.mock import patch

import pytest

from lib import illustrated_audio as audio
from scripts import illustrated_film as film


def test_import_both_script_styles_and_coda(tmp_path):
    text = "她隔帘望见那张年轻的脸，一口认定不是故人，含泪退下。"
    book = dict(title="故事", pages=[dict(no=i, title="题") for i in range(2)])
    script = tmp_path / "draft.txt"
    script.write_text(f"00A N 开场\n00B N 问。\n01 N {text}\n01 L 答。\n02 N 尾声。")
    opening, body, coda = film.initial(book, script)["scenes"]
    assert len(opening["lines"]) == 2
    assert body["lines"][1]["role"] == "L"
    spoken = body["lines"][0]["text"]
    assert "｜" in spoken and spoken.replace("｜", "") == text
    assert coda["shots"] == [{"page": 1}]
    script.write_text("01 N 漏页。")
    with pytest.raises(ValueError):
        film.initial(book, script)


def test_male_voice_defaults_and_project_overrides():
    book = dict(title="故事", pages=[dict(no=0, title="题")])
    voices = film.initial(book)["voices"]

    def payload(role):
        return audio.request(voices, dict(role=role, text="明年，早些来。"))["input"]

    for role in ("N", "Z"):
        req = payload(role)
        assert (req["voice"], req["pitch"], req["rate"]) == ("longanlufeng", 0.92, 0.91)
    assert payload("N")["instruction"] != payload("Z")["instruction"]
    assert payload("L")["voice"] == "longanlingxin"
    voices["Z"].update(voice="custom", pitch=1.03)
    assert payload("Z")["voice"] == "custom" and payload("Z")["pitch"] == 1.03
    assert payload("N")["voice"] == "longanlufeng"
    assert film.initial(book)["voices"]["Z"]["voice"] == "longanlufeng"


def test_multi_voice_is_opt_in_and_keeps_defaults(tmp_path):
    book = dict(title="故事", pages=[dict(no=0, title="题")])
    script = tmp_path / "draft.txt"
    script.write_text("00 N 天亮了。\n00A Z 走吧。\n00B L 等等。")
    multi = film.initial(book, script, multi_voice=True)
    assert multi["multi_voice"] is True
    assert film.check_cast(multi) == {"N": 1, "Z": 1, "L": 1}
    assert len({v["voice"] for v in multi["voices"].values()}) == 3
    plain = film.initial(book, script)
    assert "multi_voice" not in plain and not film.check_cast(plain)
    assert plain["voices"]["N"]["voice"] == plain["voices"]["Z"]["voice"]
    assert plain["voices"]["N"] == multi["voices"]["N"]
    assert plain["voices"]["L"] == multi["voices"]["L"]


def test_named_speakers_keep_their_cast_across_scenes(tmp_path):
    book = dict(title="故事", pages=[dict(no=i, title="题") for i in range(3)])
    script = tmp_path / "draft.txt"
    script.write_text("00 N 灯下。\n01 陈氏 慢着。\n02 陈氏 回来。")
    with pytest.raises(ValueError, match="N/L/Z"):
        film.initial(book, script)
    plan = film.initial(book, script, multi_voice=True)
    with pytest.raises(ValueError, match="陈氏"):
        film.check_cast(plan)
    voices = plan["voices"]
    voices["陈氏"].update(voice="wife", instruction="低声劝说。")
    voices["unused"] = voices["N"].copy()
    assert film.check_cast(plan) == {"N": 1, "陈氏": 2}
    for scene in plan["scenes"][1:]:
        assert audio.request(voices, scene["lines"][0])["input"]["voice"] == "wife"


@pytest.mark.parametrize("prefix", ["", audio.MODEL + "-"])
def test_multi_voice_blocks_reuse_even_with_different_pitch(prefix):
    plan = dict(
        multi_voice=True,
        voices={"N": audio.PRESETS["N"].copy(), "A": audio.PRESETS["L"].copy()},
        scenes=[dict(lines=[dict(role="N")]), dict(lines=[dict(role="A")])],
    )
    plan["voices"]["A"].update(voice=prefix + "longanlufeng", pitch=1.2)
    with pytest.raises(ValueError, match="N.*A.*share voice"):
        film.validate(plan, {})
    plan["multi_voice"] = False
    assert not film.check_cast(plan)


def test_multi_voice_requires_dialogue():
    plan = dict(multi_voice=True, scenes=[dict(lines=[dict(role="N")])])
    with pytest.raises(ValueError, match="dialogue"):
        film.check_cast(plan)


def test_only_request_changes_invalidate_speech():
    line = dict(role="N", text="山门｜开了。")
    req = audio.request(audio.PRESETS, line)
    assert req["input"]["voice"] == "longanlufeng"
    assert req == audio.request(audio.PRESETS, dict(line, text="山门开了。", pause=2))
    for change in [
        dict(text="门关了。"),
        dict(direction="放轻。"),
        dict(role="L"),
        dict(seed=7),
    ]:
        assert req != audio.request(audio.PRESETS, line | change)


def test_scene_performance_keeps_voice_and_changes_only_affected_requests():
    plan = {
        "voices": audio.PRESETS,
        "performances": {
            "close": {"instruction": "靠近。", "speakers": {"L": "起句轻。", "Z": "先等她说完。"}},
            "after": {"instruction": "慢慢放松。"},
        },
    }
    scene = {"performance": "close"}
    line = {"role": "L", "text": "等一下。", "direction": "重读等。"}
    base = audio.request(plan["voices"], line)
    selected = audio.scene_request(plan, scene, line)
    assert selected["input"]["voice"] == base["input"]["voice"]
    assert selected["input"]["instruction"].endswith("\n靠近。\n起句轻。\n重读等。")
    assert audio.digest(selected) != audio.digest(base)
    assert audio.scene_request(plan, {}, line) == base
    assert audio.scene_request(plan, scene, {**line, "performance": None}) == base
    override = audio.scene_request(plan, scene, {**line, "performance": "after"})
    assert override["input"]["instruction"].endswith("\n慢慢放松。\n重读等。")


def test_scene_performance_rejects_unknown_profiles_and_roles():
    plan = {"voices": audio.PRESETS, "performances": {"bad": {"speakers": {"missing": "放轻。"}}}}
    line = {"role": "N", "text": "走吧。"}
    with pytest.raises(ValueError, match="Unknown performance"):
        audio.scene_request(plan, {"performance": "unlisted"}, line)
    with pytest.raises(ValueError, match="known roles"):
        audio.scene_request(plan, {"performance": "bad"}, line)


def test_cache_import_tampering_and_interrupted_operation(tmp_path):
    req = audio.request(audio.PRESETS, dict(role="N", text="窗棂"))
    src, cache = tmp_path / "src", tmp_path / "speech"
    for name in audio.FILES.values():
        audio.save(src / name, req)
    audio.save(src / "receipt.json", audio.receipt(src))
    audio.save(src / "asr.json", {})
    with pytest.raises(ValueError, match="Changed source"):
        audio.get_take(cache, req, imported=src)
    assert not cache.exists()
    audio.save(src / "asr.json", req)
    folder = audio.get_take(cache, req, imported=src)
    with patch.object(audio.subprocess, "run") as run:
        assert folder == audio.get_take(cache, req, online=True)
        (folder / "voice.wav").write_bytes(b"stale")
        with pytest.raises(ValueError):
            audio.get_take(cache, req, online=True)
        (folder / "receipt.json").unlink()
        with pytest.raises(ValueError):
            audio.get_take(cache, req, online=True)
        run.assert_not_called()


def test_reviewed_homophones_are_specific_and_require_real_words(tmp_path):
    words = [dict(text="窗灵", begin_time=10, end_time=250)]
    sentence = dict(words=words, index=0)
    audio.save(
        tmp_path / "tts.json",
        dict(events=[dict(output=dict(type="sentence-end", sentence=sentence))]),
    )
    audio.save(
        tmp_path / "asr.json", dict(output=dict(text="窗灵。", sentence=sentence))
    )
    line = dict(text="窗棂")
    with pytest.raises(ValueError, match="measured"):
        audio.timings(tmp_path, line)
    line["checked_tts"] = "窗灵"
    with pytest.raises(ValueError, match="ASR"):
        audio.timings(tmp_path, line)
    line["checked_asr"] = "窗灵。"
    assert len(audio.timings(tmp_path, line)) == 2
    audio.save(tmp_path / "asr.json", dict(output=dict(text="窗灵。")))
    with pytest.raises(ValueError, match="recognition"):
        audio.timings(tmp_path, line)


def test_scene_local_cues_reject_time_outside_scene():
    scene = dict(start=101, frames=30, cues=[dict(first=3, last=15)])
    assert audio.cue_time(scene, dict(cue=1, after=True)) == 0.5
    with pytest.raises(ValueError):
        audio.cue_time(scene, dict(cue=1, offset=-1))


def test_dialogue_inventory_uses_whole_take_with_pause_not_caption_bounds(
    tmp_path, monkeypatch
):
    import numpy as np

    source = tmp_path / "take"
    source.mkdir()
    for f in audio.FILES.values():
        (source / f).write_bytes(b"fixture")
    monkeypatch.setattr(audio, "get_take", lambda *a: source)
    monkeypatch.setattr(audio, "scene_request", lambda *a: {})
    monkeypatch.setattr(
        audio,
        "prepare",
        lambda folder, line: (
            np.zeros(10 * audio.TICK, dtype="f"),
            [(line["text"], audio.TICK, 7 * audio.TICK)],
        ),
    )
    lines = [{"role": r, "text": r, "pause": 0.2} for r in ("N", "A")]
    plan = {"scenes": [{"before": 0.1, "lines": lines}], "tail": 0}
    inventory = []
    audio.timeline(plan, tmp_path, tmp_path, dialogue=inventory)
    assert inventory == [
        {"role": "N", "text": "N", "start": 3, "end": 13},
        {"role": "A", "text": "A", "start": 19, "end": 29},
    ]
