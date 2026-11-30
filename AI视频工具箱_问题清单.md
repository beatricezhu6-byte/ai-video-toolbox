# AI 视频工具箱 · 问题清单与改进建议

- 走查日期：2026-11-26
- 走查范围：本地网页工作台 + 新手一键出片 + VLOG + 文案成片 + 字幕 + QC + EDL + 发布/素材库
- 环境：Windows / Python 3.11.9 (`.venv`) / ffmpeg_libass.exe / 端口 8765
- 结论：主链路能跑通，但存在 6 个高危问题，其中 3 个会毁片或搬走用户文件，且都很容易复现。

## 验证状态说明

| 标记 | 含义 |
|---|---|
| ✅ 已复现 | 本次走查实际跑出来，有日志/文件/数值证据 |
| 🔍 代码确认 | 逐行读代码确认，逻辑上必然发生，未专门构造运行 |
| 📋 静态审查 | 并行代码审查发现，未逐条实测，修之前建议先复现 |

---

## 一、P0 高危（先修）

### P0-1 任务运行中再点一次，整个工作台死锁 ✅🔍

**现象**：一个任务还在跑时，点任何别的任务/按钮，页面所有轮询停摆，状态永远停在“运行中”，只能杀进程重启。

**原因**：`run_task()` 在持有 `state_lock` 的分支里调用 `log()`，而 `log()` 又要获取同一把不可重入的 `threading.Lock`。第二次点击的线程拿到锁后发现 `running=True`，进入 `log()` 时把自己锁死；该线程永久持锁，之后 `/api/status`、归档、轮询全部阻塞。

**位置**：`workbench.py:44-47`（锁内调用 `log()`），`workbench.py:34-36`（`log` 自己加锁）

**改法**：把“已在运行→提示并返回”的判断移到锁外；或改用 `threading.RLock`；或 `log()` 改为“锁内只 append，锁外再取”。最小改动是前者。

**验收**：任务运行中连点两个任务，`/api/status` 仍在 1s 内返回，两个任务不并发执行。

---

### P0-2 多段 VLOG 的原声全部叠在 0 秒，后半段无声 ✅

**现象**：多段素材出片，开头所有素材的原声同时响，播到最长单段之后就没有原声了；因为 BGM 一直在，听起来只是“有点乱”，不容易发现原声已经废了。

**证据**：用 440Hz 和 880Hz 两段各 4 秒、BGM 静音的受控素材出片：
- 0.5–3.5s：FFT 同时检出 440Hz 与 880Hz（两段原声叠放）
- 4.5–7.5s：RMS = 0（无原声）
- 输出 7.0s，正常应为 4+4−0.5 转场 = 7.5s

**原因**：`audios` 收集的是各段 `p.audio`，这些 clip 的 `start` 都是 0；`CompositeAudioClip(audios)` 默认把所有音轨从 0 开始混，而不是顺序拼接。`concatenate_videoclips` 已经算好的 `final_video.audio` 没有被使用。

**位置**：`vlog_make.py:434-456`

**改法**：直接 `final_video = final_video.set_audio(final_video.audio)`；若要保留“原声单独写出再让 ffmpeg 做闪避”的流程，也要按 `final_video.start_times` 给每段音频 `set_start` 后再合成。

**验收**：两段测试音频出片后，0–4s 只有 440Hz、4–7.5s 只有 880Hz；多段真人素材逐段能对上口型。

---

### P0-3 `/api/rename` 可搬走任意文件，且接口接受 text/plain（本地 CSRF） ✅

**现象 A（路径穿越）**：`old` 参数只拼进 `projects/`，没有校验是否仍在 `projects/` 内。传 `old="../README.md"` 会返回 `{"ok": true}`，README 被移动到 `projects/x.mp4`。绝对路径同理可把磁盘任意文件搬进 projects 再删除/改名。

**现象 B（CSRF）**：服务不校验 `Origin`/`Host`，也不要求 `Content-Type: application/json`；实测 `Content-Type: text/plain` + JSON 请求体照常执行。任意网页可用 `no-cors` 向 `127.0.0.1:8765` 提交 JSON，触发改名、删除、写文案、跑任务。

**位置**：`workbench.py:650-661`（rename），`workbench.py:485-493`（POST 入口），`workbench.py:673-682`（openfolder 无白名单）

