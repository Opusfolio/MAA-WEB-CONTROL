// Evidence only. Don't turn a chain's completion into a purchase, a hire, or a reward claim.
function renderRoutineHistory(records) {
  const empty = '<p>暂无信用或奖励回执。升级前的记录不会补算。</p>';
  if (!Array.isArray(records)) return empty;
  const status = new Map([["completed", "链已完成"], ["failed", "链失败"], ["stopped", "链已停止"], ["unconfirmed", "未收到终态"]]);
  const shop = new Map([["visit_friends", "访问好友"], ["credit_fight", "信用作战 OF-1"], ["mall", "信用交易所"]]);
  const awards = new Map(AWARD_FIELDS.map(([, key, title]) => [key, title]));
  const rows = [];
  const day = text => typeof text === "string" && /^\d{4}-\d\d-\d\d$/.test(text) ? text : "";
  for (const row of records.slice(-40).reverse()) {
    if (!row || !Array.isArray(row.steps) || !Array.isArray(row.seen) || !status.has(row.status) ||
        !["Mall", "Award"].includes(row.kind) || !day(row.day)) continue;
    const mall = row.kind === "Mall", choices = mall ? shop : awards;
    const items = [];
    for (const [key, label] of choices) {
      if (!row.steps.includes(key)) continue;
      let text = row.seen.includes(key) ? "已进入流程" : "未确认进入";
      if (mall && key !== "mall") {
        const date = day(row.confirmed_days?.[key]);
        const result = key === "credit_fight" ? "已收到三星结算" : "已收到访问完成节点";
        text = row.seen.includes(key) && date ? `${result} · ${date}` : "未收到完成节点";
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
    rows.push(`<details data-routine="${row.kind}"><summary>${mall ? "信用收支" : "领取奖励"} · ${escapeHtml(time)} · ${status.get(row.status)}</summary>
      <p>开始时游戏日 ${day(row.day)}</p><ul>${items.join("")}</ul></details>`);
  }
  if (!rows.length) return empty;
  return `<section class="routineHistory"><p class="formNote">最近 40 项，时间按浏览器本地显示。只展示实际下发的选项及已收到的节点，不证明奖励到账、抽取结果或信用收支。缺少回执不代表未执行。</p>${rows.join("")}</section>`;
}
