# Ubuntu 后台 + redroid + 一键长草 静默运行手册

本文档描述如何把 `maa-web-control` 部署在 Ubuntu 服务器后台，配合 Docker
里的 redroid 容器实现「定时启动容器 → 跑长草 → 停止容器 → 静默
等待下一轮」的完整自动化闭环。

适用范围：面向 MaaCore v6.23.5 的开发分支。下文是部署建议，不是已在 Linux 实机验证的记录。命令会修改系统、访问网络或控制设备，仅在授权主机操作。先阅读 [README 的权限和执行限制](../README.md)。

先按 [Linux / redroid 长期验收单](linux-redroid-acceptance.md) 区分只读验证、设备执行与外部服务授权。每套核心和数据只允许一个 worker。运行保护必须持久化，不能靠删除文件或回退历史解除。

## 总体链路

```
systemd: maa-web-control.service (uvicorn FastAPI)
   │
   │ 定时器到点
   ▼
emulator_launch.command:  docker start redroid
   │ wait_seconds 内等待 redroid 启动
   ▼
ADB 连接 127.0.0.1:5555  →  MaaCore 跑 profile（一键长草）
   │
   ▼
PostAction.type = stop_redroid
   │ 核对容器 ID 并确认退出
   │
   ▼
NotificationService.dispatch_run_event("complete", …)
   │  POST 到 webhook（Server酱 / Discord / 自建）
   ▼
进程继续静默，等下一个 TimerSlot
```

## 一、redroid 容器

```bash
# 拉镜像（按宿主架构选合适标签）
docker pull redroid/redroid:11.0.0-latest

# 创建容器（仅创建一次；以后用 start/stop）
docker create \
  --name redroid \
  --privileged \
  --memory 4g \
  --cpus 2 \
  -p 127.0.0.1:5555:5555 \
  redroid/redroid:11.0.0-latest \
  androidboot.redroid_width=1280 \
  androidboot.redroid_height=720 \
  androidboot.redroid_dpi=240
```

启动后用 `adb devices` 确认 `127.0.0.1:5555  device`。redroid 默认带
ADB；不需要再装额外组件。

## 二、安装 maa-web-control

```bash
git clone <你的仓库> /opt/maa-web-control
cd /opt/maa-web-control
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
```

确认 `data/` 目录可写。运行期会在这里生成：

| 文件/目录 | 内容 |
|---|---|
| `profiles/*.json` | 任务配置；`hidden_builtins` 记录被删除的内置任务 |
| `scheduler.json` | 定时槽位、启动命令、后置动作 |
| `runner_config.json` | 任务超时分钟数 |
| `notifications.json` | Webhook 通知配置 |
| `adapter.json` | 适配器类型与 MaaCore 目录 |
| `execution_ledger.json` | 分身份成功回执、日/周周期、库存和战报；旧 `userdata_state.json` 不能替代成功回执 |
| `run_guard.json` | 持久化运行保护，不随配置备份恢复；结果不明时必须先核查设备 |
| `run_history.json` | 逐轮执行摘要和步骤状态；不用于恢复队列或授权 |
| `tools_state.json` | 分身份仓库快照、干员/公招识别结果及旧版独立记录 |
| `copilot_upload/` `copilot_cache/` | 上传的作业、神秘代码下载的作业 |

