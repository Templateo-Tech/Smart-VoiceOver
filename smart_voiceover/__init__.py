"""Smart VoiceOver: expressive, pause-aware TTS planning and assembly.

Extracted from the Templateo video system as a standalone, provider-agnostic package.
"""
from . import alignment
from . import voice_delivery
from . import phone_alignment
from . import prosody
from . import delivery_style
from . import persona
from . import system_speech
from . import providers
from .assemble import assemble
from .ffmpeg import probe, run as ffmpeg_run, version as ffmpeg_version
from .models import (
    DeliveryStyle,
    Plan,
    Segment,
    SmartTTSRequest,
    SmartVoiceParameters,
    StyleSample,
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
from .prosody import neural_take, split_context
from .providers import (
    EDGE_VOICES,
    LANG_VOICES,
    NEURAL_PROFILES,
    EdgeTTSEngine,
    IndexTTS2Engine,
    WindowsEngine,
    edge_tts_status,
    edge_tts_synthesize,
    index_tts2_synthesize,
    indextts_status,
    language_voice,
    status,
    synthesize,
    windows_status,
    windows_synthesize,
)

__version__ = "0.2.3"

__all__ = [
    "__version__",
    "alignment", "delivery_style", "phone_alignment", "prosody", "providers",
    "system_speech", "voice_delivery", "persona",
    "assemble", "probe", "ffmpeg_run", "ffmpeg_version",
    "DeliveryStyle", "StyleSample",
    "Plan", "Segment", "SmartTTSRequest", "SmartVoiceParameters", "TTSRequest",
    "VoiceDirection", "VoiceEngineSettings", "VoicePlan", "VoicePlanRequest",
    "VoiceSegment", "VoiceoverDraft",
    "decide", "draft", "emotion_prompt", "normalize_reading", "smart_synthesize",
    "neural_take", "split_context",
    "EDGE_VOICES", "LANG_VOICES", "NEURAL_PROFILES",
    "EdgeTTSEngine", "IndexTTS2Engine", "WindowsEngine",
    "edge_tts_status", "edge_tts_synthesize", "index_tts2_synthesize",
    "indextts_status", "language_voice", "status", "synthesize",
    "windows_status", "windows_synthesize",
]
