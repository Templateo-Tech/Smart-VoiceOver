"""Smart VoiceOver: expressive, pause-aware TTS planning and assembly.

Extracted from the Templateo video system as a standalone, provider-agnostic package.
"""
from .assemble import assemble
from .ffmpeg import probe, run as ffmpeg_run, version as ffmpeg_version
from .models import (
    Plan,
    Segment,
    SmartTTSRequest,
    SmartVoiceParameters,
    TTSRequest,
    VoiceDirection,
    VoiceEngineSettings,
    VoicePlan,
    VoicePlanRequest,
    VoiceSegment,
    VoiceoverDraft,
)
from .pipeline import smart_synthesize
from .planner import decide, draft, emotion_prompt, normalize_reading
from .providers import (
    EdgeTTSEngine,
    IndexTTS2Engine,
    edge_tts_status,
    edge_tts_synthesize,
    index_tts2_synthesize,
    indextts_status,
    status,
    synthesize,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "assemble", "probe", "ffmpeg_run", "ffmpeg_version",
    "Plan", "Segment", "SmartTTSRequest", "SmartVoiceParameters", "TTSRequest",
    "VoiceDirection", "VoiceEngineSettings", "VoicePlan", "VoicePlanRequest",
    "VoiceSegment", "VoiceoverDraft",
    "decide", "draft", "emotion_prompt", "normalize_reading", "smart_synthesize",
    "EdgeTTSEngine", "IndexTTS2Engine", "edge_tts_status", "edge_tts_synthesize",
    "index_tts2_synthesize", "indextts_status", "status", "synthesize",
]
