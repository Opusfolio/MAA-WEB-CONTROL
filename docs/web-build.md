# 本地自动测试与打包

从**完整、可信、干净的 Git 工作区**生成带版本的 Web 源码 ZIP。工具只做本地构建；不装依赖、不启动服务、不联网查询版本、不创建标签、不推送、不发布。不要在正在提供服务的安装目录中运行。仅需验证收到的 ZIP 时，跳到[只读校验](#只读校验)，不要从待验包中执行任何命令。

## 开始前

1. 在断网的临时开发环境准备 Python 3.11+、项目和测试依赖、Git、Node.js 22+、Chrome 或 Chromium。依赖清单见 [pyproject.toml](../pyproject.toml)。使用正常的本地文件系统，确保支持硬链接与排他锁。预留临时浏览器配置与多份测试副本所需空间。
2. 仅对已审查的源码操作。检查工作树、完整提交号、版本历史、工具路径、Git 配置、`PATH` 与 `PYTHONPATH`。**测试会执行该提交中的 Python、JavaScript 和固定的命令行用例**。不要挂载真实 `data/`、账号、密钥、核心、ADB、Docker 套接字、浏览器资料或可写生产目录。`--offline` 是你对隔离条件的确认，不是操作系统沙箱。Python 审计允许测试所需的本机回环，不能约束任意子进程或恶意代码。
3. 指定已有父目录下**尚不存在**的绝对输出路径。推荐在工作区外，或使用忽略的 `dist/` 子目录。Windows 请用短路径，避免测试的多级临时目录超出系统限制。不支持链接、UNC 或重解析点。

## 一键构建

以下分别是 PowerShell 和 Bash 示例，按实际环境修改浏览器与目录。先查看 `git status -sb` 和 `git log -1`，人工确认固定的提交就是待验代码。示例适用于**已有发行标签之后的开发提交**。

```powershell
$env:MAA_TEST_CHROME = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$commit = git rev-parse HEAD
python -B -m app.web_build build C:\isolated\check-01 --commit $commit --offline
if ($LASTEXITCODE) { throw '构建未通过' }
```

```bash
export MAA_TEST_CHROME=/absolute/path/to/chromium
commit=$(git rev-parse HEAD)
python -B -m app.web_build build /isolated/check-01 --commit "$commit" --offline
```

`--commit` 必须是本地 HEAD 的完整对象号。浅克隆、缺少可用标签历史、提交不匹配、未提交改动或未跟踪的非忽略文件都会阻止构建。开发包保留 `.dev…+g…`，**不是发行版，不能当作 Web 回退检查点的来源**。若在已经授权、已有版本标签的精确提交上制作发行附件，必须额外传 `--tag` 和该完整标签；工具将同时比对 Git 描述、标签指向和归档元数据，不能指定一个新版本号给开发提交改名。即使得到 `kind: release`，也只表示本地标签匹配，不证明已经公开发布、通过实机验收或获准上线。

### 通过条件

Linux 快速ADB 入口是单独的宿主附件。为兼容旧版 Web 更新器，标准 ZIP 不包含 `tools/maa-adb-infrast.sh` 和对应的宿主集成测试。发布该附件时，在同一提交的 Git 工作区运行 `python -B tests/test_adb_host.py`（Linux 使用 sh，Windows 使用 Git for Windows 的 sh），核对脚本与提交中的原始字节一致，和 ZIP 一起列入 `SHA256SUMS.txt`。该测试只使用模拟的 ADB。

- **来源与范围**：只从该提交用 `git archive` 导出应用、页面、说明、测试、校验工具、许可证、启动脚本、项目与版本元数据。导出前核对文件清单、权限、大小与路径。`data/`、核心、日志、环境、外来作业、Git 数据库和未跟踪文件不入包。白名单不能发现开发者误写进源文件或文档的隐私信息，仍需人工审查。
- **实际被测内容**：先将文件写入内存 ZIP，再读出并与导出内容逐项比对。测试在这些字节生成的私有目录运行，不使用本机工作区的程序或数据。分别在新进程执行全量 `unittest` 和[离线白名单](../tests/offline.py)，复核归档副本报告的版本和全部 Python、JS/CJS 文件语法。两套测试有重叠，不相加。零用例、跳过、预期失败、异常退出或阶段超时都不放行。
- **浏览器**：以临时配置、调试管道和模拟请求复跑 [8 档尺寸](../tests/browser_smoke.cjs)。每档必须有检查和点击，尺寸不能缺失或重复，布局、资源和控制台错误必须为零。不连接已打开的浏览器或 Web 实例。
- **写出**：构建结束再次检查提交、标签、工作树及被测文件内容。只有各阶段成功、成品回读一致后才出现 `verified/`。其中有单目录源码 ZIP、对应的 `.sha256` 和 `checks.json`（含完整提交、Web 版本、分类、ZIP 摘要、测试计数与 `published: false`）。ZIP 按路径排序、固定时间与权限、不压缩；保留 `run.sh` 的执行位。限制 1024 个文件、每个 4 MiB、ZIP 共 24 MiB。它不是安装器、虚拟环境或 MaaCore 包。

## 只读校验

在**另一份已信任的工具目录**中，将下例中的路径换为最终 ZIP 的本地绝对路径，`SHA256` 换为通过独立可信渠道保存的 64 位小写十六进制摘要。

```bash
python -B -m app.web_build verify /isolated/check-01/verified/FILE.zip --sha256 SHA256
```

只支持本工具的 ZIP。先核对摘要，再只读检查目录、内容、版本与标准 ZIP 布局；不解压执行、不重跑测试。校验结果不含测试计数；请将名称、完整提交、版本、摘要与可信的构建记录逐一核对。不要把来自同一下载位置的 ZIP 和校验文件当作独立的来源证明。静态校验不能判断代码可信、依赖兼容或真实设备安全。

核对可信发行附件后，可另用升级前检查点做[候选预检与回退演练](user-guide.md#web-候选预检与回退演练)。该流程只接受指定范围内的更高发行版，不接收开发包，也不会安装或运行 ZIP。

## 失败处理

只认可命令退出码为 0 且给出最终报告的输出。中断可能留下空目录或 `.pending-`，不能使用；请保留原件，核实临时子进程均已退出后再自行处置。工具不覆盖旧输出。错误只指出失败阶段，不透传子进程原日志。按[隔离复跑说明](linux-redroid-acceptance.md#1-可独立复跑的隔离检查)排查，修复后用新目录完整重跑，不能只补一份校验和或忽略失败。更换 Web 前另做[停服检查点](user-guide.md#web-更新前检查点与回退)。
