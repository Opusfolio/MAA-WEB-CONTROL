# MAA Web Control

在浏览器中配置和运行 [MaaAssistantArknights](https://github.com/MaaAssistantArknights/MaaAssistantArknights)（MAA）任务。你可以在电脑上编排每日队列，在手机上查看执行状态，也可以让 Linux 主机按计划启动 redroid、等待 ADB 就绪并运行指定配置。

[快速开始](#快速开始) · [0.4.10 发行说明](docs/release-0410.md) · [使用指南](docs/user-guide.md) · [部署手册](docs/deployment-redroid-ubuntu.md) · [Web 自更新](docs/web-update.md) · [开发与测试](#开发与测试)

本仓库是 [KlN-4096/MAA-WEB-CONTROL](https://github.com/KlN-4096/MAA-WEB-CONTROL) 的独立维护分支，非 MAA 官方项目。可从 [GitHub Releases](https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/latest) 下载稳定版。Web 与 MaaCore 分别编号。开发分支对照 **MaaCore v6.24.0**，详见[功能对照和验证范围](docs/maa-original-feature-gap.md)。资源关自动选关、一图流辅助编队和独立红票商店需要 v6.24.0 或以上，运行前还需核对对应资源。

> [!WARNING]
> 启动脚本默认监听 `0.0.0.0:8000`。未设置 `MAA_WEB_ACCESS_TOKEN` 时，API 和 WebSocket 不要求登录。**不要直接暴露到公网。** 下方示例只监听本机。

## 主要功能

| 模块 | 可以做什么 |
| --- | --- |
| 日常任务 | 编排唤醒、理智作战、自动公招、基建换班、信用购物和奖励领取，运行前预览任务顺序与资源消耗 |
| 配置管理 | 使用中文配置 ID，导入和导出任务模板，跨配置复制任务，处理多端编辑冲突 |
| 定时调度 | 设置单次或每周计划，跟随配置或固定快照；[预览未来七天](docs/user-guide.md#预览未来七天)的冲突、队列和消耗。出现[掉线弹窗或确认退回标题页](docs/user-guide.md#定时任务遇到登录认证失效)时暂停后续任务，符合条件时原轮次重登一次，只重试受阻项 |
| 手动队列 | 仅调整本轮的任务范围、次数和药石用量，可[按可用理智收紧次数](docs/user-guide.md#理智作战与剩余理智)，不改定时配置 |
| 执行与战报 | 从执行日志打开[本轮摘要](docs/user-guide.md#本轮摘要)，查看重登与重试进度、基建房间、作战结算和下次定时候选；历史可按登录恢复结果筛选，并查看七日趋势 |
| 每日核对 | [每日总览](docs/user-guide.md#每日总览)对照定时派发和运行结果，区分错过、未见触发与时间待核；可选[日报、异常与进展提醒](docs/user-guide.md#订阅日报与异常提醒)，默认关闭 |
| 基建排班 | [对照房间耗时](docs/user-guide.md#基建耗时与换班信号)，[编辑排班副本](docs/user-guide.md#可视化编辑排班)，核对覆盖时段和跨房人员冲突，确认后才应用 |
| 资源规划 | [试算自然恢复和分时整轮预算](docs/user-guide.md#理智规划与分时预算)，按用途分配同一份[材料库存](docs/user-guide.md#材料规划与库存缺口)，参考合格结算样本估算关卡理智与耗时；不会自动开战 |
| 更新与维护 | 分别查看 Web、核心和资源的检查结果，预览并导出脱敏更新历史；[托管安装](docs/web-update.md)前核对权限、任务冲突和 10 分钟派发窗口 |
| 小工具 | 查看公招组合、仓库差异和培养记录，遇到执行结果不明时暂停并人工复核 |
| 界面与部署 | 在桌面分栏和手机单列布局间自适应，支持深色、浅色、跟随系统主题及反向代理子路径 |

## 界面预览

桌面端可同时查看任务列表、参数和运行日志，各栏独立滚动。手机端将主要内容改为上下排列，常用控件增大触控区域。

<table>
  <tr>
    <th width="78%">桌面端 · 浅色主题</th>
    <th width="22%">手机端 · 深色主题</th>
  </tr>
  <tr>
    <td valign="top"><a href="docs/images/desktop.png"><img src="docs/images/desktop.png" alt="桌面端一键长草页面：左侧任务列表，中间为理智作战参数，右侧显示状态和日志" width="100%"></a></td>
    <td valign="top"><a href="docs/images/mobile.png"><img src="docs/images/mobile.png" alt="手机端一键长草页面：单列任务列表、校验队列和手动队列入口" width="100%"></a></td>
  </tr>
</table>

截图来自本仓库主分支，使用离线示例数据，未连接真实设备。点击图片可查看原图。

## 运行环境

| 用途 | 要求 |
| --- | --- |
| 启动控制台 | Python 3.11 或更高版本、`venv`、`pip` 和现代浏览器；使用发行附件不需要 Git |
| 运行真实任务 | 与宿主系统匹配的 MaaCore、资源目录、Python 封装和可连接目标设备的 ADB |
| Linux + redroid | 额外准备 Docker 和 redroid 容器；仅在需要自动启停时授予服务相应的容器操作权限 |
| 前端回归测试 | Node.js 和支持 CDP 管道的 Chrome 或 Chromium，普通使用无需安装 |

本项目不附带 MaaCore。以 Linux 为例，核心目录应包含 `libMaaCore.so`、`resource/` 和 `Python/`。

## 快速开始

### 1. 获取源码

**安装稳定版**请从[发行页](https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/v0.4.10)下载 `MAA-WEB-CONTROL-0.4.10.zip`，按[发行说明](docs/release-0410.md)核对摘要，解压到新目录，进入包含启动脚本的目录。程序不包含 MaaCore、游戏资源或用户配置。从 0.3 或 Beta 1 首次迁移需停服和完整备份，不能直接覆盖旧目录。

**从 Git 获取同一版源码**：指定发行标签并保留完整历史。Git 工作树不能在线替换程序。

```bash
git clone --branch v0.4.10 https://github.com/Opusfolio/MAA-WEB-CONTROL.git
cd MAA-WEB-CONTROL
```

### 2. 启动本地服务

首次启动会创建虚拟环境并安装依赖，需要能访问软件包源。根据系统选择一组命令。

**Linux / macOS**

```bash
MAA_WEB_HOST=127.0.0.1 MAA_WEB_PORT=8000 ./run.sh
```

**Windows（PowerShell）**

```powershell
$env:MAA_WEB_HOST = '127.0.0.1'
$env:MAA_WEB_PORT = '8000'
.\run.bat
```

打开 **[http://127.0.0.1:8000](http://127.0.0.1:8000)**。在前台运行时，按 `Ctrl+C` 停止服务。服务器部署请参考 [Ubuntu + redroid 部署手册](docs/deployment-redroid-ubuntu.md)。

### 3. 配置并校验第一条队列

1. 在「设置 → MAA 核心」选择 `Official` 适配器，填写核心目录，点击「应用并切换」。
2. 在「连接设置」填写 ADB 路径和设备地址。可先在服务所在主机执行 `adb devices -l`，确认设备已授权且在线。
3. 在「一键长草」选择任务，检查区服、账号、关卡、药石用量和完成后动作。首次使用保持定时关闭。
4. 点击「校验队列」查看任务顺序、跳过原因与消耗上限。**校验不会启动设备**，但表单编辑仍可能自动保存。
5. 确认无误后再手动启动。首次运行请在场核对游戏画面及回执，确认执行符合预期后再开启定时。

> [!NOTE]
> 未配置 `Official` 适配器时，任务使用模拟模式（dry-run）。这不是离线沙箱：更新检查、连接探测、通知、远控和自定义命令仍可能独立运行。

## 配置与安全

通过启动服务的进程环境设置以下变量。修改后重启服务生效。

| 环境变量 | 默认值或行为 | 用途 |
| --- | --- | --- |
| `MAA_WEB_HOST` | `0.0.0.0` | 监听地址，仅本机使用时建议改为 `127.0.0.1` |
| `MAA_WEB_PORT` | `8000` | 控制台端口 |
| `MAA_WEB_VENV` | `.venv` | 启动脚本使用的虚拟环境目录 |
| `MAA_WEB_ACCESS_TOKEN` | 未设置，不要求登录 | 通过密钥管理或受限环境文件注入随机长令牌，勿写入 URL、日志或仓库 |
| `MAA_WEB_ADB_PATH` | 未指定 | 使用非系统路径的 ADB 时指定可执行文件路径 |
| `MAA_UPDATE_PROXY` | 未设置 | 核心与资源更新设置未填写代理时使用，不写回配置 |
| `MAA_WEB_UPDATE_PROXY` | 未设置，Web 更新直连 | 仅供管理员指定 Web 查版与下载的本机 HTTP CONNECT 代理，格式限 `http://127.0.0.1:<端口>` |

- **网络访问**：令牌授予整个控制台的操作权限，不提供多用户隔离。远程访问建议使用 SSH 隧道或受控的 HTTPS 反向代理，正确转发 Host、协议及 WebSocket。使用子路径时以 `/maa/` 这类带尾斜杠的地址访问。
- **管理员门户**：独立托管可选[专用 mTLS 门户](docs/web-update.md#管理员门户模式)。通过网关的请求有完整控制台权限，包括批准安装；只应向授权管理员开放。普通反向代理不会获得此权限。
- **进程与权限**：同一套数据和核心只运行一个服务进程、一个 worker。服务和 Web 维护工具对同一数据目录使用排他锁，不能替代停服或旧版本检查。Docker 权限很高，请勿为方便而开启任意 Shell 命令。
- **升级与迁移**：迁移配置用[离线数据备份](docs/user-guide.md#备份恢复与核心回滚)；更换 Web 发行版前先停服，另建[程序和数据检查点](docs/user-guide.md#web-更新前检查点与回退)，再做[候选预检与回退演练](docs/user-guide.md#web-候选预检与回退演练)。备份和检查点都可能含明文凭据，都不替你备份核心、作业和本地资源补丁。

### 执行保护与人工复核

页面断线不代表任务已停止。遇到操作超时、回执不完整或启动结果不明时，先核查设备、账号和游戏进度，不要直接重试。详见[解除保护的条件和步骤](docs/user-guide.md#执行保护与人工复核)。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [使用指南](docs/user-guide.md) | 配置、定时、各类任务、接口验证与后台运行 |
| [备份、恢复与核心回滚](docs/user-guide.md#备份恢复与核心回滚) | 离线备份命令、备份范围和回滚限制 |
| [本地自动测试与打包](docs/web-build.md) | 固定 Git 提交、检查待打包副本、生成 ZIP 和独立校验，不触发发布 |
| [Ubuntu + redroid 部署](docs/deployment-redroid-ubuntu.md) | 宿主机、容器、网络与服务权限 |
| [Linux / redroid 长期验收单](docs/linux-redroid-acceptance.md) | 隔离复跑、故障演练、真实环境授权范围与停止条件 |
| [本地资源覆盖](docs/resource-overrides.md) | 在核心更新后保留局部任务参数和 OCR 纠错规则 |
| [功能差异](docs/maa-original-feature-gap.md) · [调用链对照](docs/maa-wpfgui-to-maacore-callchain.md) | 与原版客户端的差异和 MaaCore 参数映射 |
| [开发记录](docs/development-track.md) · [离线测试报告](docs/overnight-report.md) | 开发进度、历史验证结果及待验收项 |

## 开发与测试

在项目根目录使用已激活的 Python 虚拟环境，安装测试依赖并运行检查：

```bash
python -m pip install -e ".[test]"
python -m compileall -q app tests
python -m unittest discover -s tests -v
```

前端测试需要 Node.js。运行浏览器布局和交互测试时，将 `MAA_TEST_CHROME` 指向本机 Chrome 或 Chromium 的可执行文件，例如：

```bash
MAA_TEST_CHROME=/path/to/chrome node tests/browser_smoke.cjs
```

浏览器测试使用临时配置和模拟接口，无需启动控制台。暂缺框架依赖时，可用 `python -B tests/offline.py` 运行选定的离线检查；它不能替代全量测试、真实 API 或设备验收。

需要可复核的源码包时，在无真实资源的隔离环境按[本地打包步骤](docs/web-build.md)执行。`python -B -m app.web_build build` 同时要求完整测试、离线白名单、语法和浏览器回归通过。只测试固定提交导出的内容，不从工作目录复制数据，不自动创建标签或上传附件。

### Web 版本号

在设置页查看 **Web 版本**，或在项目根目录运行 `python -m app.version`。版本由 Git 标签和提交自动生成，启动时读取一次。API、诊断和备份使用同一版本号。提交后重启服务即可看到新编号，不用手改版本文件。

「设置 → 更新设置 → [Web 控制台](docs/user-guide.md#检查-web-版本)」可手动检查、查看说明，或单独启用启动及定时检查。Web 的自动选项默认关闭，不继承 MaaCore 的开关。用[独立托管模式](docs/web-update.md)启动的发行实例可一键校验、备份、安装并重启；新进程未通过检查时回退程序，不回写旧数据。正式实例只装稳定版，测试实例可选 Beta / RC。普通启动、Git 工作树和只读预览不会在线替换程序。

| 源码状态 | Web 版本示例 |
| --- | --- |
| 位于测试标签 `v0.4.0-beta.1` | `0.4.0-beta.1`（Python 包规范化为 `0.4.0b1`） |
| 该标签后的第 3 个提交 | `0.4.0-beta.2.dev3+gabc123456789` |
| 正式标签 `v0.4.0` 后的第 1 个提交 | `0.4.1-dev1+gabc123456789` |

已跟踪文件有未提交改动时，开发号末尾带 `.dirty`。缺少标签历史时以提交哈希标识；既无 Git 也无归档或包元数据时显示 `0.0.0-dev0+unknown`。发行附件使用 `git archive` 导出，解压后无需 Git 也能识别版本。新提交只生成开发号，不自动发布或部署。发布时使用 `vX.Y.Z-beta.N`、`vX.Y.Z-rc.N` 或 `vX.Y.Z` 标签。

## 反馈与贡献

欢迎通过 [Pull Request](https://github.com/Opusfolio/MAA-WEB-CONTROL/pulls) 提交改进。修复问题时请注明系统、浏览器、MaaCore 版本、复现步骤和验证结果。提交前请移除账号、设备地址、令牌和截图中的敏感信息。

反馈时可从「设置 → 问题反馈」[预览诊断摘要](docs/user-guide.md#诊断与隐私)，确认内容后再下载。请勿直接提交详细日志或数据备份。

## 致谢与许可证

感谢 [上游项目及贡献者](https://github.com/KlN-4096/MAA-WEB-CONTROL) 和 [MaaAssistantArknights 团队](https://github.com/MaaAssistantArknights/MaaAssistantArknights)。本项目使用 [GNU Affero General Public License v3.0 only](LICENSE)（`AGPL-3.0-only`）。
