# 录音机（Windows 11 Recorder · Python）技术规范说明书

| 项目 | 内容 |
|---|---|
| 文档性质 | 当前实现的技术基线（As-Built）；供代码审查、移植、重建和维护使用 |
| 对应源码 | 版本 1.0.0 · 功能基线 Git `7969da1`（完整转录修复后）+ 转录播放高亮与滚动跟随 |
| 平台 | Windows 11 x64；Windows 专用原生接口，不能假定可在 Linux/macOS 直接运行 |
| 相关文档 | [功能说明书](Recorder-Functional-Spec.md) · [开发计划](Recorder-Plan.md) · [README](README.md) · [第三方声明](THIRD_PARTY_NOTICES.md) |

本文记录**代码现在怎么做**。旧版本中提到的 `audio/encoder.py`、`services/markers.py`、`data/repositories.py`、`services/tasks.py` 等模块并不存在；实现以本说明和源码目录为准。若行为疑义，以源码和测试为最终依据。

## 1. 技术栈与项目配置

- **语言/运行时**：Python `>=3.12,<3.13`（64 位），setuptools `src/` 布局，发行名 `win11-recorder`，入口脚本 `recorder = "recorder.app:main"`，`python -m recorder` 经 `src/recorder/__main__.py` 到 `app.main()`。
- **运行依赖**：`PySide6-Essentials>=6.8,<7`、`PySide6-Addons>=6.8,<7`（只装必要 Qt 模块，QtMultimedia 来自 Addons，不装完整 WebEngine/PDF）、`sounddevice>=0.5,<1`、`numpy>=2,<3`、`send2trash>=1.8,<2`、`platformdirs>=4.3,<5`、`imageio-ffmpeg>=0.6,<1`（提供 FFmpeg 二进制）、`faster-whisper>=1.1,<2`、`ctranslate2>=4.5`、`hf-xet>=1.1,<2`（加速模型下载；需保留其 dist-info）。
- **开发依赖**：`pytest>=8,<10`、`pytest-qt>=4.4,<5`、`ruff>=0.8`、`mypy>=1.13`；**构建依赖**：`pyinstaller>=6.11`。
- **工具配置**：pytest `pythonpath=["src"]`、`addopts="-q"`、`qt_api="pyside6"`；ruff 行宽 110、目标 py312、规则 `E,F,I,UP,B,SIM`、忽略 `E501`；mypy 目标3.12，strict_optional、warn_unused_ignores、ignore_missing_imports，排除 UI 包。
- **许可证风险**：`imageio-ffmpeg` 自带 FFmpeg 为 GPLv3 构建；若放 `vendor\ffmpeg\ffmpeg.exe` 可替换成 LGPL 构建，PyInstaller 会优先收集它。发布前阅读 `THIRD_PARTY_NOTICES.md` 并履行相应许可。

## 2. 总体架构

```text
Windows 11 / Qt 事件循环
  RecorderWindow（单窗口、模式/状态协调、所有用户操作）
    ├── reference_widgets / reference_settings / reference_extras / dialogs / theme / icons / mica
    ├── TaskRunner → QThreadPool（最多3并发：波形、保存、导入导出、转录、恢复、剪辑…）
    ├── AudioCapture（sounddevice WASAPI 回调线程；锁保护写 WAV、峰值、状态、清单）
    ├── PlaybackController（QMediaPlayer + QAudioOutput）
    └── RecorderContext（组合根注入的服务）
           ├── AppPaths（数据根/子目录） + SettingsService（settings.json）
           ├── Database（SQLite，短连接 + RLock，事务）
           ├── FFmpeg（编码/探测/导出/剪辑/转录用解码）
           ├── ClipService（剪辑备份、FFmpeg、DB 原子更新、撤销）
           └── TranscriptionService（faster-whisper、模型目录、结果缓存）
```

**分层与依赖方向**：`ui → services/audio → data/models/paths`。UI 不直接拼 FFmpeg 参数或 SQL；服务不引用 Qt 控件。`app.py` 是唯一组合根。长任务从 UI 提交给 `TaskRunner`，在线程执行纯 Python 服务，再通过排队 Qt 信号回主线程改 UI。音频对象不跨进程/网络传输。

### 2.1 源码目录与职责

```text
src/recorder/
  __main__.py               python -m recorder 入口
  app.py                    平台 ID、缩放默认值、QApplication/异常钩子、组合服务、启动窗口
  context.py                RecorderContext(paths,database,settings_service,ffmpeg,transcription,clip_service)
  errors.py                 RecorderError(code,message) 等应用异常
  models.py                 Recording/Marker/WaveformData/TranscriptSegment/TranscriptStatus/格式化
  paths.py                  AppPaths 可写位置选择、Windows 文档/Recordings、探测写权限
  logging_setup.py          RotatingFileHandler UTF-8 recorder.log
  data/database.py          SQLite schema、WAL、CRUD、标记、波形、剪辑原子更新
  audio/capture.py          WASAPI 枚举、格式协商、状态机、WAV/清单缓存、电平峰值
  audio/ffmpeg.py           可执行文件解析、探测、五种格式编码、导出、剪辑、16k 解码
  audio/waveform.py         FFmpeg f32le 流式峰值提取与按列/时间范围聚合
  audio/playback.py         QtMultimedia 播放适配器
  services/settings.py      AppSettings 常量/规范化、JSON 原子读写、保存目录回退
  services/files.py         命名净化、重命名、导入/扫描、回收站、保存、导出、磁盘检查、时间显示
  services/editing.py       剪辑、备份清单、回滚、多步撤销
  services/recovery.py      孤儿会话发现、WAV 头修复、恢复、丢弃
  services/transcribe.py    模型缓存检测、语言/提示词、解码、推理、持久化、进度
  services/windows_integration.py 系统分享适配失败时的明确错误
  ui/recorder_window.py     主窗口及所有主流程/扩展入口/设置切换/关闭
  ui/reference_widgets.py   自绘波形、圆形按钮、设备/文本下拉、列表项、单选行、格式化
  ui/reference_settings.py  设置页三卡片 + About
  ui/reference_extras.py    高级设置、库工具、转录文本及转录后台线程
  ui/theme.py               明/暗语义色板、QSS、QPalette、ThemeManager、系统主题跟随
  ui/mica.py                DWM Mica/标题栏深浅属性封装（不可用回退）
  ui/icons.py               内联 SVG/QPainter 单色图标与应用图标
  ui/dialogs.py             show_error/info/confirm、TextEntryDialog、TrimDialog
  ui/async_task.py          QThreadPool QRunnable + 排队信号
  ui/widgets.py             通用/旧式波形与主题图标按钮、标签工具
tests/                      14个测试文件，80项 pytest
scripts/                    run.ps1、test.ps1、build_onedir.ps1 等
packaging/                  recorder_onefile.spec（主交付）、recorder.spec（onedir）、icon、MSIX/Windows 辅助文件
docs/screenshots/           README 界面截图
```

## 3. 启动、生命周期与异常

