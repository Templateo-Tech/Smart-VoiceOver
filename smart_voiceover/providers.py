"""TTS provider adapters: local IndexTTS2 (cloning / emotion / duration), edge-tts and Windows.

No model weights, vendor source or reference audio are bundled. IndexTTS2 is loaded from
an external installation pointed to by ``index_tts_home`` or ``INDEXTTS_HOME``; its
distributions remain governed by their own upstream licenses. ``edge-tts`` sends text to
Microsoft's online speech service; ``windows`` uses the installed OS Chinese language pack.
"""
from __future__ import annotations

import importlib.util
import os
import re
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Protocol

from . import alignment, ffmpeg as ff, phone_alignment

EDGE_VOICES = {
    "女声·晓晓": "zh-CN-XiaoxiaoNeural",
    "男声·云希": "zh-CN-YunxiNeural",
    "女声·晓伊": "zh-CN-XiaoyiNeural",
    "男声·云健": "zh-CN-YunjianNeural",
    "女声·晓墨": "zh-CN-XiaomoNeural",
}
DEFAULT_EDGE_VOICE = "zh-CN-XiaoxiaoNeural"
LANG_VOICES = {
    "EN": ("en-US-JennyNeural", "en-US-GuyNeural"),
    "JA": ("ja-JP-NanamiNeural", "ja-JP-KeitaNeural"),
    "ES": ("es-ES-ElviraNeural", "es-ES-AlvaroNeural"),
    "AR": ("ar-SA-ZariyahNeural", "ar-SA-HamedNeural"),
}
NEURAL_PROFILES = {
    "male_normal": ("zh-CN-YunxiNeural", 1.12, "+0Hz"),
    "female_normal": ("zh-CN-XiaoxiaoNeural", 1.12, "+0Hz"),
    "male_professional": ("zh-CN-YunjianNeural", 1.08, "-2Hz"),
    "female_cute": ("zh-CN-XiaoyiNeural", 1.16, "+4Hz"),
}

_LOCK = threading.Lock()
_MODEL = None
_MODEL_ERR = ""


class TTSEngine(Protocol):
    """Minimal interface for plugging any custom TTS engine into :mod:`smart_voiceover.pipeline`."""

    supports_speed: bool
    supports_emotion: bool

    def synthesize(self, text: str, *, out_wav: str, emotion: str | None = None,
                   speed: float = 1.0, voice: str | None = None,
                   ref_audio: str | None = None, target_duration: float | None = None,
                   **kwargs) -> dict: ...


def language_voice(lang: str | None, voice: str | None = None) -> str | None:
    """Resolve a role name to a native voice ID for non-Chinese languages."""
    pair = LANG_VOICES.get((lang or "ZH").upper())
    if not pair:
        return voice
    if voice and voice.startswith((lang or "ZH").lower() + "-"):
        return voice
    return pair[int(voice in ("male_normal", "male_professional", "男声·云希", "男声·云健"))]


def _default_home() -> Path:
    return Path(os.environ.get("INDEXTTS_HOME", "indexTTS2-main")).expanduser().resolve()


def _wav_duration(path: str) -> float | None:
    try:
        with wave.open(path, "rb") as w:
            return round(w.getnframes() / max(1, w.getframerate()), 3)
    except Exception:
        return ff.probe(path).get("duration")


def _timestamps(wav_path: str, text: str) -> list[dict]:
    try:
        res = alignment.align_segment(text, wav_path, 0.0, _wav_duration(wav_path) or 0.0)
        return [{"char": c.get("c"), "start": c.get("s"), "end": c.get("e")}
                for c in (res.get("chars") or [])]
    except Exception:
        return []


def windows_status() -> dict:
    """Check whether an installed Windows Chinese speech pack is usable."""
    try:
        from . import system_speech
        installed = list(system_speech.voices())
    except Exception:
        installed = []
    return {"available": bool(installed), "voices": installed}


def alignment_status() -> dict:
    """Check whether the optional local Mandarin CTC phoneme alignment model is ready."""
    return phone_alignment.status()


