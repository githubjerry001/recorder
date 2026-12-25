# 录音机 — Windows 11 Recorder（Python 实现）

一个本地优先的 Windows 11 桌面录音机。主界面按 Windows 11「录音机」11.2610.2.0 的实际布局校准，使用 Python 3.12、PySide6、sounddevice、FFmpeg 与 faster-whisper 构建。当前版本 **1.0.0**，对应源码含简体中文、粤语和 English 转录选项、转录音频播放时的当前段高亮与滚动跟随，以及蓝牙耳机热插拔重扫、保存目录回退等稳定性修复。

![主界面](docs/screenshots/home-light.webp)

**文档（均按当前代码整理）**

- [功能说明书](Recorder-Functional-Spec.md)：谁会用什么功能、所有界面行为、错误与恢复、语言/格式边界、验收追踪。
- [技术规范说明书](Recorder-Technical-Spec.md)：架构、模块、数据库、采集状态机、FFmpeg 参数、剪辑恢复、转录提示词、线程、打包配置。
- [开发计划](Recorder-Plan.md)：在另一台机器按依赖重建的里程碑、退出标准、风险登记与交付清单。
- [验证记录](VALIDATION.md)：实机与冻结 exe 证据、数值、已知失败与修复历史；[第三方声明](THIRD_PARTY_NOTICES.md)。

## 从 GitHub 下载后重新编译

仓库只保存源码、测试、构建脚本和界面资源，**不包含** `.venv`、`build`、`dist`、`.artifacts`、录音、数据库、模型或证书。在另一台 Windows 11 x64 电脑上：

1. 安装 **64 位 Python 3.12**（带 `py` 启动器或 `python` 在 PATH）。
2. 克隆/下载仓库并进入项目根目录，首次安装需要联网。
3. 双击 `compile.bat`，或命令行运行 `compile.bat --no-pause`（等同 `build_exe.bat --no-pause`）。

脚本自动创建 `.venv`、检查 Python 3.12、安装项目及 PyInstaller 构建依赖，并调用 `packaging\recorder_onefile.spec` 生成**一个** `dist\Recorder.exe`。若 PATH 有 `uv` 会优先用其安装（`UV_HTTP_TIMEOUT=600`），失败回退 pip；已存在且依赖可导入的旧 `.venv` 不会自动重装，所以首次干净构建建议全新克隆且不复制旧环境。下载慢时可设 `UV_DEFAULT_INDEX` 指向可用 PyPI 镜像，或配置 pip 自己的 index；项目不写死镜像。当前主构建脚本不生成后述的便携文件夹/MSIX/onedir。

生成物目标机器不需要安装 Python、`.venv` 或系统 FFmpeg。应用默认把数据放进 `%LOCALAPPDATA%\Recorder`，不可写时自动选择可写回退；FFmpeg 来自 `imageio-ffmpeg`，本地转录模型不内嵌 exe，首次转录时下载到应用数据目录。

## 当前功能

