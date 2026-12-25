# Recorder v1.0 验收与证据记录

记录日期：2026-12-25；环境：Windows 11 Build 26300、Python 3.12、PySide6、sounddevice、FFmpeg 9.0.2、faster-whisper。

## 自动化检查

| 检查 | 命令 | 结果 |
|---|---|---|
| 单元/集成测试 | `.\.venv\Scripts\python.exe -m pytest -q -o addopts=""` | **69 passed** |
| 静态检查 | `.\.venv\Scripts\ruff.exe check src tests scripts` | 通过 |
| 字节码编译 | `.\.venv\Scripts\python.exe -m compileall -q src tests scripts` | 通过 |

覆盖：SQLite 数据层、设置校验与五种录音格式、FFmpeg 编码/导出/剪辑、波形峰值、命名/重命名/回收站/导入、崩溃恢复、剪辑撤销、转录缓存/失败/取消、采集状态机与无死锁回归、标记弹层生命周期、TrimDialog 时间范围、AppxManifest 结构。

## 实际运行证据

| 范围 | 证据 | 状态 |
|---|---|---|
| 界面参照 | 打开系统「录音机」11.2610.2.0，核对空库、已加载、播放、录制、设置与格式/质量/主题选项；按截图重构 | 完成 |
| 主界面 | 左侧导入/列表、选中红条、右侧时间标尺与波形、底部传输条与原版布局一致；截图见 `docs/screenshots/` | 完成 |
| 录音 | 真实 WASAPI 48 kHz 双声道采集；新界面录制 23 秒/40 秒并保存 M4A | 完成 |
| 暂停/继续 | 05.63 秒暂停，计时保持 05.63 不变；继续到 10.17 秒停止，保存 160,322 字节 M4A，侧栏 0:10 | 完成 |
| 播放 | 新界面播放推进到 01.04 秒并切为暂停按钮；波形点击跳至 3.13 秒、拖动至 0.92 秒 | 完成 |
| 五种格式 | AAC/M4A、MP3、WMA、FLAC、WAV 均经 FFmpeg 编码并写入设置测试；默认 AAC | 完成 |
| 重命名 | 对话框改为 `Renamed Flow Recording`，数据库、侧栏与磁盘文件同步 | 完成 |
| 导出 | 5.94 秒 WAV，523,854 字节，探测 `pcm_s16le` | 完成 |
| 剪辑/撤销 | 选择 1.0–4.5 秒，时长 5.94→3.5 秒；撤销恢复 5.94 秒并提示「已撤销剪辑」 | 完成 |
| 标记 | 添加/查看弹层/点击 00:00:02 跳转到 2.0 秒；修复自动销毁后的失效引用 | 完成 |
| 转录 | 新转录对话框用真实 tiny 模型完成 5.94 秒英文语音，两段文本；点击第二段跳至 3.80 秒并播放 | 完成（tiny/英文） |
| 默认 small / 中文 | 模型无缓存→下载并转录 8.34 秒中文 TTS，23.45 秒、两段；初次输出繁体。加入「请使用简体中文」提示词强制重转录（缓存模型，6.71 秒）得到两段简体文本并更新缓存 | 完成（small/简体中文） |
| 菜单 | 更多菜单四项与分隔线、设置跳转；速度菜单六档，选 2× 生效 | 完成 |
| 扩展弹窗 | 录音库搜索 0/1 条、全选启用批量按钮；高级设置、剪辑对话框可用 | 完成 |
| 高级设置 | 降噪开、语言 English、模型 tiny 持久化；播放音量 80→55 运行时为 0.55 | 完成（音量仅当前会话） |
| 主题 | 浅色→深色持久化、`theme.dark=True`；暗色 Mica 实图正常 | 完成 |
| 启动/内存 | 设置页懒构建、PortAudio 懒导入、麦克风枚举延后首帧；窗口内 `show` 完成 1.73→1.42 秒；外部窗口可见 1.80–2.04 秒；工作集约 173 MB | 有改善但未达 `<1.5s` |
| 长音频 | 合成 2 小时 AAC（29.36 MB）：波形 720,000 个峰值、提取 6.1 秒、Python 追踪峰值 12.11 MB；首次 UI 扫描并载入 4.62 秒、已缓存波形再开 1.96 秒；全时长聚合 512 列约 3.48 ms/次；工作集 172.9 MB | 合成文件通过；实时 2 小时录制未测 |