**改法**：
1. `rename`/`delete` 先 `Path(old).resolve()`，确认 `projects` 在 parents 里；拒绝分隔符与 `..`。
2. POST 只接受 `application/json`，校验 `Host == 127.0.0.1:8765`，必要时校验 `Origin`。
3. `openfolder` 改为相对目录白名单。
4. 文件名输出统一 HTML 转义（`workbench.html:618-626` 等用 innerHTML 拼文件名，带 `<img onerror>` 的名字会执行脚本）。

**验收**：`old="../README.md"` 返回 400；`curl -H "Content-Type: text/plain"` 返回 415；带引号文件名在成片库正常显示不执行。

---

### P0-4 一键出片“假成功”，且子文件夹素材直接丢 ✅

**现象**：
- 投料口里把素材放在子文件夹：`one_click.py` 用 `rglob` 认出 1 段，`vlog_make.py` 只用 `iterdir` 扫顶层 → 打印“素材文件夹里没有视频”，但 `one_click` 不看返回码，只看到旧的 `vlog_final.mp4` 还在，就打印两遍 `[OK] vlog_final.mp4` 并 `exit 0`。
- 工作台侧靠 mtime 守卫能拦住归档，但用户看到的是“成功 + 没新片”，无法判断问题在哪。

**证据**：`_tmp/inbox2/子文件夹/sub_clip.mp4` 运行结果：
```
[1/3] 找到 1 段素材
[2/3] 自动识别为横屏 16:9
[3/3] 开始剪辑...
[X] 素材文件夹里没有视频
[OK] vlog_final.mp4
[OK] vlog_final.mp4
exit=0
```

**位置**：`one_click.py:26`（rglob） vs `vlog_make.py:373`（iterdir）；`one_click.py:65-79`（不看 returncode、重复 OK）

**改法**：统一遍历规则（都用 `rglob` 或都只顶层）；`subprocess.run` 后校验 `returncode == 0` 且产物 mtime 晚于任务开始；失败 `return 1`；只打一次 `[OK]`。

**验收**：子文件夹素材能正常出片；删掉中间产物后跑失败任务，不再打印 `[OK]`。

---

### P0-5 新机器按 README 装完，核心功能不可用 ✅

**现象**：`requirements.txt` 缺少实际用到的依赖，而 `settings.json` 默认 `voice.engine = "melo"`，`check_env.py` 也只查旧的 9 个包，自检全绿但功能一点就废：

| 缺失依赖 | 影响功能 | 证据 |
|---|---|---|
| `melotts` | 文案成片默认配音引擎；缺它时 `tts_line` 直接 `return None` | `settings.json:24`、`mix_cut.py:104-110` |
| `jieba` | 字幕断句词边界保护（缺失则普通词可能被劈） | `ass_render.py:162` |
| `transformers` | 画面识别 / 画面对配 CLIP | `vision_index.py`、`qc_pairing.py` |
| `auto-editor` | 工具页“去静音”、`start.bat` 菜单 1 | `workbench.py:508`、`start.bat:70` |
| `autocut-sub` | 工具页“按字幕剪辑”、`start.bat` 菜单 2/3 | `workbench.py:509`、`start.bat:90/107/120` |

**叠加问题**：`tts_line` 在 melo 分支失败时**不回落** edge-tts/pyttsx3（文档字符串写的是“失败自动切本地”，实际 `return got` 直接返回 None）。`mix_cut` 收到 None 只 `continue`，缺句的成片仍 `exit 0` 并归档。

**位置**：`requirements.txt`、`check_env.py:37-41`、`mix_cut.py:104-110`、`mix_cut.py:367-368`

**改法**：
1. requirements 补全（或把 melo 改成可选依赖 + 默认 edge）。
2. `tts_line` melo 失败后继续走 edge/pyttsx3 兜底。
3. `mix_cut` 统计失败句数，>0 返回非 0 并标记 fatal。
4. `check_env` 覆盖 melotts/jieba/transformers/auto_editor/autocut，并把端口冲突判 FAIL。

**验收**：干净虚拟环境执行 `一键安装.bat` → `check_env.py` 全绿 → 文案成片能出声、去静音能用。

---

### P0-6 “按拍摄时间排序”其实按文件修改时间，且排序键类型混用 ✅

