// 主机的日历只按字面显示。用 UTC 核实日期和星期，不能让浏览器时区挪动日期。
const FORECAST_NOTICES = {
  invalid: "时间或星期无效", no_days: "未选择执行日", review: "单次日期无效，请复核后重新启用",
  expired: "单次已过期，不补跑", later: "单次在本次预览范围之后"
};
const FORECAST_CHECKS = {
  eligible: "队列预检通过，不代表一定派发", empty: "没有可执行任务", policy: "定时策略不允许此配置",
  adapter: "当前适配器或资源不支持此队列", risk: "需要手动确认，定时不会执行",
  invalid: "无法校验，请检查来源、任务参数和资源", launch: "启动命令不符合主机策略",
  wait: "等待时间超出 0–300 秒，未试算等待后的队列", missing: "未选择配置或来源已缺失",
  binding: "固定快照与来源身份不符，请重新核对快照"
};

function checkForecast(ok) {
  if (!ok) throw new Error("定时预览与已保存计划不符");
}

function forecastMinute(value) {
  checkForecast(typeof value === "string" && /^\d{4}-\d\d-\d\d \d\d:\d\d$/.test(value));
  const date = new Date(value.replace(" ", "T") + ":00Z");
  checkForecast(date.toISOString().slice(0, 16).replace("T", " ") === value);
  return date;
}

function forecastOffset(value) {
  return typeof value === "string" && /^[+-](?:[01]\d|2[0-3]):[0-5]\d$/.test(value);
}

function readTimerForecast(data, revision) {
  const { start, until, offset, enabled, blocked, slots, rows, notices } = data;
  const { slots: expected, emulator_launch: launch } = schedulerPayload();
  checkForecast(data.revision === revision && typeof enabled === "boolean" && typeof blocked === "boolean"
    && forecastMinute(until) - forecastMinute(start) === 7 * 86400000 && forecastOffset(offset)
    && [slots, rows, notices].every(Array.isArray) && slots.length <= 128 && rows.length <= slots.length * 7
    && slots.length === expected.filter(t => t.enabled).length && (enabled || !slots.length));
  const byIndex = new Map(), pending = new Map();
  for (const slot of slots) {
    const i = slot.slot_index, binding = schedulerBindings[i], timer = expected[i];
    checkForecast(Number.isSafeInteger(i) && !byIndex.has(i) && binding?.enabled && timer?.enabled
      && binding.id !== undefined && binding.name === slot.profile_name && typeof slot.profile_name === "string"
      && slot.mode === (binding.id ? "snapshot" : "follow") && slot.once === timer.once
      && slot.force_start === timer.force_start && slot.launch === Boolean(timer.start_emulator && launch.enabled && launch.command.trim()));
    byIndex.set(i, slot);
    pending.set(i, new Set(timer.weekdays));
  }
  for (const { slot_index: i, status, scheduled_at: at } of notices) {
    const slot = byIndex.get(i);
    checkForecast(slot && pending.delete(i) && typeof status === "string" && Object.hasOwn(FORECAST_NOTICES, status));
    if (status === "no_days") checkForecast(!expected[i].weekdays.length);
    else if (status === "invalid") checkForecast(!slot.once);
    else checkForecast(slot.once);
    if (status === "expired" || status === "later") {
      checkForecast(forecastMinute(at) && at === schedulerBindings[i].onceAt && (status === "expired" ? at < start : at >= until));
    } else checkForecast(at === undefined);
  }
  let first, previous;
  for (const row of rows) {
    const { slot_index: i, scheduled_at: at, status, winner } = row;
    const date = forecastMinute(at), slot = byIndex.get(i);
    checkForecast(slot && pending.get(i)?.delete((date.getUTCDay() + 6) % 7) && at >= start && at < until
      && at.slice(11) === expected[i].time
      && (!previous || previous.scheduled_at < at || (previous.scheduled_at === at && previous.slot_index < i))
      && (forecastOffset(row.offset) || (row.offset === null && ["occupied", "clock"].includes(status))));
    if (slot.once) {
      checkForecast(at === schedulerBindings[i].onceAt);
      pending.delete(i);
    } else if (!pending.get(i).size) pending.delete(i);
    if (first?.scheduled_at !== at) {
      checkForecast(["candidate", "occupied", "clock"].includes(status));
      first = row;
    } else {
      checkForecast(row.offset === first.offset && status === (first.status === "candidate" ? "conflict" : first.status));
    }
    checkForecast((status !== "clock" || row.offset === null) && winner === (status === "conflict" ? first.slot_index : null));
    previous = row;
  }
  checkForecast(!pending.size);
  return { start, until, offset, enabled, blocked, byIndex, rows, notices };
}

