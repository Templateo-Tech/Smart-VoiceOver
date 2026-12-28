"""Regression tests for prosody, alignment, acoustic assembly and delivery styles."""
import wave

import numpy as np
import pytest

from helpers import _silence
from smart_voiceover import (DeliveryStyle, VoiceDirection, VoiceSegment, alignment,
                             assemble, decide, delivery_style, draft, ffmpeg as ff,
                             neural_take, phone_alignment, prosody, split_context,
                             voice_delivery)


def test_abbreviations_and_multilingual_punctuation_are_not_split():
    plan = draft("Dr. Smith 介绍了 e.g. 这个方案。到底为什么有效？")
    assert "Dr. Smith" in "".join(s.text for s in plan.segments)
    assert "e.g." in "".join(s.text for s in plan.segments)
    assert any(s.intonation == "level" or "疑问" in s.reason for s in plan.segments)
    arabic = draft("مرحبا، هذا اختبار؟")
    assert "".join(s.text for s in arabic.segments) == "مرحبا، هذا اختبار؟"


def test_semantic_focus_and_rhetorical_questions():
    plan = draft("解决团队遇到的效率瓶颈，关键在于协作审批。")
    assert plan.segments[0].emphasis == ["效率瓶颈"]
    assert plan.segments[1].emphasis == ["协作审批"]
    rhetorical = draft("难道这不是最优方案？")
    assert rhetorical.segments[0].intonation == "fall"
    assert "反问" in rhetorical.segments[0].emotion


def test_model_breath_requires_minimum_pause():
    invalid = lambda *_: '{"segments":[{"text":"你好，世界。","breath":true,"pause_ms":40}]}'
    plan = decide("你好，世界。", llm_call=invalid)
    assert plan.planner == "rule" and plan.warnings


def test_contextualize_carries_expression_across_clauses():
    plan = draft("我们支持批量生产，但是审核标准没有变。")
    assert all(s.speed <= 1.3 for s in plan.segments)
    assert any(s.breath or s.pause_ms >= 150 for s in plan.segments)


def test_word_only_aligned_accents():
    seg = VoiceSegment(text="你的三倍以上", emphasis=["三倍以上"], weak=["的"])
    cues = [dict(word=w, start=i * .2, end=i * .2 + .18)
            for i, w in enumerate(["你", "的", "三倍", "以上"])]
    assert [v[-1] for v in prosody._accents(seg, cues)] == ["三倍以上", "的"]
    assert not list(prosody._accents(seg, [dict(word=seg.text, start=0, end=1)]))


def test_context_take_reuses_only_quiet_gaps(tmp_path, monkeypatch):
    from smart_voiceover import providers
    calls = []

    def record(text, out_wav, *, voice=None, target_duration=None, speed=1.0, word_only=False):
        calls.append(text)
        with wave.open(out_wav, "wb") as w:
            w.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            w.writeframes(bytes(48000))
        return {"ok": True, "word_times": [
            dict(word="今天", start=.1, end=.4), dict(word="晴天", start=.6, end=.9)]}

    monkeypatch.setattr(providers, "edge_tts_synthesize", record)
    phrases = ["今天，", "晴天。"]
    paths, cues, _, fallback = neural_take(phrases,
                                           [VoiceSegment(text=t) for t in phrases],
                                           "male_normal", 1., tmp_path)
    assert calls == ["今天，晴天。"] and not fallback
    assert cues[1][0]["start"] == pytest.approx(.1, abs=.01)
    assert split_context(paths[0], ["不", "对"], cues[0], tmp_path) is None


def test_accent_gain_envelope(tmp_path):
    path = str(tmp_path / "gain.wav")
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        w.writeframes(np.full(24000, 1000, dtype="<i2").tobytes())
    prosody._apply_accents(path, [(.1, .3, 2.2, "重点"), (.5, .7, -1.45, "的")], 1)
    with wave.open(path, "rb") as w:
        data = np.frombuffer(w.readframes(24000), dtype="<i2")
    assert data[4800] > 1200 and data[14400] < 900 and data[21000] == 1000


def test_pitch_direction_and_pause_scale(tmp_path):
    source = str(tmp_path / "tone.wav")
    code, log = ff.run(["-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=1.5", source])
    assert not code, log[-200:]
    pitches = {}
    for contour in ("rise", "fall"):
        out = str(tmp_path / f"{contour}.wav")
        result = assemble([source], [VoiceSegment(text="好", intonation=contour, pause_ms=200)],
                          out, pause_scale=.5)
        assert result["duration"] == pytest.approx(1.6, abs=.04)
        with wave.open(out, "rb") as w:
            w.setpos(31200)
            samples = np.frombuffer(w.readframes(3600), dtype="<i2")
        pitches[contour] = np.argmax(abs(np.fft.rfft(samples, 24000)))
    assert pitches["rise"] > 223 and pitches["fall"] < 218


