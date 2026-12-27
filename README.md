# Smart-VoiceOver

Smart VoiceOver is a real TTS open-source project developed by the Templateo team. It's based on projects like indextts2 and mainly supports real voice-over scenarios, making the speech have pauses and feel realistic.

智能口播合成引擎：把一段文案拆成可编辑的语义分句，规划语速、停顿、气口、重读与句尾语调，逐句调用真实 TTS 引擎生成音频，再按实际时长拼接为完整口播轨。规则规划逐字保真，可选语义模型只提出韵律建议并经过严格校验；引擎不可用时自动退回规则方案。

## 特性

- **语义分句与韵律规划**：按标点、转折词与意群切分，结合场景（`product` / `explainer` / `story` / `news`）、语气与听众给出每句语速、停顿、气口、重读/轻读词与判断依据。
- **读音词典**：最多 30 条，按最长原词优先单次替换，避免替换结果被后续词条二次改写。
- **逐句真实合成**：默认使用本地 IndexTTS2（零样本音色克隆、情绪文本/参考音频、固定时长），无参考音频或未就绪时回退免费 edge-tts；也支持注入任意自定义引擎。
- **真实时长拼接**：FFmpeg `atempo` 保持音高变速，逐句停顿与可选轻气息叠加，输出带句级时间戳的 WAV。
- **无业务耦合**：不依赖数据库、账号、Web 框架或 Templateo 主系统，可作为独立 Python 包使用。

## 安装

```bash
pip install -e ".[edge,test]"
```

- FFmpeg 由 `imageio-ffmpeg` 自动提供，也可使用系统 `ffmpeg`。
- 本地 IndexTTS2 推理需另行部署官方代码与权重，设置环境变量 `INDEXTTS_HOME`（指向 `indexTTS2-main` 目录）或通过 `index_tts_home` / `checkpoint_dir` 参数传入；本项目**不包含**任何模型权重或第三方源码，其分发遵循上游许可证（见上游 `INDEX_MODEL_LICENSE` 与 `DISCLAIMER`）。
- `edge-tts` 为在线免费兜底，无需密钥；合成结果受网络与微软服务可用性影响。

## 快速开始

```python
from smart_voiceover import VoiceDirection, smart_synthesize

result = smart_synthesize(
    "我们推出的新方案，把批量生产成本降低了 30%！千万不要跳过安全校验。",
    direction=VoiceDirection(scenario="product", tone="自然交流"),
    pronunciations={"B2B": "企业对企业"},
    provider="auto",              # IndexTTS2 就绪且有参考音频时优先，否则 edge-tts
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

## 规划与拼接 API

| 函数 | 说明 |
| --- | --- |
| `draft(text, tone="自然", direction=None)` | 规则规划，返回 `VoicePlan`；严格保留原文字符与标点，最多 96 句、每句 ≤200 字、全篇 ≤12000 字 |
| `decide(text, direction=None, llm_call=None)` | 语义模型规划 + 原文保真/韵律词校验；模型异常或改写原文时回退规则方案并附带 `warnings` |
| `normalize_reading(text, pronunciations)` | 单次最长匹配读音替换 |
| `emotion_prompt(segment, direction)` | 将分句韵律转成情绪/重读/语调指令文本 |
| `assemble(files, segments, output, breath_mode="pause", tempo_factors=None)` | 逐句变速、停顿、可选合成轻气息与 WAV 拼接，返回时长与句级时间戳 |
| `synthesize(text, provider="auto", out_path=..., ...)` | 单句合成，封装 IndexTTS2 与 edge-tts 及回退 |
| `smart_synthesize(text, engine=None, ...)` | 端到端：规划 → 逐句合成 → 拼接，返回完整结果 |

详细能力边界、参数约束与回归说明见 [docs/smart-voiceover.md](docs/smart-voiceover.md)。

## 能力边界

- **实际执行的控制**：分句、语速（`atempo`）与停顿是确定性执行的。句尾语调与语义重音是交给支持情绪的模型解释的表达指导，不是逐音素强制控制；返回结果中的 `actual_providers` 与 `warnings` 会标明实际引擎与回退情况。
- **合成轻气息**：`breath_mode="synthetic"` 是短噪声包络，不是真人吸气录音，必须试听后决定是否保留。
- **固定总时长**：智能模式按实际合成时长排布；传入 `target_duration` 会返回未强制压缩的提示。
- **长稿**：逐句串行合成，耗时受引擎与硬件影响，当前接口为同步请求。

## 测试

```bash
python -m pytest -q
```

测试覆盖原文保真、模型异常回退、词典替换、输入边界、引擎回退、真实 WAV 拼接/变速与气息模式。测试不等同于真实模型听评；真实音色、连读与语义情感最终听感需部署引擎后人工听评。

## 许可证

本项目代码采用 [MIT License](LICENSE)（Copyright © 2026 Templateo Tech）。集成或分发 IndexTTS2 / edge-tts 等第三方组件时，请分别遵守其上游许可证；模型权重与参考音频不随本项目分发。