先停服，再用 [离线备份工具](user-guide.md#备份恢复与核心回滚) 备份配置、调度、账本和通知。若还需工具历史、作业等，请另存完整数据目录。备份中可能有敏感明文，限制访问并加密。

如果要使用 official MaaCore（非 dry-run），需要把 MaaCore 的 Linux 编译
产物（含 `libMaaCore.so`、`resource/`、`Python/`）放到独立目录，例如
`/opt/MAA`，并通过 `/api/adapter` 或环境变量 `MAA_ADAPTER=official`
+ `MAA_CORE_DIR=/opt/MAA` 切换。

## 三、systemd unit

`/etc/systemd/system/maa-web-control.service`

```ini
[Unit]
Description=MAA Web Control
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=simple
User=maa
Group=maa
WorkingDirectory=/opt/maa-web-control
Environment=MAA_ADAPTER=official
Environment=MAA_CORE_DIR=/opt/MAA
EnvironmentFile=/etc/maa-web-control.env
ExecStart=/opt/maa-web-control/.venv/bin/uvicorn app.main:app \
          --host 127.0.0.1 --port 8000 --workers 1
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

先由管理员创建仅 root 可读的 `/etc/maa-web-control.env`，写入 `MAA_WEB_ACCESS_TOKEN=` 后接专用随机长令牌。不要将真实值提交到仓库。每个数据目录和核心只运行一个服务进程。配置好再启用：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now maa-web-control
sudo journalctl -fu maa-web-control
```

若确实需要控制 Docker，可将 `maa` 账户加入 docker 组。**这通常相当于授予宿主 root 权限**；请先评估能否隔离宿主与容器。修改组后需重启服务使权限生效。

```bash
sudo usermod -aG docker maa
```

## 四、profile 与 scheduler 配置

通过 SSH 本地端口转发或受控 HTTPS 反代访问回环地址上的服务，用令牌登录。不要开放 ADB 或控制台端口到公网。

1. **基建 / profile**
   - 在「任务」列表里依次打开 StartUp / Recruit / Infrast / Fight /
     Mall / Award / Roguelike / UserDataUpdate / CloseDown，并保存为
     一个 profile（本文示例名 `daily`，只启用需要的任务）。
   - 在 Fight 高级页选好关卡或候选；UserDataUpdate 推荐 `trigger_interval=Daily`。
   - StartUp `start_game_enabled=true`、CloseDown 保留。

2. **连接设置**
   - ADB 地址 `127.0.0.1:5555`；ADB 路径 `adb`。
   - 不确定端口时点「自动检测连接」，它会扫 `adb devices` 并探测常见模拟器端口后回填。
   - 旁边的「检查 redroid 容器」等价于 `docker inspect`，可用来确认容器是否已起。
   - 「连接失败后重启 ADB Server」勾上；如果遇到 ADB 进程僵死可加勾
     「连接失败后强制结束 ADB 进程」。

3. **定时执行**
   - 启用 1 个 slot：例如主机本地 `04:00` → profile `daily`，选择星期。建议保持强制启动关闭；开启后会停止当前任务。单次槽在派发前即关闭，失败不会自动补跑。
   - 关卡按区服 04:00 日切判断，注意区服与主机的时差。不要给无人值守任务配置单抽、碎石等需手动确认的操作。
   - 在「启动设置」勾选「自动启动 redroid 容器」，启动命令填 `docker start redroid`，
     等待秒数 `60`（redroid 冷启动通常 30–60s，可按宿主性能调整）。

4. **后置动作（关键）**
   - 在「完成后」选「停止 redroid 容器」。任务顺利完成后，服务核对名称和容器 ID，停止该容器并复查状态。多个会话共享同一容器时请改用「退出游戏」或「无动作」。
   - 其他容器名可使用「自定义命令…」。自定义命令在手动停止或失败后也可能执行，且不会自动核对容器退出状态。
   - 默认仅接受单条 `docker start|stop|restart 容器名`。不要拼接 `&&`、等待脚本或宿主电源命令。

5. **外部通知**
   - 启用 webhook，URL 填你的 Server酱 / Discord webhook /
     自建接收端；勾选 complete + error + timeout，保存后点「发送测试」
     验证一次。

6. **任务超时**
   - 在「外部通知」section 顶部把「任务超时（分钟）」设为
     90 或你能容忍的值；超时后会调用 stop 并触发 timeout 通知。

保存后可关闭浏览器；后端从 `data/` 读取调度设置，浏览器的个性化外观不影响派发。

## 五、最小化验证

```bash
# 在受信终端预先安全注入 MAA_WEB_ACCESS_TOKEN，不要记录命令展开值。
maa_api() { curl -H "Authorization: Bearer $MAA_WEB_ACCESS_TOKEN" "$@"; }

# 只读检查；先确认连接与配置，手动执行不等同于定时启动容器。
maa_api http://127.0.0.1:8000/api/redroid/status
maa_api http://127.0.0.1:8000/api/scheduler/history

# 查看最近日志
maa_api http://127.0.0.1:8000/api/logs/recent?limit=50

# 仅在已获授权、容器已启动且风险已复核时手动运行；这会操作游戏。
maa_api -X POST http://127.0.0.1:8000/api/profiles/daily/run
```

预期行为：

- `redroid/status` 在容器停止时返回 `available: false`、message 含
  `stopped`；运行中时 `available: true`、message 含 `running`。
- 任务结束后 `journalctl -u maa-web-control` 里能看到
  `runner.post_action: run_command` 与 webhook 推送日志。
- 容器自动从 `running` 切回 `exited`。

## 六、常见问题

| 问题 | 排查 |
|---|---|
| ADB 连不上 redroid | 确认 `docker port redroid` 映射到 `127.0.0.1:5555`；首次连接可能需要 `adb connect 127.0.0.1:5555`。不需要向外开放端口。 |
| `docker stop` 报权限拒绝 | `maa` 用户未加入 `docker` 组；或 systemd unit 用了不同 user。 |
| webhook 发不出去 | 设置页「发送测试」直接看响应；服务器若需代理，请把代理写进自定义 Header 或宿主层 `HTTPS_PROXY`。 |
| redroid 启动慢 | 调大 `wait_seconds`，并单独排查 ADB 和容器日志。 |
| 想让任务跑完后顺便备份 | 另设受控的停服维护窗口，运行离线备份；不要在后置命令中拼接脚本。 |
| 升级后界面还是旧的 | 后端已对静态资源发 `Cache-Control: no-cache`，正常刷新即可；若仍是旧版按 Ctrl+F5。 |
| 日志里出现「MaaCore 拒绝了任务 X」 | 该任务的参数组合被 MaaCore 校验拒绝（以前会静默跳过）。按提示检查这条任务的配置，肉鸽策略/主题不匹配是最常见原因。 |

## 七、回滚

只想停掉自动化：

```bash
sudo systemctl disable --now maa-web-control
docker stop redroid
```

`data/` 目录保留所有用户配置；后续重新启用 service 即可恢复。
