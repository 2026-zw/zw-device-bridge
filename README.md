# Zw Device Bridge

给 ESP32 真机和 Agent 共用的 USB 调试组件。固件通过 USB Serial/JTAG 提供结构化请求和回包，电脑端通过同一条连接读取运行日志、发命令和保存验证证据。

[版本下载](https://github.com/2026-zw/zw-device-bridge/releases) · [开发者指南](docs/developer.zh-CN.md) · [Agent 接入说明](AGENTS.md)

`zw_bridge::StartDevice()` 提供设备身份、内存、能力查询和命令分派。ESP-IDF 工程注册自身的状态、按键、截图和对话回调，就能复用截图分块、对话轮次管理和电脑端回归工具。回归开始前会用 `capabilities` 检查设备具备所需命令。

## 接入后能看到什么

**先用 USB 示例验证一来一回。** 把示例烧进开发板后，电脑读一次 `status`，发送 `increment` 按键，再读一次状态。若初始 `press_count` 是 0，第二次应为 1。这个变化能确认固件实际执行了按键处理。

| 想让 Agent 做什么 | 接入后可以核对的结果 | 项目需要提供什么 |
| --- | --- | --- |
| 确认连的是哪台设备 | MAC、固件版本、ELF 指纹、内部堆和 PSRAM 余量 | USB 示例已提供这些字段 |
| 检查按键和页面 | 发出按键后，等待目标页面出现，保存一张 JPEG 核对文字、图标和布局 | 页面状态、按键回调、截图与分块读取 |
| 验证一次文字问答 | 按同一轮次跟踪会话、回复、音频下行、首音、TTS 结束和播放排空，最后确认设备回到空闲 | 产品的真实对话入口、会话状态和音频输出计时 |
| 连续回归并定位失败 | 每批保存用例、原始串口日志和逐轮结果。报告汇总通过率和成功对话的首音分布 | JSON 用例中使用的各项设备命令 |

例如，给语音设备发出“请用一句话介绍你自己”。如果设备已收到回复文字，却一直没有收到下行音频，报告会把失败阶段记为 `downlink`。首音计时取自设备的软件音频输出，扬声器实际出声需要麦克风验证。

## 在电脑上预览 UI

下面两张图来自随仓库提供的 ESP-GSP 模拟示例。脚本按控件名 `display_switch` 点击开关，确认 `checked` 从 `false` 变成 `true`，并保存前后画面。修改场景里的位置、文字或颜色后，可以在电脑上重跑同一条断言。

| 点击前 | 点击后 |
| --- | --- |
| ![模拟器中的显示开关处于关闭状态](docs/images/before.png) | ![模拟器中的显示开关已开启](docs/images/after.png) |

## 项目入口

| 内容 | 入口 |
| --- | --- |
| 开发者接入、UI 设计、模拟与真机验证 | [开发者指南](docs/developer.zh-CN.md) |
| Agent 操作顺序、协议、通过条件与失败处理 | [Agent 接入说明](AGENTS.md) |
| 固件组件和最小 USB 示例 | [ESP-IDF 组件](components/zw_device_bridge) · [USB 示例](examples/usb_demo) |
| 命令行和可配置真机回归 | [串口工具](tools/zwbridge.py) · [回归工具](tools/regression.py) |
| 开关控件的设计与自动化模拟 | [ESP-GSP 场景](examples/gsp/controls.json) · [模拟脚本](tools/gsp_preview.py) |

下载 Release 中的组件 ZIP，解压到工程根目录，确认存在 `components/zw_device_bridge/CMakeLists.txt`。如需同时使用电脑端工具、示例和文档，请下载该版本的完整源码包。

测试入口默认关闭，示例工程显式启用。动态开启或暂停由固件调用 `zw_bridge_set_enabled()`。无线日志、Opus 注入、真实声学采集和电源夹具属于后续扩展。

已验证 ESP-IDF 6.1 构建 USB 示例，完成 ESP32-S3 产品固件的实时串口问答和截图回归，并在 GSP Simulator 1.12.2 上通过按控件名点击及画面对照。
