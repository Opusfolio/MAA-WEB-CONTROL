function renderTimerSection() {
  const forceStart = SETTINGS_STATE.forceStart;
  const mixed = forceStart && SETTINGS_STATE.timers.some((timer) => timer.forceStart === false);
  return `<div class="timerReplica">
    <p class="timerHint">全局定时按服务器本地时间执行，错过不补跑。勾选星期决定执行日；仅一次在首次触发后关闭，即使派发失败或任务忙碌。</p>
    <div class="timerFlags">
      ${settingsCheck("forceStart", "强制定时启动", "切换此项会应用到所有定时。强启会中断当前任务，等待停止后再派发。")}
      ${settingsCheck("customConfig", "显示配置选择", "隐藏选择器不改变定时所用的配置。")}
    </div>
    ${forceStart ? `<p class="timerWarning">${mixed ? "部分定时已启用强启。" : ""}强制定时启动会中断当前任务。</p>` : ""}
    <div class="timerGrid">${SETTINGS_STATE.timers.map(timerRow).join("")}</div>
    <div class="timerHistory">
      <div class="timerHistoryHead"><strong>派发历史</strong><span>最近 50 条，不代表任务执行结果</span>
        <button type="button" class="settingsButtonSmall" data-scheduler-refresh>刷新</button>
      </div>
      ${renderTimerHistory()}
    </div>
  </div>`;
}

function renderTimerWeekdays(timer, index) {
  const days = timerWeekdays(timer);
  return `<div class="timerWeekdays" role="group" aria-label="定时 ${index + 1} 执行日">
    ${[..."一二三四五六日"].map((name, day) => `<label title="周${name}">
      <input type="checkbox" aria-label="周${name}" data-timer-weekday="${index}" value="${day}"${days.includes(day) ? " checked" : ""} />
      <span>${name}</span>
    </label>`).join("")}
  </div>${!days.length ? `<span class="timerWarning">未选择执行日，不会触发</span>` : ""}`;
}

function renderTimerHistory() {
  if (schedulerHistoryError) return `<p class="timerWarning">历史读取失败：${escapeHtml(schedulerHistoryError)}</p>`;
  if (!schedulerHistory.length) return `<p class="timerHint">暂无定时记录</p>`;
  const labels = {
    pending: "待派发", dispatched: "已派发", busy: "任务忙碌", missing_profile: "配置缺失",
    policy_rejected: "策略拒绝", launch_failed: "启动失败", error: "派发异常",
    cancelled: "已取消", interrupted: "结果未知"
  };
  return `<ol class="timerHistoryList">${schedulerHistory.map((item) => `<li>
    <time>${escapeHtml(item.scheduled_at)}</time>
    <span>定时 ${Number(item.slot_index) + 1} · ${escapeHtml(item.profile_name || "未配置")}</span>
    <strong data-dispatch-status="${escapeHtml(item.status)}">${escapeHtml(labels[item.status] || item.status)}</strong>
    ${item.message && item.message !== labels[item.status] ? `<small>${escapeHtml(item.message)}</small>` : ""}
  </li>`).join("")}</ol>`;
}
