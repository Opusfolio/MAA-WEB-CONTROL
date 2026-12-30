# MAA Web Control v0.4.5

本版精简了 Linux Web 设置，修复「退出游戏」和「停止 redroid 容器」两个后置动作。Web 会等所选动作返回结果，再报告整轮任务的状态。

## 完成后如何选择

- **退出游戏**适合远程 ADB、云手机或共享容器。MaaCore 按当前区服执行 `CloseDown`，Web 核对对应任务的成功回执。缺少回执时需要人工复核。
- **停止 redroid 容器**适合独占容器。Web 在服务端 Docker 环境中查找名为 `redroid` 的容器，按完整 ID 停止，再核对同一容器是否已退出。已退出时不会重复停止。目标不存在或停止失败时，本轮显示「部分完成」。
- 两项只能选一项，且仅在队列成功后执行。模拟运行、手动停止、失败、部分完成和仅换号的队列均会跳过这两项。自定义命令仍按原有规则执行。

## 升级前请留意

- 移除桌面端专属和未接入的设置，包括窗口控制、阻止休眠、桌面启动脚本及 DirectML 选项。核心路径、ADB 和容器启动提示改用 Linux 示例。
- 旧配置中的关闭模拟器、退出 MAA、关机、休眠和睡眠会读作「无动作」。需要停容器时，请先核对容器归属，再手动选择。旧 DirectML 配置回到核心默认后端。
- **停止容器会中断所有共享会话**。使用远程 ADB 时，容器名称与当前设备地址之间没有自动绑定关系。

## 下载与升级

从[发行页](https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/v0.4.5)下载 `MAA-WEB-CONTROL-0.4.5.zip`，对照 `SHA256SUMS.txt` 校验。升级前请备份并避开任务时段。托管实例参考[维护手册](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.5/docs/web-update.md)，普通实例请停服后升级。

通用ADB 无需附加脚本。使用快速ADB 的 Linux 主机可按[截图入口说明](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.5/docs/infrast-capture.md)单独配置 `maa-adb-infrast.sh`。Web 更新不会安装该脚本，也不会替换 MaaCore 或游戏资源。

[查看自 v0.4.4 以来的全部变更](https://github.com/Opusfolio/MAA-WEB-CONTROL/compare/v0.4.4...v0.4.5)