1. `app.main(argv=None)` 设置 `AppUserModelID=Recorder.Recorder.1`；在创建 `QApplication` 前若环境未设置 `QT_SCALE_FACTOR`，写入 `"0.8"`。
2. `QApplication` 设置应用名、版本、图标、Fusion 风格和字体候选（Segoe UI Variable Text / Segoe UI / Microsoft YaHei UI / Microsoft YaHei，10 pt）。`configure_application()`/`application()` 为辅助配置与实例函数。
3. 数据根：显式 `RECORDER_DATA_DIR` 优先，否则 `AppPaths.default()` 选择第一个可写候选。`paths.ensure()` 建根及 Cache/Logs/Backups/Models。创建 `configure_logging(paths.logs)`，随后 Database、SettingsService、FFmpeg、TranscriptionService、ClipService、RecorderContext。设置根若损坏用默认值继续，日志记录警告。
4. `ThemeManager.apply_mode(settings.theme, force=True)`；创建并显示 `RecorderWindow(context, theme)`，记录 `application_started(version, ffmpeg.version, platform, qt)`，进入事件循环返回退出码。
5. 启动/全局异常：组合根失败 → 写日志、`QMessageBox` 标题“Recorder 无法启动”、返回 1。`sys.excepthook` 记录 `unhandled_exception` 并弹“Recorder 遇到未预期错误”，`RECORDER_SUPPRESS_ERROR_DIALOGS=1` 时仅记日志。界面可预期错误多经 `describe_error` 转中文提示，不吞掉后台异常。
6. `RecorderWindow.closeEvent`：保存中/采集已进入保存上下文 → `ignore`；录制中提示继续/保存/丢弃（见功能说明书）。最终 `playback.unload()`、`tasks.shutdown(30000)`、数据库关闭（Database.close 本身无持久连接可关）。未结束线程可能导致关闭等待，TaskRunner 在超时后记警告。
7. 单进程 GUI；无后台常驻服务、无 IPC、无数据库迁移框架。

## 4. 数据与持久化

### 4.1 路径策略（`paths.py` / `settings.py`）

- `default_recordings_dir()` 用 ctypes 调 `SHGetKnownFolderPath(FOLDERID_Documents={FDD39AD0-238F-46AF-ADB4-6C85480369C7})`，失败退回 `Path.home()/"Documents"`，末尾 `/Recordings`。
- `_is_writable_directory` 实际创建目录并写删探针文件 `.recorder-write-probe-<pid>`。`AppPaths.default()` 按 LOCALAPPDATA\Recorder → APPDATA\Recorder → 冻结时 exe 所在目录\RecorderData（源码时 cwd\RecorderData）→ 临时目录\Recorder 尝试；全失败返回原首选供上层报错。
- 根下 `recorder.db`、`settings.json`、`Cache`、`Logs`、`Backups`、`Models`。`RECORDER_DATA_DIR` 必须在启动前设置。
- `SettingsService.ensure_save_directory()` 对配置保存目录执行 mkdir + 可写探针；若 `OSError`，尝试 `settings.json` 所在目录下 `Recordings`，可写则 `update(save_directory=绝对路径)` 并记录 `save_directory_fallback`；回退仍失败则抛出。调用点：启动/保存前/恢复前及高级设置更改路径。

### 4.2 设置（`services/settings.py`）

`AppSettings` 默认值：

| 字段 | 默认 | 合法值/说明 |
|---|---|---|
| `schema_version` | 1 | 当前仅1 |
| `save_directory` | `str(default_recordings_dir())` | trim 后须非空且为绝对路径；非法回退默认，不展开 `~` 或环境变量 |
| `default_input_device` | `None` | 可空设备名称，选择时按名匹配 |
| `noise_reduction` | `false` | 严格布尔类型；非法回退 |
| `transcription_language` | `"auto"` | `auto / zh / yue / en`，显示标签见 `TRANSCRIPTION_LANGUAGE_OPTIONS` |
| `transcription_model` | `"small"` | `tiny / base / small` |
| `recording_format` | `"aac"` | `aac / mp3 / wma / flac / wav` |
| `audio_quality` | `"auto"` | `auto / best / high / medium` |
| `theme` | `"system"` | `system / light / dark` |

`normalized()` 逐字段替换非法值；保存目录只 `strip()` 并检查绝对路径，空值、`~`/环境变量形式或相对路径直接回退默认，没有 `expanduser`/`expandvars`/`resolve`。`SettingsService.current` 返回副本。`_load` 读 JSON，非 dict/JSON 解析失败/OSError/Unicode 错误回默认并存日志；未知键丢弃。`save()` 写同目录隐藏临时文件 `.<name>.<uuid8>.tmp`（UTF-8、`ensure_ascii=False`、indent=2、尾换行），`os.replace` 原子替换，finally 清理临时文件；父目录自动创建。`update(**changes)` 用 `dataclasses.replace`，未知字段 `TypeError`，保存后更新内存副本。没有后台写线程；调用发生在 UI 事件中，文件很小。

### 4.3 SQLite schema 与 API（`data/database.py`）

SQLite `PRAGMA user_version=1`；大于1拒绝启动（`RuntimeError`），0 时执行 `_SCHEMA` 建表和索引并置1。连接：每操作短连接、进程内 `threading.RLock` 串行；`timeout=10`、Row factory、`PRAGMA foreign_keys=ON`、`PRAGMA busy_timeout=10000`；初始化时磁盘库 `PRAGMA journal_mode=WAL`。事务上下文自动 commit/rollback/close，出错向上抛。

```sql
CREATE TABLE Recordings (
  Id TEXT PRIMARY KEY NOT NULL, FilePath TEXT NOT NULL, DisplayName TEXT NOT NULL,
  CreatedAt TEXT NOT NULL, Duration REAL NOT NULL CHECK(Duration >= 0),
  FileSize INTEGER NOT NULL CHECK(FileSize >= 0), Format TEXT NOT NULL,
  Transcript TEXT NULL, TranscriptStatus INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE Markers (
  Id TEXT PRIMARY KEY NOT NULL,
  RecordingId TEXT NOT NULL REFERENCES Recordings(Id) ON DELETE CASCADE,
  TimeOffset REAL NOT NULL CHECK(TimeOffset >= 0), Note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE WaveformPeaks (
  RecordingId TEXT PRIMARY KEY NOT NULL REFERENCES Recordings(Id) ON DELETE CASCADE,
  PeaksPerSecond INTEGER NOT NULL CHECK(PeaksPerSecond > 0),
  PeakCount INTEGER NOT NULL CHECK(PeakCount >= 0), Peaks BLOB NOT NULL
);
CREATE INDEX IX_Recordings_CreatedAt ON Recordings(CreatedAt DESC);
CREATE INDEX IX_Markers_RecordingId_TimeOffset ON Markers(RecordingId, TimeOffset);
```

- `list_recordings(search="", sort="created_desc", transcript_status=None)`：默认按 `CreatedAt DESC,rowid DESC`；其他白名单 `name_asc/name_desc` 用 `DisplayName COLLATE NOCASE`，`duration_desc/duration_asc`；未知回退默认。搜索 trim 后对 `DisplayName` 或 `IFNULL(Transcript,'')` 做大小写不敏感子串 LIKE，转义 `\`、`%`、`_` 并 `ESCAPE '\'`；状态 None 或 int 精确过滤。动态部分只允许白名单排序片段。
- `add_recording(recording, markers=(), waveform=None)` 单事务写入录音+标记+可选波形；标记新 UUID 并 clamp 非负。`get_recording(id)` 不存在返回 None，`update_recording` 全字段更新且无行变更抛 `KeyError`，`delete_recording` 依赖外键清理子行。
- `list_markers(recording_id)` 按 `TimeOffset,rowid`；`add_marker` 返回 Marker；`update_marker(marker_id, *, time_offset,note)` clamp 非负、无行抛 KeyError；`delete_marker`。
- `set_waveform(recording_id,waveform)` upsert：数组 `<f4` 小端 float32 `.tobytes()`，PeakCount 为元素数。`get_waveform` 用 `np.frombuffer(...,dtype="<f4")` 还原并返回 `WaveformData(PeaksPerSecond, peaks)`，无记录返回 None。PeaksPerSecond 当前写100，但读取按已存值。
- `apply_audio_edit(recording,waveform,markers)` 一事务更新录音可变字段、替换/删除波形、删除旧标记并重插新标记，供剪辑和撤销。
- `close()` 对短连接模型无持久对象可关；保留接口。

### 4.4 内存模型与序列化（`models.py`）

