# Smart-VoiceOver

Smart VoiceOver is a real TTS open-source project developed by the Templateo team. It's based on projects like indextts2 and mainly supports real voice-over scenarios, making the speech have pauses and feel realistic.

智能口播合成引擎：把一段文案拆成可编辑的语义分句，规划语速、停顿、气口、重读与句尾语调，逐句调用真实 TTS 引擎生成音频，再按真实时长与声学边界拼接为完整口播轨。规则规划逐字保真，可选语义模型只提出韵律建议并经过严格校验；引擎不可用时自动退回规则方案或兜底引擎。

## 特性

- **语义分句与场景化韵律**：按标点、转折词与意群切分（含中/英/日/西/阿标点与英文缩写保护），结合场景（`product` / `explainer` / `story` / `news`）、语气与听众给出每句语速、停顿、气口、重读/轻读词与判断依据；跨意群表达力度延续（`voice_delivery.contextualize`）。
- **读音词典**：最多 30 条，按最长原词优先单次替换，避免替换结果被后续词条二次改写。
- **声学对齐与韵律塑形**：Edge 连贯合成后用词时间戳与低能量间隔切分（不确定断点则逐句回退）；仅对完整对齐词施加重读/轻读音量包络与音高倾斜，支持普通话音节核/CTC 韵核对齐、句尾 `rise/fall` 曲线、节奏曲线与句内长静音修复。缺少 `rubberband` 时保留原调并给出警告。
- **三种气口**：自然停顿（`pause`）、带限噪声合成轻气息（`synthetic`）、用户上传的 0.05–1 秒真人吸气录音（`recorded`）；自动抵扣句首/句尾已有自然静音，避免停顿叠加。
- **角色表演画像与篇章力度弧线**：四种角色（`female_cute` / `male_professional` / `female_normal` / `male_normal`）不仅音色不同，停顿预算、气口倾向、句尾起伏增益、重音强度与「起—承—转—合」力度曲线也各自分化；角色调制保持原文逐字不变并严格限定在公开参数边界内。
- **表达风格参考**：上传已授权的 3–120 秒单人干声，仅保留节奏/停顿/轻重统计（最多 12 条样本，按场景匹配中位数，不保留声纹或原音频）；生成期以节奏曲线微调起／中／收速度。
- **多引擎与离线桥接**：本地 IndexTTS2（零样本克隆、情绪文本/参考音频、定长）、免费 edge-tts（4 个角色档位 + 多语言原生音色 + WordBoundary 时间戳）、Windows 本机中文语音 WinRT 桥接（`windows`）；也支持注入任意自定义引擎。
- **真实时长拼接**：FFmpeg `atempo` 保持音高变速，逐句响度平衡、峰值保护与时间戳复核，输出带句级复核信息的 WAV。
- **无业务耦合**：不依赖数据库、账号、Web 框架或 Templateo 主系统，可作为独立 Python 包使用。

## 安装

```bash
pip install -e ".[edge,test]"
```

- FFmpeg 由 `imageio-ffmpeg` 自动提供，也可使用系统 `ffmpeg`；句尾音高曲线需要带 `rubberband` 滤镜的 FFmpeg。
- 本地 IndexTTS2 推理需另行部署官方代码与权重，设置环境变量 `INDEXTTS_HOME`（指向 `indexTTS2-main` 目录）或通过 `index_tts_home` / `checkpoint_dir` 参数传入；本项目**不包含**任何模型权重或第三方源码，其分发遵循上游许可证（见上游 `INDEX_MODEL_LICENSE` 与 `DISCLAIMER`）。
- `edge-tts>=7.2,<8` 为在线免费兜底，无需密钥；合成结果受网络与微软服务可用性影响。该版本区间提供 `WordBoundary` 词时间戳。
- `windows` 引擎使用本机已安装的中文语言包，离线运行、无需联网或密钥；显式选择 `provider="windows"` 时失败不会静默改走在线 Edge 服务。
- 可选 CTC 音素对齐需 `pip install -e ".[mandarin]"` 并设置 `MANDARIN_CTC_HOME` 指向本地模型；未配置或下载未完成时自动退回声学估计，不隐式下载模型。

## 可选模型与降级状态

以下三个本地大模型**均非运行前提**，下载未完成时 Smart VoiceOver 仍可正常规划、合成与拼接，并通过 `providers.status()` 如实给出降级说明（`degraded` 列表）：

