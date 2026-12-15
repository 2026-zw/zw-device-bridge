# Agent 真机操作说明

## 执行顺序

1. 确认可操作的测试板、端口和当前固件。先读 `status`，核对 MAC、版本和 ELF 指纹。执行写操作前用 `--mac`；可用时同时传 `--elf-sha`。
2. 只开一条串口连接。需要日志时在同一连接追加原始日志。指令成功回执与产品行为通过是两项不同的验证。
3. 一次只派发一个命令并等匹配 ID。现成的脚本见 `tools/zwbridge.py --help` 和 `tools/regression.py --help`。
4. 等待产品状态满足断言，再抓取证据。按键后读页面，截图后验证尺寸和完整性。对话按以下流程确认真实下行和播放排空。
5. 错误时保存最后状态和日志，再按匹配的 `turn` 清理。写命令超时先读状态确认是否已经执行。读命令可按原 ID 重试。`close` 返回 `playback_busy` 时，先重查同一轮播放状态，确认排空后再关闭。

## USB 协议

UTF-8，换行分帧。在同一串口中，协议行用 `@ZW:` 前缀，普通运行日志按原格式保留。每条请求最长 1024 字节（含前缀，不含换行）。`id` 为 1–40 个 ASCII 字母、数字或连字符。请求必须包含 `id` 与 `cmd`，响应带同一 `id` 和布尔 `ok`，失败时另含 `error`。

```text
@ZW:{"id":"probe-1","cmd":"ping"}
@ZW:{"id":"probe-1","ok":true}
```

| 命令 | 参数与证据 |
| --- | --- |
| `ping` | 验证传输层。由组件实现。 |
| `capabilities` | 返回 `protocol_version` 和 `commands`。先检查计划所需能力。 |
| `status` | `mac`、`elf_sha`、`state`、`page`、`version`。可附加 `internal_free`、`internal_largest`、`psram_free`、`sample_ms` 和能力信息。 |
| `memory` | 读取相同的内存和采样时钟字段。 |
| `audio_status` | 可选。由产品报告播放队列和音频输出状态。 |
| `key` | `key` 为项目支持的按键名。USB 示例支持 `increment`。 |
| `screen` | 回包 `id` 即截图标识。字段 `size`、`chunk_size`、`width`、`height`、`page`。 |
| `screen_chunk` | `capture` 为截图标识，`offset` 为字节偏移。回包 `data` 为十六进制，只按有效字节长度拼接。 |
| `screen_release` | `capture` 指定要释放的截图。完成或失败后都调用。参考工具限制单帧 96 KiB、块长 384 字节。 |
| `chat` | `text` 为不超过 256 UTF-8 字节的测试问题，命令 ID 用作 `turn`。 |
| `close` / `cancel` | `turn` 必须匹配被关闭或取消的对话。 |
| `interrupt` | 与 `cancel` 采用相同参数，供正在播报的轮次使用。 |
| `reboot` | 可选。核对目标和操作授权后才发送 `confirm: true`。收到确认回包后重新识别串口和固件。 |

可选命令依赖项目适配层。设备报告 `pending` 表示未接收该命令，等待后可再送。设备报告 `unsupported` 时记录该能力缺失。设备报告 `disabled` 时测试入口已被本地暂停。

## 对话与压测

一次通过需要在同一个 `turn` 和非空 `session_id` 内观察到 `reply_text`、`downlink`、`audio_output_frames > 0`、`tts_stop` 和 `playback_idle`。随后用 `close` 清理，重新读取状态，确认 `state=idle`、`channel_open=false` 和测试轮次清除。读取 `first_tts_output_ms` 时注明起点以固件的测试开始时钟为准。物理扬声器验收可用独立麦克风。

用 JSON 的 `cases` 安排 `wait`、`key`、`screen`、`chat` 和 `interrupt`。每项可重复，间隔可配置。先跑单轮确认产品操作，再扩大次数；每批单独保存原始日志、逐轮 JSON 和汇总统计。回归工具按产品状态模型执行，接入新产品前确认对应的 `status`、按键和会话字段。总线出现读超时、抓图失败或无真实音频时，在结果保留对应失败阶段。

## UI 模拟

先修改版本管理中的 Scene JSON，保留共享控件 `name` 和回调名称。运行 `tools/gsp_preview.py` 生成资源包和模拟断言。模拟器用 `tap_object`、`wait_property` 和 `screenshot` 驱动和核对状态。业务链路与性能用同一测试问题在真机分别验证。产品页面的迁移和部署按项目的构建及烧录授权执行。
