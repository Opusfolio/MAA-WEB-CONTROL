"""Plan Copilot jobs without loading a core or using the network."""
from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .copilot_files import MAX_BATCH, MAX_JOBS, CopilotFileError, read_document, store_document
from .copilot_paradox import ParadoxCatalogue


class CopilotChanged(ValueError):
    pass


def _text(value: Any, limit: int = 128) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= limit or not value.strip() or any(
            unicodedata.category(c) in {'Cc', 'Cf', 'Cs'} for c in value):
        raise CopilotFileError('请检查关卡、干员名或作业路径中是否有空值、超长或隐藏字符。')
    if value.strip() != value:
        raise CopilotFileError('请去除名称或路径首尾的空白。')
    return value


def _requirements(raw: Any) -> dict:
    """Preview only explicit numeric requirements without changing the job document."""
    if not isinstance(raw, dict):
        return {"invalid": True}
    limits = {"elite": 2, "level": 90, "skill_level": 10, "module": 5, "module_level": 3, "potential": 6}
    shown = {}
    for key, maximum in limits.items():
        value = raw.get(key, -1)
        if type(value) is not int or not -1 <= value <= maximum:
            shown["invalid"] = True
        elif value != -1 or (key == "elite" and key in raw):
            # MaaCore checks explicit elite values (even -1), unlike an omitted field.
            shown[key] = value
    return shown


# MaaCore parse_role_type accepts only these eight case-insensitive names.
_ROLES = {"caster", "medic", "pioneer", "sniper", "special", "support", "tank", "warrior"}


def _operators(values: Any, *, additional: bool = False) -> list[dict]:
    if not isinstance(values, list) or len(values) > (12 if additional else 128):
        raise CopilotFileError('干员列表格式或数量不正确。')
    found, result = set(), []
    for item in values:
        if not isinstance(item, dict):
            raise CopilotFileError('干员记录必须是对象。')
        name = _text(item.get('name'), 64)
        skill = item.get('skill', 0)
        if type(skill) is not int or not 0 <= skill <= 3:
            raise CopilotFileError('干员技能必须是 0 至 3 的整数。')
        key = unicodedata.normalize('NFKC', name).casefold()
        if additional and key in found:
            raise CopilotFileError('追加干员不能重复。')
        operator = {'name': name, 'skill': skill}
        if not additional and item.get("role", "") != "":
            role = item.get("role")
            operator["role"] = (role.capitalize() if isinstance(role, str) and role.isascii()
                                and role.lower() in _ROLES else "Unknown")
        if not additional and 'requirements' in item:
            operator['requirements'] = _requirements(item['requirements'])
        result.append(operator)
        found.add(key)
    return result


def _coords(value: Any, length: int) -> bool:
    return (isinstance(value, list) and len(value) == length and
            all(type(v) is int and -2**31 <= v < 2**31 for v in value) and
            (length != 4 or min(value[2:]) > 0))


def _role_counts(value: Any) -> None:
    if not isinstance(value, dict) or any(not k.strip() or type(v) is not int or not 0 <= v < 2**31
                                          for k, v in value.items()):
        raise CopilotFileError('请检查 tool_men 职业与人数。')


# Exact aliases in v6.23.5 and dev-v2 CopilotConfig::parse_actions. The
# case-insensitive geometry checks below intentionally stay conservative.
_ACTION_TYPES = {
    spelling for name in ('Deploy', 'Skill', 'Retreat', 'SpeedUp', 'BulletTime', 'SkillUsage', 'Output',
                         'SkillDaemon', 'MoveCamera', 'DrawCard', 'CheckIfStartOver', 'ResetStopwatch',
                         'Click', 'Swipe', 'SetUnitLocation')
    for spelling in (name, name.lower(), name.upper(), name.capitalize())
} | {'DoNothing', '部署', '技能', '撤退', '二倍速', '子弹时间', '技能用法', '输出', '打印', '摆完挂机',
     '开摆', '移动镜头', '抽卡', '抽牌', '调配', '调配干员', '检查重开', '重置全局计时器', '点击', '滑动', '设置单位坐标'}


