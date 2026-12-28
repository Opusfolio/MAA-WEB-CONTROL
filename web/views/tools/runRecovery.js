// Read only projected steps. A second StartUp can also be a normal startup
// retry. Only the interrupted step and its adjacent receipts can identify it.
const loginStates = { recovered: "受阻项已恢复", pending: "等待确认", check: "需核对" };

function loginSequence(steps, first) {
  const index = steps.indexOf(first);
  const wake = steps[index + 1], retry = steps[index + 2];
  if (!first.started_at || !first.ended_at || first.attempt !== 1 || first.target ||
      !["Recruit", "Infrast", "Fight", "Mall", "Award"].includes(first.kind) ||
      wake?.kind !== "StartUp" || wake.order === first.order || wake.attempt < 2) return {};
  const startups = steps.filter(s => s.kind === "StartUp" && s.order === wake.order);
  const prior = startups.at(-2);
  if (startups.at(-1) !== wake || prior?.status !== "completed" || prior.attempt + 1 !== wake.attempt) return {};
  if (wake.status !== "completed" || retry?.kind !== first.kind || retry.order !== first.order ||
      retry.target || retry.attempt !== first.attempt + 1 ||
      steps.some(s => s !== first && s !== retry && s.kind === first.kind && s.order === first.order)) return { wake };
  return { wake, retry };
}

function runLoginEvidence(run) {
  if (run.simulated !== false || run.source !== "scheduled" || !run.schedule) return null;
  const interruptions = run.steps.filter(s => s.reason === "login_expired");
  if (!interruptions.length) return null;
  const first = interruptions[0];
  // Do not splice receipts together across missing or discarded steps.
  const incomplete = run.omitted !== 0;
  const { wake, retry } = incomplete ? {} : loginSequence(run.steps, first);
  // The runner confirms recovery separately, after checking the ledger. Both
  // completed chains alone (e.g. a crash between writes) are insufficient.
  const confirmed = first.status === "recovered" && retry?.status === "completed" &&
    run.steps.filter(s => s.status === "recovered").length === 1;
  const again = interruptions.length > 1 ? interruptions.at(-1) : null;
  const pending = run.status === "running" && ![wake, retry].some(s => s && ["failed", "unconfirmed", "stopped"].includes(s.status));
  const state = again || incomplete ? "check" : confirmed ? "recovered" : pending ? "pending" : "check";
  return { first, wake, retry, again, confirmed, state, incomplete };
}

function renderRunLogin(login, asOf) {
  if (!login) return "";
  const { first, wake, retry, again, confirmed, state } = login;
  const name = step => `第 ${step.order} 步 · ${escapeHtml(runKinds[step.kind])}${step.target ? ` · 库存目标 #${step.target}` : ""}`;
  const receipt = (label, step) => {
    if (!step) return `未见${label}回执`;
    const duration = runDuration(step, asOf);
    return `${label}：${runStepStatuses[step.status]}${duration ? `（${duration}）` : ""}`;
  };
  const stages = [login.incomplete ? "步骤记录不完整，无法核对重登与重试。" : receipt("重登", wake)];
  if (wake) stages.push(receipt("重试", retry));
  const note = again ? `${confirmed ? "前一项重试成功，但" : ""}${name(again)}再次登录失效。` :
    !confirmed && retry?.status === "completed" ? "有重试完成回执，尚未确认恢复。" : "";
  return `<section class="runLogin" data-login-state="${state}" aria-label="定时登录恢复">
    <div><strong>${loginStates[state]}</strong><span>${name(first)} · 登录失效</span></div>
    <div>${stages.map(text => `<span>${text}</span>`).join("")}</div>
    ${note ? `<small>${note}</small>` : ""}
    ${state === "check" ? "<small>请先核对游戏状态和本轮消耗，避免重复操作。</small>" : ""}</section>`;
}

function loginTrend(runs) {
  const counts = { recovered: 0, pending: 0, check: 0 };
  let total = 0;
  for (const run of runs) {
    const login = runLoginEvidence(run);
    if (!login) continue;
    counts[login.state]++;
    total++;
  }
  if (!total) return "";
  const labels = Object.entries(counts).map(([state, n]) => `${loginStates[state]} ${n}`);
  return `<p>定时登录失效 ${total} 轮 · ${labels.join(" · ")}</p>`;
}