## 打包状态

- **PyInstaller onedir**：`dist\Recorder\Recorder.exe`，约 484.9 MB，包含 Qt 多媒体/平台插件、随包 FFmpeg、ctranslate2。
- **未签名 MSIX**：`build\msix\Recorder.msix`，200,794,814 字节，407 个包条目 CRC 通过，包含 manifest、blockmap、Recorder.exe 与 FFmpeg。
- MSIX SHA-256：`43d9218790dc3b41190c3935591e9880fdf2564dd889f9e37bc305284cc79e24`。
- 已修复 manifest：`DefaultTile` / `SplashScreen` 嵌套、受限能力顺序。
- 签名尝试：SignTool 10.0.28000/10.0.26100 报 `ImportCertObject` 拒绝访问或格式不识别；WinApp CLI 也报证书/目录访问被拒绝。临时证书已删除，未加入信任存储。
- 自动启动冻结 exe 被 Windows SmartScreen 未签名提示拦截，未绕过；**没有完成安装、升级、卸载、干净机验收**。

## 未完成 / 未达标

1. 受信任签名的 MSIX、实际安装启动验证、干净 Win11 机器验收。
2. 冻结 exe 运行时冒烟（SmartScreen 或签名前置条件）。
3. `<1.5s` 冷启动目标（当前外部窗口可见约 1.8–2.0 秒）。
4. 2 小时实时麦克风连续录制、长时间写入与录音期间的稳定性未测（合成 2 小时音频的波形与载入已通过，见上表）。
5. `small` 英文效果、模型下载失败后的界面重试未实测；自动检测到中文时可能输出繁体（显式选择简体中文时已用提示词修复）。
6. 系统分享面板未接通，当前回退复制路径。
7. 默认窗口物理尺寸已与系统参考对齐（本应用实测 2047×1343，系统 2048×1343；截图均为 1596×1047），主要控件位置按同一尺度校准。保留 Qt 原生标题栏导致标题图标/标题比系统自定义标题栏略靠左；设置页返回箭头仍位于内容区左上角，未移入标题栏内。

**结论：** 源码版 Recorder v1.0 可运行，核心录音/播放/列表/标记/剪辑/导出/管理/转录/设置流程通过自动化与实机验证；由于签署/安装验证、冻结包运行、冷启动目标与长录音基准未完成，不能声称整个目标已完全达成。

## 2026-12-25 全面功能审计（冻结单文件 exe）

以下为该轮最新实测，补充并更新早先“冻结包运行时未验证”的旧状态。使用 `.artifacts\audit-data` 等独立数据目录，未动正式录音库。

### 自动检查

- `ruff check src tests scripts`：通过
- `python -m compileall -q src tests scripts`：通过
- `pytest -q -o addopts=""`：**74 passed**（新增已删除录音卡片主题信号回归）

### 冻结 exe 实际运行

