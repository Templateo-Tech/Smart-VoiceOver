"""Assemble per-segment WAV files into one voiceover track with pauses and tempo."""
from __future__ import annotations

import tempfile
import wave
from pathlib import Path

from . import ffmpeg as ff
from .models import VoiceSegment


def assemble(files: list[str], segments: list[VoiceSegment], output: str, *,
             breath_mode: str = "pause", tempo_factors: list[float] | None = None) -> dict:
    """Concatenate synthesized segments, applying intentional pauses and optional tempo.

    Parameters
    ----------
    files:
        One WAV file per segment, in plan order.
    segments:
        The corresponding :class:`VoiceSegment` list.
    output:
        Destination WAV path.
    breath_mode:
        ``"pause"`` (default) adds only silence. ``"synthetic"`` overlays a quiet,
        band-limited noise envelope on segments marked ``breath=True``; it is not a
        human inhale recording and should be auditioned before use.
    tempo_factors:
        Per-segment pitch-preserving speed factors (0.5..2.0) applied via FFmpeg
        ``atempo``. Pass ``1.0`` per segment when the TTS engine already handled speed.
    """
    if len(files) != len(segments):
        raise ValueError("音频片段与口播计划不一致")
    factors = tempo_factors if tempo_factors is not None else [1.] * len(files)
    if len(factors) != len(files) or any(not .5 <= value <= 2 for value in factors):
        raise ValueError("逐句变速参数无效")
    with tempfile.TemporaryDirectory(prefix="smart_voice_") as work:
        parts, timings = [], []
        elapsed = 0.
        for i, (source, item) in enumerate(zip(files, segments)):
            duration = ff.probe(source).get("duration")
            if not duration or duration <= 0:
                raise ValueError(f"第 {i+1} 句没有有效音频")
            duration /= factors[i]
            part = str(Path(work) / f"{i}.wav")
            padding = item.pause_ms / 1000
            # Keep the actual generated prosody, adding only an intentional gap.
            code, log = ff.run(["-y", "-i", source, "-af",
                f"atempo={factors[i]},aresample=24000,aformat=sample_fmts=s16:channel_layouts=mono,apad=pad_dur={padding:.3f}",
                "-t", f"{duration+padding:.3f}", part], timeout=90)
            if code:
                raise ValueError(f"第 {i+1} 句音频处理失败：{log[-100:]}")
            if breath_mode == "synthetic" and item.breath and padding >= .15:
                try:
                    import numpy as np
                except ImportError as exc:
                    raise RuntimeError("合成轻气息需要 numpy：pip install numpy") from exc
                with wave.open(part, "rb") as w:
                    audio = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").copy()
                # Quiet, band-limited inhale with a tapered envelope. Never cover speech.
                n = min(int(.12 * 24000), len(audio) - int(duration * 24000))
                if n > 20:
                    rng = np.random.default_rng(i + 37)
                    noise = rng.standard_normal(n)
                    noise = np.convolve(noise, np.ones(12)/12, mode="same")
                    envelope = np.sin(np.linspace(0, np.pi, n)) ** 2
                    at = min(len(audio)-n, int((duration + .025)*24000))
                    audio[at:at+n] = np.clip(audio[at:at+n].astype(float) +
                        noise * envelope * 1250, -32768, 32767).astype("<i2")
                    with wave.open(part, "wb") as w:
                        w.setnchannels(1)
                        w.setsampwidth(2)
                        w.setframerate(24000)
                        w.writeframes(audio.tobytes())
            parts.append(part)
            timings.append({"text": item.text, "start": round(elapsed, 3),
                            "end": round(elapsed+duration, 3)})
            elapsed += duration+padding
        args = ["-y"]
        for part in parts:
            args.extend(["-i", part])
        labels = "".join(f"[{i}:a]" for i in range(len(parts)))
        code, log = ff.run(args+["-filter_complex", f"{labels}concat=n={len(parts)}:v=0:a=1[out]",
                             "-map", "[out]", output], timeout=180)
        if code:
            raise ValueError("口播拼接失败：" + log[-120:])
    return {"duration": ff.probe(output)["duration"], "segments": timings}
