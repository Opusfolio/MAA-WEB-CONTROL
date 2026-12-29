"""Project only the requested inventory counts. Goals and notes stay in the browser."""
from datetime import datetime, timezone

from .fight_targets import valid_item


def material_items(request: dict) -> list[str]:
    items = request.get('items')
    if (request.keys() != {'identity', 'items'} or not isinstance(request['identity'], str)
            or not isinstance(items, list) or not 1 <= len(items) <= 50
            or not all(valid_item(key) for key in items) or len(set(items)) != len(items)):
        raise ValueError('invalid material list')
    return items


def inventory_scan_time(counts: dict[str, int] | None, scanned: str | None, now: datetime) -> str | None:
    # confirmed_inventory has already rejected pending/uncertain batches and
    # unscanned items. Also reject future baselines, e.g. after clock rollback.
    stamp = datetime.fromisoformat(scanned) if scanned else None
    if counts and stamp and stamp.tzinfo and stamp <= now:
        return stamp.astimezone(timezone.utc).isoformat()
    return None


def material_stock(identity: str, items: list[str], counts: dict[str, int] | None,
                   scanned: str | None, now: datetime) -> dict:
    stamp = inventory_scan_time(counts, scanned, now)
    return {
        'identity': identity, 'as_of': now.astimezone(timezone.utc).isoformat(),
        'scanned_at': stamp,
        'rows': [{'item_id': key, 'count': counts.get(key) if stamp and counts else None} for key in items],
    }
