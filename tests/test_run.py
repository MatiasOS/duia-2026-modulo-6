"""``python run.py`` starts the API and the page on the address ``--host`` names: this machine by default.

``run.main`` runs for real. The storage check, the build, the two processes, the readiness
wait and the SIGTERM handler are simulated, so a test reads the command and the environment
each process would have started with. The simulated processes report they stopped, so
``main`` returns 1 right after starting them.
"""
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple, Optional
from unittest import mock

import run
from src.infra import config

LAUNCH_VARIABLES = ("ADMIN_PASSWORD", "API_PORT", "UI_PORT", "DATA_DIR", "STORAGE_DIR")
"""Variables each test sets itself: the shell's values would move the ports, the password check or the dataset."""


class Launch(NamedTuple):
    """What ``run.main`` did, with the processes simulated."""

    code: int
    api: Optional[tuple[list[str], dict]]
    """The API's command and environment, or None if it was never started."""
    page: Optional[tuple[list[str], dict]]
    """The page's command and environment, or None if it was never started."""
    wait: mock.Mock
    """The readiness wait: its first argument is the URL ``run.py`` polls."""
    build: mock.Mock
    """``subprocess.run``: the storage build."""
    stderr: str


def option(command: list[str], name: str) -> str:
    """The value that follows ``name`` in ``command``."""
    return command[command.index(name) + 1]


class RunMainTest(unittest.TestCase):
    def launch(self, *argv: str, environ: Optional[dict] = None, dotenv: str = "") -> Launch:
        """Run ``run.main(argv)`` with the shell's environment minus ``LAUNCH_VARIABLES``, plus ``environ``.

        The repository's ``.env`` is replaced by a file holding ``dotenv``.
        """
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env_file = Path(folder.name) / ".env"
        env_file.write_text(dotenv)
        shell = {name: value for name, value in os.environ.items() if name not in LAUNCH_VARIABLES}
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, {**shell, **(environ or {})}, clear=True), \
                mock.patch.object(run, "ENV_FILE", env_file), \
                mock.patch.object(run, "storage_ready", return_value=True), \
                mock.patch.object(run.subprocess, "run") as build, \
                mock.patch.object(run.subprocess, "Popen") as popen, \
                mock.patch.object(run, "wait_until_ready", return_value=True) as wait, \
                mock.patch.object(run.signal, "signal"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
            code = run.main(list(argv))
        started = {call.args[0][2]: (call.args[0], call.kwargs["env"]) for call in popen.call_args_list}
        return Launch(code, started.get("uvicorn"), started.get("streamlit"), wait, build, stderr.getvalue())

    def test_each_dataset_runs_on_its_own_storage(self):
        """The API process resolves the storage of the dataset it runs: an exported DATA_DIR=data no longer gets storage/full."""
        for argv, environ, storage in (((), {}, "storage/full"), (("--seed",), {}, "storage"),
                                       ((), {"DATA_DIR": "data"}, "storage")):
            with self.subTest(argv=argv, environ=environ):
                launch = self.launch(*argv, environ=environ)
                with mock.patch.dict(os.environ, launch.api[1], clear=True), mock.patch.object(config, "load_env_file"):
                    self.assertEqual(config.load_settings().storage_dir, config.ROOT / storage)

    def test_listens_on_localhost_by_default(self):
        launch = self.launch()
        self.assertEqual(option(launch.api[0], "--host"), "127.0.0.1")
        self.assertEqual(option(launch.page[0], "--server.address"), "127.0.0.1")
        self.assertEqual(launch.page[1]["API_URL"], "http://localhost:8000")

    def test_host_opens_both_servers(self):
        launch = self.launch("--host", "0.0.0.0", environ={"ADMIN_PASSWORD": "secreto"})
        self.assertEqual(option(launch.api[0], "--host"), "0.0.0.0")
        self.assertEqual(option(launch.page[0], "--server.address"), "0.0.0.0")
        self.assertEqual(launch.page[1]["API_URL"], "http://localhost:8000")

    def test_specific_address_is_reached_directly(self):
        """A server listening on one address answers only there, so run.py polls and links that address."""
        launch = self.launch("--host", "192.168.0.10", environ={"ADMIN_PASSWORD": "secreto"})
        self.assertEqual(launch.page[1]["API_URL"], "http://192.168.0.10:8000")
        self.assertTrue(launch.wait.call_args_list[0].args[0].startswith("http://192.168.0.10:8000/"))

    def test_refuses_network_without_admin_password(self):
        """Refused before anything runs: no storage build, no process."""
        launch = self.launch("--host", "0.0.0.0", "--rebuild")
        self.assertEqual(launch.code, 2)
        self.assertEqual((launch.api, launch.page, launch.build.call_count), (None, None, 0))
        self.assertIn("ADMIN_PASSWORD", launch.stderr)

    def test_password_in_dotenv_allows_network(self):
        """run.py has not loaded .env yet, but the API will: a password there is enough."""
        launch = self.launch("--host", "0.0.0.0", dotenv="ADMIN_PASSWORD=secreto\n")
        self.assertEqual(option(launch.api[0], "--host"), "0.0.0.0")

    def test_empty_exported_password_wins_over_dotenv(self):
        """load_dotenv never overrides an exported variable, so the API would stay open."""
        launch = self.launch("--host", "0.0.0.0", environ={"ADMIN_PASSWORD": ""}, dotenv="ADMIN_PASSWORD=secreto\n")
        self.assertEqual(launch.code, 2)
        self.assertIsNone(launch.api)

    def test_loopback_needs_no_password(self):
        for host in ("127.0.0.1", "localhost", "::1"):
            with self.subTest(host=host):
                launch = self.launch("--host", host)
                self.assertEqual(option(launch.api[0], "--host"), host)


if __name__ == "__main__":
    unittest.main()
