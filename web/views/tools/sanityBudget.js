// A scenario calculator, not a current balance. Never read the last pre-battle
// observation or subtract aggregate costs: neither is a post-battle snapshot.
const sanityTickSeconds = 360;

function sanityInputs(fields) {
  function integer(text, label, minimum, maximum) {
    if (typeof text !== "string" || !/^\d{1,5}$/.test(text) || Number(text) < minimum || Number(text) > maximum) {
      throw new Error(`${label}请填 ${minimum}–${maximum} 的整数。`);
    }
    return Number(text);
  }
  const balance = integer(fields.balance, "当前理智", 0, 9999);
  const capacity = integer(fields.capacity, "自然上限", 1, 9999);
  const reserve = integer(fields.reserve, "保留理智", 0, 9999);
  const tick = fields.tick === "" ? null : integer(fields.tick, "下次恢复倒计时（秒）", 1, sanityTickSeconds);
  if (balance >= capacity && tick !== null) throw new Error("达到或超过上限时不自然恢复，请清空倒计时。");
  if (!Array.isArray(fields.slots) || fields.slots.length > 12) throw new Error("最多试算 12 个时段。");
  let previous = 0;
  const slots = fields.slots.map((s, i) => {
    const label = `第 ${i + 1} 段：`;
    const minutes = integer(s.minutes, label + "距离起点的分钟数", 0, 10080);
    if (minutes < previous) throw new Error(label + "请按距离起点的分钟数从小到大填写，同一时刻逐行扣除。");
    previous = minutes;
    return {at:minutes * 60, cost:integer(s.cost, label + "单场理智", 1, 9999),
      goal:integer(s.goal, label + "目标场次", 1, 9999), series:integer(s.series, label + "每轮场次", 1, 10)};
  });
  return {balance, capacity, reserve, tick, slots};
}

function sanityForecast(fields) {
  const {balance, capacity, reserve, tick, slots} = sanityInputs(fields);
  // Keep each initial phase through the whole plan. A branch that hit the cap
  // must restart its timer after spending; a branch still recovering must not.
  const phases = balance >= capacity ? [null] : tick === null ?
    Array.from({length:sanityTickSeconds}, (_, i) => i + 1) : [tick];
  const paths = phases.map(next => ({next, value:balance, idle:0}));
  const bounds = key => {
    const values = paths.map(p => p[key]);
    return [Math.min(...values), Math.max(...values)];
  };
  const reach = (p, target, now) => p.value >= target ? now : p.next + (target - p.value - 1) * sanityTickSeconds;
  const initialFull = paths.map(p => reach(p, capacity, 0));
  let previous = 0, spent = 0, total = 0;
  const rows = slots.map(({at, cost, goal, series}) => {
    let headroom = 0;
    const free = Math.max(0, bounds("value")[0] - reserve);
    for (const p of paths) {
      const untilFull = reach(p, capacity, previous);
      p.paused = Math.max(0, at - untilFull);
      p.idle += p.paused;
      // A hypothetical extra point spent at the start of this wait delays
      // capping by one tick, but an overfilled balance must clear its excess first.
      if (p.paused) headroom = Math.max(headroom, Math.max(0, p.value - capacity) + Math.ceil(p.paused / sanityTickSeconds));
      p.gained = 0;
      if (p.next !== null && p.next <= at) {
        const gain = Math.min(capacity - p.value, 1 + Math.floor((at - p.next) / sanityTickSeconds));
        p.gained = gain;
        p.value += gain;
        p.next = p.value === capacity ? null : p.next + gain * sanityTickSeconds;
      }
    }
    const before = bounds("value");
    // Spend the same affordable whole rounds on every path. Higher balances
    // are not permission to assume an extra round was spent in the next slot.
    const perRound = cost * series;
    const rounds = Math.min(Math.floor(goal / series), Math.floor(Math.max(0, before[0] - reserve) / perRound));
    const count = rounds * series, use = count * cost;
    const threshold = perRound + reserve;
    const need = count + series <= goal ? threshold + use - before[0] : 0;
    spent += use;
    total += count;
    for (const p of paths) {
      p.value -= use;
      if (p.value < capacity && p.next === null) p.next = at + sanityTickSeconds;
      p.fullAt = reach(p, capacity, at);
      if (need && threshold <= capacity) p.readyAt = reach(p, threshold, at);
    }
    previous = at;
    return {at, before, count, rounds, goal, series, use, after:bounds("value"), paused:bounds("paused"),
      gained:bounds("gained"), headroom:headroom <= free ? headroom : null,
      fullAt:bounds("fullAt"), remainder:goal % series, need,
      readyAt:need && threshold <= capacity ? bounds("readyAt") : null};
  });
  return {balance, capacity, reserve, uncertain:phases.length > 1,
    firstFull:[initialFull[0], initialFull.at(-1)], rows, total, spent, idle:bounds("idle"), remaining:bounds("value"),
    gained:bounds("value").map(value => value + spent - balance)};
}
