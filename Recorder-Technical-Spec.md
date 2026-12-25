# Win11 Recorder 复刻录音机 - 技术规范说明书
文档版本：v1.1（Python 实现修订）
产品版本：v1.0
日期：2026-12-25

> 本版将基准技术栈由 WinUI 3 + C# 调整为 Python 桌面技术栈。功能范围、交互目标和数据模型不变。

## 目录
1. 技术栈选型
2. 系统模块划分
3. 音频技术规范
4. 数据库设计
5. 转录服务规范
6. 安全与权限规范
7. 日志与异常处理
8. 依赖清单

## 1. 技术栈选型
### 1.1 选定方案：Python + PySide6
- 语言与运行时：Python 3.12 64 位；应用通过 PyInstaller onedir 方式冻结发布。
- 界面：PySide6（Qt 6 Widgets）+ QSS/Fusion，按本机 Windows 11「录音机」11.2610.2.0 的实际单窗口布局复刻：左侧录音库、右侧时间轴画布、底部播放控制条、录制全宽状态及双栏设置页；波形、播放头、圆形录制/播放按钮、单选行等使用 QPainter 自绘。
- 窗口效果：通过 Win32 DWM 属性启用 Mica 云母背景和跟随系统的深色/浅色模式，不支持的场景回退到纯色背景。
- 音频采集：sounddevice（PortAudio 的 WASAPI 共享模式）+ NumPy 处理 PCM、计算实时峰值和电平。
- 音频编解码与剪辑：调用随应用分发的 FFmpeg CLI，使用独立参数数组启动子进程，不经过 shell。
- 音频播放：PySide6 QtMultimedia 的 QMediaPlayer + QAudioOutput，使用 Windows Media Foundation 后端。
- 元数据：Python 标准库 sqlite3 访问本地 SQLite；设置使用 JSON 文件。
- 语音转录：faster-whisper（CTranslate2 后端）在本地离线推理，不把录音上传到网络。
- 文件管理：pathlib、shutil、send2trash；系统分享通过 WinRT 分享 API 调用。
- 测试与质量：pytest、pytest-qt、ruff、mypy；依赖版本在首周锁定到项目配置和锁文件。
- 打包：PyInstaller 生成 onedir 目录，Windows SDK 的 MakeAppx / SignTool 生成并签名 MSIX。

### 1.2 选型说明
- 选择 PySide6 是为了保留原生桌面窗口体验、系统文件对话框、托盘与高 DPI 支持，同时能用 QPainter 复刻波形和 Fluent 控件。
- Qt 内置浏览器和 Electron/Tauri 不作为基线，避免为纯桌面本地应用引入额外的 Web 运行时。
- 音频采集依赖 Python 可调用的 WASAPI 端点；媒体播放依赖 Windows 自带的 Media Foundation 解码器。

## 2. 系统模块划分
代码放在 `src/recorder/`，界面与耗时任务分离：音频回调、编码、波形计算和转录不得阻塞 Qt 主线程；工作线程通过 Qt 信号回报进度、结果和错误。

| 模块 | 建议位置 | 职责 |
|---|---|---|
| App 宿主与 UI 层 | `app.py`、`ui/recorder_window.py`、`ui/reference_settings.py`、`ui/reference_extras.py` | 应用入口、Mica 主题、单窗口录音库/播放画布/录制状态、系统样式设置页、扩展对话框、窗口管理、数据绑定 |
| AudioCapture 音频采集 | `audio/capture.py` | 枚举 WASAPI 输入端点、捕获 PCM、暂停/继续、实时电平与设备丢失检测 |
| AudioEncoder 编码 | `audio/encoder.py` | 临时 WAV 缓存、降噪、FFmpeg 编码 M4A 或导出 WAV、恢复未完成录制 |
| Waveform 波形 | `audio/waveform.py`、`ui/reference_widgets.py` | 实时峰值累计、解码音频的峰值预计算、`MM:SS:CC` 时间标尺、按视口裁剪与 QPainter 绘制 |
| PlaybackEngine 播放 | `audio/playback.py` | 解码播放、跳转、变速、音量、播放状态同步 |
| MarkerService 标记 | `services/markers.py` | 标记点增删改查、按时间排序、上一/下一标记跳转 |
| TranscribeService 转录 | `services/transcribe.py` | 模型管理、本地分段时间戳转录、结果缓存、失败重试 |
| FileManager 文件管理 | `services/files.py` | 保存路径、重命名、回收站删除、导出、分享、扫描导入、MSIX 路径授权 |
| MetadataDB 元数据 | `data/database.py`、`data/repositories.py` | 建库和迁移、录音/标记/波形峰值读写、事务 |
| SettingsService 设置 | `services/settings.py` | 校验并持久化默认麦克风、路径、降噪、转录语言、主题等配置 |
| 后台任务 | `services/tasks.py` | 线程池/任务取消、FFmpeg 与转录子进程生命周期、退出时清理 |