| 可选模型 | 未就绪时的行为 | 就绪后解锁 |
| --- | --- | --- |
| MOSS 完整模型 | 本包不依赖 MOSS；无需下载即可运行 | 若宿主另行接入 MOSS 引擎，可作为自定义 `TTSEngine` 注入 |
| IndexTTS 2.5（本地权重与依赖） | 音色克隆与情绪复刻停用，`auto` 回退免费 edge-tts / Windows 本机中文语音；显式 `fallback=False` 则返回失败 | 零样本音色克隆、情绪文本/参考音频与定长推理 |
| 中文神经网络音素对齐模型（`MANDARIN_CTC_HOME`） | `phone_alignment.align` 返回空列表，自动退回 `alignment.py` 的音节核/声学估计，不隐式下载 | CTC 韵核边界，用于更精细的重弱音塑形 |

```python
from smart_voiceover import providers

st = providers.status()
print(st["chain"], st["degraded"], st["phoneme_alignment"])
```

## 快速开始

```python
from smart_voiceover import VoiceDirection, smart_synthesize

result = smart_synthesize(
    "我们推出的新方案，把批量生产成本降低了 30%！千万不要跳过安全校验。",
    direction=VoiceDirection(scenario="product", tone="自然交流", breath_mode="pause"),
    pronunciations={"B2B": "企业对企业"},
    provider="auto",              # IndexTTS2 就绪且有参考音频时优先，否则 edge-tts/Windows
    voice="male_professional",    # 可选角色画像，影响停顿/气口/重音与力度弧线
    ref_audio="ref_voice.wav",    # IndexTTS2 零样本克隆参考音频
    out_wav="voiceover.wav",
)
print(result["duration"], result["segments"], result["actual_providers"], result["warnings"])
```

仅规划、不合成：

```python
from smart_voiceover import draft, decide, normalize_reading

plan = draft("今天真是个好天气！")
print(plan.model_dump())

# 可选：接入任意语义模型，只输出 JSON 分句方案
plan = decide("今天真是个好天气！", llm_call=my_chat_json_fn)
text = normalize_reading("B2B AI 视频", {"B2B": "企业对企业", "AI": "人工智能"})
```

自定义引擎：

```python
from smart_voiceover import smart_synthesize

class MyEngine:
    supports_speed = False   # 若引擎已处理逐句语速则设为 True
    supports_emotion = True  # 是否接受 emotion_prompt 输出

    def synthesize(self, text, *, out_wav, emotion=None, speed=1.0, **kwargs):
        # 生成 24kHz 单声道 WAV 到 out_wav
        ...
        return {"ok": True, "provider": "my-engine", "path": out_wav}

smart_synthesize("你好，世界。", engine=MyEngine(), out_wav="out.wav")
```

Windows 本机中文语音（离线）：

```python
from smart_voiceover import providers, system_speech

print(system_speech.voices())                     # 查看已安装中文音色
providers.synthesize("你好，世界。", provider="windows",
                     voice="female_normal", out_path="win.wav")
```

## 主要接口

| 函数 | 说明 |
| --- | --- |
| `draft(text, tone="自然", direction=None, voice=None)` | 规则规划，返回 `VoicePlan`；严格保留原文字符与标点，最多 96 句、每句 ≤200 字、全篇 ≤12000 字，末尾做跨句表达力度延续与角色画像调制 |
| `decide(text, direction=None, *, tone, llm_call, max_tokens, voice=None)` | 语义模型规划 + 原文保真/韵律词/气口停顿校验；模型异常或违规时回退规则方案并附带 `warnings`；模型方案保留作者意图，角色差异通过后处理参数体现 |
| `normalize_reading(text, pronunciations)` | 单次最长匹配读音替换（≤30 项） |
| `emotion_prompt(segment, direction)` | 将分句韵律转成情绪/重读/语调指令文本 |
| `assemble(files, segments, output, ..., persona_voice=None)` | 逐句 `atempo`、停顿、气口、重弱音与音高塑形、响度平衡和 WAV 拼接；`persona_voice` 应用角色化表达/停顿/气息系数，返回时长与句级复核时间戳 |
| `persona.resolve / arc / apply / assemble_options` | 角色画像解析（角色键、中文标签或音色 ID）、起承转合力度插值、规则方案角色调制与后处理参数换算 |
| `neural_take(texts, segments, voice, speed, work)` | Edge 连贯合成 + 词时间戳静音切分；断点不可靠时逐句回退 |
| `split_context(path, texts, cues, work)` | 在已验证词边界与低能量间隔内切分连续语音 |
| `delivery_style.measure / upload / apply / curve` | 表达风格参考分析、应用与节奏曲线 |
| `system_speech.voices / render / markup / synthesize` | Windows WinRT 中文语音桥接（SSML 转义、词边界时间戳） |
| `synthesize(text, provider="auto", out_path=..., ...)` | 单句合成，封装 IndexTTS2、edge-tts、Windows 与回退 |
| `providers.status(...) / alignment_status() / phone_alignment.status()` | 报告已就绪引擎链、可选模型降级清单与音素对齐模型状态，不触发任何模型下载 |
| `smart_synthesize(text, engine=None, ...)` | 端到端：规划 → 风格应用 → 逐句合成 → 拼接，返回完整结果 |

