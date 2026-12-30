# MAA Web Control v0.4.6

本版统一了 Web 控制台和 MaaCore 的更新界面，为 Linux 托管实例增加 Gitee 镜像下载选项。

## 更新设置

- 在「设置 → 更新设置」中，左侧选择渠道和下载源，右侧查看版本、升级预检和更新操作。窄屏自动切换为单栏。更新说明和完整 SHA-256 可以按需展开。
- Web 和 MaaCore 的设置分别保存。切换 Web 下载源后，请先点「保存 Web 设置」，再确认安装。既有实例默认继续使用 GitHub。
- 支持在设置中搜索「Gitee」「镜像」和「下载源」。未托管或没有维护权限的实例无法切换下载源。

## 使用 Gitee 镜像

1. 确保 Web 主机安装了 Git，并允许访问 `api.github.com` 和 `gitee.com` 的 HTTPS 服务。如果设置了 `MAA_WEB_UPDATE_PROXY`，代理也需要允许连接这些域名的 443 端口。
2. 在「Web 控制台 → 下载源」选择「Gitee 镜像优先」并保存。GitHub 继续提供版本、发行说明、附件大小和 SHA-256。安装时优先从 [Gitee 镜像](https://gitee.com/opusfolio/MAA-WEB-CONTROL) 获取发行标签，在本机重建标准 ZIP。
3. 缺少 Git、镜像连接失败或标签尚未同步时，自动回退 GitHub。包大小、摘要或版本校验不符时停止安装。自动安装仍需主机预授权。

## 下载与升级

从[发行页](https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/v0.4.6)下载 `MAA-WEB-CONTROL-0.4.6.zip`，按 `SHA256SUMS.txt` 校验。升级前请备份并避开任务时段。托管实例参考[维护手册](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.6/docs/web-update.md)。旧版本首次升级到本版仍使用原有下载方式。

使用快速ADB 的 Linux 主机可按[截图入口说明](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.6/docs/infrast-capture.md)单独配置 `maa-adb-infrast.sh`。Web 更新不会替换该脚本、MaaCore 或游戏资源。

[查看自 v0.4.5 以来的全部变更](https://github.com/Opusfolio/MAA-WEB-CONTROL/compare/v0.4.5...v0.4.6)
