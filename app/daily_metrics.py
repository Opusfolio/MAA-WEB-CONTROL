"""Read-only totals over one identity's retained receipts, never scheduling evidence."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta


_TIMED = ('completed', 'partial', 'failed', 'stopped', 'interrupted')
_STATUSES = (*_TIMED, 'running', 'review', 'unconfirmed', 'skipped')
_COSTS = ('sanity', 'medicine', 'expiring_medicine', 'stone')
_MAX_DROPS = 8
_RECEIPT_ID = re.compile(r'[a-fA-F0-9]{32}')


def _run_totals(today: dict) -> tuple[dict, dict]:
    counts = dict.fromkeys(_STATUSES, 0)
    elapsed = timedelta()
    samples = expired = recovered = shifts = 0
    for run in today.values():
        status = run['status']
        counts[status] += 1
        # Use the history trend's denominator, not every row with an end stamp.
        if status in _TIMED and run['started_at'] and run['ended_at']:
            delta = datetime.fromisoformat(run['ended_at']) - datetime.fromisoformat(run['started_at'])
            if delta >= timedelta():
                elapsed += delta
                samples += 1
        steps = run['steps']
        shifts += sum(s['kind'] == 'Infrast' and s['status'] == 'completed' for s in steps)
        if run['source'] == 'scheduled':
            interruptions = [s for s in steps if s['reason'] == 'login_expired']
            if interruptions:
                expired += 1
                # RunReports validates the explicit marker, prior startup and
                # adjacent wake/retry. A second expiry still needs review.
                if not run['omitted'] and len(interruptions) == 1 and interruptions[0]['status'] == 'recovered':
                    recovered += 1
    return ({'total': len(today), **counts, 'duration_seconds': elapsed.total_seconds() if samples else None,
             'duration_samples': samples, 'login_expired': expired, 'login_recovered': recovered},
            {'completed': shifts})


def _recruit_totals(receipts: list, today: dict) -> dict:
    # Recruit receipts have no game day. Never infer one from UTC timestamps
    # or equate a confirmation click with a hire or permit charge.
    seen = set()
    confirm, truncated = 0, False
    for row in receipts:
        if not isinstance(row, dict) or row.get('simulated', False) is not False:
            continue
        key, run_id = row.get('id'), row.get('run_id')
        if not isinstance(key, str) or not key or key in seen or not isinstance(run_id, str) or run_id not in today:
            continue
        events = row.get('events')
        if not isinstance(events, list):
            continue
        seen.add(key)
        confirm += sum(isinstance(e, dict) and e.get('kind') == 'confirm' for e in events)
        truncated |= row.get('truncated') is True
    return {'confirm': confirm, 'truncated': truncated}


def _count(n) -> bool:
    return type(n) is int and 0 <= n <= 2147483647


def _sessions(reports: list, day: str, simulated: set) -> list[dict]:
    # Like fightStats, use the last valid version of a segment before filtering
    # by settlement day. Legacy segments without IDs are independent receipts.
    unique = {}
    for row in reports:
        if not isinstance(row, dict) or not _count(row.get('battles')) or not _count(row.get('rounds')):
            continue
        stamp = row.get('day')
        try:
            if not isinstance(stamp, str) or len(stamp) != 10 or date.fromisoformat(stamp).isoformat() != stamp:
                continue
        except ValueError:
            continue
        # Stopped tasks may have consumed medicine or stones before a settlement.
        if not (row['battles'] or row['rounds'] or any(_count(row.get(k)) and row[k] for k in _COSTS[1:])):
            continue
        key = row.get('id')
        unique[key if isinstance(key, str) and key.strip() else id(row)] = row
    # Native settlements outlive run history. Exclude known dry runs across
    # *all* start days, but don't demand a still-retained run for a real receipt.
    return [r for r in unique.values() if r['day'] == day and r.get('simulated', False) is False
            and (r.get('run_id') is None or isinstance(r['run_id'], str) and r['run_id'] not in simulated)]


def _drops(sessions: list[dict]) -> tuple[list[dict], bool]:
    items = {}
    for row in sessions:
        drops = row.get('drops')
        if not isinstance(drops, dict):
            continue
        for key, drop in drops.items():
            if (not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,47}', key)
                    or _RECEIPT_ID.search(key)
                    or not isinstance(drop, dict) or not _count(drop.get('quantity')) or not drop['quantity']):
                continue
            name = drop.get('name')
            if not isinstance(name, str) or not re.fullmatch(r'\w[\w ·+\-]{0,39}', name) or _RECEIPT_ID.search(name):
                name = key
            item = items.setdefault(key, {'id': key, 'name': name, 'quantity': 0})
            item['quantity'] += drop['quantity']
    ranked = sorted(items.values(), key=lambda item: (-item['quantity'], item['id']))
    return ranked[:_MAX_DROPS], len(ranked) > _MAX_DROPS


def _fight_totals(rows: list[dict]) -> dict:
    totals = {key: sum(row[key] for row in rows) for key in ('battles', 'rounds')}
    unknown = []
    for key in _COSTS:
        subtotal = 0
        partial = False
        for row in rows:
            if _count(row.get(key)):
                subtotal += row[key]
            else:
                partial = True
            if key == 'sanity' and row.get('sanity_known') is not True:
                partial = True  # A positive known subtotal is still useful.
        if partial:
            unknown.append(key)
        totals[key] = subtotal if rows and (subtotal or not partial) else None
    drops, truncated = _drops(rows)
    return {'sessions': len(rows), **totals, 'unknown': unknown,
            'uncertain_rounds': any(r.get('uncertain_rounds', False) is not False for r in rows),
            'drops': drops, 'drops_truncated': truncated}


def daily_metrics(day: str, runs: list[dict] | None, record: dict | None) -> dict:
    """Use server game days and prevalidated RunReports scoped by the caller.

    None means the source is unavailable, distinct from an empty available source.
    Only recruitment depends on both histories. Never copy the profile ledger.
    """
    result = dict(runs=None, fight=None, recruit=None, infrast=None)
    simulated = set()
    if runs is not None:
        simulated = {r['id'] for r in runs if r['simulated'] is not False}
        today = {r['id']: r for r in runs if r['day'] == day and r['id'] not in simulated}
        result['runs'], result['infrast'] = _run_totals(today)
        if record is not None and isinstance(receipts := record.get('recruit_receipts', []), list):
            result['recruit'] = _recruit_totals(receipts, today)
    if record is not None and isinstance(reports := record.get('reports', []), list):
        result['fight'] = _fight_totals(_sessions(reports, day, simulated))
    return result