def indextts_status(index_tts_home: str | Path | None = None,
                    checkpoint_dir: str | Path | None = None) -> dict:
    """Check whether IndexTTS2 code, 2.x weights and runtime dependencies are ready."""
    home = Path(index_tts_home).expanduser().resolve() if index_tts_home else _default_home()
    ckpt = Path(checkpoint_dir).expanduser().resolve() if checkpoint_dir else home / "checkpoints"
    code_ok = (home / "indextts" / "infer_indextts2.py").exists()
    try:
        source = (ckpt / "config.yaml").read_text(encoding="utf-8")
    except OSError:
        source = ""
    paths = dict(re.findall(r"(?m)^([a-z0-9_]+):[ \t]*['\"]?([^\s'\"#]+)", source))
    required = ("gpt_checkpoint", "s2mel_checkpoint", "w2v_stat", "emo_matrix", "qwen_emo_path")
    ckpt_ok = all(paths.get(k) and (ckpt / paths[k]).exists() for k in required)
    missing = [name for name in ("librosa", "sentencepiece", "torchaudio", "transformers",
                                 "omegaconf", "modelscope", "textstat", "torch")
               if importlib.util.find_spec(name) is None]
    ready = bool(_MODEL is not None or (code_ok and ckpt_ok and not missing and not _MODEL_ERR))
    return {
        "available": ready, "dependencies_ready": not missing,
        "code_ready": code_ok, "weights_ready": ckpt_ok,
        "loaded": _MODEL is not None, "model_dir": str(ckpt),
        "hint": "" if ready else "IndexTTS2 未就绪，请检查 2.x 权重、情绪模型和运行依赖",
    }


def edge_tts_status() -> dict:
    """Check whether the free edge-tts package is installed."""
    try:
        import edge_tts  # noqa: F401
        return {"available": True, "voices": EDGE_VOICES, "profiles": list(NEURAL_PROFILES),
                "note": "微软 Edge 神经语音，免费无需密钥；不支持克隆/情绪复刻"}
    except Exception as exc:
        return {"available": False,
                "hint": f"edge-tts 未安装（{type(exc).__name__}）：pip install edge-tts（免费）"}


def status(index_tts_home: str | Path | None = None,
           checkpoint_dir: str | Path | None = None) -> dict:
    idx = indextts_status(index_tts_home, checkpoint_dir)
    edge = edge_tts_status()
    win = windows_status()
    ph = alignment_status()
    chain = []
    if idx["available"]:
        chain.append("IndexTTS2（克隆/情绪/定长）")
    if edge["available"]:
        chain.append("edge-tts（免费兜底）")
    if win["available"]:
        chain.append("Windows 本机中文语音")
    degraded = []
    if not idx["available"]:
        degraded.append("IndexTTS 2.5：权重/依赖未就绪，已停用音色克隆与情绪复刻，回退免费/本机引擎")
    if not ph["available"]:
        degraded.append("中文神经网络音素对齐模型：未就绪，已退回音节核/声学估计")
    return {
        "available": bool(chain), "chain": chain, "degraded": degraded,
        "indextts2": idx, "edge_tts": edge, "windows": win,
        "phoneme_alignment": ph,
        "hint": "" if chain else "TTS 不可用：pip install edge-tts（免费）或部署 IndexTTS2 权重",
    }


def _load_model(index_tts_home: Path, checkpoint_dir: Path):
    global _MODEL, _MODEL_ERR
    with _LOCK:
        if _MODEL is not None:
            return _MODEL
        if _MODEL_ERR:
            raise RuntimeError(_MODEL_ERR)
        try:
            home = str(index_tts_home)
            if home not in sys.path:
                sys.path.insert(0, home)
            from indextts.infer_indextts2 import IndexTTS2  # noqa: PLC0415
            _MODEL = IndexTTS2(
                cfg_path=str(checkpoint_dir / "config.yaml"),
                model_dir=str(checkpoint_dir),
                is_fp16=False, use_cuda_kernel=False,
            )
            return _MODEL
        except Exception as exc:
            _MODEL_ERR = f"IndexTTS2 加载失败：{type(exc).__name__}: {exc}"
            raise RuntimeError(_MODEL_ERR) from exc


def index_tts2_synthesize(text: str, out_wav: str, *, ref_audio: str,
                          target_duration: float | None = None,
                          emotion: str | None = None, emotion_audio: str | None = None,
                          index_tts_home: str | Path | None = None,
                          checkpoint_dir: str | Path | None = None) -> dict:
    """Run local IndexTTS2 inference with optional cloning, emotion and fixed duration."""
    t0 = time.time()
    home = Path(index_tts_home).expanduser().resolve() if index_tts_home else _default_home()
    ckpt = Path(checkpoint_dir).expanduser().resolve() if checkpoint_dir else home / "checkpoints"
    model = _load_model(home, ckpt)
    kwargs: dict = {}
    if target_duration and target_duration > 0.2:
        kwargs["use_speed"] = True
        kwargs["target_dur"] = float(target_duration)
    if emotion_audio:
        kwargs["emo_audio_prompt"] = emotion_audio
    elif (emotion or "").strip():
        kwargs["use_emo_text"] = True
        kwargs["emo_text"] = emotion.strip()
    with _LOCK:  # torch forward is not thread-safe
        model.infer(spk_audio_prompt=ref_audio, text=text,
                    output_path=out_wav, verbose=False, **kwargs)
    actual = _wav_duration(out_wav) or 0.0
    err = abs(actual - target_duration) if target_duration else None
    return {
        "ok": True, "provider": "indextts2", "path": out_wav,
        "actual_duration": actual, "target_duration": target_duration,
        "duration_error_ms": round(err * 1000, 1) if err is not None else None,
        "emotion": emotion, "cloned_from_ref": True,
        "timestamps": _timestamps(out_wav, text),
        "seconds": round(time.time() - t0, 1),
        "supports_speed": True, "supports_emotion": True,
    }


