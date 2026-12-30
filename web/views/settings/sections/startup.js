function renderStartupSection() {
  const launchDetail = SETTINGS_STATE.emulatorLaunchEnabled ? `
    <div class="timerEmulatorConfig">
      <div class="timerEmulatorRow">
        <span class="timerEmulatorLabel">启动命令</span>
        <input class="timerEmulatorInput" type="text" data-settings-field="emulatorLaunchCommand"
          value="${escapeHtml(SETTINGS_STATE.emulatorLaunchCommand)}"
          placeholder="docker start redroid" />
      </div>
      <div class="timerEmulatorRow">
        <span class="timerEmulatorLabel">等待秒数</span>
        <input class="timerEmulatorWait" type="number" min="0" max="300"
          data-settings-field="emulatorLaunchWait"
          value="${SETTINGS_STATE.emulatorLaunchWait}" />
        <span class="timerEmulatorUnit">秒</span>
      </div>
    </div>` : "";
  return settingsColumn(`
    <p class="settingsGlobalTip">定时任务触发时，先在 Linux 主机启动容器，等待指定秒数后再连接 ADB。</p>
    ${checkLine("自动启动 redroid 容器", SETTINGS_STATE.emulatorLaunchEnabled, "默认允许 Docker 启动、停止和重启指定容器。", "emulatorLaunchEnabled")}
    ${launchDetail}
  `);
}
