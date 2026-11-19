# AI 视频工具箱

本地私有化的 AI 视频自动剪辑工具箱。全部在本机运行，不依赖任何剪辑平台，素材和数据不出本机。

## 功能

- **VLOG 自动成片**：一堆素材 → 按拍摄时间排序 → 保留原声 + BGM + 转场 → 横屏/竖屏输出；支持人脸跟踪裁剪、响度统一、静音剔除。
- **文案成片**：一段文案 + 素材 → TTS 配音 → 专业逐字高亮字幕 → 成片。支持场景预设、关键词标红放大。
- **字幕剪辑**：转录视频生成字幕，勾选后自动剪（一键版 / 手动版）。
- **去静音**：自动检测并剪掉长静音段。
- **本地网页工作台**：浏览器图形界面，点按钮跑任务、看实时日志、管理成片库。
- **音色**：edge-tts 9 种中文音色（含方言）；自然叙事模式；附 GPT-SoVITS 真人克隆环境脚本。
- **本地AI写文案（不联网）**：本机小模型 Qwen2.5-3B 根据素材自动写解说并标红关键词，全程离线。
- **一条龙**：素材丢进去 → 本地AI写文案 → 自动配音+逐字高亮字幕 → 竖屏成片，一次点完。

## 快速开始（一键）

1. 先装 **Python 3.11**（安装时勾选 "Add Python to PATH"）。
2. **双击 `一键安装.bat`**：自动建虚拟环境、装依赖（清华镜像）、下载带 libass 的 ffmpeg，最后自检。
3. 自检全绿后，双击 **`启动工作台.vbs`**，浏览器打开 `http://127.0.0.1:8765`。

任何一步出问题，双击 `check_env.py` 自检，它会逐项告诉你缺什么、怎么补。

<details>
<summary>手动安装（一键失败时用）</summary>

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```
再运行 `fetch_ffmpeg.bat` 下载字幕烧录用的 ffmpeg。

</details>

## 参数在哪改（只看这一处）

所有可调参数都在 **`settings.json`** 一个文件里，工作台的"配音音色设置"按钮和 VLOG 滑块改的也是它。不用再去翻代码顶部：

- `vlog`：BGM 音量、转场、每段最长、排序、智能跟人裁剪、响度统一、剔除静音
- `voice`：音色、语速、音调、方案（自然叙事 / 每句不同）——文案成片和真人解说都用它
- `subtitle`：`scene` 字幕场景（通用/知识/情感/商务/文艺）、`style` 字幕玩法

改完保存，下次运行自动生效。

### 字幕玩法（4 种风格，工作台文案页"字幕玩法"下拉可切）

| 玩法 | 效果 | 适合 |
|---|---|---|
| `bold-center` | 白字黑边、底部居中 | 口播 / vlog |
| `word-highlight` | 念到变色、念完回白 | 教程 / 干货 |
| `karaoke` | 逐字变色放大并保留（默认） | 情绪 / 金句 |
| `box` | 黄底黑字色块、关键词红字放大 | 促销 / 探店价格 |

关键词仍用【】在文案里标，每行最多高亮 1 个。字幕自动避让平台安全区：底部留 24%、右侧留 15%（竖屏）。字号按抖音/小红书实践放大（横屏 ~81、竖屏 ~89），**长句自动切成多条字幕按语音依次蹦出，不缩字号**（参考：字号占画面高度4-6%、一次2-4词、别为塞一行硬缩字）。每条≤14字、每屏≤2行。

## 一条龙：素材 → 竖屏成片（完全离线）

工作台 VLOG 页最上方填主题和素材文件夹，点"一键生成竖屏片"就行：

素材 → 本地AI写解说+标红关键词 → 配音 → 逐字高亮字幕 → 竖屏成片，一次跑完。

先用 `LLMLocal\download.bat` 下载 3B 模型（2.1GB，走本机 7897 代理；没有代理就直连）。写一段文案纯 CPU 约 30 秒～2 分钟。

命令行也能跑：
```
.venv\Scripts\python auto_vlog.py vlog/clips "秋天的城市漫步"
```

配音默认走 edge-tts（在线）；连不上自动切系统本地语音（Huihui，机械但离线）。要真人音色用 `TTS_Clone\`（GPT-SoVITS，8GB，给 1 分钟参考音频克隆）。

## 目录说明

| 文件 | 作用 |
|---|---|
| `workbench.py` / `workbench.html` | 本地网页工作台（后端 / 前端） |
| `vlog_make.py` | VLOG 自动剪辑引擎 |
| `mix_cut.py` | 文案成片主脚本 |
| `ass_render.py` | 逐字高亮字幕（Whisper 字级时间戳 + ASS/libass） |
| `字幕样式配置.py` | 字幕场景预设与关键词颜色 |
| `simple_cut.py` | 字幕剪一键版 |
| `ffprobe_local.py` | 无 ffprobe 时的兼容补丁 |
| `vlog_talk.py` | 真人素材 + 解说字幕示例 |
| `auto_vlog.py` | 一条龙：写文案+竖屏出片 |
| `local_writer.py` | 本地小模型写文案（离线） |
| `LLMLocal/` | llama.cpp 运行时 + Qwen 模型；`download.bat` 下载模型 |
| `TTS_Clone/` | GPT-SoVITS 真人克隆环境（备用方案） |
| `help.html` | 完整帮助说明 |

## 用法示例

**VLOG 成片**：把素材放进 `vlog/clips/`，BGM 命名 `bgm.mp3`，工作台 VLOG 页选横屏/竖屏点运行。也可命令行：
```
.venv\Scripts\python vlog_make.py vlog/clips myvlog.mp4 vertical
```

**文案成片**：编辑 `mixcut/script.txt`，第一行可写 `#场景=情感`，关键词用【】包住，素材放 `mixcut/clips/`，工作台文案页运行。

**单条视频指定字幕玩法**：文案首行加 `#玩法=box`（bold-center/word-highlight/karaoke/box 四选一），只影响这条视频，不改全局默认。例如探店探价格用 box 黄底色块字最醒目：
```
#场景=通用
#玩法=box
服务员端来一盘【塔可】和两杯饮料，好丰盛的周末晚餐。
```
命令行直接出片：`.venv\Scripts\python vlog_talk.py vlog/tan店 mixcut/script.txt 我的成片.mp4`（横竖屏自动随素材）。

## 许可

仅供个人学习使用。第三方素材（Pexels 等）版权归原作者，未随仓库分发。
