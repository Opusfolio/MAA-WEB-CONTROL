"""Opt-in report bodies only. Never interpolate names, identifiers or raw messages."""
from __future__ import annotations

from datetime import date

from .callback_safety import CLIENT_FAILURES, SAVE_CONFLICTS
from .infrast_receipts import infrast_warning, valid_infrast


_COSTS = {'sanity': '理智', 'medicine': '药剂', 'expiring_medicine': '临期药', 'stone': '源石'}
_OUTCOMES = {'failed': '失败', 'partial': '部分失败', 'review': '待核', 'unconfirmed': '结果待核',
             'interrupted': '中断', 'completed': '已完成', 'stopped': '已停止'}
_REASONS = {**CLIENT_FAILURES, **SAVE_CONFLICTS, 'disconnected': '连接中断', 'connect': '连接阶段出错', 'timeout': '超时',
            'gpu_device_removed': 'GPU 推理设备失效，请重启 Web 服务后复核', 'out_of_memory': '核心内存不足',
            'resource_mismatch': '资源缺失或与核心不匹配，请核对任务和资源版本',
            'battle_offline': '战斗后掉线，请核对结算和药石消耗',
            'game_offline': '游戏掉线，请核对登录、进度和消耗',
            'stop_failed': '停止失败', 'storage_error': '存储出错', 'append': '添加任务出错',
            'dispatch': '派发阶段出错', 'post_action': '后置操作出错', 'insufficient': '库存目标未达标'}
_ISSUES = {'staff': '人手不足', 'product': '产物待核', 'group': '分组匹配失败'}
_WATCH = {'CloseDown': '关闭游戏', 'StartUp': '唤醒游戏', 'Award': '领取奖励', 'Mall': '信用商店',
          'Recruit': '公招', 'Infrast': '基建', 'Fight': '作战'}


def _record(value):
    return value if type(value) is dict else {}


def _items(value):
    return value if type(value) is list else []


def _number(value, limit=2_147_483_647):
    return type(value) is int and 0 <= value <= limit


def _count(value, limit=2_147_483_647, *, unit=''):
    return f'{value}{unit}' if _number(value, limit) else '未知'


def _rounds(runs):
    if not runs:
        return ['非模拟轮次：逐轮记录不可用']

    def n(key):
        return _count(runs.get(key), 200)  # RunReports retains at most 200 per identity.

    review, unconfirmed = runs.get('review'), runs.get('unconfirmed')
    pending = _count(review + unconfirmed, 200) if _number(review, 200) and _number(unconfirmed, 200) else '未知'
    conflicts = runs.get('clock_conflicts')
    warning = [f"另有时间待核 {conflicts} 轮，未计入轮次统计"] if _number(conflicts, 200) and conflicts else []
    return [f"非模拟轮次：已完成 {n('completed')}/{n('total')}",
            *warning,
            f"部分失败 {n('partial')} · 失败 {n('failed')} · 中断 {n('interrupted')}",
            f"待核 {pending} · 进行中 {n('running')} · 停止 {n('stopped')} · 跳过 {n('skipped')}",
            f"定时登录失效 {n('login_expired')} 轮，其中受阻项恢复 {n('login_recovered')} 轮"]


def _fight(fight):
    if not fight:
        return ['作战账本不可用']
    if _number(fight.get('sessions')) and fight['sessions'] == 0:
        return ['无留存结算，场次和消耗未知']
    costs = []
    for key, label in _COSTS.items():
        value = fight.get(key)
        text = _count(value)
        if key in _items(fight.get('unknown')):
            text = f'至少 {value}' if _number(value) and value else '未知'
        costs.append(f'{label} {text}')
    check = ' · 结算待核' if fight.get('uncertain_rounds') is True else ''
    return [f"作战 {_count(fight.get('battles'))} 场{check}",
            '消耗已知小计：' + ' · '.join(costs[:2]), ' · '.join(costs[2:])]


