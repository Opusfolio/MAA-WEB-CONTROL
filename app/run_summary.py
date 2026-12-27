"""Small read-only projection for the open run monitor. Never copy the ledger."""
from __future__ import annotations

import re


_METRICS = ('rounds', 'battles', 'sanity', 'medicine', 'expiring_medicine', 'stone')
_MAX_SEGMENTS, _MAX_DROPS = 12, 20


def _count(n):
    return n if type(n) is int and 0 <= n <= 2147483647 else None


def _segment(row):
    result = {k: _count(row.get(k)) for k in _METRICS}
    stage = row.get('stage')
    result['stage'] = stage if isinstance(stage, str) and re.fullmatch(r'[A-Za-z0-9_\-]{1,32}', stage) else None
    stars = _count(row.get('stars'))
    result['stars'] = stars if stars is not None and stars <= 3 else None
    result['sanity_known'] = row.get('sanity_known') is True
    result['uncertain_rounds'] = row.get('uncertain_rounds', False) is not False
    drops = row.get('drops')
    result['drops'] = []
    result['partial'] = not isinstance(drops, dict)
    if not isinstance(drops, dict):
        return result
    for index, (key, drop) in enumerate(drops.items()):
        if index >= _MAX_DROPS:
            result['partial'] = True
            break
        if (not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,48}', key)
                or not isinstance(drop, dict) or not _count(drop.get('quantity'))):
            result['partial'] = True
            continue
        name = drop.get('name')
        if not isinstance(name, str) or not re.fullmatch(r'[\w ·+\-]{1,40}', name):
            name = key
        result['drops'].append({'name': name, 'quantity': drop['quantity']})
    return result


def summarize_run(record: dict, run_id: str, pending_recruit: dict | None = None) -> dict:
    """Join only by exact run id inside a preselected profile identity."""
    def linked(field):
        values = record.get(field)
        if not isinstance(values, list):
            return []
        return [row for row in values if isinstance(row, dict) and row.get('run_id') == run_id]

    segments = linked('reports')
    recruits = linked('recruit_receipts')
    if pending_recruit is not None:
        recruits.append(pending_recruit)
    counters = dict.fromkeys(('detected', 'result', 'special', 'preserved', 'confirm', 'refreshed', 'error'), 0)
    for row in recruits:
        for event in row['events']:
            if event['kind'] in counters:
                counters[event['kind']] += 1
    return {'run_id': run_id, 'fights': [_segment(row) for row in segments[-_MAX_SEGMENTS:]],
            'omitted': max(0, len(segments) - _MAX_SEGMENTS),
            'recruit': {**counters, 'truncated': any(r['truncated'] for r in recruits)} if recruits else None}