**现象**：`shot_time()` 从 ffmpeg 日志取 `creation_time` 后，`raw` 实际是 `": 2026-11-17T02:10:21.000000Z"`（带冒号），`fromisoformat` 必失败 → 走 `except` 返回 `str(mtime)`。所以“拍摄时间”从未生效。

**隐藏炸弹**：成功分支返回 `float`、失败分支返回 `str`，一旦解析修好，`sorted` 会在混合素材上抛 `TypeError: '<' not supported between float and str`（同一批素材有的有 creation_time、有的没有时）。

**证据**：对带 `-metadata creation_time` 的文件和普通文件调用 `shot_time`，两者都返回 `str`（`'1795672747.37'` 这种）。

**位置**：`vlog_make.py:81-107`

**改法**：`raw = line.split("creation_time",1)[1].strip().lstrip(": ").strip()`；统一返回 `float`，失败返回 `0.0` 或 mtime 时间戳；对时区做 `tzinfo` 兜底。

**验收**：两条不同 creation_time 的素材按真实拍摄时间排序；混合素材不崩。

---

## 二、P1 功能承诺未兑现 / 会误导用户

### P1-1 `#玩法=` / `#场景=` 单条覆盖完全无效 ✅🔍

- `mix_cut.py` 解析出 `style_name` 后从未使用，传给 `burn()` 的始终是 `SUB_STYLE`（来自 settings）。→ `mix_cut.py:270`、`mix_cut.py:480`
- 即使传了，`ass_render.build_ass()` 在 `template` 非空时无条件 `style = t["style"]`，模板覆盖单条玩法。`settings.json` 默认总有模板，所以 `#玩法=` 是死功能。→ `ass_render.py:381-390`
- 示例 `mixcut/script.txt:2` 写的 `#玩法=bottom-center` 不在四种合法值里，会静默落到“经典大字”，关键词高亮也不再生效（`render_line` 的 else 分支只输出纯文本）。

**改法**：显式 `#玩法=` 优先于模板；对玩法值做白名单校验并告警；`#场景=` 同理。

### P1-2 QC 门禁名不副实 ✅

- 实测对 `抖音支付推广_完整版.mp4`：响度 `-19.7 LUFS`，偏离目标 `5.7 LU`，仍输出 `[结论] 通过`。
- 响度/黑场/字幕三项只产生 `warn`/`skip`，`all_ok` 只统计结构、接触表；响度函数永远不返回 `fail`，`lvl != "fail"` 是死代码。
- 成片旁没有独立 `.ass`（烧录时只写 `_tmp/burnedN.ass`），字幕检查恒 `SKIP`，单行/字号/安全区实际无人验收。

**位置**：`qc_check.py:61-79`、`qc_check.py:155-181`

**改法**：响度偏差 >3 LU 或 `-inf` 判 FAIL；黑场/字幕 warn 计入结论或明确列“未通过项”；烧录后把汇总 ASS 复制/校验并纳入门禁。

### P1-3 大文件传输与进度条 ✅

- `Range: bytes=0-99` 返回 `206`，但 `Content-Range: bytes 0-2733994/2733995`、`Content-Length: 2733995`（把整段发完）。
- `Range: bytes=-500`（后缀范围）不解析，退 `200` 全量。
- `_file()` 和 `/video/` 都是 `read_bytes()` 整文件进内存；成片库每张卡 `<video preload="metadata">` 会触发一次全片传输。
- 后果：成片越大越慢，并发/大文件可能 OOM；拖动进度条会重复整段下载。

**位置**：`workbench.py:376-386`、`workbench.py:462-477`

**改法**：按 64KB 流式写出；完整解析 `start-end` 与 `-N`；`/api/outputs` 加缩略图或限制预览大小。

### P1-4 前端日志/状态/用时串页 ✅

| 问题 | 位置 |
|---|---|
| `publish` 日志映射到 `vloglog`，但按钮在“成片库”，用户看不到任何反馈 | `workbench.html:449`、`workbench.html:384` |
| `statIds` 缺 `qc_script/vision/placard/vlog_sub/oneclick`，`setStat` 兜底取页面第一个 `.badge`，实际写到新手页 | `workbench.html:450`、`workbench.html:535` |
| 用时判断拿中文任务名（“文案成片”）比英文 `'mix'`/`startsWith('vlog')`，永不命中，全部写到工具页 | `workbench.html:580` |
| 任务结束后 `elapsed` 继续累加，显示“已归档 用时 1200s” | `workbench.py:401` |