def edge_tts_synthesize(text: str, out_wav: str, *, voice: str | None = None,
                        target_duration: float | None = None,
                        speed: float = 1.0, word_only: bool = False) -> dict:
    """Synthesize via free edge-tts; returns WordBoundary cues for prosody alignment."""
    try:
        import asyncio
        import edge_tts
    except Exception as exc:
        return {"ok": False, "provider": "edge-tts",
                "reason": f"edge-tts 未安装：pip install edge-tts（{type(exc).__name__}）"}

    voice_id = EDGE_VOICES.get(voice or "", voice) or DEFAULT_EDGE_VOICE
    voice_id, pace, pitch = NEURAL_PROFILES.get(voice or "", (voice_id, 1., "+0Hz"))
    pct = int(round((max(.5, min(2., speed * pace)) - 1) * 100))
    if target_duration and target_duration > 0.5:
        # Rough estimate: ~4.2 Chinese characters per second at neutral rate.
        est = max(1.0, len(text) / 4.2)
        pct = int(max(-50, min(100, (est / target_duration - 1) * 100)))
    rate = f"{'+' if pct >= 0 else ''}{pct}%"

    t0 = time.time()
    tmp_mp3 = str(out_wav) + ".edge.mp3"
    cues: list[dict] = []
    try:
        async def _run():
            tts = edge_tts.Communicate(text, voice_id, rate=rate, pitch=pitch,
                                       boundary="WordBoundary")
            with open(tmp_mp3, "wb") as stream:
                async for chunk in tts.stream():
                    if chunk["type"] == "audio":
                        stream.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        cues.append({"word": chunk["text"], "start": chunk["offset"] / 1e7,
                                     "end": (chunk["offset"] + chunk["duration"]) / 1e7})

        async def bounded():
            await asyncio.wait_for(_run(), timeout=max(25, len(text)))

        asyncio.run(bounded())
    except Exception as exc:
        Path(tmp_mp3).unlink(missing_ok=True)
        return {"ok": False, "provider": "edge-tts",
                "reason": f"edge-tts 合成失败：{type(exc).__name__}: {exc}"}

    code, lg = ff.run(["-y", "-i", tmp_mp3, "-ar", "24000", "-ac", "1", out_wav], timeout=300)
    Path(tmp_mp3).unlink(missing_ok=True)
    if code != 0:
        return {"ok": False, "provider": "edge-tts",
                "reason": f"转 wav 失败: {lg[-120:]}"}

    actual = _wav_duration(out_wav) or 0.0
    err = abs(actual - target_duration) if target_duration else None
    return {
        "ok": True, "provider": "edge-tts", "path": out_wav,
        "actual_duration": actual, "target_duration": target_duration,
        "duration_error_ms": round(err * 1000, 1) if err is not None else None,
        "emotion": None, "cloned_from_ref": False,
        "voice": voice_id, "rate": rate, "pitch": pitch,
        "seconds": round(time.time() - t0, 1),
        "word_times": cues, "timestamps": [] if word_only else _timestamps(out_wav, text),
        "tempo_applied": True,
        "supports_speed": False, "supports_emotion": False,
        "note": "免费神经语音（不支持克隆/情绪复刻）",
    }


def windows_synthesize(text: str, out_wav: str, *, voice: str | None = None,
                       speed: float = 1.0, segment=None, expression: float = 1.0) -> dict:
    """Synthesize via the installed Windows Chinese speech pack (offline, no API key)."""
    from . import system_speech
    result = system_speech.synthesize(text, out_wav, voice=voice, speed=speed,
                                      segment=segment, expression=expression)
    if not result.get("ok"):
        return result
    duration = result.get("actual_duration") or _wav_duration(out_wav)
    word_times = system_speech._word_times(result.get("timestamps") or [], duration)
    result.update({"provider": "windows", "path": out_wav, "word_times": word_times,
                   "supports_speed": False, "supports_emotion": False})
    return result


