# MaaResource 镜像同步

Web 的资源下载只读公开仓库，不需要令牌。维护镜像的工作流在 GitHub Actions 中运行，无需在 Web 服务器上配置 Gitee 凭据。

## 同步范围

工作流 `.github/workflows/sync-maa-resource.yml` 只将 [官方 MaaResource 的 main](https://github.com/MaaAssistantArknights/MaaResource/tree/main) 快进到 [Gitee 的 main](https://gitee.com/opusfolio/MaaResource/tree/main)。两边一致时不推送。镜像领先、历史分叉或分支缺失时停止。工作流不强推、不删除标签、不检出或执行资源仓库的代码。

## 启用

1. 确认 Gitee 仓库可公开读取，已从官方仓库导入，且 `opusfolio` 可以推送到 `main`。避免同时启用覆盖式同步。
2. 创建仅限 `opusfolio/MaaResource` 的仓库级私人令牌，勾选 `projects` 并设置到期时间。将令牌保存为 Web 仓库的 [Actions 仓库机密](https://github.com/Opusfolio/MAA-WEB-CONTROL/settings/secrets/actions) `GITEE_TOKEN`。过期前更新同名机密。
3. 工作流进入默认分支 `master` 后，在 [Actions 仓库变量](https://github.com/Opusfolio/MAA-WEB-CONTROL/settings/variables/actions) 中设置 `SYNC_MAA_RESOURCE` 为 `true`。仅有机密或仅在开发分支提交工作流都不会启用同步。
4. 在 Actions 中选择 **Sync MaaResource to Gitee**，从 `master` 手动运行并查看结果。计划在每小时第 17 和 47 分钟检查，实际执行时间可能延后。两边相同时只验证读取权限，第一次真正快进时才验证写入权限。

将 `SYNC_MAA_RESOURCE` 改为 `false` 可停用后续同步。推送失败时检查令牌期限、仓库权限、保护分支和两边提交历史。保留分叉现场，先核实镜像的独有提交。同步延迟时 Web 会跳过与官方目录树不一致的镜像。