def _action_review(stages: list[dict]) -> dict:
    """Record the first occurrence and total per warning, without copying script text."""
    notes = {}
    resets = waits = 0

    def note(code: str, stage_index: int, step: int) -> None:
        entry = notes.setdefault(code, {'code': code, 'stage': stage_index, 'step': step, 'count': 0})
        entry['count'] += 1

    for index, stage in enumerate(stages, 1):
        armed = False
        for step, item in enumerate(stage['actions'], 1):
            action = item.get('type', 'Deploy')
            if action not in _ACTION_TYPES:
                note('unknown', index, step)
                continue
            if 'timeout' in item and 'skip_if_not_ready' in item:
                note('timeout_conflict', index, step)
                continue
            action = action.lower()
            if action in ('click', '点击') and 'rect' in item and 'location' in item:
                note('prefer_rect', index, step)
            if (action in ('skill', 'retreat', 'skillusage', '技能', '撤退', '技能用法')
                    and 'name' in item and 'location' in item):
                note('prefer_location', index, step)
            elapsed = item.get('elapsed_time', 0)
            if type(elapsed) is not int or not -2**31 <= elapsed < 2**31:
                note('invalid_timer', index, step)
            elif elapsed > 0:
                waits += 1
                if not armed:
                    note('timer_before_reset', index, step)
            # wait_condition runs before the action, even for a reset itself.
            if action in ('resetstopwatch', '重置全局计时器'):
                armed = True
                resets += 1
    return {'resets': resets, 'waits': waits, 'notes': list(notes.values())}


def _actions(document: dict, *, sss: bool = False) -> tuple[int, int, int]:
    actions = document.get('actions')
    if not isinstance(actions, list) or (not actions and not sss) or len(actions) > 10000:
        raise CopilotFileError('缺少有效的动作列表，请检查作业类型和动作格式。')
    inputs = locations = 0
    for i, item in enumerate(actions, 1):
        # An omitted type means Deploy. Do not silently discard unknown actions
        # or rewrite newer fields in the bytes handed to a compatible core.
        if not isinstance(item, dict) or not item:
            raise CopilotFileError(f'第 {i} 个动作必须是非空对象。')
        action = _text(item.get('type', 'Deploy')).lower()
        if action in ('deploy', '部署', 'setunitlocation', '设置单位坐标'):
            _text(item.get('name'))
            if not _coords(item.get('location'), 2):
                raise CopilotFileError(f'第 {i} 个部署或设置单位坐标动作需要两个整数。')
        if action in ('click', '点击'):
            inputs += 1
            if not (_coords(item['rect'], 4) if 'rect' in item else _coords(item.get('location'), 2)):
                raise CopilotFileError(f'第 {i} 个点击动作需要有效区域或坐标。')
        elif action in ('swipe', '滑动'):
            inputs += 1
            if not all(_coords(item.get(key), 4) for key in ('begin', 'end')):
                raise CopilotFileError(f'第 {i} 个滑动动作需要有效的起止区域。')
        elif action in ('setunitlocation', '设置单位坐标'):
            locations += 1
        elif action in ('movecamera', '移动镜头'):
            distance = item.get('distance')
            if not isinstance(distance, list) or len(distance) != 2 or not all(type(n) in (int, float) for n in distance):
                raise CopilotFileError(f'第 {i} 个移动镜头动作缺少有效距离。')
    return len(actions), inputs, locations


def _sss_stage(stage: dict) -> tuple[int, int, int]:
    _text(stage.get('stage_name'))
    strategies = stage.get('strategies')
    if type(stage.get('draw_as_possible')) is not bool or not isinstance(strategies, list):
        raise CopilotFileError('请检查保全关卡的 draw_as_possible 与 strategies。')
    for strategy in strategies:
        if not isinstance(strategy, dict) or not _coords(strategy.get('location'), 2):
            raise CopilotFileError('保全策略缺少有效坐标。')
        _role_counts(strategy.get('tool_men'))
    return _actions(stage, sss=True)