**改法**：用统一任务注册表按 `kind` 映射页面/日志框/状态条/归档源；`elapsed` 完成时冻结；找不到映射就不写。

### P1-5 输出没有 `+faststart` / `yuv420p` ✅

- `vlog_make.py:466`、`mix_cut.py:502` 的 `write_videofile` 都没有 `ffmpeg_params=['-movflags','+faststart']`，与 Agent.md「视频输出统一 yuv420p + +faststart」不符。
- 影响：网页/平台首帧慢、部分播放器兼容性差。

### P1-6 EDL 渲染不读决策表中的参数 ✅

- 方向取第 3 个 CLI 参数、转场取 settings/环境变量，EDL JSON 里记录的 `params` 完全没参与；表里记横屏、实际可按竖屏渲染。
- `--make-edl` 在 `is_dir()` 判断之前就 `iterdir()`：路径写错时前台直接看到 Python traceback（实测 `FileNotFoundError` 到 `edl.py:128`），错误分类为 `unknown`。

**位置**：`vlog_make.py:334-343`、`edl.py:128`

### P1-7 智能匹配是死代码，显式 `#画面=` 大概率落空 ✅

- 每句几乎都有 `hint`（手写或自动推断），`elif mode in ("智能","zhineng")` 永不执行，`keyword_match` 成为死代码，“智能匹配”实际等同顺序轮播。
- `#画面=` 按“整句子串 in 文件名”匹配；示例脚本写的是长句（“第一视角走进店里”），素材是 `01_花朵.mp4` 这类名字，7 句全不中 → 退回 CLIP 或 `i % len(clips)`。
- 显式指定未命中只打印一行“退回自动配对”，不告警、不阻止出片。

**位置**：`mix_cut.py:382-420`

### P1-8 字幕断行兜底可能劈开关键词 📋

- `split_into_cues` 的“保险”分支在块仍超过 cap 时按 `cap` 硬切，不再走关键词/jieba 保护；而 `_safe_cut` 在“关键词位于行首”时会把切点推到块尾之后，可能超过 cap，正好触发这条硬切。
- `字幕样式配置.py:98` 的 `MAX_KEYWORD_PER_LINE = 1` 全仓无引用，手写多个【】不会裁到每行 1 个。

**位置**：`ass_render.py:263-271`、`字幕样式配置.py:98`

### P1-9 文案成片缺句仍归档 📋

- 任一句 TTS 失败 → `continue`，这一句既无配音也无画面，最终视频照常写出、`exit 0`；工作台按“文件已重写”归档。
- `_无字幕.mp4` 用固定名，归档时只判断存在，不校验是否本次生成。

**位置**：`mix_cut.py:367-368`、`mix_cut.py:491-503`

### P1-10 成片库每次操作都全库算 md5 📋

- `list_outputs()` 对 `projects/` 每个 mp4 流式算 md5；每次任务完成、每次打开成片库都跑一遍。
- 当前 9 条片约 80–110ms，几十条大文件后会明显变慢。

**位置**：`workbench.py:316-340`

### P1-11 启动链无容错 📋

- `启动工作台.vbs` 固定 `Sleep 1500` 后直接开浏览器：慢机端口还没监听 → 连接被拒；MSXMLHTTP 无超时，上个实例死锁时会永久挂住，双击“毫无反应”。
- 端口被别的程序占用时，`pythonw` 无控制台，用户只看到浏览器打开别的页面。

**位置**：`启动工作台.vbs:10-24`

---

## 三、P2 体验与一致性问题

