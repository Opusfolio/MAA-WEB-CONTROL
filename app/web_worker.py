"""Single-process Web entry point for web_supervisor. Never invoke directly."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sys
import threading

from .web_managed import HANDOFF, Managed, save


class StartupGate:
    """Only the supervisor's two read probes can enter before commit."""
    def __init__(self, app, boot: str, proof: str):
        self.app = app
        self.boot, self.proof = boot.encode(), proof.encode()
        self.live = self.handoff = False

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan' or (self.live and not self.handoff):
            return await self.app(scope, receive, send)
        if scope['type'] == 'websocket':
            return await send({'type': 'websocket.close', 'code': 1013})
        if (not self.handoff and scope['method'] == 'GET' and scope['path'] in ('/', '/api/update/web/state')
                and (b'x-web-probe', self.boot) in scope['headers']):
            # The HTTP client never sends the API token, not even to loopback.
            auth = b'Bearer ' + os.environ['MAA_WEB_ACCESS_TOKEN'].strip().encode()
            internal = {**scope, 'headers': [(b'authorization', auth)]}

            async def respond(message):
                if message['type'] == 'http.response.start':
                    message['headers'].append((b'x-web-worker', self.proof))
                await send(message)
            return await self.app(internal, receive, respond)
        await send({'type': 'http.response.start', 'status': 503, 'headers': [(b'retry-after', b'3')]})
        await send({'type': 'http.response.body', 'body': b''})


async def _serve() -> int:
    import uvicorn
    root = Path(__file__).resolve().parents[1]
    managed = Managed(root, os.environ.pop('MAA_WORKER_INSTANCE'), os.environ.pop('MAA_WORKER_BOOT'))
    proof = os.environ.pop('MAA_WORKER_PROOF')
    port = int(os.environ.pop('MAA_WORKER_PORT'))
    managed.verify()
    from . import main
    gate = StartupGate(main.app, managed.boot, proof)
    server = uvicorn.Server(uvicorn.Config(gate, host='127.0.0.1', port=port, workers=1, lifespan='on',
                                           access_log=False, server_header=False, timeout_keep_alive=2))
    loop = asyncio.get_running_loop()
    committed = threading.Event()

    def handoff():
        gate.handoff = True
        server.should_exit = True

    def arm(phase):
        try:
            main.web_update.outcome(phase)
            # Register the real jobs, including the scheduler, synchronously on
            # this turn. Do not yield to *any* task before the parent's commit.
            main.start_services()
            save(managed.workspace / 'ready.json', {'boot': managed.boot, 'proof': proof})
            # Rechecking the checkpoint may take longer than a fixed timeout.
            # The control thread exits the worker on parent death or pipe failure.
            committed.wait()
            gate.live = True
        except BaseException:
            os._exit(1)

    def control():
        # A one-way anonymous pipe also closes if the supervisor dies. No
        # inherited environment flag alone can authorize a child to go live.
        try:
            code = os.read(0, 1)
            phase = {b'i': 'idle', b'u': 'updated', b'f': 'failed', b'r': 'rolled_back'}[code]
            loop.call_soon_threadsafe(arm, phase)
            if os.read(0, 1) != b'!':
                os._exit(1)
            committed.set()
            os.read(0, 1)
        finally:
            if not committed.is_set():
                os._exit(1)
            if not loop.is_closed():
                loop.call_soon_threadsafe(setattr, server, 'should_exit', True)

    main.web_update.attach(managed, handoff)
    threading.Thread(target=control, daemon=True).start()
    await server.serve()
    return HANDOFF if gate.handoff else (0 if gate.live else 1)


if __name__ == '__main__':
    sys.exit(asyncio.run(_serve()))