- `TranscriptStatus(IntEnum)`：NONE=0、SUCCESS=1、FAILED=2。
- `utc_now_iso()`：`datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00","Z")`；显示时转本地。`format_duration` HH:MM:SS，`format_size` 二进制单位。
- `Recording` slots dataclass：`id,file_path,display_name,created_at,duration,file_size,format="m4a",transcript=None,transcript_status=0`；`segments` 解析文本，`duration_ms` 四舍五入/转 int 毫秒供播放器，`transcript_state`包装枚举。
- `Marker(id,recording_id,time_offset,note="")`；`WaveformData(peaks_per_second:int,peaks:np.ndarray)` 校验 float32 0..1。
- `TranscriptSegment(start_time,end_time,text)`：`to_dict`键为 `startTime/endTime/text`；`from_dict` 校验数值、字符串、`end>=start`；`serialize_transcript` 紧凑 UTF-8 JSON `separators=(",",":")`；`parse_transcript` 逐段容错、忽略坏项、按 start_time 排序。损坏缓存不使整个录音不可用。

## 5. 音频采集（`audio/capture.py`）

### 5.1 设备与状态

- 延迟导入 `sounddevice`。`list_input_devices(rescan=False)`：当 `rescan=True` 且 PortAudio 已初始化，调用底层 `_terminate()` 再 `_initialize()` 清设备缓存（仅在无活动流时由 UI 调用）；只保留 host API 名包含 `wasapi`（大小写不敏感）且 `max_input_channels>=1`；默认项从 hostapi 默认输入或 sd.default 解析，默认排前再按名称。设备信息冻结数据类含 index/name/hostapi/default_samplerate/max_input_channels/is_default。`select_input_device(devices,preferred_name)` 精确名称→默认→首个，无设备返回 None/相应错误。
- `AudioCapture(cache_dir, peaks_per_second=10)` 持有 `RLock`、状态（idle/recording/paused/error）、当前 `session_id`、设备、采样率/声道、有效帧数、错误队列、原始峰值 deque、平滑电平。`duration_seconds = 有效帧数 / sample_rate`，暂停不计时。
- `start(device_index=None,noise_reduction=False)`：仅 idle；校验设备并协商格式；写 UUID `.wav` 与 `.session.json` 到 cache；`Wave_write` 先写头但底层以无缓冲模式逐块追加 PCM，正常关闭时才补正确长度；回调线程由 `sounddevice.InputStream(dtype=int16, channels=..., samplerate=..., callback=..., finished_callback=..., device=...)` 驱动。启动失败清理半成品：已类型化的 `AudioDeviceError` 原样重抛（保留明确 permission_denied 等 code）；其他异常统一包为 `AudioDeviceError(..., permission_denied=True)`，原始异常只保存在 `__cause__`，不保留原 code。

### 5.2 格式协商

`_choose_format` 依次尝试 `(44100,1)`、`(native, min(2,max_input_channels))`（双声道可行性）、`(native,1)`；用 `sd.check_input_settings(dtype=int16, ...)`，取首个成功；全部失败抛权限/设备格式错误。这里假设设备原生采样率取整为 int。保存阶段才重采样到 44.1 kHz 单声道，所以原生48 kHz立体声（实测内置/蓝牙）产出仍为44.1 kHz单声道。

### 5.3 回调、暂停、停止与异常

- 回调在锁内只处理 `RECORDING`：先写原始 `indata.tobytes()`；追踪溢出标志；异常则队列 `RecorderError("写入录音缓存失败，已暂停录音。",code="cache_write_failed")` 并置 ERROR。写入成功后独立计量：取归一化 float32 样本的最大幅值，平滑 `level=0.55*old+0.45*chunk_peak`，累计到容量 `samplerate/10` 的桶，桶满后追加到 `deque[float]`（`live_peaks()` 返回整个会话峰值的 float32 副本，界面取尾部最近部分绘制；清空/丢弃时重置）。计量异常只记录、不终止写入。
- 设备的 `finished_callback` 若在仍 RECORDING 时意外触发（拔线/流终止），入队 `AudioDeviceError("麦克风连接已中断，录音已暂停。请重新连接设备后继续录音。")` 并置 ERROR；不自动重开旧设备。
- `pause()`：从 RECORDING 或 ERROR 转 PAUSED，先 flush 当前峰桶并写状态清单，然后在锁外 `stream.stop()`。`resume()`：仅 PAUSED，先置 RECORDING/写清单，再锁外 `stream.start()`；启动失败恢复 PAUSED/清单并入队 AudioDeviceError，保持错误可见。`take_error()`：取队列；若 ERROR，flush、状态改 PAUSED、清单 `paused_after_error`、stop 流；UI 展示错误并把暂停按钮变为继续。
- `stop() -> CaptureResult(session_id,wav_path,manifest_path,duration,sample_rate,channels,frames)`：任意非 idle，flush、置 IDLE、抓住流/writer/file、清单 stopped、释放锁后停止/关闭流、关闭 WAV writer 并关闭无缓冲句柄，返回实际帧/时长；关闭异常记日志仍保留已写字节。`discard()` 停止并删除两缓存文件。测试辅助 `feed_test_block()` 直接驱动回调，不打开真实设备。
- 会话清单 JSON（version=1）语义字段：`session_id,status,wav_file,created_at_local,duration,frames,sample_rate,channels,device_name,noise_reduction`。状态集合 `recording/paused/stopped/completed/paused_after_error`；写临时文件后 `os.replace`，避免只写一半。
- 线程安全注意：不在持有 `RLock` 时 stop/join 自身回调可阻塞的流；UI 更新只在 Qt 主线程；PortAudio 重扫严格不在采集进行时发生。

## 6. FFmpeg 管线（`audio/ffmpeg.py`）

### 6.1 可执行文件与进程调用

`resolve_ffmpeg_executable(explicit=None)` 优先显式 → 环境 `RECORDER_FFMPEG` → 仅当 `sys.frozen` 为真时加入 PyInstaller `_MEIPASS/vendor/ffmpeg/ffmpeg.exe` → 冻结时当前 exe 旁 `vendor/ffmpeg/ffmpeg.exe` → `imageio_ffmpeg.get_ffmpeg_exe()` → `shutil.which("ffmpeg")`；源码运行跳过两项冻结路径，取首个存在文件，否则 `AudioProcessingError`。`FFmpeg` 封装 `subprocess.run` 参数数组（不经过 shell），Windows `CREATE_NO_WINDOW`，文本 UTF-8 容错替换，默认超时3600s、探测30s；非零退出取 stderr 最后一行并截到最多300字符组成用户错误；超时或启动 OSError 只报“FFmpeg 无法完成音频处理：<异常类名>”，不附 stderr。`probe(path)` 用 `ffmpeg -hide_banner -i`，解析 Duration、Stream audio 的采样率/声道/codec/bitrate，得到 AudioInfo；文件不存在/无时长/不可解析抛错。`version()` 取版本横幅，启动日志使用。

### 6.2 编码、导出、剪辑、解码

| 操作 | 输入/输出 | 关键参数 |
|---|---|---|
| `encode_recording(source_wav,destination,recording_format='aac',audio_quality='auto',noise_reduction=False)` | 缓存 WAV → 任意五种格式 | `-i src -vn -map 0:a:0`；降噪时 `-af afftdn=nf=-25`；`-ar 44100 -ac 1`；最后探测。先写隐藏临时目标，校验至少128字节后原子替换 |
| AAC（默认） | 扩展 `.m4a` | `-c:a aac -profile:a aac_low -b:a <bitrate> -movflags +faststart -f mp4`；`encode_m4a` 为自动质量别名 |
| MP3 | `.mp3` | `-c:a libmp3lame -b:a <bitrate> -f mp3` |
| WMA | `.wma` | `-c:a wmav2 -b:a <bitrate> -f asf` |
| FLAC | `.flac` | `-c:a flac -compression_level 5 -f flac`，无损忽略码率/质量 |
| WAV | `.wav` | `-c:a pcm_s16le -f wav`，44.1 kHz 单声道，无损忽略质量 |
| `export(source,destination,output_format)` | 任意支持音频 → M4A/WAV | 只接受 m4a/wav；源同格式直接 `copy2` 临时文件再替换；目标 WAV 解码重采样；目标 M4A 调 AAC 自动编码 |
| `trim(source,destination,start,end)` | M4A/WAV → 同后缀 | 校验有限值、探测、`end > duration+0.06` 拒绝、夹 end；时长至少0.05s；仅 `.m4a`/`.wav` 目标。先输入映射后置 `-ss start -t duration` 重新编码；M4A AAC-LC 128kb/s faststart，WAV pcm_s16le 44.1k mono；临时替换并 probe 校验 |
| `decode_for_transcription(source,dest)` | 任意 → 16 kHz 单声道 PCM s16le WAV | 直接写目标 WAV，无临时文件/原子替换，失败可能留半成品；解码给 `read_16k_mono_samples` 读归一化 float32，不再经 PyAV 解码一次 |