| 问题 | 位置/说明 |
|---|---|
| 成片库卡片塞 6 个按钮，230px 宽被压成竖排（“播/放”各占一行） | `workbench.html:624`、`.ops` 样式；上回截图可见 |
| 无“下载”按钮，只能在文件夹里找；`_无字幕.mp4` 在 UI 中完全不可见 | `workbench.html:618-626`、`workbench.py:330-331` |
| 未定义 CSS 变量 `var(--muted)`，折叠标题颜色不对 | `workbench.html:232`、`workbench.html:248` |
| 工具页 8 个输入框要手输绝对路径；粘贴带引号路径必失败（`start.bat` 会剥引号，UI 不剥） | `workbench.html:304/311/317-318/324/334/344/355/383` |
| 成片库按 `"%m-%d %H:%M"` 字符串排序，跨年会把旧片排前面 | `workbench.py:361` |
| 错误提示关键字 `"ffmpeg"` 会命中任意含 ffmpeg 的日志行，成功日志也被贴“视频处理出错” | `workbench.py:88` |
| 缺 `ffmpeg_libass.exe` 时 `verify_video` 返回“文件不存在”，把环境问题报成成片问题 | `workbench.py:262-264` |
| `print` 输出在 `pythonw` 下没有 stdout，视觉索引提示永远看不到 | `workbench.py:588` |
| `/api/status` 持锁写 socket，慢客户端会拖住其它请求 | `workbench.py:394-403` |
| `check_env.py` 端口两侧都判 OK，永不报冲突 | `check_env.py:82-83` |
| `start.bat` 菜单英文、顺序乱（6 在 1 前）、缺方向选择说明 | `start.bat:14-23` |
| 四段素材混方向时只看第一段定输出方向，其余硬裁；未处理 rotation 元数据 | `one_click.py:32-40`、`vlog_make.py:110-117` |
| ffmpeg 后处理只看临时文件存在不看 returncode，失败时可能用坏临时文件覆盖好成片 | `vlog_make.py:268-271`、`vlog_make.py:308-318` |
| `KEEP_AUDIO=False` 时 BGM 也不混了（BGM 逻辑全在 `if audios:` 内） | `vlog_make.py:435-456` |
| 转场秒数没有上限，短段叠加会把片段吞掉 | `vlog_make.py:423-429` |
| `VideoFileClip` 全程不 close，段数多时句柄/内存线性涨 | `vlog_make.py:406`、`vlog_make.py:450` |
| 坏素材无逐段 try，一段打不开整批失败且不提示是哪段 | `vlog_make.py:406` |
| 场景检测把 <1.5s 的段直接过滤，不并入相邻也不写 keep=false | `media_probe.py:107-113`、`edl.py:100-109` |
| 自动标红用纯子串匹配，无词边界（“服务器”可能标成【服务】器）；数字只标“3”不标“3秒” | `auto_keyword.py:62-77` |
| `publish_pack.py --ass` 的值被当位置参数；ZIP 用 `w` 打包目录旧文件 | `publish_pack.py:115-116`、`publish_pack.py:53-62` |
| `qc_pairing` 全部“无法判断”时仍打印“画面都对上了”并返回 True | `qc_pairing.py:199-213` |
| 缺索引时 `qc_pairing` 退回根目录全局索引（Agent.md 明令禁止） | `qc_pairing.py:69-79` |
| `qc_look` 逐对算汉明距离 O(n²)，长片耗时陡增 | `qc_look.py:85-95` |
| ffmpeg 调用超时未捕获，可能卡死或抛 traceback 无报告 | `qc_check.py:30-33` |
| `vision_index` 见索引即跳过，新增素材不会进索引 | `vision_index.py:117-121` |
| ASS 时间戳四舍五入可能产出 `0:00:60.00` 非法时间 | `ass_render.py:48-51` |
| 生成模板样张手抄模板值，知识干货关键词色与配置不一致 | `生成模板样张.py:25-38` |
| `vlog_segment_sub` 整行一条、不按 cap 断句，字号与主路径不一致 | `vlog_segment_sub.py:43,63-71` |

---

## 四、工程与产品改进建议

### 1. 任务系统（收益最大）— 2026-11-26 已完成 ✅
- 单一全局 `state` + 单任务 → 已加任务队列：`enqueue()` 分配自增 id，`queue_worker()` 守护线程串行取任务跑（保留 `run_task` 不动，天然不并发）。
- 已加“停止任务”按钮（`/api/stop` 杀整棵进程树）+ 清空排队（`/api/queue/clear`）。
- 新增 `/api/queue` 返回当前/排队/最近 30 条历史（含 id、任务名、结果、产物、错误分类）；新手页「任务队列」卡片可视化，header 实时显示排队数。
- 停止语义：清队列 + 置 `_queue_halt`（必须在杀进程前置位，否则 worker 会抢跑队列里下一个）；新任务入队时自动解除 halt。已连测两轮确认停止后无任务偷跑。
- 死锁/日志串页/状态错位/误点四项此前已修，队列层叠加在其上，不破坏原有修复。

