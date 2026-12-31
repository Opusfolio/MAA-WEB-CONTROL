# MaaResource 与 MaaCore 镜像同步

Web 的核心和资源下载只读公开仓库，不需要令牌。维护镜像的工作流在 GitHub Actions 中运行，无需在 Web 服务器上配置 Gitee 凭据。

## 同步范围

工作流 `.github/workflows/sync-maa-resource.yml` 只将 [官方 MaaResource 的 main](https://github.com/MaaAssistantArknights/MaaResource/tree/main) 快进到 [Gitee 的 main](https://gitee.com/opusfolio/MaaResource/tree/main)。两边一致时不推送。镜像领先、历史分叉或分支缺失时停止。工作流不强推、不删除标签、不检出或执行资源仓库的代码。

## Linux 核心安装包

独立的 `.github/workflows/sync-maa-core.yml` 在每小时第 08 和 38 分钟检查官方最新稳定版。它将 Linux x86_64 的 tar.gz 整包按 24 MiB 分卷，放入 [Gitee 独立核心仓库的发行版](https://gitee.com/opusfolio/MaaAssistantArknights/releases)。仓库名和版本标签与 [MAA 官方发行版](https://github.com/MaaAssistantArknights/MaaAssistantArknights/releases) 对齐，例如 `v6.23.5`。镜像只维护安装包和说明文件，对应源码见发行说明中的官方链接。Gitee 自动生成的源码包只包含镜像仓库的说明文件。

上传前验证官方原包的长度和 SHA-256，已存在的分卷按文件名和大小核对，缺卷时补传，遇到同名文件大小冲突或同版本的原包摘要变更则停止。上传中断后先检查远端附件，仍缺失的分卷最多再试两次。Web 根据 GitHub 官方附件独立推导标签与文件名，按序下载后重新核验总大小和完整 SHA-256。可信摘要缺失时停止，镜像异常时改用下一来源。下载和更新不需要登录 Gitee。

脚本不会自动删除历史发行版。请关注 [Gitee 附件容量限制](https://help.gitee.com/repository/release/create)，配额不足时先核对历史版本及其他附件，再由管理员决定如何释放空间。失败后可手动重跑。此任务不上传预发布版、AppImage 或其他平台的包。

## 启用

1. 确认两个 Gitee 仓库均可公开读取。资源仓库从官方导入，`opusfolio` 可以推送到 `main`。独立核心仓库的 `master` 分支需已初始化，并允许创建发行版和上传附件。避免同时启用覆盖式同步。
2. 创建仅限 `opusfolio/MaaResource` 和 `opusfolio/MaaAssistantArknights` 的仓库级私人令牌，勾选 `projects` 并设置到期时间。将令牌保存为 Web 仓库的 [Actions 仓库机密](https://github.com/Opusfolio/MAA-WEB-CONTROL/settings/secrets/actions) `GITEE_TOKEN`。过期前更新同名机密。
3. 工作流进入默认分支 `master` 后，在 [Actions 仓库变量](https://github.com/Opusfolio/MAA-WEB-CONTROL/settings/variables/actions) 中设置 `SYNC_MAA_RESOURCE` 为 `true`。仅有机密或仅在开发分支提交工作流都不会启用同步。
4. 在 Actions 中选择 **Sync MaaResource to Gitee**，从 `master` 手动运行并查看结果。计划在每小时第 17 和 47 分钟检查，实际执行时间可能延后。两边相同时只验证读取权限，第一次真正快进时才验证写入权限。
5. 核心同步共用同一仓库机密。在 Actions 仓库变量中设置 `SYNC_MAA_CORE` 为 `true`，选择 **Sync MaaCore Linux to Gitee** 手动运行一次，核对发行标签与分卷大小。

将相应变量改为 `false` 可独立停用后续同步。推送失败时检查令牌期限、仓库权限、保护分支和两边提交历史。保留分叉现场，先核实镜像的独有提交。同步延迟时 Web 会跳过与官方目录树不一致的镜像。
