# Smart VoiceOver 设计与能力边界

本模块从 Templateo 主系统抽取并保持独立、可复用的智能口播规划与合成引擎定位。主系统可通过 `draft` / `decide` / `normalize_reading` / `emotion_prompt` / `assemble` / `neural_take` 复用规划与拼接链路，也可通过 `smart_synthesize` 端到端调用。包内不含数据库、FastAPI 路由、账号、计费或素材存储实现。

## 使用方式

输入文案（1–12000 字），选择内容场景（`auto/product/explainer/story/news`）、表达方式与听众，生成分句方案。每句包含语调（`auto/rise/fall/level`）、重读词、轻读词、语速（`0.75–1.3`）、停顿（`0–600ms`）、气口及判断依据；可逐句修改、单句试听，或生成整段试听。规则规划保证逐字保真；可选语义模型只提出韵律方案，经过原文一致性、韵律词归属与气口停顿校验后才生效，异常时退回规则规划并给出 `warnings`。

读音词典最多 30 项（原词 ≤32 字、读法 ≤64 字），按最长原词优先一次替换，避免替换结果被再次改写。跨意群的表达力度由 `voice_delivery.contextualize` 延续：未收束的短分句继承前句语速并压缩停顿，转折词前补足停顿，长意群自动安排气口。

## 接口与参数

| 接口 | 关键参数 | 说明 |
| --- | --- | --- |
| `draft(text, tone="自然", direction=None, voice=None)` | `VoiceDirection.scenario/tone/audience`，`voice` 为角色键/中文标签/音色 ID | 确定性规则规划；按标点、转折词与意群切分，保护英文缩写（`Dr.`、`e.g.`、`U.S.`）与千分位数字，支持中/英/日/西/阿标点、反问与特指问句、风险提醒降速收束；末尾执行跨句延续与角色画像调制 |
| `decide(text, direction=None, *, tone, llm_call, max_tokens, voice=None)` | `llm_call(system_prompt, user_prompt, *, max_tokens=...) -> str` | 语义模型规划；校验原文逐字一致、重读/轻读词属于本句、同一词不冲突、`breath=true` 时 `pause_ms>=150`；`max_tokens` 在回调支持该关键字时透传，否则按默认上限计算；模型方案保留作者/模型意图，角色差异通过后处理参数生效 |
| `normalize_reading(text, pronunciations)` | `dict[str, str]` | 单次最长匹配读音替换 |
| `emotion_prompt(segment, direction)` | `VoiceSegment`, `VoiceDirection` | 生成交给 TTS 模型的情绪、重读、轻读与句尾语调指令 |
| `persona.resolve / arc / apply / assemble_options` | `PERSONAS` 四角色画像、`voice`、`expression`、`pause_scale`、`breath_gain` | 角色画像解析（共享 Windows 音色名不参与唯一反查）、起承转合力度线性插值（4 控制点）、规则方案角色调制（逐字保真、参数限幅）与后处理参数换算 |
| `assemble(files, segments, output, ...)` | `breath_mode`, `tempo_factors`, `expression`, `word_cues`, `pause_scale`, `breath_path`, `breath_gain`, `rhythm`, `lang`, `persona_voice` | 逐句 `atempo`、停顿、气口、重弱音与音高塑形、响度平衡和 WAV 拼接；`expression=0` 关闭后期音高与重弱音修饰；`persona_voice` 应用角色化表达/停顿/气息系数；返回 `duration`、`segments`（含 `review`/`aligned_words`/`start`/`end`）与 `warnings` |
| `neural_take(texts, segments, voice, speed, work)` / `split_context(...)` | 分句列表、词时间戳 | Edge 连贯取按词边界与低能量间隔切分；断点不可靠或词时间戳畸形时返回 `None` 并逐句回退；仅对完整对齐词做重合成择优 |
| `delivery_style.measure / upload / apply / curve` | `DeliveryStyle`, `StyleSample`, `style_mix` | 从已授权干声提取节奏/停顿/轻重统计；最多 12 条样本按场景匹配中位数（无匹配时退回 `auto` 组），`style_mix=0` 关闭作用，输出起／中／收节奏曲线 |
| `system_speech.voices / render / markup / synthesize` | `items`, `voice`, `ssml`, `expression` | Windows WinRT 中文语音桥接；固定 PowerShell 脚本仅接收 JSON 数据，文本 XML 转义，语速限幅 0.5–2.0，输出 `word_times` 词区间 |
| `synthesize(text, provider="auto", out_path=..., ...)` | `provider`, `voice`, `ref_audio`, `speed`, `target_duration`, `emotion`, `fallback` | 单句合成：IndexTTS2 优先、edge-tts/Windows 兜底；`fallback=False` 时严格返回失败；显式 `provider="windows"` 时不回退在线服务 |
| `smart_synthesize(text, engine=None, ...)` | 同 `draft` + 引擎参数 + `breath_path` / `lang` / `voice` | 完整入口，自动把 `voice` 传入规划与 `assemble(persona_voice=...)`，返回 `path`、`duration`、`segments`、`plan`、`actual_providers`、`warnings` |
| `providers.status(...)` / `providers.alignment_status()` / `phone_alignment.status()` | `index_tts_home`, `checkpoint_dir`；`MANDARIN_CTC_HOME` | 返回就绪引擎链 `chain`、可选模型降级清单 `degraded`、IndexTTS2 与 CTC 对齐状态；仅做本地检查，不触发下载 |