### 2. 输入方式
- 工具页现在全部要求绝对路径。建议加“选择文件”按钮（服务端调系统文件对话框）或前端拖拽上传到 `uploads/`。
- 粘贴路径统一 `strip('"')`。

### 3. 成片库 — 2026-11-26 已完成 ✅
- 增加“下载”按钮与无字幕版入口。
- 缩略图已做：`/api/thumb?name=` 用 ffmpeg 抽第 1 帧缩到 320 宽，缓存到 `vlog/_tmp/thumbs/`（缓存名带 mtime+size，片换了自动重抽）；成片库卡片用 `<img loading=lazy>` 显示，点图才播放，不再每张卡 `<video preload=metadata>` 全量拉流。实测缩略图为有效画面、缓存二次命中 0.013s。
- md5 按 `(size, mtime)` 缓存，避免每次全库扫描。
- 排序改用时间戳而非格式化字符串。

### 4. 统一任务注册表
`kind / 中文名 / 所在页 / 命令 / 校验 / 归档源 / 日志框 / 状态条` 集中在一处定义，前后端都从它生成，杜绝 `logIds`、`statIds`、`archive_map`、`names` 四份手工映射漂移。

### 5. 错误处理
- 子进程 traceback 统一兜底为“人话 + 下一步”，至少过滤掉路径栈。
- 所有用户输入路径先 `is_dir()/is_file()` 校验再干活。
- `run_task` 里 `state["logs"]` 的读取放到锁内。

### 6. 首次启动体验
- VBS 轮询端口直到可用（带 10s 超时），失败弹窗提示端口占用/启动失败。
- 首页显示环境自检结果（依赖、ffmpeg、模型、端口）。
- 首次打开说明 golden/EDL 目录会在使用时自动创建，不用先建。

### 7. 打包与测试
- 补全 requirements，并让 `check_env` 与应用实际 import 对齐（可以写一个“冒烟导入”检查）。
- 仓库里 README/Agent.md 点名的 `test_qc_script.py`、`_test_kwcut.py` 不存在，建议补回并接进 `一键安装.bat` 最后一步。
- `requirements.txt` 中文注释建议统一 UTF-8（无 BOM），避免旧控制台下乱码。

### 8. 安全（本地也要做）
- 只接受 `application/json`，校验 `Host`/`Origin`。
- 所有文件操作 `resolve()` 后限制在 ROOT 内。
- 前端所有文件名/日志用 `textContent` 或转义后再拼 HTML。
- `/api/openfolder` 改白名单。

---

## 五、建议修复顺序

| 顺序 | 内容 | 理由 |
|---|---|---|
| 1 | P0-1 死锁 | 一行级改动，代价最大；不修整个工具随时冻死 |
| 2 | P0-2 原声叠放 | 改一处 `set_audio`，直接决定成片音频是否可用 |
| 3 | P0-3 路径穿越 + CSRF | 数据安全，改动集中在一个入口 |
| 4 | P0-5 依赖补齐 + TTS 兜底 + 缺句判失败 | 决定“换台机器能不能用” |
| 5 | P0-4 一键出片成功判定 + 子目录 | 新手第一入口，假成功最伤信任 |
| 6 | P0-6 排序键 + P1-1 玩法生效 | 功能正确性，改动小 |
| 7 | P1-2 QC 门禁 | 让 QC 真正能拦片 |
| 8 | P1-3/4/5 传输、映射、faststart | 性能与观感 |

---

## 六、本次走查记录（证据）

| 操作 | 结果 |
|---|---|
| `check_env.py` | 全部 OK（Python/venv/moviepy/edge-tts/whisper/opencv/numpy/Pillow/pyttsx3/Send2Trash/torch/ffmpeg/libass/字体/端口） |
| 新手一键出片（2 段素材） | 成功：10.3s / h264 1920×1080 / 30fps，归档 `20261126_135605_新手成片.mp4`，记录写入 `projects/项目记录.jsonl` |
| 技术 QC（成片库样片） | `[WARN] 响度 -19.7 LUFS 偏离 5.7 LU`，但 `[结论] 通过` |
| 文案定位体检 | 7 句，`[通过]`，报告写到 `vlog/_tmp/文案体检报告.json` |
| EDL 生成 | 5 段，输出 `edl/edl_20261126_140338.json` |
| EDL 错误路径 | 不存在文件夹 → 前台 Python traceback（`FileNotFoundError`） |
| 设置局部保存 | 只提交 `subtitle.template`，`vlog/voice/brand` 未丢失（合并逻辑正常） |
| 改名/删除 | 正常；但 `old="../README.md"` 也能成功（P0-3） |
| Range 请求 | `bytes=0-99` 返回整段 2.7MB；`bytes=-500` 退 200 全量 |
| CSRF 探测 | `Content-Type: text/plain` 的 POST 被接受 |
| 受控音频测试 | 两段 440/880Hz：输出头部双频叠加、尾部静音（P0-2） |
| 依赖/测试文件盘点 | requirements 缺 5 个实际依赖；`test_qc_script.py` 等测试文件不存在 |

