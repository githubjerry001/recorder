# 录音机 — Windows 11 Recorder（Python 实现）

一个本地优先的 Windows 11 桌面录音机，按 `Recorder-Functional-Spec.md`、`Recorder-Technical-Spec.md` 和 `Recorder-Plan.md` 实现，主界面按本机 Windows 11「录音机」11.2610.2.0 的实际布局重构。使用 Python 3.12、PySide6、sounddevice、FFmpeg 与 faster-whisper 构建。

## 从 GitHub 下载后重新编译

仓库只保存源码、测试、构建脚本和界面资源，不包含 `.venv`、`build`、`dist`、`.artifacts` 或录音数据。在另一台 Windows 11 x64 电脑上安装 64 位 Python 3.12（带 `py` 启动器或已加入 `PATH`），下载/克隆仓库并进入项目根目录后，双击 `compile.bat`（它调用 `build_exe.bat` 的完整构建流程）。脚本会自动创建 `.venv`、安装项目和 PyInstaller 依赖，并调用 `packaging\recorder_onefile.spec` 生成单文件 exe 到 `dist\Recorder.exe`；首次构建需要联网安装依赖。也可以运行 `compile.bat --no-pause` 或 `build_exe.bat --no-pause` 进行非交互构建。

![主界面](docs/screenshots/home-light.webp)

## 界面重构说明

此前版本做成了「首页卡片列表 + 独立录制页 + 独立详情页」，与本机 Windows 11 录音机不一致。当前版本已改为与原版一致的单窗口结构：

- 左侧：`导入文件` 按钮 + 录音列表；选中项显示红色左侧标记，空库时居中显示「开始录制\n以创建文件」。
- 右侧：录音标题、`播放就绪...` 状态、共享 / 更多按钮；下面是与原版一致的时间标尺（`MM:SS:CC`）、八段刻度与角标、黑色波形播放头、浅灰波形、红色录制状态。
- 底部：麦克风选择、红色录制按钮、`00:00:00.00 / 00:00:05` 计时、播放 / 暂停、跳转到开始、速度菜单、`标记` 与下拉。
- 录制中：自动隐藏侧栏和右侧标题栏，切换为全宽红色实时波形、白色停止按钮、当前计时、暂停 / 继续与标记按钮。
- 设置页：`录制格式`、`音频质量`、`应用主题` 三个可展开卡片，以及右侧「关于此应用」栏；格式选项、质量选项和主题选项的文字与系统录音机一致。
- 更多菜单：`重命名录音`、`在文件夹中显示`、`删除录制内容`、`设置`，顺序、图标和分组与系统录音机一致。

**窗口尺寸与原版对齐（2026-12-25 复查）**：系统录音机在本机 200% 缩放下外框实测为 **2048×1343 物理像素**（默认 1024×672 有效像素）。本应用启动时在未显式指定 `QT_SCALE_FACTOR` 的情况下使用 0.8 的有效 Qt 缩放，把原有 1280×840 设计面映射到同尺寸窗口；实测外框 **2047×1343**、CUA 截图均为 **1596×1047**，与系统参考只差 1 个物理像素宽。随后逐项按同一截图尺度校准：导入按钮、选中卡片（含左侧红条位置与高度）、右侧标题、时间标尺、录制按钮、计时字号、播放/暂停按钮、重新开始、速度、标记与设置页三张卡片均与系统参考对齐到数像素内；录制态停止按钮、计时、暂停与标记位置也已单独对齐。

| 录制状态 | 设置页 |
|---|---|
| ![录制状态](docs/screenshots/recording-light.webp) | ![设置页](docs/screenshots/settings-light.webp) |

## 当前功能

