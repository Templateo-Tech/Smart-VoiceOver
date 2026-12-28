import json

import pytest

from smart_voiceover import (VoiceDirection, VoiceSegment, decide, draft,
                             emotion_prompt, normalize_reading)


def test_exclamation_and_long_sentence():
    plan = draft("今天真是个好天气！")
    assert plan.planner == "rule"
    assert plan.segments[0].emotion.endswith("上扬")
    assert plan.segments[0].pause_ms < 200
    long = ("我们这次推出的 B2B AI 视频剪辑平台，主要解决企业内容团队在批量生产短视频时遇到的效率瓶颈，"
            "支持多平台适配、品牌一致性校验和团队协作审批，帮助市场团队在不增加人手的情况下把视频产能提升到原来的三倍以上。")
    plan = draft(long)
    assert len(plan.segments) >= 3
    assert any(s.pause_ms >= 180 for s in plan.segments[:-1])
    assert normalize_reading("B2B AI 视频", {"B2B": "企业对企业", "AI": "人工智能"}) == "企业对企业 人工智能 视频"


def test_rule_plan_handles_long_text_and_cautious_exclamation():
    plan = draft("千万不要靠近危险区域！")
    assert plan.planner == "rule"
    assert plan.segments[0].intonation == "fall"
    assert plan.segments[0].speed < 1
    assert "轻快" not in plan.segments[0].emotion
    text = ("We explain the production workflow with a consistent brand voice and natural emphasis. " * 35).strip()
    long = draft(text)
    assert "".join(s.text for s in long.segments) == text
    assert all(len(s.text) <= 200 for s in long.segments)
    assert len(long.segments) > 24


def test_reading_dictionary_does_not_cascade():
    assert normalize_reading("AI A", {"AI": "A", "A": "甲"}) == "A 甲"
    with pytest.raises(ValueError):
        normalize_reading("AI", {"AI": 123})
    with pytest.raises(ValueError):
        normalize_reading("AI", {"A" * 33: "甲"})


def test_invalid_emphasis_and_conflicts_are_rejected():
    with pytest.raises(ValueError):
        VoiceSegment(text="今天真是个好天气！", emphasis=["下雨"])
    with pytest.raises(ValueError):
        VoiceSegment(text="好天气", emotion="平静", emphasis=["天气"], weak=["天气"])


def test_direction_and_emotion_prompt():
    direction = VoiceDirection(scenario="news", tone="客观", audience="行业观众")
    plan = draft("本季度产能提升 30%。", direction=direction)
    prompt = emotion_prompt(plan.segments[0], direction)
    assert "客观" in prompt and "行业观众" in prompt
    assert "30%" in prompt or "重读" in prompt


def test_model_plan_must_preserve_text_and_emphasis():
    text = "今天真是个好天气！"
    call = lambda *_: json.dumps({
        "segments": [{"text": text, "emotion": "轻快", "speed": 0.95, "pause_ms": 90,
                      "emphasis": ["好天气"], "weak": ["个"]}],
    }, ensure_ascii=False)
    plan = decide(text, llm_call=call)
    assert plan.planner == "model"
    assert plan.segments[0].emphasis == ["好天气"]
    altered = lambda *_: json.dumps({"segments": [{"text": "天气很好。"}]}, ensure_ascii=False)
    assert decide(text, llm_call=altered).planner == "rule"


def test_model_outage_and_altered_word_spacing_are_reported():
    def fail(*args, **kwargs):
        raise TimeoutError("offline")

    plan = decide("Hello world!", llm_call=fail)
    assert plan.planner == "rule" and plan.warnings
    altered = lambda *_: json.dumps({"segments": [{"text": "Helloworld!"}]})
    fallback = decide("Hello world!", llm_call=altered)
    assert fallback.segments[0].text == "Hello world!"
    assert fallback.warnings


def test_decide_forwards_max_tokens_to_supporting_callable():
    seen = {}

    def call(system_prompt, user_prompt, *, max_tokens=None):
        seen["max_tokens"] = max_tokens
        return '{"segments":[{"text":"你好。"}]}'

    plan = decide("你好。", llm_call=call, max_tokens=4321)
    assert plan.planner == "model" and seen["max_tokens"] == 4321


def test_input_bounds():
    with pytest.raises(ValueError):
        draft("")
    with pytest.raises(ValueError):
        draft("字" * 12001)
    with pytest.raises(ValueError):
        draft("字，" * 100)
