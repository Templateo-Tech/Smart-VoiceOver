"""Windows desktop bridge. Pass only JSON data to a fixed WinRT invocation."""
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess

# Use the installed Chinese language pack. No COM registration, profiles or
# policy changes. User text is XML-escaped before SSML construction.
_SPEAK = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
$kind = [Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]
$voices = @($kind::AllVoices | Where-Object Language -eq 'zh-CN')
if ($request.list) {
  ConvertTo-Json -Compress -InputObject @($voices | ForEach-Object DisplayName)
  exit 0
}
$voice = $voices | Where-Object DisplayName -eq $request.voice | Select-Object -First 1
if (!$voice) { throw 'Missing Mandarin speech pack' }
$engine = $kind::new()
$engine.Voice = $voice
$engine.Options.IncludeWordBoundaryMetadata = $true
$streamType = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Length -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0].MakeGenericMethod($streamType)
$results = foreach ($item in $request.items) {
  $engine.Options.SpeakingRate = [double]$item.rate
  $operation = if ($item.ssml) { $engine.SynthesizeSsmlToStreamAsync([string]$item.ssml) } else { $engine.SynthesizeTextToStreamAsync([string]$item.text) }
  $task = $asTask.Invoke($null, @($operation))
  $stream = $task.GetAwaiter().GetResult()
  try {
    $cues = foreach ($track in $stream.TimedMetadataTracks) {
      foreach ($cue in $track.Cues) {
        @{word=$cue.Text; start=$cue.StartTime.TotalSeconds}
      }
    }
    $file = [IO.File]::Create($item.path)
    try { [IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($stream).CopyTo($file) }
    finally { $file.Dispose() }
    @{cues=@($cues)}
  } finally { $stream.Dispose() }
}
$engine.Dispose()
ConvertTo-Json -Depth 5 -Compress -InputObject @($results)
"""


def _run(data, timeout):
    executable = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    result = subprocess.run([str(executable), "-NonInteractive", "-NoProfile", "-Command", _SPEAK],
                            input=json.dumps(data, ensure_ascii=True).encode("ascii"),
                            capture_output=True, timeout=timeout, check=True,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    return json.loads(result.stdout.decode("utf-8-sig"))


@lru_cache(maxsize=1)
def voices() -> tuple[str, ...]:
    if os.name != "nt":
        return ()
    try:
        return tuple(_run({"list": True}, 10))
    except (OSError, subprocess.SubprocessError, ValueError):
        return ()


def render(items: list[tuple[str, str, float]], voice: str | None = None, ssml: list[str] | None = None) -> list[dict]:
    """Synthesize the whole take in one process, retaining input word times."""
    installed = voices()
    if not installed:
        raise ValueError("Windows 中文语音包不可用")
    if not voice:
        voice = next((v for v in installed if "Yaoyao" in v), installed[0])
    if voice not in installed:
        raise ValueError("所选系统音色未安装")
    if ssml is not None and len(ssml) != len(items):
        raise ValueError("SSML 数量与合成任务不一致")
    request = [{"text": text, "path": str(Path(path).resolve()),
                "rate": min(2., max(.5, float(speed)))}
               for text, path, speed in items]
    if ssml:
        for item, markup in zip(request, ssml):
            item["ssml"] = markup
    try:
        result = _run({"voice": voice, "items": request}, 25 + 8 * len(items))
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise ValueError("Windows 语音合成失败，请检查中文语音包") from error
    if len(result) != len(items):
        raise ValueError("Windows 返回的音频片段不完整")
    return [{"ok": True, "provider": "windows", "voice": voice, "timestamps": entry["cues"]}
            for entry in result]


PROFILES = {
    "male_normal": {"label": "普通男声", "voice": "Microsoft Kangkang", "pitch": 0, "pace": 1.12},
    "female_normal": {"label": "普通女声", "voice": "Microsoft Huihui", "pitch": 0, "pace": 1.13},
    "male_professional": {"label": "专业男声", "voice": "Microsoft Kangkang", "pitch": -1.2, "pace": 1.08},
    "female_cute": {"label": "可爱女声", "voice": "Microsoft Yaoyao", "pitch": 1.0, "pace": 1.16},
}


def markup(text, segment, profile, expression=1):
    """Bounded SSML control at exact text spans, with no pseudo-random jitter."""
    from xml.sax.saxutils import escape
    import re
    strength = max(0, min(1.5, float(expression)))
    focus = getattr(segment, "emphasis", []) if segment else []
    weak = getattr(segment, "weak", []) if segment else []
    contour = getattr(segment, "intonation", "auto")
    words = sorted(set(focus + weak), key=len, reverse=True)
    positions = []
    if words and strength:
        pattern = "|".join(re.escape(word) for word in words)
        for match in re.finditer(pattern, text):
            positions.append((match.start(), match.end(), match.group() in focus))
    result, cursor = [], 0
    for start, end, strong in positions:
        result.append(escape(text[cursor:start]))
        rate = -4 if strong else 4
        pitch = (1.0 if strong else -.25) * strength
        volume = 'loud' if strong else 'medium'
        result.append(f'<prosody rate="{rate:+d}%" pitch="{(2**(pitch/12)-1)*100:+.1f}%" volume="{volume}">{escape(text[start:end])}</prosody>')
        cursor = end
    result.append(escape(text[cursor:]))
    content = ''.join(result)
    # SSML pitch contour support varies by language pack. Sentence pitch is
    # a mild baseline lift; the final acoustic contour is applied to WAV later.
    pitch = profile["pitch"] + (0.35 * strength if contour == "rise" else 0)
    return ('<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="zh-CN">'
            f'<prosody pitch="{(2**(pitch/12)-1)*100:+.1f}%">{content}</prosody></speak>')


def _word_times(cues, duration):
    """Convert WinRT boundary cues into word intervals with an end time."""
    out = []
    for i, cue in enumerate(cues or []):
        word = cue.get("word")
        start = cue.get("start")
        if not word or not isinstance(start, (int, float)) or start < 0:
            continue
        end = cues[i + 1].get("start") if i + 1 < len(cues) else None
        if not isinstance(end, (int, float)) or end <= start:
            end = min(duration, start + .12) if duration else start + .12
        out.append({"word": word, "start": round(start, 3), "end": round(end, 3)})
    return out


def synthesize(text, out_path, voice=None, speed=1, segment=None, expression=1):
    from . import ffmpeg as ff
    profile = PROFILES.get(voice or "female_normal")
    if profile is None:
        return {"ok": False, "reason": "请选择已配置的普通男声、普通女声、专业男声或可爱女声"}
    try:
        result = render([(text, out_path, min(2., max(.5, speed * profile['pace'])))],
                        profile['voice'], [markup(text, segment, profile, expression)])[0]
        duration = ff.probe(out_path)["duration"]
        cues = result.get("timestamps") or []
        result.update(voice=voice or "female_normal", actual_duration=duration,
                      word_times=_word_times(cues, duration),
                      voice_base=profile['voice'], quality_tier="system", tempo_applied=True)
        return result
    except ValueError as error:
        return {"ok": False, "reason": str(error)}