`FORMAT_EXTENSIONS={"aac":"m4a","mp3":"mp3","wma":"wma","flac":"flac","wav":"wav"}`；质量码率 `auto=128k,best=192k,high=160k,medium=96k`。任何路径不得 `shell=True`；编码、导出和 trim 的输出先写临时文件再替换，避免目标变半成品；`decode_for_transcription` 例外，直接落盘。`audio_info_to_dict()`用于结构化日志/错误上下文。

## 7. 波形（`audio/waveform.py`）

- 常量100 peaks/s；FFmpeg 将任意源 stdout 解为单声道8 kHz f32le：`-hide_banner -nostdin -loglevel error -i path -vn -map 0:a:0 -ac 1 -ar 8000 -f f32le pipe:1`。每块约256 KiB；`bucket_samples=sample_rate/peaks_per_second=80`，桶内取 `max(abs(sample))`，达到80样本发一峰，尾桶有余量也发一个，值夹0..1；非零退出抛音频处理错误；空音频产生空数组。全过程内存为块+峰值，不保留整段PCM。2小时实测720,000峰约6.1秒、Python追踪峰值内存约12 MB。
- `aggregate_peaks(peaks,columns)` 将完整数组等分 `columns` 列各取 max（`linspace`边界），`aggregate_time_range(peaks,pps,start,end,columns)` 只取可见时间范围再聚合，`peaks_to_columns` 为序列兼容包装。保证变化视口/调整窗口不重复解码。
- 波形是派生缓存，存 SQLite BLOB；缺失时后台重算回填，波形文件损坏时可重算。更新时机：新录音入库、导入、剪辑、撤销、恢复。删除录音随 FK 清掉。

## 8. 播放适配器（`audio/playback.py`）

`PlaybackController(QObject)` 组合 `QMediaPlayer`+`QAudioOutput`（音量0.8）。信号：位置毫秒、时长毫秒、播放状态、错误字符串。`load(path)`停止清空后设本地 QUrl、位置0；`unload()`停止清空；`play/pause/toggle/stop`（stop 归零）/`is_playing`；`seek_ms/seek_seconds`夹到 `[0,duration]`；位置/时长查询；`set_rate(float)`直接 `setPlaybackRate`，主 UI 自己限定六档；`set_volume`夹0..1；`media_status`。源/解码错误转换为“无法播放此录音，文件可能已损坏或格式不受支持。”；EndOfMedia 由 UI 停止/回合0并同步。该类自身 `SUPPORTED_RATES` 是旧小集合 (0.5,0.75,1,1.25,1.5,2)，主窗口实际用 `SPEED_OPTIONS=(0.25,0.5,1.0,1.5,2.0,4.0)`，重建以主窗口为准。

## 9. 文件生命周期与命名（`services/files.py`）

- **支持格式**：m4a/wav/mp3/wma/flac；`is_supported_audio`按扩展名小写。最小可用空间常量：开始录制 `200 MiB`、最终保存 `32 MiB`、录制中保护阈值 `50 MiB`。`ensure_disk_space(path,bytes)` mkdir并查 `shutil.disk_usage`，不足抛 `DiskSpaceError`。
- **默认与净化**：`default_recording_name()` 本地 `录音 yyyy-MM-dd HH:mm`。`make_safe_filename_stem`：控制字符与 `<>:"/\|?*` 不允许，`:`→`-`、其余→`_`，压缩连续空白并 trim，去尾点/空格（Windows 语义），空结果用 `录音`；Windows 保留设备名 CON/PRN/AUX/NUL/COM1–COM9/LPT1–LPT9 加前缀 `_`；总长度上限120字符。`validate_display_name`：trim 后非空、≤200字符、无控制字符、不为 `.`/`..`，其他通过。`check_name_conflict` 用 `casefold` 比显示名。`unique_recording_name(base)` 在数据库已有名和磁盘目标上追加 ` (2)`,` (3)`…，保留扩展名。`find_recording_by_path` 规范化为绝对路径后 `normcase` 比较；`safe_path_exists` 等辅助轻量判断。
- **保存 `finalize_recording`**：参数 database、ffmpeg、wav_path、save_directory、created_at_local、markers、noise_reduction，以及可选 recording_id（恢复沿用会话ID）、display_name_base、recording_format、audio_quality。校验缓存可读、磁盘足够；非法格式回退 aac；选择唯一名称；FFmpeg 写临时编码输出→探测→目录原子替换→计算波形→数据库 add（录音、标记、波形一事务，时长/大小为最终文件）。若编码/移动前失败缓存不动；DB失败音频文件保留并抛，UI以保存失败对话框允许重试/丢弃。成功后调用方删缓存/清单。`export_recording(recording,destination,ffmpeg)` 仅 m4a/wav，同步服务；保存命名时间转本地。
- **重命名**：验证→冲突→源文件存在→计算净化 stem+原后缀→磁盘 `os.rename`→DB `update_recording`；DB失败回滚磁盘名，冲突/非法抛 `InvalidNameError`/对应错误，UI实时校验。
- **回收站**：`trash_recording` 若文件存在 `send2trash(path)`，成功后删 DB；缺失文件仍清理记录；用户取消/回收站错误不误删 DB 行。
- **导入**：`import_recording_file(path,...)` 解析绝对路径、校验扩展与存在；若库有同规范路径直接返回；`probe` 得时长、文件stat大小/后缀、mtime转UTC ISO作created_at，显示名stem唯一化；计算波形后写 DB。`scan_directory(directory,...)` 扫描顶层受支持文件并按稳定顺序导入，跳过已追踪/已入库，记录坏文件不中止；主窗口启动后台调用。
- **显示辅助**：`human_datetime(created_at)` 将UTC ISO转本地 `%Y-%m-%d %H:%M`；标记/列表时长格式委派模型/ widgets；`remove_capture_cache`、`waveform_from_cache` 清临时缓存辅助。导入/保存/导出的耗时I/O都在 TaskRunner 线程。

## 10. 剪辑与撤销（`services/editing.py`）

`ClipService(database,ffmpeg,backups_dir)`；`MAX_UNDO_LEVELS=5`。

**trim(recording_id,start,end)**：读录音、校验源文件存在，探测源实际时长，先将 end 夹到 `info.duration`，再拒绝 `start<0`、剩余时长 `<0.05 s` 或 end 超过 `duration+0.06`；派生目标后缀仅支持 m4a/wav。备份直接放在 `Backups/<recording_id>/`（没有每备份子目录）：`backup_id = UTC时间戳(微秒) + "-" + uuid4().hex[:6]`，文件为 `<backup_id><源后缀小写>`（`copy2` 原音频）、仅旧波形存在时 `<backup_id>.wave.npy`、以及 `<backup_id>.json`。清单 version=1，含 `backup_id,recording_id,created_at,status:"pending",recording`(asdict)、`markers`(asdict列表)、`audio_file`、`waveform`(无则 None，有则 `{peaks_per_second,file,count}`)。这些复制/保存/清单写入发生在 try **之前**；若此准备阶段失败，可能留下未清理的半成品，也不会生成 applied 备份。

