"""``python run.py`` starts the API and the page with the settings of its options, the shell and ``.env``.

The order is: a command-line option, then a variable exported in the shell, then ``.env``, then the
default. Both servers listen on the address ``--host`` names: this machine by default.

``run.main`` runs for real. The storage check, the build, the two processes, the readiness
wait and the SIGTERM handler are simulated, so a test reads the command and the environment
each process would have started with. The simulated processes report they stopped, so
``main`` returns 1 right after starting them.
"""
import contextlib
import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from typing import NamedTuple, Optional
from unittest import mock

import run
from src.infra import config

LAUNCH_VARIABLES = ("ADMIN_PASSWORD", "API_PORT", "UI_PORT", "DATA_DIR", "STORAGE_DIR")
"""Variables each test sets itself: the shell's values would move the ports, the password check or the dataset."""


class InterruptingClock:
    """Stands in for ``run.time`` only: ``sleep`` is Ctrl+C and everything else is the real ``time`` module."""

    def sleep(self, seconds):
        raise KeyboardInterrupt

    def __getattr__(self, name):
        return getattr(time, name)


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
    def launch(self, *argv: str, environ: Optional[dict] = None, dotenv: str = "",
               page_ready: bool = True, running: bool = False) -> Launch:
        """Run ``run.main(argv)`` with the shell's environment minus ``LAUNCH_VARIABLES``, plus ``environ``.

        The repository's ``.env`` (``config.ENV_FILE``) is replaced by a file holding ``dotenv``.
        ``page_ready=False`` makes the page miss its readiness wait. ``running=True`` keeps both
        processes alive until the watch loop's first sleep, which stands for Ctrl+C; otherwise they
        report they stopped and ``main`` returns 1.
        """
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env_file = Path(folder.name) / ".env"
        env_file.write_text(dotenv)
        shell = {name: value for name, value in os.environ.items() if name not in LAUNCH_VARIABLES}
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, {**shell, **(environ or {})}, clear=True), \
                mock.patch.object(config, "ENV_FILE", env_file), \
                mock.patch.object(run, "storage_ready", return_value=True), \
                mock.patch.object(run.subprocess, "run") as build, \
                mock.patch.object(run.subprocess, "Popen") as popen, \
                mock.patch.object(run, "wait_until_ready",
                                  side_effect=lambda url, *_, **__: page_ready or "/_stcore/" not in url) as wait, \
                mock.patch.object(run, "time", InterruptingClock()), \
                mock.patch.object(run.signal, "signal"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
            if running:
                popen.return_value.poll.return_value = None
            code = run.main(list(argv))
        started = {call.args[0][2]: (call.args[0], call.kwargs["env"]) for call in popen.call_args_list}
        return Launch(code, started.get("uvicorn"), started.get("streamlit"), wait, build, stderr.getvalue())

    def test_each_dataset_runs_on_its_own_storage(self):
        """The API process resolves the storage of the dataset it runs: an exported DATA_DIR=data no longer gets storage/full."""
        for argv, environ, dotenv, storage in (((), {}, "", "storage/full"), (("--seed",), {}, "", "storage"),
                                               ((), {"DATA_DIR": "data"}, "", "storage"),
                                               ((), {}, "DATA_DIR=data\n", "storage"),
                                               ((), {}, "DATA_DIR=\n", "storage/full"),
                                               ((), {"DATA_DIR": ""}, "", "storage/full")):
            with self.subTest(argv=argv, environ=environ, dotenv=dotenv):
                launch = self.launch(*argv, environ=environ, dotenv=dotenv)
                with mock.patch.dict(os.environ, launch.api[1], clear=True), mock.patch.object(config, "load_env_file"):
                    self.assertEqual(config.load_settings().storage_dir, config.ROOT / storage)

    def test_ports_come_from_dotenv(self):
        """The lines .env.example ships, uncommented, inline comments included."""
        launch = self.launch(dotenv="API_PORT=9000      # API with the agent and the RAG; interactive docs at /docs\n"
                                    "UI_PORT=9501       # Streamlit page\n")
        self.assertEqual(option(launch.api[0], "--port"), "9000")
        self.assertEqual(option(launch.page[0], "--server.port"), "9501")
        self.assertEqual(launch.page[1]["API_URL"], "http://localhost:9000")

    def test_an_option_beats_the_shell_which_beats_dotenv(self):
        dotenv = "API_PORT=9000\nUI_PORT=9501\n"
        shell = {"API_PORT": "9100", "UI_PORT": "9601"}
        launch = self.launch(environ=shell, dotenv=dotenv)
        self.assertEqual((option(launch.api[0], "--port"), option(launch.page[0], "--server.port")), ("9100", "9601"))
        launch = self.launch("--api-port", "9200", "--ui-port", "9701", environ=shell, dotenv=dotenv)
        self.assertEqual((option(launch.api[0], "--port"), option(launch.page[0], "--server.port")), ("9200", "9701"))

    def test_a_blank_port_keeps_the_default(self):
        launch = self.launch(dotenv="API_PORT=\nUI_PORT=\n")
        self.assertEqual((option(launch.api[0], "--port"), option(launch.page[0], "--server.port")), ("8000", "8501"))

    def test_an_invalid_port_stops_with_a_usage_error(self):
        """argparse's error and exit code 2, as for a bad --api-port, instead of a traceback."""
        with self.assertRaises(SystemExit) as raised:
            self.launch(dotenv="API_PORT=abc\n")
        self.assertEqual(raised.exception.code, 2)

    def test_dataset_comes_from_dotenv(self):
        api_env = self.launch(dotenv="DATA_DIR=data\nSTORAGE_DIR=somewhere\n").api[1]
        self.assertEqual((api_env["DATA_DIR"], api_env["STORAGE_DIR"]), ("data", "somewhere"))

    def test_an_exported_data_dir_beats_dotenv(self):
        api_env = self.launch(environ={"DATA_DIR": "data/full"}, dotenv="DATA_DIR=data\n").api[1]
        self.assertEqual(api_env["DATA_DIR"], "data/full")

    def test_seed_beats_the_shell_and_dotenv(self):
        """--seed is an explicit option: the API and the storage build both get the benchmark seed."""
        other = {"DATA_DIR": "data/full", "STORAGE_DIR": "storage/full"}
        for environ, dotenv in ((other, ""), ({}, "DATA_DIR=data/full\nSTORAGE_DIR=storage/full\n")):
            with self.subTest(environ=environ, dotenv=dotenv):
                launch = self.launch("--seed", "--rebuild", environ=environ, dotenv=dotenv)
                for env in (launch.api[1], launch.build.call_args.kwargs["env"]):
                    self.assertEqual((env["DATA_DIR"], env["STORAGE_DIR"]), ("data", "storage"))

    def test_offline_beats_agent_llm_in_dotenv(self):
        """run.py now carries .env's values to the API: --offline must still switch the LLM off."""
        self.assertEqual(self.launch("--offline", dotenv="AGENT_LLM=on\n").api[1]["AGENT_LLM"], "off")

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
        """run.py loads .env before it checks: a password there is enough."""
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

    def test_a_page_slower_than_60_seconds_is_reported_and_run_keeps_going(self):
        launch = self.launch(page_ready=False, running=True)
        self.assertIn("did not answer within 60 seconds", launch.stderr)
        self.assertIn("http://localhost:8501", launch.stderr)
        self.assertEqual(launch.code, 0)
        self.assertNotIn("did not answer", self.launch(running=True).stderr)

    def test_a_page_process_that_stopped_is_not_reported_as_slow(self):
        launch = self.launch(page_ready=False)
        self.assertNotIn("did not answer", launch.stderr)
        self.assertIn("A process stopped", launch.stderr)
        self.assertEqual(launch.code, 1)


if __name__ == "__main__":
    unittest.main()