约束：最多 96 个分句，每句最多 200 字，全篇最多 12000 字；`speed` 0.75–1.3，`pause_ms` 0–600，`tempo_factors` 0.5–2.0，`expression` 0–1.5，`pause_scale` 0.5–1.5，`breath_gain` 0–1.5；`breath=true` 时 `pause_ms` 至少 150ms。`breath_mode` 仅接受 `pause` / `synthetic` / `recorded`；`recorded` 需要提供 0.05–1 秒非静音吸气录音且由调用方负责授权。Edge 的四个角色 `male_normal` / `female_normal` / `male_professional` / `female_cute` 初始速率分别为 112% / 112% / 108% / 116%，`speed` 在此基础上调节；`NEURAL_PROFILES` 同步提供音高偏移。Windows 两个男声角色共用基础音色，通过有限 SSML 音高与语速区分。

### 角色表演画像与篇章力度弧线

`persona.PERSONAS` 定义四种角色，既与 `NEURAL_PROFILES` / `system_speech.PROFILES` 的音色、语速、音高保持同一口径，也独立声明表演参数：

| 角色 | Edge / Windows 音色 | `break_scale` | `contour_gain` | `emphasis_gain` | `breath_bias` | 起承转合力度 `arc` |
| --- | --- | --- | --- | --- | --- | --- |
| `female_cute` | `zh-CN-XiaoyiNeural` / `Microsoft Yaoyao` | 0.88 | 1.28 | 1.18 | -1 | 1.04 → 1.02 → 0.99 → 1.06 |
| `male_professional` | `zh-CN-YunjianNeural` / `Microsoft Kangkang` | 1.22 | 0.78 | 1.06 | +1 | 0.98 → 1.02 → 1.06 → 0.94 |
| `female_normal` | `zh-CN-XiaoxiaoNeural` / `Microsoft Huihui` | 1.00 | 1.00 | 1.00 | 0 | 1.01 → 1.00 → 1.01 → 0.98 |
| `male_normal` | `zh-CN-YunxiNeural` / `Microsoft Kangkang` | 1.00 | 0.94 | 0.98 | 0 | 1.00 → 1.01 → 1.00 → 0.98 |

`persona.apply` 只对 `planner="rule"` 的方案生效：按句序在四个 `arc` 控制点间线性插值，联合角色力度微调 `speed`（限幅 0.75–1.3）与 `pause_ms`（限幅 0–600），`male_professional` 对 ≥260ms 停顿追加气口并保证 `breath=true` 时停顿 ≥150ms；原文逐字不变。`persona.assemble_options` 只提供温和的后处理补充（停顿系数按 0.5 权重折算，避免与 `apply` 双重放大）。`resolve` 只接受可唯一确定角色的别名；Windows 两个男声共用的 `Microsoft Kangkang` 不参与反查。

## 能力边界

分句、语速、停顿、气口、对齐词重弱音与音高/节奏塑形是实际执行的控制。FFmpeg `atempo` 保持音高变速；`rubberband` 滤镜可用时按句尾 `rise/fall` 与重音词施加有限音高曲线，缺少时保留原调并输出警告。普通话音节核对齐（`alignment.py`）与可选 CTC 音素对齐（`phone_alignment.py`，需本地模型与 `MANDARIN_CTC_HOME`）只用于定位韵核，不隐式下载模型；未对齐的词不会按字符数猜测时间，保留原声并在 `unmatched_focus` 中提示。

句尾语调与语义重音同时也是交给支持情绪的模型解释的表达指导，不能宣称为逐音素强制控制。返回的 `actual_providers` 与 `warnings` 会提示实际引擎及回退情况。默认使用模型表达和停顿形成自然气口，不额外覆盖语音；`synthetic` 是带限噪声包络，不是真人吸气录音；`recorded` 使用用户提供的吸气录音。真实音色、连读、词内韵律及语义情感的最终听感依赖 TTS 模型，需安装可用引擎后人工听评。