| 功能 | 实测操作与结果 | 结果 |
|---|---|---|
| 启动/空库 | 独立数据根启动最新单文件 exe；空库提示、麦克风（Surface High Definition Audio）识别、禁用态播放/标记按钮正确；保存目录自动回退 `audit-data\Recordings` | 通过 |
| 录音 | 点击开始→约 1.8 秒暂停→继续约 1.8 秒→停止；底部暂停按钮切为“继续录制”，计时暂停/恢复正确；生成 4.33 秒 AAC 文件 71,641 字节；列表、波形、缓存清理正常 | 通过 |
| 播放控制 | 播放 1.4 秒后当前计时 00:00:00.69、按钮变“暂停”；暂停 700ms 后计时保持 0.95；点“跳转到开始”回 00:00:00.00 | 通过 |
| 标记 | 在 0 秒和 1.13 秒各添加一个；界面显示两个红点；数据库 Markers=2（0.0、1.137），录音/波形/峰值均存在 | 通过 |
| 转录（small） | 在冻结 exe 的转录弹窗点击“开始转录”；计时从 0:00 递增到 0:08，约 9 秒后显示“已在本机完成转录”；生成 1 段文本并写库（status=1）；日志确认 VAD filter、语言检测 zh、transcription_completed | 通过 |
| 设置页 | 通过更多菜单进入设置；录制格式卡展开显示 AAC/MP3/WMA/FLAC/WAV，音频质量显示自动/最佳/高/中等，主题显示浅色/深色/系统；真实点击深色后主题变暗并持久化 theme=dark，点击浅色恢复亮色 | 通过（修复后） |
| 高级设置 | Ctrl+, 打开：保存位置、默认麦克风、自动降噪、转录语言、本地模型 small、播放音量 80；Toggle 降噪并“完成”后 settings.json noise_reduction=true | 通过 |
| 重命名 | `rename_recording` 后数据库 DisplayName=质检重命名，磁盘文件同名，旧文件消失，2 个标记保留 | 通过 |
| 导出 | 导出真实 WAV（381,984 字节、mono 44.1 kHz、4.33 秒）与 M4A（71,641 字节） | 通过 |
| 导入 | 把导出的 WAV 重新导入，新增第二条 Recording、格式 wav、时长 4.33、波形存在且不重复 | 通过 |
| 剪辑/撤销 | `clip.trim(0.5, 2.5)` 得 2.0 秒文件；0 秒标记被移除，1.137 秒标记移位到 0.637 秒；转录状态清为未转录；undo 后恢复 4.33 秒、2 个原标记、转录 SUCCESS 及 51 字符文本，can_undo=False | 通过 |
| 删除 | 删除导入的 WAV：文件被送入回收站（原路径消失），数据库记录移除，剩余 1 条 | 通过 |
| 模型下载 | 全新空模型缓存、tiny：确认框→下载；UI 显示“正在准备模型…已等待”然后“正在下载…已下载 10.0/20.0/…/70.0 MB”；约 3 分钟下载完，VAD+语言检测+转录完成。最终启用 hf_xet 后日志出现 `xet-read-token`，完整下载/转录也成功 | 通过（较慢网络约3分钟） |

### 本轮发现并修复

1. **主题切换崩溃**：切换主题时报 `RuntimeError: libshiboken: Internal C++ object (PySide6.QtWidgets.QFrame) already deleted.` 并弹“Recorder 遇到未预期错误”。原因是 `ReferenceListItem` 用捕获 self 的 lambda 订阅长期存活的 `theme.changed`，列表刷新后旧卡片已删除仍被回调。已改为绑定方法 `_refresh_accent`（对象销毁自动断开），新增回归测试并验证冻结 exe 浅↔深切换、设置页关闭不再报错。
2. **hf_xet 实际未启用**：仅 hiddenimports `hf_xet` 时冻结包日志仍显示 `hf_xet package is not installed`。已将 `copy_metadata("hf_xet")` 加入两个 spec；归档确认包含 `hf_xet-1.8.2.dist-info/METADATA`，冻结 exe 新下载日志出现 `xet-read-token`。
3. **Xet 下载进度体验**：Xet 下载期间 `.incomplete` 为 0 字节，MB 不更新；未缓存且未见到字节时，标签明确显示“正在下载本地转录模型…正在接收模型数据，完成前无法显示百分比，请保持窗口打开”，并继续递增已等待时间。HTTP 回退路径则实时显示已下载 MB。

最终冻结 exe：`dist\Recorder.exe`，194,725,638 字节，SHA-256 `d3a970d323e9cae0ae170d4119758e8c092bfb7b24dc05c07c8f644c78f074ec`；归档含 FFmpeg、Qt、ctranslate2/av/tokenizers、hf_xet 元数据与 `faster_whisper/assets/silero_vad_v6.onnx`。自动测试 74 项全部通过。

## 2026-12-25 蓝牙耳机热插拔修复与录音验证

