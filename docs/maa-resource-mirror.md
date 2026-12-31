# CNB 更新镜像

GitHub 提供版本信息与校验依据，CNB 提供公开镜像。更新程序不会把镜像令牌、CDK 或 GitHub 临时签名链接交给加速源。所有镜像均从 GitHub 单向同步。服务器只需要读取权限，无需登录 CNB。

| 项目 | GitHub 上游 | CNB 镜像 | 校验方式 |
| --- | --- | --- | --- |
| Web | [MAA-WEB-CONTROL](https://github.com/Opusfolio/MAA-WEB-CONTROL) | [同名仓库](https://cnb.cool/opusfolio-maa/MAA-WEB-CONTROL) | 从标签重建 ZIP，对照 GitHub 发行包大小、SHA-256 和版本 |
| 核心 | [MaaAssistantArknights](https://github.com/MaaAssistantArknights/MaaAssistantArknights) | [同名仓库](https://cnb.cool/opusfolio-maa/MaaAssistantArknights) | 获取最新正式版原始附件，核验 GitHub 提供的大小及 SHA-256 |
| 资源 | [MaaResource](https://github.com/MaaAssistantArknights/MaaResource) | [同名仓库](https://cnb.cool/opusfolio-maa/MaaResource) | 将 main 分支的 resource 目录树与 GitHub 比对，安装前比较版本时间 |

下载时按 CNB、GH-Proxy、GitHub 的顺序尝试。版本检查有[单独的备用顺序](user-guide.md)，备用镜像的版本号和资源时间仅供参考。镜像不可用、超时或校验失败时跳过该来源，不重试安装动作。无法取得可信核心或 Web 摘要时停止。无法核对资源目录树时直接使用官方资源包。强制 GitHub 和 Mirror 酱只影响核心、资源。

镜像仓库保持上游分支和标签。自动任务独立运行，禁止在镜像中直接编辑文件或添加流水线。核心只同步 GitHub 当前最新的正式发行版附件，保留原文件名与字节内容。历史版本、预发布版本和资源仓库无需上传额外附件。
