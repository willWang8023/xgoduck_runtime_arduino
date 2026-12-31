# 云熙拟人化轻量定制说明（`custom/yunxi` 分支）

- **官方基线**：`LuwuDynamics/xgoduck_runtime_arduino` **`v0.3.12`**（commit `4877265`）
- **定制原则**：最少改动、配置可开关、异常无损回退、离线本地缓存、开源无硬编码个人姓名与凭据。
- **官方 `README.md`**：保持原样，未作修改。

## 一、云熙定制功能

取代官方小鸭子的两声嘎嘎与兴奋 `wheee` 叫声，改为拟人化「从睡梦中轻轻苏醒」：

1. **开机提示音（第一阶段，`network` 网络连接成功）**
   - 播放轻柔苏醒鼻音候选：`python/assets/yunxi/wake-breath-01.wav`（`"唔……"`）、`python/assets/yunxi/wake-breath-02.wav`（`"嗯……"`）。
   - 每次开机随机选择，避免连续重复；支持在 `app is None` 离线阶段播放，异常自动回退官方提示音。
2. **分时段问候（第二阶段，`voice_service` 语音服务就绪）**
   - 仅在 `app.state == 'idle'` 且单次锁存（`claim_welcome_once()`）时播放。
   - 覆盖 5 个本地时间段：`early_morning`（5–8 点）、`morning`（9–11 点）、`afternoon`（12–17 点）、`evening`（18–22 点）、`late_night`（23–4 点）。
3. **唤醒提示音**
   - 本地播放 `python/assets/wake-yunxi.wav`（`"我在。"`，`1.12s`，`16kHz / 1ch / 16bit PCM`）。
4. **自定义用户称呼**
   - 默认开源配置 `preferred_name` 与 `user_display_name` **均为空字符串**（零硬编码个人姓名），自动使用无姓名通用问候音频。
   - 用户可在本地编辑 `python/assets/yunxi_custom.json` 填入自定义称呼，再运行 `tools/generate_yunxi_audio.py` 生成个人化 `named` WAV 资产（个人音频建议仅保留在本地，勿提交至公开仓库）。
5. **保留官方系统音**
   - `binding_required`、低电量提示及其他官方系统音全部保留不变。
6. **角色文案模板**
   - `python/assets/yunxi_persona_copy.json` 提供带 `{user_name}` 占位符与无用户名通用的参考文案。
   - `first_meet_text`（`"你好，我是云熙，很高兴见到你。"`）仅保留在配置字段中，不用于日常开机播报。

## 二、音频资产与生成方式

- **随仓库分发的正式运行音频（共 8 个，均为 `16kHz / 1ch / 16bit PCM`）**：
  - `python/assets/wake-yunxi.wav`
  - `python/assets/yunxi/wake-breath-01.wav`
  - `python/assets/yunxi/wake-breath-02.wav`
  - `python/assets/yunxi/greet-early-morning-generic-01.wav`
  - `python/assets/yunxi/greet-morning-generic-01.wav`
  - `python/assets/yunxi/greet-afternoon-generic-01.wav`
  - `python/assets/yunxi/greet-evening-generic-01.wav`
  - `python/assets/yunxi/greet-late-night-generic-01.wav`
- **音频来源与分发许可**：上述 8 个通用 WAV 均由本地 `Qwen3-TTS`（`serena` 音色，`speed=1.0`）合成生成，不含第三方版权音乐、不含任何个人姓名或录音。`Qwen3-TTS` 权重与生成工具遵循各自上游许可，本分支新增脚本（`python/yunxi_custom.py`、`tools/*.py`、`tests/test_yunxi_custom.py`）沿用仓库许可。
- **修改称呼或文案后重新生成缓存**：
  ```bash
  export XGODUCK_TTS_BASE_URL=http://<your-tts-host>:8000/v1
  export XGODUCK_TTS_API_KEY=<your-api-key>
  python3 tools/generate_yunxi_audio.py
  ```
- **可选音频后期优化工具**：`tools/optimize_yunxi_audio.py`（纯标准库，用于响度归一化、静音裁剪、高通滤波与软限幅）。

## 三、启用、关闭与恢复官方

- **关闭定制（保留代码）**：编辑 `python/assets/yunxi_custom.json`，将 `"enabled"` 改为 `false`，重启语音服务即可恢复全部官方提示音（也可单独关闭 `network_cue_enabled`、`welcome_enabled` 或 `wake_cue_enabled`）。
- **完全恢复官方代码**：切换回 `master` 分支（`git checkout master`）即可回到未修改的官方 `v0.3.12`。

## 四、已知限制与待办说明

1. **当前实际生效唤醒词仍是“小鸭小鸭”**：
   - 本分支未替换端侧唤醒模型，实际加载的是官方 `python/models/xiaoya.onnx` → `xiaoya_int8.bin`（`wake_neon` 后端）。
   - 如云端平台角色系统提示词仍包含旧版文案，可能在对话中误报“小陆同学”或“Hi Luka”；请在云端平台同步更新角色提示词。
2. **自定义唤醒词尚未实现**：
   - “云熙云熙”/“你好云熙”等专属声学唤醒模型目前仍在调研阶段，尚未集成进本分支。
3. **已知“一次唤醒、两次回答”体验问题**：
   - 因 `wake-yunxi.wav` 为 `1.12s` 口语应答（`"我在。"`），且官方运行时在提示音结束后会将紧接采集到的音频帧补传并持续上送云端；若用户在提示音后紧接着再次呼唤，云端会再次回复（例如 `"嗯，我在呢。"`），叠加本地 `"我在。"` 形成“两次回答”。
   - 后续计划评估将 `wake-yunxi.wav` 替换为短促非口语提示音，或增加短尾音保护（同时保留正常紧接指令的补传）。

## 五、文件变更清单

- **修改官方源码（2 个文件，合计 `+28 / -3` 行）**：
  - `python/voice_application.py`（`+2 / -1` 行）：`_play_wake_sound()` 调用 `resolve_wake_cue(WAKE_CUE)`。
  - `python/voice_process.py`（`+26 / -2` 行）：在 `ConnectionSounds` 中按需播放 `network` 与 `voice_service`（仅 `idle`），异常自动回退官方提示音。
- **新增文件**：
  - `python/yunxi_custom.py`
  - `python/assets/yunxi_custom.json`
  - `python/assets/yunxi_persona_copy.json`
  - `python/assets/wake-yunxi.wav`
  - `python/assets/yunxi/*.wav`（7 个通用音频）
  - `tools/generate_yunxi_audio.py`
  - `tools/optimize_yunxi_audio.py`
  - `tests/test_yunxi_custom.py`
  - `docs/yunxi-custom.md`
