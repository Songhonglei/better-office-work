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
