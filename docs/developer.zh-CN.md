# 开发者指南

## 先连通一块板

需要带原生 USB Serial/JTAG 的 ESP32-S3 开发板和匹配的 USB 数据线。使用 ESP-IDF 6.x 环境，示例配置会把控制台映射到原生 USB。Windows 用设备管理器确认端口，关闭正在独占该端口的串口工具。

```powershell
python -m pip install -r requirements.txt
Set-Location examples/usb_demo
idf.py set-target esp32s3
idf.py build
idf.py -p COMx flash
Set-Location ../..
python tools/zwbridge.py --port COMx status
python tools/zwbridge.py --port COMx --mac AA:BB:CC:DD:EE:FF key --key increment
python tools/zwbridge.py --port COMx --mac AA:BB:CC:DD:EE:FF status
```

把 `COMx` 和示例 MAC 换成已确认的测试板信息。第二次 `status` 的 `press_count` 应比第一次大 1。要让日常串口监视器和 Agent 同时工作，由一个桌面进程持有端口，再把命令回包和原始日志转发给两个客户端。如果直接使用 CLI，运行时让 CLI 独占端口。

把初次状态里的 `elf_sha` 复制到 `--elf-sha`，可批量执行 `python tools/regression.py examples/usb_demo/scenario.json --port COMx --mac AA:BB:CC:DD:EE:FF --elf-sha ELF_SHA --out out/usb-demo`。报告里的相邻状态应显示每轮计数递增。

## 在现有 ESP-IDF 工程接入

1. 把 `components/zw_device_bridge` 放入工程对应的 `components` 或 `EXTRA_COMPONENT_DIRS`。调用组件在 `idf_component_register()` 中声明 `PRIV_REQUIRES zw_device_bridge`。
2. 在调试构建中启用 `CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y`、`CONFIG_ZW_DEVICE_BRIDGE=y` 和 `CONFIG_ZW_BRIDGE_DEVICE_ADAPTER=y`。让现有 REPL、配置命令和调试命令共用一个 USB 输入分派。
3. 包含 `zw_bridge_device.h`，填充 `zw_bridge::Device` 并调用 `zw_bridge::StartDevice()`。让 `schedule` 把任务依次投到产品任务，例如 Gen5 的 `Application::Schedule()`。产品状态和 UI 操作应在其所属任务执行。
4. 通过 `status` 回调填写产品状态和页面。身份、ELF 指纹、内存、PSRAM 和设备时钟由公共适配器提供。可用 `audio_status` 回调补充独立播放状态。按键回调沿用设备原来的事件。
5. `screen` 回调返回 JPEG 数据、页面和尺寸。LVGL 可以复用已有的截图函数，GSP 可以从 LCD 提交边界按需抓帧。公共适配器管理截图标识和分块传输，电脑工具读完会调用 `screen_release`。
6. `chat`、`chat_active` 和 `finish_chat` 接到产品已有的建连、播放和清理入口。把会话、文本、音频下行、TTS 结束、播放排空写到状态。产品在实际音频输出处记录首个非静音 TTS PCM 的时间，并处理业务超时。

协议允许最多 256 个 UTF-8 字节。用产品对话入口实际接受的短句作为固定问句。MZ42 的吉米兔 `detect` 入口对问句长度有限制，回归使用“请用一句话介绍你自己。”。

用 `CONFIG_ZW_BRIDGE_KEY`、`CONFIG_ZW_BRIDGE_SCREEN` 和 `CONFIG_ZW_BRIDGE_CHAT` 选择命令。电脑端用 `capabilities` 读取已启用且有回调的命令。可选的 `CONFIG_ZW_BRIDGE_REBOOT` 默认关闭，启用后请求同时需要 `"confirm": true`。已有 C 接入也可以继续通过 `zw_bridge_start(handler, context)` 使用底层 USB 传输。完整字段见 [Agent 接入说明](../AGENTS.md)。

正式构建保持 `CONFIG_ZW_DEVICE_BRIDGE=n`，此时不会启动读任务。已启用固件可调用 `zw_bridge_set_enabled(false)` 暂停接收，恢复用 `true`。运行时暂停会保留已分配的任务和缓冲区。日志和截图可以通过同一个串口读取，截图应按需触发。

## UI 设计与电脑端模拟

| 阶段 | 怎么控制 | 保存什么 |
| --- | --- | --- |
| 设计 | 在 GSP Scene JSON 调整尺寸、位置、主题和控件。给有交互的控件保持稳定的 `name`，给产品要更新的控件声明 `bind` | 场景 JSON、原始资产、编译出的绑定 API |
| 电脑预览 | 用 GSPC 校验并导出 `.gspb`。官方 Simulator 默认可在浏览器手动点击，也支持无界面调用 | 改动前后截图、控件属性断言、编译诊断 |
| 接真实状态 | 在项目 C/C++ 的回调里更新 `gsp_<scene>_<name>_*`。LVGL 继续用生成页面或桌面 Simulator，按键和页面状态仍用同一份产品逻辑 | 等待、点击、回读状态的脚本 |
| 真机 | Agent 发相同场景操作，等设备报告目标状态，再抓取 LCD 提交画面。GSP 官方开发示例支持热推资源包，具体产品需要接入并验证相同生命周期 | 实机截图、渲染帧率、内存、首音和原始日志 |

GSP 示例使用 GSPC 0.13.0 和 Simulator 1.12.2。脚本会用官方工具管理器取得对应版本；离线可通过 `--gspc` 和 `--sim` 指向已有的可执行文件。以下为 Linux 或 Windows 的 WSL 环境命令。字体参数也可换成桌面系统字体。

```bash
python3 -m pip install esp-gsp-tools==0.1.2
python3 tools/gsp_preview.py --font /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf --out out/gsp-preview
python3 -m gsp.execute --version 1.12.2 sim --bundle out/gsp-preview/controls.gspb
```

无界面脚本先读取 `display_switch.checked=false`，按控件名点击，再等待 `checked=true`。输出包括 `verify.json`、`before.png`、`after.png` 和 `result.json`。试着修改 `examples/gsp/controls.json` 的标题文本或颜色，换一个输出目录重跑，即可比较两版画面。实际产品的 AI 聊天页可用固定的「等待回复 → 播报 → 空闲」状态样本演示字幕、状态和动画切换。电脑端模拟验证这些 UI 状态的渲染和交互，LCD 性能与吉米兔首音使用真机的设备时钟。

GSP 官方资源和实机开发入口见 [ESP-GSP 文档](https://docs.espressif.com/projects/esp-gsp/master/index.html) 和 [Espressif 参考工程](https://github.com/espressif/esp-gsp/tree/master/examples)。

## 选型和开销

同一板型、同一固件业务、同一素材和同一固定输入可以用来比较两种渲染。把截图放在独立测试轮次，用内部堆和 PSRAM 的空闲中位数、业务采样最低点、LCD 刷新和首音分布作决策。只迁移一页时，保留的另一套 UI 运行时也会占用内存，记录该配置。要评估全项目迁移后的节省量，另测只链接一种 UI 引擎的固件。
