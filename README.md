# AI 视频工具箱

本地私有化的 AI 视频自动剪辑工具箱。全部在本机运行，不依赖任何剪辑平台，素材和数据不出本机。

## 功能

- **VLOG 自动成片**：一堆素材 → 按拍摄时间排序 → 保留原声 + BGM + 转场 → 横屏/竖屏输出；支持人脸跟踪裁剪、响度统一、静音剔除。
- **文案成片**：一段文案 + 素材 → TTS 配音 → 专业逐字高亮字幕 → 成片。支持场景预设、关键词标红放大。
- **字幕剪辑**：转录视频生成字幕，勾选后自动剪（一键版 / 手动版）。
- **去静音**：自动检测并剪掉长静音段。
- **本地网页工作台**：浏览器图形界面，点按钮跑任务、看实时日志、管理成片库。
- **音色**：edge-tts 9 种中文音色（含方言）；自然叙事模式；附 GPT-SoVITS 真人克隆环境脚本。

## 快速开始

1. 装 Python 3.11，创建虚拟环境：
   ```
   python -m venv .venv
   .venv\Scripts\pip install moviepy==1.0.3 edge-tts openai-whisper opencv-python-headless==4.10.0.84 numpy==1.26.4 pyttsx3 Pillow send2trash
   ```
2. 下载带 libass 的 ffmpeg（字幕烧录用），放到本目录并改名为 `ffmpeg_libass.exe`：
   - 双击 `fetch_ffmpeg.bat` 自动下载解压，或
   - 手动从 https://www.gyan.dev/ffmpeg/builds/ 下载 essentials 版，取 `bin/ffmpeg.exe`
3. 启动工作台：双击桌面入口或运行 `启动工作台.vbs`，浏览器打开 `http://127.0.0.1:8765`。
   （也可双击 `start.bat` 用命令行菜单）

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
| `TTS_Clone/` | GPT-SoVITS 真人克隆环境（备用方案） |
| `help.html` | 完整帮助说明 |

## 用法示例

**VLOG 成片**：把素材放进 `vlog/clips/`，BGM 命名 `bgm.mp3`，工作台 VLOG 页选横屏/竖屏点运行。也可命令行：
```
.venv\Scripts\python vlog_make.py vlog/clips myvlog.mp4 vertical
```

**文案成片**：编辑 `mixcut/script.txt`，第一行可写 `#场景=情感`，关键词用【】包住，素材放 `mixcut/clips/`，工作台文案页运行。

## 许可

仅供个人学习使用。第三方素材（Pexels 等）版权归原作者，未随仓库分发。
