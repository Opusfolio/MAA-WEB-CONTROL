// A fixed multiplier cannot split the last batch. Estimate only: the stage,
// actual in-game multiplier, sanity and drops can all change what gets run.
(() => {
  function hasReopen(p) {
    const week = p.weekly_schedule ? Object.values(p.weekly_plan || {}) : [];
    const candidates = week.filter(Array.isArray).flat();
    if (!p.weekly_schedule || week.includes(FOLLOW_REGULAR)) {
      const stages = Array.isArray(p.stage_plan) ? p.stage_plan.filter(stage => stage != null) : [p.stage];
      candidates.push(...(p.use_alternate_stage === false ? stages.slice(0, 1) : stages));
    }
    if (p.custom_annihilation) candidates.push(p.annihilation_stage);
    return candidates.some(stage => typeof stage === "string" && /^SSReopen/i.test(stage.trim()));
  }

  function rounds(p, manual) {
    // Older profiles can have a count without the switch. Never use a dormant
    // count, the Web unlimited sentinel (99999), or Core's Int32.MaxValue.
    if (!p || (p.has_times_limited !== undefined && p.has_times_limited !== true)) return null;
    const { times, series } = p;
    if (!Number.isInteger(times) || times < 1 || times >= 99999 ||
        !Number.isInteger(series) || series < 2 || series > 10 || hasReopen(p)) return null;
    // A pinned manual copy need not use the editor's current resources.
    if (!manual && typeof validFightSeries === "function" && !validFightSeries(series)) return null;
    const remainder = times % series;
    const lower = times - remainder;
    return { full: Math.floor(times / series), remainder,
      down: remainder && lower > 0 && (!manual || lower <= 9999) ? lower : null };
  }

  globalThis.fightSeriesAdvice = (p, manual = false) => {
    const result = rounds(p, manual);
    if (!result) return "";
    const { full, remainder, down } = result;
    const estimate = `按 ${p.series} 倍估算，${p.times} 次可打 ${full} 整轮`;
    const note = !remainder ? "。" : `，余 ${remainder} 次。${full ? "余数不足一轮，可能提前停止。" : "不足一轮，可能无法开始作战。"}`;
    const action = manual ? "data-manual-series" : "data-fight-series";
    return `<p class="fightSeriesNote" role="status">${estimate}${note}</p>${remainder ? `
      <div class="fightSeriesActions">
        ${down ? `<button type="button" ${action}="down">按整轮下调至 ${down} 次</button>` : ""}
        <button type="button" ${action}="auto">改用 AUTO</button>
      </div>` : ""}`;
  };

  globalThis.editFightSeries = (button, manual = null) => {
    if (button.disabled || button.isConnected === false) return false;
    const action = manual ? button.dataset.manualSeries : button.dataset.fightSeries;
    if (action !== "down" && action !== "auto") return false;
    if (!manual) {
      if (isProfileEditingLocked() || selectedTask()?.type !== "Fight") return false;
      try { collectTaskForm(); } catch (error) { showError(error); return false; }
    }
    const params = manual ? manual.params : selectedTask().params;
    const result = rounds(params, Boolean(manual));
    if (!result?.remainder || (action === "down" && !result.down)) return false;
    const [key, value] = action === "down" ? ["times", result.down] : ["series", 0];
    if (manual) {
      const input = manual.field(key);
      if (input.disabled) return false;
      input.value = String(value);
    } else {
      // Don't collect a synthetic form change: doing so would materialize
      // unrelated defaults (including resource switches) in old profiles.
      params[key] = value;
      renderEditor();
      renderTasks();
      scheduleSave();
    }
    return true;
  };
})();
