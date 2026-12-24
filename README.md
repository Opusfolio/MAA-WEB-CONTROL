# MAA Web Control

局域网内的 MAA Web 控制台，用来配置 MAA Core、编辑 profile、查看运行日志，并用内置 scheduler 定时执行每日任务。

当前主要部署目标是 Linux + redroid：Web 后端常驻后台，到点执行 `docker start redroid`，等待 ADB 就绪后运行指定 profile，任务结束后执行 `docker stop redroid`。

## 开发分支：面向 MaaCore v6.23.5

本分支未发布，包版本仍是 `0.3.0`。已对照本地源码和资源，**不等于通过真机验收**。见[持续开发和验证记录](docs/development-track.md)、[原版差距](docs/maa-original-feature-gap.md)和[上轮离线测试报告](docs/overnight-report.md)。

- 新建配置默认不开定时、碎石、临期药、游戏资源包自动更新和企鹅上报。理智作战初始为「当前/上次」，**仍可能消耗现有理智**。公招上限 4 次，基建有 11 个设施选项，信用购物排除干员，奖励只开日常，肉鸽起步 1 次。不会批量改写旧档；升级后请先复核旧档、定时和命令。
- 理智作战可设每周候选、多个材料目标和独立的活动临期药；游戏日按区服 04:00 切换。空白日跳过，选择「当前/上次」则实际作战。按本机任务资源决定代理上限，无法确认新版时上限为 6。当前/上次与信用作战冲突时，本次禁用 OF-1 并记日志。
- 自定义基建支持固定计划、成功后轮换、按服务器本地时段选择。排班文件须为核心 `resource/custom_infrast/` 下的相对 JSON 路径。信用限次以匹配的成功回执为准。队列部分成功且部分失败时显示「完成（含错误）」，沿用完成通知开关。
- 小工具增加「卫戍协议：规程（第 3 期）」、本地区服公招计算和同身份最近两次有效仓库快照差异。保留原生 JS、居中/铺满布局及窄屏单列操作。

### 游戏内强制资源包更新

在 **开始唤醒 → 常规设置 → 自动更新游戏资源包（官服、B 服）** 勾选并保存，将「开始唤醒」放在启用队列首位。默认关闭。此项不是下载 MaaCore 或更新 MAA 识别资源，也不处理应用商店、APK、登录验证或其他确认框。

启动时临时叠加识别任务，不改原始核心资源。只有两个限定区域分别识别到「检测到新的资源包」和「需要更新后才能进行游戏」才尝试点击一次确认，随后等待下载并返回原唤醒链。唤醒必须成功且核心空闲才继续原队列；手停、失败、超时不直接放行。单次唤醒等待上限 30 分钟，原任务超时和重试设置仍需复核。**不会检测 Wi‑Fi，可能消耗移动流量。** 首次请在有人值守的安全环境核验画面；本分支只验证了增量结构和模拟路径，没有实测游戏 OCR。

### 访问权限与执行限制

1. 首次运行前建议绑定 `127.0.0.1`。启动脚本默认监听 `0.0.0.0`；未设置 `MAA_WEB_ACCESS_TOKEN` 时，API 和 WebSocket **不要求登录**，界面及日志会警告。不要直接暴露公网。
2. 用宿主机密钥管理或受限的服务环境文件注入随机长令牌 `MAA_WEB_ACCESS_TOKEN`，重启服务生效。浏览器登录后用同源、HttpOnly、SameSite=Strict 会话，最长 12 小时，退出或服务重启后需重新登录。脚本用 `Authorization: Bearer <令牌>`，不要把令牌写进 URL、配置仓库或日志。反代需转发原始 Host、正确协议和 WebSocket，只信任受控代理，使用 HTTPS/WSS 或 SSH 隧道。令牌授予整个控制台权限，不是多用户权限隔离。
3. 每套数据和核心只运行**一个服务进程、一个 worker**。手动、定时、远控、作业、小工具以及维护共用运行占用；占用冲突不会另建实例抢跑。源石、自动确认六星、免费单抽、寻访、票店、复刻连续代理等需要手动批准。HTTP 428 返回原因与一次性挑战，界面同意后携带 `X-MAA-Confirmation` 重试一次；90 秒内仅对原目标和编译队列有效。定时与远控不能代替用户确认。
4. 默认自定义宿主命令只接受 `docker start|stop|restart 容器名`，不经过 Shell；等待用独立秒数字段。非 PATH 的 ADB 请用 `MAA_WEB_ADB_PATH` 指定相同路径。**不要为方便开启 `MAA_WEB_ALLOW_ARBITRARY_SHELL=1`**：此开关允许任意 Shell、宿主电源操作等高权限行为。Docker 权限本身也很高，只授权可信操作者。

