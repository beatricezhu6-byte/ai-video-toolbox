# 架构：素材 → 成片

一句话：**素材丢进投料口，本地模型写文案、配画面、配音、加字幕，FFmpeg 渲染出片，QC 体检把关，最后打包发布。** 除 edge-tts 在线配音（可切换本地 MeloTTS）和 CLIP 索引首次建模需下载权重外，全程可在本机离线跑；视频素材和数据不出本机。

## 流水线

```mermaid
flowchart LR
    A[投料口素材\n视频 / 音频] --> B[素材体检\nmedia_probe.py\nffprobe + OpenCV/PyAV\nVFR 检测 + 场景边界]
    B --> C{走哪条线？}
    C -->|一条龙| D[本地写文案\nlocal_writer.py\nQwen2.5-3B + llama.cpp\n离线，约 30 秒～2 分钟]
    C -->|文案成片| E[文案 + 素材\nmixcut/script.txt]
    D --> F[画面匹配\nvision_match.py + vl_match.py\nCLIP 视觉索引 + 要素打分\n只看画面内容，不看文件名]
    E --> F
    F --> G[配音\nMeloTTS 本地 / edge-tts 在线\n可切换；GPT-SoVITS 克隆备用]
    G --> H[逐字高亮字幕\nWhisper 字级时间戳\n+ ASS / libass 烧录]
    H --> I[渲染\nmoviepy + FFmpeg\n横竖屏随素材方向\nyuv420p + faststart]
    I --> J[出片体检 QC\nqc_check.py / qc_pairing.py / qc_script.py\n结构 / 响度 / 黑场 / 字幕 /\n12 宫格接触表 / 帧哈希]
    J --> K[发布素材包\npublish_pack.py\n9:16 / 16:9 / 1:1 + 3 封面\n+ 标题 / 简介 / 话题 + ZIP]
```

## 各阶段说明

| 阶段 | 用了什么 | 关键点 |
|---|---|---|
| 素材体检 | ffprobe + OpenCV / PyAV（`media_probe.py`） | 检测可变帧率（VFR）并提醒转 CFR，避免音画漂移；探测场景边界供切点吸附 |
| 本地写文案 | Qwen2.5-3B，llama.cpp 本地运行（`local_writer.py`，`LLMLocal/`） | 全程离线，不连 API；写解说并标红关键词。模型约 2.1GB，需先跑 `LLMLocal/download.bat` |
| 画面匹配 | CLIP（`openai/clip-vit-base-patch32`，transformers）建视觉索引（`vision_index.py`）+ 确定性要素打分（`vision_match.py`、`vl_match.py`） | 先抽帧用 CLIP 识别画面内容生成索引，再按文案要素重合度打分选素材；**只看画面内容，不看文件名**。曾实测小模型直接做“文案 vs 画面”选择题不可靠（扫码配到数钱），才改成确定性规则匹配 |
| 自动标红 | `auto_keyword.py`（内置词库 + `自定义关键词.txt`） | 行业生僻词加一行就认，不用改代码 |
| 配音 | MeloTTS（本地、CPU 离线）/ edge-tts（在线，9 种中文音色） | 默认 edge-tts，连不上自动切系统本地语音；要真人音色可用 `TTS_Clone/` 的 GPT-SoVITS（需 1 分钟参考音频） |
| 字幕 | openai-whisper 字级时间戳 + ASS + libass（`ass_render.py`） | 逐字高亮（karaoke / word-highlight 等 6 个成品模板），切点只落在句末标点，两侧留 0.15s room tone |
| 渲染 | moviepy + FFmpeg（`vlog_make.py`、`mix_cut.py`） | 输出方向随素材方向（横屏出横屏、竖屏出竖屏，不硬裁）；统一 `yuv420p` + `+faststart` |
| QC 体检 | `qc_check.py`（结构/响度/黑场/字幕/接触表/帧哈希）、`qc_pairing.py`（画面对配自检，存疑出核对图）、`qc_script.py`（文案定位体检，拦招商/分润稿） | 成片验收跟“黄金样本”比时长/规格/画面，不只看“能播放”；删除类决策（去填充词/重复镜头）先写勾选表让人核对 |
| 发布 | `publish_pack.py` | 一条成片出 9:16/16:9/1:1 三种规格（横转竖模糊铺底不裁画面）+ 3 张封面 + 标题/简介/话题文案 + ZIP |

## 设计原则（来自 Agent.md 的工程约束）

- **本地优先、离线优先、免费优先**：不连外部 API；有一点配置门槛可以接受。
- **素材方向必须匹配输出**：出片前先看 ffprobe 的实际分辨率，多数素材是哪个方向就出哪个方向。
- **字幕必须和画面对应**：按字幕语义逐段配画面，不许顺序轮播；文案里 `#画面=关键词` 显式指定优先，自动匹配只是兜底。
- **切点必须落在语义边界**：只在句末标点下刀，<3s 碎段并入相邻，切点吸附场景边界。
- **失败先分类再重试**：临时故障（磁盘满/OOM）才重试，素材坏/参数错直接判失败。
- **续跑按输入签名判定**：素材或主题一变就重跑对应步骤，不拿旧产物糊弄。

## 入口

- 新手：双击 `启动工作台.vbs` → 本地网页工作台（`workbench.py` + `workbench.html`，http://127.0.0.1:8765）。
- 一条龙：工作台 VLOG 页填主题和素材文件夹，点“一键生成竖屏片”；或命令行 `python auto_vlog.py vlog/clips "主题"`。
- 文案成片：编辑 `mixcut/script.txt`，工作台文案页运行；或 `python mix_cut.py`。