| 模块 | 当前实现 |
|---|---|
| 录音列表 | 系统录音机式侧栏、选中红条、日期/时长、空库提示；顶部“导入文件”支持多选 M4A/WAV/MP3/WMA/FLAC；启动时后台扫描保存目录 |
| 录音 | 真实 WASAPI 输入采集（共享模式；不支持时回退原生采样率/声道），红色实时波形、暂停/继续同一文件、录制中标记、磁盘保护、停止后异步编码并刷新列表 |
| 音频格式与质量 | AAC（默认，M4A）、MP3、WMA、FLAC（无损）、WAV（无损）；自动/最佳/高/中等对应有损码率 128/192/160/96 kbps，无损忽略质量；保存输出 44.1 kHz 单声道 |
| 播放 | 点击/拖动波形定位、时间标尺/播放头、播放/暂停、重新开始、速度 `0.25/0.5/1/1.5/2/4 ×`；选中即加载；到末尾停止归零 |
| 标记 | 底部“标记”按钮在录制中或库播放位置添加；下拉面板显示标记列表、点击跳转、编辑备注或确认删除；波形有红色投影；录制中草稿保存时一并入库 |
| 文件管理 | 更多菜单：重命名（磁盘文件与数据库同步）、在文件夹中显示、删除到回收站、设置；右键另有扩展入口 |
| 设置页 | 三个可展开卡片 + “关于此应用”：录制格式、音频质量、应用主题（浅色/深色/跟随系统）即时生效并持久化；许可/第三方入口尝试打开仓库内文档，单文件未内嵌这两份文档时提示未找到 |
| 高级设置 | `Ctrl+,` 或右键：保存位置、默认 WASAPI 麦克风、自动降噪（FFmpeg `afftdn=nf=-25`）、转录语言、本地模型、播放音量（仅当前会话） |
| 录音库管理 | `Ctrl+F`：按名称/转录文本搜索、按时间/名称/时长排序、按转录状态筛选、全选、批量导出 M4A、批量移入回收站 |
| 导出与剪辑 | `Ctrl+E`（或右键单项菜单）导出 M4A/WAV，默认路径沿用源扩展名；右键“剪辑…”按选区预览保留区间，备份、重新编码、多步撤销（最多5个备份），撤销同时恢复标记/波形/转录缓存 |
| 转录 | `Ctrl+T`：faster-whisper 本地推理（自动检测 / 简体中文 / 粤语 / English；tiny/base/small，默认 small）；整段解码音频、不沿用上一窗口的生成文本，避免静音过滤漏掉真实语音；带时间戳分段、点击跳转播放、播放时当前段高亮并自动滚动跟随、复制、缓存/重试/取消；首次模型下载确认与进度 |
| 崩溃恢复 | 持续无缓冲写采集 WAV + 原子会话清单；启动发现未完成会话可修复 WAV 头并恢复、稍后处理或丢弃缓存 |
| 外观与稳定 | WinUI 风格 QSS/调色板、可选 Mica/DWM、主题系统跟随与不可用回退、单色矢量图标；后台任务队列、轮转日志、全局异常处理；绑定方法连接防止切换主题时访问已删除卡片 |

主界面以系统录音机外观为基准；搜索/批量/转录/剪辑等扩展入口在右键菜单、独立对话框和快捷键中，不占主界面布局。

### 快捷键

- `Ctrl+F` 录音库管理（搜索、排序、筛选、批量导出/删除）
- `Ctrl+T` 选中录音的转录文本
- `Ctrl+E` 导出选中录音（仅 M4A/WAV；默认沿用源扩展名，M4A 源默认 M4A）
- `Ctrl+,` 高级设置

## 快速开始（源码运行）

要求 Windows 11 x64 与 64 位 Python 3.12。依赖由 `pyproject.toml` 声明。

```powershell
# 在项目根目录
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m recorder
```

也可双击 `启动录音机.bat` 或用 `scripts\run.ps1` 启动现有 `.venv` 的源码版。运行测试和打包另分别需要 `.[dev]` 与 `.[build]`。首次安装和首次使用所选本地模型需要联网；模型下载前会确认并显示历史等待/进度。录音、波形、剪辑与识别在本机处理，不上传录音或文本。

### 环境变量

| 变量 | 作用 |
|---|---|
| `RECORDER_DATA_DIR` | 覆盖应用数据根目录（数据库、设置、缓存、日志、备份、模型）；隔离测试时在启动前设置 |
| `RECORDER_FFMPEG` | 指定 FFmpeg 可执行文件路径；解析顺序见技术规范 |
| `RECORDER_DISABLE_MICA=1` | 禁用 DWM Mica，回退纯色背景，便于排障/自动化 |
| `RECORDER_SUPPRESS_ERROR_DIALOGS=1` | 全局未捕获异常只写日志、不弹模态框，便于自动化 |
| `QT_SCALE_FACTOR` | 未显式设置时程序默认 `0.8` 以对齐开发机系统录音机物理尺寸；显式设置可覆盖 |

### 数据与隐私

