"""Regression tests for the Windows WinRT speech bridge and provider selection."""
import pytest

from smart_voiceover import VoiceSegment, providers, system_speech


def test_profiles_and_markup_are_bounded_and_xml_escaped():
    assert len(system_speech.PROFILES) == 4
    seg = VoiceSegment(text="效率<提升>300%的产能", emphasis=["效率"], weak=["的"], intonation="rise")
    markup = system_speech.markup("效率<提升>300%的产能", seg, system_speech.PROFILES["female_cute"], 1)
    assert markup.startswith('<speak version="1.0"')
    assert "&lt;提升&gt;" in markup
    assert markup.count("效率") == 1


def test_render_validates_ssml_and_result_count(monkeypatch):
    monkeypatch.setattr(system_speech, "voices", lambda: ("Microsoft Yaoyao",))
    captured = []

    def fake_run(data, timeout):
        captured.append(data)
        return [{"cues": [{"word": "你好", "start": 0.1}]} for _ in data["items"]]

    monkeypatch.setattr(system_speech, "_run", fake_run)
    with pytest.raises(ValueError, match="SSML 数量"):
        system_speech.render([("你好", "a.wav", 1.), ("世界", "b.wav", 1.)], ssml=["<speak/>"])
    out = system_speech.render([("你好", "a.wav", 1.)], voice="Microsoft Yaoyao")
    assert out[0]["provider"] == "windows"
    assert out[0]["timestamps"][0]["word"] == "你好"
    assert captured[0]["voice"] == "Microsoft Yaoyao"


def test_edge_role_mapping_and_language_voices():
    assert providers.NEURAL_PROFILES["male_professional"][0] == "zh-CN-YunjianNeural"
    assert providers.NEURAL_PROFILES["female_cute"][1] == 1.16
    assert providers.language_voice("EN", "male_normal") == "en-US-GuyNeural"
    assert providers.language_voice("EN", "en-GB-SoniaNeural") == "en-GB-SoniaNeural"


def test_synthesize_respects_fallback_false(tmp_path):
    result = providers.synthesize("你好", provider="indextts2", fallback=False,
                                  out_path=str(tmp_path / "out.wav"))
    assert result["ok"] is False
    assert "未提供克隆参考音频" in result["reason"]


def test_index_tts2_engine_declares_atempo_speed():
    engine = providers.IndexTTS2Engine("ref.wav")
    assert engine.supports_speed is False and engine.supports_emotion is True
    assert providers.EdgeTTSEngine().supports_speed is False
