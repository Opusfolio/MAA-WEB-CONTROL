"""Read-only post-switch checks. Never import app.main or run, repair or reload a service."""
from __future__ import annotations

from pathlib import Path

from . import backup, web_recovery as recovery
from .web_lock import check_lease
from .web_managed import Managed
from .web_snapshot import digest, read_source, require


def _defaults(files: dict[str, bytes]) -> dict[str, dict]:
    from .default_profiles import build_default_profiles
    from .models import RemoteControlConfig, SchedulerConfig

    # Match the reservations in main.start_services. Do not allow an absent
    # source to become runnable merely because it has a built-in profile ID.
    scheduler = SchedulerConfig.model_validate_json(files.get('data/scheduler.json', b'{}'), context={'from_disk': True})
    remote = backup._document(files.get('data/remote_control.json', b'{}'))
    reserved = {slot.profile_name.casefold() for slot in scheduler.slots}
    reserved.add(RemoteControlConfig.model_validate(remote.get('config', {})).profile_name.casefold())
    return {f'data/profiles/{profile.name}.json': profile.model_dump(mode='json', exclude_none=True)
            for profile in build_default_profiles() if profile.name.casefold() not in reserved}


def verify_data(root: Path, expected: dict[str, str], *, initialized=False) -> dict[str, bytes]:
    """Pin all original business files; only normal default seeding can add files.

    read_source already excludes runtime caches and validates but omits the two locks.
    Reuse the regular validators for guard/evidence consistency, snapshots, dispatch
    history, ledger, claims and settings. Never put checkpoint bytes back on disk.
    """
    files = read_source(root, program=False)
    require(all(name in files and digest(files[name]) == sha for name, sha in expected.items()),
            '切换后业务文件缺失或内容变化，拒绝放行。')
    added = files.keys() - expected.keys()
    if added:
        require(initialized, '初始化前出现额外业务文件。')
        defaults = _defaults(files)
        require(all(name in defaults and recovery._json(backup._document(files[name])) == recovery._json(defaults[name])
                    for name in added),
                '初始化产生了非默认配置或额外业务文件。')
    recovery._validate_data(files)
    return files


def check_bindings(main, managed: Managed, version: str) -> None:
    """Check the objects actually used by this worker, not just the installation layout."""
    managed.verify()
    root, data = managed.root, managed.root / 'data'
    check_lease(data, main._instance_lease)
    runner = main.runner
    require(main.WEB_VERSION == main.app.version == version and main.PROJECT_ROOT == root
            and main.WEB_DIR == root / 'web' and main.profile_store.root == data / 'profiles'
            and main.scheduler._config_path == data / 'scheduler.json' and main.scheduler._guard is runner.guard
            and runner.guard._path == data / 'run_guard.json' and runner.ledger is not None
            and runner.ledger.path == data / 'execution_ledger.json' and runner.reports.path == data / 'run_history.json'
            and main.remote_service.path == data / 'remote_control.json'
            and main.report_delivery._claims._path == data / 'report_claims.json'
            and main.web_update._file == data / 'web_update.json', '新 Web 版本或业务目录绑定不符。')
    main.scheduler.check_readable()
    require(not runner.is_running() and not runner.guard.blocked and runner.guard.start_token is not None
            and runner.ledger.available and runner.reports.available and not main.remote_service.state['last_error'],
            '新 Web 未能安全载入执行保护或业务记录。')


def _check_dispatch(scheduler, files: dict[str, bytes]) -> None:
    from .models import SchedulerConfig
    from .schedule_policy import claims_minute
    from .scheduler import _HISTORY_LIMIT, _Runtime

    doc = backup._document(files.get('data/scheduler.json', b'{}'))
    config = SchedulerConfig.model_validate(doc, context={"from_disk": True})
    if config.revision is None:
        config.revision = 0
    runtime = _Runtime.model_validate(doc.get('_runtime', {}))
    # Loading restores claims from ALL historical dispatches before trimming
    # the visible list. Expiry and unarmed diagnostics do not consume a minute.
    for entry in runtime.history:
        if claims_minute(entry.status, entry.message):
            runtime.fired.setdefault(entry.scheduled_at, set()).add(entry.slot_index)
    runtime.history = runtime.history[:_HISTORY_LIMIT]
    require(scheduler.config == config and scheduler._snapshots == doc.get('_snapshots', {})
            and scheduler._require_revision == ('_require_revision' in doc)
            and scheduler._runtime == runtime and not scheduler._dispatches,
            '定时设置、快照或派发防重记录未正确载入。')


def check_initialized(main, managed: Managed, version: str, expected: dict[str, str]) -> None:
    from .recruit_receipts import read_receipts
    from .routine_receipts import read_monthly, read_routines

    check_bindings(main, managed, version)
    files = verify_data(managed.root, expected, initialized=True)
    _check_dispatch(main.scheduler, files)
    # A missing file during import can leave an apparently available, empty
    # ledger. Compare the loaded view, including its normal legacy filtering.
    ledger = backup._document(files.get('data/execution_ledger.json', b'{"profiles":{}}'))
    for record in ledger['profiles'].values():
        if 'recruit_receipts' in record:
            record['recruit_receipts'] = read_receipts(record['recruit_receipts'])
        if 'routine_receipts' in record:
            record['routine_receipts'] = read_routines(record['routine_receipts'])
        if 'monthly_exchanges' in record:
            record['monthly_exchanges'] = read_monthly(record['monthly_exchanges'])
    require(main.runner.ledger._data == ledger, '执行账本未正确载入。')
    for name, content in files.items():
        if name.startswith('data/profiles/'):
            key = Path(name).stem
            profile, etag = main.profile_store.load_versioned(key)
            require(profile.name == key and etag == '"' + digest(content) + '"', '无法核对本地配置档。')
