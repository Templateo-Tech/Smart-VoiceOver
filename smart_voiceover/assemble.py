"""Assemble per-segment WAV files into one voiceover track with pauses and prosody."""
from __future__ import annotations

import tempfile
import wave
from pathlib import Path

from . import ffmpeg as ff
from . import persona
from . import prosody
from . import voice_delivery as delivery
from .models import VoiceSegment


def assemble(files: list[str], segments: list[VoiceSegment], output: str, *, breath_mode: str = "pause",
             tempo_factors: list[float] | None = None, expression: float = 1,
             word_cues: list[list[dict]] | None = None, pause_scale: float = 1,
             breath_path=None, breath_gain=.65, rhythm=None, lang=None,
             persona_voice: str | None = None) -> dict:
    """Concatenate synthesized segments with intentional pauses and acoustic prosody.

    ``breath_mode`` is ``"pause"``, ``"synthetic"`` (band-limited noise envelope) or
    ``"recorded"`` (requires a short non-silent ``breath_path``). ``expression`` scales
    accent gain and pitch contour; ``0`` disables post-processing while retaining tempo
    and pauses.     ``word_cues`` must contain one cue list per input file. ``persona_voice`` modulates
    accent gain, pause budget and breath gain for one of the four role personas.
    """
    options = persona.assemble_options(persona_voice, expression, pause_scale, breath_gain)
    expression, pause_scale, breath_gain = (options["expression"], options["pause_scale"],
                                            options["breath_gain"])
    if len(files) != len(segments):
        raise ValueError("音频片段与口播计划不一致")
    if breath_mode not in ("pause", "synthetic", "recorded"):
        raise ValueError("未知的换气处理方式")
    if word_cues is not None and (len(word_cues) != len(files)
                                  or any(not isinstance(entry, (list, tuple)) for entry in word_cues)):
        raise ValueError("词时间戳与口播计划不一致")
    factors = tempo_factors if tempo_factors is not None else [1.] * len(files)
    if len(factors) != len(files) or any(not .5 <= value <= 2 for value in factors):
        raise ValueError("逐句变速参数无效")
    for name, value, lo, hi in (("表达力度", expression, 0, 1.5),
                                ("停顿长度", pause_scale, .5, 1.5),
                                ("气息强度", breath_gain, 0, 1.5)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
            raise ValueError(f"{name}超出允许范围")
    with tempfile.TemporaryDirectory(prefix="smart_voice_") as work:
        parts, timings, warnings = [], [], []
        recorded = None
        if breath_mode == "recorded":
            sample = str(Path(work)/"inhale.wav")
            if not breath_path or ff.run(["-y","-i",str(breath_path),"-t","1.1","-ac","1","-ar","24000",sample],timeout=12)[0]:
                raise ValueError("吸气录音无法解码")
            recorded = delivery.read(sample)
            if not 1200 <= len(recorded) <= 24000 or abs(recorded).max() < 50:
                raise ValueError("请使用 0.05 至 1 秒的非静音吸气录音")
        previous_db = None
        elapsed = 0.
        for i, (source, item) in enumerate(zip(files, segments)):
            source_path = source
            normalized = str(Path(work) / f'normalized_{i}.wav')
            code, log = ff.run(['-y','-i',source,'-ar','24000','-ac','1','-c:a','pcm_s16le',normalized],timeout=90)
            if code:
                raise ValueError('语音片段无法解码')
            phones = [] if lang not in (None,"ZH") else delivery.shape_syllables(normalized, item, word_cues[i] if word_cues else [], expression)
            accents = list(prosody._accents(item, word_cues[i])) if word_cues and expression else []
            from .phone_alignment import assess
            accent_review = assess(delivery.read(normalized), accents) if accents else None
            if accents:
                prosody._apply_accents(normalized, accents, expression)
            shaping, measured = prosody._acoustic_filter(normalized, item.intonation, expression, accents, phones, rhythm)
            source = normalized
            if measured <= 0:
                raise ValueError(f"第 {i+1} 句没有有效音频")
            duration = measured / factors[i]
            part = str(Path(work) / f"{i}.wav")
            padding = item.pause_ms * pause_scale / 1000
            # Let the time stretcher flush completely before measuring or padding.
            def render(filters):
                chain = filters + ([f"atempo={factors[i]}"] if factors[i] != 1 else [])
                chain.extend(["aresample=24000", "aformat=sample_fmts=s16:channel_layouts=mono",
                              f"apad=pad_dur={padding:.4f}"])
                return ff.run(["-y", "-i", source, "-af", ",".join(chain), part], timeout=90)

            code, log = render(shaping)
            if code and any("rubberband" in entry for entry in shaping):
                clean, _ = prosody._acoustic_filter(normalized, item.intonation, 0)
                code, log = render(clean)
                warnings.append("当前音频处理器无法调整音高，已保留原调、重弱音响度与停顿。")
            if code:
                raise ValueError(f"第 {i+1} 句音频处理失败：{log[-100:]}")
            fixes = delivery.compress_gaps(part) if "…" not in item.text and "……" not in item.text else 0
            with wave.open(part, "rb") as rendered:
                duration = max(0., rendered.getnframes()/rendered.getframerate()-padding)
            report, previous_db = delivery.finish_part(
                part, duration, padding, breath_mode != "pause" and item.breath, previous_db, breath_gain, recorded)
            if fixes:
                report["repairs"].append(f"缩短 {fixes} 处异常长静音")
            report["alignment"] = "ctc" if phones and phones[0].get("source")=="ctc" else "estimated"
            report["padding_ms"] = int(padding*1000)
            report["estimated_vowels"] = len(phones)
            report["input_accents"] = accent_review["words"] if accent_review else []
            report["unmatched_focus"] = [w for w in item.emphasis if not any(a[3]==w for a in accents)]
            report["retry_selected"] = Path(source_path).name == f"retry_{i}.wav"
            for issue in report["issues"]:
                warnings.append(f"第 {i+1} 句：{issue}")
            parts.append(part)
            timings.append({"text": item.text, "review": report, "aligned_words": list(dict.fromkeys(a[3] for a in accents)), "start": round(elapsed, 3), "end": round(elapsed+duration, 3)})
            elapsed += duration+padding
        delivery.reconcile_pauses(parts, timings)
        args = ["-y"]
        for part in parts:
            args.extend(["-i", part])
        labels = "".join(f"[{i}:a]" for i in range(len(parts)))
        code, log = ff.run(args+["-filter_complex", f"{labels}concat=n={len(parts)}:v=0:a=1[out]",
                             "-map", "[out]", output], timeout=180)
        if code:
            raise ValueError("口播拼接失败："+log[-120:])
    return {"duration": ff.probe(output)["duration"], "segments": timings, "warnings": list(dict.fromkeys(warnings))}