## 已有功能（v0.3.0 / MaaCore v6.22.0 基线）

- 新增干员培养（精英化、技能等级、专精计划）、后端库存保持、作战日报与培养记录。新建培养/库存任务默认关闭。
- 对齐黑流树海、多开局干员、重启锚点、公招保留标签/许可、基建组合与新设施、活动签到和代理倍率；信用收支每日限次按成功回调及区服 04:00 日切记账。
- 小工具加入材料合成、自动升潜、诅咒藏品、24×24 像素画转换预览；活动工具从资源读取。所有游戏入口共用运行占用。
- 接入八种专用通知渠道及原 Webhook、可选出站远控、推理静态选项、网页主题/背景/日期与干员名显示语言。远控/新通知默认关闭；全站文案仍为简体中文。
- 推理参数须重启服务，GPU 是否实际启用仍需部署机验证；日志包只包含脱敏后的网页日志，不含原始 Core 日志、配置或截图。

库存保持默认重新识别完整仓库；关闭前置识别时，离线消耗后必须自行刷新。配置了显式账号时，先成功执行该配置的启动唤醒，再使用可信库存。旧版 `userdata_state.json` 是未分账号的派发记录，不作为新账本的成功依据；升级后首次更新数据会重新识别。

出站远控与控制台登录分开配置。仅启用可信服务；远控凭据以掩码返回，换服务地址须重新填写认证信息。执行前仍检查本地安全策略。

截图:
<img width="1747" height="1011" alt="PixPin_2026-07-29_14-06-50" src="https://github.com/user-attachments/assets/b815a522-3019-4669-9cc6-b776a0221db1" />


## 运行条件

- Python 3.11+
- 可用的 MAA Linux 目录，包含 `libMaaCore.so`、`resource/`、`Python/`
- 可用的 redroid 容器，默认容器名 `redroid`
- 宿主机能执行 `adb`、`docker start redroid`、`docker stop redroid`

## 一键启动

Linux / macOS：

```bash
git clone https://github.com/KlN-4096/MAA-WEB-CONTROL.git
cd MAA-WEB-CONTROL
./run.sh
```

Windows：

```bat
git clone https://github.com/KlN-4096/MAA-WEB-CONTROL.git
cd MAA-WEB-CONTROL
run.bat
```

`run.sh` 和 `run.bat` 会自动创建 `.venv`、安装依赖并启动服务，**不是离线测试命令**。默认监听 `0.0.0.0:8000`；请先配置访问令牌。仅本机访问示例：

```bash
MAA_WEB_HOST=127.0.0.1 MAA_WEB_PORT=8765 ./run.sh
```

```bat
set MAA_WEB_HOST=127.0.0.1
set MAA_WEB_PORT=8765
run.bat
```

以上示例访问：

```text
http://127.0.0.1:8765
```

## 后台启动

Linux 服务器后台启动：

```bash
cd /home/klnon/MAA-WEB-CONTROL
mkdir -p data/runtime
export MAA_WEB_HOST=127.0.0.1
nohup ./run.sh >> data/runtime/maa-web-control.log 2>&1 &
echo $! > data/runtime/maa-web-control.pid
```

停止：

```bash
cd /home/klnon/MAA-WEB-CONTROL
kill "$(cat data/runtime/maa-web-control.pid)"
```

