# MAA Web Control 晨间交接 · 2026-12-24（上海时间）

> 本文保留当时的环境和结果。后续已在隔离环境运行完整测试；2026-12-27 的定时预览、框架和八档浏览器结果见[持续开发记录](development-track.md)，真实环境另见[验收清单](linux-redroid-acceptance.md)。

**结论：四阶段的代码、离线回归和文档已在本地分支提交。尚不建议直接换到值守环境。** 能独立运行的 107 项测试全部通过，五档隔离浏览器检查通过；完整 `unittest` 发现以退出码 1 结束。缺少 FastAPI、Pydantic，许多后端测试尚未执行，不能据此判断后端全绿。游戏资源包自动确认默认关闭，原生识别和下载续跑需要单独验收。

- 基线：本地 `master` 的 `05d933b`。开发分支：`feat/hardening-v6235`。最后的代码提交为 `4f9c70b`，文档提交用 `git log -1 --oneline` 查看。未改发布版本，未合并、推送或部署。
- 仍用 FastAPI、Python 和原生 JS/CSS，没有引入前端打包器。保留 redroid、作业、八种专用通知及 Webhook、出站远控、后台更新、旧识别接口和桌面两种布局。
- 只读对照本地资料；未修改 MaaDesk、真实核心目录、现有配置或用户数据。没有启动服务、MaaCore、ADB、Docker 或真实推送/远控，没有使用日常浏览器、系统输入或剪贴板。回归使用临时目录、替身、Node VM 和新建的无头浏览器配置。
- 使用说明见 [README](../README.md)，协议与剩余差距见[功能对照](maa-original-feature-gap.md)，[Ubuntu/redroid 手册](deployment-redroid-ubuntu.md)已同步权限、命令和单进程约束。

## 先看这三件事

1. **升级不是安全重置。** 没有批量改写旧档。旧定时、碎石、通知、自动更新及宿主命令仍要逐条审查。未配置 `MAA_WEB_ACCESS_TOKEN` 时 API 和 WebSocket 不鉴权；启动脚本默认监听所有网卡。仅允许单进程，先绑定回环地址并设令牌，不要开启任意 Shell。
2. **游戏内更新不是核心更新。** 官服、B 服在「开始唤醒 → 常规设置 → 自动更新游戏资源包（官服、B 服）」开启，唤醒须为首个启用任务，区服与连接一致。只有两处中文匹配才尝试点击一次；没有 Wi-Fi 判断，会使用当前网络。首次请有人值守。若弹框文案或版式不符，不应扩大到通用“确认”框。
3. **先补依赖再讨论上线。** 在隔离副本和可信离线包环境重跑全量，重点复核调度、API、Runner、回调、更新互斥及通知。不要把 dry-run 当作断网保障；即使没有连接游戏，启动检查和宿主命令也可能独立执行。

## 分阶段变更与本地提交

| 阶段 | 提交 | 交付内容 |
|---|---|---|
| P0 | `6e3f1d0`、`bedc613` | 新模板、能力表和前端兜底对齐，旧值与隐藏任务保留。空关卡表示当前/上次；临期药和企鹅上报默认关；公招 4 次、刷新联动；基建 11 项、信用购物排除干员、只领日常、肉鸽起步 1 次，定时与强启默认关。 |
| P0 | `c67333c` | 星期、单次、持久去重和派发历史；运行占用与停止屏障；API/WS 可选鉴权；高风险执行按目标及编译队列二次确认，定时与远控不得代签；限制宿主命令与 ADB 路径。 |
| P1 | `d0b76d4`、`b1408ec` | 资源判定 6/10 倍代理上限，区服 04:00 周计划与候选、多材料目标、活动临期药、复刻连续代理校验及表单。 |
| P1 | `cad35cd`、`bdef1c2` | 核验队列回执，混合结果按 `completed_with_errors` 走完成通知；卫戍协议规程第 3 期独立下发 `StrongholdProtocol`，徽章与分数参数分离。 |
| P1 | `175c3a8` | 游戏资源包提示的限定 OCR 增量、等待下载、唤醒回执与续跑屏障；关闭或切服时卸除有效点击链。 |
| P1 | `9558141` | 自定义基建固定、成功轮换、主机时段选择，信用作战与访问按回执记账，复刻多位关号与回执去重。 |
| P2 | `843472f`、`0fd8ab9` | 核心维护独占、包预检、上次快照回滚；离线备份、校验、停服还原和关闭恢复后的所有定时。 |
| P2 | `a29d393`、`017a122` | 小屏布局、长表单与触控；本地分服公招计算；识别数据加锁合并、仓库双快照和同身份差异。 |
| P3 | `c159e08` | 无头、全请求拦截的浏览器回归；按首轮发现修复桌面唤醒、基建、作战和工具横向溢出。 |
| P3 | `bd6b95b`、`cb0096b`、`4f9c70b` | 版本读取与维护写入互斥，更新包名、OTA 清单与保留目录约束，修正 MirrorChyan 整数 0；指定配置不得静默换设备，统一旧账号别名与唤醒默认值；补六服日切、一次性批准及路径边界。 |

