function renderGameSection() {
  const pause = SETTINGS_STATE.deploymentWithPause === true;
  const touch = touchModeLabel(SETTINGS_STATE.touchMode);
  const pauseNote = deploymentPauseNote(touch, pause);
  const clientType = typeof canonicalClientType === "function" ? canonicalClientType(SETTINGS_STATE.clientType) : SETTINGS_STATE.clientType;
  const clientOptions = typeof clientTypeOptionsList === "function" ? clientTypeOptionsList() : [
    { label: "官服", value: "Official" },
    { label: "Bilibili服", value: "Bilibili" },
    { label: "国际服 (YostarEN)", value: "YoStarEN" },
    { label: "日服 (YostarJP)", value: "YoStarJP" },
    { label: "韩服 (YostarKR)", value: "YoStarKR" },
    { label: "繁中服 (txwy)", value: "txwy" }
  ];
  const overseasTip = clientType && !["Official", "Bilibili"].includes(clientType)
    ? '<p class="settingsLineText">海外服资源适配提示</p>'
    : "";
  const yostarTip = clientType === "YoStarEN"
    ? '<p class="settingsLineText">YoStarEN 需要使用 1920x1080 分辨率。</p>'
    : "";
  return settingsColumn(`
    ${fieldRow("客户端类型", selectBox(clientOptions, clientType, "clientType"))}
    ${yostarTip}
    ${overseasTip}
    ${checkLine("划火柴模式（实验性）", pause, "自动战斗部署干员时尝试暂停游戏，方便连续部署。效果不稳定，默认关闭。",
      "deploymentWithPause", !pause && touch === TOUCH_MODES[2])}
    ${pauseNote ? `<p class="settingsLineText" role="status" data-pause-note>${escapeHtml(pauseNote)}</p>` : ""}
    ${renderProfileDuration()}
    <button type="button" class="settingsButtonSmall" data-reporting-open aria-haspopup="dialog" aria-controls="reportingDialog">管理企鹅物流与一图流上报</button>
  `);
}

function renderProfileDuration() {
  const limit = typeof state !== "undefined" ? state.profile?.duration_limit : null;
  const draft = typeof profileSession !== "undefined" ? profileSession?.durationDraft : null;
  const enabled = draft?.enabled ?? Boolean(limit);
  const minutes = draft?.minutes ?? limit?.minutes ?? 240;
  const post = draft?.post ?? limit?.execute_post_actions ?? false;
  return `<div class="settingsColumn" data-duration-form>
    <label class="settingsCheck"><input type="checkbox" data-duration-enabled${enabled ? " checked" : ""} />
      <span>限制此配置每次运行时长</span></label>
    <div data-duration-options${enabled ? "" : " hidden"}>
      <div class="settingsColumn">
        ${fieldRow("上限（分钟）", textBox(minutes, "settingsControlS", "", ' inputmode="numeric" data-duration-minutes'),
          "1 至 11451 分钟。首项启动后计时，手动队列可单次覆盖。全局任务超时仍然有效。")}
        <label class="settingsCheck"><input type="checkbox" data-duration-post${post ? " checked" : ""} />
          <span>到点停止后执行后置动作</span></label>
        <p class="settingsLineText">也适用于定时和远控队列。固定快照沿用保存时的设置。</p>
      </div>
    </div>
    <button type="button" class="settingsButtonSmall" data-duration-save>保存运行时限</button>
    <span class="settingsLineText" data-duration-status role="status">${draft ? "修改尚未保存" : durationStatus(limit)}</span>
  </div>`;
}

function durationStatus(limit) {
  return limit ? `已保存 ${Number(limit.minutes)} 分钟，到点${limit.execute_post_actions ? "按条件执行后置动作" : "跳过后置动作"}`
    : "此配置未设置运行时限";
}

function editProfileDuration(form) {
  const enabled = form.querySelector("[data-duration-enabled]").checked;
  const minutes = form.querySelector("[data-duration-minutes]").value;
  const post = form.querySelector("[data-duration-post]");
  if (!enabled) post.checked = false;
  form.querySelector("[data-duration-options]").hidden = !enabled;
  form.querySelector("[data-duration-status]").textContent = "修改尚未保存";
  return profileSession.durationDraft = { enabled, minutes, post: post.checked };
}

async function saveProfileDuration(form) {
  const session = profileSession;
  if (!session || session.savingDuration || isSettingsEditingLocked()) return;
  checkProfileSession(session);
  const draft = editProfileDuration(form);
  if (draft.enabled && (!/^[1-9][0-9]{0,4}$/.test(draft.minutes) || Number(draft.minutes) > 11451)) {
    form.querySelector("[data-duration-minutes]").focus();
    throw new Error("运行时长上限须为 1 至 11451 的整数分钟。");
  }
  const limit = draft.enabled ? { minutes: Number(draft.minutes), execute_post_actions: draft.post } : null;
  // A rejected write must not grant an action through the next unrelated autosave.
  const profile = { ...state.profile, duration_limit: limit };
  session.savingDuration = true;
  cancelProfileTimers();
  const version = bumpProfileEditVersion();
  try {
    const saved = await persistProfile(false, version, profile);
    if (session !== profileSession || version !== profileEditVersion) return;
    if (saved.duration_limit?.minutes !== limit?.minutes ||
        saved.duration_limit?.execute_post_actions !== limit?.execute_post_actions) {
      throw new Error("服务端未保留运行时限，请检查服务版本。");
    }
    if (session.durationDraft === draft) {
      delete session.durationDraft;
      const status = document.querySelector("[data-duration-status]");
      if (status) status.textContent = durationStatus(limit);
    }
    showToast(limit ? "已保存运行时限" : "已关闭运行时限", "success");
  } finally {
    session.savingDuration = false;
  }
}
