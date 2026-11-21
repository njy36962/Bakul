"""Exercise the PowerShell boundary without registering test tasks on the host."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows task helper")


def invoke(tmp_path, scenario, action="Install", at="21:00", *, nationwide=False):
    root = tmp_path / "workspace with spaces"
    (root / "scripts").mkdir(parents=True)
    (root / ".venv/Scripts").mkdir(parents=True)
    script = root / "scripts/refresh_prices.ps1"
    shutil.copyfile(Path("scripts/refresh_prices.ps1"), script)
    if scenario != "missing_python":
        (root / ".venv/Scripts/python.exe").touch()
    capture = root / "capture.json"
    # These functions shadow only the scheduler command boundary in a child shell.
    harness = root / "harness.ps1"
    header = "\n".join(
        f"${key} = '{str(value).replace(chr(39), chr(39) * 2)}'"
        for key, value in {"root": root, "scenario": scenario, "capture": capture}.items()
    )
    harness.write_text(
        header
        + "\n"
        + Path("tests/fixtures/refresh_scheduler_harness.ps1").read_text(encoding="utf-8")
        + f"\n& $scriptPath -Action {action} -At '{at}' -Json"
        + (" -Nationwide" if nationwide else "")
        + "\nexit $LASTEXITCODE\n",
        encoding="utf-8",
    )
    completed = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(harness)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return (
        completed,
        root,
        json.loads(capture.read_text(encoding="utf-8-sig")) if capture.exists() else None,
    )


@pytest.mark.parametrize("scenario", ["new", "owned"])
def test_install_and_reinstall_preserve_safe_execution_settings(tmp_path, scenario):
    result, root, registered = invoke(tmp_path, scenario, at="20:45")
    assert result.returncode == 0, result.stderr
    assert registered["Name"] == "Bakul-Daily-Price-Refresh"
    assert registered["Trigger"] == {"Daily": True, "At": "20:45"}
    assert registered["Principal"]["LogonType"] == "Interactive"
    assert registered["Principal"]["RunLevel"] == "Limited"
    assert registered["Settings"] == dict(
        StartWhenAvailable=True,
        MultipleInstances="IgnoreNew",
        LimitMinutes=45,
        RestartCount=2,
        RetryMinutes=20,
        Hidden=True,
    )
    assert registered["Action"]["WorkingDirectory"] == str(root)
    assert '-WindowStyle Hidden -File "' in registered["Action"]["Arguments"]
    assert registered["Action"]["Arguments"].endswith('refresh_prices.ps1" -Action Run')


@pytest.mark.parametrize(
    "scenario,action,at",
    [
        ("wrong_zone", "Install", "21:00"),
        ("unrelated", "Install", "21:00"),
        ("unrelated", "Uninstall", "21:00"),
        ("new", "Install", "25:00"),
    ],
)
def test_invalid_schedule_and_unrelated_task_are_never_modified(tmp_path, scenario, action, at):
    result, _, registered = invoke(tmp_path, scenario, action, at)
    assert result.returncode != 0
    assert registered is None


def test_uninstall_retains_logs_and_source_data(tmp_path):
    result, root, removed = invoke(tmp_path, "owned", "Uninstall")
    assert result.returncode == 0, result.stderr
    assert removed == {"Removed": "Bakul-Daily-Price-Refresh"}
    assert (root / "scripts/refresh_prices.ps1").exists()
    assert "retained" in result.stdout


def test_status_does_not_treat_task_exit_code_as_price_freshness(tmp_path):
    result, _, _ = invoke(tmp_path, "status", "Status")
    assert result.returncode == 0, result.stderr
    status = json.loads(result.stdout)
    assert status["Installed"] and status["LastTaskResult"] == 0
    assert status["LatestAttempt"] is None
    assert "fresh" not in status


def test_failure_before_python_start_has_failed_receipt_and_nonzero_exit(tmp_path):
    result, root, _ = invoke(tmp_path, "missing_python", "Run")
    assert result.returncode == 1
    log_root = root / "data/refresh/task-logs"
    receipt = json.loads((log_root / "latest.json").read_text(encoding="utf-8"))
    assert receipt["status"] == "failed" and receipt["exit_code"] == 1
    assert receipt["started_at_utc"] and receipt["finished_at_utc"]
    assert "Project Python is missing" in Path(receipt["log_file"]).read_text()


def test_native_refresh_failure_propagates_and_logs_stay_readable(tmp_path):
    result, root, _ = invoke(tmp_path, "native_failure", "Run")
    assert result.returncode == 23, result.stderr
    receipt = json.loads((root / "data/refresh/task-logs/latest.json").read_text())
    assert receipt["status"] == "failed" and receipt["exit_code"] == 23
    log = Path(receipt["log_file"]).read_text(encoding="utf-8")
    assert "fixture refresh output" in log and "fixture native failure" in log
    assert "\x00" not in log


def test_nationwide_task_has_separate_name_and_arguments(tmp_path):
    result, _, registered = invoke(tmp_path, "new", at="21:30", nationwide=True)
    assert result.returncode == 0, result.stderr
    assert registered["Name"] == "Bakul-Nationwide-Price-Refresh"
    assert registered["Trigger"] == {"Daily": True, "At": "21:30"}
    assert registered["Action"]["Arguments"].endswith('refresh_prices.ps1" -Action Run -Nationwide')


def test_nationwide_failure_writes_its_own_receipt(tmp_path):
    result, root, _ = invoke(tmp_path, "missing_python", "Run", nationwide=True)
    assert result.returncode == 1
    receipt_path = root / "data/nationwide-staging/task-logs/latest.json"
    assert json.loads(receipt_path.read_text())["status"] == "failed"
    assert not (root / "data/refresh/task-logs/latest.json").exists()
