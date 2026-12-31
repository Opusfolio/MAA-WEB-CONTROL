# MAA Web Control v0.4.9

## 版本检查新增备用来源

- **Web** 遇到 GitHub API 拒绝请求或限流时，先通过 GH-Proxy 查询公开发行列表。若仍无法读取完整列表，再查询 CNB 镜像的 Git 标签。稳定版和预发布版按所选渠道分别比较。
- **MaaCore** 在 MAA 主接口不可用时，自动切换到同一渠道的 MAA 备用接口。下载前仍核对 GitHub 公布的附件信息和 SHA-256。
- **游戏资源** 优先读取 GitHub Raw 的版本文件，失败后依次尝试 CNB 镜像和 GitHub Contents API。勾选「强制使用 GitHub」时跳过 CNB。Mirror酱凭据不会发给其他来源。

「设置 → 更新设置」会标明实际查版来源。镜像可能滞后，Web 备用结果只供查看，不能用于安装。GitHub 恢复后请重新检查。资源版本仅来自 CNB 时，本轮不会触发自动安装。

## 下载与升级

在[发行页](https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/v0.4.9)下载 `MAA-WEB-CONTROL-0.4.9.zip`，按 `SHA256SUMS.txt` 核对摘要。请提前备份并避开任务时段。托管实例请参考[维护手册](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.9/docs/web-update.md)。

Linux 快速 ADB 用户可按[截图入口说明](https://github.com/Opusfolio/MAA-WEB-CONTROL/blob/v0.4.9/docs/infrast-capture.md)单独配置 `maa-adb-infrast.sh`。本次 Web 升级不会替换该脚本、MaaCore 或游戏资源。

[查看自 v0.4.8 以来的全部变更](https://github.com/Opusfolio/MAA-WEB-CONTROL/compare/v0.4.8...v0.4.9)