进入 `try` 后：FFmpeg 写到源同目录临时文件→probe 新时长/stat 大小→算新波形。新 Recording 保留同 ID/显示名/创建时间/格式，更新时长大小，`transcript=None,status=NONE`；标记仅保留位置处于 `[start-0.001,end+0.001]`，新位置 `clamp(old-start,0,new_duration)`。先 `os.replace(temp,原文件)`，再调 `database.apply_audio_edit(newrec,waveform,markers)`（录音+波形+标记在一个 SQLite 事务中）。`except` 删除临时输出；仅当音频已被替换时尽力把备份复制为临时文件并 `os.replace` 回原路径（若该 OSError 只记日志，原始异常继续抛出）；随后总是尝试删除 pending 清单、备份音频和 peaks。数据库事务自身保证正常失败时旧元数据未被提交；trim 的补偿不构成跨文件系统与数据库的两阶段事务，若音频补偿失败可能留下被截断文件与旧库元数据，需查日志恢复。失败后不保留可撤销备份。成功后清单改 `status:"applied"`，按 applied 清单文件名排序清理超过最近 5 份的旧备份文件；目录本身不删除。

**undo(recording_id)**：找该录音最新 applied 清单，不存在抛 `nothing_to_undo`，备份音频缺失抛 `backup_missing`。把备份音频复制到源目录临时文件并 `os.replace` 到源路径；从清单恢复旧 Recording 全部字段（含 transcript/status）、标记与波形。波形仅当清单 `waveform` 是 dict 时用 `np.load` 读取同目录存储的 `.wave.npy`，没有清单内嵌数组回退。然后调 `database.apply_audio_edit` 事务恢复；成功后只删除清单、备份音频、外部 peaks 三个文件，保留空备份目录。**撤销失败没有音频补偿**：若数据库更新抛错，只记录日志并重抛，此时音频已为旧版本而数据库仍是剪辑后的值，清单仍为 applied、备份仍存在；这是文件与数据库不一致窗口，可由操作者重试撤销或人工恢复。`can_undo(recording_id)` 看 applied 清单存在。撤销恢复的是剪辑时快照，会同时回退该时点之后的元数据更改；UI 在确认文案中提示。

## 11. 崩溃恢复（`services/recovery.py`）

- 采集不实时回填 WAV 头以降低每块开销；崩溃后文件长度可反映原始数据但 RIFF/data size 可能为占位/0。`repair_wav_header(wav_path)` 解析 RIFF/WAVE 与 fmt 获取 block_align、找到 data chunk 起点，用 `(file_size-data_start)//block_align` 得可完整播放字节，写 data size=实际字节、RIFF size=min(实际总长-8,0xFFFFFFFF)，fsync并返回帧数；损坏到无法解析抛错。
- `find_orphan_sessions(cache_dir)` glob `*.session.json`，跳过 status=completed、无效 JSON、对应WAV缺失；`created_at_local` 若为有效 ISO 优先采用：带时区按偏移解析，无时区按本机时间解释再取本地时间；仅字段缺失/类型错/不可解析才回退 WAV mtime。返回 `OrphanSession(manifest_path,wav_path,session_id,created_at_local,noise_reduction,duration_hint)`，新→旧。
- `recover_session(session,*,database,ffmpeg,save_directory)`：先 ensure保存目录、repair header，帧数0拒绝；`finalize_recording`传入原ID/创建时间/noise/空标记，编码保存成功才 unlink manifest+WAV并返回Recording；失败则保留缓存以便再次尝试。`discard_session(session)` 删除清单/WAV。UI后台执行并在全部后报告成功/失败计数；恢复不推断未持久写入的实时草稿标记（只对正常停止会话的保存参数负责）。

## 12. 本地转录（`services/transcribe.py` + `ui/reference_extras.py`）

### 12.1 模型与缓存

`TranscriptionService(database,ffmpeg,cache_dir,models_dir)`。模型选择 tiny/base/small，WhisperModel 延迟导入，`device="cpu"`、`compute_type="int8"`、`download_root=models_dir`，`HF_HOME` 未设置时设 `models_dir/.hf`。`is_model_cached(self, model_name: str) -> bool` 遍历 `models_dir` 的直接子目录，找名称包含 `model_name` 且直接或递归（`**/model.bin`）含 `model.bin` 的目录；不存在或不是目录返回 False。当前无 GPU 探测/回退分支、无云服务适配器。

`transcribe(recording_id,settings,*,progress_callback=None,cancel_event=None,force=False) -> TranscriptionResult(segments,language,progress)`。非 force 且录制状态 SUCCESS 且 transcript 非 None 直接返回缓存(progress=1)；源文件不存在则先把该录音状态置 FAILED 再抛 `TranscriptionError("录音文件不存在，无法转录。")`。每次先 FFmpeg 解码到 cache 的 `transcribe-<uuid>.wav`（16k mono PCM s16le；写入本身是阻塞的，完成前不检查取消），`read_16k_mono_samples` 校验/读取归一化 float32 numpy 数组，finally 删除临时 WAV。协作式取消只在下列时点检查：解码完成后、模型构造并读取样本后调用 `model.transcribe` 前、分段枚举每产出一段后、枚举结束后写缓存前；没有解码前检查，也不能中断已阻塞的模型下载/加载或推理调用。取消抛 `RecorderError(code="transcription_cancelled")`，不把已有成功缓存置失败。模型构造、推理等异常在内层转 `TranscriptionError("本地转录失败。首次使用需联网下载模型；请检查网络后重试。")`；只有 faster_whisper 导入失败给出专用 `TranscriptionError("本地转录组件未安装，请重新安装应用。")`。其他外层解码/准备异常转 `TranscriptionError("本地转录失败，请稍后重试。")`；均以 `__cause__` 保留底层异常并只写异常类型日志，除取消除外会尽力把状态置 FAILED。UI 对所有非取消错误统一 `show_error`，没有模型加载失败与运行失败的分类提示。成功后 `serialize_transcript` 紧凑 JSON，更新同 Recording 的 transcript/status=SUCCESS；返回排序后的分段与检测语言。

### 12.2 语言映射与提示词

```python
SIMPLIFIED_PROMPT = "以下是普通话的句子，请使用简体中文。"
CANTONESE_PROMPT = "呢段係廣東話錄音，請用粵語口語同繁體字轉寫：唔該、係、咗、嘅、喺、睇、而家。"
requested = settings.transcription_language   # auto | zh | yue | en
if requested == "auto": language, prompt = None, None
elif requested == "yue": language, prompt = "zh", CANTONESE_PROMPT
elif requested == "zh": language, prompt = "zh", SIMPLIFIED_PROMPT
else: language, prompt = requested, None
```

调用 `WhisperModel.transcribe(audio_samples, language=language, beam_size=5, initial_prompt=prompt, vad_filter=False, condition_on_previous_text=False)`。默认 CPU int8、`small`。faster-whisper 1.2.1 默认 `vad_filter=False`、`condition_on_previous_text=True`；本服务显式关闭 VAD，且不向下一窗口传递采样生成的文本。VAD 在真实 298.22 秒人声上以默认阈值过滤掉 268.556 秒，是“显示已完成但文本大幅缺失”的根因；调低阈值只是部分恢复且更慢，因此不用阈值修补。关闭条件继承后，每个窗口只依赖自身音频与初始提示词，避免重复/续写放大；实测真实录音的纯模型对照 `vad_filter=False, condition_on_previous_text=False` 从 15 段/175 字符提升为 157 段/1321 字符，覆盖到 296.16 秒，耗时约 89 秒（旧 VAD 路径 22.4 秒；开启条件继承的对照约 813 秒，因此不作为默认）。这是用量与时间覆盖的完整性修复；小模型仍会误认同音字、专名和少量短句重复，不能保证逐字稿。faster-whisper 的词表有 yue code，但 bundled tiny/base/small `model.num_languages=99` 不含可用 yue 输出；强传 `language="yue"` 实测空输出或乱码，因此不能简单把界面 yue 直接透传。选 B 提示词在三条 zh-HK 合成样本上比无提示/其它候选更稳定保留粤语口语繁体；效果仍受声学模型上限约束，可能同音替代。日志完成记录 `recording_id,segments,language,requested_language`，只有段数/语言不写正文。`tests/test_transcribe.py` 的模型调用契约断言 `vad_filter is False` 且 `condition_on_previous_text is False`，防止退回硬过滤/跨窗口续写。