def synthesize(text: str, *, provider: str = "auto", out_path: str,
               ref_audio: str | None = None, voice: str | None = None,
               target_duration: float | None = None, emotion: str | None = None,
               emotion_audio: str | None = None, speed: float = 1.0,
               index_tts_home: str | Path | None = None,
               checkpoint_dir: str | Path | None = None,
               fallback: bool = True, segment=None, expression: float = 1.0) -> dict:
    """Synthesize one phrase: IndexTTS2 first when ready, edge-tts/Windows as fallback."""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "reason": "文本为空"}
    if provider == "windows":
        # Explicit offline selection must never silently upload the script to edge-tts.
        return windows_synthesize(text, out_path, voice=voice, speed=speed,
                                  segment=segment, expression=expression)

    idx = indextts_status(index_tts_home, checkpoint_dir)
    want_index = provider in ("indextts2", "indextts25") or (
        provider == "auto" and idx["available"] and ref_audio and Path(ref_audio).exists())
    if want_index:
        if not (ref_audio and Path(ref_audio).exists()):
            if not fallback:
                return {"ok": False, "provider": "indextts2", "reason": "未提供克隆参考音频"}
            fb = edge_tts_synthesize(text, out_path, voice=voice,
                                     target_duration=target_duration, speed=speed)
            if fb.get("ok"):
                fb["fallback_reason"] = "未提供克隆参考音频"
            return fb
        try:
            return index_tts2_synthesize(text, out_path, ref_audio=ref_audio,
                                         target_duration=target_duration, emotion=emotion,
                                         emotion_audio=emotion_audio,
                                         index_tts_home=index_tts_home,
                                         checkpoint_dir=checkpoint_dir)
        except Exception as exc:
            if not fallback:
                return {"ok": False, "provider": "indextts2",
                        "reason": f"IndexTTS2 失败：{type(exc).__name__}: {exc}"}
            fb = edge_tts_synthesize(text, out_path, voice=voice,
                                     target_duration=target_duration, speed=speed)
            if fb.get("ok"):
                fb["fallback_reason"] = f"IndexTTS2 失败：{type(exc).__name__}"
                return fb
            return {"ok": False,
                    "reason": f"IndexTTS2 失败（{exc}）且 edge-tts 不可用（{fb.get('reason')}）"}

    fb = edge_tts_synthesize(text, out_path, voice=voice,
                             target_duration=target_duration, speed=speed)
    if fb.get("ok") and provider == "auto" and not idx["available"]:
        fb["fallback_reason"] = "IndexTTS2 未就绪"
    if not fb.get("ok") and fallback:
        win = windows_synthesize(text, out_path, voice=voice, speed=speed,
                                 segment=segment, expression=expression)
        if win.get("ok"):
            win["fallback_reason"] = fb.get("reason")
            return win
    return fb


class EdgeTTSEngine:
    """Adapter implementing :class:`TTSEngine` for edge-tts."""

    supports_speed = False  # tempo is applied deterministically by FFmpeg atempo
    supports_emotion = False

    def __init__(self, voice: str | None = None):
        self.voice = voice

    def synthesize(self, text: str, *, out_wav: str, emotion: str | None = None,
                   speed: float = 1.0, voice: str | None = None,
                   ref_audio: str | None = None, target_duration: float | None = None,
                   **kwargs) -> dict:
        return edge_tts_synthesize(text, out_wav, voice=voice or self.voice,
                                   target_duration=target_duration, speed=speed)


class IndexTTS2Engine:
    """Adapter implementing :class:`TTSEngine` for a local IndexTTS2 installation."""

    supports_speed = False  # IndexTTS2 has no direct rate parameter; atempo handles speed
    supports_emotion = True

    def __init__(self, ref_audio: str, index_tts_home: str | Path | None = None,
                 checkpoint_dir: str | Path | None = None,
                 emotion_audio: str | None = None):
        self.ref_audio = ref_audio
        self.index_tts_home = index_tts_home
        self.checkpoint_dir = checkpoint_dir
        self.emotion_audio = emotion_audio

    def synthesize(self, text: str, *, out_wav: str, emotion: str | None = None,
                   speed: float = 1.0, voice: str | None = None,
                   ref_audio: str | None = None, target_duration: float | None = None,
                   **kwargs) -> dict:
        return index_tts2_synthesize(text, out_wav, ref_audio=ref_audio or self.ref_audio,
                                     target_duration=target_duration, emotion=emotion,
                                     emotion_audio=self.emotion_audio,
                                     index_tts_home=self.index_tts_home,
                                     checkpoint_dir=self.checkpoint_dir)


class WindowsEngine:
    """Adapter implementing :class:`TTSEngine` for the Windows Chinese speech pack."""

    supports_speed = False
    supports_emotion = True

    def __init__(self, voice: str | None = None):
        self.voice = voice

    def synthesize(self, text: str, *, out_wav: str, emotion: str | None = None,
                   speed: float = 1.0, voice: str | None = None,
                   ref_audio: str | None = None, target_duration: float | None = None,
                   **kwargs) -> dict:
        return windows_synthesize(text, out_wav, voice=voice or self.voice,
                                  speed=speed, segment=kwargs.get("segment"),
                                  expression=kwargs.get("expression", 1.0))