## Web 配置

首次启动后在 Web 设置页配置：

1. **MAA 核心**
   - 适配器类型：`Official`
   - MaaCore 目录：例如 `/home/klnon/redroid/MAA`
   - 点击「应用并切换」

2. **连接设置**
   - ADB 地址：`127.0.0.1:5555`
   - ADB 路径：`adb`
   - redroid 可使用 `MaaTouch`

3. **任务配置**
   - 保存需要的 profile，例如 `daily-shualizhi`、`daily-shoucai`
   - profile 文件位于 `data/profiles/*.json`
   - 一键长草 → **校验队列**，先看今日顺序、跳过原因、条件任务和可计算的资源上限。不连设备、不保存、不授权，表单原有自动保存独立运行。
   - 多端编辑冲突时网页暂停保存和启动。草稿在本页保留，可另存为新配置；刷新或关页之前先处理。脚本修改、删除已有配置请带上读取时返回的 `ETag` 作为 `If-Match`，未提供版本的 PUT 只允许新建。

4. **定时执行**
   - 8 个槽位默认全关，按需选择 profile、主机本地时间、星期（周一 0 至周日 6）及是否单次。每 15 秒检查，仅派发当前分钟，不补跑停机期间的任务。
   - 默认**跟随配置**，到期使用已保存的来源。要把某个时段和后续编辑分开，先选来源，保存后点该行「核对计划」→「固定快照」。再次核对可并排查看原快照与最新来源的任务、已知消耗及变化，明确选择「更新快照」或「改回跟随」。**三种操作都会停用这一条并清除单次日期**，核对后再启用；不会同时更改其他时段。
   - 固定的是任务配置和连接，不冻结库存、换日、限次、关卡开放、核心资源、自定义排班文件、外部脚本或全局后置动作。检查只按当前条件估算，不保证到期结果。来源删除、无法读取或连接/唤醒账号设置变化时不运行旧快照，不偷偷改用其他配置。核对的是配置标识，不是游戏内实际登录状态。
   - 单次启用后绑定一个具体日期，普通保存不延期。错过即停用，不自动顺延。旧的未绑定单次计划会停用待复核，确认时间与配置后再手动启用。
   - 同一分钟只派发列表里第一条到期计划，其他项记冲突，不启动容器、不递补。派发前先持久化分钟占用和单次停用状态，失败、忙碌、重启均不补跑。历史保留最近 50 条，已派发不代表游戏内执行成功。
   - 从 `/api/scheduler` 取回 `revision` 后，保存定时时原样带回；后置动作单独更新使用 `X-MAA-Scheduler-Revision`，成功响应头会返回新版本。冲突为 409，不要在旧草稿上直接替换版本号重试。
   - 脚本应保留各槽位的 `snapshot_id`（跟随时为 `null`）。`GET /api/scheduler/slots/{index}/snapshot?revision=N` 只读核对，序号从 0 开始；变更需向同一路径 POST `revision`、`snapshot_id`、`source_etag` 三个原值和 `action`（`pin`、`sync` 或 `follow`），不提交快照内容。存在固定项时，未携带当前版本的普通 PUT 不再接受。旧客户端不能通过普通 PUT 抹掉或换绑快照。
   - 强制启动默认关；开启后会尝试先停止旧任务并等待退出，不绕过维护或确认门禁。不要将免费单抽等需确认项目用于定时配置。

5. **启动设置**
   - 勾选「自动启动模拟器/容器」
   - 启动命令：`docker start redroid`
   - 等待秒数：建议 `60` 到 `90`

6. **完成后**
   - 选择自定义命令
   - 命令：`docker stop redroid`
   - 超时：`60` 秒

配置会保存到 `data/adapter.json`、`data/scheduler.json`、`data/runner_config.json` 等文件。重启 Web 后端后会自动加载。

### 执行保护与人工复核

网页事件连接断开不等于游戏停止。重连会读取服务状态，**不会重发启动请求**。如果网页没有收到启动结果，先核实是否已执行，不要直接再点一次。

