import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch

from app.host_commands import arbitrary_shell_allowed, is_docker_command, spawn_command, stop_redroid, validate_command


class HostCommandTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("MAA_WEB_ALLOW_ARBITRARY_SHELL", None)
        self.execute = self.enterContext(patch("app.host_commands.asyncio.create_subprocess_exec", new_callable=AsyncMock))
        self.shell = self.enterContext(patch("app.host_commands.asyncio.create_subprocess_shell", new_callable=AsyncMock))

    async def test_docker_commands_always_use_separate_arguments(self):
        for verb in ("start", "stop", "restart"):
            with self.subTest(verb=verb):
                command = f" docker  {verb} redroid-1.A_2 "
                self.assertTrue(is_docker_command(command))
                validate_command(command)
                proc = await spawn_command(command, stdout=asyncio.subprocess.PIPE)
                self.assertIs(proc, self.execute.return_value)
                self.execute.assert_awaited_with("docker", verb, "redroid-1.A_2", stdout=asyncio.subprocess.PIPE)
        self.shell.assert_not_called()

    async def test_rejects_invalid_commands_before_launch(self):
        for command in (
            "", "   ", None, "docker", "sudo docker start x", "docker rm x", "docker stop --help",
            "docker restart -f x", "docker start x y", "docker start /x", 'docker start "x"',
            "docker start x; next", "docker start x && next", "docker start x|next", "docker start x>out",
            "docker start x\nnext", "docker start x\r", "docker start $(next)", "docker start x\0", "docker start 全角",
        ):
            with self.subTest(command=command):
                self.assertFalse(is_docker_command(command))
                with self.assertRaises(ValueError):
                    validate_command(command)
                with self.assertRaises(ValueError):
                    await spawn_command(command)
        self.execute.assert_not_called()
        self.shell.assert_not_called()

    async def test_shell_requires_explicit_opt_in_even_after_prior_validation(self):
        command = "docker start redroid && sleep 5"
        os.environ["MAA_WEB_ALLOW_ARBITRARY_SHELL"] = "1"
        self.assertTrue(arbitrary_shell_allowed())
        validate_command(command)
        proc = await spawn_command(command, stderr=asyncio.subprocess.DEVNULL)
        self.assertIs(proc, self.shell.return_value)
        await spawn_command("docker start redroid")
        self.execute.assert_awaited_once_with("docker", "start", "redroid")
        for setting in ("true", "yes", " 1", "0", ""):
            os.environ["MAA_WEB_ALLOW_ARBITRARY_SHELL"] = setting
            self.assertFalse(arbitrary_shell_allowed())
            with self.assertRaises(ValueError):
                await spawn_command(command)
        self.shell.assert_awaited_once_with(command, stderr=asyncio.subprocess.DEVNULL)

    async def test_container_identity_and_status_before_stopping(self):
        proc = self.execute.return_value
        proc.returncode = 0
        key = "f" * 64
        for value in ("", f"/other|{key}|running", f"/redroid|{key}|paused", "/redroid|--help|running"):
            proc.communicate.return_value = (value.encode(), None)
            with self.assertRaises(RuntimeError):
                await stop_redroid(lambda: self.fail("unexpected stop"))
        proc.communicate.return_value = (f"/redroid|{key}|exited".encode(), None)
        await stop_redroid(lambda: None)
        proc.returncode = 1
        with self.assertRaises(RuntimeError):
            await stop_redroid(lambda: self.fail("unexpected stop"))
        for command in self.execute.await_args_list:
            self.assertEqual(command.args[:3], ("docker", "container", "inspect"))
            self.assertEqual(command.args[-1], "redroid")
        self.shell.assert_not_called()