## 3. 音频技术规范
### 3.1 采集参数
1. 默认目标为 44100 Hz、16 bit PCM、单声道；通过 sounddevice 以 float32 读取回调数据，写入 WAV 时转为 16 bit PCM。
2. 输入设备通过 PortAudio 枚举，仅列出 WASAPI 输入端点；界面显示端点名称和是否为系统默认设备。
3. WASAPI 使用共享模式。设备不接受 44100 Hz/单声道时，按设备原生采样率和声道数采集，停止后由 FFmpeg 统一重采样；数据库记录最终文件的真实参数。
4. 建议回调块时长 20 ms，实时波形端到端延迟目标小于 100 ms。实时峰值只用于绘制和电平显示，不保存全部原始 PCM 到数据库。
5. 暂停时停止向当前 WAV 追加数据，继续时写回同一文件，不新建录音；计时只累计有效录制时长。
6. 自动降噪在停止保存时由 FFmpeg 的降噪滤镜（如 `afftdn`）处理，处理前后均使用本地临时文件；关闭开关时跳过该步骤。实现前确认所选 FFmpeg 构建的滤镜许可证与应用分发方式兼容。

### 3.2 存储与编码
1. 录制中的无损临时文件为 PCM WAV，保存在 `%LOCALAPPDATA%\Recorder\Cache\`；每个会话带一个 JSON 清单，记录会话 ID、设备、开始时间、累计有效时长和缓存文件。
2. 停止后由 FFmpeg 输出 M4A（AAC LC），默认 128 kbps，并使用 `-movflags +faststart` 以便播放器读取。先写目标目录中的临时文件，成功后再原子替换为最终文件。
3. 导出默认复制 M4A 原文件；选择 WAV 时通过 FFmpeg 解码并转为 PCM WAV，不一次性把整段音频载入内存。
4. 停录、崩溃恢复或导入时才计算完整回放波形。临时 WAV 直接按块读取；M4A 通过 FFmpeg 管道分块解码，按约每秒 100 个峰值桶保留每桶最大绝对值，归一化后以 float32 二进制块写入数据库。
5. 实时波形由采集回调按约 100 ms 聚合峰值，界面使用环形缓冲区滚动显示；停止编码后用完整峰值数据替换实时缓存。

### 3.3 播放与剪辑
1. QMediaPlayer 负责播放/暂停、毫秒级位置查询与跳转；QAudioOutput 负责音量。播放页用定时器同步播放头和进度条，不通过轮询原始解码器实现。
2. 播放速度档位为 0.5x、0.75x、1x、1.25x、1.5x、2x，调用 `setPlaybackRate`，由 Windows Media Foundation 后端执行时间伸缩。验收必须确认各档位可用且音调保持；后端不支持时禁用对应档位并明确提示。
3. 播放页从数据库按当前视口读取峰值桶并聚合到可用像素列，不为大文件生成全尺寸位图，也不把整段 PCM 读入内存。
4. 剪辑使用 FFmpeg 的起始时间、持续时间和重新编码参数完成“保留区间”与“头尾修剪”；结果先写临时文件并校验时长，再替换原音频。原文件移入应用备份目录以支持有限次撤销，撤销时同时还原文件和数据库中的时长、波形与转录状态。
5. 所有 FFmpeg 调用都有明确超时/取消、退出码检查、日志记录和临时文件清理；用户取消后不得留下被替换的正式文件。

## 4. 数据库设计（SQLite）
数据库文件位于 `%LOCALAPPDATA%\Recorder\recorder.db`。启用外键和 WAL 日志，使用 `PRAGMA user_version` 管理迁移；时间字段以 UTC ISO-8601 文本存储，时长以秒为单位的 REAL 存储。

表：`Recordings`
| 字段 | 类型 | 说明 |
|---|---|---|
| Id | TEXT (GUID) | 主键 |
| FilePath | TEXT | 音频文件完整路径 |
| DisplayName | TEXT | 显示名称 |
| CreatedAt | TEXT | 录制时间（UTC） |
| Duration | REAL | 总时长（秒） |
| FileSize | INTEGER | 文件大小（字节） |
| Format | TEXT | m4a / wav |
| Transcript | TEXT | JSON 存储带时间戳转录文本 |
| TranscriptStatus | INTEGER | 0=未转录，1=成功，2=失败 |

表：`Markers`
| 字段 | 类型 | 说明 |
|---|---|---|
| Id | TEXT (GUID) | 主键 |
| RecordingId | TEXT (GUID) | 关联录音，外键级联删除 |
| TimeOffset | REAL | 标记时间（秒） |
| Note | TEXT | 标记备注 |

为满足波形懒加载，新增表：`WaveformPeaks`
| 字段 | 类型 | 说明 |
|---|---|---|
| RecordingId | TEXT (GUID) | 主键兼外键，关联录音 |
| PeaksPerSecond | INTEGER | 峰值桶密度，v1.0 固定为 100 |
| PeakCount | INTEGER | 峰值数量 |
| Peaks | BLOB | 归一化 float32 小端峰值数组 |

- 索引：`Recordings(CreatedAt DESC)`、`Markers(RecordingId, TimeOffset)`；搜索按名称和转录文本使用参数化的 `LIKE` 查询。
- 标记新增/编辑与备注修改在同一事务内完成；删除录音时数据库记录、波形峰值和标记在同一事务内删除，文件移入回收站的动作可重试。
- `Transcript` 保持技术规范要求的 JSON 缓存；不另建全文索引，v1.0 的录音规模用普通子串检索即可。
- 设置不写入该数据库，单独保存在 `%LOCALAPPDATA%\Recorder\settings.json`，包含 schema 版本、默认保存目录、默认输入设备、降噪开关、转录语言、主题。写入采用临时文件加原子替换，加载时校验字段和类型，非法配置回退到明确记录的默认值。

## 5. 转录服务规范
1. 使用 faster-whisper 在本地离线转录，默认模型为 `small`，允许在 `tiny`、`base`、`small` 间切换；默认 CPU + int8，检测到可用 CUDA 时可选择 GPU。
2. 首次使用某模型时需联网下载模型权重，必须先向用户说明模型名称、大小和下载行为并得到确认；录音音频和转录文本不上传。模型缓存缺失或加载失败时状态为“转录失败”，界面给出原因和重试。
3. FFmpeg 将音频分块解码为 16 kHz 单声道临时 WAV，再由 faster-whisper 生成带 `startTime / endTime / text` 的片段；时间单位统一为秒，片段按开始时间排序后以 JSON 写入 `Recordings.Transcript`。
4. 成功转录设置 `TranscriptStatus=1` 并缓存，重复打开不重新识别；失败设置 `TranscriptStatus=2` 且保留上次成功结果（如有）。重新转录需用户主动触发。
5. 转录语言设置支持自动检测、简体中文、英文，并映射到 Whisper 的语言参数。任务可取消，关闭转录窗口或退出应用不得留下仍在访问已删除临时文件的进程。
6. 预留可选的在线转录适配器接口，但 v1.0 默认不启用、不自动上传；若后续启用，必须对每次上传单独确认并明确展示将发送的内容。日志不得记录转录正文。

## 6. 安全与权限规范
- 开发运行形态受 Windows 桌面应用麦克风隐私设置控制；无法打开输入设备时提示检查“设置 → 隐私和安全性 → 麦克风”，并提供打开系统设置的入口。
- MSIX 清单声明 `microphone`、`documentsLibrary`；仅当版本包含需要联网的模型下载或在线转录时声明 `internetClient`。`documentsLibrary` 属于受限能力，上架前需说明用途；自定义保存目录必须通过系统文件夹选择器由用户授权，不绕过文件系统权限。
- 默认保存目录为当前用户的“文档\Recordings”。应用只读写默认目录、用户选择的目录、回收站、自身缓存和备份目录。
- 不默认联网、不上传录音或转录文本；不收集遥测。可选在线转录若未明确启用则不得创建网络请求；API 密钥不得写入源码、SQLite 或日志，应使用系统凭据存储或仅保存在进程内。
- FFmpeg 等子进程使用参数数组启动并禁用 shell，文件名和输出路径由应用生成并校验；子进程输出仅作为技术日志，不作为界面文案直接渲染。
- 随应用分发的 FFmpeg、Qt/PySide6 等第三方组件必须附带许可证和版权声明；打包前核对二进制实际启用的许可证选项。

## 7. 日志与异常处理
- 使用标准库 logging 和 RotatingFileHandler，日志位于 `%LOCALAPPDATA%\Recorder\Logs\`，默认限制为 5 个文件、每个 2 MB。日志记录时间、级别、模块、错误码和诊断信息，不记录录音内容、转录正文或完整音频路径。
- 使用自定义 `sys.excepthook` 和 Qt 消息处理器收集未捕获异常；主线程显示可读错误和重试/打开日志入口，工作线程通过结果对象回传错误，不直接操作界面。
- 磁盘空间：开始录音前检查目标与缓存所在磁盘，要求保留应用配置的安全余量；录制中定期检查，空间不足时自动停止并保存已录内容，提示释放空间。
- 麦克风被拒绝：不创建空录音文件，显示权限指引。录音中设备断开或回调报错：暂停写入、保留已有 WAV、显示设备丢失提示，允许用户重试或停止。
- 编码或剪辑失败：保留缓存 WAV/原文件，不写入半成品元数据；任务可重试。文件损坏：显示错误并安全失败，不导致整个录音库加载失败。
- 崩溃恢复：录制中 WAV 持续落盘并定时刷新清单；异常退出后启动扫描缓存清单，按数据块实际长度修复 WAV 头并提示恢复或自动转存为可供用户处理的录音。数据库写入使用事务和唯一约束，避免半完成记录。
- 退出流程：先停止计时器和 UI 更新，再停止采集并等待 WAV 落盘；取消可取消的 FFmpeg/转录任务并等待子进程退出，最后关闭数据库连接。未保存的录制只可在通过上述保存流程确认后清理。

## 8. 依赖清单
| 类别 | 依赖 | 版本/说明 |
|---|---|---|
| 运行时 | Python | 3.12.x，64 位 |
| 界面 | PySide6 | 6.8 或更高，含 QtWidgets、QtMultimedia |
| 采集 | sounddevice | 0.5 或更高，内置 PortAudio 需确认 WASAPI 支持 |
| 数值 | NumPy | 2.0 或更高 |
| 转录 | faster-whisper | 1.1 或更高；模型权重不默认随安装包分发 |
| 文件 | send2trash、platformdirs | 回收站删除、标准用户目录 |
| 系统集成 | WinRT Python 投影（DataTransfer 等） | 仅用于系统分享与可选系统 API，需在 Windows 11 实测 |
| 媒体工具 | FFmpeg CLI | 随应用分发的固定版本；AAC、WAV、滤镜和构建许可证在打包前核对 |
| 数据库 | sqlite3 | Python 标准库 |
| 开发测试 | pytest、pytest-qt、ruff、mypy | 单元、界面、静态检查 |
| 打包 | PyInstaller、Windows SDK | PyInstaller 6.11 或更高；MakeAppx / SignTool 来自 Windows SDK |
| 系统 | Windows | Windows 11 22H2 及以上，x64 优先 |