function forecastSlot(slot) {
  const name = slot.profile_name.trim() ? `<bdi>${escapeHtml(slot.profile_name)}</bdi>` : '<span class="timerWarning">未配置</span>';
  const tags = [slot.mode === "snapshot" ? "固定快照" : "跟随配置", slot.once && "仅一次", slot.launch && "含启动命令"];
  return `<span class="forecastSlot">定时 ${slot.slot_index + 1} · ${name}<small>${tags.filter(Boolean).join(" · ")}${slot.force_start ? ' · <span class="timerWarning">强启</span>' : ""}</small></span>`;
}

function forecastWeekView(plan, filtered) {
  const { start, until, offset, byIndex, notices, rows } = plan;
  const conflicts = rows.filter(r => r.status === "conflict");
  const contested = new Set(conflicts.map(r => r.scheduled_at));
  const candidates = rows.filter(r => r.status === "candidate");
  const missing = candidates.filter(r => !byIndex.get(r.slot_index).profile_name.trim()).length;
  const alerts = notices.length + rows.length - candidates.length - conflicts.length + missing;
  const status = !plan.enabled ? "定时总开关已关闭。" : !byIndex.size ? "没有启用的定时。"
    : `候选 ${candidates.length} 次 · 同分钟冲突 ${conflicts.length} 次 · 其他提醒 ${alerts} 条`;
  let html = `<p class="snapshotNote">主机时间 ${start}（UTC${offset}）至 ${until}，不含结束分钟。</p>`;
  if (notices.length) html += `<ul class="forecastNotes">${notices.map(n => `<li>${forecastSlot(byIndex.get(n.slot_index))}
    <span class="timerWarning">${FORECAST_NOTICES[n.status]} ${n.scheduled_at || ""}</span></li>`).join("")}</ul>`;
  if (rows.length) html += '<p class="snapshotNote">每分钟只尝试首项，未配置或失败也不补位。这里只排时间，点「核对队列」再检查来源和风险。</p>';
  let day = "";
  rows.forEach(({ scheduled_at: at, slot_index, status, winner, offset: zone }, index) => {
    const slot = byIndex.get(slot_index);
    if (filtered && status === "candidate" && !contested.has(at) && slot.profile_name.trim()) return;
    if (day !== at.slice(0, 10)) {
      if (day) html += "</ul>";
      day = at.slice(0, 10);
      html += `<h3 class="forecastDay">${day} · 周${"日一二三四五六"[forecastMinute(at).getUTCDay()]}</h3><ul class="forecastRows">`;
    }
    const reason = status === "occupied" ? "该分钟已有记录，不再派发" : status === "clock" ? "主机时钟跳过或重复，无法确定"
      : `同分钟冲突 · 定时 ${winner + 1} 优先`;
    html += `<li><time>${at.slice(11)}${zone && zone !== offset ? `<small>UTC${zone}</small>` : ""}</time>${forecastSlot(slot)}
      ${status === "candidate" ? `<button type="button" data-forecast-check="${index}" aria-label="核对队列：${at} 定时 ${slot_index + 1}">核对队列</button>`
        : `<strong class="timerWarning">${reason}</strong>`}</li>`;
  });
  if (day) html += "</ul>";
  else if (filtered && !notices.length) html += "<p>没有冲突或时间提醒。尚未检查各项队列。</p>";
  return { status, html };
}