服务进程异常退出后发现执行未收尾、核心报告断连、回执不完整、任务超时或停止结果不明时，会暂停新任务。定时（包括强制启动）、远控启动、作业和小工具都不能绕过。仍可停止、编辑和校验。到期时已经因保护跳过的任务不会补跑。

1. 核对设备是否仍在运行、当前账号、游戏进度、理智与药石，并检查操作日志。若担心后续自动执行，请先关闭定时和远控。
2. 在「一键长草」刷新状态。停止未获确认时必须先确认设备安全，重启 Web 后端后再复核。记录读写失败须排除磁盘或权限故障，不要直接删除保护文件。
3. 确认后点「已核查，解除保护」。这只允许**之后**的新请求和到期任务，不重试上次任务、不补发后置动作、不修正账本。

脚本：`GET /api/status` 返回 `run_id`、`review` 和 `start_token`。建议在启动请求（含 428 确认）中原样携带本次空闲状态的 `X-MAA-Start-Token`；已受理、保护解除或进程重启后旧值失效，409 时只重读状态。此值不是鉴权凭据，旧客户端不传则没有防重复提交的版本保护。只有人工确认且 `review.can_acknowledge` 为真时才向 `POST /api/runner/review` 提交当前 `{"id":"…"}`，不可自动确认。

其它会自动生成的数据文件：

| 文件 | 用途 |
|---|---|
| `data/profiles/*.json` | 任务配置；`hidden_builtins` 记录被删除的内置任务，避免下次读写又被补回 |
| `data/run_guard.json` | 单进程运行标记，不含任务和凭据，独立于配置备份；必须持久挂载并且只由一个服务实例写入 |
| `data/tools_state.json` | 分身份保存识别结果与最近两次有效仓库快照；旧版未分身份的记录独立保留 |
| `data/copilot_upload/*.json` | 自动战斗页上传的作业（浏览器拿不到本地路径，必须上传到服务端） |
| `data/copilot_cache/*.json` | 神秘代码 / prts.plus 链接下载的作业缓存 |
| `data/execution_ledger.json` | 分配置/连接/区服/账号的库存、每日限次、更新周期、培养记录及日报 |
| `data/notifications.json` | 通知渠道及凭据；只在服务端保存 |
| `data/remote_control.json` | 远控配置、已接受命令与汇报状态；写操作 ID 不自动重放，已确认只读命令保留最近 1000 条 |
| `data/inference.json` | 下次进程启动的推理选项 |
| `data/ui/background.jpg` | 网页背景；显示参数在当前浏览器保存 |

## 备份、恢复与核心回滚

先停服务并确认没有其他写入者。以下示例在仓库根目录执行，归档父目录必须已存在且位于数据目录之外。`--offline` 表示你已确认停服，不会自动停服。

```bash
python -m app.backup create /safe/maa.zip --offline
python -m app.backup verify /safe/maa.zip
python -m app.backup restore /safe/maa.zip --offline
```

创建和恢复默认使用 `data/`，可加 `--data-dir DIR` 指向隔离副本。仅包含配置档、调度、执行账本和通知；**不含核心、工具快照、作业、远控和环境变量**。归档可能含明文凭据，限制读权限并另行加密；SHA-256 只能检查损坏，不能证明来源可信。创建不覆盖已有文件。恢复覆盖同名文件、保留其他文件，并关闭定时总开关和全部槽位。建议先在副本验证，再恢复并逐项审查命令、通知、连接与时间。

定时快照随调度配置一起备份，单份最多 512 KiB，最多 16 份。删除来源不会清除已经固定的副本；若需要移除副本，先改回跟随，并检查历史备份。若定时文件或快照完整性校验失败，调度暂停且不允许覆盖原件。请停服保留原件，在隔离副本核查并恢复可信备份，不要直接删字段或让旧版服务改写带快照的定时文件。

