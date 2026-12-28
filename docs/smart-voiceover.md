# Smart VoiceOver 设计与能力边界

本模块从 Templateo 主系统抽取并保持独立、可复用的智能口播规划与合成引擎定位。主系统可通过 `draft` / `decide` / `normalize_reading` / `emotion_prompt` / `assemble` / `neural_take` 复用规划与拼接链路，也可通过 `smart_synthesize` 端到端调用。包内不含数据库、FastAPI 路由、账号、计费或素材存储实现。

## 使用方式

输入文案（1–12000 字），选择内容场景（`auto/product/explainer/story/news`）、表达方式与听众，生成分句方案。每句包含语调（`auto/rise/fall/level`）、重读词、轻读词、语速（`0.75–1.3`）、停顿（`0–600ms`）、气口及判断依据；可逐句修改、单句试听，或生成整段试听。规则规划保证逐字保真；可选语义模型只提出韵律方案，经过原文一致性、韵律词归属与气口停顿校验后才生效，异常时退回规则规划并给出 `warnings`。

读音词典最多 30 项（原词 ≤32 字、读法 ≤64 字），按最长原词优先一次替换，避免替换结果被再次改写。跨意群的表达力度由 `voice_delivery.contextualize` 延续：未收束的短分句继承前句语速并压缩停顿，转折词前补足停顿，长意群自动安排气口。

## 接口与参数

| 接口 | 关键参数 | 说明 |
| --- | --- | --- |
| `draft(text, tone="自然", direction=None)` | `VoiceDirection.scenario/tone/audience` | 确定性规则规划；按标点、转折词与意群切分，保护英文缩写（`Dr.`、`e.g.`、`U.S.`）与千分位数字，支持中/英/日/西/阿标点、反问与特指问句、风险提醒降速收束 |
| `decide(text, direction=None, *, tone, llm_call, max_tokens)` | `llm_call(system_prompt, user_prompt) -> str` | 语义模型规划；校验原文逐字一致、重读/轻读词属于本句、同一词不冲突、`breath=true` 时 `pause_ms>=150` |
| `normalize_reading(text, pronunciations)` | `dict[str, str]` | 单次最长匹配读音替换 |
| `emotion_prompt(segment, direction)` | `VoiceSegment`, `VoiceDirection` | 生成交给 TTS 模型的情绪、重读、轻读与句尾语调指令 |
| `assemble(files, segments, output, ...)` | `breath_mode`, `tempo_factors`, `expression`, `word_cues`, `pause_scale`, `breath_path`, `breath_gain`, `rhythm`, `lang` | 逐句 `atempo`、停顿、气口、重弱音与音高塑形、响度平衡和 WAV 拼接；返回 `duration`、`segments`（含 `review`/`aligned_words`/`start`/`end`）与 `warnings` |
| `neural_take(texts, segments, voice, speed, work)` / `split_context(...)` | 分句列表、词时间戳 | Edge 连贯取按词边界与低能量间隔切分；断点不可靠则逐句回退；仅对完整对齐词做重合成择优 |
| `delivery_style.measure / upload / apply / curve` | `DeliveryStyle`, `StyleSample`, `style_mix` | 从已授权干声提取节奏/停顿/轻重统计；最多 12 条样本按场景匹配中位数，输出起／中／收节奏曲线 |
| `system_speech.voices / render / markup / synthesize` | `items`, `voice`, `ssml`, `expression` | Windows WinRT 中文语音桥接；固定 PowerShell 脚本仅接收 JSON 数据，文本 XML 转义 |
| `synthesize(text, provider="auto", out_path=..., ...)` | `provider`, `voice`, `ref_audio`, `speed`, `target_duration`, `emotion`, `fallback` | 单句合成：IndexTTS2 优先、edge-tts/Windows 兜底；`fallback=False` 时严格返回失败 |
| `smart_synthesize(text, engine=None, ...)` | 同 `draft` + 引擎参数 + `breath_path` / `lang` | 完整入口，返回 `path`、`duration`、`segments`、`plan`、`actual_providers`、`warnings` |

约束：最多 96 个分句，每句最多 200 字，全篇最多 12000 字；`speed` 0.75–1.3，`pause_ms` 0–600，`tempo_factors` 0.5–2.0，`expression` 0–1.5，`pause_scale` 0.5–1.5，`breath_gain` 0–1.5；`breath=true` 时 `pause_ms` 至少 150ms。`breath_mode` 仅接受 `pause` / `synthetic` / `recorded`；`recorded` 需要提供 0.05–1 秒非静音吸气录音且由调用方负责授权。

## 能力边界