function forecastCard(item, title) {
  const { status, summary } = item;
  checkForecast(typeof status === "string" && Object.hasOwn(FORECAST_CHECKS, status)
    && ["invalid", "binding", "missing"].includes(status) === (summary === null));
  const card = timerSnapshotSummary(title, summary);
  if (summary) forecastMinute(`${summary.game_day} 00:00`);
  if (status === "risk") checkForecast(summary.risks.length);
  if (status === "empty") checkForecast(summary.rows.every(row => row.status === "skipped"));
  if (["eligible", "launch", "wait"].includes(status)) {
    checkForecast(!summary.risks.length && summary.rows.some(row => row.status !== "skipped"));
  }
  return card;
}

function forecastQueueView(data, slot, at, revision) {
  const { status, after_wait: after } = data;
  const skipLaunch = data.skip_launch === true;
  if (skipLaunch) checkForecast(slot.launch && status === "eligible" &&
    data.summary?.rows?.some(row => row.type === "Yituliu" && row.status !== "skipped") &&
    data.summary.rows.every(row => row.type === "Yituliu" || row.status === "skipped"));
  checkForecast(data.at === at && data.revision === revision && typeof data.blocked === "boolean"
    && data.slot_index === slot.slot_index && data.profile_name === slot.profile_name && data.mode === slot.mode
    && (slot.launch || !["launch", "wait"].includes(status))
    && (after !== undefined) === (slot.launch && !skipLaunch && status === "eligible" && SETTINGS_STATE.emulatorLaunchWait > 0));
  let cards = forecastCard(data, "预计触发时"), wait = "";
  if (skipLaunch) wait = '<p class="forecastCheck">仅同步一图流练度，跳过容器启动命令和等待。</p>';
  if (after !== undefined) {
    checkForecast(Number.isInteger(after.seconds) && after.seconds > 0 && after.seconds <= 300
      && after.seconds === SETTINGS_STATE.emulatorLaunchWait && typeof after.at === "string"
      && forecastMinute(after.at.slice(0, 16)) && /^:[0-5]\d$/.test(after.at.slice(16, 19)) && forecastOffset(after.at.slice(19))
      && Date.parse(after.at.replace(" ", "T")) - Date.parse(at.replace(" ", "T")) === after.seconds * 1000
      && !["launch", "wait", "binding", "missing"].includes(after.status));
    const second = forecastCard(after, `等待 ${after.seconds} 秒后`);
    const same = status === after.status && JSON.stringify(data.summary) === JSON.stringify(after.summary);
    if (!same) cards += second;
    const reset = after.summary && data.summary.game_day !== after.summary.game_day;
    const change = reset ? `跨区服换日（${escapeHtml(data.summary.game_day)} → ${escapeHtml(after.summary.game_day)}）` : "预检或队列摘要变化";
    wait = `<p class="forecastCheck ${same ? "" : "timerWarning"}">等待 ${after.seconds} 秒后 · ${after.at} · ${same ? "预检和队列摘要不变" : change + " · " + FORECAST_CHECKS[after.status]}</p>`;
    if (after.status !== "eligible") wait += '<p class="timerWarning">若到期时结果相同，容器可能已启动，但不会继续派发游戏任务。</p>';
  }
  return { status: `预计触发 · 主机 ${at}`, html: `${forecastSlot(slot)}
    ${slot.force_start ? '<p class="timerWarning">强启可能中断当时正在运行的任务。</p>' : ""}
    <p class="forecastCheck ${status === "eligible" ? "" : "timerWarning"}">${after ? "启动前的队列预检通过" : FORECAST_CHECKS[status]}</p>${wait}
    <p class="snapshotNote">按整分钟和当前资源、库存与记录试算。“今日”指所示区服游戏日，不假设之前的计划已执行。实际派发可能延迟，届时重新校验。${after ? "两次估算对应同一轮，消耗不相加。" : ""}</p>
    <div class="snapshotComparison">${cards}</div>` };
}
