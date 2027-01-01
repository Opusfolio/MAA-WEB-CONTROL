# 原版 MAA 功能与当前 Web 项目缺口对比

> 许可说明：本文档引用的 MaaAssistantArknights / MAA 原版代码、路径与协议属于 Maa Team and contributors，原项目以 `AGPL-3.0-only` 发布；本项目同样以 `AGPL-3.0-only` 发布。

## 开发分支对照进展（MaaCore v6.24.0）

本轮核对 [dev-v2 的 88e65469](https://github.com/MaaAssistantArknights/MaaAssistantArknights/tree/88e654690eace45535588fba9efd904277d7384a) 和 [v6.24.0 更新记录](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/CHANGELOG.md)。下面列出 Linux / redroid 适用的改动。验证使用隔离配置、模拟回调和浏览器测试。真机导航、真实账号练度、采购凭证扣款、推送送达和主机显卡仍需在对应环境验收。

| 能力 | Web 行为 | 兼容与授权 |
|---|---|---|
| 同一任务并行同步仓库和练度 | 用户数据更新同时需要仓库和一图流时，网络读取与游戏识别并行。前序任务结束后再开始，战报分别记录结果。 | 后续任务等待两项结果，不向核心传递一图流参数。停止时取消待处理的网络结果，不自动重放。 |
| 用户数据更新结果 | 仓库或干员箱只收到链结束、没有完整快照或写入失败时，队列与战报均提示部分完成，指出受影响的识别项目。 | 仅核对实际下发的识别，跳过项和模拟运行不受影响。保留另一项的有效周期，取消依赖成功的设备动作。 |
| 用户数据分项战报 | 实时监控、历史步骤和筛选区分一图流练度同步、仓库与干员箱识别，分别提示周期免扫、未确认结果和存储异常。 | 复用原有步骤类型与导出格式，一图流同步不要求核心回执。 |
| [辅助编队可用性](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Helper/OperBoxAssistHelper.cs) | 一图流记录中至少一名干员有技能列表才能交给核心辅助编队。专精 0 级有效。 | 窗口和服务端都检查。缺少技能不影响查询、导出与只读试排。 |
| [空候选组](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Config/Miscellaneous/OperBoxDataConfig.cpp#L187-L193) | 核对页列出空组，名额与助战估算仅考虑有候选的组。 | 仅接受明确的空列表，保留文件原文、内容校验和原有授权。 |
| 手动使用主机凭据 | 小工具和自动战斗共用的练度窗口支持立即使用当前配置已绑定的一图流凭据，也保留一次性令牌输入。 | 两种请求互斥，检查配置身份与记录版本，主机凭据不返回浏览器。刷新后重新确认是否启用辅助编队。 |
| [练度 JSON 与剪贴板](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Models/OperBoxData.cs) | 一图流按筛选条件跨页导出或复制桌面端样式的干员数组，可在本地文件窗口核对。 | 只导出公开字段，不补造编号。不完整的明细按组省略并提示人数，避免技能错位。旧记录仍可导出基础数据。 |
| 一图流按到期状态检查凭据 | 对照 UserDataUpdateTaskUserControlModel。练度已更新时允许独立补扫仓库。队列预览、定时试算及启动按同一条完整同步记录判断本次需求。 | 只有全部同步项均未到期才跳过凭据检查。实际执行再次检查周期，模拟和远程限制保持不变。 |
| 仓库识别后复核已跳过的库存目标 | 对照桌面端 ReviewSkippedPlansAfterDepotSync。后续识别发现已跳过目标低于要求时，按当前达成率和首项策略显示缺口。 | 只检查本轮同账号的有效读数，结合当前开放日和双芯片折算。提示一次，不追加消耗。 |
| 培养结果与队列完成状态 | 按目标核对本轮成功操作。某个技能开训后其余技能可能没有回调，未覆盖的目标单列待核实，队列显示部分完成。 | 只有训练启动时可正常结束并提示等级仍需核实。没有完整明细和汇总时不确认全部完成，不执行依赖成功的后置动作。 |
| 干员培养完成后清理 | 任务可选按本轮明细和汇总移除已达到的目标，清空后取消勾选。写入前复核账号、任务、计划及配置版本。 | 旧配置默认关闭，不向核心传清理开关。训练刚启动的专精仍保留。临时运行、快照和远程任务不写回，不改变消费确认。 |
| 干员培养逐项核对 | 按当前任务的 `OperProgressDetail` 明细和 `OperProgressSummary` 汇总核对精英化、技能等级、各技能专精。逐轮战报分别显示已达到、已开训和待核对的目标数。 | 仅在本轮任务链正常结束且两类回执一致时确认。专精启动保留目标，不从历史最高等级推断本轮结果。 |
| 拖入作业文件 | 支持将 JSON 拖到作业路径栏，上传前显示份数、大小和去向。多文件按顺序导入列表或收藏。 | 取消不读取文件内容。沿用点选上传的校验、难度选项和停止导入逻辑，不自动启动任务。 |
| 作业地图和参考视频 | 普通与保全单份作业可打开对应关卡的 MAA 坐标图，说明中有 BV 或 av 号时显示参考视频和分 P。 | 仅拼接固定站点和校验后的编号，切换输入、解析失败或预览作业集时恢复通用地图。 |
| 重新从作业站获取 | 单份作业标明缓存或在线下载，可按编号重新获取并核对。后续解析优先使用通过校验的最新副本。 | 保留旧文件、收藏和已创建的作业列表。获取失败时不把旧内容当作刷新结果。 |
| 作业站手动评价 | 单份在线作业解析通过后可点「赞」或「踩」，确认时核对编号。 | 只发送编号和评价。服务进程内限制重复提交，结果不明时不重试。批量导入和任务完成均不自动评价。 |
| [队列自定义任务名](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/6b6be722) | 任务链日志按本轮队列序号和名称区分同类任务，包含内存不足和推理设备失效。库存保持和用户数据更新的子步骤保留原行名称。 | 仅匹配本轮核心任务编号及类型。标签独立于通知文本，详细日志包遮盖名称，不改原生参数或完成判定。 |
| [活动表与任务增量](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Services/StageManager.cs) | 资源包安装后分别同步活动表和任务增量。每项按顺序尝试 MAA 两个接口与 GitHub 官方清单，详情中分别显示来源或失败。 | 校验基础结构后在目标目录原子替换单个文件。单项失败时不覆盖已有缓存，也不改变资源包的下载来源。 |
| [GitHub 更新凭据](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Helper/GitHubUpdateHelper.cs) | 仅主机可以给核心、资源更新配置只读凭据。设置页显示凭据状态。 | 默认匿名。仅指定官方 API 接收，镜像、重定向和独立 Web 自更新不携带它。令牌被拒绝时仍可匿名读取公开内容。 |
| [核心渠道清单](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/53870a7a) | MAA 两个接口查版失败后，从官方 MaaRelease 读取同渠道清单。界面区分发现新版本与本机有可用安装包。 | 有明确附件列表但缺少本机 Linux 完整包时，跳过自动下载和 CLI 安装。旧版仅返回版本号的接口仍支持 CLI。下载仍校验上游附件和 SHA-256。 |
| [高级设置分区](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/d1e83e11) | 切换配置、性能设置和远程控制移至可收起的高级分区。搜索仍覆盖所有分区，选中后显示目标。 | 保留旧版分区序号和各自折叠状态。切换显示不重建表单，不保存任务。Web 的第三方上报仍在运行设置中。 |
| [回收站收获](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/7b3fe576) | 基建日志按核心回调顺序逐项显示材料名与数量。缺名称时用物品 ID，异常数量标为待核对。 | 角标识别失败时官方核心可能按 1 件返回。仅显示识别结果，不累加到库存、作战掉落或房间访问记录。 |
| [任务转换失败定位](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/789ba64f) | 校验按原始队列计数，停用、跳过和展开步骤不影响定位。普通队列点按钮切换任务，手动队列标出临时调整的对应行。 | 保留错误文字，旧服务无序号时只提示原因。配置变化后须重新校验。定位不启动任务，不产生消费授权。 |
| [莫奈取色](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/a0ccdfdb) | 支持跟随自定义图片、三种互动背景或自选颜色，可保持面板中性色。按界面明暗与背景不透明度分别调整按钮底色和文字。 | 默认关闭，设置保存在当前浏览器。取色失败还原默认色，切图后忽略上一张图的结果。保留原有成功、警告与失败色。 |
| [SMTP 邮件](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/6d2cdf46) | 同一封邮件包含 HTML 和纯文本，按事件显示标题和色条，适配窄屏与深色主题。 | 仅使用已允许的通知文字和筛选结果。摘要订阅不附日志，模板不请求外部图片，不改原渠道与发送条件。 |
| [剿灭入口缺失](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/f6ac5406) | 已选剿灭收到匹配的入口缺失回执并正常结束，战报记为跳过，提示核对本周进度与识别。 | 只改战报和日志。保留实际作战、消耗、失败、停止和登录中断证据，不改变后置动作。 |
| [OCR 诊断复制失败](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/015cc144) | 剪贴板不可用时显示只读自检报告，支持手动复制或重试。 | 不写入配置或本地存储。迟到的失败结果不会覆盖新报告。 |
| [更新下载失败诊断](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/0b4f025a) | Web、核心、资源分别显示本次换源原因。区分镜像不可用、下载超时、校验不符和缺少 GitHub 目录树校验信息。 | 只在内存保留来源、原因代码和 HTTP 状态。更新历史不存下载链接或原始异常。原有校验、来源顺序、授权与回退规则不变。 |
| [黑流培育回执](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Roguelike/BlackFlow/BlackFlowSession.cpp#L444-L478) | 预览保留准备局重复目标，标明三头犬和羽蛇使用第三层策略。日志分别列出目标、实际数量和种类。 | 只接收四种动物标识。数量和种类分别取自核心，不用种类推断数量、任务成功或是否重开。 |
| [韩服黑流树海资源](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/resource/global/YoStarKR/resource/tasks/Roguelike/BlackFlow.json) | 韩服常规设置可单独启用。检查开始模板、主题与楼层文本、地图节点、移动方式及策略需要的动物和奖励映射。 | 默认关闭。要求 MaaCore v6.24.0 或以上，连接后重查版本和资源。已对照三个版本的官方文件，尚未验证真机识别和走图。 |
| [黑流树海策略终止](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Roguelike/BlackFlow/BlackFlowLifecycleTaskPlugin.cpp#L332-L397) | 明确失败且要求停止、开局奖励页缺失或识别失败均记入任务、战报和通知。 | 当前任务与主题须匹配。奖励未命中与允许重开不视为整项失败，不采信原始错误路径。 |
| [韩服切换账号](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/StartUpTaskUserControlModel.cs#L107-L120) | 开始唤醒支持 YoStarKR。派发前检查[韩服资源](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/resource/global/YoStarKR/resource/tasks/tasks.json)的识别区域与登录分支。 | 原有片段须核对启用，区服一致、首项唤醒和失败中止规则不变。仅离线核对，未实测韩服设备。 |
| [远控命令日志与回报](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Services/RemoteControl/RemoteControlService.cs#L300-L435) | 标记操作指令开始及结果。远控设置可刷新队列、最近五条非心跳指令和汇报重试数，区分执行与汇报。 | 页面和操作日志只显示固定指令名，原任务 ID 仍由协议心跳返回。消费操作仍需本地确认。 |
| [远控即时任务与顺序任务](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Services/RemoteControl/RemoteControlService.cs#L250-L298) | 轮询按新任务 ID 计数。普通队列满时仍处理心跳、停止和即时截图。两类各按原顺序接收。 | 同 ID 只取首次出现的指令。保留响应大小、队列容量、执行保护和落盘去重。 |
| [远控改关卡和连接地址](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Services/RemoteControl/RemoteControlService.cs#L403-L417) | 改关卡只替换常规候选。可以核对所选配置的跟随、固定和跳过日。改地址与手动切换共用最近五条记录。 | 预览不轮询、不写配置。保留旧资源别名和周计划。拒绝把周计划标记用作关卡、越界资源关和非法端口。 |
| [截图测速提示](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L1188-L1224) | 两种测速回调统一处理。核心最快方式超过 400 ms 时日志告警，设置页标为「截图偏慢」。 | 0 ms 有效。未返回有效值时标记测速不可用，不借用候选方式耗时，不改变任务结果或重试。 |
| [多设备选址](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/ViewModels/UserControl/Settings/ConnectSettingsUserControlModel.cs#L568-L610) | 端口探测后重新列出在线序列号，过滤占位地址并去重。仅有一台时自动填入，多台时显式选择或取消。 | 切换配置、重新扫描或开始手输后不接收旧结果。兼容旧服务返回的多设备列表，忽略其中的默认第一项。 |
| [唤醒页连接地址](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Views/UserControl/TaskQueue/StartUpTaskUserControl.xaml#L144-L178) | 开始唤醒与连接设置共用当前配置的设备地址和历史。输入框失焦后才保存。 | 连接目标写入配置，不添加任务参数，不改换号、触控或启动选项。 |
| [连接地址历史](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/ViewModels/UserControl/Settings/ConnectSettingsUserControlModel.cs#L158-L209) | 设置按配置列出最近 5 个常用格式的设备地址，手填或检测切换后去重置顶，可选用或移除。 | 只在更改时整理常见分隔符。旧自定义地址保留，历史不参与账号识别、配置复制、模板或定时快照。 |
| 多作业历史核对 | 逐轮战报对照本次提交位置展示通关数、已确认和未确认序号，支持按自动战斗筛选及 CSV、JSON 导出 | 只保留提交总数和已确认序号，不保存作业文件名、路径或内容。旧战报继续可读，历史回执不触发勾选或启动 |
| [按名称切换游戏主题](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L2387-L2409) | 仅以当前任务候选标注结果。区分已切换、已使用、未找到、未解锁。[核心取消并正常退出](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Interface/SwitchThemeTask.cpp#L110-L136)也不把未解锁计为成功 | 单项失败、混合队列保留已成功步骤，保护停止与断线处理。战报与定时异常只带原因，不带识别内容。保留重复候选的原有权重 |
| [公招标签刷新确认](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L2177-L2179) | 区分刷新弹窗点击和[核心尝试次数](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Miscellaneous/AutoRecruitTask.cpp#L639-L664)。同轮合并，缺计数时保留请求，监控只数次数回执 | 兼容仅上报次数的旧核心，不据此推断新标签、招募成功或许可消耗，不自动重试 |
| [普通多作业通关后取消勾选](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L2265-L2275) | 按[加载编号](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Miscellaneous/MultiCopilotTaskPlugin.cpp#L47-L60)、开战和三星或磨难结算逐项确认。只取消对应项的勾选，任务链结束但仍缺结算时显示部分完成 | 普通、突袭可用同一文件。仅原启动页、相同配置及未经编辑的列表联动。单份、悖论、保全和旧接口不自动取消勾选，不发送作业评价，不自动重试 |
| [生息演算存档冲突](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L2285-L2291) | 沙洲遗闻遇到与策略相反的入口、命中 [PIS-Commence](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/resource/tasks/RA/plugin/Tales.json#L154-L159) 或 [PNS-Resume](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/resource/tasks/RA/plugin/Tales.json#L647-L652) 的空操作时，Web 标明该步骤失败，保留其他步骤的结果 | 只核对当前任务实际执行的节点。不自动换策略、删档或重试。保留停止、掉线及缺失回执的原有保护 |
| [小游戏最低核心版本](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Services/StageManager.cs#L565-L642) | 合成、升潜、诅咒藏品和像素画直接入口也显示日历版本限制。工具接口按所选区服复查当前有效的版本要求，包括商店、隐秘战线和卫戍协议 | 像素画兼容两种节点名。无要求的旧日历保留原行为，版本不足不影响本地预览或停止任务。保留原消费确认 |
| [启动与退出客户端失败](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L1926-L1933) | 区分启动客户端和退出游戏失败，提示核对区服、安装情况和 ADB。当前步骤收到对应子任务错误且任务链最终失败时，战报和异常摘要会显示原因 | 启动插件返回编号 0 时仅提示。保留原登录恢复、停止和后置动作判定，不记录账号、命令或原始错误 |
| [普通掉线提醒](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L2246-L2259) | 手动、远程和工具的当前任务遇到明确的掉线停止节点，也请求停止并进入待复核，不采信后续完成回执 | 仅本次定时任务中有监听的单条任务链交由原恢复流程处理。唤醒中的确认不触发保护，战后掉线始终不重打 |
| [战后掉线](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L2246-L2259) | 已开始的任务命中战后掉线并执行 Stop 时，立即中止本批、显示复核提示，拒收后到的成功回执 | 排除唤醒流程，不自动重登、重打或执行后置动作。保存已观测的药石消耗，缺失结算不估算 |
| [指定资源关和活动版本要求](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Services/StageManager.cs#L525-L553) | 材料建议纳入可导航的全部资源关编号。自动选关按实际结算编号统计。今日提示、材料建议、库存活动预设共用最低核心版本判断 | 低编号需要正确的导航资源与 v6.24.0。未知版本不推荐有版本要求的活动关。仅影响建议和预设，不改保存的目标与消耗授权 |
| [小游戏名称和提示](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs#L3182-L3222) | 本地解析 24 个名称键，按指定提示键、日历说明和名称对应提示的顺序显示操作说明 | 未收录的名称保留原文或内部节点名。仍按原始节点名执行，版本和活动范围限制不变 |
| [会客室线索](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Infrast/InfrastReceptionTask.cpp#L310-L333) / [宿舍调动](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/resource/tasks/tasks.json#L3654-L3667) | 日志和战报分别显示线索交流、赠送步骤和调动在岗干员的二次确认 | 仅按进房范围归档已完成的操作，不推断线索送达。二次确认不计入换班确认，保留原有宿舍缺失复核规则 |
| [公招刷新和识别异常](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Miscellaneous/AutoRecruitTask.cpp#L636-L664) | 日志按任务提示确认操作序号。回执保留识别失败或刷新达到上限的明确原因、次数和阈值 | 不从次数推断异常、招募成功或消耗许可。只归档已知原因和有效整数，旧回执仍可读取 |
| [肉鸽重开](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Roguelike/Map/RoguelikeRoutingTaskPlugin.cpp#L140-L223) / [奇象巡展](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/resource/tasks/MiniGame/InteractiveExhibition.json) | 标注路线代价。发现暂未收录的奇象时提醒玩家手动战斗，小游戏面板在本轮结束后仍保留提示 | 只采纳当前任务信号，不替玩家操作，不推断完成或新增外部通知 |
| [ReportRequest 转发](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/ReportDataTask.cpp) | 按作战、公招和目标服务重建请求，限流并隔离请求头。企鹅物流支持官方备用域名 | 只认已开始任务的显式开关。旧设置仍有效，繁中服跳过企鹅物流。无授权、任务不明或数据不符均不发，不自动写回新 ID。仅做模拟网络验证 |
| [掉落与上报诊断](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Fight/StageDropsTaskPlugin.cpp#L347-L413) | 区分识别失败、无常规奖励和两家服务的五类跳过原因 | 私有上报请求和旧版企鹅 ID 不进入公开回调。跳过上报不改作战结果 |
| [基建布局识别](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Infrast/InfrastInfoTask.cpp#L425-L574) | 未进房也保留布局识别失败及核心报告的尝试次数。运行日志、摘要、逐轮战报和异常文本分别提示 | 只处理明确的布局错误，不推测房间，不追加重试或生成换班成功回执。旧战报不补算 |
| [任务节点与仓库模板错误](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L1945-L1999) | 当前任务明确报告节点未定义或仓库模板加载失败时，请求停止队列并保留复核原因。日志最多列 8 个受限标识，登录阶段隐藏名称 | 核验启动回执、任务编号与任务链，不用普通识别失败触发。复核后由用户检查自定义任务名及资源，不自动更新或重试 |
| [访问好友失败](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L1969-L1983) | 最外层访友流程失败时写入警告，在信用收支回执中独立标明访友异常。并存的完成节点也会保留 | 按本次实际下发选项、任务编号与身份记账。错误不消耗每日次数，不发起重试 |
| [作业启动错误](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Main/AsstProxy.cs#L2060-L2083) | 日志和事件区分追加干员无效、文件读取或解析失败、关卡不支持和练度读取失败 | 仅按核心明确的子任务错误提示。限制名称和关卡文本，过滤路径与无关字段，保留任务编号校验 |
| [作业精英阶段冲突](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Config/Miscellaneous/CopilotConfig.cpp#L108-L179) | 逐份检查固定干员和所有备选。声明的精英阶段低于技能、技能等级或模组要求时，标明原因并停用该份试排 | 区分未声明和显式 -1。核心可能兼容旧技能或跳过未知干员，Web 只提示，不改文件、请求或授权 |
| [自动编队追加名额](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Miscellaneous/BattleFormationTask.cpp#L155-L209) | 逐份估算 12 个自有位，区分助战补缺与额外借人。按输入顺序跳过同名干员，候选组不确定时给出人数范围 | 按作业声明估算，不判断实际持有和关卡限制。原名单、技能、执行确认与授权保持不变 |
| [监控帧率](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs#L2724-L2792) | 连续三帧超时后临时降帧，负载缓解后逐步恢复。页面显示实收帧率、目标和临时上限 | 保留 Web 每连接串行截图和 1 至 30 FPS 限制。原版可并行抓图，Web 不增加并发，不改游戏帧率或保存的目标 |
| [资源关、周计划和活动](user-guide.md#理智作战与剩余理智) | 27 个明确编号与同系列日历共用开放判断。七天预览和库存保持也遵守轮休。当期 SideStory 支持有导航依据的一期普通关 | 编辑器新填简称选最高可代理关，旧档和 API 保留固定编号。不会因同前缀放行已过期活动 |
| [练度与编队](user-guide.md#浏览干员识别结果) | 一图流手动令牌只用于当次读取，队列可选主机凭据。按配置保存练度，支持只读试排及核心辅助编队。指定职业时按本区服干员 ID 匹配 | 辅助默认关，普通作业确认时绑定配置、练度与作业内容。旧核心、练度变更或预检失败时不启动 |
| [练度导出与公招](user-guide.md#浏览干员识别结果) | 一图流记录支持搜索、筛选及跨页导出 CSV 和 Markdown。公招识别和离线计算可单独选用本次同步的潜能 | 未收录按未知显示，不和游戏识别记录拼接。试排和助战建议排除超出已核实形态技能数量的候选 |
| [任务排查](user-guide.md#本轮摘要) | 本轮摘要可显示当前配置里匹配的自定义名称。截图测速接受 ADB 和 Linux 控制器的 0 ms 成功样本 | 任务名称不写入战报。重启后或任务不再匹配时只显示原类型 |
| [触控兼容](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Configuration/Converter/Specific/TouchModeMigrationConverter.cs) | 两种 Web ADB 预设都按原版普通连接处理，旧 MaaFwAdb 实验模式映射为 Minitouch。开始唤醒与连接设置切换 ADB Input 前均会提示 | 读取旧配置不会批量改写文件，保留显式 MaaTouch 和 ADB Input。仅改变截图入口时不改变触控选择 |
| [悖论模拟](#悖论模拟) | 核对目标干员、职业和预计技能。旧资源按完整代号推测 | 目标核对结果变化时旧确认失效。无法确认时明确提示，不修改作业 |
| [暂停部署](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Controller/MinitouchController.cpp#L170-L179) | 运行设置、连接设置和开始唤醒按当前触控方式提示暂停部署能力。单改划火柴模式时保留其他连接和唤醒字段 | ADB Input 下保留旧值，允许关闭。Minitouch 依赖按键命令，MaaTouch 使用内置通道，未验证设备响应 |
| [红票商店](user-guide.md#红票商店) | 可独立兑换模组数据块 | 沿用手动授权，独立操作不代替月度兑换回执 |
| [提前通知与附带日志](user-guide.md#订阅日报与异常提醒) | 定时前按分钟提醒。可按时间和正则筛选附带日志，预览只返回条数 | 不补发错过的提醒，预览不触发外部推送 |
| [无进展提醒](user-guide.md#订阅日报与异常提醒) | 参考原版 `RunningState.StallTimer_Elapsed`，可单独关闭或设置首次提醒和重复间隔。Web 依据步骤、房间和结算等进度观察计时 | 旧配置仍按任务和历史耗时自动判断，每轮最多一次。重复需手动开启。保留异常通知、摘要和任务超时规则 |
| [运行中调整](user-guide.md#本轮摘要) | 可下调符合条件的本次普通作战上限 | 手动确认后仅降低上限，不能追加授权或改动原配置 |
| [单次时限](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/ViewModels/UI/TaskQueueViewModel.cs#L941-L1025) | 手动队列可以限制本次运行时长。首项启动后计时，跨步骤不重置，到点支持等待肉鸽当前战斗 | 预览绑定时长与后置选项。到点动作需要明确勾选，保留全局超时和消费确认 |
| [配置时限](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/Configuration/Single/Settings/RuntimeSettings.cs#L62-L72) | 运行设置支持每轮限时，初值 240 分钟。手动覆盖独立生效一次，定时快照比较分钟数与到点动作 | 桌面端到点动作默认开。Web 涉及主机命令和容器，默认关，单次覆盖不继承授权。旧配置、模板、独立工具不自动启用 |
| [推理设备与 OCR](user-guide.md#推理设备与-ocr-自检) | Linux 检测设备，独立进程验证内置样例。区分 GPU 失效和内存不足，保留失败原因 | GPU 失效须重启服务后复核。OCR 自检不连接游戏，不保存推理参数 |
| [交互教程](user-guide.md#交互教程) | 12 个离线练习，支持按难度与进度筛选。含完成奖励、徽章和三种互动背景 | 筛选保留当前作答，下一题只从符合条件的练习中选。进度保留在当前浏览器，不操作真实任务 |

### 仍需验证或有意保留的差异

- [官方桌面端的黑流树海标注](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/RoguelikeTaskUserControlModel.cs#L411-L412) 仍将官服和 B 服以外的客户端标为未适配。韩服仅提供实验性入口，实机仍需核对地图导航、奖励与结束回执。其他未适配区服继续拦截。
- 核心根据实际游戏界面和可代理状态选关，Web 无法预先确认最终层数。试排只核对已有字段，未模拟游戏助战列表、实际借人或全部编队限制。
- 定时启动容器和完成后自定义命令各有启用开关。停用后置命令存为「无动作」并保留内容和超时。旧配置中已启用的命令保持启用。沿用宿主机命令策略，不扩展到任意脚本、Windows 专用连接与系统管理。
- [原版更新数据](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/UserDataUpdateTaskUserControlModel.cs) 支持队列内请求一图流。Web 可选同一身份的 Linux 主机凭据自动读取，仓库单独判断周期。仅同步练度时跳过容器启动和后置动作。游戏识别仍为默认来源，可按周期引用完整同步记录免扫。自动同步不生成游戏识别回执。

## 既有能力与历史核对点（2026-12-29，MaaCore v6.23.5）

本文区分原生任务、Web 编排和离线验证。对照材料为本地 v6.23.5 的部分 C++ 源码、集成协议和任务资源，辅以 v6.23.4 WPF 快照、单独的卫戍协议模型及分服公招数据。**没有**用完整 v6.23.5 WPF 或真实核心跑通所有入口。下表的「已接入」指代码路径存在，不代表实机或外部服务验收通过。最初四阶段见[晨间报告](overnight-report.md)，后续框架测试、上游核对点和每批验证见[开发记录](development-track.md)。

| 能力 | 当前实现及证据入口 | 仍有差距 / 使用限制 |
|---|---|---|
| 作战开始日志 | 按 v6.23.5 的 FightTimesTaskPlugin、MedicineCounterTaskPlugin 和 dev-v2 的 AsstProxy 区分开战计划、临期药和源石确认，按同一 Fight 任务隔离 | 只展示核心提供的数据。计划不计入掉落或通关，源石确认不证明扣款，药品库存未实机验收 |
| 初始模板与兼容 | `app/default_profiles.py`、`app/capabilities.py`、`web/tasks/` 共用或对齐新建默认值；保留原任务顺序、隐藏项及显式旧值 | 旧档不会自动变安全。旧配置中的源石、上报、命令和定时必须自行复查 |
| 配置管理与计划 | 多端版本保护、中文显示名、另存、脱敏模板预览和只新建导入；手动队列范围与一次性参数、固定或跟随定时、快照变更对照、具体单次日期、重启复核 | 模板只迁移白名单、全部停用，不是完整备份。手动副本只在本页有效；固定定时不冻结库存和外部资源。已测进程内 API，实际部署与原生行为待验 |
| 定时与执行 | `app/scheduler.py`、`runner.py`：星期、单次、持久去重、派发历史、强启等待停止；作业、工具、远控和主任务共用占用 | 单进程；不补跑。定时采用主机本地时钟，区别于区服游戏日。历史是派发结果，不是关卡战报 |
| [定时登录恢复](user-guide.md#定时任务遇到登录认证失效) | **Web 编排**：核对 `OfflineConfirm` 或疑似退回标题页时的双帧证据、操作轨迹和排空；在原连接追加一次最小 `StartUp`，只重试受阻项。摘要与历史按同轮步骤显示恢复进度，支持筛选 | 首项唤醒已成功且未指定账号；已操作、结果冲突、再次掉线、断连或需要人工验证时不重放。v6.23.3 实机验过基建入口弹窗恢复；无弹窗路径为离线回放，v6.23.5 实机待验。战报不区分两种触发方式 |
| [未来七天](user-guide.md#预览未来七天) | **Web 编排**：`app/schedule_policy.py` 共用分钟裁决，`app/schedule_forecast.py` 按候选时刻及启动等待后核对来源、周计划、班次、限次、风险与消耗；不新增核心参数 | 最多预览 128 个启用项。主机时钟重复或跳过时不猜测时间点。不累加未来回执，不预测设备是否就绪、运行时长或真实消耗 |
| 访问与高风险操作 | `app/access.py`、`run_safety.py`、`host_commands.py`：可选 Bearer/同源会话、WS 鉴权、执行前确认、宿主命令限制 | 未设令牌不鉴权；不是账号体系。只识别已知任务风险，不能把任意自定义资源当作安全沙箱 |
| [自定义任务](user-guide.md#自定义任务) | 对照 [v6.24.0 CustomTask](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/4504d730df223725be888a4b1e87ae63161a2409/src/MaaCore/Task/Interface/CustomTask.cpp)，匹配首项或按顺序执行。队列和工具共用版本检查，保留重复项 | 顺序模式需要 MaaCore v6.24.0 或以上。无法确认时不下发 |
| [黄票商店](user-guide.md#黄票商店) | 对照 [v6.24.0 工具箱](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/4504d730df223725be888a4b1e87ae63161a2409/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs)，合并寻访凭证和模组数据块入口，两项都选时按此顺序执行 | 仅手动确认，选择不保存。模组数据块要求 v6.24.0 核心和对应资源 |
| [月度兑换](user-guide.md#月度兑换) | 对照 [v6.24.0 AwardTask](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/4504d730df223725be888a4b1e87ae63161a2409/src/MaaCore/Task/Interface/AwardTask.cpp) 支持绿票、黄票、红票六项选择，按商店完成节点和区服游戏月跳过相同目标，可临时跳过或清除 | 需要 v6.24.0 核心和对应资源。仅限手动确认，余额不足或缺少商店回执时提示复核 |
| 游戏内资源包 | **Web 扩展**：`app/game_update.py` 叠加 `StartUp@StartUpThemes` 识别分支，`runner.py` 将首项唤醒单独等待；不向 Core 传虚构参数 | 仅官服/B 服、默认关；只识别指定的中文强制弹框。模拟过资源拼装、关闭和切服；原生 DSL、字体与坐标、下载、回到主页仍待真机验证 |
| 理智作战 | [官方 dev-v2 的作战设置](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/FightTaskUserControlModel.cs) 对照。按任务隐藏倍率和未开放关卡，兼容 `DrGrandet`。保留 6/10 倍、周计划、候选、多掉落与两种临期药 | 切换筛选保留备选和周计划。依赖本地资源日历，空日跳过，`[""]` 指当前/上次。繁中服或缺少可信新标志时上限为 6 |
| 复刻与战报 | 对照 `SideStoryReopenTask.cpp`；支持 `SSReopen-` 加两字母，回执去重、支持多位关号。连续代理有手动风险提示 | 不是固定只打若干关；缺关卡数据时的推断有边界，不保证任何活动均可用 |
| [七天选关与临期药](user-guide.md#理智作战与剩余理智) | `app/fight_plan.py` 使用队列编译逻辑，在同一区服时刻试算本任务七天的关卡与临期药天数。高级设置可打开或新增独立的剩余理智任务 | 仅按本地资源预览。已知过期活动需手动逐项确认重置，不修改周计划。新增剩余理智任务默认停用且候选为空 |
| 基建与信用 | `app/infrast_plans.py`、`execution_ledger.py`：自定义 `mode=10000` 可固定、按成功轮换或按本地时段；支持[内嵌排班草稿与冲突检查](user-guide.md#可视化编辑排班)、[房间耗时对照](user-guide.md#基建耗时与换班信号)。信用战斗、访问分别识别成功事件。当前关冲突取消 OF-1 | 不生成最优排班；选择主机资源时只接受 `resource/custom_infrast` 下相对路径。时段左闭右开，可跨午夜，重叠或落空拒绝。确认信号不保证换人成功 |
| 每日与进展 | **Web 统计**：[按游戏日看执行与结算](user-guide.md#每日总览)，分别对照同名派发和当前身份的实际运行；[订阅匿名摘要](user-guide.md#订阅日报与异常提醒) | 依赖留存的回执和主机时钟。观测到静默不等于卡死；不推断漏跑、不自动补发或补跑，不保证渠道送达 |
| [理智与材料规划](user-guide.md#理智规划与分时预算) | **Web 试算**：手填余额、分段预算、按清单顺序分配库存，结合本地日历和已核实的结算样本给出关卡建议 | 不读实时理智，不推算合成，不自动改队列。不保证关卡开放、掉率或完成时间 |
| 卫戍协议 | `StrongholdProtocolTask.cpp`、`app/tool_tasks.py`：独立 `StrongholdProtocol`，徽章 `Regulation` 目标 3/6，分数模式只下发 `mode` | 不是 `Custom`；不假定活动开放，不扩展到未知赛季 |
| 公招与仓库 | `app/recruit_calc.py` 使用本地分服数据计算 1–3 标签组合；`app/tools_state.py` 文件锁、原子合并，仓库按身份保存最新和上次有效快照，浏览器不能覆盖可信快照 | 计算不是招募模拟概率，也不替代 OCR；池随本地资源版本变化。旧无身份记录不混入差异；未验证账号、重复或过期回执不推进快照 |
| 队列、通知和远控 | `app/maa_adapter.py` 核验本次任务 ID 和队列终态；混合结果发 `completed_with_errors`，沿用完成开关。保留 8 个专用渠道、Webhook 及可选出站远控 | 未联网实发；不允许远控代签需确认的动作。非完整回调不能据此宣称混合完成 |
| 界面 | 桌面居中/铺满继续可用；窄屏适配、可滚动表单与触控目标。`tests/browser_smoke.cjs` 以本地响应检查八种视口，包含定时冲突筛选、详情对照和返回 | 仅测试 Chromium 桌面无头渲染；真机软键盘、iOS 安全区、触控手势和其他引擎需另验 |
| 更新与灾备 | `app/update_service.py`、`core_rollback.py`、`backup.py`：后台维护独占、静态预检、上次本机快照、停服导入导出 | 不提供签名或 ABI 保证、跨文件断电事务、Windows 外部更新器回滚或全量数据镜像。还原后定时全部关闭 |
| Web 自身维护 | [手动和自动检查](user-guide.md#检查-web-版本)、[托管安装及失败回滚](web-update.md)、[停服检查点](user-guide.md#web-更新前检查点与回退)、[本地构建](web-build.md)及[候选演练](user-guide.md#web-候选预检与回退演练) | 托管安装只接受同主次版本的标准发行附件，自动安装需要本机单次预授权。回退只换程序，不覆盖账本。文件锁不锁设备，HTTP 健康检查不验证游戏兼容性 |

### 作战周计划

对照[桌面端按星期启用作战](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/FightTaskUserControlModel.cs#L1776-L1780)，周计划可逐日选择跟随常规候选。Web 使用周一为 0 的区服游戏日，保留每日固定列表和空列表跳过的含义。跟随日单独存为 `"@regular"`，只在 Web 选关时解析。七天试算、手动复刻限制、信用作战保护和共享模板均识别该标记。

### 作战结算统计

对照 [dev-v2 作战报告](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UI/DailyReportDialogViewModel.cs) 补齐年报、不分期汇总、周期定位和前后翻页。沿用服务端按区服计算的游戏日，支持自定义日期、关卡和导出。统计限当前配置下留存的结算记录，未补算缺失历史。

按材料 ID 拆分关卡来源，新增掉落清单轮次计数。空清单可计入场次，缺少清单、旧记录或结算待核时不估算产出效率。此计数仅供报表使用，不改变库存确认或任务判断。

养成材料排名对照 [DailyReportRankRowViewModel](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/Items/DailyReportRankRowViewModel.cs)。同一关卡至少有五段记录时按段间掉率波动估算 95% 区间，否则使用泊松近似。只比较当前区服资源明确标为 `MATERIAL` 的物品。Web 历史为留存的结算段，不能与桌面端本地记录合并。

作战趋势支持区服小时、日、月、季度和长跨度等分。理智图叠加药剂和源石折线，缺少记录或未知时断开。小时图使用整段首次结算时间，无法核对区服游戏日的段只留在汇总中。

年度热力图按周一到周日排列，按有效正值的四分位着色，可在理智和所选材料之间切换。点击已留存的游戏日可进入日报并原路返回。Web 可同时筛选多年的数据，需选定具体年份查看热力图。

日视图新增逐段结算，按区服首次结算时间排列；更长周期按关卡已知理智小计排序并汇总掉落。明细可翻页、按物品 ID 跳到来源和趋势。此处只读筛选内的留存记录，不将每段时间或任务标识附到汇总导出。

对照 [DailyReportDropItemViewModel](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/Items/DailyReportDropItemViewModel.cs) 补充每行掉率和单件理智。养成材料可从明细直接跳到历史排名，突出来源关卡、名次及误差。理智为零或不全时不显示每件消耗。

对照 [DailyReportCollector](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/Helper/DailyReportCollector.cs) 记录完整任务链的起止时间，按有计时的实际轮次计算平均耗时。Web 按首次结算划分游戏日，暂不对中断、待核或拆分成多段的任务链估算时长。

图表折叠偏好由当前浏览器保存。由明细跳转时临时展开，不覆盖已保存的偏好，不写入配置或账本。

报告明细可在关卡与材料视图间切换。材料卡片按当前区服物品排序号排列，按关卡累计来源数量，支持点选联动趋势。缺少排序号时按 ID 排在末尾，导出保留按数量排列的兼容格式。

### 第三方上报对齐（早期参数支持，实际转发见页首）

对照 [dev-v2 第三方服务设置](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/Settings/ThirdPartyServiceSettingsUserControlModel.cs) 和 [公招任务](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/RecruitTaskUserControlModel.cs)，Web 支持在当前配置中批量修改作战与公招的上报开关和 ID。保留单项差异，关闭服务时不下发 ID。批量操作只影响当前已有任务，不覆盖之后新加的任务。尚未接入一图流干员数据 OpenAPI，本轮仅做离线参数验证。

### 肉鸽进度与结算

Web 已支持按场等待停止。对照 `RoguelikeBattleTaskPlugin.cpp` 和 `TaskQueueViewModel.WaitAndStop`，以同一任务的 `StageInfo` 与 `RoguelikeCombatEnd` 作为战斗边界。开启 `delay_abort` 后单独下发肉鸽，等待操作绑定运行编号和当场凭据，最长 600 秒。立即停止、任务超时和强制切换仍可介入。此开关只由 Web 读取。

对照 `TaskQueueViewModel.StopManuallyAsync`，Web 主队列的自定义后置命令增加手动停止规则。新选命令默认跳过，旧命令保留原有立即停止规则，战斗后停止需另行开启。脚本仍受宿主机命令白名单、执行保护与队列限制约束。自动战斗与工具页不继承主队列的命令。

萨米按核心回报的 prev → cur 展示坍缩范式变化，另有下一层密文板预见。界园的常乐目标、八类节点、通宝识别失败与交换意向分开提示。月度小队与深入调查只按专用回调提示全部完成。均为日志展示，未据此改变任务队列。

黑流树海对照 [dev-v2 的肉鸽回调处理](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/RoguelikeTaskUserControlModel.cs) 和 [策略资源](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/resource/roguelike/BlackFlow/strategy.json)。已核对 11 种策略、39 个节点代码、39 个阶段目标、34 种策略结果与 30 种结束原因。日志优先显示核心提供的节点名，缺失时按节点代码显示中文。策略未成功和状态待核对会单独标明。未知代码使用概括提示。不会据此改动路线、重试交易、判断整队成功或解除区服限制。

按 dev-v2 的 RoguelikeTaskUserControlModel 和 v6.23.5 的投资、事件、结算插件显示探索、节点、事件选项和选择依据、投资上限与结算明细。以本次追加的任务编号确定主题难度上限。日志依赖核心识别，缺少结算回调时不会从战斗成功推算通关。未同步桌面成就。

### 普通作业候选组试排

普通作业、悖论与保全核对共用动作检查。按 dev-v2 与 v6.23.5 的 CopilotConfig 识别 75 种写法，提示未知类型、旧超时字段冲突、坐标优先级和计时条件问题。步骤按声明顺序定位，未模拟战斗状态或核实动作能否执行。

日志按 v6.23.5 的 BattleHelper 与 BattleProcessTask 把可重置计时器显示为毫秒，补齐十五种动作提示。编队回调按组保留候选失败原因。可解析核心预匹配、预检文件和助战建议。使用 v6.24.0 及以上核心时可另行勾选一图流辅助编队。

识别快照支持按持有情况试排。一图流练度试排还会尝试用高练度助战替换自有同名干员，并重新分配其他组。仅在还有一个位置未确认时列出可行方案。缺少指定技能槽、属性未知或职业形态有歧义时不会据此判定达标。试排保留同名限占一位的约束，不验证实际助战可用性。

对照 [dev-v2 的干员编队匹配](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Config/Miscellaneous/OperBoxDataConfig.cpp) 和 [作业协议](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/docs/zh-cn/protocol/copilot-schema.md)。试排按作业原要求核对，包含潜能和模组等级。核心的预检条件、候选顺序和实际选人可能不同。仅在单独启用一图流辅助编队且核对通过后，Web 才会在追加任务时向核心传入临时 `operbox_data_path`。试排不会改变借助战设置。

### 悖论模拟

按 [BattleDataConfig 的关卡映射](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Config/Miscellaneous/BattleDataConfig.cpp#L154-L185) 与 [ParadoxRecognitionTask 的选人和技能逻辑](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/88e654690eace45535588fba9efd904277d7384a/src/MaaCore/Task/Miscellaneous/ParadoxRecognitionTask.cpp) 核对。按本地资源和区服判定，优先使用 `handbookStageId`，没有映射再按完整代号推测。映射歧义、干员未在本区服开放或技能声明冲突时不猜测对应字段。Web 不验证实际关卡解锁及游戏内识别。

### 追加干员与作业版本

对照 [桌面端追加干员编辑器](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UI/CopilotViewModel.cs) 与 [核心的追加干员参数](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaCore/Task/Interface/CopilotTask.cpp)，Web 支持逐行切换技能、删除和批量文本输入。核心此处只读取姓名与技能，未开放追加干员的模组下发。解析和核对时也会比较作业声明的最低版本与页面已读取的核心版本。提示只供参考，切换核心后需要刷新。

### 多作业难度

对照 [桌面端导入逻辑](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UI/CopilotViewModel.cs) 和 [作业难度声明](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/docs/zh-cn/protocol/copilot-schema.md)，普通列表可按文件声明导入普通、突袭或两个难度。为避免额外消耗，按声明导入须单次勾选。核对页显示冲突，传给核心的 `is_raid` 始终取自列表。悖论与保全不展开难度。

### 作业站代码与作业集

对照 [桌面端代码识别](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UI/CopilotViewModel.cs)、[作业集数据模型](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Helper/CopilotHelper.cs) 和 [站点地址](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Constants/MaaUrls.cs)，支持 `prts://123` 单作业和 `prts://s123`、`s123` 作业集。作业集仅在普通列表中导入，先预览再逐项加载。编号限 1–9 位正整数，清单最多 64 项。已模拟检查中止、顺序、过期响应和部分失败，未调用真实作业站。

### 仓库查看

对照 [UpdateDepotFromDrops](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs) 支持查看扫描后的有效作战掉落，排除家具、碳、经验及非数字物品。Web 以配置身份、扫描编号、同步时间和物品基准核对账本，只对原扫描已列出的物品展示增量。此视图不改写仓库历史或派发依据。

仓库进度日志区分扫描中、完整回执和空结果。兼容桌面端读取的旧版 ArkPlanner 内嵌清单，仅供日志查看。执行库存仍要求正常的 DepotInfo 数据和同一任务的成功终态，拒绝重复 ID、越界、混合坏行和非整数数量。

对照 dev-v2 工具箱 DepotResultDate.CompareTo 按资源排序号排列，再按 ID 排序。支持按名称、ID、养成材料和库存数量查找。保留核心识别顺序可选，不把未识别的物品补成零。

### 干员识别与同名形态

对照 `OperBoxAvatarMode` 与 `OperAvatarHelper`，干员识别可切换头像卡片，未拥有的干员头像降饱和显示。按当前区服唯一 ID 和识别原名匹配，只读本机 `resource/template/avatar` 的 PNG。列表继续按 40 人分页，列数随可用宽度变化。图片不随 Web 发行，缺图保留文字。

参照[桌面端培养计划卡片](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/Views/UserControl/TaskQueue/OperProgressTaskUserControl.xaml#L161-L182)，Web 支持单项展开和全部折叠。折叠状态仅在当前表单有效，收起的行仍参与重复检查、导出和保存。

培养候选按[桌面端 OperatorNames](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/OperProgressTaskUserControlModel.cs#L91-L102)读取目录星级和本地化显示名，排除桌面端暂未开放的三个形态 ID。Web 另支持形态 ID 搜索。旧目录没有编号时保留原候选，不按名字猜测形态。

培养对照按[桌面端 FindOper](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/OperProgressTaskUserControlModel.cs#L209-L227)的名称和职业定位干员，再核对当前客户端目录与已确认记录中的形态 ID。缺失形态不借用同名记录。没有 ID 的旧目录仍仅支持无歧义的名称对照。

公招候选排序对照桌面端 UpdateRecruitResult，同星时只对保底四星以上组合和一星候选参考潜能。Web 保留全组潜能标注和关注功能，缺失或重复的干员编号不会当作未拥有。

本地文件查看支持按练度和拥有状态筛选，并可跨页搜索。只根据文件中实际给出的技能等级、专精等级和模组等级筛选，不根据星级推定练度。

本地文件可按桌面端的七列基础格式或十列练度格式转为 CSV 和 Markdown。导出内容取自文件内匹配的全部页，不混入当前配置的识别结果或账户字段。

本地 JSON 查看器按 [桌面端 OperBoxData](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/Models/OperBoxData.cs) 支持干员、技能、模组字段。只读导出数组，不接入一图流账号，不用文件替换核心识别结果。

识别名单可按桌面端 SortOperBoxList 排序，保留原始顺序选项。先对全部匹配结果排序再分页，不重排已保存的快照。未拥有名单不使用等级、精英阶段和潜能。

对照 [dev-v2 工具箱的职业查询](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs)，Web 用当前区服的干员 ID 和原名补齐职业显示、职业筛选及多语言别名搜索。展示信息不回写快照，不作为培养任务的职业判据。

[稳定版 v6.23.5](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Miscellaneous/OperBoxRecognitionTask.cpp) 和 [dev-v2](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaCore/Task/Miscellaneous/OperBoxRecognitionTask.cpp) 都按名称标记总表的拥有状态。对照 [桌面端工具箱](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs)，Web 使用实际识别到的形态 ID，允许总表额外标记同名形态。仍拒绝缺失原 ID、名称不符或无对应识别记录的其他干员。名单支持分页、搜索和星级筛选，未引入一图流练度同步。

### 工具箱导出

对照 [官方工具箱导出选项](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs) 和 [干员字段定义](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Models/OperBoxData.cs)，Web 增加干员名单和库存的 CSV、Markdown 下载，以及干员 JSON 下载与复制。按本次快照导出，不根据资源表推断遗漏的角色，缺失练度留空。未包含一图流的技能与模组扩展字段。

### 生息演算的策略与组装

对照 [v6.23.5 的任务入口](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Interface/ReclamationTask.cpp)、[dev-v2 的组装插件](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaCore/Task/Reclamation/ReclamationCraftTaskPlugin.cpp) 和 [桌面端表单](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/Toolbox/ReclamationUserControlModel.cs)，支持按顺序组装多种支援道具。原生 `mode`、`tools_to_craft`、`num_craft_batches` 优先于旧表单字段，保留空数组和零轮。Web 切回沙洲遗闻时选择有存档并关闭购买，显式清空道具后不自动补入荧光棒。预览显示无存档风险及有效的购买开关，未接入游戏内存档、材料与组装进度识别。

### 更换主题的候选列表

对照 [桌面端编辑和跳过空列表的逻辑](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/SwitchThemeTaskUserControlModel.cs) 以及 [v6.23.5](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Interface/SwitchThemeTask.cpp) 和 [dev-v2 核心](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaCore/Task/Interface/SwitchThemeTask.cpp)，Web 支持逐项编辑、批量粘贴与空候选跳过。重复项会影响抽取概率。预览只显示数量和选择规则，主题是否已解锁及识别结果仍以游戏内状态和核心回执为准。

### 更新数据的独立周期

对照[桌面端的未勾选和周期未到提示](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/UserDataUpdateTaskUserControlModel.cs#L96-L109)，使用执行账本时，预览和日志按仓库、干员箱分别说明跳过原因及下个周期的区服时间。整队无需连接和前序识别成功后跳过都会记录。

对照 [dev-v2 的 UserDataUpdate](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/UserDataUpdateTaskUserControlModel.cs)，Web 按身份分别记录仓库、干员箱成功日期，预览和派发复用同一周期判断。保留原有的仓库先行顺序和分服换日规则。没有分项日期时仍支持旧的整项成功记录，旧派发文件不导入。此行为依赖执行账本，未启用账本的旧运行方式仍按任务处理。未接入一图流在线同步。

### 干员培养计划粘贴与复制

[桌面端技能等级与专精联动](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/Items/OperProgressPlanItemViewModel.cs#L142-L159)会按编辑顺序清除专精或补到 7 级。Web 在草稿中提供两种调整，保留用户的确认步骤。技能等级「不指定」可以和专精共存。

培养目录按 [v6.23.5 DataHelper](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaWpfGui/Helper/DataHelper.cs#L453-L484) 和 [dev-v2 DataHelper](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/Helper/DataHelper.cs#L456-L487) 一致的 30 个编号排除临时角色。只在培养功能中过滤，其他功能仍能按原始资源查找。新增的临时编号需要随上游更新。

对照[桌面端 SkillCount](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/Items/OperProgressPlanItemViewModel.cs#L60-L84)，Web 从当前区服资源按形态解析技能数。表单、批量粘贴和后端编译共同检查不存在的技能，保留旧计划原值供修正。下发给核心的专精数组仍固定三个位置。

参照[桌面端按目标移除已达成项](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/OperProgressTaskUserControlModel.cs#L373-L407)，Web 在执行记录中按队列项预览并复制剩余培养计划。使用当前已保存配置的历史识别与回执，训练启动保留原目标。复制前按当前区服重新校验粘贴结果，原任务保持不变。

培养回执沿用桌面端的分项展示，补充中文职业、材料不足和训练室占用等说明。执行记录区分最新结果和历史等级，逐轮明细只读取对应轮次的动作。

[v6.23.5](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/OperProgress/OperProgressProcessTask.cpp#L605-L650) 与 [dev-v2](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaCore/Task/OperProgress/OperProgressProcessTask.cpp#L605-L650) 的专精 Completed 和 PrerequisiteTraining 都表示已启动操作。Web 单独保存训练启动级别，只用同名、同职业、同技能的 AlreadySatisfied 明细确认已达到的专精等级。不改写旧账本。

执行日志已对齐[桌面端培养明细与汇总](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/OperProgressTaskUserControlModel.cs#L349-L361)。按[核心操作计数](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/OperProgress/OperProgressProcessTask.cpp#L1298-L1308)展示成功、失败、跳过，忽略汇总中的干员数组。训练启动和前置专精单独提示。

对照 [dev-v2 桌面端 ParsePlan](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/OperProgressTaskUserControlModel.cs) 和 [v6.23.5 的核心参数校验](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Interface/OperProgressTask.cpp)，Web 支持粘贴 JSON 数组后预览、整体追加、复制计划。已过滤标记为不可用的译名，同名和重复目标须明确处理。Web 不会自动清理已完成行，也不会因粘贴而启用任务或豁免精二确认。

### 库存保持的目标列表

对照[桌面端 RefreshStageList](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/DepotMaintainTaskUserControlModel.cs#L733-L753)，Web 排除剿灭候选、列出轮换关卡、保留已过期的目标。日历按区服读取，手填代码缺少记录时不推断为已关闭。

对照[桌面端的计划排序和日志编号](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/DepotMaintainTaskUserControlModel.cs#L923-L1005)，执行日志保留原序号和材料名。Web 还区分仅执行首项时暂缓的目标，收到完整作战和掉落回执后才显示结果。

参考[桌面端 PlanInfo 和 PlanProgress](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/DepotMaintainTaskUserControlModel.cs#L598-L710)，库存保持试算成功后在折叠行显示达成率、库存和优先级。只显示已保存目标的版本化试算结果，缺少确认值时保留未知状态，不推算为零。

对照 [dev-v2 的 GetInventoryCountDisplay](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/DepotMaintainTaskUserControlModel.cs#L629-L675)，执行记录按库存保持开关展示芯片组原始量和折算增量。折算与队列试算使用相同的配方和已确认读数，旧响应缺少折算结果时只显示原库存。

参考 [桌面端 CollapseAll 与 ClearPlans](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/DepotMaintainTaskUserControlModel.cs)，支持逐项与批量折叠、确认后清空目标。折叠只改变当前页面的显示，不写入任务。折叠后的摘要显示配置目标和药石限制，实际库存仍以「按上次确认库存试算」读取的可信记录为准。

### 库存保持的常用预设

按照 [dev-v2 桌面端 PresetData](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/DepotMaintainTaskUserControlModel.cs) 接入 5 组常用预设，共 19 种材料。核对 [v6.23.5 Fight](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Interface/FightTask.cpp) 的整数掉落参数，库存保持与模板中的龙门币目标支持 500 万。沿用 Web 的同材料唯一规则，先预览再追加。已模拟验证现有库存抵扣、药石开关和场次上限，关卡掉落仍待实机验证。

### 活动库存预设

对照 [活动预设筛选](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/DepotMaintainTaskUserControlModel.cs) 和 [SideStoryActivity 字段](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Models/MaaApi/SideStoryActivity.cs)，新增只读接口 `GET /api/options/inventory-activities`。采用本地活动日历、分服物品目录和 Web 的单材料规则，每项默认 200。确认时重新检查，过期、切服、取消或掉落改变时不追加。没有联网更新资源，活动可用性仍取决于本机日历。

### 库存保持的活动临期药

对照[桌面端 RefreshActivityInfo](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/a85c5aff0b965341724b39dbf2c84fedd67fd639/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/FightTaskUserControlModel.cs#L1574-L1590)，理智作战和库存保持共用活动名称、结束时间、剩余天数和临期药条件提示。显示与执行使用同一套区服日历规则，试算时按查询时刻刷新。

对照 [dev-v2 桌面端 GetMedicineExpireDays](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/DepotMaintainTaskUserControlModel.cs) 与 [v6.23.5 的 Fight 参数](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Interface/FightTask.cpp)，库存保持沿用普通作战的区服活动日历。固定 2 天和活动期限独立开启，取较长者。试算、队列和派发均核对期限，逐目标派发只能在启动及计划上限内使用。旧档默认关闭活动开关，模板导入和仅用自然理智会关闭两项。已模拟跨日、活动结束和普通药石关闭的队列，未验证实机消耗。

### 自定义任务候选与高级参数

对照 [桌面端 FormattedTaskNames](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UserControl/TaskQueue/CustomTaskUserControlModel.cs)，常规编辑支持中英文分隔符、JSON 数组与实时预览。修复高级 JSON 编辑后参数未保存的问题，保留数组内的分隔符。[dev-v2 CustomTask](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaCore/Task/Interface/CustomTask.cpp) 增加了顺序模式，[v6.23.5](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Interface/CustomTask.cpp) 只支持候选匹配。Web 拦截不受支持的顺序模式和非字符串名称。实际节点能否识别仍由本机资源与核心判断。

### 今日关卡小提示

对照 [v6.24.0 资源关导航](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/4504d730df223725be888a4b1e87ae63161a2409/src/MaaCore/Task/Fight/StageNavigationTask.cpp) 和 [库存折算](https://github.com/MaaAssistantArknights/MaaAssistantArknights/commit/778dc3e3c63c56cdcff6477085557cea742df22d)，Web 支持五类资源关的最高可代理关、龙门币余额和作战记录经验小计。旧配置的无编号简称保留固定关卡语义，新选项用 `-AUTO` 区分，提交给核心时转换为无编号代码。库存只用同一身份的可信值。缺少部分作战记录时标明覆盖种数。真实解锁等级和代理许可仍以游戏内识别为准。

按照 [桌面端的 DropGroups 和活动库存展示](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Services/StageManager.cs)，提供只读 `GET /api/profiles/{name}/stage-tips`。读取前后核对配置版本和运行状态，只从当前身份的可信库存中展示今日关卡对应的材料、三卷技巧概要、芯片及成品。不会把库存写入全局选项。核对不会发起设备识别，也不会为查询版本而加载未加载的核心。

参照 [StageManager 的关卡开放与掉落提示](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Services/StageManager.cs) 和 [SideStoryActivity 的合成玉效率](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Models/MaaApi/SideStoryActivity.cs)。提示按单关时间覆盖活动时间，兼容旧的大小写字段。资源全开时列出全部常驻资源关，剿灭提醒仍按星期。合成玉效率支持小数或科学计数法，异常值不会产生普通材料推荐。最低版本仅作提示，未改动用户手填关卡。

### 基建排班的执行提示

对照 [桌面端设施分卡和训练室提示](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Main/AsstProxy.cs)、v6.23.5 的[房间跳过原因](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Infrast/InfrastAbstractTask.cpp)、[训练候选排除](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Infrast/InfrastTrainingTask.cpp)与[产品切换失败](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Infrast/InfrastProductionTask.cpp)。同一房间的原因追加到现有日志卡。未收到进房事件时单独显示相应设施，保留实际事件类型。干员名按核心回报显示，不向历史记录增加名单或伪造进房回执。

### 合成与升潜的执行日志

核对 [开发版桌面回调](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Main/AsstProxy.cs) 及 v6.23.5 的[加工站合成](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/MiniGame/MaterialSynthesisTaskPlugin.cpp)与[升潜检测](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/MiniGame/AutoRaisePotentialTaskPlugin.cpp)。这两个插件的实现与本次对照的开发分支相同。Web 显示递归合成、缺料和选人、停止原因及逐位升潜检查。保留早期通用合成事件，遇到异常数值显示警告。仅回放合成的回调数据，失败日志不主动取图。

### 像素画的转换与分组

参照 [dev-v2 PixelPaintHelper](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Helper/PixelPaintHelper.cs) 实现自动去边、格内采样、插画优先、不抖动、蛇形 Floyd–Steinberg、Atkinson 和白格过滤。预览保留白色，发给 [v6.23.5 绘制插件](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/MiniGame/PixelPaintTaskPlugin.cpp) 的每组坐标按行从左到右排列。旧接口仍接受布尔型 `dither`，未指定新选项时保留白色且不去边。旧版的抖动、采样与滤镜效果会改变，请重新预览。

对照 [工具箱的拖放与粘贴](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs) 和 [绘制回调](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Main/AsstProxy.cs)。Web 只响应导入区域内的主动粘贴，直接使用浏览器提供的图片文件或纯文本。字图使用浏览器字体绘制，笔画可能与桌面版有差异。日志用色块显示当前色号，文字保持主题默认颜色。未验证实机绘制。

取景使用去边后的坐标，先按比例选区，再应用裁剪、留白或拉伸。支持滚轮缩放、拖动、键盘、触屏和单独重置取景。缩放范围为 1–20 倍。浏览器在本地显示原图范围，调整时清空原绘制数据，用户再次点击转换才提交图片并核对返回的取景参数。旧版请求默认全图，去边后正好为 24×24 的位图始终逐格取色。

### 隐秘战线

按 dev-v2 的 ToolboxViewModel 限定五种结局、三种可选事件，保留原 Custom 任务名。根据 v6.23.5 的 SecretFrontTaskPlugin 展示分队和路线，按物资、情报、医疗逐阶段计算差额。仅使用手填数值离线预览，不自动识别进度或删除存档。旧入口与无效后缀的处理见[用户指南](user-guide.md#隐秘战线)。

### 小游戏分类与关联活动

按 [StageManager 常驻菜单](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Services/StageManager.cs) 和 [工具箱的专用入口分派](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs)，生息演算复用单任务预览，像素画、合成、升潜与诅咒藏品跳至各自的核对页面。活动接口拒绝将这些工具作为普通活动节点派发。[v6.23.5 诅咒藏品资源](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/resource/tasks/MiniGame/CursedRelic.json) 包含未命中后放弃并重试的流程，已加入确认提示。只测试页面跳转和请求参数。

对照 [StageManager 的活动解析与今日提示](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Services/StageManager.cs) 和 [桌面工具箱分组](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs)，保留 Web 旧版无日期条目，带时间的条目按区服本地日历筛选。支持分类、活动关联和最低核心版本，动态条目发起前复查配置身份与资源内容，核对后按 [v6.23.5 Custom](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Interface/CustomTask.cpp) 发送一个任务名。本地支持部分桌面名称和操作提示键，缺少已知名称和日历原文时以节点名代替。仍需游戏资源支持对应节点。

### 小游戏的配置偏好

对照 [MiniGame 单配置选项](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Configuration/Single/Settings/MiniGame.cs)，支持按配置保存活动商店和卫戍协议的设置。Web 采用显式保存，单独校验配置版本、识别身份与每组设置的版本。存入工具状态文件，备份时需包含该文件。普通识别结果写入不能覆盖偏好。只保存勾选项、输入文字和规程参数，不保存绘制素材、正在执行的任务或操作授权。

### 卫戍协议规程优先级

对照 [v6.23.5 的策略、结算和终止条件](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Stronghold/StrongholdProtocolTaskPlugin.cpp) 和 [桌面日志](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/Main/AsstProxy.cs)，按回调区分策略历史和本次胜场，保留尝试次数及未通关局数。缺少尝试次数时不推测，异常计数只作警告。界面实时提示局数限制，刷分模式隐藏角标参数。

参照 [桌面端 GetRegulationBadgeTip](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs) 和 [v6.23.5 的名单解析](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Config/StrongholdProtocol/StrongholdProtocolConfig.cpp)。刷角标时按资源加载顺序显示编队与购买优先级。基础名单整份替换，资源根目录的自定义名单只替换声明的字段。按照 [核心编队筛选](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Stronghold/StrongholdProtocolTaskPlugin.cpp) 排除替补与黑名单。预览只读，不保证当前活动或实机识别可用。

### 活动商店黑名单

对照 [dev-v2 的 StartEventShop](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/68922ff125cd1bde28e110e688c62e9c7154260f/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs) 和 [v6.23.5 CustomTask](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/v6.23.5/src/MaaCore/Task/Interface/CustomTask.cpp)。Web 按六个区服展示四种预设，先保留自填词再加入预设并去重。后端核对区服、识别身份和预览后，向 `SS@Store@Begin` 传递 `params.event_shop.blacklist`。仅在本地模拟验证参数与交互，未实测 OCR 与兑换。

### 关键接口变化

- `GET/POST/DELETE /api/access`：检查、登录、注销；启用鉴权时用 Bearer 或有效会话。高风险执行另有 HTTP 428 一次性挑战，不能靠保存配置永久批准。
- `GET /api/scheduler/history`：最近 50 条派发摘要。`POST /api/tools/run` 和 `POST /api/copilot/start` 显式指定的配置不存在或无效时拒绝，不改用其他配置。
- `GET /api/execution/daily`、`GET /api/notifications/preview`：按已保存版本与身份只读统计。后者不调用推送渠道，与会实际联网的 `POST /api/notifications/test` 不同。`PUT /api/notifications` 写入订阅需核对通知版本，绑定还需配置版本与身份。
- `POST /api/profiles/{name}/material-stock?stages=true`：按当前身份的材料 ID 集合核对库存和候选关卡，不传需求量、用途，不接受运行授权。执行中或待复核时拒绝。
- `POST /api/update/web/check`：显式确认才匿名访问固定 GitHub 发行列表，不共用核心更新源。检查点、构建、演练与回退只通过本地 CLI 提供。
- `GET /api/scheduler/forecast?revision=N`：主机本地滚动七天，只排已启用项，不读任务配置。`GET /api/scheduler/forecast/{index}?revision=N&at=…`：只核对服务端当前仍认可的候选，见[请求示例](user-guide.md#接口验证)。预览不会占用时间、执行命令或代签风险确认。
- `POST /api/tools/recruit/calculate`：传 `client_type`、`tags`、`nine_hours`。`GET/PUT /api/tools/state?profile_name=…` 按配置解析身份；新版 PUT 只合并公招和干员信息，旧无身份 API 保留原三键。
- `POST /api/update/core/rollback` 仅接受 `{"confirm":true}`，不允许传入恢复路径。更新与回滚均为后台动作，受理不代表成功；看 `GET /api/update/state` 和重启后版本。

仍不提供 Windows 托盘、系统窗口、原生模拟器 DLL 集成、全站多语言翻译、已停用的视频识别和底层调试接口。推理后端、设备兼容性、原生回调以及第三方通道须在授权环境单独验收。

<details>
<summary>历史记录：v0.3.0 / v6.22.0 基线与 2026-07-29 清单（保留用于追溯，不作为当前缺口）</summary>

## 2026-11-11，Web v0.3.0 / Core v6.22.0

已接入干员培养、后端库存保持、成功回调每日限次、分区服作战日报；补齐黑流树海/多开局、重启锚点、公招保留、基建组合与新设施、活动签到、资源限定代理倍率。
小工具已加入材料合成/升潜/诅咒藏品/像素画，活动列表从资源读取；通知支持八专用渠道及 Webhook，远控按官方出站协议提供固定白名单。
网页主题、背景、日期格式、资源干员名语言和进程级推理配置已接入，不能再归类为「Web 不适用」；全站翻译未引入。
不接 Windows 托盘/原生模拟器 DLL、系统窗口、已停用视频识别或底层调试接口。
验证为离线回归、两轮独立审查及隔离网页验收，不等同于真实游戏、GPU驱动或第三方服务联调。

**下文是 2026-07-29 的历史核对记录，不代表 v0.3.0 当前缺口；与上文冲突时以上文及现有代码为准。**

## 怎么读这份文档

- **结论只来自源码**：`MaaCore/Task/**/*.cpp` 决定某个参数到底会不会被消费；`MaaWpfGui/Models/AsstTasks/*.cs` 决定原版实际下发什么。
  原版 `docs/zh-cn/protocol/integration.md` 有过时之处（例如 Recruit `set_time` 的生效条件），不作为唯一依据。
- **界面上的「暂未接入」徽标**与本文档「暂未接入」清单一一对应。看到徽标就说明该控件确实不会生效，不是没做完的半成品。
- 当前项目的证据路径（2026-05 拆分后的目录结构）：
  - 后端：`app/mapper.py`、`app/maa_adapter.py`、`app/runner.py`、`app/api.py`、`app/capabilities.py`
  - 前端任务表单：`web/tasks/*.js`
  - 前端视图：`web/views/basement/**`、`web/views/copilot/index.js`、`web/views/tools/index.js`、`web/views/settings/**`

| 状态 | 含义 |
|---|---|
| 已覆盖 | 有 UI，且参数确实被 MaaCore 消费（已对照 C++ 源码确认）。 |
| 部分覆盖 | 主干可用，细项或体验有差距。 |
| 暂未接入 | 界面上有入口但明确不会生效，已打徽标标注。 |
| 未覆盖 | 没有入口。 |
| Web 不适用 | 桌面端/系统级能力，浏览器天然做不到。 |

## 总览

| 原版能力 | 当前状态 | 说明 |
|---|---|---|
| 主任务链 `StartUp/Fight/Recruit/Infrast/Mall/Award/Roguelike/Reclamation/Custom/CloseDown` | 已覆盖 | 常用参数已端到端打通，本轮修正了一批键名/类型错误 |
| `UserDataUpdate` | 已覆盖（展开实现） | MaaCore **没有**该任务类型；mapper 按原版做法展开成 `Depot` + `OperBox` |
| `Copilot` / `SSSCopilot` / `ParadoxCopilot` | 已覆盖 | 含神秘代码下载、作业预览、多作业列表、本地文件上传 |
| `Depot` / `OperBox` / 公招识别 | 已覆盖 | 回调解析已按 MaaCore 真实字段重写，结果落盘 `data/tools_state.json` |
| `Gacha` / `MiniGame` | 部分覆盖 | 常驻功能和分服动态活动共用菜单。限时条目从本地日历加载，启动前复核。卫戍协议等使用独立任务 |
| `SingleStep` / `VideoRecognition` | 未覆盖 | 无 UI / API / mapper 白名单 |
| 连接与实例选项 | 部分覆盖 | TouchMode/DeploymentWithPause/AdbLite/KillAdbOnExit/ClientType/ADB 重启均已实现。连接设置提供「通用ADB」和由宿主机配置的「快速ADB」。按 dev-v2 的 AsstProxy 与 v6.23.5 连接回调提示重连、错误和帧率异常。截图测试按连接展示测速和滚动统计，取决于核心回报，仅离线回放验证 |
| 定时执行 / 后置动作 | 已覆盖 | 8 个槽位 + `run_command` 后置命令（`docker stop redroid` 场景） |
| 外部通知 | 部分覆盖 | 通用 Webhook（POST/PUT + 自定义头）已实现；SMTP/ServerChan/Bark 等专用渠道未接入 |
| 远程控制协议 | 已接入 | 出站轮询、即时和顺序指令、任务去重、汇报与重试，详见页首 |
| 更新 | 部分覆盖 | 核心与资源更新可用；Mirror酱 CDK、更新渠道已接入配置 |
| 界面/背景/热键/托盘/成就 | Web 不适用 / 暂未接入 | 详见下方清单 |

## 本轮（2026-07-29）修正的参数契约问题

这些都属于「界面上有、以前也保存了，但 MaaCore 根本不消费或直接拒绝」的情况，**修之前任务会白跑**：

| 项 | 以前 | 现在 | 依据 |
|---|---|---|---|
| 肉鸽策略 → `mode` | 刷开局=2、刷月度小队=3（MaaCore 已移除的值），`AsstAppendTask` 返回 0，任务被静默丢弃 | 刷等级 0 / 刷源石锭 1 / 刷开局 4 / 刷坍缩范式 5 / 刷月度小队 6 / 刷深入调查 7 / 刷常乐节点 20001 | `Task/Roguelike/RoguelikeConfig.h` 的 `RoguelikeMode` 与 `is_valid_mode` |
| `append_task` 返回值 | 不检查，返回 0 也当成功 | 返回 0 即抛错，把 MaaCore 的拒绝暴露到日志 | `Assistant.cpp::append_task` 未知类型/校验失败 `return 0` |
| `start_with_seed` | 布尔 + 另一个 `seed` 字段 | 直接下发种子字符串（留空即不启用），不存在 `seed` 键 | `RoguelikeInputSeedTaskPlugin::load_params` |
| 萨米密文板 | `first_floor_foldartal` 传布尔、列表键写成 `first_floor_foldartals` | 前者传期望板名字符串，后者正名为 `start_foldartal_list` | `RoguelikeConfig.cpp:31`、`Task/Interface/RoguelikeTask.cpp:171` |
| 凹开局奖励 | 中文词组成的字典（一个都命中不了） | 固定英文键 `hot_water/shield/ingot/hope/random` + 主题专属 `key/dice/ideas/ticket` | `RoguelikeCustomStartTaskPlugin.cpp:84-100` |
| 开局职业组 | 「稳扎稳打（重装、术师、狙击）」整串下发，OCR 永远匹配不上 | 截成短名「稳扎稳打」 | `RoguelikeSettingsUserControlModel.cs:141-154` 的 Value |
| 凹精二直升 | 任何模式都下发，非 mode=4 时 MaaCore **拒绝整个任务** | 仅 mode=4 时下发，且 `only_` 依赖 `start_` | `RoguelikeConfig.cpp:35-43` |
| 常乐节点目标 | 布尔；且 mode=20001 下不下发会让任务被拒 | mode=20001 时无条件下发 1~3 的整数 | `RoguelikeConfig.cpp:107-112` |
| 最大投资次数 | 0 原样下发 = 一次都不投（提示却写「0=不限制」） | 0 时不下发该键 = `INT_MAX` | `RoguelikeInvestTaskPlugin.cpp:31` |
| 公招 `force_refresh` | 跟随「自动刷新 3 星」，无法单独设置；文案还挂在 `skip_robot` 上 | 独立开关；`skip_robot` 文案改回「不选择 1 星（小车）词条」 | `RecruitTask.cpp:47-54` |
| 公招 `select` / `confirm` | select 含 3 星；`reserve_level_1` 是空操作 | select 只含 4/5/6；`skip_robot` 时 confirm 追加 1（与原版 `NotChooseLevel1` 一致） | `RecruitSettingsUserControlModel.cs:288-308` |
| 过期理智药 | 同时下发 `medicine_expire_days` 与已废弃的 `expiring_medicine` | 只发 `medicine_expire_days`（原版亦然） | `FightTask.cpp:69-81`、`AsstFightTask.cs:41` |
| 掉线自动重连 | `auto_restart` 是死字段 | 勾选后写入 `Fight.client_type`（为空即禁用该功能） | `integration.md:176-181` |
| 关卡按星期选择 | 用本地 `weekday()`，凌晨 0-4 点会选错 | 加明日方舟 04:00 日切 | 与 `options.py::_maa_day_of_week`、前端 `stageTips` 对齐 |
| 仓库/干员识别回调 | 判 `Depot`/`OperBox`，字段名也全错，事件永不发出 | 判 `DepotInfo`/`OperBoxInfo`；`data` 是 JSON 字符串；未拥有列表由 `all_opers.own` 算出 | `DepotRecognitionTask.cpp:57-75`、`OperBoxRecognitionTask.cpp:62-101` |
| 公招识别小工具 | 下发 `RecruitCalc`（MaaCore 没有该类型） | 下发 `Recruit` + `confirm:[-1]`（原版的「仅识别」写法） | `Assistant.cpp` 类型分支、`AutoRecruitTask::is_calc_only_task` |
| 干员星级显示 | `rarity + 1`，6 星画 7 颗 | 直接用 `rarity`（本身就是 1~6） | `OperBoxImageAnalyzer.cpp:163` |

## 暂未接入清单（界面上有徽标）

**MaaCore 不消费这些参数**，保留控件只是为了对齐原版界面：

- 理智作战：活动结束前 48H 吃过期药、隐藏代理倍率、允许使用源石保存状态、过期关卡重置、下拉框隐藏当日不开关卡、启用周计划、过期理智药使用上限、使用剩余理智执行指定关卡（请改用任务列表里独立的「剩余理智」任务）
- 基建：轮换计划（具体计划请写进自定义基建配置文件）
- 公招：最大加急次数（`RecruitTask.cpp:52` 标 `[[maybe_unused]]`，上游同样无效）
- 开始唤醒：自动检测连接（已迁到「设置 → 连接设置 → 自动检测连接」按钮，那里会真正扫描 adb 设备）

**桌面端专属，浏览器天然做不到**：托盘图标与最小化到托盘、隐藏关闭按钮、窗口标题滚动、开机自启、启动后最小化、系统通知弹窗、软件渲染、热键、GPU 推理、背景图与主题/语言切换、开始前/结束后脚本、运行时阻止休眠。

**历史清单补充**　远程控制、专用通知渠道、日志打包和作业站手动评价已陆续接入，具体能力见上方开发进展。当前官方桌面端已停用视频识别，不能仅凭枚举中仍有 `VideoRecognition` 和 `SingleStep` 判定有可对齐的用户入口。

## 主要任务逐项状态

### `StartUp`
`client_type` / `start_game_enabled` / `account_name` 已覆盖。连接配置与触控模式由 profile 的 `adb.*` 决定。「开始唤醒」中的两种 ADB 预设与连接设置双向同步，「快速ADB」通过宿主入口连接，使用核心的 General 模板。
本项目额外提供原版没有的「开始唤醒失败重试」（失败后执行命令 A → 等待 → 命令 B → 重试，用于 `docker restart redroid`）。

### `Fight`
`stage / stage_plan / medicine / medicine_expire_days / stone / times / series / drops / report_to_penguin / penguin_id / report_to_yituliu / yituliu_id / server / client_type / DrGrandet` 已覆盖。
剿灭子关卡通过 `custom_annihilation + annihilation_stage` 替换 `stage` 实现。
`drops` 后端支持多材料字典，前端目前只有单材料 + 数量。

### `Recruit`
`refresh / force_refresh / select / confirm / first_tags / extra_tags_mode / times / set_time / expedite / skip_robot / recruitment_time / report_to_* / server` 已覆盖。

### `Infrast`
`mode / facility / drones / threshold / replenish / dorm_* / reception_* / continue_training / filename / plan_index` 已覆盖。
自定义基建文件已改为下拉选择（数据来自 `/api/options` 的 `infrast.custom_files`），也可手填路径。

### `Mall`
`visit_friends / shopping / buy_first / blacklist / force_shopping_if_credit_full / only_buy_discount / reserve_max_credit / credit_fight / formation_index` 已覆盖。
两个「一日只执行一次」在原版是 GUI 层按上次执行日期置位，本项目没有该状态存储，等同无效。

### `Award`
`award / mail / recruit / orundum / mining / specialaccess` 全部已覆盖。

### `Roguelike`
主题、难度、模式、分队、职业组、开局干员、助战、探索次数、投资、停止条件、种子、密文板、坍缩范式、凹开局/烧水均已覆盖（见上方修正表）。
`monthly_squad_auto_iterate` / `monthly_squad_check_comms` / `deep_exploration_auto_iterate` 仅后端支持，无控件。

### `Reclamation`
`theme / mode / tools_to_craft / increment_mode / num_craft_batches / clear_store` 已覆盖。
「沙中之火」在 MaaCore 已下线（`ReclamationTask.cpp` 直接 Stop），下拉里已标注。

### `Copilot` 系列
`filename / copilot_list(filename+stage_name+is_raid) / loop_times / use_sanity_potion / formation / formation_index / add_trust / ignore_requirements / support_unit_usage / support_unit_name / user_additional` 已覆盖；SSS 与悖论按各自 task type 分流。
神秘代码（`maa://12345` / 纯数字 / prts.plus 链接）由 `app/copilot_resolver.py` 下载并缓存到 `data/copilot_cache/`。
本地作业文件通过 `POST /api/copilot/upload` 上传到 `data/copilot_upload/`（浏览器拿不到真实路径，必须上传服务端 MaaCore 才读得到）。

## 本项目特有的 API

| 端点 | 用途 |
|---|---|
| `POST /api/adb/detect` | 扫描 `adb devices` + 探测常见模拟器端口，回填连接地址 |
| `GET/PUT /api/tools/state` | 仓库/干员/公招识别结果持久化 |
| `POST /api/copilot/upload` | 上传本地作业 JSON |
| `POST /api/tools/stop` | 停止小工具任务（不影响一键长草的 runner 状态） |
| `GET /api/redroid/status` | `docker inspect` 查询 redroid 容器状态 |
| `POST /api/adb/test-screenshot` | 截图能力与耗时基准 |

## 已知的、还没解决的问题

1. `/api/tools/run` 与 `/api/copilot/start` 在多 profile 时依赖前端传 `profile_name` 决定用哪套连接配置；不传且 runner 从没跑过时会提示「没有可用的配置」。
2. 一键长草运行期间禁止使用小工具/自动战斗（MaaCore 单实例），但反过来在小工具跑任务时点「Link Start!」会新建 Asst 实例，旧任务被静默掐断。
3. `find_playTime_target` 在 MaaCore 是 1/2/3 三种常乐节点子类型，前端只有一个复选框，表达不了 2/3。
4. 识别结果的 `tools_state.json` 是「读-改-写」，并发 PUT 可能丢更新（实际触发概率极低）。

</details>
