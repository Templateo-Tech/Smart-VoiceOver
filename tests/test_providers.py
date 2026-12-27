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
