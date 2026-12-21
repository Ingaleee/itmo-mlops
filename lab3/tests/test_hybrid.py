"""Verify the workstation launcher without opening a cluster or using a key."""

import json
import sys
import time

import pytest

from scripts import hybrid


@pytest.mark.parametrize(
    "route,seconds,expected",
    [
        ("cloud", 3600, "Wait for the recorded Retry-After"),
        ("quota", 0, "Insufficient quota pause left"),
        ("quota", 30, "Insufficient quota pause left"),
    ],
)
def test_wrong_check_stops_before_io(
    monkeypatch, tmp_path, capsys, route, seconds, expected
):
    quota = tmp_path / "quota.json"
    if seconds:
        quota.write_text(json.dumps({"retry_at": time.time() + seconds}))

    def unexpected(*args, **kwargs):
        pytest.fail("No network, kubectl or credential reads expected")

    monkeypatch.setattr(hybrid, "check_catalog", unexpected)
    monkeypatch.setattr(hybrid, "forward", unexpected)
    monkeypatch.setattr(hybrid, "credential", unexpected)
    args = ["hybrid.py", "--check", route, "--quota-file", str(quota)]
    for name in ("kubeconfig", "portal-token", "mcp-token", "cloud-key"):
        args.extend(["--" + name, str(tmp_path / name)])
    monkeypatch.setattr(sys, "argv", args)

    with pytest.raises(SystemExit) as exc:
        hybrid.main()
    assert exc.value.code == 2
    assert expected in capsys.readouterr().err