分句、语速、停顿、气口、对齐词重弱音与音高/节奏塑形是实际执行的控制。FFmpeg `atempo` 保持音高变速；`rubberband` 滤镜可用时按句尾 `rise/fall` 与重音词施加有限音高曲线，缺少时保留原调并输出警告。普通话音节核对齐（`alignment.py`）与可选 CTC 音素对齐（`phone_alignment.py`，需本地模型与 `MANDARIN_CTC_HOME`）只用于定位韵核，不隐式下载模型；未对齐的词不会按字符数猜测时间，保留原声并在 `unmatched_focus` 中提示。

句尾语调与语义重音同时也是交给支持情绪的模型解释的表达指导，不能宣称为逐音素强制控制。返回的 `actual_providers` 与 `warnings` 会提示实际引擎及回退情况。默认使用模型表达和停顿形成自然气口，不额外覆盖语音；`synthetic` 是带限噪声包络，不是真人吸气录音；`recorded` 使用用户提供的吸气录音。真实音色、连读、词内韵律及语义情感的最终听感依赖 TTS 模型，需安装可用引擎后人工听评。

智能模式按实际合成时长排布，若传入 `target_duration` 会返回未强制压缩的提示。长稿逐句串行合成，耗时受引擎与硬件影响，当前接口为同步请求。

## 外部 AI 调用说明

- **edge-tts**：会将分句文本（含读音词典替换后的文本）发送至微软在线语音服务；不上传参考录音，结果以 `WordBoundary` 词时间戳辅助对齐。
- **语义模型**：由宿主通过 `decide(..., llm_call=...)` 注入；模型只输出 JSON 韵律建议，包内执行全部严格校验，模型不可用时不影响规则方案。
- **IndexTTS2**：本地外部安装与权重，零样本克隆/情绪/定长均在本机完成；上游权重与源码不随本包分发。
- **Windows WinRT**：本机中文语言包离线合成，文本以 JSON 输入固定 PowerShell 脚本并经 XML 转义，不执行用户提供的命令。
- **表达风格参考**：仅保留节奏统计，不保留音频、音高或声纹；授权由调用方负责。

## 本次同步修复的缺陷

| 缺陷 | 修复 | 回归测试 |
| --- | --- | --- |
| 英文缩写 `Dr.` / `e.g.` / `U.S.` 被误判为句末，拆出孤立分句 | `_phrases` 增加缩写保护，同步多语言标点与千分位处理 | `test_abbreviations_and_multilingual_punctuation_are_not_split` |
| 焦点词提取出现「到的效率」等截断片段，且存在重叠 | 改用精确复合词与语义焦点提取、子串去重、上限 2 项 | `test_semantic_focus_and_rhetorical_questions` |
| `synthesize(..., fallback=False)` 在缺少参考音频时仍静默回退 edge-tts | 明确返回 `ok=False` 与原因 | `test_synthesize_respects_fallback_false` |
| IndexTTS2 路径声明 `supports_speed=True` 却忽略逐句语速，规划速度失效 | 各引擎声明由 FFmpeg `atempo` 执行精确变速，避免重复或丢失变速 | `test_index_tts2_engine_declares_atempo_speed` |
| `voice="male_professional"` 等角色名被映射为默认女声 | 补齐 `NEURAL_PROFILES` 与 `LANG_VOICES` 角色/语言映射与音高参数 | `test_edge_role_mapping_and_language_voices` |
| `assemble` 的 `word_cues` 长度不符时抛 `IndexError`，非法 `breath_mode` 被静默忽略 | 入口参数校验，抛出明确 `ValueError` | `test_assemble_validates_breath_mode_and_word_cues` |
| 模型方案 `breath=true` 可带 `pause_ms<150`，与气口契约冲突 | `decide` 校验并回退规则方案 | `test_model_breath_requires_minimum_pause` |
| `system_speech.render` 的 `ssml` 数量不足时静默截断 | 长度校验，不一致即报错 | `test_render_validates_ssml_and_result_count` |

## 回归入口

```bash
python -m pytest -q
```

覆盖：原文保真、缩写与多语言标点、语义焦点、模型异常回退、读音词典单次替换、输入边界、气口契约、引擎参数与回退、Windows 桥接、声学对齐、真实 WAV 拼接、变速与三种气息模式、表达风格参考。此类测试不等同于浏览器视觉验收或真实模型听评。

## 版本更新记录

- **0.2.0**：同步 Templateo 主仓库最新口播实现（场景化韵律/语义焦点/跨句延续、气口拼接与静音抵扣、读音词典、对齐与声学塑形、表达风格参考、Windows 语音桥接、Edge 连贯取与多语言角色），并修复上表 8 项缺陷。
- **0.1.0**：独立开源包初版。
