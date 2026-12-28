"""End-to-end smart voiceover pipeline: plan -> synthesize per segment -> assemble."""
from __future__ import annotations

import tempfile
from pathlib import Path

from . import delivery_style, providers
from .assemble import assemble
from .models import VoiceDirection, VoicePlan, VoiceSegment
from .planner import LLM_CALL, decide, emotion_prompt, normalize_reading


class _DefaultEngine:
    """Thin adapter over :func:`smart_voiceover.providers.synthesize`."""

    supports_speed = False  # FFmpeg atempo applies exact pitch-preserving tempo
    supports_emotion = True

    def __init__(self, *, provider: str = "auto", ref_audio: str | None = None,
                 voice: str | None = None, index_tts_home: str | Path | None = None,
                 checkpoint_dir: str | Path | None = None):
        self.provider = provider
        self.ref_audio = ref_audio
        self.voice = voice
        self.index_tts_home = index_tts_home
        self.checkpoint_dir = checkpoint_dir

    def synthesize(self, text: str, *, out_wav: str, emotion: str | None = None,
                   speed: float = 1.0, voice: str | None = None,
                   ref_audio: str | None = None, target_duration: float | None = None,
                   **kwargs) -> dict:
        return providers.synthesize(
            text, provider=self.provider, out_path=out_wav,
            ref_audio=ref_audio or self.ref_audio, voice=voice or self.voice,
            target_duration=target_duration, emotion=emotion, speed=speed,
            fallback=kwargs.get("fallback", True),
            segment=kwargs.get("segment"), expression=kwargs.get("expression", 1.0),
            index_tts_home=self.index_tts_home, checkpoint_dir=self.checkpoint_dir,
        )


def smart_synthesize(text: str, *, engine=None, provider: str = "auto",
                     direction: VoiceDirection | None = None, tone: str = "自然",
                     pronunciations: dict[str, str] | None = None,
                     segments: list[VoiceSegment] | None = None,
                     planner: str = "manual", llm_call: LLM_CALL | None = None,
                     out_wav: str | None = None, breath_mode: str | None = None,
                     breath_path: str | None = None, lang: str | None = None,
                     voice: str | None = None, ref_audio: str | None = None,
                     speed: float = 1.0, target_duration: float | None = None,
                     index_tts_home: str | Path | None = None,
                     checkpoint_dir: str | Path | None = None) -> dict:
    """Synthesize a full voiceover with editable prosody.

    Returns ``{"path", "duration", "segments", "plan", "actual_providers", "warnings"}``.
    ``out_wav`` is the final file path; temporary per-segment WAVs are removed on exit.
    """
    direction = direction or VoiceDirection(tone=tone)
    plan = (VoicePlan(segments=segments, planner=planner) if segments is not None
            else decide(text, direction, tone=tone, llm_call=llm_call, voice=voice))
    direction, spoken = delivery_style.apply(direction, plan.segments)
    texts = [normalize_reading(s.text, pronunciations) for s in spoken]
    warnings = list(plan.warnings)
    if target_duration:
        warnings.append("智能韵律按实际口播安排时长，本次未强制压缩至目标时长。")
    mode = breath_mode or direction.breath_mode
    if mode == "recorded" and not breath_path:
        raise ValueError("recorded 换气模式需要提供 breath_path（0.05–1 秒吸气录音）")

    chosen_engine = engine or _DefaultEngine(
        provider=provider, ref_audio=ref_audio, voice=voice,
        index_tts_home=index_tts_home, checkpoint_dir=checkpoint_dir,
    )
    output = out_wav or str(Path(tempfile.gettempdir()) / "smart_voiceover.wav")
    with tempfile.TemporaryDirectory(prefix="smart_voice_segments_") as work:
        files, responses, factors, word_cues = [], [], [], []
        for i, segment in enumerate(spoken):
            semantic_emotion = (emotion_prompt(segment, direction)
                                if getattr(chosen_engine, "supports_emotion", False) else None)
            req_speed = max(.5, min(2, speed * segment.speed))
            part = str(Path(work) / f"{i}.wav")
            response = chosen_engine.synthesize(
                texts[i], out_wav=part, emotion=semantic_emotion, speed=req_speed,
                voice=voice, ref_audio=ref_audio, target_duration=None,
                segment=segment, expression=direction.expression,
            )
            if not response.get("ok"):
                raise RuntimeError(f"第 {i+1} 句合成失败：{response.get('reason')}")
            files.append(part)
            responses.append(response)
            factors.append(req_speed if not getattr(chosen_engine, "supports_speed", False) else 1.)
            word_cues.append(response.get("word_times") or response.get("timestamps") or [])
            if response.get("fallback_reason"):
                warnings.append(str(response["fallback_reason"])[:400])
        assembled = assemble(files, spoken, output,
                             breath_mode=mode, tempo_factors=factors,
                             expression=direction.expression,
                             word_cues=word_cues if any(word_cues) else None,
                             pause_scale=direction.pause_scale,
                             breath_path=breath_path, breath_gain=direction.breath_gain,
                             rhythm=delivery_style.curve(direction), lang=lang,
                             persona_voice=voice)
    warnings.extend(assembled.get("warnings", []))
    actual_providers = list(dict.fromkeys(r.get("provider") or "unknown" for r in responses))
    if any(p not in ("indextts2", "indextts25", "windows") for p in actual_providers):
        warnings.append("本次部分引擎不支持语义重音和语调指令；已执行分句、语速与停顿，情绪效果需试听确认。")
    if mode == "synthetic":
        warnings.append("已启用合成轻气息，它不是真人吸气录音。")
    return {
        "path": output,
        "duration": assembled["duration"],
        "segments": assembled["segments"],
        "plan": plan.model_dump(),
        "actual_providers": actual_providers,
        "warnings": list(dict.fromkeys(warnings)),
    }