### 12.3 线程、进度与生命周期

`TranscriptDialog` 主线程创建 UI；点击开始前若未缓存模型弹确认说明首次联网下载及大小；后台 `threading.Thread`/worker 调服务并发 Qt 信号回主线程，progress 回调按采样进度 `end/duration` 限制到0..1。主线程 `QTimer` 约500ms刷新：在尚未收到首次推理进度时，读取 `incomplete_model_bytes(models_dir)` 汇总 `*.incomplete` 字节显示 MB或已等待秒；下载完成/无字节阶段（如 Xet）显示加载/“正在接收模型数据”。首次推理进度回调到来后停止该等待计时器，只显示本地识别百分比。`closeEvent`/取消按钮置 cancel event，迟到的 worker 信号不得操作已销毁控件（守卫/断开）。已有成功缓存时，重新转录按钮传 `force=True`；失败/取消/空结果没有成功缓存，重试传 `force=False`，但仍会重新推理。正常打开成功状态默认读缓存，重新打开应用也持久保存文本。临时模型下载文件/推理对象生命周期由 faster-whisper/Hugging Face 管理，不是应用资产。转录播放同步复用主窗持有、实际输出声音的 `PlaybackController`，不是另起播放器：`positionChanged(int)`/`playbackStateChanged(object)` 只驱动转录 UI；推理线程、转录缓存与音频播放互不阻塞。

**转录播放定位与滚动实现（当前基线）**：`_TranscriptRow` 保存 `transcriptActive` 动态属性、`time_badge` 与 `set_active(bool)`（对自身和时间徽标 unpolish/polish/update）；`TranscriptDialog` 维护 `_rows`、`_start_times`、`_active_row`、`_position_ms` 与父播放器引用 `_playback`。`_update_active_row` 用 `bisect_right(_start_times, position_seconds + 0.001) - 1` 取最近已开始段，所以两段间保持上一段，早于首段不高亮；只有目标变化时才转发属性。`_scroll_target_for` 用 `row.geometry().top()`、视口高度、行高与 `max(0, viewport_height-row_height)*0.32` 计算顶部约三分之一处，夹在 `0..bar.maximum()`；`QPropertyAnimation(scrollBar, b"value")` 时长220ms、`OutCubic`，只在目标变化或显式重同步/显示时滚动，已到达则不动。点击行先发 `seekRequested(seconds)` 并立即同步高亮；播放器发出实际毫秒位置后跟随推进。播放器进入 `StoppedState`（到末尾、主窗停止/重启等）时位置重置为0、回到首段并滚动回顶；向前跳转时滚动条反向跟随。视口尺寸变化或重新布局后在事件循环下一轮重算，用户在播放中手动滚动不会每帧被拉回，到下一次换段才重新跟随。`showEvent` 再同步；`finished` 与 `closeEvent` 都调用 `_dialog_closed()` 停止进度计时器、动画及必要取消，并在 `contextlib.suppress(RuntimeError, TypeError)` 内断开父播放器两路信号，防止对话框被主窗销毁后仍接收位置。主题新增 `QFrame#listItem[transcriptActive="true"]` 背景/边框及对应时间徽标前景/背景，使用既有语义色，暗/亮模式共用。确定性回归见 `tests/test_transcript_playback_sync.py`（36 段离屏 pytest-qt：初始高亮、前向、反向、点击、停止归零、关闭后信号不再驱动）。

## 13. 界面实现规范

### 13.1 主窗口状态与布局

`RecorderWindow(QMainWindow, theme, context)`：库/设置/录制模式由 `_mode` 控制，另有 `_busy` 防重入会话。窗口 `resize(1277,802)`、min `1000×680`、标题“录音机”、应用图标、`WA_TranslucentBackground`。`showEvent` 首帧后用 `QTimer(0)` 调 `_initialize_backdrop`；非禁用时 `enable_mica(winId,dark)`，成功则根背景透明透出Mica，失败设主题纯色。主题变化更新 `mica.set_window_dark`、根背景、全套图标、自绘控件。`RECORDER_DISABLE_MICA=1` 强制纯色。

| 区域 | 关键实现 |
|---|---|
| 左侧栏 | `sidebar.setFixedWidth(330)`；导入行边距 `(12,8,16,0)`，按钮137×48；列表/空态用 QStackedWidget；滚动列表边距 `(15,0,17,10)`、项间距8；`ReferenceListItem` 自绘选中红条/悬停，上下文菜单信号 |
| 右标题 | `right_header`高78、边距 `(30,0,20,14)`、间距6；`ElidedLabel` 全名存tooltip；spinner+状态标签；共享/更多 38×38 图标按钮 |
| 波形区 | `ReferenceWaveform` 拉伸占满剩余；自绘时间标尺/刻度、峰形、标记、位置；鼠标点击/移动/释放换算时间并夹范围；录制态用实时桶绘制红色填充 |
| 底栏 | `bar.setFixedHeight(101)`，普通边距 `(30,0,37,0)`；设备按钮宽232、录制圆73×73、时间组宽262；`_apply_bottom_bar_mode()` 切换普通/录制可见性、边距、伸缩因子、时间组160、模式属性并 re-polish。自绘按钮 `RecordCircleButton`、`PlayCircleButton`（普通红底白圈；录制态停止方块；播放/暂停切换）刷新 mode 后重绘 |
| 菜单与弹层 | QMenu 置底栏上方弹出；标记 popup 用 `QFrame(self, Qt.Popup)` + `WA_DeleteOnClose`，`self._markers_flyout` 清引用；销毁的 Qt 对象由 `RuntimeError` 守卫。主题 `changed` 连接用 QObject bound method（如 `ReferenceListItem._refresh_accent`），不能连捕获已删控件的 lambda |

### 13.2 交互线程与定时器

- `TaskRunner`：`QThreadPool` 最大3线程；`submit(function,on_success,on_error,on_finished=None)` 将 QRunnable 内的 `_TaskSignals` 排队回 GUI；`shutdown(timeout_ms)` 清队列/等待。异步任务：波形计算、最终保存、转录后台线程、单条及批量导入（逐文件顺序后台）、单条导出、恢复、修剪、撤销；用回调在成功路径更新模型/UI；错误绝不在工作线程碰 QWidget。**例外**：批量导出与批量删除在 GUI 线程同步循环，只设置等待光标，不经 TaskRunner，循环期间事件循环阻塞。对象关闭时信号已断开/接收者随父销毁。
- 定时器：录制UI刷新约60ms；保存磁盘检查5000ms；设备枚举兜底5000ms；首次显示后约300ms枚举麦克风；启动后240ms触发扫描，孤儿提示再延后约80ms。播放位置/状态由 QMediaPlayer 信号驱动；波形载入完成可延迟约320ms再显示“播放就绪”。
- 速度/音量与重选：`_select_recording` 每次执行都设 `_speed=1.0`、`playback.set_rate(1.0)`，紧接着 `playback.set_volume(0.8)`；因此不仅构造/重构/重启回默认，高级设置中调过滑块后关闭对话框触发刷新重选，也会把输出音量恢复到 0.8、速度 1×。滑块只改播放器当前输出并标百分比，不写设置文件。主题、字体、图标尺寸主要在 `theme.py` QSS/调色板和各绘制类常量；做外观移植应一处改语义色再核对截屏，不要散落硬编码。

