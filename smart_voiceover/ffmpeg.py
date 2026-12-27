"""Minimal FFmpeg wrapper (uses imageio-ffmpeg if installed, otherwise system ffmpeg)."""
from __future__ import annotations

import re
import shutil
import subprocess
import uuid
from pathlib import Path

_DUR_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)")


def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        exe = shutil.which("ffmpeg")
        if not exe:
            raise RuntimeError("FFmpeg 不可用：请安装 imageio-ffmpeg 或系统 ffmpeg") from None
        return exe


def probe(path: str | Path) -> dict:
    """Return {duration, width, height} by parsing ffmpeg stderr (no ffprobe required)."""
    try:
        proc = subprocess.run(
            [ffmpeg_exe(), "-hide_banner", "-i", str(path)],
            capture_output=True, text=True, errors="ignore", timeout=30,
        )
        text = proc.stderr
    except Exception:
        return {"duration": None, "width": None, "height": None}

    duration = None
    match = _DUR_RE.search(text)
    if match:
        hours, minutes, seconds = match.groups()
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    return {"duration": duration, "width": None, "height": None}


def version() -> str:
    try:
        out = subprocess.run([ffmpeg_exe(), "-version"], capture_output=True, text=True,
                             errors="ignore")
        return out.stdout.splitlines()[0] if out.stdout else "ffmpeg"
    except Exception:
        return "ffmpeg (unknown)"


def run(args: list[str], timeout: int = 900) -> tuple[int, str]:
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-nostdin", *args],
        capture_output=True, text=True, errors="ignore", timeout=timeout,
    )
    return proc.returncode, (proc.stderr or "") + (proc.stdout or "")


def temp_name(suffix: str = ".wav") -> str:
    return f"tmp_{uuid.uuid4().hex[:10]}{suffix}"