| 模块 | 当前实现 |
|---|---|
| 录音列表 | 系统录音机样式侧栏列表、选中红条、日期与短时长格式、空库状态、导入文件（M4A / WAV / MP3 / WMA / FLAC） |
| 录音 | WASAPI 共享模式采集（设备不支持时回退原生采样率/声道）、实时红色波形、暂停/继续写入同一 WAV、添加标记、磁盘检查、停止后异步编码并刷新列表 |
| 格式与质量 | 录制格式：AAC（默认，M4A）、MP3、WMA、FLAC（无损）、WAV（无损）；音频质量：自动、最佳、高、中等；对应 AAC/MP3/WMA 比特率分别为 128k / 192k / 160k / 96k |
| 播放 | 波形点击 / 拖动跳转、时间标尺与播放头、播放/暂停、跳转到开始、速度 0.25× / 0.5× / 1× / 1.5× / 2× / 4×、选中即加载 |
| 标记 | 底部 `标记` 按钮在当前位置添加；下拉面板显示「无标记」或标记列表，点击时间跳转，可编辑备注、删除；标记也会显示在时间轴 |
| 文件管理 | 更多菜单：重命名（实时重名校验并同步重命名文件）、在文件夹中显示、删除（回收站）、设置；右键菜单另提供导出、分享、转录、剪辑等扩展功能 |
| 扩展功能入口 | 右键录音项打开「导出为 M4A / WAV…」「分享」「转录文本…」「剪辑…」「撤销剪辑」「搜索、排序与批量操作…」「高级设置…」 |
| 录音库管理 | 独立对话框：按名称/转录文本搜索、按录制时间/名称/时长排序、按转录状态筛选、全选、批量导出 M4A、批量删除到回收站 |
| 设置页 | 与系统录音机一致的三个 expander 和 About 栏；录制格式 / 音频质量 / 主题（浅色、深色、使用系统设置）立即生效并持久化 |
| 高级设置 | 保存目录、默认 WASAPI 麦克风、自动降噪、转录语言、本地模型、播放音量 |
| 剪辑 | 选区波形预览、保留区间、FFmpeg 重新编码、备份与多步撤销；撤销同时恢复标记、波形和转录缓存 |
| 转录 | faster-whisper 本地离线识别（自动检测 / 简体中文 / 粤语 / English）、分段起止时间、点击跳转并播放、复制文本、成功/失败缓存、模型下载前确认、重试与取消请求 |
| 外观 | WinUI Fluent 风格 QSS、Win11 Mica 云母背景、DWM 圆角、原生深/浅色标题栏与系统主题跟随、Mica 不可用时纯色回退、单色矢量图标 |
| 稳定性 | WAV 持续落盘、会话清单、崩溃后 WAV 头修复与恢复提示、后台任务队列、轮转日志、退出清理 |

### 扩展功能快捷键

由于主界面以系统录音机为基准，搜索/批量/转录/剪辑等原产品功能收在右键菜单和快捷键中，不占用主界面：

- `Ctrl+F`：打开「录音库管理」（搜索、排序、筛选、批量导出/删除）
- `Ctrl+T`：打开选中录音的「转录文本」窗口
- `Ctrl+E`：导出选中录音为 M4A / WAV
- `Ctrl+,`：打开「高级设置」

## 快速开始

要求：Windows 11 x64、Python 3.12 64 位。FFmpeg 二进制由 `imageio-ffmpeg` 提供，无需另外安装系统 FFmpeg。

```powershell
# 在项目根目录
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m recorder
```

也可以使用 `scripts\run.ps1` 启动开发版本。首次安装依赖需要网络；首次使用某个本地转录模型时，应用会在下载权重前说明并征得确认。录音、波形、剪辑和转录都只在本机处理，默认不上传录音或文本。

### 可选环境变量

- `RECORDER_DATA_DIR`：覆盖应用数据根目录（便于隔离测试数据），默认 `%LOCALAPPDATA%\Recorder`。
- `RECORDER_FFMPEG`：指定 FFmpeg 可执行文件路径；打包版本优先使用随包分发的 FFmpeg。
- `RECORDER_DISABLE_MICA=1`：禁用 DWM Mica，使用纯色背景（故障排查或自动化测试）。
- `RECORDER_SUPPRESS_ERROR_DIALOGS=1`：未捕获异常只写日志、不弹出模态窗口（自动化测试/无头环境）。
- `QT_SCALE_FACTOR`：默认由应用设为 `0.8`（若未显式设置），用于匹配系统录音机的实际窗口物理尺寸；显式设置的同名环境变量会覆盖该默认值。

## 测试与检查

完整的实机验收证据、基准数据与未完成项见 [VALIDATION.md](VALIDATION.md)。

```powershell
$env:PYTHONPATH = (Join-Path $PWD "src")
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check src tests scripts
```

当前自动化测试共 78 项，覆盖 SQLite 数据层、设置校验、WAV/FFmpeg 编码/导出/剪辑、五种录音格式、波形提取与聚合、文件命名/重命名/回收站/导入、崩溃恢复、剪辑备份撤销、本地转录缓存/状态/失败/取消、模型下载字节统计、PortAudio 重扫与新设备/新默认麦克风刷新、已删除录音卡片不接收主题信号、标记弹层失效引用回归、剪辑对话框时间范围回归、AppxManifest 清单结构与 MSIX 资源回归，以及采集状态机和无死锁回归测试。测试中不连接真实麦克风；真实麦克风流由界面验证覆盖。