- 问题：程序启动后接入蓝牙耳机，菜单/底部设备不自动发现；重启程序才能看到。
- 原因：PortAudio v19.7 的设备表在初始化后缓存；原界面只在启动、打开菜单等时机调用不重扫的查询，且没有周期性热插拔检测。
- 修复：`list_input_devices(rescan=True)` 在无录音流时先 `_terminate()` 再 `_initialize()` 刷新端点表（实测约 37–43 ms）；RecorderWindow 连接 `QMediaDevices.audioInputsChanged` 并增加 5 秒 QTimer 兜底，仅在 `library` 模式重扫；打开麦克风菜单、开始/结束录音、关闭高级设置时也强制重扫。`capture_started` 日志补充设备名/索引。
- 回归测试：新增 `test_list_input_devices_rescan_reinitializes_portaudio` 与 `test_mic_button_refresh_discovers_new_bt_default`，全套 **76 passed**。
- 真实蓝牙耳机：本机 WASAPI 设备 `耳机 (Newmine)`（index 15，48000 Hz，2 通道）当前已连接。在最新冻结 exe 的底部麦克风菜单用真实点击+键盘选择后，标签变为“耳机 (Newmine)”，`settings.json` 的 `default_input_device` 持久化；点击录制约 3.2 秒并停止，日志确认 `device=耳机 (Newmine) device_index=15 samplerate=48000 channels=2`，保存 `录音 2026-12-25 21-31.m4a` 51,951 字节、3.260 秒、156,480 帧。FFmpeg 解码后峰值 0.01673、RMS 0.001069（-59.42 dBFS），每秒 RMS 均非零；主界面波形和“播放就绪...”正常。
- 说明：没有实际物理断开/重连蓝牙耳机（避免破坏当前连接）；热插拔通过 PortAudio 重扫、Qt 信号路径和模拟“新默认蓝牙设备到来”回归测试验证，耳机录音为真实设备实测。
- 最终 exe：`dist\Recorder.exe`，194,726,425 字节，SHA-256 `38c77d0b34886bebbeab07df0f2c73edc1a9796a2fe3593034c155770f36e461a`。

## 2026-12-25 全新 GitHub 克隆 compile.bat 编译验证

- 从 `https://github.com/githubjerry001/recorder.git` 最新提交 `74ba60e` 全新克隆到 `.artifacts\clone-compile-check`；确认初始没有 `.venv`、`dist`、`build`。
- 运行 `compile.bat --no-pause`（转发 `build_exe.bat`）：退出码 0；自动创建 `.venv`、安装依赖、运行 PyInstaller；生成 `dist\Recorder.exe` **190,364,791 字节**，SHA-256 `79e0d9aae8cae26c000007c0e96adad4393cfb46bd8f0afaf38940c79f558b1d`。
- 生成的 exe 已用独立数据根实际启动：主窗口正常，空库提示与 Surface 麦克风可见；归档内确认包含 FFmpeg、QtMultimedia、ctranslate2/av/tokenizers、hf_xet 及 dist-info、faster_whisper VAD ONNX。
- 依赖集收窄为 `PySide6-Essentials` + `PySide6-Addons`，不再拉取不用的 WebEngine/PDF，exe 体积由 194.7 MB 降至约 190.4 MB。安装脚本优先 `uv pip install`（设置 `UV_HTTP_TIMEOUT=600`，复用缓存），失败或不存在的机器回退到 pip；去掉无意义的 `pip install --upgrade pip`。
- 本机到默认 PyPI 很慢，全新克隆测试使用环境变量 `UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple` 指定可用镜像后成功。另一台机器首次运行需联网下载依赖，若使用 uv 且访问默认 PyPI 慢，可同样设置该环境变量；只用 pip 时遵循本机 pip 镜像配置。

## 2026-12-25 粤语转录支持与验证

