# MAA Web Control v0.4.8

## 更新入口和下载加速

- 打开「设置 → 更新设置」即可看到「Web 更新」「核心更新」「资源更新」三个按钮。没有可安装版本或正在执行其他操作时，相应按钮会禁用。
- 自动下载按 CNB、GH-Proxy、GitHub 的顺序尝试。进度条显示当前来源和尝试次数。切换来源时重新下载，校验通过后才进入安装。已移除 Gitee 下载源。
- Web 更新从 CNB 的发行标签重建安装包，按 GitHub 提供的版本、大小和 SHA-256 校验。核心镜像仅保留最新正式版的原始发行附件，其他版本可使用 GH-Proxy 或 GitHub。资源镜像按 GitHub 上的 `resource` 目录树校验。
- 「强制使用 GitHub」和 Mirror 酱仍仅影响核心与资源。Web 自动选源，无需登录 CNB 或在服务器上保存镜像令牌。详见[镜像说明](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.8/docs/maa-resource-mirror.md)。

## 下载与升级

在[发行页](https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/v0.4.8)下载 `MAA-WEB-CONTROL-0.4.8.zip`，按 `SHA256SUMS.txt` 校验。请提前备份并避开任务时段。旧版本首次升级仍沿用原有下载路径。托管实例请参考[维护手册](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.8/docs/web-update.md)。

Linux 快速 ADB 用户可按[截图入口说明](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.8/docs/infrast-capture.md)单独配置 `maa-adb-infrast.sh`。Web 升级不会替换该脚本、MaaCore 或游戏资源。

[查看自 v0.4.7 以来的全部变更](https://github.com/Opusfolio/MAA-WEB-CONTROL/compare/v0.4.7...v0.4.8)
