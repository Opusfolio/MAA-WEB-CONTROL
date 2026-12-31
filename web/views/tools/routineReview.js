// Evidence only. Don't turn a chain's completion into a purchase, a hire, or a reward claim.
function renderMonthlyReceipts(data) {
  if (!data?.ledger_available || !data.monthly_exchanges ||
      typeof data.game_day !== "string" || !/^\d{4}-\d\d-\d\d$/.test(data.game_day)) return "";
  const month = data.game_day.slice(0, 7);
  const groups = [];
  for (const store of ["green", "yellow", "red"]) {
    const entry = data.monthly_exchanges[store];
    if (entry?.month !== month || !Array.isArray(entry.items)) continue;
    const keys = Object.keys(AWARD_EXCHANGES).filter(key => key.startsWith(store + "_") && entry.items.includes(key));
    if (keys.length && keys.length === entry.items.length) {
      groups.push(`<li>${keys.map(key => AWARD_EXCHANGES[key]).join("、")}</li>`);
    }
  }
  if (!groups.length) return "";
  return `<div class="monthlyReceipts"><strong>${month} · 已收到商店完成回执</strong>
    <ul>${groups.join("")}</ul><p class="formNote">本月再运行相同的商店选项时会跳过。更改该商店的商品组合后，运行前需重新确认。</p></div>`;
}

function renderRoutineHistory(records) {
  const empty = '<p>暂无信用或奖励回执。升级前的记录不会补算。</p>';
  if (!Array.isArray(records)) return empty;
  const status = new Map([["completed", "链已完成"], ["failed", "链失败"], ["stopped", "链已停止"], ["unconfirmed", "未收到终态"]]);
  const shop = new Map([["visit_friends", "访问好友"], ["credit_fight", "信用作战 OF-1"], ["mall", "信用交易所"]]);
  const awards = new Map(AWARD_FIELDS.map(([, key, title]) => [key, title]));
  const monthly = new Map(Object.entries(AWARD_EXCHANGES));
  for (const [key, label] of monthly) awards.set(key, label);
  const rows = [];
  const day = text => typeof text === "string" && /^\d{4}-\d\d-\d\d$/.test(text) ? text : "";
  for (const row of records.slice(-40).reverse()) {
    if (!row || !Array.isArray(row.steps) || !Array.isArray(row.seen) || !status.has(row.status) ||
        !["Mall", "Award"].includes(row.kind) || !day(row.day)) continue;
    const mall = row.kind === "Mall", choices = mall ? shop : awards;
    const visitFailed = mall && row.visit_failed === true && row.steps.includes("visit_friends");
    const items = [];
    let missing = false;
    for (const [key, label] of choices) {
      if (!row.steps.includes(key)) continue;
      let text = row.seen.includes(key) ? "已进入流程" : "未确认进入";
      if (!mall && monthly.has(key)) {
        const reason = row.incomplete?.[key.split("_")[0]];
        if (!row.seen.includes(key)) missing = true;
        text = row.seen.includes(key) ? "已收到商店完成回执" :
          reason === "underfunded" ? "凭证不足" : reason === "unrecognized" ? "余额识别失败" : "未收到商店完成回执";
      }
      if (mall && key !== "mall") {
        const date = day(row.confirmed_days?.[key]);
        const result = key === "credit_fight" ? "已收到三星结算" : "已收到访问完成节点";
        text = row.seen.includes(key) && date ? `${result} · ${date}` : "未收到完成节点";
        if (key === "visit_friends" && visitFailed) {
          text = row.seen.includes(key) && date ? `${text}，同时收到访友错误，请核对` : "访问好友失败，未收到完成节点";
        }
      }
      items.push(`<li>${label}：${text}</li>`);
    }
    if (!items.length) continue;
    if (mall) {
      const phases = [];
      if (row.steps.includes("shopping")) {
        if (row.steps.includes("priority")) phases.push("优先");
        const limits = [];
        if (row.steps.includes("only_buy_discount")) limits.push("仅折扣");
        if (row.steps.includes("reserve_max_credit")) limits.push("购买前 ≤300 停止");
        phases.push(limits.length ? `普通（${limits.join("、")}）` : "普通");
        if (row.steps.includes("force_shopping_if_credit_full")) phases.push("溢出");
      }
      items.push(`<li>购物许可：${phases.join(" → ") || "未开启"}</li>`);
      if (row.credit_full === true && row.steps.includes("only_buy_discount") && !row.steps.includes("force_shopping_if_credit_full")) {
        items.push("<li>收到折扣停止时信用仍溢出的提示。</li>");
      }
    }
    const time = typeof row.started_at === "string" && Number.isFinite(Date.parse(row.started_at)) ?
      new Date(row.started_at).toLocaleString("zh-CN", {hour12:false}) : "时间未知";
    let result = missing && row.status === "completed" ? "月度兑换待核实" : status.get(row.status);
    if (visitFailed) result += " · 访友异常";
    rows.push(`<details data-routine="${row.kind}"><summary>${mall ? "信用收支" : "领取奖励"} · ${escapeHtml(time)} · ${result}</summary>
      <p>开始时游戏日 ${day(row.day)}</p><ul>${items.join("")}</ul></details>`);
  }
  if (!rows.length) return empty;
  return `<section class="routineHistory"><p class="formNote">最近 40 项，时间按浏览器本地显示。只展示实际下发的选项及已收到的节点，不证明奖励到账、抽取结果或信用收支。缺少回执不代表未执行。</p>${rows.join("")}</section>`;
}