## 游戏资源包：实现和证据边界

- 对照截图与本地任务表，在 1280×720 基准坐标的 `[242,282,240,44]` 查「检测到新的资源包」，再在 `[732,282,306,44]` 查「需要更新后才能进行游戏」。第二步是唯一点击节点，`ClickRect=[839,491,8,8]`，`maxTimes=1`，等待 5 秒后进入「正在获取更新」检测或原链。不同唤醒尝试各自有执行边界。
- `app/game_update.py` 从有效的基础、区服和缓存任务链生成临时增量，改动 `StartUp@StartUpThemes.next` 并增加专属节点，不覆盖官方文件。无法确认原链时不以盲点替代；`Custom` 不允许直接调用专属节点。`auto_update_game` 是 Web 参数，不作为原生 StartUp 参数传入。
- `app/runner.py` 将唤醒独立运行，收到匹配成功回执且空闲才追加剩余任务。失败按指定次数恢复；重试耗尽、手停或单次 30 分钟超时终止，不把失败判作登录成功。关闭开关后回到原唤醒策略。
- **已验证**：本地六服任务表只读解析；模拟 `Asst.load` 的增量结构、唯一点击、关闭/切服、坏输入和表单回归。**未验证**：原生任务解释器和实际 OCR、下载进度、自动重进、真实任务回调；`test_game_update_runner` 在本机因依赖缺失未执行。不能据此保证弹框必然命中或网络中断后必然恢复。

## 测试账本

环境：Windows，随附 Python 3.12.14、Node.js 24.22.3、独立无头 Chrome。每阶段均从仓库根目录执行 `python -m unittest discover -s tests -v`。表内 `Ran` 为 unittest 原始统计，包含导入失败占位项；错误数可含同一方法的多个子用例，不能与通过数相加算总数。

| 阶段末 | Ran | 明确 ok | 全量结果 | 缺失模块对应的错误条目 |
|---|---:|---:|---|---|
| P0 | 64 | 37 | 未通过，27 errors | fastapi 13、pydantic 14 |
| P1 | 89 | 56 | 未通过，66 errors | fastapi 13、pydantic 53 |
| P2 | 131 | 98 | 未通过，66 errors | fastapi 13、pydantic 53 |
| P3 | 140 | 107 | 未通过，66 errors，0 skipped | fastapi 13、pydantic 53 |

最终 66 条错误是 **29 个测试模块导入失败 + 4 个卫戍后端测试方法产生的 37 条错误**（1 + 27 + 8 + 1）。没有观察到断言失败，但导入失败的模块内许多方法根本没有被发现。`regex`、`uvicorn`、`httpx` 也未安装。本地无可用的完整离线依赖集，未联网安装、替换框架、注入假模块或把错误改成跳过。

### 单独复跑的 107 项：全部通过

| 验证范围 | 数量 | 能证明什么 |
|---|---:|---|
| 鉴权、宿主命令、运行审批、前端确认与定时保存 | 18 | ASGI 模拟、挑战过期/换身份/重排/重放、命令策略、前端单次重试；不是已启动的真实服务 |
| 前端核心更新、作战、现代工具、任务表单与列表 | 27 | Node VM 模拟表单读写、默认值与旧值兼容，以及更新状态处理 |
| 六服资源和日切、基建计划、卫戍前端 | 10 | 资源边界、时段和参数构造；不代表卫戍后端已跑通 |
| 游戏资源增量与表单 | 7 | 模拟加载、切服恢复、坏资源拒绝及区域/点击结构 |
| 备份与核心回滚 | 27 | 临时文件系统、损坏归档、越界和链接、异常回滚、保留项与替身 CLI；不执行真实核心或更新器 |
| 移动布局、公招计算、识别状态 | 18 | 结构检查、本地标签组合、同身份快照和并发写入 |

复现本轮可运行子集（不是全量的替代品）：

