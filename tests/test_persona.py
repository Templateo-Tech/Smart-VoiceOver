import pytest

from smart_voiceover import persona, providers, system_speech
from smart_voiceover.models import VoicePlan
from smart_voiceover.planner import decide, draft

TEXT = "大家好，欢迎来到 Templateo 智能口播演示。同一句话，换一种声音和语气，表达的感觉就完全不一样？"


@pytest.mark.parametrize("key", list(persona.PERSONAS))
def test_persona_resolution_accepts_key_label_and_voice_ids(key):
    p = persona.PERSONAS[key]
    names = [key, p["label"], p["voice"], p["label"].lower()]
    if list(persona.PERSONAS.values()).count(p["win_voice"]) == 1:
        names.append(p["win_voice"])
    for name in names:
        assert persona.resolve(name) is persona.resolve(key)
    assert persona.resolve("Microsoft Kangkang") is None  # shared voice cannot identify a role


def test_persona_profiles_stay_aligned_with_engine_profiles():
    for key, p in persona.PERSONAS.items():
        assert providers.NEURAL_PROFILES[key] == (p["voice"], p["pace"], p["pitch"])
        assert system_speech.PROFILES[key]["voice"] == p["win_voice"]
        assert system_speech.PROFILES[key]["pace"] == p["pace"]


def test_discourse_arc_is_smooth_and_bounded():
    for key in persona.PERSONAS:
        assert persona.arc(key, 0, 1) == 1.
        values = [persona.arc(key, i, 12) for i in range(12)]
        assert all(.85 <= v <= 1.2 for v in values)
        assert all(abs(values[i + 1] - values[i]) < .1 for i in range(len(values) - 1))
        assert values[0] == pytest.approx(persona.PERSONAS[key]["arc"][0], abs=1e-4)
        assert values[-1] == pytest.approx(persona.PERSONAS[key]["arc"][-1], abs=1e-4)


def test_draft_and_decide_apply_persona_without_rewriting():
    for key in persona.PERSONAS:
        plan = draft(TEXT, voice=key)
        assert "".join(s.text for s in plan.segments) == TEXT
        assert decide(TEXT, voice=key).model_dump() == plan.model_dump()
        for s in plan.segments:
            assert .75 <= s.speed <= 1.3
            assert 0 <= s.pause_ms <= 600
            if s.breath:
                assert s.pause_ms >= 150


def test_roles_diverge_in_pause_budget_and_tempo():
    cute = draft(TEXT, voice="female_cute")
    pro = draft(TEXT, voice="male_professional")
    assert sum(s.pause_ms for s in cute.segments) < sum(s.pause_ms for s in pro.segments)
    assert [s.speed for s in cute.segments] != [s.speed for s in pro.segments]


def test_apply_ignores_unknown_voice_and_authored_plans():
    base = draft(TEXT)
    unknown = draft(TEXT, voice="unknown")
    assert [s.model_dump() for s in base.segments] == [s.model_dump() for s in unknown.segments]
    authored = VoicePlan(segments=[s.model_copy() for s in base.segments], planner="manual")
    before = [s.model_dump() for s in authored.segments]
    persona.apply(authored, "female_cute")
    assert [s.model_dump() for s in authored.segments] == before


def test_assemble_options_respect_bounds():
    assert persona.assemble_options("unknown", 1, 1, .65) == {
        "expression": 1, "pause_scale": 1, "breath_gain": .65, "persona": None}
    cute = persona.assemble_options("female_cute", 1.5, 1.5, 1.5)
    assert cute["expression"] <= 1.5 and cute["pause_scale"] <= 1.5
    assert persona.assemble_options("male_professional")["pause_scale"] > persona.assemble_options("female_cute")["pause_scale"]
