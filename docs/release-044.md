# MAA Web Control v0.4.4

本版新增「通用ADB」和「快速ADB」两种连接配置，并修复基建任务未完成时 Web 仍显示全部完成的问题。

## 连接与基建

- 「连接设置」和「开始唤醒」同步显示所选 ADB。切换后重新连接生效。截图测试会核对当前连接，避免把上次连接的截图当成新配置的结果。
- 使用新版快速ADB 入口时，宿舍换班和更换助理会改用原生 PNG，减少压缩画面造成的识别失败。这两个步骤的截图耗时会增加。旧版快速入口仍可用，页面会提示其限制。
- 自定义排班中需要换班的宿舍缺少确认，或更换助理失败、缺少确认时，队列显示「部分完成」并列出原因。控制中枢换班和更换助理分别核验。

## 作战与记录

- 按区服预览七日关卡，逐日选择是否跟随常规候选。临期药规则显示对应的活动窗口。
- 库存目标显示已确认数量、缺口和优先级。干员培养支持批量导入、技能与专精校验，并区分开始训练和确认完成。
- 战报可按关卡查看结算、掉落和耗时，按材料追溯来源，也可查看年度趋势。自动战斗增加作业集导入和编队冲突提示。

## 下载与升级

从[发行页](https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/v0.4.4)下载 `MAA-WEB-CONTROL-0.4.4.zip`，按 `SHA256SUMS.txt` 核对 SHA-256。升级前完整备份，避开运行中和即将开始的任务。托管实例参考[维护手册](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.4/docs/web-update.md)，普通实例请停服后升级。

使用通用ADB 无需下载附加脚本。使用快速ADB 的 Linux 主机可单独下载 `maa-adb-infrast.sh`，按[截图入口说明](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.4/docs/infrast-capture.md)配置。脚本依赖已有的快速 ADB 和系统 ADB。Web 更新不会安装该脚本，也不会替换 MaaCore 或游戏资源。

[查看自 v0.4.3 以来的全部变更](https://github.com/Opusfolio/MAA-WEB-CONTROL/compare/v0.4.3...v0.4.4)
