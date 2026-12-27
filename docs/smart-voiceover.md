# Smart VoiceOver 设计与能力边界

本模块从 Templateo 主系统抽取，定位为独立、可复用的智能口播规划与合成引擎。主系统可通过 `draft` / `decide` / `normalize_reading` / `emotion_prompt` / `assemble` 复用规划与拼接链路，也可通过 `smart_synthesize` 端到端调用。

## 使用方式

输入文案（1–12000 字），选择内容场景（`auto/product/explainer/story/news`）、表达方式与听众，生成分句方案。每句包含语调、重读词、轻读词、语速、停顿、气口及判断依据；可逐句修改、单句试听，或生成整段试听。规则规划保证逐字保真；可选语义模型只提出韵律方案，经过原文一致性与重读/轻读词校验后才生效，异常时退回规则规划并给出 `warnings`。

读音词典最多 30 项，按最长原词优先一次替换，避免替换结果被再次改写；所有读音在进入合成前统一校验。

## 接口

- `draft(text, tone, direction) -> VoicePlan`：确定性规则规划。
- `decide(text, direction, llm_call) -> VoicePlan`：语义模型规划与校验；`llm_call(system_prompt, user_prompt)` 返回 JSON 文本。
- `normalize_reading(text, pronunciations) -> str`：单次读音替换。
- `emotion_prompt(segment, direction) -> str`：生成交给 TTS 模型的情绪与韵律指令。
- `assemble(files, segments, output, breath_mode, tempo_factors)`：逐句 `atempo`、停顿与拼接，返回时长与句级时间戳。
- `synthesize(text, provider, out_path, ...)`：单句合成，IndexTTS2 优先、edge-tts 兜底。
- `smart_synthesize(text, engine, ...)`：规划、逐句合成与拼接的完整入口。

约束：最多 96 个分句，每句最多 200 字，全篇最多 12000 字；`speed` 0.75–1.3，`pause_ms` 0–600；`breath=true` 时建议 `pause_ms >= 150`。

## 能力边界

分句、语速和停顿是实际执行的控制。本地主仓库引擎缺少逐句语速参数时使用 FFmpeg `atempo` 保持音高变速；独立模块（如 IndexTTS2 / 模型服务）已处理语速时不重复变速。句尾语调和语义重音是交给支持情绪的模型解释的表达指导，不能宣称为逐音素强制控制。返回的 `actual_providers` 与 `warnings` 会提示实际引擎及回退情况。

默认使用模型表达和停顿形成自然气口，不额外覆盖语音。可选“合成轻气息”是短噪声包络，不是真人吸气录音；必须试听选择是否保留。真实音色、连读、词内韵律及语义情感的最终听感依赖 TTS 模型，需要已安装且可运行的 IndexTTS2 或 edge-tts 进行人工听评。

智能模式按实际合成时长排布，若传入固定总时长会返回未强制压缩的提示。长稿逐句串行合成，耗时受引擎与硬件影响，当前接口为同步请求。

## 回归入口

```bash
python -m pytest -q
```

覆盖：原文保真、模型异常回退、读音词典单次替换、输入边界、重读/轻读冲突校验、引擎参数与回退、真实 WAV 拼接、变速与气息模式，以及端到端流水线。此类测试不等同于浏览器视觉验收或真实模型听评。