- **自动化检查**：`pytest -q -o addopts=""` **78 passed**（新增设置持久化与粤语转录参数回归各一项）；`ruff check src tests scripts`、`python -m compileall -q src tests scripts` 均通过。
- **设置与界面**：`transcription_language` 的可选项由 `auto / zh / en` 扩展为 `auto / zh / yue / en`。在源码版高级设置中确认下拉框显示「粤语」且说明为「自动检测，或固定为简体中文 / 粤语 / English。」；用键盘将下拉框切到「简体中文」再切回「粤语」，每次都写入隔离目录的 `settings.json`（分别观测到 `zh`、`yue`）。
- **实现选择**：调查发现内置 `tiny/base/small` 模型的词表输出语言数为 99，而 faster-whisper 的完整语言表有 100 项；强行传 `language="yue"` 对这些模型会得到空结果或异常输出。因此 `yue` 选项内部使用模型支持的 `language="zh"`，并传入粤语口语提示词，日志同时记录实际 `language=zh` 与 `requested_language=yue`。`auto` 保持不加提示词的自动检测；`zh` 保持简体普通话提示词；`en` 等其它语言保持直接使用对应的受支持语言代码。
- **真实 TTS 输入**：使用 Edge TTS 7.4.2（最终构建不依赖、不联网调用它）合成三条 `zh-HK` 语音样本：9.62 秒天气、7.8 秒早晨对话、10.2 秒问路；用 FFmpeg 解码为 16 kHz 单声道 WAV 后由已缓存的真实 `small` 模型识别。三者使用最终提示词后均输出繁体字粤语口语文本；不传提示词时其中一条变成普通话改写，说明该提示词对固定粤语选项是必要的。不同提示词版本的对比结果保存在 `.artifacts` 临时实验中，不纳入产品依赖。
- **界面端到端**：在隔离数据目录准备上述三条样本，通过源码版界面选中 10.2 秒问路样本，点击「开始转录」；进度等待计时从 `0:00` 更新到 `0:09`，随后界面显示「已在本机完成转录」，出现三段可点击时间戳文本：「請問地鐵站喺邊度呀?」「行過前面兩個街口就見到啦。」「多謝你幫手。」。识别结果与合成文稿仅有「喇→啦」的用字差异，属于语音识别精度范围。
- **日志**：同一次转录记录 `Processing audio with duration 00:10.200`、`VAD filter removed 00:00.000 of audio`、`transcription_completed recording_id=bd9355e1-954f-462a-873e-a021eaf51ee6 segments=3 language=zh requested_language=yue`，证明界面选的粤语参数抵达了真实推理并正常写回结果。
- **重建冻结 exe 复测**：`build_exe.bat --no-pause` 退出码 0，生成 `dist\Recorder.exe` **194,727,140 字节**，SHA-256 `f12cc0a2091fbaf49a99a9fdf75d3ed9d49f5bed626c358fc5f8e7653d5d783e`。用全新的 `.artifacts\yue-exe-data`（三条 TTS 样本、`transcription_language=yue`、不复制任何旧转录缓存）启动重建后的 exe，在「转录文本」弹窗点击「开始转录」；进度从 `0:01` 递增到 `0:07`，约 9 秒后显示「已在本机完成转录」及上述三段繁体口语文本，截图保存在 `docs/screenshots/cantonese-transcript.png`。冻结版日志记录 `transcription_completed recording_id=e55f0720-6889-4023-84a5-01e73b1a6ede segments=3 language=zh requested_language=yue`，关闭弹窗和主窗口均正常。
- **范围说明**：以上验证输入为神经 TTS 合成粤语，不是不同年龄、口音和噪声条件下的真人现场录音；不能据此保证任意粤语录音的逐字准确率。粤语选项固定输出繁体口语（包含「唔該、喺、嘅、咗」等用词），不把繁体转为简体；`auto` 检测到粤语时仍可能按模型默认行为输出简体或混合用字。

## 2026-12-26 长录音转录不完整修复与真实录音回归

