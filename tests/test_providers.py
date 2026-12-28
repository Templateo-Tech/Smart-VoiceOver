import pytest

from smart_voiceover import providers


def test_status_reports_installed_engines(tmp_path):
    result = providers.status(index_tts_home=tmp_path)
    assert result["available"] in (True, False)
    assert "chain" in result
    idx = result["indextts2"]
    assert idx["code_ready"] is False
    assert idx["weights_ready"] is False


def test_empty_text_is_rejected(tmp_path):
    result = providers.synthesize("  ", out_path=str(tmp_path / "out.wav"))
    assert result["ok"] is False
    assert result["reason"] == "文本为空"


def test_provider_fallback_when_reference_missing(tmp_path, monkeypatch):
    calls = []

    def fake_edge(text, out_wav, *, voice=None, target_duration=None, speed=1.0):
        calls.append(text)
        return {"ok": True, "provider": "edge-tts", "path": out_wav}

    monkeypatch.setattr(providers, "edge_tts_synthesize", fake_edge)
    result = providers.synthesize("你好", provider="indextts2", out_path=str(tmp_path / "out.wav"))
    assert result["ok"] is True
    assert result["fallback_reason"] == "未提供克隆参考音频"
    assert calls == ["你好"]


def test_index_error_falls_back_to_edge(tmp_path, monkeypatch):
    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"RIFF")
    monkeypatch.setattr(providers, "index_tts2_synthesize",
                        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("bad weights")))
    calls = []

    def fake_edge(text, out_wav, *, voice=None, target_duration=None, speed=1.0):
        calls.append(text)
        return {"ok": True, "provider": "edge-tts", "path": out_wav}

    monkeypatch.setattr(providers, "edge_tts_synthesize", fake_edge)
    result = providers.synthesize("你好", provider="indextts2", ref_audio=str(ref),
                                  out_path=str(tmp_path / "out.wav"))
    assert result["ok"] is True
    assert "IndexTTS2 失败" in result["fallback_reason"]
    assert calls == ["你好"]


def test_windows_provider_never_falls_back_online(tmp_path, monkeypatch):
    from smart_voiceover import system_speech
    called = []
    monkeypatch.setattr(providers, "windows_synthesize",
                        lambda *a, **kw: {"ok": False, "reason": "no Mandarin pack"})
    monkeypatch.setattr(providers, "edge_tts_synthesize",
                        lambda *a, **kw: called.append("edge") or {"ok": True, "provider": "edge-tts"})
    result = providers.synthesize("你好", provider="windows",
                                  out_path=str(tmp_path / "out.wav"))
    assert result["ok"] is False and "no Mandarin pack" in result["reason"]
    assert called == []


def test_windows_word_times_have_real_intervals(tmp_path, monkeypatch):
    from smart_voiceover import system_speech, prosody, VoiceSegment
    monkeypatch.setattr(system_speech, "voices", lambda: ("Microsoft Yaoyao",))
    monkeypatch.setattr(system_speech, "_run", lambda data, timeout: [
        {"cues": [{"word": "你好", "start": .1}, {"word": "世界", "start": .5}]}
        for _ in data["items"]])
    monkeypatch.setattr("smart_voiceover.ffmpeg.probe", lambda path: {"duration": 1.0})
    out = tmp_path / "win.wav"
    out.write_bytes(b"RIFF" + b"\0" * 40)
    result = providers.windows_synthesize("你好世界", str(out), voice="female_cute")
    assert result["word_times"] == [{"word": "你好", "start": .1, "end": .5},
                                    {"word": "世界", "start": .5, "end": .62}]
    seg = VoiceSegment(text="你好世界", emphasis=["世界"])
    assert [c[3] for c in prosody._accents(seg, result["word_times"])] == ["世界"]


def test_tts_request_accepts_windows_provider():
    from smart_voiceover import TTSRequest
    assert TTSRequest(text="你好", provider="windows").provider == "windows"


def test_unfinished_models_degrade_without_crash(tmp_path, monkeypatch):
    monkeypatch.delenv("MANDARIN_CTC_HOME", raising=False)
    monkeypatch.setattr(providers, "edge_tts_synthesize",
                        lambda *a, **kw: {"ok": True, "provider": "edge-tts",
                                          "path": kw.get("out_wav", "")})
    st = providers.status(index_tts_home=tmp_path)
    assert st["phoneme_alignment"]["available"] is False
    assert st["phoneme_alignment"]["fallback"] == "acoustic"
    assert len(st["degraded"]) >= 2
    assert any("IndexTTS 2.5" in item for item in st["degraded"])
    assert any("音素对齐模型" in item for item in st["degraded"])
    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"RIFF")
    result = providers.synthesize("你好", provider="indextts25",
                                  ref_audio=str(ref),
                                  out_path=str(tmp_path / "out.wav"))
    assert result["ok"] is True and result["provider"] == "edge-tts"
    assert "IndexTTS2" in result["fallback_reason"]
