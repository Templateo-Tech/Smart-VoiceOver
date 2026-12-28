"""Data contracts for Smart VoiceOver planning and synthesis."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class DeliveryStyle(BaseModel):
    """Coarse rhythm statistics extracted from a user-authorized dry-voice sample."""

    opening: float = Field(default=1, ge=.9, le=1.1)
    middle: float = Field(default=1, ge=.9, le=1.1)
    closing: float = Field(default=1, ge=.9, le=1.1)
    short_gap: float = Field(default=1, ge=.7, le=1.3)
    long_gap: float = Field(default=1, ge=.7, le=1.3)
    pace: float = Field(ge=.88, le=1.14)
    pause: float = Field(ge=.7, le=1.35)
    emphasis: float = Field(ge=.78, le=1.22)


class StyleSample(BaseModel):
    scene: Literal["auto", "product", "story", "news", "explainer"] = "auto"
    profile: DeliveryStyle


class VoiceDirection(BaseModel):
    """High-level delivery guidance shared by all segments."""

    style_samples: list[StyleSample] = Field(default_factory=list, max_length=12)
    delivery_style: DeliveryStyle | None = None
    style_mix: float = Field(default=.65, ge=0, le=1)
    pause_scale: float = Field(default=1, ge=.5, le=1.5)
    scenario: Literal["auto", "product", "explainer", "story", "news"] = "auto"
    tone: str = Field(default="自然交流", max_length=80)
    audience: str = Field(default="对镜头前的一位观众说话", max_length=120)
    breath_mode: Literal["pause", "synthetic", "recorded"] = "pause"
    breath_asset_id: str | None = Field(default=None, max_length=64)
    breath_gain: float = Field(default=.65, ge=0, le=1.5)
    expression: float = Field(default=1, ge=0, le=1.5)


class VoiceSegment(BaseModel):
    """One synthesizable phrase with editable prosody instructions."""

    text: str = Field(min_length=1, max_length=200)
    emotion: str = Field(default="平静", max_length=80)
    intonation: Literal["auto", "rise", "fall", "level"] = "auto"
    speed: float = Field(default=1, ge=.75, le=1.3)
    pause_ms: int = Field(default=0, ge=0, le=600)
    emphasis: list[str] = Field(default_factory=list, max_length=5)
    weak: list[str] = Field(default_factory=list, max_length=8)
    breath: bool = False
    reason: str = Field(default="", max_length=160)

    @model_validator(mode="after")
    def check_words(self):
        if not self.text.strip():
            raise ValueError("分句不能为空")
        for word in self.emphasis + self.weak:
            if not word or word not in self.text:
                raise ValueError("重读与轻读词必须出现在该分句中")
        if set(self.emphasis) & set(self.weak):
            raise ValueError("同一个词不能同时重读和轻读")
        return self


class VoicePlan(BaseModel):
    segments: list[VoiceSegment] = Field(min_length=1, max_length=96)
    planner: Literal["rule", "model", "manual"] = "manual"
    warnings: list[str] = Field(default_factory=list, max_length=20)


class VoiceEngineSettings(BaseModel):
    provider: Literal["auto", "local", "indextts2", "indextts25", "edge-tts", "moss_nano", "windows"] = "auto"
    voice_type: str | None = Field(default=None, max_length=80)
    lang: Literal["ZH", "EN", "JA", "ES", "AR"] | None = "ZH"
    speed: float = Field(default=1, ge=.5, le=2)
    ref_audio_id: str | None = Field(default=None, max_length=64)
    emotion_audio_id: str | None = Field(default=None, max_length=64)
    emotion: str | None = Field(default=None, max_length=80)
    voice_profile_id: str | None = Field(default=None, max_length=64)


class VoiceoverDraft(BaseModel):
    """Serializable voiceover configuration for persistence by host applications."""

    enabled: bool = False
    text: str = Field(default="", max_length=12000)
    smart: bool = True
    voice: VoiceEngineSettings = Field(default_factory=VoiceEngineSettings)
    direction: VoiceDirection = Field(default_factory=VoiceDirection)
    plan: VoicePlan | None = None
    pronunciations: dict[str, str] = Field(default_factory=dict, max_length=30)

    @model_validator(mode="after")
    def check_readings(self):
        if any(not word or len(word) > 32 or not reading or len(reading) > 64
               for word, reading in self.pronunciations.items()):
            raise ValueError("读音词典每项需要有效原词和读法")
        return self


class TTSRequest(BaseModel):
    text: str = Field(default="", max_length=12000)
    voice_type: str | None = Field(default=None, max_length=80)
    provider: Literal["auto", "indextts2", "indextts25", "edge-tts", "windows"] | None = None
    lang: Literal["ZH", "EN", "JA", "ES", "AR"] | None = None
    speed: float = Field(1.0, ge=0.5, le=2.0)
    ref_audio: str | None = Field(default=None, description="Path to a reference WAV for cloning")
    emotion: str | None = Field(default=None, max_length=80)
    emotion_audio: str | None = Field(default=None)
    target_duration: float | None = Field(None, gt=0.2)


class SmartVoiceParameters(TTSRequest):
    text: str = Field(default="", max_length=12000)


class VoicePlanRequest(BaseModel):
    text: str = Field(min_length=1, max_length=12000)
    direction: VoiceDirection = Field(default_factory=VoiceDirection)


class SmartTTSRequest(BaseModel):
    voice: SmartVoiceParameters
    segments: list[VoiceSegment] | None = Field(default=None, min_length=1, max_length=96)
    direction: VoiceDirection = Field(default_factory=VoiceDirection)
    pronunciations: dict[str, str] = Field(default_factory=dict, max_length=30)
    planner: Literal["rule", "model", "manual"] = "manual"

    @model_validator(mode="after")
    def check_payload(self):
        VoiceoverDraft(pronunciations=self.pronunciations)
        if self.segments and sum(len(segment.text) for segment in self.segments) > 12000:
            raise ValueError("口播稿最多 12000 字")
        if self.segments is None and not self.voice.text.strip():
            raise ValueError("请提供口播原文或分句方案")
        return self


# Convenience aliases matching the upstream Templateo API names.
Plan = VoicePlan
Segment = VoiceSegment
