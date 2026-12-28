// Only ever clone the reviewed projection. No JSON file parsing, profile writes,
// plan selection or rotation here. All indices in the model are zero-based.
function blankShiftPlan(active) {
  // Missing and [] are not equivalent: explicitly request no staffing changes.
  return {rooms:Object.fromEntries(active.map(key => [key, []]))};
}

function makeShiftDraft(facilities, plans = null, selected = null) {
  const active = activeShiftFacilities(facilities);
  // Older resources may still be previewed in fixed mode, but never expand
  // an unbounded list of their legacy periods into editable DOM controls.
  if (plans) {
    shiftDraftDocument({plans});
    if (plans.some(p => p.period?.length > 32)) throw new Error("每班最多可编辑 32 个时段，请先在副本中精简原排班。");
  }
  return {
    plans:plans ? JSON.parse(JSON.stringify(plans)) : [blankShiftPlan(active)], active,
    index:plans && Number.isInteger(selected) && plans[selected] ? selected : 0,
    tab:"period", key:active[0] || "manufacture", room:0, group:0, dirty:false
  };
}

function shiftDraftDocument(draft) {
  const text = JSON.stringify({plans:draft.plans});
  if (new TextEncoder().encode(text).length > 128 * 1024) throw new Error("排班超过编辑上限 128 KiB，请减少班次或名单后再核对。");
  return text;
}

// The server reorders object fields, but array order and exact spellings matter.
function sameShiftProjection(a, b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every(k => Object.hasOwn(b, k) && sameShiftProjection(a[k], b[k]));
}

function moveShiftItem(items, index, delta) {
  const next = index + delta;
  if (!items?.[index] || !items[next]) return index;
  [items[index], items[next]] = [items[next], items[index]];
  return next;
}

function shiftDraftAction(d, action, pos) {
  const plan = d.plans[d.index], rooms = plan.rooms[d.key];
  const count = rooms?.length || 0, groups = plan.groups || [];
  const drone = plan.drones;
  switch (action) {
    case "add": case "copy":
      if (d.plans.length >= 32) return false;
      if (action === "copy") {
        shiftDraftDocument({plans:[...d.plans, plan]});
        d.plans.splice(d.index + 1, 0, JSON.parse(JSON.stringify(plan)));
        d.index++;
      } else d.index = d.plans.push(blankShiftPlan(d.active)) - 1;
      break;
    case "remove":
      if (d.plans.length <= 1) return false;
      d.plans.splice(d.index, 1);
      d.index = Math.min(d.index, d.plans.length - 1);
      break;
    case "earlier": case "later":
      d.index = moveShiftItem(d.plans, d.index, action === "earlier" ? -1 : 1);
      return true;
    case "addPeriod":
      if (plan.period?.length >= 32) return false;
      (plan.period ??= []).push(["", ""]);
      return true;
    case "removePeriod":
      if (!Number.isInteger(pos) || !plan.period?.[pos]) return false;
      plan.period.splice(pos, 1);
      return true;
    case "addGroup":
      d.group = (plan.groups ??= []).push({name:"", operators:[]}) - 1;
      return true;
    case "removeGroup":
      if (!groups[d.group]) return false;
      groups.splice(d.group, 1);
      d.group = Math.max(0, Math.min(d.group, groups.length - 1));
      return true;
    case "upGroup": case "downGroup":
      d.group = moveShiftItem(groups, d.group, action === "upGroup" ? -1 : 1);
      return true;
    case "addRoom":
      if (count >= 9) return false;
      d.room = (plan.rooms[d.key] ??= []).push({}) - 1;
      return true;
    case "popRoom":
      if (!count) return false;
      if (drone && drone.enable !== false && drone.room === d.key && (drone.index ?? 1) >= count) {
        throw new Error("末间是无人机目标，请先调整或关闭本班无人机。");
      }
      rooms.pop();
      d.room = Math.max(0, count - 2);
      return true;
    case "empty":
      if (rooms) return false;
      plan.rooms[d.key] = [];
      return true;
    case "unset":
      if (rooms?.length !== 0) return false;
      delete plan.rooms[d.key];
      return true;
    default: return false;
  }
  d.group = d.room = 0;
  return true;
}

function setShiftDraftField(d, field, value, pos) {
  const plan = d.plans[d.index], room = plan.rooms[d.key]?.[d.room], group = plan.groups?.[d.group];
  // Newlines delimit entries. Punctuation, spaces, order and repeats are significant.
  const names = () => value.split(/\r\n?|\n/).filter(line => line !== "");
  switch (field) {
    case "name":
      if (value.trim()) plan.name = value.trim();
      else delete plan.name;
      break;
    case "start": case "end":
      if (!Number.isInteger(pos) || !plan.period?.[pos]) return false;
      plan.period[pos][field === "start" ? 0 : 1] = value;
      break;
    case "groupName": case "members":
      if (!group) return false;
      if (field === "groupName") group.name = value;
      else group.operators = names();
      break;
    case "operators": case "candidates": case "operatorsA": case "operatorsB":
      if (!room || (["operatorsA", "operatorsB"].includes(field) && d.key !== "training")) return false;
      room[field] = names();
      break;
    case "skip": case "autofill": case "sort": case "use_operator_groups":
      if (!room || typeof value !== "boolean") return false;
      room[field] = value;
      break;
    case "product":
      if (!room || !["manufacture", "trading"].includes(d.key)) return false;
      if (value) room.product = value;
      else delete room.product;
      break;
    case "drones": case "Fiammetta":
      if (typeof value !== "boolean") return false;
      (plan[field] ??= {}).enable = value;
      break;
    case "droneRoom": case "droneIndex": case "droneOrder": case "fiaTarget": case "fiaOrder": {
      const item = field.startsWith("fia") ? plan.Fiammetta : plan.drones;
      if (!item || item.enable === false) return false;
      if (field === "droneRoom") item.room = value;
      else if (field === "droneIndex") item.index = Number(value);
      else if (field === "fiaTarget") item.target = value;
      else item.order = value;
      break;
    }
    default: return false;
  }
  return true;
}
