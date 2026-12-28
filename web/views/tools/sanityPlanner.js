// The dialog owns all input. No task references, server calls, timers or storage.
function sanityDuration(seconds) {
  const pieces = [[86400,"天"], [3600,"小时"], [60,"分"], [1,"秒"]];
  const text = [];
  for (const [size, unit] of pieces) {
    if (seconds >= size) text.push(`${Math.floor(seconds / size)} ${unit}`);
    seconds %= size;
  }
  return text.join(" ") || "0 秒";
}

function sanityInstant(ms) {
  const t = new Date(ms), offset = -t.getTimezoneOffset();
  const two = value => String(value).padStart(2,"0");
  const date = [t.getFullYear(), two(t.getMonth()+1), two(t.getDate())].join("-");
  const time = [t.getHours(), t.getMinutes(), t.getSeconds()].map(two).join(":");
  const zone = `${offset < 0 ? "-" : "+"}${two(Math.floor(Math.abs(offset)/60))}:${two(Math.abs(offset)%60)}`;
  return `${date} ${time} UTC${zone}`;
}

function sanityResult(plan, anchor) {
  const range = ([low, high], render = String) => low === high ? render(low) : `${render(low)} 至 ${render(high)}`;
  const at = s => sanityInstant(anchor + s * 1000);
  const paused = row => row.paused[1] ? `<p class="sanityWarn">本段等待中，满额暂停恢复 ${range(row.paused, sanityDuration)}。</p>
    <p>${row.headroom === null ? "保留理智后，只靠等待开始时的一次消耗无法保证全程恢复，可缩短间隔。" :
      `若要避免本段暂停，等待开始时至少要额外消耗 ${row.headroom} 点。这是假设，不计入预算；改变安排后请重新试算。`}</p>` : "";
  const summary = plan.rows.length ? `<p>共可安排 <b>${plan.total} 场</b> · 自然恢复 ${range(plan.gained)} · 支出 ${plan.spent} · 结束余 ${range(plan.remaining)}</p>
    <p>截至末段累计满额暂停 ${range(plan.idle, sanityDuration)}。这是暂停时长，不是已损失的理智点数。</p>` : "";
  const rows = plan.rows.map((row, i) => `<section class="sanityRow">
    <h3>第 ${i+1} 段 · ${row.at ? `起点后 ${sanityDuration(row.at)}` : "起点"}</h3>
    <small>${at(row.at)}</small>
    <p>等待中恢复 ${range(row.gained)} · 预计段前 ${range(row.before)} · 目标 ${row.goal} 场 · 预算 ${row.count} 场（${row.rounds} 轮 × ${row.series}）</p>
    <p>支出 ${row.use} · 段后余 <strong>${range(row.after)}</strong></p>
    ${row.remainder ? `<p class="sanityWarn">目标中有 ${row.remainder} 场不足一整轮，不计入预算。</p>` : ""}
    ${row.need ? `<p class="sanityWarn">按余额下限并留足预留量，再打一整轮还差 ${row.need} 理智。${row.readyAt ?
      `若不再消耗，预计攒够时间：${range(row.readyAt, at)}。` : "整轮费用加保留量超过自然上限，只等待恢复不够。"}</p>` : ""}
    ${row.before[0] < plan.reserve ? '<p class="sanityWarn">可能低于保留量，本段不安排消耗。</p>' : ""}
    ${paused(row)}
    ${row.after[0] >= plan.capacity ? '<p class="sanityWarn">本段后仍满额，降至上限以下才会继续恢复。</p>' :
      `<p>此后若不再消耗，预计满额：${range(row.fullAt, at)}。</p>`}
  </section>`).join("");
  return `<section class="sanitySummary"><h3>手填快照 · ${plan.balance} / ${plan.capacity}</h3>
    <small>试算起点 ${at(0)}（浏览器本地时间），不会实时更新。</small>
    ${plan.balance >= plan.capacity ? `<p class="sanityWarn">已${plan.balance > plan.capacity ? `超出上限 ${plan.balance-plan.capacity}` : "满额"}，自然恢复暂停；至少消耗 ${plan.balance - plan.capacity + 1} 点才可恢复。</p>` :
      `<p>若不消耗，预计 ${range(plan.firstFull, sanityDuration)} 后满额。</p><p>${range(plan.firstFull, at)}</p>`}
    ${plan.uncertain ? "<p>未填倒计时，按 1–360 秒分别推算；场次取所有情形都负担得起的整轮数。</p>" : ""}
    ${summary}</section>${rows}`;
}