- **用户报告与定位**：实际录制 4 分 58 秒后界面显示「已在本机完成转录」，但只有零散片段且相邻时间戳大幅跳跃。检查冻结版实际数据库 `dist\RecorderData\recorder.db`（仅用于本机诊断，不提交）：录音 `9fdf2940-9e16-441b-8967-4334dabd1b1b`，大小 4,852,893 字节、298.220 秒、`TranscriptStatus=1`。旧日志记录 `Processing audio with duration 04:58.220`、`VAD filter removed 04:28.556 of audio`、`Detected language 'zh' with probability 0.95`、`transcription_completed ... segments=15 language=zh requested_language=auto`。原结果只有 15 段、175 字符、最后一段时间戳 192.38 秒；根本原因是服务显式启用 Silero VAD 且用默认阈值/最短静音规则，把大量真实语音判成非语音，并非模型未下载、文件缺失或缓存未刷新。
- **信号诊断**：把同一真实录音复制到临时目录，用缓存的 `small` CPU int8 模型只读对照。音频 298.22 秒且每个 10 秒窗口都有持续非零能量；默认阈值 0.5 只保留 8 个窗口共 29.66 秒，阈值降到 0.3/0.2/0.1/0.05（并缩短邻接静音）也只保留约 52.8/80.5/99.5/110.2 秒，且分布偏前段。因此未采用“略微调低阈值”的止血方案。
- **纯模型对照与选择**：`vad_filter=True` 的参考路径 22.4 秒、15 段/175 字符；`vad_filter=False, condition_on_previous_text=False, language='zh'` 为约 89 秒、157 段/1321 字符，首段 0 秒、末段 296.16 秒，仅 4 处间隔超过 3 秒（5.0/3.2/5.0/4.0 秒）。保持默认 `condition_on_previous_text=True` 而仅关闭 VAD 时耗时约 813 秒，并出现更多重复/续写，因此同时显式禁用跨窗口生成文本继承。该对照只读取录音副本，不改动原始音频；实验脚本和真实用户内容均留在被忽略的 `.artifacts`，不纳入仓库。
- **实现**：`src/recorder/services/transcribe.py` 的 `WhisperModel.transcribe(...)` 调用改为显式 `vad_filter=False, condition_on_previous_text=False`，保留 `beam_size=5`、CPU int8、所选语言映射/提示词、缓存与取消逻辑。`tests/test_transcribe.py` 的调用契约断言两个参数都为 `False`，防止未来退回静默过滤或跨窗口续写。未增删依赖、未更改音频文件、数据库结构或前台/后台线程模型。
- **自动检查**：`.venv\Scripts\ruff.exe check src tests` 通过；`python -m compileall -q src tests` 通过；`.venv\Scripts\python.exe -m pytest -q` **78 passed**（更新既有参数断言，测试总数仍 78）。
- **重新构建**：`build_exe.bat --no-pause` 退出码 0，生成单文件 `dist\Recorder.exe` **194,726,728 字节**、SHA-256 `34D6D143C641486B7DCB5360C0FFCBB4B67DE2B791CE20E937992705BBFF660C`。构建日志中的 `hf_xet` 无法写用户级缓存日志后回退控制台的提示不影响打包/推理，未改变项目数据策略。
- **冻结 exe 界面端到端**：用新构建单文件打开实际数据根，选中上述长录音，`Ctrl+T` 打开已有结果（旧页面可见时间戳跳跃），点击「重新转录」。进度在约 9%→91% 间递增并正常完成，未再出现旧 VAD 日志；冻结日志 `Processing audio with duration 04:58.220`、`Detected language 'zh' with probability 0.97`、`transcription_completed recording_id=9fdf2940-9e16-441b-8967-4334dabd1b1b segments=157 language=zh requested_language=auto`。UI 正常显示「已在本机完成转录」并可从首段滚到 04:54 的末尾分段，关闭弹窗/主窗口正常。
- **落盘结果核验**：重转后只读查询 SQLite，同一条录音 `TranscriptStatus=1`，JSON 共 157 个按开始时间递增的非空分段、1321 字符，首段开始 0.00 秒、末段结束 296.16 秒，时间覆盖约 99.3%；超过 3 秒的间隔仅 125.60→130.60、192.88→196.08、222.48→227.48、282.20→286.20 秒。旧结果仅覆盖约 10%（29.664/298.22 秒的 VAD 通过时间）且末尾 192 秒后文本缺失。结果与纯模型对照一致，确认新的冻结产物经 UI 实际走完整条链路并把更完整文本写回。
- **限制**：修复解决“长录音被 VAD 静默丢掉大段语音”的结构性问题；模型仍为 CPU int8 `small`，真实内容中的同音字、专名/人名/术语误认和少量相邻重复短句仍存在，不能承诺逐字准确或人工级校对。没有把该用户真实录音或其文字复制到仓库或截图目录；提交只包含聚合指标与修复代码。

