function renderTimerSection() {
  const forceStart = SETTINGS_STATE.forceStart;
  const mixed = forceStart && SETTINGS_STATE.timers.some((timer) => timer.forceStart === false);
  return `<div class="timerReplica">
    <div class="timerForecastEntry">
      <button type="button" data-timer-forecast aria-haspopup="dialog" aria-controls="timerForecastDialog"${schedulerEditingBlocked() || schedulerLegacy ? " disabled" : ""}>预览未来七天</button>
      <span class="timerHint">${schedulerLegacy ? "当前服务端不支持定时预览。" : "按主机时间查看冲突，按预计触发时刻核对队列和消耗。"}</span>
    </div>
    <p class="timerHint">定时按服务器本地时间和勾选的星期执行，错过不补跑。“仅一次”在启用或更改时间、星期时绑定首个匹配日期，普通保存不会延期。到期即停用，忙碌、失败或冲突也不重试；错过即过期，不顺延。</p>
    <p class="timerHint">同一分钟只尝试派发列表中第一条到期定时，即使未配置或派发失败也不补位。其余记为冲突，不启动模拟器或容器。旧版未绑定日期的单次定时会被停用，请复核后重新启用。</p>
    <p class="timerHint">定时默认跟随已保存的配置。先选择配置，保存后可在支持快照的服务端核对计划。固定后如需更换配置，请先改回跟随。</p>
    ${schedulerEditingBlocked() || schedulerValidationMessage ? `<div class="timerWarning" role="alert">
      ${schedulerConflict ? SCHEDULER_CONFLICT_MESSAGE : schedulerValidationMessage || "尚未载入定时配置。"}
      <button type="button" class="settingsButtonSmall" data-scheduler-refresh>重新载入</button>
    </div>` : ""}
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

function renderTimerStatus(timer) {
  let html = "";
  if (timer.enabled && !timer.config) {
    html += `<span class="timerWarning">未配置，无法派发</span>`;
  } else if (timer.enabled && !SETTINGS_STATE.configs.includes(timer.config)) {
    html += `<span class="timerWarning">配置缺失：${escapeHtml(timer.config)}</span>`;
  }
  if (timer.once && timer.enabled && timerWeekdays(timer).length) {
    html += timer.onceAt
      ? `<span class="timerHint">单次执行</span><time class="timerHint">${escapeHtml(timer.onceAt)}</time>`
      : `<span class="timerWarning">单次时间待服务器确认</span>`;
  }
  return html;
}

function renderTimerHistory() {
  if (schedulerHistoryError) return `<p class="timerWarning">历史读取失败：${escapeHtml(schedulerHistoryError)}</p>`;
  if (!schedulerHistory.length) return `<p class="timerHint">暂无定时记录</p>`;
  const labels = {
    pending: "待派发", dispatched: "已派发", busy: "任务忙碌", missing_profile: "配置缺失",
    policy_rejected: "策略拒绝", launch_failed: "启动失败", error: "派发异常",
    cancelled: "已取消", interrupted: "结果未知", conflict: "同分钟冲突", expired: "已过期", review: "待复核"
  };
  return `<ol class="timerHistoryList">${schedulerHistory.map((item) => `<li>
    <time>${escapeHtml(item.scheduled_at)}</time>
    <span>定时 ${Number(item.slot_index) + 1} · ${escapeHtml(item.profile_name || "未配置")}</span>
    <strong data-dispatch-status="${escapeHtml(item.status)}">${escapeHtml(labels[item.status] || item.status)}</strong>
    ${typeof item.run_id === "string" && /^[a-f0-9]{32}$/.test(item.run_id) ? `<small>轮次 ${item.run_id} · 派发不代表执行成功</small>` : ""}
    ${item.message && item.message !== labels[item.status] ? `<small>${escapeHtml(item.message)}</small>` : ""}
  </li>`).join("")}</ol>`;
}