- 默认根 `%LOCALAPPDATA%\Recorder`（不可写按技术规范回退）；`recorder.db` 是 SQLite 元数据，`settings.json` 是设置；`Cache` 采集/临时缓存，`Logs` 轮转日志，`Backups` 剪辑备份，`Models` 本地模型。
- 默认保存目录是 Windows“文档”已知文件夹下 `Recordings`；若不可写则实际验证并回退到设置文件旁 `Recordings` 后保存，避免保存时 `Permission denied`。只影响新录音，不移动已有文件。
- 日志只含运行诊断元数据（设备名/采样率、段数/语言/耗时等），不写录音正文或转录文本；除依赖/模型下载外无网络功能，无账号与遥测。

## 测试与验证

```powershell
# 在项目根目录，已有开发依赖
$env:PYTHONPATH = (Join-Path $PWD "src")
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check src tests scripts
.\.venv\Scripts\python.exe -m compileall -q src tests
# 或运行 scripts\test.ps1（pytest + ruff）
```

当前自动化测试 **80 项全部通过**。覆盖：SQLite schema/CRUD/事务、设置校验/回退、路径、WAV/FFmpeg 五种格式编码/导出/剪辑、波形提取/聚合、文件命名/导入/重命名/回收站、崩溃恢复、剪辑备份撤销、转录缓存/状态/失败/取消/模型下载字节/粤语语言映射与提示词、PortAudio 重扫与新设备默认刷新、转录播放的当前段高亮/正反向滚动跟随/点击跳转/重播归零/关闭解绑、删除卡片主题回归、标记弹层销毁回归、剪辑对话框范围回归、AppxManifest/资源清单、采集状态机无死锁。测试中的麦克风由块回调注入；真实设备、真实模型与冻结 exe 由下述运行证据覆盖。

**当前本地交付快照（开发机 Windows 11 Build 26300）**

- `dist\Recorder.exe`：单文件，**194,729,646 字节**，SHA-256 `49D2D2E667CF5CD559441546E178735AAA91D1C1D7C512180816CDBBC888E3D5`；未代码签名。不同机器/依赖补丁/构建时间可能得到不同字节数和哈希，验收行为而非哈希。
- 曾用全新克隆运行 `compile.bat --no-pause` 创建环境并打包成功；含粤语及完整转录修复的单文件已在本机实际启动，并在隔离数据目录验证首页录音/暂停继续保存/播放/标记/设置与主题/重命名/导出导入/剪辑撤销/回收站和本地转录。冻结 exe 中用真实 `small` 模型转录 TTS 样本，输出三段繁体粤语口语文本，日志 `language=zh requested_language=yue`。修复后用**用户实际 4 分 58 秒录音**在冻结界面重新转录：结果从 15 段/175 字符提升到 157 段/1321 字符，文本覆盖到 296.16/298.22 秒；原实现启用 VAD 时丢掉 268.556 秒，这是长录音只转出零散片段的根因。修复验证的是时间覆盖和内容量明显完整，不是人工逐字听写准确率证明。最新构建还在源码版与冻结 exe 的同一 157 段录音上点击早期分段，实测播放位置驱动红色当前段高亮、文本滚动与滚动条同步前进；真实用户录音及正文未提交，证据只保留聚合指标与滚动条数值。
- 真实 WASAPI 录制覆盖内置麦克风与蓝牙耳机（已连接状态），含暂停/继续/保存、实时电平和标记；PortAudio 重扫让应用启动后新到达的蓝牙设备可出现在菜单/default；物理拔插未作为真机验收。2 小时合成音频的波形提取/聚合/缓存载入已验证，但**不是**2 小时连续实时麦克风录制稳定性证明。
- 详细信息、数值、限制和历史修复证据见 [VALIDATION.md](VALIDATION.md)。历史测试数 69/72/73/74/76/78 和旧 exe 大小/哈希属于旧里程碑，不再是当前值。

### 界面截图

| 首页 | 录制状态 |
|---|---|
| ![主界面](docs/screenshots/home-light.webp) | ![录制状态](docs/screenshots/recording-light.webp) |
| 设置页 | 粤语转录结果（冻结 exe） |
| ![设置页](docs/screenshots/settings-light.webp) | ![粤语转录结果](docs/screenshots/cantonese-transcript.png) |