详细能力边界、参数约束与回归说明见 [docs/smart-voiceover.md](docs/smart-voiceover.md)。

## 能力边界

- **实际执行的控制**：分句、语速（`atempo`）、停顿、气口、对齐词重弱音与句尾音高/节奏塑形是确定性执行的（音高塑形依赖 FFmpeg `rubberband`）。语义情绪仍由支持情绪的模型解释，不是逐音素强制控制；`actual_providers` 与 `warnings` 会标明实际引擎与回退情况。
- **气口**：`synthetic` 是带限噪声包络，不是真人吸气录音；`recorded` 需要调用方传入经用户授权的 0.05–1 秒非静音吸气录音路径，本包不管理素材授权或存储。
- **固定总时长**：智能模式按实际合成时长排布；传入 `target_duration` 会返回未强制压缩的提示。
- **表达风格**：仅保留节奏、停顿与轻重统计，不保留音高、声纹或原始音频；样本需由调用方确保已获授权。
- **长稿**：逐句串行合成，耗时受引擎与硬件影响，当前接口为同步请求。

## 外部 AI 调用

| 组件 | 网络/模型 | 数据处理 |
| --- | --- | --- |
| `edge-tts` | 在线调用微软 Edge 神经语音服务 | 将分句文本（及读音词典替换结果）发送至在线服务；不发送参考录音 |
| `decide(llm_call=...)` | 由调用方注入任意语义模型 | 模型仅输出 JSON 韵律建议；原文与重读/轻读词/气口在包内严格校验，失败即回退规则方案 |
| IndexTTS2 | 本地外部安装与权重 | 参考音频与情绪文本仅在本机推理，不上传 |
| `windows` | 本机 WinRT 中文语言包 | 离线合成，文本经 XML 转义后以固定脚本传入 PowerShell，不执行用户命令；显式选择时失败不会回退在线服务 |

## 测试

```bash
python -m pytest -q
```

测试覆盖原文保真、缩写与多语言标点、模型异常回退、词典替换、气口约束、输入边界、引擎回退、Windows 桥接、声学对齐、真实 WAV 拼接、变速、三种气息模式与角色画像/力度弧线。测试不等同于真实模型听评；真实音色、连读与语义情感最终听感需部署引擎后人工听评。

## 版本更新记录

- **0.2.3**：新增角色表演画像与篇章力度弧线（`persona`），四种角色在停顿预算、气口倾向、句尾起伏、重音强度和起承转合曲线上分化；`draft` / `decide` / `assemble` / `smart_synthesize` 支持 `voice` 与 `persona_voice` 参数；统一 Windows 与 Edge 的 `female_normal` 语速口径（1.12），修复共享 Windows 音色名无法唯一反查角色及角色停顿系数在 assemble 层双重放大的问题；新增 `tests/test_persona.py`。
- **0.2.2**：同步主仓库表达风格 `pause` 标定（300 ms 中性停顿 + 稀疏样本向中性收缩）；新增可选模型就绪状态与降级清单（`providers.status` / `alignment_status` / `phone_alignment.status`），明确 MOSS 完整模型、IndexTTS 2.5 与中文神经网络音素对齐模型下载未完成时仍可用 edge-tts/Windows + 声学估计完整运行；补充对应回归测试。
- **0.2.1**：修复 Windows 显式离线模式静默回退在线 Edge、Windows 词边界时间戳缺少 `end` 导致重弱音无法对齐、`assemble` 韵律参数与词时间戳元素缺少校验、`split_context` 遇到畸形词时间戳抛异常、`decide(max_tokens=...)` 参数未透传，以及 `TTSRequest.provider` 缺少 `windows`；`edge` 依赖收敛至 `>=7.2,<8`。
- **0.2.0**：同步 Templateo 主仓库最新 Smart VoiceOver 实现——场景化韵律与语义焦点、跨句表达延续、音节核/CTC 对齐与重弱音塑形、气口拼接与静音抵扣、表达风格参考、Edge 连贯取与 WordBoundary 时间戳、Windows WinRT 桥接、4 角色档位与多语言音色；修复英文缩写误切、焦点词截断、`fallback=False` 失效、IndexTTS2 逐句语速丢失、词时间戳/换气模式/SSML 数量校验与模型气口停顿约束。
- **0.1.0**：独立开源包初版，规则/模型韵律规划、读音词典、IndexTTS2 与 edge-tts 兜底、逐句拼接。

## 许可证

本项目代码采用 [MIT License](LICENSE)（Copyright © 2026 Templateo Tech）。集成或分发 IndexTTS2 / edge-tts 等第三方组件时，请分别遵守其上游许可证；模型权重与参考音频不随本项目分发。
