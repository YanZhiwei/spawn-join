"""Keep provider live checks opt-in, including runs started by an IDE."""

from pathlib import Path

import pytest
from _pytest.terminal import TerminalReporter

_LIVE_DIR = Path(__file__).with_name("live")


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("provider live tests")
    group.addoption(
        "--run-live",
        action="store_true",
        default=False,
        help="Explicitly enable configured provider calls.",
    )
    group.addoption(
        "--live-single",
        action="store_true",
        help="Require exactly one selected live test before running it.",
    )
    group.addoption(
        "--live-model-file",
        default=None,
        help="Explicit model catalog for live checks; never auto-discovered.",
    )
    group.addoption(
        "--live-env-file",
        type=Path,
        help="Optional credential file for live checks. If absent, use the process environment.",
    )
    group.addoption(
        "--live-model",
        default=None,
        help="Catalog alias; otherwise each check uses its protocol name.",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.pluginmanager.register(
        _LivePolicy(bool(config.getoption("--run-live"))), "spawn_join_live_policy"
    )


class _LivePolicy:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self.live_nodes: set[str] = set()
        self.passed_nodes: set[str] = set()
        self.missing_success = False

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        for item in items:
            if item.path.is_relative_to(_LIVE_DIR):
                item.add_marker(pytest.mark.live)
                if not self.enabled:
                    item.add_marker(
                        pytest.mark.skip(
                            reason="Live calls require --run-live and --live-model-file."
                        )
                    )

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        self.live_nodes = {
            item.nodeid for item in session.items if item.path.is_relative_to(_LIVE_DIR)
        }
        if session.config.getoption("--live-single") and (
            len(self.live_nodes) != 1 or len(session.items) != 1
        ):
            raise pytest.UsageError(
                "Select exactly one live test function for --live-single."
            )

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if (
            report.nodeid in self.live_nodes
            and report.when == "call"
            and report.passed
            and not getattr(report, "wasxfail", False)
        ):
            self.passed_nodes.add(report.nodeid)

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        if (
            self.enabled
            and not session.config.getoption("collectonly")
            and exitstatus == pytest.ExitCode.OK
            and not self.passed_nodes
        ):
            self.missing_success = True
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter: TerminalReporter) -> None:
        if self.missing_success:
            terminalreporter.write_line(
                "--run-live: no live test completed successfully; skipped, deselected and xfailed cases are not live verification.",
                red=True,
            )