def daily_text(data: dict) -> str | None:
    """Render yesterday's server game day, keeping unavailable sources distinct from zero."""
    day = _record(data).get('day')
    if type(day) is not str or len(day) != 10:
        return None
    try:
        if date.fromisoformat(day).isoformat() != day:
            return None
    except ValueError:
        return None
    shifts = _count(_record(data.get('infrast')).get('completed'), 100_000, unit=' 步')
    recruit = _record(data.get('recruit'))
    confirms = _count(recruit.get('confirm'), unit=' 次')
    clipped = '（记录截断）' if recruit.get('truncated') is True else ''
    return '\n'.join([f'MAA 日报｜游戏日 {day}', *_rounds(_record(data.get('runs'))),
                      f'基建完成 {shifts} · 公招确认信号 {confirms}{clipped}',
                      *_fight(_record(data.get('fight'))),
                      '仅统计留存记录。轮次按开始日，跨日作战按结算日。'])


def _infrast(steps):
    issues, pending = set(), False
    for step in steps:
        if step.get('kind') != 'Infrast':
            continue
        detail = _record(step.get('infrast'))
        if valid_infrast(detail) and (note := infrast_warning(detail)):
            yield note
        for room in _items(detail.get('rooms')):
            flags = _items(_record(room).get('issues'))
            issues.update(k for k in _ISSUES if k in flags)
        for item in _items(detail.get('process')):
            errors, recovered = _record(item).get('errors'), _record(item).get('recovered')
            if _number(errors, 9999) and _number(recovered, 9999) and recovered < errors:
                pending = True
    if issues:
        yield '基建房间异常：' + '、'.join(label for key, label in _ISSUES.items() if key in issues)
    if pending:
        yield '基建流程异常，未见完整恢复回执'


def anomaly_text(run: dict, receipts: dict | None) -> str | None:
    """Use a validated latest row; an interrupted row need not have an end timestamp."""
    status = _record(run).get('status')
    if type(status) is not str or status not in _OUTCOMES or run.get('simulated') is not False:
        return None
    steps = [s for s in _items(run.get('steps')) if type(s) is dict]
    notes = []
    if any(s.get('reason') == 'login_expired' and s.get('status') != 'recovered' for s in steps):
        notes.append('定时登录失效，未见恢复回执' if run.get('source') == 'scheduled' else '登录失效')
    notes.extend(_infrast(steps))
    run_id, receipts = run.get('id'), _record(receipts)
    if (type(run_id) is str and run_id and receipts.get('run_id') == run_id
            and any(_record(f).get('uncertain_rounds') is True for f in _items(receipts.get('fights')))):
        notes.append('作战结算待核')

    # Ordinary stops can leave pending steps without terminal receipts. Only
    # independent warnings above justify a notice on a stop or a clean finish.
    if status in ('completed', 'stopped'):
        if not notes:
            return None
    else:
        failed = [s for s in steps if s.get('status') in ('failed', 'unconfirmed', 'stopped')]
        reasons = [run.get('reason'), *(s.get('reason') for s in failed)]
        notes.extend(label for key, label in _REASONS.items() if key in reasons)
        if 'missing_receipt' in reasons:
            scan = any(s.get('reason') == 'missing_receipt' and s.get('kind') in ('Depot', 'OperBox', 'OperProgress')
                       for s in failed)
            notes.append('识别缺少回执' if scan else '缺少回执')
        if not notes and 'task_error' in reasons:
            notes.append('任务执行异常')
    title = f'MAA 异常提醒｜本轮{_OUTCOMES[status]}'
    return '\n'.join([title, *notes, '请核对本轮战报。'])


def quiet_text(hint: dict) -> str | None:
    """RunWatch owns the threshold. Silence is not evidence of task failure."""
    kind = _record(hint).get('kind')
    if type(kind) is not str or kind not in _WATCH:
        return None
    elapsed, threshold = hint.get('quiet_seconds'), hint.get('threshold_seconds')
    if not (_number(elapsed) and _number(threshold) and 0 < threshold <= elapsed):
        return None
    duration = f'{elapsed // 60} 分钟' if elapsed >= 60 else f'{elapsed} 秒'
    return f'MAA 静默提醒｜{_WATCH[kind]}\n连续 {duration}未见新进展，不代表卡死。请查看运行状态。'