> 副作用说明：走查中移动过的 `README.md` 已按原字节还原；`settings.json`、`mixcut/script.txt` 已还原（597 字节 CRLF）；投料口恢复为空；测试中间件移到 `_tmp/审查残留_20261126/`；测试成片作为证据保留在成片库。

---

## 七、遗留问题修复记录（2026-11-27）

按「遗留问题与解决方案」清单，A/B/C 全部修完并逐项真跑验收：

| 项 | 修法 | 验收结果 |
|---|---|---|
| A5 响度（优先） | `mix_cut.py` 抽 `_post_audio` 逻辑，主片+无字幕版统一 BGM 闪避后调 `vlog_make.normalize_loudness(-14)` | 新片主片 -14.01 / 无字幕 -14.02 LUFS，QC 结论「通过」（原来 -19.6 FAIL） |
| A1 EDL 错误路径 | 工作台 `edl_make` 改走 `vlog_make.py --make-edl`（已有 is_dir 保护）；`edl.py make` 也补 is_dir；batch.py FATAL 加「素材文件夹不存在」 | 传错夹只输出一行中文、exit 1、无 traceback、分类 fatal（原 unknown） |
| A3 发布包反馈 | 成片库加 `liblog/libstat/libelapsed`，TASKS.publish 映射到本页；run() 点发布时展开日志框 | DOM 映射静态确认、真跑发布包 result=ok（9种尺寸+3封面+ZIP全产出） |
| A2 智能匹配 | 把模式判断提前到 `if idx is None`，`if hint` 只打印；有索引走画面不受影响，无索引智能模式才按文件名兜底 | 不建索引跑 zhineng，日志出现 `[智能匹配·文件名兜底]`；顺序模式结果不变 |
| A4 混方向硬裁 | `vlog_make.fit_frame` 加 rotation 读取(PyAV)；宽高比差异>15% 走模糊铺底+原画居中，差异小仍居中裁剪 | 16:9+9:16 混放出片，抽帧确认竖素材人物完整居中、两侧模糊铺底、无变形 |
| B1 无字幕版BGM | 随 A5 统一后处理，无字幕版也走闪避+归一化 | 同上，无字幕版有 BGM 且 -14.02 LUFS |
| B2 QC报告矛盾 | 标题「未通过项」改「待人工确认」；skip 单独输出 `[SKIP]` 不进 warnings | 通过片报告干净无矛盾；响度 FAIL 片仍正确判不通过 |
| B3 一键提示 | one_click 提示改「按多数素材方向判定」 | 文案一致 |
| C1 客户素材夹 | `batch_variants.pick_folder` 的 `i==0` 改 `i==1`（调用从1开始） | 单测第一版用客户夹、第二版用预设夹 |
| C2 一条龙旧片 | 删「projects 最新 AI解说_*.mp4」回退，本次没产物直接判失败 | 静态确认 |
| C3 .webm 漏掉 | `mix_with_index` 从 `mix_cut` 导入 VIDEO_EXT（唯一真相源） | 单测含 .webm、导入关系确认 |

**边界说明**：A4 的 rotation 读取逻辑覆盖 PyAV 12 的两种 side_data 键并从 display matrix 推角度，但本机环境造不出带 rotation 元数据的测试素材（ffmpeg 精简版不支持写 rotate），该项代码已就位、未做真机素材实测；混方向不硬裁已用真实竖素材实测通过。

---

## 八、文案页 5 个实操痛点（2026-11-27，用户截图反馈）

