import wave

import pytest

from smart_voiceover import VoiceDirection, VoiceSegment, smart_synthesize
from helpers import _silence


class DummyEngine:
    supports_speed = False
    supports_emotion = True

    def __init__(self, *, fail_on=""):
        self.fail_on = fail_on
        self.calls = []

    def synthesize(self, text, *, out_wav, emotion=None, speed=1.0, voice=None,
                   ref_audio=None, target_duration=None, **kwargs):
        self.calls.append({"text": text, "emotion": emotion, "speed": speed})
        if text == self.fail_on:
            return {"ok": False, "reason": "engine down"}
        _silence(out_wav, .4)
        return {"ok": True, "provider": "dummy", "path": out_wav,
                "actual_duration": .4, "supports_speed": False}


def test_pipeline_plans_normalizes_and_assembles(tmp_path):
    engine = DummyEngine()
    out = tmp_path / "voiceover.wav"
    result = smart_synthesize(
        "AI 让效率提升三倍！千万不要靠近危险区域！",
        engine=engine,
        pronunciations={"AI": "人工智能"},
        direction=VoiceDirection(tone="自然交流", breath_mode="pause"),
        out_wav=str(out),
    )
    assert result["duration"] > 0
    assert result["actual_providers"] == ["dummy"]
    assert any("人工智能" in call["text"] for call in engine.calls)
    assert len(engine.calls) == len(result["plan"]["segments"])
    assert "语义重音和语调指令" in " ".join(result["warnings"])


def test_pipeline_synthetic_breath_warning(tmp_path):
    engine = DummyEngine()
    result = smart_synthesize("第一句，第二句。", engine=engine,
                              direction=VoiceDirection(breath_mode="synthetic"),
                              out_wav=str(tmp_path / "out.wav"))
    assert any("不是真人吸气录音" in w for w in result["warnings"])


def test_pipeline_explicit_segments_and_target_duration_notice(tmp_path):
    engine = DummyEngine()
    segments = [VoiceSegment(text="你好世界", speed=1.1, pause_ms=120)]
    result = smart_synthesize("", engine=engine, segments=segments,
                              target_duration=3.0, out_wav=str(tmp_path / "out.wav"))
    assert result["plan"]["planner"] == "manual"
    assert engine.calls[0]["speed"] == pytest.approx(1.1)
    assert any("未强制压缩" in w for w in result["warnings"])
    with wave.open(str(tmp_path / "out.wav")) as wav:
        assert wav.getnframes() > 0


def test_pipeline_reports_engine_failure(tmp_path):
    with pytest.raises(RuntimeError, match="engine down"):
        smart_synthesize("正常片段！坏掉片段！", engine=DummyEngine(fail_on="坏掉片段！"),
                         out_wav=str(tmp_path / "out.wav"))