let sanityOpener = null;

function closeSanityPlanner() {
  if (!sanityOpener) return;
  const opener = sanityOpener;
  sanityOpener = null;
  const dialog = $("sanityDialog");
  if (!dialog) return;
  dialog.oncancel = dialog.onclose = dialog.onclick = dialog.oninput = dialog.onchange = null;
  if (dialog.open) dialog.close();
  dialog.replaceChildren();
  if (opener.isConnected) opener.focus({preventScroll:true});
}

function openSanityPlanner(button) {
  const dialog = $("sanityDialog");
  if (button.disabled || !button.isConnected || !dialog?.showModal || dialog.open) return;
  const field = (key, label, value = "") => `<label>${label}<input data-sanity-field="${key}" type="text" inputmode="numeric" autocomplete="off" value="${value}"></label>`;
  dialog.innerHTML = `<header><h2 id="sanityTitle">理智规划</h2><button type="button" id="sanityClose">关闭</button></header>
    <div id="sanityBody" tabindex="0">
      <p id="sanityHint">手填此刻的游戏读数。战报只留战前读数，不能当当前余额。本页不读取游戏、不改任务或定时，关闭清空。</p>
      <div class="sanityFields">${field("balance","当前理智")}${field("capacity","自然上限")}
        ${field("tick","到下一点（秒，可留空）")}${field("reserve","每段保留理智","0")}</div>
      <p>每 6 分钟恢复 1 点，满额暂停，降至上限以下重新计时。只算自然恢复，不计药石、升级或其他消耗。</p>
      <h3>分时预算（可选）</h3><p>最多 12 段，填从起点算起的分钟数，0 表示立即。各段按顺序先恢复、再一次扣除预算，不计作战时长。每轮填 1 表示按单场估算。</p>
      <div id="sanitySlots"></div>
      <div class="sanityActions"><button type="button" id="sanityAdd">添加时段</button><button type="button" id="sanityCompute">以此刻试算</button></div>
      <p id="sanityStatus" role="status"></p><div id="sanityOutput" tabindex="-1"></div>
    </div>`;
  const slots = $("sanitySlots"), output = $("sanityOutput"), status = $("sanityStatus"), add = $("sanityAdd");
  function invalidate() {
    output.replaceChildren();
    status.textContent = "";
  }
  function sync() {
    invalidate();
    add.disabled = slots.children.length >= 12;
    [...slots.children].forEach((row, i) => { row.querySelector("legend").textContent = `第 ${i+1} 段`; });
  }
  function values(container) {
    return Object.fromEntries([...container.querySelectorAll("[data-sanity-field]")].map(el => [el.dataset.sanityField, el.value]));
  }
  dialog.oninput = dialog.onchange = invalidate;
  dialog.oncancel = e => { e.preventDefault(); closeSanityPlanner(); };
  dialog.onclose = () => { if (!dialog.open) closeSanityPlanner(); };
  dialog.onclick = e => {
    const hit = e.target.closest("button");
    if (!hit || !dialog.contains(hit) || hit.disabled) return;
    if (hit.id === "sanityClose") return closeSanityPlanner();
    if (hit === add && slots.children.length < 12) {
      const row = document.createElement("fieldset");
      row.innerHTML = `<legend></legend><div class="sanityFields">${field("minutes","起点后几分钟")}${field("cost","单场理智")}
        ${field("goal","目标场次")}${field("series","每轮场次（1–10）","1")}</div><button type="button" data-sanity-remove>删除本段</button>`;
      slots.append(row);
      sync();
      row.querySelector("input").focus();
    } else if (hit.hasAttribute("data-sanity-remove")) {
      hit.closest("fieldset").remove();
      sync();
      add.focus();
    } else if (hit.id === "sanityCompute") {
      invalidate();
      const input = values(dialog.querySelector(".sanityFields"));
      input.slots = [...slots.children].map(values);
      try {
        const anchor = Math.floor(Date.now()/1000) * 1000;
        output.innerHTML = sanityResult(sanityForecast(input), anchor);
        status.textContent = "按手填读数试算，不代表可执行或已执行。";
        output.focus({preventScroll:true});
        status.scrollIntoView({block:"start"});
      } catch (error) { status.textContent = error.message; }
    }
  };
  sanityOpener = button;
  dialog.showModal();
  dialog.querySelector("input").focus();
}
