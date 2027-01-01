# 宿舍与更换助理的原生截图

仅适用于 Linux 上使用快速 ADB 包装器的独立实例。压缩流可能导致心情排序、筛选按钮、宿舍和控制中枢的小图标被漏识别。这里使用游戏原生 PNG 保留细节，不调整模板阈值和排班。原生截图耗时和流量通常较高，启用前请检查队列超时和相邻定时任务的间隔。

1. 确认系统的 `/usr/bin/adb` 和原快速 ADB 都能连接同一设备，使用相同的 `ADB_SERVER_SOCKET`。关闭 ADB Lite，使用支持 `-s 设备 exec-out screencap -p` 的连接配置。
2. 从[发行页](https://github.com/Opusfolio/MAA-WEB-CONTROL/releases/tag/v0.4.10)单独下载 `maa-adb-infrast.sh`，按 `SHA256SUMS.txt` 校验。Git 源码中对应 `tools/maa-adb-infrast.sh`。将脚本安装到宿主管理的只读可执行路径，保留原快速 ADB。把 `MAA_WEB_ADB_PATH` 指向新入口的绝对路径，`MAA_WEB_FAST_ADB_PATH` 指向原快速 ADB 的绝对路径。两者必须是不同的可执行文件。
3. 设置 `MAA_WEB_ADB_CAPTURE_DIR` 指向该实例专用、可写的绝对运行目录。目录由宿主预建，权限 0700，不能与其他实例共用。使用 systemd 时可用 RuntimeDirectory。不要在这里放其他文件。
4. 在「设置 → 连接设置」选择「快速ADB」，地址沿用原值。Web 将 `ModifiedADB` 保存到当前配置的 `adb.connect_config`，连接 MaaCore 时仍传入 `General`。配置的 `adb_path` 保留给「通用ADB」，通常填 `adb`。选择「快速ADB」会关闭 ADB Lite。
5. 在隔离实例重新连接后，检查原生截图可用性和一次基建回执。宿舍和更换助理期间，Web 在运行目录中创建 `infrast-native` 空目录作为标记。入口脚本只对上述 PNG 命令选择系统 ADB，其他命令仍交给快速 ADB。子任务结束、停止或断开连接时清除标记。

旧配置直接填写宿主包装器路径时，Web 会识别为「快速ADB」。切回「通用ADB」会将这种旧路径恢复为 `adb`。如果宿主仅将 `MAA_WEB_ADB_PATH` 指向旧的 `maa-adb-fast`，两项附加环境变量均未设置，「快速ADB」继续使用旧快速入口，页面会提示未启用原生截图切换。缺少必要入口或运行目录时，新选的「快速ADB」会提示配置异常并阻止启动。

从旧快速入口迁移时，先在旧宿主配置下把直接填写该路径的配置切到「通用ADB」，再切回「快速ADB」并保存。确认 `adb_path` 为 `adb`，然后更换宿主入口。直接填写旧路径的固定快照也需要单独核对，否则更换入口后路径校验会阻止运行。

仅升级 Web 不会安装宿主脚本。要停用「快速ADB」，先将相关配置切回「通用ADB」并核对定时快照，再恢复原来的宿主环境。
