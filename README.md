# Zw Device Bridge

给 ESP32 真机和 Agent 共用的 USB 调试组件。固件通过 USB Serial/JTAG 提供结构化请求和回包，电脑端通过同一条连接读取运行日志、发命令和保存验证证据。

| 内容 | 入口 |
| --- | --- |
| 开发者接入、UI 设计、模拟与真机验证 | [开发者指南](docs/developer.zh-CN.md) |
| Agent 操作顺序、协议、通过条件与失败处理 | [Agent 接入说明](AGENTS.md) |
| 固件组件和最小 USB 示例 | [ESP-IDF 组件](components/zw_device_bridge) · [USB 示例](examples/usb_demo) |
| 命令行和可配置真机回归 | [串口工具](tools/zwbridge.py) · [回归工具](tools/regression.py) |
| 开关控件的设计与自动化模拟 | [ESP-GSP 场景](examples/gsp/controls.json) · [模拟脚本](tools/gsp_preview.py) |

组件负责 USB 收发、命令分派和回包。产品适配层提供状态、页面操作、屏幕抓取和真实对话回调。示例固件提供 `ping`、`status` 和一个可验证的计数按键。配备原生 USB Serial/JTAG 的开发板可以先运行此示例，再接入产品功能。

测试入口默认关闭，示例工程显式启用。动态开启或暂停由固件调用 `zw_bridge_set_enabled()`。无线日志、Opus 注入、真实声学采集和电源夹具属于后续扩展。

已验证 ESP-IDF 6.1 构建 USB 示例，完成 ESP32-S3 产品固件的实时串口问答和截图回归，并在 GSP Simulator 1.12.2 上通过按控件名点击及画面对照。
