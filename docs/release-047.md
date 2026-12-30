# MAA Web Control v0.4.7

本版将 Web、MaaCore 和游戏资源放到同一个更新面板，增加实时进度，托管实例自动选择 Web 下载源。

## 查看更新进度

- 在「设置 → 更新设置」查看三个版本、构建日期和资源日期。构建日期采用 Web 发行提交的北京时间，资源日期采用主机报告的时间。窄屏优先展示版本和操作。
- Web、核心和游戏资源分别显示进度条。能确定文件大小时，显示下载百分比、已收字节、总大小、下载速度和耗时。上游没有提供总大小时，显示已下载量、速度和耗时。
- 拉取 Git 标签、解压、校验、同步任务和重启等步骤使用动态进度条。下载到 100% 只表示文件已接收，安装结果请查看状态和更新日志。刷新页面可以继续查看后台任务，无需再次提交。

## Web 自动选源

- GitHub Releases 提供版本、发行说明、安装包大小和 SHA-256。托管实例优先通过 Git 从 [Gitee 镜像](https://gitee.com/opusfolio/MAA-WEB-CONTROL) 获取发行标签并在本机重建安装包。未安装 Git、镜像连接失败或标签尚未同步时，改从 GitHub 下载。大小、摘要或版本不符时停止安装。
- 旧版的 Web 下载源设置不再生效。Web 渠道和自动更新设置仍单独保存，自动安装仍需主机预授权。核心及游戏资源继续按各自的更新配置下载。

## 下载与升级

从[发行页](https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/v0.4.7)下载 `MAA-WEB-CONTROL-0.4.7.zip`，按 `SHA256SUMS.txt` 校验。升级前请备份并避开任务时段。托管实例参考[维护手册](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.7/docs/web-update.md)。旧版本首次升级到本版仍使用原有下载方式。

使用快速ADB 的 Linux 主机可按[截图入口说明](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.7/docs/infrast-capture.md)单独配置 `maa-adb-infrast.sh`。Web 更新不会替换该脚本、MaaCore 或游戏资源。

[查看自 v0.4.6 以来的全部变更](https://github.com/Opusfolio/MAA-WEB-CONTROL/compare/v0.4.6...v0.4.7)