def declared_difficulty(data: dict) -> int:
    """Two protocol flags. Keep an invalid declaration distinct from an omitted one."""
    value = data.get('difficulty', 0)
    return value if type(value) is int and 0 <= value <= 3 else -1


def inspect_job(data: dict, kind: str) -> dict:
    sss = data.get('type') == 'SSS' or 'stages' in data
    if sss != (kind == 'SSSCopilot'):
        raise CopilotFileError('作业内容与保全派驻模式不匹配。')
    stage = _text(data.get('stage_name'))
    stage_names = []
    if sss:
        stages = data.get('stages')
        if not isinstance(stages, list) or not 1 <= len(stages) <= 128 or not all(isinstance(s, dict) for s in stages):
            raise CopilotFileError('保全作业缺少关卡列表。')
        _role_counts(data.get('tool_men'))
        equipment = data.get('equipment', [])
        if not isinstance(equipment, list) or not all(e in ('A', 'a', 'B', 'b') for e in equipment):
            raise CopilotFileError('请检查保全装备选项。')
        actions, inputs, locations = map(sum, zip(*(_sss_stage(s) for s in stages)))
        stage_names = [s['stage_name'] for s in stages]
    else:
        actions, inputs, locations = _actions(data)
    groups = data.get('groups', [])
    if not isinstance(groups, list) or len(groups) > 128:
        raise CopilotFileError('干员组格式或数量不正确。')
    choices, empty_groups = [], []
    candidates = 0
    for group in groups:
        if not isinstance(group, dict) or 'opers' not in group:
            raise CopilotFileError('干员组必须含有名称和候选干员。')
        name = _text(group.get('name'))
        options = _operators(group['opers'])
        # BattleFormationTask and OperBoxData precheck both skip an explicit
        # empty array. It must not consume a slot or trigger a support loan.
        if not options:
            empty_groups.append(name)
            continue
        candidates += len(options)
        if candidates > 256:
            raise CopilotFileError('单份作业干员组候选合计不能超过 256 人。')
        choices.append({'name': name, 'operators': options})
    opers = _operators(data.get('opers', []))
    names = [item['name'] for item in opers + choices] + empty_groups
    if len(names) != len(set(names)):
        raise CopilotFileError('干员与干员组名称重复，请检查编队。')
    return {'stage': stage, 'actions': actions, 'groups': len(choices), 'operators': opers,
            **({'empty_groups': empty_groups} if empty_groups else {}),
            'stage_names': stage_names, 'direct_inputs': inputs, 'set_locations': locations, 'choices': choices,
            'action_review': _action_review(stages if sss else [data]),
            'difficulty': declared_difficulty(data),
            'minimum': _text(data['minimum_required']) if data.get('minimum_required') else ''}


def _settings(job: dict) -> dict:
    kind = job['task_type']
    regular = kind == 'Copilot'
    params = {}
    count = job['loop_times']
    if count != 1:
        if job['copilot_list'] or kind == 'ParadoxCopilot':
            raise CopilotFileError('循环只支持普通单作业和保全单作业。')
        params['loop_times'] = count
    if job['use_sanity_potion']:
        if not regular:
            raise CopilotFileError('当前模式不支持理智药。')
        params['use_sanity_potion'] = True
    options = ('formation_index', 'ignore_requirements', 'add_trust', 'user_additional', 'support_unit_usage', 'support_unit_name')
    if not job['formation']:
        if any(job[k] for k in options):
            raise CopilotFileError('编队选项需要启用自动编队。')
        return params
    if not regular:
        raise CopilotFileError('当前模式不支持自动编队。')
    params.update(formation=True)
    if job.get("operbox_version"):
        params["operbox_version"] = job["operbox_version"]
    for key in ('formation_index', 'ignore_requirements', 'add_trust', 'support_unit_usage'):
        if job[key]:
            params[key] = job[key]
    if job['support_unit_usage'] == 2:
        params['support_unit_name'] = _text(job['support_unit_name'], 64)
    elif job['support_unit_name']:
        raise CopilotFileError('请先选择指定助战模式。')
    if job['user_additional']:
        params['user_additional'] = _operators(job['user_additional'], additional=True)
    return params