```sh
python -m unittest tests.test_access tests.test_activity_resources tests.test_backup \
  tests.test_core_rollback tests.test_daily_ledger tests.test_frontend_core_update \
  tests.test_frontend_fight tests.test_frontend_guards tests.test_frontend_modern \
  tests.test_frontend_task_forms tests.test_frontend_task_list tests.test_game_update \
  tests.test_host_commands tests.test_mobile_layout tests.test_recruit_calc \
  tests.test_run_safety tests.test_scheduler_frontend \
  tests.test_stronghold.StrongholdFrontendTest tests.test_tools_state
```

### 浏览器和静态检查

`tests/browser_smoke.cjs` 通过 CDP 管道启动一次性无头进程，独立临时用户目录、禁用同步及后台网络、屏蔽 DNS、使用不可用代理并拦截请求。页面和 API 均以本地响应提供，不启动服务器，不连接登录中的浏览器或真实 WebSocket。完成后只关闭自建进程、清理自建临时目录。

| 视口 | 布局状态 | 控件中心命中检查 | 异常 |
|---|---:|---:|---:|
| 1280×800 | 40 | 68 | 0 |
| 800×600 | 40 | 68 | 0 |
| 640×800 | 40 | 68 | 0 |
| 390×844 | 40 | 68 | 0 |
| 320×640 | 40 | 68 | 0 |

共 91 个本地响应路径，0 控制台或资源错误。检查四个主页面、8 类任务常规/高级区域、居中和铺满、10 个工具页、14 个设置区域，覆盖模拟公招切换、仓库数量差和无备份禁用回滚。命中检查不等于真实触屏点击；没有验证手机软键盘、原生 OCR 或真后端请求。

`python -m compileall -q app tests`、59 个 JS/CJS 文件的 `node --check`、`git diff --check 05d933b` 通过。补全可信离线依赖后建议执行：

```sh
python -m pip install --no-index --find-links /path/to/wheels -e '.[test]'
python -m unittest discover -s tests -v
python -m compileall -q app tests
MAA_TEST_CHROME=/absolute/path/to/chrome node tests/browser_smoke.cjs
git diff --check 05d933b..HEAD
git log --oneline 05d933b..HEAD
git status --short --branch
```

## 明早复核顺序和回退

1. **先在隔离副本补齐后端测试。** 重点看 `test_guarded_dispatch`、`test_scheduler_dispatch`、`test_callback_barrier`、`test_game_update_runner`、`test_execution_ledger`、`test_core_update_background` 和通知测试。先解决导入和断言，再讨论真实设备。核查同分钟重启去重、单次失败不重试、强启停止屏障、凭据不入 URL、错账号不能执行、重复回调不重复记账。
2. **用临时数据演练灾备。** 离线 ZIP 只收 `profiles/*.json`、`scheduler.json`、`execution_ledger.json`、`notifications.json`；最多 1024 文件，单件 32 MiB、总计 128 MiB。清单摘要仅防意外损坏，可能有明文凭据。停服、单独备份原目录，在隔离副本 `verify`、`restore --offline` 后确认定时总开关及各槽全关；其他用户数据另行备份。命令示例见 README。
3. **仅获授权后验 Linux/redroid。** 先人工检查令牌、单进程、原有任务和命令。再用专用账号、无付费项的最短队列核验首次登录、无弹框、指定弹框、相似非更新弹框、慢下载/断网、手停、恢复和关闭后切服。检查实际回执、后续任务只跑一次、容器启停及超时；通知和远控另行授权，不能用真实抽卡来测试门禁。
4. **需要回退时分三层处理。** 只关游戏更新：取消勾选并保存，确认下一次连接恢复原链；若核心状态不明，先停止并重启服务。核心异常：使用设置里的上次本地快照，或停服后恢复可信整包；快照在核心同级隐藏目录 `.<核心目录名>.maa-rollback/`，成功消费一次，不覆盖外部 Windows 更新器。代码异常：原 `master` 保持 `05d933b`，未部署时无需改动运行环境；如以后部署过，再停服、备份数据并切回已知可用版本，检查数据格式和定时后启动。不要用代码回退代替数据恢复。

**尚未承诺的能力**：预检仅检查库、资源和 Python 接口结构，不保证原生 ABI、安装包来源或断电时所有文件同时回滚。公招池受本地数据时效限制。浏览器只验了 Chromium 的模拟视口。其余实机、推理驱动、代理、第三方通道和移动端真机兼容性仍需独立确认。