由本服务执行的核心整包安装或 Linux `maa-cli` 同步可在核心目录旁保留上一次快照。设置页仅在有可用快照时允许确认回滚；后台重验并恢复，成功后须重启，快照消费一次。核心/资源维护与运行任务互斥。此机制**不覆盖 Windows 外部更新器、单独的资源更新或用户配置**；静态预检不验证包签名、ABI 或实机可用性。升级前另保留可信完整副本。

## 验证

以下按默认端口示例，修改过端口请替换。鉴权开启时，所有 API 请求都要带 Bearer 请求头，例如在可信终端使用 `curl -H "Authorization: Bearer $MAA_WEB_ACCESS_TOKEN" http://127.0.0.1:8000/api/status`。下列简写省略该头。

```bash
curl http://127.0.0.1:8000/api/status
curl http://127.0.0.1:8000/api/adapter
curl http://127.0.0.1:8000/api/scheduler
curl http://127.0.0.1:8000/api/profiles
```

仅在确认目标设备、账号和任务内容后手动触发一次 profile（可能操作真实游戏）：

```bash
curl -X POST http://127.0.0.1:8000/api/profiles/daily-shualizhi/run
```

查看日志：

```bash
tail -f data/runtime/maa-web-control.log
curl http://127.0.0.1:8000/api/logs/recent?limit=50
```

## 本地开发

```bash
MAA_WEB_HOST=127.0.0.1 MAA_WEB_PORT=8765 ./run.sh
```

未配置 Official 适配器时任务使用 dry-run。**dry-run 不等于断网或宿主沙箱**：启动时更新检查、连接探测、通知、远控和自定义命令等途径独立存在。离线回归不启动服务。

## 测试

需要 Python 3.11+、项目及 `test` 依赖、Node.js。隔离环境请预先准备依赖和构建工具，例如由可信本地 wheel 目录安装 `python -m pip install --no-index --find-links /path/to/wheels -e ".[test]"`。从仓库根目录运行：

```bash
python -m unittest discover -s tests -v
python -m compileall -q app tests
MAA_TEST_CHROME=/path/to/chrome node tests/browser_smoke.cjs
```

浏览器回归需要支持 CDP 管道的 Chromium/Chrome 和现代 Node.js（本轮为 Node 24）。脚本使用一次性无头配置和本地模拟响应，不需要正在运行的控制台、日常浏览器、真实设备或推送服务。它验证布局与交互，不验证真实 API、OCR 和游戏回调。

暂缺框架依赖时，可用 `python -B tests/offline.py` 运行语法检查和选定的隔离回归（需要现代 Node.js），或配置 `MAA_TEST_CHROME` 后加 `--browser`。其中包含一次临时子进程写入保护标记后异常退出的演练。该集合不因缺包而动态缩减，不替代完整发现和真机测试。

## 许可证

本项目以 [GNU Affero General Public License v3.0 only](LICENSE) (`AGPL-3.0-only`) 开源。

本项目不是 MaaAssistantArknights 官方项目。MAA / MaaCore / MaaAssistantArknights 由 Maa Team and contributors 维护，并以 `AGPL-3.0-only` 发布；本项目运行时需要用户自行提供 MAA Core、resource 和 Python wrapper。

## 聊聊其他

这个项目是为了我能在Linux上也能享受到windows一样的MAA服务而开发的,为了一周不上线,纯让MAA来收菜.项目基本能进行日常的收菜了,但肯定还有BUG.

自动战斗(含保全/悖论)、肉鸽、生息、小工具(公招/仓库/干员识别、抽卡、牛牛监控、小游戏)的参数链路都已经逐条对照 MaaCore 源码核对过,该修的键名和类型也修了 —— 但除了日常收菜那条线,其余功能我基本没在真机上长期跑过,遇到问题欢迎提 issue.

设置页里浏览器做不到或还没接的选项,现在都带「暂未接入」标记,不会再出现"点了没反应也不知道为什么"的情况.具体缺什么见 [docs/maa-original-feature-gap.md](docs/maa-original-feature-gap.md).

项目源代码是我+codex+claude code共同vibe coding出来的,欢迎贡献
