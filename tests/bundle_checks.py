"""Strict local build gates for an extracted, trusted commit, not an execution sandbox."""
from __future__ import annotations

import json
import shlex
import shutil
import sys
import unittest
from importlib.util import find_spec
from pathlib import Path


def permitted(event, args):
    if event in ("socket.connect", "socket.bind", "socket.getaddrinfo", "socket.sendto"):
        # Windows asyncio can use loopback for its internal wakeup socket pair.
        address = args[0] if event == "socket.getaddrinfo" else args[1]
        return (address[0] if isinstance(address, tuple) else address) in ("127.0.0.1", "::1", "localhost")
    if event == "import" and args[0] == "app.main":
        return False
    if event in ("subprocess.Popen", "os.posix_spawn"):
        command, line = args[:2]
        if not command:
            if isinstance(line, str):
                lexer = shlex.shlex(line, posix=False)
                lexer.whitespace_split = True
                command = next(lexer)
            else:
                command = line[0]
        executable = Path(str(command).strip('"')).name.casefold()
        if executable in (Path(sys.executable).name.casefold(), "node", "node.exe"):
            return True
        # Only the two fixed integration fixtures in test_runner may use a shell.
        if executable in ("cmd", "cmd.exe"):
            return line in (f'{command} /c "cmd /c "echo hello-from-post-action""', f'{command} /c "cmd /c exit 7"')
        return (executable == "sh" and isinstance(line, (list, tuple)) and len(line) == 3 and line[1] == "-c"
                and line[2] in ("echo hello-from-post-action", "sh -c 'exit 7'"))
    return event != "os.system"


def run_suite(suite) -> int:
    count = suite.countTestCases()
    result = unittest.TestResult()
    suite.run(result)
    if (not count or result.testsRun != count or not result.wasSuccessful() or result.skipped
            or result.expectedFailures or result.unexpectedSuccesses):
        raise RuntimeError("Incomplete test run")
    return count


def main(phase: str) -> int:
    root = Path(__file__).resolve().parents[1]
    if root != Path.cwd() or (root / ".git").exists() or (root / "data").exists():
        raise RuntimeError("Expected a temporary source distribution")
    sys.path[:0] = [str(root), str(root / "tests")]
    denied = []

    def audit(event, args):
        if not permitted(event, args):
            denied.append(event)
            raise RuntimeError("Not a local fixture")

    sys.addaudithook(audit)
    import offline
    from app import version

    if Path(version.__file__).resolve() != root / "app/version.py":
        return 1

    if phase == "full":
        if not all(find_spec(name) for name in ("fastapi", "uvicorn", "pydantic", "PIL", "regex", "httpx")):
            return 1
        report = {"full": run_suite(unittest.defaultTestLoader.discover("tests"))}
    elif phase == "selected":
        py, js = offline.syntax_checks(shutil.which("node"))
        report = {"python": py, "javascript": js, "selected": run_suite(offline.selected_suite())}
    else:
        return 2
    if denied or "app.main" in sys.modules:
        return 1
    print(json.dumps({**report, "version": version.WEB_VERSION}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
