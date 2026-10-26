"""CLI errors remain actionable and cannot bypass the verified job pipeline."""

import json
from pathlib import Path

import pytest

from fastsim_configgen import cli
from fastsim_configgen.core import ConversionError
from fastsim_configgen.job import read_json
from fastsim_configgen.native import NativeValidationError
from fastsim_configgen.oss import ObjectVerificationError


@pytest.mark.parametrize("payload", [b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":Infinity}', b'{"x":1e400}', b"\xff"])
def test_json_rejects_ambiguous_or_nonfinite_input(payload):
    with pytest.raises(ConversionError):
        read_json(payload, "job")


@pytest.mark.parametrize(
    "error",
    [
        ConversionError("MISSING_FIELD", "bindings", "provide explicit bindings"),
        NativeValidationError("native template is invalid"),
        ObjectVerificationError("direct object GET failed"),
    ],
)
def test_cli_reports_rejection_and_no_success(monkeypatch, capsys, error):
    def reject(*args, **kwargs):
        raise error

    monkeypatch.setattr(cli, "convert_job", reject)
    assert cli.main(["job.json", "--output", "new.json"]) == 2
    captured = capsys.readouterr()
    assert not captured.out
    assert json.loads(captured.err)["status"] == "rejected"


def test_cli_preserves_explicit_paths_and_reports_success(monkeypatch, capsys):
    calls = []

    def convert(job_path, **kwargs):
        calls.append((job_path, kwargs))
        return {"status": "generated_static", "run": "new.json", "report": "new.report.json"}

    monkeypatch.setattr(cli, "convert_job", convert)
    assert cli.main(["job.json", "--output", "new.json", "--credentials", "local-s3cfg"]) == 0
    assert calls == [(Path("job.json"), {"output": Path("new.json"), "credentials_path": Path("local-s3cfg")})]
    captured = capsys.readouterr()
    assert not captured.err
    assert json.loads(captured.out)["status"] == "generated_static"


def test_cli_missing_job_is_rejected_without_credential_or_network_access(tmp_path, capsys):
    assert cli.main([str(tmp_path / "absent.json"), "--output", str(tmp_path / "run.json")]) == 2
    result = json.loads(capsys.readouterr().err)
    assert result["diagnostic"]["code"] == "JOB_UNREADABLE"
    assert not (tmp_path / "run.json").exists()
