import wave

import pytest

from helpers import _silence
from smart_voiceover import VoiceSegment, assemble, ffmpeg as ff


def test_assemble_actual_audio(tmp_path):
    paths = []
    for i in range(2):
        p = tmp_path / f"{i}.wav"
        code, log = ff.run(["-y", "-f", "lavfi", "-i",
                            f"sine=frequency={440+i*220}:duration=0.5", str(p)])
        assert not code, log[-300:]
        paths.append(str(p))
    result = assemble(paths,
                      [VoiceSegment(text="你好", pause_ms=200, breath=True),
                       VoiceSegment(text="世界", pause_ms=100)],
                      str(tmp_path / "joined.wav"))
    assert result["duration"] == pytest.approx(1.3, abs=.06)
    assert result["segments"][1]["start"] == pytest.approx(.7, abs=.04)


def test_actual_tempo_duration_and_breath_policy(tmp_path):
    source = tmp_path / "source.wav"
    _silence(source)
    segment = VoiceSegment(text="换气", pause_ms=200, breath=True)
    out = tmp_path / "out.wav"
    result = assemble([str(source)], [segment], str(out), tempo_factors=[2.])
    assert result["duration"] == pytest.approx(.7, abs=.04)
    with wave.open(str(out)) as wav:
        assert not any(wav.readframes(wav.getnframes()))
    breath = tmp_path / "breath.wav"
    assemble([str(source)], [segment], str(breath), breath_mode="synthetic")
    with wave.open(str(breath)) as wav:
        wav.setpos(24000)
        assert any(wav.readframes(4800))


def test_assemble_rejects_mismatched_inputs(tmp_path):
    source = tmp_path / "source.wav"
    _silence(source, .2)
    with pytest.raises(ValueError):
        assemble([str(source)], [], str(tmp_path / "out.wav"))
    with pytest.raises(ValueError):
        assemble([str(source)], [VoiceSegment(text="你好")],
                 str(tmp_path / "out.wav"), tempo_factors=[3.])
