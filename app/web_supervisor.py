"""Run from a separate, trusted installation, never from the application being replaced."""
from __future__ import annotations

import argparse
import http.client
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from uuid import uuid4

from . import backup, web_switch
from .web_lock import web_lease
from .web_managed import HANDOFF, Managed, document
from .web_snapshot import disjoint, local, program_version, read_source, require


_TRUSTED = Path(__file__).resolve().parents[1]
_WORKER = ("import os,runpy,sys;sys.path.insert(0,os.getcwd());"
           "runpy.run_module('app.web_worker',run_name='__main__')")


def _probe(port: int, managed: Managed, proof: str, expected: str) -> bool:
    # No bearer, cookies or proxy. A stale worker/listener cannot attest to this
    # boot using only the probe header. Check the real static mount and API.
    for path in ('/', '/api/update/web/state'):
        client = http.client.HTTPConnection('127.0.0.1', port, timeout=1)
        try:
            client.request('GET', path, headers={'X-Web-Probe': managed.boot})
            with client.getresponse() as response:
                if response.status != 200 or response.getheader('X-Web-Worker') != proof:
                    return False
                if os.environ.get('MAA_WEB_PORTAL_PORT') and response.getheader('X-Web-Portal') != 'mtls':
                    return False  # Never accept an older worker that silently serves plain HTTP.
                raw = response.read(1024 * 1024 + 1)
                if not raw or len(raw) > 1024 * 1024:
                    return False
                if path == '/':
                    if b'core/boot.js' not in raw or 'text/html' not in response.getheader('Content-Type', ''):
                        return False
                else:
                    view = backup._document(raw)
                    if (view.get('current') != expected or view.get('instance') != managed.instance
                            or view.get('managed') is not True or view.get('can_configure') is not True):
                        return False
        except (OSError, ValueError, http.client.HTTPException):
            return False
        finally:
            client.close()
    return True


def _wait(process, predicate, timeout=30):
    deadline = time.monotonic() + timeout
    while process.poll() is None and time.monotonic() < deadline:
        if predicate() and process.poll() is None:
            return
        time.sleep(0.15)
    raise RuntimeError('Web 工作进程未按时通过检查。')


def _stop(process):
    if process.stdin:
        process.stdin.close()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _start(managed: Managed, port: int, expected: str, phase: str):
    proof = uuid4().hex
    ready = managed.workspace / 'ready.json'
    env = dict(os.environ, MAA_WORKER_INSTANCE=managed.instance, MAA_WORKER_BOOT=managed.boot,
               MAA_WORKER_PROOF=proof, MAA_WORKER_PORT=str(port))
    process = subprocess.Popen([sys.executable, '-I', '-B', '-X', 'utf8', '-c', _WORKER], cwd=managed.root,
                               env=env, stdin=subprocess.PIPE, bufsize=0)
    try:
        _wait(process, lambda: _probe(port, managed, proof, expected))
        require(process.stdin.write({'idle': b'i', 'updated': b'u', 'failed': b'f', 'rolled_back': b'r'}[phase]) == 1)
        _wait(process, lambda: backup._stat(ready) and document(ready) == {'boot': managed.boot, 'proof': proof})

        def activate():
            # One unbuffered byte is the only authority to run jobs or accept traffic.
            if process.stdin.write(b'!') != 1:
                raise BrokenPipeError('启动授权未送达。')

        if phase == 'updated':
            def alive():
                managed.verify()
                return process.poll() is None

            web_switch.commit(managed.root, managed.workspace, alive=alive, activate=activate)
        else:
            activate()
        return process
    except BaseException:
        _stop(process)
        raise


def _recover(managed: Managed) -> str:
    if web_switch.pending(managed.workspace):
        web_switch.rollback(managed.root, managed.workspace, restart=True)
        return 'rolled_back'
    return 'failed'


def _run(root: Path, instance: str, port: int) -> int:
    managed = Managed(root, instance, uuid4().hex)
    area = managed.workspace
    phase = _recover(managed) if web_switch.pending(area) else 'idle'
    while True:
        managed.verify()
        try:
            expected = program_version(read_source(root, data=False))
            process = _start(managed, port, expected, phase)
        except Exception:
            if phase != 'updated' or not web_switch.pending(area):
                raise
            phase = _recover(managed)
            managed = Managed(root, instance, uuid4().hex)
            continue
        try:
            result = process.wait()
        finally:
            _stop(process)
        # A maintenance restart is not a cold boot. Do not undo a core rollback
        # or start an unrelated installation immediately after a Web switch.
        os.environ['MAA_WEB_SKIP_CORE_STARTUP'] = '1'
        if result == 75:  # existing MaaCore restart contract; never consumes a Web request
            phase = 'idle'
        elif result == HANDOFF:
            try:
                raw, tag, sha = managed.consume(expected)
                web_switch.install(root, area, raw, tag, sha)
                phase = 'updated'
            except Exception:
                phase = _recover(managed)
        else:
            return result
        managed = Managed(root, instance, uuid4().hex)


def supervise(root: Path, instance: str, port: int) -> int:
    if os.environ.get('MAA_WEB_PORTAL_PORT'):
        from .web_portal import portal_settings
        portal_settings(port)
        require(not os.environ.get('MAA_WEB_ACCESS_TOKEN', '').strip(), '门户模式不能替换已配置的独立登录令牌。')
        # The control probe needs an internal credential, never issued to a browser.
        os.environ['MAA_WEB_ACCESS_TOKEN'] = secrets.token_urlsafe(48)
    require(os.environ.get('MAA_WEB_ACCESS_TOKEN', '').strip(), '托管模式必须配置内置访问令牌。')
    require(1024 <= port <= 65535)
    # Validate the supplied path *before* resolving it; then use the same on-disk
    # spelling as the worker when binding the instance, including Windows casing.
    root = local(root).resolve(strict=True)
    managed = Managed(root, instance, uuid4().hex)
    disjoint(_TRUSTED, root, managed.workspace)
    managed.verify(initialize=True)
    with web_lease(managed.workspace):
        return _run(root, instance, port)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--instance', choices=('production', 'test'), required=True)
    parser.add_argument('--port', type=int, required=True, help='loopback TCP port')
    args = parser.parse_args()
    try:
        return supervise(args.root, args.instance, args.port)
    except KeyboardInterrupt:
        return 0
    except Exception:
        print('托管启动或恢复失败，已停止；请保留原目录和维护记录，离线核查。', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