已完成的实际运行验证（2026-12-25，Windows 11 Build 26300）：

- 打开并检查系统「录音机」11.2610.2.0 的空库、已选录音、播放、录制状态、更多菜单、格式/质量/主题选项及设置页，按截图逐项重构布局、字号、间距、颜色和按钮位置。
- 真实 WASAPI 麦克风采集（系统原生 48 kHz 双声道，保存时归一化为 44.1 kHz 单声道 AAC）；通过新界面录制 23 秒与 40 秒录音并成功保存、刷新到侧栏。
- 真实实时红色波形、输入电平缓存、停止/保存流程；新界面下播放/暂停（计时推进到 01.04 秒并切换为暂停按钮）、格式选择（选择 MP3 后写入设置文件）、设置页展开/返回均正常。真实录制中 05.63 秒暂停并等待 1.3 秒，计时保持 05.63 不变；继续后至 10.17 秒停止，保存为 M4A（160,322 字节，侧栏时长 0:10）。
- 五种格式经 FFmpeg 编码均成功：AAC/M4A、MP3、WMA、FLAC、WAV，并分别通过对应测试。
- 在新「转录文本」对话框中用真实 faster-whisper `tiny` 模型重新转录 5.94 秒英文语音，得到两段带时间戳文本并写入缓存；点击第二段后主窗口跳转到 `00:00:03.80` 并开始播放（按钮切为暂停）。
- 默认 `small` 模型 + 中文实测：全新模型目录中首次下载并转录 8.34 秒中文 TTS（`zh`）耗时 23.45 秒（包含模型下载/加载），得到两段时间戳文本并写入缓存。首次输出为繁体字，与「简体中文」选项不完全一致；加入简体普通话提示词后强制重转录（模型已缓存，6.71 秒）输出为「这是一段本地录音机转录测试。」「下午三点开会,请记得带上会议资料。」两段简体文本，缓存已更新并记录 `language=zh`。该修复已加入 `initial_prompt` 与测试断言。
- 粤语转录（`yue`）：高级设置新增「粤语」，切换简体中文与粤语后 `settings.json` 分别持久化为 `zh` / `yue`。使用 Edge TTS 的 `zh-HK` 语音合成三条粤语样本（10.2 / 7.8 / 9.6 秒，位于隔离测试数据目录，不作为真人录音证据），通过新界面用真实 `small` 模型转录 10.2 秒的「问路」样本，约 9 秒后得到三段繁体粤语口语文本「請問地鐵站喺邊度呀?」「行過前面兩個街口就見到啦。」「多謝你幫手。」并写入缓存；日志记录 `language=zh requested_language=yue`。内置 tiny/base/small 的词表没有粤语输出 token，因此粤语选项实际使用受支持的 `zh` token 加粤语口语提示词；不使用提示词时模型可能改写成普通话或带粤语用词的混合输出。见 [VALIDATION.md](VALIDATION.md#2026-12-25-粤语转录支持与验证)。

  ![冻结 exe 的粤语转录结果](docs/screenshots/cantonese-transcript.png)
- 在新界面中实际打开并操作「录音库管理」（搜索无结果为 0 条、恢复搜索为 1 条、全选后启用批量导出/删除）、「高级设置」和「剪辑录音」对话框；核对更多菜单的四项及分隔线、触发「设置」进入设置页，并核对速度菜单六档与 2× 选择生效。
- 在可丢弃数据副本中走完新界面文件管理流程：重命名对话框改名为 `Renamed Flow Recording` 并同步重命名文件；导出 5.94 秒 WAV（523,854 字节，pcm_s16le）；剪辑对话框选择 `1.0–4.5` 秒后录音时长变为 3.5 秒；撤销剪辑后恢复 5.94 秒，成功提示为「已撤销剪辑」且无错误。回归中发现并修复了剪辑对话框开始时间上限误设为 0、导致开始时间无法大于 0 的缺陷。
- 「高级设置」中实际切换自动降噪（关→开）、转录语言（自动→English）、本地模型（small→tiny），点击「完成」后从 `settings.json` 重新读取确认三项均已持久化；播放音量滑块从 80 调到 55 后运行时输出音量为 0.55（仅当前会话生效，设置文件中没有 playback_volume 字段）。
- 设置页「应用主题」从浅色切到深色后，`theme.dark=True`、运行模式为 `dark`、`settings.json` 的 theme 持久化为 `dark`；通过实际窗口截图确认暗色 Mica 背景下侧栏、标题、波形、计时和底栏对比正常。
- 播放画布鼠标交互：在 5.94 秒录音上点击波形 `x=1000` 后计时变为 `00:00:03.13`、黑色播放头与该处对齐；从 `x=1000` 拖动到 `x=600` 后计时变为 `00:00:00.92`，播放头随拖动实时定位，两个标记仍显示在对应时间位置。
- 本机启动与内存基准（Python 源码启动，数据目录含 1 条 5.94 秒录音）：首次窗口可见 3.21 秒，随后两次均为 2.06 秒；启动约 2 秒后总工作集约 173–174 MB（其中界面进程约 169 MB，首次 Private Memory 约 325 MB）。窗口可见后波形与状态仍会异步加载，完整就绪时间略晚；该结果未达到功能规格中 `<1.5s` 的冷启动目标。冻结 exe、2 小时长录音与低内存播放基准尚未测量。
- 启动路径优化与复测：设置页改为首次点开「设置」时才构建；`sounddevice`/PortAudio 改为首次设备操作时再导入，麦克风枚举延后到首帧之后约 300 ms（此前短暂显示「正在查找麦克风…」，随后替换为真实设备名，已实测显示 `麦克风阵列 (Surface High Definition Audio)`）。同一进程内分段计时显示，从解释器开始执行到主窗口 `show` 完成由 1.73 秒降至 1.42 秒；外部测得的最终版本窗口可见时间两次为 1.80 秒和 2.04 秒（测量存在运行间噪声），仍高于 `<1.5s` 目标。启动约 2 秒后工作集约 173 MB，较优化前基本持平；自动化测试和主题切换回归均通过。
- 长音频实测（FFmpeg 合成的 2 小时 AAC，29.36 MB，7200.0 秒）：`compute_waveform` 生成 **720,000** 个 float32 峰值，耗时 6.1 秒，Python 追踪峰值内存 12.11 MB；对全时长聚合为 512 列约 3.48 ms/次（100 次 0.348 秒）。在全新数据目录中由界面首次扫描入库并进入「播放就绪...」耗时 4.62 秒；已保存波形后再次打开并恢复完整播放状态为 1.96 秒，工作集 172.9 MB（未随 2 小时时长显著增长）。这不是 2 小时实时麦克风录制测试，录音持续写入/磁盘增长与长时间事件循环稳定仍需真实 2 小时录制验证。
- 标记弹层：使用最终录音数据打开带两个标记的弹层，验证时间按钮与备注显示；点击 `00:00:02` 后主窗口播放位置为 2.0 秒。回归中发现弹层自动销毁后残留 Python 引用会抛 `RuntimeError`，已修复并加入自动化回归测试。

## 工程结构

```text
src/recorder/
  app.py                 应用入口、服务构建、全局异常处理
  context.py             页面共享的服务容器
  models.py              录音、标记、波形与转录数据模型
  paths.py               用户目录与 Windows“文档”已知文件夹
  data/database.py       SQLite schema、迁移、仓储、事务
  audio/capture.py       WASAPI 采集、WAV 缓存、实时峰值/电平、暂停恢复
  audio/ffmpeg.py        FFmpeg 编码、探测、导出、剪辑、转录用解码
  audio/waveform.py      流式峰值提取与视口聚合
  audio/playback.py      QMediaPlayer 适配器
  services/settings.py   设置校验与 JSON 原子写入
  services/files.py      命名、导入、重命名、回收站、保存（五种格式）
  services/editing.py    剪辑、备份与撤销
  services/recovery.py   崩溃会话扫描、WAV 头修复与恢复
  services/transcribe.py faster-whisper 本地转录与缓存
  ui/recorder_window.py  系统录音机样式单窗口与全部交互
  ui/reference_widgets.py 时间轴、波形、圆形录制/播放按钮、单选行、设置卡片头部、列表项
  ui/reference_settings.py 设置页与 About 栏
  ui/reference_extras.py 高级设置、录音库管理、转录文本对话框
  ui/theme.py, icons.py, mica.py, dialogs.py  主题、矢量图标、DWM Mica、通用对话框
tests/                   pytest 单元与真实 FFmpeg 集成测试
packaging/               PyInstaller spec、MSIX 清单与打包脚本
scripts/                 启动、测试、资源生成、打包辅助脚本
```

## 打包

### 单文件 exe（build_exe.bat）

在项目根目录双击 `compile.bat`（或 `build_exe.bat`）即可生成**一个可直接运行的单文件 exe**：`dist\Recorder.exe`。脚本会自动创建 `.venv`（若不存在）、检查/安装 `.[build]` 依赖，并调用 `packaging\recorder_onefile.spec` 进行 PyInstaller onefile 打包；安装依赖时若 PATH 中存在 `uv` 会优先用 uv（复用缓存、放宽 HTTP 超时），失败自动回退到 pip。也支持 `compile.bat --no-pause` / `build_exe.bat --no-pause` 用于非交互构建，构建日志默认显示在窗口中。依赖只安装实际需要的 PySide6-Essentials 与 PySide6-Addons（QtMultimedia），不再拉取未使用的 WebEngine/PDF。

本轮已实际运行 `compile.bat`（由全新 GitHub 克隆构建）并成功产出 `dist\Recorder.exe`：**190,364,791 字节**，SHA-256 `79e0d9aae8cae26c000007c0e96adad4393cfb46bd8f0afaf38940c79f558b1d`。单文件归档内已核对包含 `imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v9.0.2.exe`、`PySide6\plugins\platforms\qwindows.dll`、QtMultimedia、ctranslate2、tokenizers、av、hf_xet（含 `hf_xet-1.8.2.dist-info` 元数据）、`faster_whisper\assets\silero_vad_v6.onnx` 及 PYZ 中的 `faster_whisper` / 全部 Recorder 模块；目标电脑不需要安装 Python、`.venv` 或系统 FFmpeg。本地转录模型不随 exe 内置，首次转录时按选择下载到应用数据目录。应用数据根目录默认是 `%LOCALAPPDATA%\Recorder`；若当前 Windows 会话拒绝访问该目录，应用会自动回退到可写的数据目录（冻结版为 exe 旁 `RecorderData`，源码版为项目根 `RecorderData`，最后才是临时目录），避免启动时因 AppData 权限失败。

**全新克隆编译实测（2026-12-25）**：`git clone` 最新仓库到空目录（无 `.venv`/`dist`/`build`），运行 `compile.bat --no-pause`，成功创建 `.venv`、安装依赖、运行 PyInstaller，退出码 0；生成的 `dist\Recorder.exe` 为 190,364,791 字节（SHA-256 同上），并实际启动显示主窗口和麦克风。依赖已收窄为 PySide6-Essentials + PySide6-Addons，不再下载未使用的 WebEngine/PDF。脚本优先使用 `uv`（若 PATH 中有）并自动回退 pip；本机实测通过 `UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple` 使用可用的清华镜像完成下载，若另一台机器 PyPI/默认源很慢而装有 uv，可在运行前设置同名的 `UV_DEFAULT_INDEX` 环境变量指向可用镜像；仅用 pip 时遵循 pip 自己的 index 配置。首次安装需联网并可能需要数分钟。

**单文件临时目录修复与实测**：受限会话的 AppData Temp 不可写时，PyInstaller bootloader 曾弹框 `Could not create temporary directory!`。`packaging\recorder_onefile.spec` 现已设置 `runtime_tmpdir="."`，让单文件在启动时的当前目录创建 `_MEI...` 并在退出时清理（不再依赖不可写的 `%TEMP%`）。修复后在不覆盖 TEMP、不经过 `Start-Process` 的情况下，从 `dist` 直接启动同一个 exe，成功看到 bootloader 与 Recorder 子进程、`dist\_MEI...` 解压目录、RecorderData 日志和“录音机”主窗口（识别到麦克风）。随后**只复制 Recorder.exe** 到另一个不含其他文件的目录再次启动，窗口、麦克风、日志与解压同样正常，证明它不依赖项目目录或 `.venv`。

**保存目录回退（2026-12-25 修复）**：默认保存目录 `OneDrive\Documents\Recordings` 可能因 OneDrive/ACL/受限会话而不可写，FFmpeg 会报 `Permission denied`。`SettingsService.ensure_save_directory()` 现在会实际创建并写探针校验；配置目录不可写时自动回退到设置文件所在应用数据根目录的 `Recordings` 并持久化该路径，启动、开始保存和恢复孤儿录音前都会调用它。已用重建后的 exe 实测：启动时日志记录 `save_directory_fallback`，录制 3.71 秒后成功生成 `.m4a`（缓存随后清理），界面显示录音正常，无 Permission denied。现有 72 项测试全部通过，其中新增了不可写保存路径自动回退并持久化的回归测试。

**转录等待与下载进度（2026-12-25 修复）**：`small` 模型首次下载为 483,546,902 字节（约 461 MB），实测耗时约 3 分钟；期间旧界面只显示“正在准备本地转录…”，容易误以为卡死。转录弹窗现在每 0.5 秒读取 Hugging Face 的 `.incomplete` 文件，实时显示模型名、已下载大小和已等待时间，下载完成后切换为“正在加载模型并识别语音…”，识别阶段继续显示百分比；取消请求也会在进入推理前再次检查。单文件构建已加入 `hf_xet`（`pyproject.toml` 与两个 PyInstaller spec 的 hiddenimports），冻结包内确认存在 `hf_xet\hf_xet.pyd`，避免再次回退到慢速普通 HTTP。模型缓存后，已对 14.82 秒录音完成真实 `small` 模型推理（3 段带时间戳文本写入数据库并显示在转录文本弹窗中）；重建后的 exe 重新打开该弹窗显示“已在本机完成转录”。现有 73 项测试全部通过（新增下载字节统计测试）。

**冻结包 VAD 资源修复（2026-12-25）**：上一版单文件 exe 在推理时因缺少 `faster_whisper\assets\silero_vad_v6.onnx` 报 `NoSuchFile`，界面显示“本地转录失败”。两个 PyInstaller spec 现在都通过 `collect_all("faster_whisper")` 收集其资源；重建后的单文件归档已确认包含该 ONNX 文件。实际在冻结 exe 的转录弹窗点击“重试转录”，日志显示 `VAD filter removed 00:03.952`、`Detected language 'zh' with probability 0.92`、`transcription_completed segments=3`，约 9 秒后界面显示“已在本机完成转录”。自动测试（当时 73 项）全部通过。

**全面回归审计（2026-12-25 晚）**：冻结 exe 在独立数据目录中重新验证了实际录音 4.33 秒（暂停/继续/停止保存）、播放/暂停/跳回起点、两个标记、`small` 转录 1 段、设置页格式/质量/主题选项、深色与浅色切换、高级设置降噪持久化；另外用真实文件重命名/导出 WAV+M4A/再导入/剪辑 2 秒/撤销/回收站删除均通过。审计中发现并修复了切换主题后已删除录音卡片仍收到 `theme.changed` 导致 `Internal C++ object already deleted` 的崩溃（改为 QObject 绑定方法并新增回归测试）。还补齐 `hf_xet` 的 dist-info 元数据，冻结 exe 日志确认启用 `xet-read-token`，并首次实际下载 tiny 模型（进度文案显示已等待时间和已下载 MB，下载完成后识别成功）；无缓存时 Xet 阶段字节未写入 `.incomplete`，界面显示“正在下载…正在接收模型数据”及递增等待时间。最终 74 项测试通过。

**蓝牙耳机热插拔与真实录音（2026-12-25 修复）**：PortAudio v19.7 会缓存设备列表，蓝牙耳机在应用启动后接入时仅 `query_devices()` 看不到新端点。`list_input_devices(rescan=True)` 现在会在没有录音流时安全地 `_terminate()`/`_initialize()` PortAudio 后再枚举（实测一次约 37–43 ms）；RecorderWindow 监听 `QMediaDevices.audioInputsChanged` 并保留每 5 秒兜底重扫，仅在库界面执行，录音期间不会打断输入流；菜单打开、开始录音、结束录音、关闭高级设置时也会重扫。新增“重扫重启 PortAudio”“新蓝牙默认设备到来后底部标签自动更新”两项测试，测试总数 76。冻结 exe 实测：从麦克风菜单选中 `耳机 (Newmine)` 后底部标签更新且 `default_input_device` 持久化；录制 3.26 秒日志记录 `device=耳机 (Newmine) device_index=15 samplerate=48000 channels=2`，保存 51,951 字节 M4A；FFmpeg 解码后峰值约 0.0167、RMS 约 0.00107（每秒 RMS 均非零），波形和播放就绪界面正常。说明：物理断开/重连蓝牙耳机未在本轮自动化环境执行；热插拔由 PortAudio 重扫、Qt 设备变更信号及模拟设备到来测试验证，真实蓝牙耳机为已连接状态下的选择和录音实测。

**粤语转录支持（2026-12-25）**：高级设置的转录语言现在包含「自动检测 / 简体中文 / 粤语 / English」；选择「粤语」时使用 `zh` token 加粤语口语提示词，因为 tiny/base/small 不支持 `yue` 输出 token。重建后的 `dist\Recorder.exe` 为 **194,727,140 字节**，SHA-256 `f12cc0a2091fbaf49a99a9fdf75d3ed9d49f5bed626c358fc5f8e7653d5d783e`；已在冻结 exe 中用全新隔离数据目录、真实 `small` 模型完成 10.2 秒粤语 TTS 样本转录并显示三段繁体口语文本。当前自动化测试 **78 项**全部通过；完整证据与范围说明见 [VALIDATION.md](VALIDATION.md#2026-12-25-粤语转录支持与验证)。

该 exe 尚未代码签名。本机经用户明确授权，通过 UAC 提权关闭了“检查应用和文件”（`HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\SmartScreenEnabled=Off`、`HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\AppHost\EnableWebContentEvaluation=0`、策略 `EnableSmartScreen=0`），Windows 安全中心显示该开关为关闭，随后直接启动成功。关闭前该检查会拦截这个 exe。复制到**其他电脑**后若该电脑的 SmartScreen 仍开启，请先签名或按同样方式关闭该电脑的应用检查；本机当前已关闭，可在 Windows 安全中心重新开启。

在未关闭 SmartScreen 的受限会话里也可以双击项目根目录的 `启动录音机.bat`：它用本地 `.venv\Scripts\pythonw.exe -m recorder` 启动同一份应用（已实测可打开窗口）。该方式要求项目目录和 `.venv` 仍在原位。

### 免 SmartScreen 的便携文件夹版（Recorder-Portable）

若需要“直接双击 exe 就能运行，并能复制到别的目录或其他 Windows 电脑”，使用 `dist\Recorder-Portable\Recorder.exe`：这是一个便携文件夹，`Recorder.exe` 是 `Python Software Foundation` 官方签名的 Python 3.12.10 嵌入式运行时改名后的启动器，旁边的 `python312._pth` 与 `sitecustomize.py` 会自动启动本应用，`Lib\site-packages` 带全部依赖（约 1.1 GB、约 1.1 万个文件）。已实测从 `dist\Recorder-Portable` 直接启动出现主窗口、识别麦克风；把整个文件夹移动到 `.artifacts\Recorder-Portable-relocated-test` 后再次直接启动也成功，无硬编码项目路径。**复制时必须复制整个 `Recorder-Portable` 文件夹，不能只复制其中的 `Recorder.exe` 到没有运行时文件的目录。** 这不是单文件，也不依赖项目根目录的 `.venv`；目录内 `使用说明.txt` 有同样说明。

单文件 `dist\Recorder.exe` 仍是 PyInstaller 版本；实验表明即使使用本机自签名证书使 Authenticode 状态为 Valid，SmartScreen 仍会因没有信誉而拦截。本机实验证书和信任项已全部撤销，系统未留下自定义信任根。要让**单个 exe** 在任意电脑不弹 SmartScreen，只能由发布方取得公共受信任的代码签名证书（如商业代码签名证书/受支持的代码签名服务）并签名，或通过 Microsoft Store 分发；当前仓库无法在不改变系统安全设置的情况下生成这样的签名。上面这个免关闭安全设置、正在直接运行的便携文件夹版可作为替代。

### onedir 与 MSIX

`packaging\recorder.spec` 用于 PyInstaller onedir 构建；`packaging\windows\build_msix.ps1` 会调用 PyInstaller、MakeAppx 和可选的 SignTool，生成 MSIX（需签名后才可安装）。

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[build]"
powershell -ExecutionPolicy Bypass -File .\scripts\build_onedir.ps1
# 安装 Windows SDK（含 MakeAppx / SignTool）后：
powershell -ExecutionPolicy Bypass -File .\packaging\windows\build_msix.ps1
# 或者指定已有的 SDK 工具目录：
powershell -ExecutionPolicy Bypass -File .\packaging\windows\build_msix.ps1 -SkipPyInstaller -SdkToolsPath <SDK工具目录>
```

本轮已实际执行 PyInstaller 6.22.3 的 onedir 构建并成功产出 `dist\Recorder\Recorder.exe`（约 485 MB，包含随包 FFmpeg、Qt 多媒体/平台插件和 ctranslate2 等本地运行时）。由于该可执行文件尚未签名，首次自动启动被 Windows SmartScreen 安全提示拦截；已中止该次启动，未绕过系统安全提示，冻结包的运行时冒烟需要在用户批准启动或完成签名后验证。

MSIX 已使用 NuGet `Microsoft.Windows.SDK.BuildTools` 10.0.28000.3231 的 MakeAppx 实际生成：`build\msix\Recorder.msix`（约 200.8 MB，未签名；另有 `build\msix\Recorder-unsigned.msix` 副本）。构建过程中修复了清单两处 schema 问题：`Wide310x150Logo` / `Square310x310Logo` 移入 `uap:DefaultTile`，并补上 `uap:SplashScreen`；受限能力 `rescap:Capability` 排在 `DeviceCapability` 之前。`build_msix.ps1` 新增 `-SdkToolsPath` 参数以使用非系统安装的 SDK 工具。用 Python `zipfile` 验证包内 407 个条目 CRC 全部通过，包含 `AppxManifest.xml`、`[Content_Types].xml`、`AppxBlockMap.xml`、`Recorder/Recorder.exe` 和随包 FFmpeg。该包未经签名，不能直接侧载安装。

签名链路本轮尝试了临时自签名代码签名证书（`CN=Recorder Development`，仅存在于 CurrentUser\My 并在测试后删除，未加入信任存储），并尝试 NuGet BuildTools 的 SignTool 10.0.28000/10.0.26100 及 Microsoft WinApp CLI 0.9.0。SignTool 报 `Store::ImportCertObject()` 失败（0x80090010）或文件格式无法识别；WinApp CLI 则无法读取/生成证书并报“拒绝访问”（也无法写入默认家目录下的 `.winapp` 缓存）。当前会话的目录/证书存储访问限制可能是这些失败的原因，不能据此判定完整 SDK 的签名工具本身不可用。没有产出已签名 MSIX。正式签名建议在正常权限的桌面会话中使用完整 Windows SDK 的 SignTool、受信任的开发/发布证书并配置时间戳。

生产分发前请阅读 `THIRD_PARTY_NOTICES.md`：开发环境 `imageio-ffmpeg` 自带的 FFmpeg 是 GPLv3 构建；如不希望按 GPLv3 分发 FFmpeg，可将 LGPL 构建放到 `vendor\ffmpeg\ffmpeg.exe`，PyInstaller spec 会优先打包它。MSIX 的签名证书与应用标识也需由发布方替换。

## 尚未完成 / 已知限制

- 界面已按系统录音机 11.2610.2.0 的主界面、录制状态和设置页重构，并对齐了默认窗口物理尺寸与各主要控件位置（见上方窗口尺寸说明）。当前保留 Qt 原生标题栏，因此标题栏内图标/标题起始位置比系统自定义标题栏略靠左；系统设置页把返回箭头画在标题栏内，本实现把同一箭头放在内容区左上角（紧贴标题栏下方）。这是目前最明显的残余视觉差异。「关于此应用」的版权与许可链接使用本应用自有文案，不冒充 Microsoft。
- 右键扩展菜单、独立对话框（搜索/批量/转录/剪辑/高级设置）是为保留原功能说明书要求而增加的入口，不属于系统录音机原有界面；主界面、底栏和系统菜单保持原版布局。
- PyInstaller onedir 与未签名 MSIX 均已成功生成；未签名 exe 触发 Windows SmartScreen，冻结包自动启动验证未完成；MSIX 尚未完成签名和安装验证（临时证书签名尝试未成功）；当前可直接从源码运行。
- “分享”调用当前在缺少 WinRT 投影时回退为复制文件路径并提示，系统分享面板尚未接通。
- 转录服务的真实模型下载与推理已用 `tiny` 英文、默认 `small` 简体中文和 `small` 粤语验证；`small` 英文效果仍未单独实测。中文固定为 `zh` 时通过提示词稳定输出简体；自动检测到中文时不加该提示词，可能仍为繁体。粤语固定使用 `zh` token 与粤语口语提示词，因为 tiny/base/small 没有 `yue` 输出 token；输出为繁体口语，但语音识别仍可能出现同音字或个别措辞偏差，不等同于人工校对的逐字稿。
- 2 小时合成音频的波形提取、聚合并载入已实测；2 小时实时麦克风连续录制、长时间磁盘写入和录音期间事件循环稳定性仍未验证。冷启动未达 `<1.5s` 目标（外部窗口可见约 1.8–2.0 秒）。
- 文件损坏的检测发生在选中录音并读取音频参数时；侧栏不会在启动时逐个解码做损坏检测。
- 在线转录适配器有意未启用；v1.0 默认且目前只提供本地转录。
- `imageio-ffmpeg` 提供的开发期 FFmpeg 为 GPLv3 构建，详见第三方声明；正式分发前需替换或履行相应许可义务。