## 2026-12-26 转录播放的当前段高亮与滚动条跟随

- **用户报告与定位**：播放转录文本时，语音、文本与滚动条需要适配，实际是滚动条不会随播放移动。原 `TranscriptDialog` 只在打开时完成一次渲染；`_TranscriptRow` 点击发出跳转信号让主窗播放，但对话框没有订阅主窗播放器的 `positionChanged`，也没有当前段状态或滚动逻辑。长录音有百余段、文本区可滚动时，声音继续前进而视口停留原处，用户难以把听到的内容与文字对应起来。
- **实现**：复用主窗实际发声的播放器，不复制音频、不起第二个播放器。对话框维护行、起始时间与当前段；按播放毫秒位置用 `bisect_right` 定位最近已开始段，段间隙保留上一段，早于首段不高亮。当前段用红色边框、红底时间徽标及主题高亮背景展示，亮色与暗色共用主题语义色。视口目标为当前行顶部在可视区约三分之一处并夹在滚动条范围内，`220 ms OutCubic` 平滑跟随；点击分段立即同步高亮/跳转，播放前进、向前跳转、重播和停止归零都重新对齐。对话框关闭或取消时停动画并断开父播放器信号。实现见 `src/recorder/ui/reference_extras.py` 与 `src/recorder/ui/theme.py`。
- **自动检查**：新增 `tests/test_transcript_playback_sync.py`，用真实 `TranscriptDialog`、真实主题、36 段测试文本替身和父播放器 Qt 信号替身，以 pytest-qt 离屏验证初始首段高亮、播放前进时滚动条与视口进入当前段、时间回退时反向跟随、点击行发出正确秒数并定位、播放器停止归零、对话框 reject 后父信号不再驱动。`.venv\Scripts\python.exe -m pytest` **80 passed**（原78项+2）；`.venv\Scripts\ruff.exe check src tests scripts`、`.venv\Scripts\python.exe -m compileall -q src tests scripts`、`git diff --check` 通过。新增测试不依赖用户真实录音、真实麦克风或模型。
- **源码界面实测**：用隔离数据根启动源码版，打开此前真实 298.22 秒录音的 157 段转录结果。初始截屏首段显示红色边框/红色时间徽标、滚动条在最上方；点击早期可见分段的文本后，主窗从该段位置真实播放，约每秒读取 Qt 无障碍垂直滚动条值依次为 **5、34、39、73、73、107、107、141、175、209**（读取间含界面遍历时间，不是毫秒采样）。滚动条实际移动，后续截屏可见当前高亮推进到约 00:00:31 的分段，原首段已滚出视口；不是仅改变滚动条数值而文本停在原处。
- **重新构建**：`build_exe.bat --no-pause` 退出码 0，输出单文件 `dist\Recorder.exe` **194,729,646 字节**，SHA-256 `49D2D2E667CF5CD559441546E178735AAA91D1C1D7C512180816CDBBC888E3D5`。构建时 `hf_xet` 仍提示不能写用户级缓存日志并回退控制台；不影响构建、此功能或录音/转录数据。
- **冻结 exe 界面实测**：启动重建后的单文件，打开同一隔离数据根、同一 157 段结果，仍用真实父播放器从已显示早期分段点击播放。初始首段高亮、滚动条值 0；约每秒读取到的垂直滚动条值依次为 **5、5、39、39、73、107、107、141、141、209**，同时截屏确认红色当前段推进到约 00:00:31、上方/下方相邻段落随滚动进入视口，说明归档内代码、主题与 Qt 播放信号在实际 exe 中生效。关闭转录窗口、主窗口均正常，退出后无 `Recorder` 进程或 `_MEI*` 残留。
- **边界**：验证使用开发机上已有的真实长录音，只读取/播放，不改音频、不重写转录，不在仓库、日志或文档提交正文或截图中的私密文本；以上仅记录时间点、段数、滚动条数值与通用 UI 状态。滚动采用离屏确定性回归加真实界面实测；未逐帧测量不同 DPI/超长单段换行下的像素位置，不能把约三分之一定位当作跨机器像素级保证。
