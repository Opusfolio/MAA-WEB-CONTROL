"""Validate the two online supplements before replacing either local cache."""
from __future__ import annotations

from contextlib import suppress
import http.client
import json
from pathlib import Path
from uuid import uuid4

from .update_helpers import GUI_STAGE_ACTIVITY_URLS, INCREMENTAL_TASKS_URLS

METADATA_SOURCES = ('MaaApi', 'MaaApi2', 'GithubManifest')


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('重复字段')
    return obj


def _invalid_number(_):
    raise ValueError('无效数值')


def _calendar(data):
    official = data.get('Official')
    if not isinstance(official, dict) or not {'sideStoryStage', 'resourceCollection', 'miniGame'}.intersection(official):
        return False
    for key in ('Official', 'YoStarEN', 'YoStarJP', 'YoStarKR', 'txwy'):
        client = data.get(key, {})
        if not isinstance(client, dict) or not isinstance(client.get('resourceCollection', {}), dict):
            return False
        groups = client.get('sideStoryStage', {})
        if not isinstance(groups, dict) or not isinstance(client.get('miniGame', []), (list, str, dict)):
            return False
        for group in groups.values():
            if not isinstance(group, dict) or not isinstance(group.get('Stages', []), list):
                return False
            if not all(isinstance(row, dict) for row in group.get('Stages', [])):
                return False
    return True


def _tasks(data):
    # A gateway error object or a calendar must not become a native task overlay.
    return (not {'error', 'message', 'status', 'data', 'Official'}.intersection(data)
            and all(name.strip() and isinstance(task, dict) for name, task in data.items()))


def sync_metadata(core_dir: Path, download, progress, *, calendar: bool) -> dict:
    if calendar:
        stage, urls, check = 'metadata', GUI_STAGE_ACTIVITY_URLS, _calendar
        target = core_dir / 'cache/gui/StageActivityV2.json'
    else:
        # MaaCore loads the tasks directory under the incremental root, not
        # cache/resource/tasks.json. Activity stages depend on this overlay.
        stage, urls, check = 'tasks', INCREMENTAL_TASKS_URLS, _tasks
        target = core_dir / 'cache/resource/tasks/tasks.json'
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return {'ok': False}
    for attempt, (source, url) in enumerate(zip(METADATA_SOURCES, urls, strict=True), 1):
        progress.stage(stage, source=source, attempt=attempt)
        # The cache and download directories can be on different filesystems.
        # Use a non-JSON sibling so an interrupted write is never loaded.
        temp = target.with_name(f'.{target.stem}-{uuid4().hex}.pending')
        try:
            download(url, temp)
            data = json.loads(temp.read_text(encoding='utf-8'), object_pairs_hook=_unique, parse_constant=_invalid_number)
            if not isinstance(data, dict) or not data or not check(data):
                continue
            try:
                temp.replace(target)
            except OSError:
                return {'ok': False}
            return {'ok': True, 'source': source}
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            continue
        finally:
            with suppress(OSError):
                temp.unlink(missing_ok=True)
    return {'ok': False}
