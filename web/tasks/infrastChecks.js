// Local to a single sanitized shift. No roster lookup, persistence or dispatch decisions.
// If even one distinct listed name per position is impossible, show the shortage
// in the affected subset, not a guessed allocation or a list of 'failed' rooms.
function shiftShortage(positions) {
  const owner = new Map(), unmatched = [];
  function assign(position, seen) {
    for (const name of position.names) {
      if (seen.has(name)) continue;
      seen.add(name);
      if (!owner.has(name) || assign(owner.get(name), seen)) {
        owner.set(name, position);
        return true;
      }
    }
    return false;
  }
  for (const p of positions) if (!assign(p, new Set())) unmatched.push(p);
  if (!unmatched.length) return null;

  // Alternating reachability from all unmatched positions gives the witness.
  const affected = new Set(unmatched), names = new Set();
  for (const p of affected) {
    for (const name of p.names) {
      names.add(name);
      if (owner.has(name)) affected.add(owner.get(name));
    }
  }
  return { places:positions.filter(p => affected.has(p)), available:names.size, deficit:affected.size - names.size };
}

function checkShiftRoster(plan, facilities) {
  const groups = new Map(), positions = [], issues = [];
  for (const group of plan.groups || []) {
    // Legacy resources can contain ambiguous definitions. Don't pick one.
    groups.set(group.name, groups.has(group.name) ? null : group.operators);
  }
  const note = (kind, label, places) => issues.push({kind, label, places});
  let budget = 8192;
  function addList(p, list, label, primary = false) {
    budget -= list.length;
    if (budget < 0) return;
    const seen = new Set(), repeated = new Set();
    for (const name of list) {
      if (seen.has(name)) repeated.add(name);
      seen.add(name);
      p.names.add(name);
      if (primary) p.primary.add(name);
    }
    for (const name of repeated) note("repeat", `${label}内重复：${name}`, [p]);
  }
  for (const key of activeShiftFacilities(facilities)) {
    for (const [index, room] of (plan.rooms[key] || []).entries()) {
      if (room.skip) continue;
      const place = (role = "") => ({ key, index, role, names:new Set(), primary:new Set(),
        compare:!room.autofill });
      const operators = room.operators || [], candidates = room.candidates || [];
      if (key === "training") {
        if (operators.length || candidates.length) note("ignored", "训练室只读取协助位和训练位候选，请核对通用名单", [place()]);
        for (const [field, role] of [["operatorsA", "协助位"], ["operatorsB", "训练位"]]) {
          if (!room[field]?.length) continue;
          const p = place(role);
          addList(p, room[field], role);
          positions.push(p);
        }
      } else {
        const p = place();
        if (room.use_operator_groups) {
          // Group references form a set; alternatives in one room are not simultaneous posts.
          for (const ref of new Set(operators)) {
            const members = groups.get(ref);
            if (!members?.length) {
              budget--;
              note("group", `编组未定义、同名或为空：${ref}`, [p]);
              p.compare = false;
            } else addList(p, members, `编组「${ref}」`);
            if (budget < 0) break;
          }
        } else addList(p, operators, "主名单", true);
        addList(p, candidates, "备选");
        for (const name of new Set(candidates)) if (p.primary.has(name)) note("repeat", `主备同名：${name}`, [p]);
        if (p.names.size) positions.push(p);
      }
      if (budget < 0) return { limited:true, issues:[], checked:0 };
    }
  }

  const locations = new Map();
  for (const p of positions) {
    for (const name of p.names) {
      if (!locations.has(name)) locations.set(name, []);
      locations.get(name).push(p);
    }
  }
  for (const [name, places] of locations) {
    if (places.length < 2) continue;
    const direct = places.filter(p => p.primary.has(name));
    if (direct.length > 1) note("primary", `主名单跨房重复：${name}`, direct);
    if (direct.length < places.length) note("possible", `候选或编组可能共用：${name}`, places);
  }
  const checked = positions.filter(p => p.compare);
  const short = shiftShortage(checked);
  if (short) issues.unshift({kind:"shortage", places:short.places,
    label:`名单缺口：以下 ${short.places.length} 处只有 ${short.available} 个不同名字，若每处至少用 1 名不同干员，至少还差 ${short.deficit} 名`});
  return { limited:false, issues, checked:checked.length };
}

function shiftCheckLabel(check) {
  if (check.limited) return "名单过大，未核对";
  return check.issues.length ? `人员提示 ${check.issues.length} 条` : "";
}

function renderShiftChecks(check) {
  if (check.limited) return '<p class="shiftWarn">本班展开后的名单超过 8192 项，未做同名和缺口核对，请手动检查。</p>';
  const placeButton = p => `<button type="button" data-shift-go="${p.key}:${p.index}">${shiftFacilities.get(p.key)[1]} ${p.index + 1} 号${p.role}</button>`;
  const rows = check.issues.slice(0, 24).map(({kind, label, places}) =>
    `<li data-shift-issue="${kind}"><strong>${escapeHtmlFallback(label)}</strong>
      <div>${places.slice(0, 6).map(placeButton).join("")}${places.length > 6 ? `另 ${places.length - 6} 处` : ""}</div></li>`).join("");
  const scope = check.checked ? `缺口核对：${check.checked} 处明确名单` : "没有可用于缺口核对的明确名单";
  const note = rows ? " · 点房号定位" : check.checked ? "。未发现所查的同名或缺口，不代表人手充足。" : "。";
  return `<section class="shiftChecks" aria-label="本班人员核对"><p>${scope}${note}</p>
    ${rows ? `<ul>${rows}</ul>` : ""}${check.issues.length > 24 ? `<p>仅列前 24 条，另 ${check.issues.length - 24} 条请对照原名单。</p>` : ""}</section>`;
}