智能模式按实际合成时长排布，若传入 `target_duration` 会返回未强制压缩的提示。长稿逐句串行合成，耗时受引擎与硬件影响，当前接口为同步请求。

### 可选模型未完成下载时的运行契约

MOSS 完整模型、IndexTTS 2.5 与中文神经网络音素对齐模型均为可选增强，不是本包运行前提：

- **MOSS 完整模型**：本包不加载也不依赖 MOSS 权重；宿主若已部署 MOSS，可通过 `TTSEngine` 协议注入，否则无需下载。
- **IndexTTS 2.5**：`indextts_status` 检查代码、2.x 权重与运行依赖；未就绪时 `auto` 路径回退 edge-tts（离线不可用时再回退 Windows 本机中文语音），明确指定的 `provider="indextts25"` 在 `fallback=True` 下同样给出 `fallback_reason`，`fallback=False` 时严格返回 `ok=False`。音色克隆与情绪复刻仅在 IndexTTS2 就绪后可用。
- **中文神经网络音素对齐模型**：需 `MANDARIN_CTC_HOME` 指向本地权重并安装 `torch/transformers/pypinyin`；缺失、路径不完整或权重下载未完成时 `phone_alignment.align` 返回 `[]`，`voice_delivery.shape_syllables` 自动退回 `alignment.py` 的音节核/声学估计，不隐式下载、不抛异常。
- **状态可观测性**：`providers.status()` 返回 `chain`、`degraded`、`indextts2`、`edge_tts`、`windows`、`phoneme_alignment`；调用方应把 `degraded` 与 `warnings` 展示给最终用户，避免把「未启用克隆/CTC」误报为合成失败。

表达风格参考的 `pause` 标定以 300 ms 为中性停顿，按观测停顿数向中性收缩（`1 + 0.35·tanh(ln(median/30)·n/(n+2))`），避免稀疏样本导致的极端停顿倍率。

## 外部 AI 调用说明

- **edge-tts**：会将分句文本（含读音词典替换后的文本）发送至微软在线语音服务；不上传参考录音，结果以 `WordBoundary` 词时间戳辅助对齐。要求 `edge-tts>=7.2,<8`。
- **语义模型**：由宿主通过 `decide(..., llm_call=...)` 注入；模型只输出 JSON 韵律建议，包内执行全部严格校验，模型不可用时不影响规则方案。
- **IndexTTS2**：本地外部安装与权重，零样本克隆/情绪/定长均在本机完成；上游权重与源码不随本包分发。
- **Windows WinRT**：本机中文语言包离线合成，文本以 JSON 输入固定 PowerShell 脚本并经 XML 转义，不执行用户提供的命令；显式选择 `provider="windows"` 时失败不会回退在线 Edge 服务。
- **表达风格参考**：仅保留节奏统计，不保留音频、音高或声纹；授权由调用方负责。

## 已修复的缺陷