def test_assemble_validates_breath_mode_and_word_cues(tmp_path):
    source = tmp_path / "source.wav"
    code, log = ff.run(["-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2", str(source)])
    assert not code, log[-200:]
    with pytest.raises(ValueError, match="换气处理方式"):
        assemble([str(source)], [VoiceSegment(text="你好")], str(tmp_path / "out.wav"),
                 breath_mode="unknown")
    with pytest.raises(ValueError, match="词时间戳"):
        assemble([str(source), str(source)],
                 [VoiceSegment(text="你好"), VoiceSegment(text="世界")],
                 str(tmp_path / "out.wav"),
                 word_cues=[[{"word": "你好", "start": 0, "end": .2}]])


def test_recorded_breath_requires_valid_sample(tmp_path):
    source = tmp_path / "source.wav"
    _silence(source, .2)
    with pytest.raises(ValueError, match="吸气录音无法解码"):
        assemble([str(source)], [VoiceSegment(text="你好", pause_ms=200, breath=True)],
                 str(tmp_path / "out.wav"), breath_mode="recorded", breath_path=None)


def test_syllable_alignment_and_accent_assessment(tmp_path):
    source = tmp_path / "speech.wav"
    code, log = ff.run(["-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=0.6",
                        "-ar", "24000", "-ac", "1", str(source)])
    assert not code, log[-200:]
    aligned = alignment.align_segment("你好世界", str(source), 0., .6)
    assert aligned["precision"] in ("syllable", "estimated")
    assert len(aligned["chars"]) == 4
    marks = [(0.1, 0.3, 2.2, "你好"), (0.35, 0.5, -1.45, "世界")]
    review = phone_alignment.assess(voice_delivery.read(source), marks)
    assert review["valid"] and len(review["words"]) == 2


def test_split_context_rejects_malformed_cues(tmp_path):
    assert split_context(str(tmp_path / "missing.wav"), ["你", "好"],
                         [{"start": None, "end": 1}], tmp_path) is None
    assert split_context(str(tmp_path / "missing.wav"), ["你", "好"],
                         [{"word": "你", "start": 0, "end": .2},
                          {"word": "好", "start": float("nan"), "end": .4}], tmp_path) is None


def test_assemble_validates_prosody_ranges_and_word_cues(tmp_path):
    source = tmp_path / "source.wav"
    code, log = ff.run(["-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2", str(source)])
    assert not code, log[-200:]
    args = ([str(source)], [VoiceSegment(text="你好")], str(tmp_path / "out.wav"))
    for kwargs in ({"expression": -1}, {"pause_scale": 0}, {"breath_gain": 2},
                   {"word_cues": [None]}):
        with pytest.raises(ValueError):
            assemble(*args, **kwargs)


def test_delivery_style_apply_and_curve():
    style = DeliveryStyle(opening=1.05, middle=1.0, closing=.95, short_gap=1.1, long_gap=1.2,
                          pace=1.08, pause=1.15, emphasis=1.12)
    direction = VoiceDirection(delivery_style=style, style_mix=.5)
    adjusted, segments = delivery_style.apply(
        direction, [VoiceSegment(text="第一句。", speed=1.0, pause_ms=200, breath=True)])
    assert adjusted.pause_scale > 1
    assert segments[0].speed > 1
    assert segments[0].pause_ms > 200
    curve = delivery_style.curve(adjusted)
    assert curve and curve[0] > curve[2]


def test_pause_profile_preserves_different_breath_lengths(monkeypatch):
    def pause(frames):
        energy = np.tile(np.r_[np.full(100, 1500.), np.zeros(frames)], 5)
        monkeypatch.setattr(delivery_style.vd, "energy", lambda _: energy)
        return delivery_style.measure(None)["pause"]
    assert pause(0) == 1
    assert .65 < pause(22) < 1 < pause(46) < pause(62) < 1.35


def test_missing_ctc_model_degrades_to_acoustic_alignment(tmp_path, monkeypatch):
    monkeypatch.delenv("MANDARIN_CTC_HOME", raising=False)
    st = phone_alignment.status()
    assert st["available"] is False and st["fallback"] == "acoustic"
    assert phone_alignment.align(np.ones(24000), "今天") == []
    source = tmp_path / "speech.wav"
    code, log = ff.run(["-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=0.6",
                        "-ar", "24000", "-ac", "1", str(source)])
    assert not code, log[-200:]
    aligned = alignment.align_segment("你好世界", str(source), 0., .6)
    assert aligned["precision"] in ("syllable", "estimated")
    assert len(aligned["chars"]) == 4
    seg = VoiceSegment(text="你好世界", emphasis=["世界"])
    marks = voice_delivery.shape_syllables(str(source), seg, [], 1.)
    assert isinstance(marks, list)
