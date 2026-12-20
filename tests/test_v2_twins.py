"""Exercise the real CLI wrapper against an offline process double."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from arga_twins_benchmark.arga_cli import ArgaCliError, SubprocessArgaCli
from arga_twins_benchmark.v2 import twins
from arga_twins_benchmark.v2.cases import make_case, scenario

RUN_ID = "12345678-1234-1234-1234-123456789abc"


class Process:
    def __init__(self, payload: object, code: int = 0) -> None:
        self.returncode = code
        self.payload = payload

    async def communicate(self, input: bytes) -> tuple[bytes, bytes]:
        assert json.loads(input) == {"api_key": "sensitive-arga"}
        await asyncio.sleep(0)
        return json.dumps(self.payload).encode(), b"sensitive-error-output"


class Fixture:
    def __init__(self, root: Path) -> None:
        self.path = root / "scenario.json"
        self.receipts = root / "receipts"
        self.receipt = self.receipts / f"{RUN_ID}.json"
        self.data = scenario(make_case("it_support", 1))
        self.path.write_text(json.dumps(self.data))
        self.saved: dict[str, Any] | None = None
        self.calls: list[str] = []
        self.fail_op = ""
        self.active = False
        self.names = sorted(self.data["twins"])
        seeds = {n: {"status": "seeded"} for n in self.names}
        self.ready: dict[str, Any] = {
            "run_id": RUN_ID,
            "status": "ready",
            "is_public": True,
            "access_profile": "candidate_api_only",
            "proxy_token": "sensitive-owner",
            "seed_results": {"results": seeds},
            "twins": {},
        }
        for name in self.names:
            host = f"r{RUN_ID.replace('-', '')}--{name}.sandbox.argalabs.com"
            self.ready["twins"][name] = {
                "base_url": f"https://pub-{host}",
                "admin_url": f"https://{host}",
                "env_vars": {"TOKEN": "sensitive-provider"},
            }
        self.reset: dict[str, Any] = {
            "run_id": RUN_ID,
            "status": "reset_complete",
            "baseline_kind": "scenario",
            "factory_reset": {n: {"status": "ok"} for n in self.names},
            "seed_results": seeds,
        }
        self.terminal: dict[str, Any] = {"run_id": RUN_ID, "status": "torn_down", "twins": {}}

    async def invoke(self, *cmd: str, env: dict[str, str], **kwargs: Any) -> Process:
        assert kwargs["stdout"] == kwargs["stderr"] == asyncio.subprocess.PIPE
        assert not {"OPENAI_API_KEY", "GEMINI_API_KEY", "ARGA_API_KEY", "GOOGLE_API_KEY"} & env.keys()
        config = Path(env["HOME"]) / ".config/arga/config.json"
        assert kwargs["stdin"] == asyncio.subprocess.PIPE
        assert config.is_symlink() and config.readlink() == Path("/dev/fd/0")
        assert cmd[0] == "offline-arga"
        scenarios = cmd[1:3] == ("test-runner", "scenarios")
        assert scenarios or cmd[1] == "twin-runs"
        op = cmd[3 if scenarios else 2]
        assert ("--json" in cmd) == (op != "get")
        assert cmd[cmd.index("--api-url") + 1] == "https://arga.example"
        self.calls.append(op)
        if self.fail_op == op:
            return Process("sensitive-output", code=1)
        if op == "list":
            assert cmd[cmd.index("--tag") + 1] == self.data["tags"][-1]
            return Process([{"id": "fixture"}] if self.saved else [])
        if op == "import":
            assert self.saved is None
            data = json.loads(Path(cmd[cmd.index("--file") + 1]).read_text())
            assert data == self.data
            assert "prompt" not in data
            self.saved = {"id": "fixture", **data}
            return Process(self.saved)
        if op == "get":
            assert cmd[-1] == "fixture"
            return Process(self.saved)
        if op == "create":
            assert cmd[cmd.index("--scenario-id") + 1] == "fixture"
            assert cmd[cmd.index("--twins") + 1] == ",".join(self.names)
            assert "--candidate-safe" in cmd and "--wait" not in cmd
            self.active = True
            return Process({"run_id": RUN_ID})
        assert RUN_ID in cmd
        if op == "status":
            return Process(self.ready if self.active else self.terminal)
        if op == "reset":
            self.ready["proxy_token"] = "sensitive-refreshed"
            return Process(self.reset)
        assert op == "teardown"
        self.active = False
        return Process({"status": "tearing_down", "details": "sensitive-trace"})


@pytest.fixture
def fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fixture:
    result = Fixture(tmp_path)
    monkeypatch.setenv("ARGA_API_URL", "https://arga.example")
    monkeypatch.setenv("ARGA_CLI_BIN", "offline-arga")
    monkeypatch.setenv("ARGA_API_KEY", "sensitive-arga")
    for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.setenv(key, "sensitive-model")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", result.invoke)
    return result


async def _trial(fixture: Fixture, *, reset: bool = True) -> None:
    async with twins.provision(fixture.path, fixture.receipts, reset=reset) as run:
        assert run.proxy_token == ("sensitive-refreshed" if reset else "sensitive-owner")
        assert "sensitive" not in repr(run)
        receipt = json.loads(fixture.receipt.read_text())
        assert receipt["ready"] and receipt["seed_verified"] and receipt["reset_verified"] == reset
        assert not receipt["cleanup_succeeded"]


def test_exact_stage_reset_reuse_and_cleanup(fixture: Fixture) -> None:
    asyncio.run(_trial(fixture))
    assert fixture.calls[:4] == ["list", "import", "list", "get"]
    assert fixture.calls[4:] == ["create", "status", "reset", "status", "teardown", "status"]
    receipt = json.loads(fixture.receipt.read_text())
    assert receipt["cleanup_succeeded"] and receipt["terminal_status"] == "torn_down"
    assert receipt["content_sha256"] == fixture.data["tags"][-1].split(":")[-1]
    assert receipt["scenario_id"] == "fixture" and receipt["run_id"] == RUN_ID
    assert not fixture.receipt.stat().st_mode & 0o077
    assert "sensitive" not in fixture.receipt.read_text() and "https" not in fixture.receipt.read_text()
    fixture.ready["proxy_token"] = "sensitive-owner"
    asyncio.run(_trial(fixture, reset=False))
    assert fixture.calls[-6:] == ["list", "get", "create", "status", "teardown", "status"]
    assert not json.loads(fixture.receipt.read_text())["reset_requested"]


def test_reuse_checks_complete_saved_content(fixture: Fixture) -> None:
    fixture.saved = {"id": "fixture", **fixture.data, "seed_config": {}}
    with pytest.raises(ArgaCliError, match="differs"):
        asyncio.run(_trial(fixture))
    assert fixture.calls == ["list", "get"]


@pytest.mark.parametrize("change", [{"prompt": "LLM"}, {"description": "changed"}, {"tags": []}])
def test_local_digest_and_schema_checked_before_import(fixture: Fixture, change: dict[str, Any]) -> None:
    fixture.path.write_text(json.dumps({**fixture.data, **change}))
    with pytest.raises(ValueError):
        asyncio.run(_trial(fixture))
    assert not fixture.calls


@pytest.mark.parametrize(
    "change",
    [
        {"status": "failed"},
        {"access_profile": "full"},
        {"is_public": False},
        {"proxy_token": None},
        {"run_id": "another-run"},
        {"seed_results": {}},
        {"seed_results": {"error": "sensitive-error"}},
    ],
)
def test_invalid_environment_never_yields(fixture: Fixture, change: dict[str, Any]) -> None:
    fixture.ready.update(change)
    with pytest.raises(ArgaCliError) as caught:
        asyncio.run(_trial(fixture))
    assert "sensitive" not in str(caught.value)
    assert fixture.calls[-2:] == ["teardown", "status"]
    assert not json.loads(fixture.receipt.read_text())["ready"]


def test_wrong_origin_fails_closed(fixture: Fixture) -> None:
    fixture.ready["twins"]["gmail"]["base_url"] = "https://gmail.googleapis.com"
    with pytest.raises(ArgaCliError, match="origin"):
        asyncio.run(_trial(fixture))
    assert "reset" not in fixture.calls
    assert fixture.calls[-2:] == ["teardown", "status"]


@pytest.mark.parametrize(
    "change",
    [{"factory_reset": {}}, {"seed_results": {}}, {"run_id": "other"}, {"baseline_kind": "prompt"}],
)
def test_invalid_reset_never_yields(fixture: Fixture, change: dict[str, Any]) -> None:
    fixture.reset.update(change)
    with pytest.raises(ArgaCliError):
        asyncio.run(_trial(fixture))
    assert fixture.calls[-3:] == ["reset", "teardown", "status"]
    receipt = json.loads(fixture.receipt.read_text())
    assert receipt["seed_verified"] and not receipt["reset_verified"] and receipt["cleanup_succeeded"]


@pytest.mark.parametrize("change", [{"run_id": "other"}, {"twins": None}, {"status": "failed"}])
def test_teardown_needs_explicit_proof(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    monkeypatch.setattr(twins, "CLEANUP_CONFIRM_TIMEOUT_SECONDS", 0.01)
    fixture.terminal.update(change)
    with pytest.raises(ArgaCliError, match="confirm teardown"):
        asyncio.run(_trial(fixture))
    assert not json.loads(fixture.receipt.read_text())["cleanup_succeeded"]


def test_teardown_on_candidate_error(fixture: Fixture) -> None:
    async def failed() -> None:
        async with twins.provision(fixture.path, fixture.receipts):
            raise TimeoutError

    with pytest.raises(TimeoutError):
        asyncio.run(failed())
    assert json.loads(fixture.receipt.read_text())["cleanup_succeeded"]


def test_cli_error_redaction_and_single_create(fixture: Fixture) -> None:
    fixture.fail_op = "create"
    with pytest.raises(ArgaCliError) as caught:
        asyncio.run(_trial(fixture))
    assert "sensitive" not in str(caught.value)
    assert fixture.calls.count("create") == 1


def test_parallel_stage_saves_once(fixture: Fixture) -> None:
    async def stage_both() -> None:
        async with SubprocessArgaCli() as cli:
            ids = await asyncio.gather(twins.stage(cli, fixture.path), twins.stage(cli, fixture.path))
            assert ids == ["fixture", "fixture"]

    asyncio.run(stage_both())
    assert fixture.calls.count("import") == 1


@pytest.mark.parametrize("op", ["list", "get", "status"])
def test_temporary_read_failure_preserves_single_twin_run(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch, op: str
) -> None:
    fixture.fail_op = op
    delays: list[float] = []

    async def recover(delay: float) -> None:
        if delay > 0:
            delays.append(delay)
            fixture.fail_op = ""

    monkeypatch.setattr(asyncio, "sleep", recover)
    asyncio.run(_trial(fixture))
    assert delays == [2]
    assert all(fixture.calls.count(name) == 1 for name in ("import", "create", "reset", "teardown"))
    assert json.loads(fixture.receipt.read_text())["cleanup_succeeded"]


def test_read_failure_after_backoff_does_not_provision(fixture: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    fixture.fail_op = "list"

    async def skip(delay: float) -> None:
        assert delay >= 0

    monkeypatch.setattr(asyncio, "sleep", skip)
    with pytest.raises(ArgaCliError, match="list scenarios"):
        asyncio.run(_trial(fixture))
    assert fixture.calls == ["list"] * 5