开发机 200% 缩放校准结果：本应用外框约 2047×1343 物理像素，对照系统录音机 2048×1343；默认设计客户区 1277×802 逻辑像素，配合默认 0.8 缩放。它只保证该开发机的实测对照；其他显示器缩放可能不同。保留 Qt 原生标题栏、设置返回箭头在内容区等视觉差异见功能说明书。

## 工程结构

```text
src/recorder/
  app.py, __main__.py      入口、配置/组合服务、全局异常
  context.py, errors.py    服务容器、应用错误
  models.py, paths.py      数据模型、可写数据根/文档目录
  logging_setup.py         轮转日志
  data/database.py         SQLite schema、WAL、CRUD、事务、波形BLOB
  audio/capture.py         WASAPI 枚举/格式/状态机/WAV+清单/实时峰值
  audio/ffmpeg.py          探测、五格式编码、导出、剪辑、转录解码
  audio/waveform.py        流式峰值提取与视口聚合
  audio/playback.py        QMediaPlayer 适配器
  services/settings.py     设置规范化、JSON原子写、保存目录回退
  services/files.py        命名、导入扫描、重命名、回收站、保存、导出
  services/editing.py      剪辑、备份、回滚、撤销
  services/recovery.py     崩溃会话扫描、WAV头修复、恢复
  services/transcribe.py   faster-whisper、语言提示词、缓存、进度字节
  services/windows_integration.py  分享不可用时的明确错误
  ui/recorder_window.py    主窗口与主流程/扩展入口/关闭
  ui/reference_widgets.py  自绘波形、圆形按钮、设备/文本下拉、列表/单选
  ui/reference_settings.py 设置页三卡片与 About
  ui/reference_extras.py   高级设置、库工具、转录文本
  ui/theme.py, icons.py, mica.py, dialogs.py, widgets.py, async_task.py
                           主题、图标、Mica、对话框、通用控件、后台任务
tests/                     14个文件、80项 pytest
packaging/                 onefile/onedir spec、图标与历史 Windows 打包资源
scripts/                   run/test/build_onedir 等辅助脚本
docs/screenshots/          脱敏界面截图
build_exe.bat, compile.bat, 启动录音机.bat
```

准确模块职责、函数/数据表、参数和线程约束以[技术规范说明书](Recorder-Technical-Spec.md)为准。UI 细节行为以[功能说明书](Recorder-Functional-Spec.md)为准。

## 打包与分发边界

### 单文件 exe（当前主交付）

`compile.bat` 只把参数与退出码交给 `build_exe.bat`。实际构建步骤与依赖解析见技术规范第14节；关键点是 `collect_all("imageio_ffmpeg")`、`collect_all("faster_whisper")`（包含其 Silero VAD ONNX；当前推理关闭 VAD 硬过滤，该文件属于随库收集的传递资源）、`copy_metadata("hf_xet")`、打包 QtMultimedia/平台插件、不打包未用 WebEngine/PDF，以及 `runtime_tmpdir="."` 让受限会话不必写 `%TEMP%`。打包后务必做冻结推理与复制 exe 到独立目录的烟测；普通源码测试不足以发现缺资源。

**SmartScreen/签名**：当前单文件 exe 未签名。在本机生成/运行成功不等于在另一台下载后的电脑不会触发 SmartScreen 或 MOTW 拦截。正式分发应取得公共受信任代码签名证书/受支持签名服务，或走商店分发；不要把关闭系统安全检查写成部署前提。此前本机实验关闭开关只影响该机，不随源码/exe 分发；实验自签证书与信任项已清除。

### 附加/历史打包链路

- `packaging/recorder.spec` 可生成 PyInstaller onedir（约数百 MB）；`packaging/windows/build_msix.ps1` 与 `scripts/build_onedir.ps1` 是历史附加脚本，曾生成未签名 MSIX 和目录版。它们不由 `compile.bat` 重建，**未对最新粤语修复做完整复验，也未完成可信签名/干净机器安装验收**；不要把它们当作当前主交付。
- `dist\Recorder-Portable` 是早先嵌入式 Python 运行时的免 SmartScreen 实验文件夹版，依赖旁边约 1.1GB 运行时，不是单文件；它可能落后于最新源码，未纳入本次冻结验收，仅作为备选方向记录而非推荐产物。
- 正式对外分发前阅读 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。`imageio-ffmpeg` 提供的是 GPLv3 FFmpeg 构建；可把获许可的替代构建放 `vendor\ffmpeg\ffmpeg.exe` 让 spec 优先收集，并履行对应许可。