| 痛点 | 根因 | 修法 | 验收 |
|---|---|---|---|
| 改文案点生成仍用旧文案 | runMix 直接 run，文本框没写进 script.txt | runMix/runBatch 先 `await saveScript(false)` | 真跑配音是新文案 |
| AI 写文案后文本框不刷新、保存覆盖 AI 稿 | 刷新靠 doneKey/curKind，切页漏 | 独立 `_scriptStamp` 跟踪 stamp，无条件 loadScript | 真跑 writer 后 script.txt 更新 |
| 品牌文件夹打开空夹 | 前端+白名单写"品牌素材"，真实目录是"品牌" | 两处都改"品牌" | 白名单拒绝旧名、允许新名 |
| 去静音报 No ffmpeg found + 误报 | auto-editor 从 PATH 找 ffmpeg；环境错被套素材格式提示 | workbench 启动 `import env_boot`（把 .venv/Scripts 加进 PATH）+ 命令加 `--ffmpeg-location`；环境错先排除再判素材 | silence result=ok、rc=0、无误报 |
| 选色块字出片仍经典大字 | script.txt 写死 `#玩法=bold-center` 覆盖前端选择 | mix 开始时同步改写 script.txt 的 #场景/#玩法 行 | 日志 override=box，抽帧黄底黑字生效 |

回归：HTML id 去重无重复、JS/Python 语法过。测试状态已还原清理。

---

## 九、审查清单二修复（2026-11-27，用户截图）

| 项 | 修法 | 验收 |
|---|---|---|
| 三.1/四.3 玩法副作用 | workbench 不改写 script.txt，下拉只写 settings.json；mix_cut 烧录 `style_override=style_name or SUB_STYLE`（手写>下拉>模板） | 手写 bold-center 出经典大字、无手写下拉 box 出黄底色块（抽帧确认） |
| 三.2 脚本文件格式被改 | 不再碰 script.txt，无任何重排/换行统一 | script.txt md5 前后不变 |
| 三.4/四.2 状态条误导 | poll + 队列历史按 archive 非空才标"已归档"，否则"已完成" | 去静音 ok/archive=None → 前端"已完成" |
| 四.1 改名/删除断链 | rename/delete 连带 .ass/_无字幕/镜头表/配对报告 + 项目记录 archive 名；_rewrite 保留原行尾 | 5 文件同步改名、记录新名可查旧名0、删除全进回收站+记录清0、行尾字节一致 |
| 三.3 去静音日志噪音 | silence 加 `--no-open`；run_task 过滤 ETA/█/⏳/Warning! 行 | 日志只剩关键步骤+[完成]成功，无英文噪音 |

回归：HTML id 无重复、JS/Python 语法过、5 接口全 200。测试状态已还原清理。

---

## 十、审查清单剩余 14 项（2026-11-27）

| # | 项 | 修法 | 验收 |
|---|---|---|---|
| 8 | QC接触表显示 | QC卡片加 contactImg，完成回调 taskKind==='qc' 显示 | 真跑QC，接触表PNG 784KB 可取 |
| 9 | EDL自动刷新 | 完成回调 taskKind==='edl_make' 调 loadEdls | 真跑EDL ok、kind=edl_make |
| 10 | 日志强制滚 | 距底<30px 才滚（poll+新手页） | 静态确认 |
| 11 | 帮助入口 | /help 路由→help.html + tabs链接 | /help 200 |
| 12 | 音色自动保存 | persistSettings() 出片前落盘 + change 自动存 | 静态确认 |
| 13 | 日志串页 | status 返回 current_kind，前端 s.kind\|\|curKind 路由 | 真跑 silence kind 正确 |
| 14 | 完成入口/卡片发布 | gotoPage()+去成片库按钮+发素材包填入路径 | 静态确认 |
| 15 | 路径选择 | 6处标签改"点选或粘贴相对路径" | 界面文案确认 |
| 16 | 移动端tab溢出 | .tabs overflow-x:auto | CSS确认 |
| 17 | 460MB提示 | 按字幕剪辑加首次下载提示 | 界面确认 |
| 18 | 默认目录去客户化 | visfolder 默认 vlog/clips | 确认 |
| 19 | 转义 | loadInbox/loadClips/showHistory 过 esc() | 静态确认 |
| 20 | 品牌校验预览 | 颜色#RRGGBB双校验+logo存在校验+色块预览 | 非法400/合法200 |
| 21 | 重试按钮/unknown | 无失败禁用+中文分类原因 | 静态确认 |

回归：107 id 无重复、JS/Python 语法过、8接口全200。测试状态已还原清理。