### 13.3 设置/扩展对话框

- **ReferenceSettingsView**：懒创建（首次 `show_settings()`）；`ExpanderCard` + `SettingHeaderButton` 自绘展开头；ChoiceGroup/RadioRow 复选。格式/质量/主题变化→SettingsService.update→theme.apply_mode/宿主通知。三卡片及 About/许可/隐私/反馈为本地行为，不在此页放高级项。`PROJECT_ROOT = Path(__file__).resolve().parents[3]`；“许可”尝试打开其下 `README.md`，“第三方”尝试打开 `THIRD_PARTY_NOTICES.md`，缺失则 `show_info` 标题“文件不可用”、正文“未找到文档：<路径>”。单文件冻结态下 `__file__` 位于临时解压的 `_MEI.../recorder/ui/`，`parents[3]` 是临时目录的父级（通常是启动目录的父级），而打包 datas 不含这两份文档；只复制单文件 exe 时许可/第三方按钮通常不可用，详见 14.2。
- **AdvancedSettingsDialog**：从 context 设置读初值；路径行、保存位置更改/打开；设备下拉系统默认+设备名；降噪复选框；语言/模型下拉；音量滑块。每个控件信号直接 `_update` 持久化（音量除外）；模型标签带约75/145/460 MB大小。目录选择新路径要应用可写校验；`ensure_save_directory` 回退由服务处理。模态最小宽620；关闭后发 changed 让主窗重扫/刷新。
- **LibraryToolsDialog**：刷新时调 `Database.list_recordings(search=...,sort=...,transcript_status=...)`；结果行含复选框和元信息；排序UI映射 created_desc/name_asc/duration_desc（服务支持更多排序不意味着UI全暴露）；状态筛选all/0/1/2；全选只作用当前结果；批量导出 M4A 在 GUI 线程同步循环写入所选目标目录、按唯一名命名、仅设等待光标并汇总错误；批量删除二次确认后同样同步逐项 trash。模态默认860×650、最小720×520。
- **TranscriptDialog**：模态默认760×620、最小640×500；`_load_recording`/`_render` 展示缓存或空态；workers/progress timer/cancel 如第12节；`_TranscriptRow` 点击发 `seekRequested(seconds)` → 主窗定位并播放，播放位置由父播放器实时回推当前段高亮与滚动条（算法、220ms 动画、反向/归零和关闭解绑见 12.3）；复制按钮拼接纯文本换行；重转录覆盖成功缓存；关闭时取消。所有后台/播放器信号通过 Qt 队列回 UI。
- **TrimDialog**：从录音取时长和波形，开始/结束 QSlider+DoubleSpinBox 双向同步；`values()`给起止，强制开始<结束及至少0.05s，结束上限为真实时长；预览选区；确认后主窗异步调用 ClipService.trim，成功/失败/撤销提示。`TextEntryDialog`支持传入validator实时显示错误、禁用确认，value() trim；重命名validator用文件规则，标记无validator允许空备注。
- 主窗右键菜单顺序：重命名录音→在文件夹中显示→分隔→导出为M4A/WAV→分享→转录文本→剪辑→撤销剪辑（enabled=can_undo）→分隔→搜索、排序与批量操作→高级设置→分隔→删除。更多菜单：重命名、在文件夹中显示、删除、分隔、设置。分享：选中为库项且有路径时调用 `windows_integration.share_file`，当前恒抛 `RecorderError(code="share_unavailable")`，UI调用 `QApplication.clipboard().setText(path)` 并提示已改为复制路径；不声称已接WinRT。任何重命名/删除后刷新选中项，缺失项报错不清缓存。

### 13.4 主题与图标

`theme.PALETTES`含 light/dark 两套语义色：light window `#F3F3F3`、text `#1B1B1B`、accent `#C43E3E`；dark window `#202020`、text `#FFFFFF`、accent `#E05252`；参考侧栏/底栏使用低透明度 tint（light sidebar `rgba(230,241,251,78)`、bar `rgba(242,247,252,165)`；dark sidebar `rgba(255,255,255,6)`、bar `rgba(32,32,32,180)`），具体控件色以 `theme.py` 常量为准。`build_stylesheet(dark)` 生成应用 QSS；`build_palette(dark)` 设置QPalette；`ThemeManager` 是 QObject，`dark/mode/colors()`，`apply_mode`接受设置值/具体light/dark，`_detect_system_dark`读 Qt颜色方案，系统变化时仅system模式跟随并发 `changed`。`icons.py` 内联SVG+QPainter在指定前景色/2x比例渲染，不在磁盘放位图图标（应用ico打包用）；`mica.py` ctypes调用 `dwmapi.DwmSetWindowAttribute` 设置深色标题栏及Mica/backdrop，属性不支持/调用失败返回 False走纯色，不因装饰失败影响启动。

## 14. 构建与发布工程

### 14.1 主交付：单文件 exe

1. 源仓库不含 `.venv/build/dist/.artifacts`、模型、用户录音/数据库/日志/exe。克隆/进入根目录；Windows 11 x64、Python 3.12 64 位（`py -3.12` 或 PATH 的 `python` 可用）＋首次联网。
2. `build_exe.bat --no-pause`（`compile.bat`仅原样转交参数/退出码）：切到脚本目录；`.venv`不存在则 `py -3.12 -m venv .venv`，失败后试 `python -m venv`，并断言解释器版本为3.12；若无法导入 `PyInstaller,PySide6,sounddevice,faster_whisper,ctranslate2,imageio_ffmpeg` 则安装 `.[build]`：PATH 有 `uv` 先 `uv pip install --python .venv\Scripts\python.exe -e ".[build]"`（`UV_HTTP_TIMEOUT=600`），失败回退 `.venv\Scripts\python.exe -m pip install --disable-pip-version-check -e ".[build]"`；已存在且导入齐全的旧venv不自动卸载/更新；删除旧 `dist\Recorder.exe`；运行 `.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --distpath <root>\dist --workpath <root>\build\pyinstaller-onefile packaging\recorder_onefile.spec`；确认输出存在并打印大小/未签名警告；不带`--no-pause`时结束暂停，失败返回1。镜像可设 `UV_DEFAULT_INDEX`/pip配置，不是项目写死。
3. `packaging/recorder_onefile.spec`：入口 `src/recorder/__main__.py`，`pathex=[src]`；`collect_all("imageio_ffmpeg")`、`collect_all("faster_whisper")`（必须含 `faster_whisper/assets/silero_vad_v6.onnx`）；`copy_metadata("hf_xet")`（huggingface_hub靠dist-info决定Xet，缺元数据退化HTTP）；若有 `vendor/ffmpeg/ffmpeg.exe`优先收进`vendor/ffmpeg`；hiddenimports含 `recorder.app,faster_whisper,hf_xet,ctranslate2,tokenizers,av,onnxruntime`及collect_all结果；排除QtWebEngine/QtQuick/QtQml/Qt3D/QtCharts/QtDataVisualization/QtPdf/QtPdfWidgets等未用大件；`optimize=1`、icon `packaging/recorder.ico`、`name="Recorder"`、`console=False`、`upx=False`、`runtime_tmpdir="."`。最后一项让受限会话不依赖 `%TEMP%`，运行时在启动当前目录解压 `_MEI*` 并退出清理。PyInstaller onedir `packaging/recorder.spec`结构相同但COLLECT成目录，不由主脚本产出。
4. 目标机无需 Python/.venv/系统FFmpeg（随归档的 imageio ffmpeg 与 Qt 平台/多媒体插件、ctranslate2、onnxruntime 等需齐全）；模型首次使用下载到数据根Models，不内嵌。`QSystemTrayIcon`等不涉及。

### 14.2 实测产物与边界