@dataclass(frozen=True)
class CopilotPlan:
    plan_id: str
    summary: dict
    sources: list[tuple[bytes, dict]]
    mode: str

    def freeze(self, directory: Path) -> dict:
        """Only on an explicit, matched start: never reopen user paths for native dispatch."""
        paths = [str(store_document(directory, raw.removeprefix(b'\xef\xbb\xbf'))) for raw, _ in self.sources]
        params = dict(self.summary['settings'])
        params.pop("operbox_version", None)  # Review metadata, never a caller-provided native path.
        if self.mode == 'filename':
            params['filename'] = paths[0]
        elif self.mode == 'list':
            params['list'] = paths
        else:
            # The same immutable file can appear twice with different difficulties.
            # MaaCore echoes this zero-based ID on load, before stage navigation.
            params['copilot_list'] = [dict(opts, filename=path, id=i)
                                      for i, (path, (_, opts)) in enumerate(zip(paths, self.sources))]
        return params


def review_copilot(job: dict[str, Any], revision: str, *, operbox: bytes | None = None,
                   paradox_resources: tuple[Path, str] | None = None) -> CopilotPlan:
    """Expects a validated, fully defaulted CopilotStartRequest dump using its wire aliases."""
    kind = job['task_type']
    if bool(job.get("operbox_version")) != bool(operbox) or (operbox and (kind != "Copilot" or not job["formation"])):
        raise CopilotFileError("一图流辅助编队需要普通作业、自动编队和已同步的练度。")
    modes = [key for key in ('filename', 'copilot_list', 'list') if job[key]]
    if len(modes) != 1 or (modes[0] == 'copilot_list' and kind != 'Copilot') or (
            modes[0] == 'list' and kind != 'ParadoxCopilot'):
        raise CopilotFileError('请为所选模式指定一个作业或一份非空列表，不能混用。')
    mode = modes[0]
    values = [job[mode]] if mode == 'filename' else job[mode]
    if len(values) > MAX_JOBS:
        raise CopilotFileError('一次最多核对 64 份作业。')
    settings = _settings(job)
    catalogue = ParadoxCatalogue(*paradox_resources) if kind == 'ParadoxCopilot' and paradox_resources else None
    rows, hashes, sources = [], [], []
    total = 0
    for index, entry in enumerate(values, 1):
        try:
            opts = {}
            if mode == 'copilot_list':
                path = entry['filename']
                opts['is_raid'] = entry['is_raid']
                if entry['nav_name_override']:
                    opts['nav_name_override'] = _text(entry['nav_name_override'])
            else:
                path = entry
            raw, doc = read_document(Path(_text(path, 4096)))
            total += len(raw)
            if total > MAX_BATCH:
                raise CopilotFileError('作业合计超过 16 MiB。')
            item = inspect_job(doc, kind)
            if catalogue:
                item['paradox'] = catalogue.target(item)
            digest = hashlib.sha256(raw).hexdigest()
            rows.append(dict(item, **opts, duplicate=digest in hashes, fingerprint=digest[:12]))
            hashes.append(digest)
            sources.append((raw, opts))
        except CopilotFileError as exc:
            raise CopilotFileError(f'第 {index} 份：{exc}') from exc
    summary = {'task_type': kind, 'rows': rows, 'settings': settings, 'profile_name': job['profile_name']}
    binding = [revision, job, hashes]
    if operbox:
        binding.append(hashlib.sha256(operbox).hexdigest())
    if catalogue:
        binding.append([row['paradox'] for row in rows])
    payload = json.dumps(binding, sort_keys=True, separators=(',', ':')).encode('utf-8')
    plan_id = hashlib.sha256(payload).hexdigest()
    return CopilotPlan(plan_id, summary, sources, mode)
