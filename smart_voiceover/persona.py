"""Role-level delivery personas and discourse-level expression arc.

Four roles are distinguished not only by timbre, but also by pacing, pause
budget, breath propensity, contour gain and a smooth opening→closing energy
arc. All parameters are bounded and keep the authored text verbatim.
"""
from __future__ import annotations

import math
from collections import Counter

PERSONAS = {
    "female_cute": {
        "label": "女声 · 可爱",
        "voice": "zh-CN-XiaoyiNeural",
        "win_voice": "Microsoft Yaoyao",
        "pace": 1.16, "pitch": "+4Hz", "win_pitch": 1.0,
        "break_scale": .88, "contour_gain": 1.28, "emphasis_gain": 1.18,
        "breath_bias": -1, "arc": (1.04, 1.02, .99, 1.06),
        "style": "灵动轻盈，句尾略上扬，问句更活泼，停顿短而跳跃",
    },
    "male_professional": {
        "label": "男声 · 专业",
        "voice": "zh-CN-YunjianNeural",
        "win_voice": "Microsoft Kangkang",
        "pace": 1.08, "pitch": "-2Hz", "win_pitch": -1.2,
        "break_scale": 1.22, "contour_gain": .78, "emphasis_gain": 1.06,
        "breath_bias": 1, "arc": (.98, 1.02, 1.06, .94),
        "style": "沉稳可信，关键数据与结论放慢，停顿更充分，收束明确",
    },
    "female_normal": {
        "label": "女声 · 普通",
        "voice": "zh-CN-XiaoxiaoNeural",
        "win_voice": "Microsoft Huihui",
        "pace": 1.12, "pitch": "+0Hz", "win_pitch": 0,
        "break_scale": 1., "contour_gain": 1., "emphasis_gain": 1.,
        "breath_bias": 0, "arc": (1.01, 1., 1.01, .98),
        "style": "自然叙述，语速随语义轻微收放，句间留呼吸",
    },
    "male_normal": {
        "label": "男声 · 普通",
        "voice": "zh-CN-YunxiNeural",
        "win_voice": "Microsoft Kangkang",
        "pace": 1.12, "pitch": "+0Hz", "win_pitch": 0,
        "break_scale": 1., "contour_gain": .94, "emphasis_gain": .98,
        "breath_bias": 0, "arc": (1., 1.01, 1., .98),
        "style": "自然叙述，语速平稳，句尾平实收束",
    },
}

_ALIASES = {}
for _key, _profile in PERSONAS.items():
    for _name in (_key, _profile["label"], _profile["voice"]):
        _ALIASES.setdefault(_name.casefold(), _key)
# Shared Windows voices (e.g. Kangkang) cannot uniquely identify a role.
_WIN_COUNTS = Counter(p["win_voice"].casefold() for p in PERSONAS.values())
for _key, _profile in PERSONAS.items():
    if _WIN_COUNTS[_profile["win_voice"].casefold()] == 1:
        _ALIASES.setdefault(_profile["win_voice"].casefold(), _key)


def resolve(voice):
    """Resolve a role key, Chinese label or voice ID to its persona dict."""
    if not voice:
        return None
    key = _ALIASES.get(str(voice).strip().casefold())
    return PERSONAS.get(key) if key else None


def arc(voice, index: int, count: int) -> float:
    """Opening→closing energy coefficient, linearly interpolated over quarters."""
    profile = resolve(voice)
    if profile is None or count <= 1:
        return 1.
    points = profile["arc"]
    position = min(3., max(0., index / max(1, count - 1) * 3))
    low = int(math.floor(position))
    high = min(3, low + 1)
    frac = position - low
    return round(points[low] * (1 - frac) + points[high] * frac, 4)


def apply(plan, voice, expression: float = 1.):
    """Modulate a rule-generated plan for a role without changing its wording."""
    profile = resolve(voice)
    if profile is None or plan.planner != "rule" or not plan.segments:
        return plan
    count = len(plan.segments)
    strength = max(0., min(1.5, float(expression)))
    for i, seg in enumerate(plan.segments):
        energy = arc(voice, i, count)
        role_speed = 1 + (energy - 1) * (.55 + .2 * strength)
        seg.speed = round(min(1.3, max(.75, seg.speed * role_speed)), 3)
        # Contour and pause respond to the same arc: lift at opening, settle at close.
        pause_factor = profile["break_scale"] * (1 + (energy - 1) * .75)
        pause_ms = round(min(600, max(0, seg.pause_ms * pause_factor)))
        if seg.intonation == "rise" and profile["contour_gain"] > 1:
            seg.speed = round(min(1.3, seg.speed * (1 + .02 * (profile["contour_gain"] - 1) * strength)), 3)
        if seg.breath and pause_ms < 150:
            pause_ms = 150
        if profile["breath_bias"] > 0 and i + 1 < count and not seg.breath and pause_ms >= 260:
            seg.breath = True
            pause_ms = max(pause_ms, 150)
        seg.pause_ms = pause_ms
    return plan


def assemble_options(voice, expression: float = 1., pause_scale: float = 1.,
                     breath_gain: float = .65) -> dict:
    """Role-aware post-processing parameters, kept inside the public bounds."""
    profile = resolve(voice)
    if profile is None:
        return {"expression": expression, "pause_scale": pause_scale,
                "breath_gain": breath_gain, "persona": None}
    return {
        "expression": round(min(1.5, max(0., expression * profile["emphasis_gain"])), 3),
        "pause_scale": round(min(1.5, max(.5, pause_scale * (1 + (profile["break_scale"] - 1) * .5))), 3),
        "breath_gain": round(min(1.5, max(0., breath_gain * (1 + .12 * profile["breath_bias"]))), 3),
        "persona": resolve(voice)["label"],
    }