当前源码最终单文件在本机构建：`dist\Recorder.exe` **194,729,646 字节**，SHA-256 `49D2D2E667CF5CD559441546E178735AAA91D1C1D7C512180816CDBBC888E3D5`（含转录播放同步）。已用全新隔离数据目录验证冻结 exe 的界面、真实录音/播放/设置/主题/导出/剪辑撤销/导入删除，以及 small 模型粤语输入实际3段：“請問地鐵站喺邊度呀?”、“行過前面兩個街口就見到啦。”、“多謝你幫手。”（见[验证记录](VALIDATION.md)）。完整转录修复在冻结 exe 的「转录文本」窗口对真实 298.22 秒录音点击「重新转录」实测：进度约 9%→91%，约 61 秒完成后日志 157 段，SQLite 中为 157 个递增分段、1321 字符、首段 0.00 秒/末段 296.16 秒（覆盖 99.3%），相比旧实现 15 段/175 字符仅覆盖约 10%。本次重建后又在冻结 exe 的同一 157 段窗口点击早期分段，实测真实播放时滚动条从顶部逐段移动到约209像素，红色当前段高亮推进到约31秒的段落；关闭弹窗与主窗正常。不同机器/依赖补丁版本/构建环境可能生成不同字节数与哈希，这组数值是交付快照非稳定复现值；验收看能力不盯哈希。**未代码签名**：移动/下载到其他电脑可触发 SmartScreen/MOTW；正确发布路径是可信代码签名/商店分发，不是要求用户关闭安全检查。此前本机实验性关闭开关不在源码、不随产物、不应作为重建步骤。
- `packaging/windows/` 与 `scripts/build_onedir.ps1` 是历史附加链路：onedir可生成约485MB目录版；MSIX曾用MakeAppx产出约200.8MB未签名包，签名/安装验收未完成，且不应假定其含最新粤语修复；主构建脚本不重建它们。`dist\Recorder-Portable`曾为嵌入式Python签名启动器+依赖数据目录的免SmartScreen实验替代，不是单文件，不一定同步最新代码，只保留作备选说明，不能代替当前主交付验收。
- **单文件未内嵌仓库说明文档**：`README.md` 与 `THIRD_PARTY_NOTICES.md` 不在 onefile datas；设置页的许可/第三方按钮按 13.3 从解压运行环境的 `parents[3]` 寻址，因此只复制 exe 到另一台机器时这两个按钮通常提示“未找到文档”。这不影响录音/转录/导出核心功能；需要可点击许可/条款时随发布包另附对应文档，或后续把文件加入 datas 并在冻结态改用 `sys._MEIPASS` 定位（完整转录修复未改打包脚本或归档资源布局）。
- 未启用UPX；归档大小主要来自Qt/PySide/faster-whisper/CTranslate2/NumPy/FFmpeg等。`hf_xet`原生模块与metadata、faster-whisper VAD资产、imageio ffmpeg是打包依赖完整性检查点；当前推理已关闭 VAD 硬过滤，但 `collect_all("faster_whisper")` 仍会带入其 assets 目录的 ONNX（库代码仍可能导入/初始化相关模块，保留可避免冻结缺资源）。缺 hf_xet 元数据、传递资源或 FFmpeg 分别可导致下载退HTTP慢、库兼容/缺资源异常或编码探测失败。
- 启动目录须可写（`runtime_tmpdir="."`）；如受限到不能解压，放普通可写目录运行。数据根回退可处理AppData/Temp拒绝，但不能挽救解压目录完全不可写。exe/onedir/MSIX均未签名，无法承诺任意机器直接运行无SmartScreen。

## 15. 质量保证与追踪

- **自动测试**：14个文件80项（`pytest`快速CPU/FFmpeg真实子进程/临时SQLite；真实麦克风用状态机注入；Qt测试offscreen或pytest-qt）：`test_capture`、`test_ffmpeg`、`test_waveform`、`test_database`、`test_settings`、`test_paths`、`test_files`、`test_editing`、`test_recovery`、`test_transcribe`、`test_transcript_playback_sync`、`test_ui_regressions`、`test_trim_dialog`、`test_packaging_manifest`。`scripts/test.ps1`设PYTHONPATH=src并用venv跑 pytest与ruff；也手动 `python -m compileall -q src tests`。测试替身/假模型只验证调用契约，不能作为模型效果证据。新增两项 pytest-qt 回归使用真实 `TranscriptDialog` 与父窗信号替身，覆盖高亮、滚动、点击、反向、重播归零与关闭后解绑。
- **实机证据**：完整环境与逐项结果见[VALIDATION.md](VALIDATION.md)，包括UI对照原Windows Recorder截图、内置/蓝牙真实WASAPI采集、M4A/MP3/WMA/FLAC/WAV编码、导出/导入/剪辑/撤销、small模型真实中文/粤语（合成TTS与人声样本边界）、模型下载HTTP/Xet与历史VAD资源冻结修复。完整转录修复的真实证据：298.22 秒人声录音的旧输出 15 段/175 字符（VAD 移除 268.556 秒）；修复后的纯模型对照与冻结 exe 界面重新转录均为 157 段/1321 字符、首末覆盖 0.00–296.16 秒，仅 4 处间隔超过 3 秒，界面等待约 61 秒。准确性限制没有被这条覆盖证据消除。转录播放同步的真实证据：同一 157 段结果在源码版和重建冻结 exe 中点击早期段落后实际播放，UIA 读取垂直滚动条值持续变化（源码每秒采样 5/34/39/73/73/107/107/141/175/209；冻结版 5/5/39/39/73/107/107/141/141/209），截屏确认约31秒的当前段显示红色边框/红底时间徽标，之前高亮的00:00:00段消失于滚动区域；未将用户真实录音或转录正文提交仓库。历史段里旧测试数(69/72/73/74/76/78)与旧exe大小哈希属于当时里程碑，不是当前基线。
- **合成2h音频**：720,000峰生成约6.1s、追踪峰值内存约12.11MB、512列约3.48ms/次；首次载入约4.62s（含提取入库），已缓存恢复约1.96s、工作集约172.9MB。是波形/内存证据，不等价实时2h录制稳定验证。
- **已知技术限制**：CPU int8 only；分享接口无WinRT实现；无完整i18n层（中文UI为主，个别英文语言名/格式名）；冷启动源码实测约1.8–2.0s未达早期<1.5s；2h实时采集中断/磁盘持续增长未实测；small英文未单独验证；原生Windows依赖使Linux/macOS不可直接跑；未签名分发限制；单文件不内嵌许可/第三方文档；剪辑撤销的跨文件系统/数据库更新不是严格原子两阶段操作，失败窗口见第10节。转录已取消会漏掉大段语音的 VAD 硬过滤并禁用跨窗口条件继承，实测覆盖显著改善，但小模型仍可能误认同音字、专名、人名和重复短句，不能把“覆盖到尾部”宣传为逐字准确。

## 16. 变更与重建检查表

1. 先搭起 models/paths/settings/database 并用临时目录测试读写、回滚与 schema；再实现 FFmpeg/waveform（真实子进程测试），最后采集状态机（注入块+实际WASAPI冒烟）。
2. 服务之上实现 TaskRunner 与主窗三态（库/设置/录制）；所有后台结果回主线程。先完成录音→保存→列表→播放主链路，再加标记、文件管理、设置、扩展对话框。
3. 扩展功能保持入口和边界清晰：剪辑先写备份+DB原子更新再撤销；转录先language mapping/prompt测试再线程模型下载/取消；打包先确保VAD、ffmpeg、hf_xet metadata齐全再冻结冒烟。
4. 每次改动更新功能/技术/计划/README对应条目、测试计数、证据位置；运行 `tests`、`ruff`、`compileall`，至少做相关真实/冻结验证。不要把临时实验证书、私有镜像地址、个人路径、用户录音或模型写进仓库。