## 已知限制

- **转录不是人工校对**：tiny/base/small 均为 CPU int8、无 GPU 或在线适配器。当前对整段解码后的音频做推理（`vad_filter=False`），且每个窗口只依据自身音频和提示词，不继承上一窗口生成的文本（`condition_on_previous_text=False`）。旧版默认 VAD 阈值会把实际长录音的大部分正常语音判作非语音而静默跳过，表现为“已完成”但只有零散文本；现已关闭该硬过滤并用 4 分 58 秒真实录音回归验证。**更完整的覆盖不等于逐字正确**：真实样本仍出现同音字、专名/术语误识别与少量重复短句，模型能力范围内不能保证完整逐字稿；需要高准确度时应人工校对。由于内置模型的词表没有可用 `yue` 输出 token，“粤语”实际映射到 `zh` token 加粤语口语/繁体提示词；实测三条 zh-HK 合成 TTS 能输出繁体口语，但可能同音字或措辞误差（如“喇”→“啦”），真人各种口音准确率未保证。`small` 英文尚未单独实测；自动检测中文不加简体提示词时可能输出繁体/混合字形，固定简体中文使用提示词引导，并非保证每个字都简体。
- **分享**：`share_file` 当前明确抛 `share_unavailable`，界面回退为复制文件路径并提示；未接 Windows 系统分享面板。
- **模型首次使用需联网**：模型不内嵌。下载/推理有取消、缓存、进度和失败重试，但网络中断或 Xet 后端无字节进度时仍可能等待；取消为合作式，加载/推理中的个别步骤可能到下一检查点才结束。模型大小/版本随上游 wheel 可能变化。
- **长时与性能**：已验证合成2小时波形与内存；未完成2小时实时麦克风连续录制、持续磁盘增长与事件循环稳定性验证。源码冷启动约1.8–2.0秒可见（另有分段计时1.42秒），未达早期`<1.5s`目标；内存约173MB工作集（含界面进程，开发机数据）。这些是开发机测量，不是跨机 SLA。侧栏不逐条解码损坏检查，选中时由 probe/播放报告错误。
- **文件格式/编辑**：可导入五种格式，导出可写 M4A/WAV；剪辑的**输出目标**仅 M4A/WAV，其他源不保证可裁剪并会报错；编码输出重采样为44.1kHz单声道，有损编码/剪辑不是逐字节无损。撤销恢复保存的备份，最多5层；若之后更改标记/重命名，撤销回到剪辑前快照并覆盖这些后续元数据，因此界面有确认警告。剪辑/撤销先改音频文件再提交数据库，准备失败、音频补偿或撤销时数据库失败存在不一致窗口，详见[技术规范第10节](Recorder-Technical-Spec.md#10-剪辑与撤销serviceseditingpy)。
- **文档入口/高级设置**：单文件 exe 不内嵌仓库的许可/第三方声明，相关按钮可能提示未找到；高级设置的播放音量仅会话有效，关闭对话框刷新会重置0.8、速度1×。批量导出/删除为带等待光标的同步 GUI 循环，转录取消是协作式的，不能立即中断阻塞的模型调用。
- **界面/系统**：中文 UI 为主，虽支持 English 转录但不是完整英文界面本地化；外观保留 Qt 原生标题栏与设置页返回箭头位置差异；热插拔蓝牙为模拟/程序重扫和已连接真机录音，未做物理反复拔插自动验收；未签名/未安装验证的辅助打包产物不应当作正式发布包；GPL FFmpeg 发布合规由分发者处理。

## 许可

第三方组件和 FFmpeg 许可说明详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。本项目不代表 Microsoft，也未使用其图标/商标素材；系统录音机仅用于界面行为对照。