| 缺陷 | 修复 | 回归测试 |
| --- | --- | --- |
| 英文缩写 `Dr.` / `e.g.` / `U.S.` 被误判为句末，拆出孤立分句 | `_phrases` 增加缩写保护，同步多语言标点与千分位处理 | `test_abbreviations_and_multilingual_punctuation_are_not_split` |
| 焦点词提取出现「到的效率」等截断片段，且存在重叠 | 改用精确复合词与语义焦点提取、子串去重、上限 2 项 | `test_semantic_focus_and_rhetorical_questions` |
| `synthesize(..., fallback=False)` 在缺少参考音频时仍静默回退 edge-tts | 明确返回 `ok=False` 与原因 | `test_synthesize_respects_fallback_false` |
| 显式 `provider="windows"` 失败时静默回退在线 edge-tts，违背离线边界 | Windows 路径直接返回结果，不触发在线兜底 | `test_windows_provider_never_falls_back_online` |
| Windows 词边界时间戳只有 `start` 无 `duration`，生成 `end == start` 使重弱音对齐全部失效 | 由下一词起点或音频时长推导 `word_times` 区间，并输出 `system_speech._word_times` | `test_windows_word_times_have_real_intervals` |
| `system_speech.render` 的语速未限幅、超出 WinRT 允许区间 | 语速限幅至 0.5–2.0 | `test_render_validates_ssml_and_result_count` |
| IndexTTS2 路径声明 `supports_speed=True` 却忽略逐句语速，规划速度失效 | 各引擎声明由 FFmpeg `atempo` 执行精确变速，避免重复或丢失变速 | `test_index_tts2_engine_declares_atempo_speed` |
| `voice="male_professional"` 等角色名被映射为默认女声 | 补齐 `NEURAL_PROFILES` 与 `LANG_VOICES` 角色/语言映射与音高参数 | `test_edge_role_mapping_and_language_voices` |
| `assemble` 的 `word_cues` 长度不符时抛 `IndexError`，非法 `breath_mode` 被静默忽略 | 入口参数校验，抛出明确 `ValueError` | `test_assemble_validates_breath_mode_and_word_cues` |
| `assemble` 允许负 `expression` / `pause_scale` / `breath_gain` 与 `word_cues=[None]` | 按 `VoiceDirection` 口径校验范围与词时间戳元素类型 | `test_assemble_validates_prosody_ranges_and_word_cues` |
| `split_context` 遇到缺失 `word` 或非数值 `start/end` 的词时间戳抛 `KeyError` / `ValueError` | 畸形词时间戳返回 `None`，交由逐句回退 | `test_split_context_rejects_malformed_cues` |
| `decide(max_tokens=...)` 计算上限后未使用，参数空转 | 回调支持 `max_tokens` 时透传，否则按默认上限计算 | `test_decide_forwards_max_tokens_to_supporting_callable` |
| `TTSRequest.provider` 未列入已实现的 `windows` | 数据契约补齐 `windows` | `test_tts_request_accepts_windows_provider` |
| 模型方案 `breath=true` 可带 `pause_ms<150`，与气口契约冲突 | `decide` 校验并回退规则方案 | `test_model_breath_requires_minimum_pause` |
| `system_speech.render` 的 `ssml` 数量不足时静默截断 | 长度校验，不一致即报错 | `test_render_validates_ssml_and_result_count` |
| Windows 两个男声共用 `Microsoft Kangkang`，音色名反查角色会映射错人 | 共享音色名不注册为角色别名 | `test_persona_resolution_accepts_key_label_and_voice_ids` |
| `female_normal` 在 Windows 与 Edge 的基础语速不一致（1.13 vs 1.12） | 统一为 1.12，画像与引擎共用同一口径 | `test_persona_profiles_stay_aligned_with_engine_profiles` |
| 角色 `break_scale` 在 `draft` 与 `assemble` 两层全量叠乘，高 `pause_scale` 时角色差异被上限抹平 | `assemble_options` 按 0.5 权重折算停顿系数 | `test_assemble_options_respect_bounds` |

## 回归入口

```bash
python -m pytest -q
```

覆盖：原文保真、缩写与多语言标点、语义焦点、模型异常回退、读音词典单次替换、输入边界、气口契约、引擎参数与回退、Windows 桥接、声学对齐、真实 WAV 拼接、变速与三种气息模式、表达风格参考、角色画像与力度弧线。此类测试不等同于浏览器视觉验收或真实模型听评。

## 版本更新记录

- **0.2.3**：新增角色表演画像与篇章力度弧线（`persona`），补齐 `draft` / `decide` / `assemble` / `smart_synthesize` 的角色参数；统一 Windows 与 Edge 的 `female_normal` 语速口径，修复共享 Windows 音色名反查与角色停顿系数双重放大；新增 `tests/test_persona.py`（55 项回归）。
- **0.2.2**：同步主仓库 `delivery_style.measure` 的 `pause` 标定（300 ms 中性停顿 + 稀疏样本收缩）；新增 `phone_alignment.status` / `providers.alignment_status` 与 `providers.status()["degraded"]` 可选模型降级清单，覆盖 MOSS 完整模型、IndexTTS 2.5、中文神经网络音素对齐模型未完成下载的运行契约；补充 `test_pause_profile_preserves_different_breath_lengths`、`test_missing_ctc_model_degrades_to_acoustic_alignment`、`test_unfinished_models_degrade_without_crash`。
- **0.2.1**：修复 Windows 离线回退、Windows 词区间、韵律参数与词时间戳校验、畸形词时间戳切分、语义模型 `max_tokens` 透传及 `TTSRequest.provider` 契约；`edge` 依赖收敛至 `>=7.2,<8`；主仓库同步修复 Windows 智能口播词时间戳与 `split_context` / `assemble` 校验。
- **0.2.0**：同步 Templateo 主仓库最新口播实现（场景化韵律/语义焦点/跨句延续、气口拼接与静音抵扣、读音词典、对齐与声学塑形、表达风格参考、Windows 语音桥接、Edge 连贯取与多语言角色），并修复上表 8 项缺陷。
- **0.1.0**：独立开源包初版。
