"""Teaching acceptance must be safe with parked workloads and an expiring provider."""

import json
import sys

import pytest

from scripts import teaching_integration as teaching


def deployment(name, count=0):
    return {
        "metadata": {
            "name": name,
            "generation": 2,
            "labels": {teaching.LABEL: teaching.GROUP},
        },
        "spec": {
            "replicas": count,
            "selector": {"matchLabels": {"app": name}},
            "template": {"env": "not for export"},
        },
        "status": {
            "observedGeneration": 2,
            **({"readyReplicas": count, "replicas": count} if count else {}),
        },
    }


@pytest.mark.parametrize("old_count,fail", [(0, False), (0, True), (1, True)])
def test_run_restores_replicas_even_after_interruption(tmp_path, monkeypatch, old_count, fail):
    resources = {name: deployment(name, old_count) for name in teaching.OLD}
    resources.update({name: deployment(name) for name in teaching.NEW})
    initial = teaching.snapshot(resources)
    changes = []

    def read(kind, *names):
        if kind == "deployments":
            assert set(names) == set(resources)
            return {"items": list(resources.values())}
        assert kind == "pods"
        return {"items": []}

    def scale(cmd, timeout):
        assert cmd[: len(teaching.K)] == teaching.K
        action, item, condition, target = cmd[len(teaching.K) :]
        assert action == "scale"
        name = item.removeprefix("deployment/")
        assert condition == f"--current-replicas={resources[name]['spec']['replicas']}"
        count = int(target.removeprefix("--replicas="))
        resources[name] = deployment(name, count)
        changes.append((name, count))

    def verify(release, gpu):
        assert gpu and release == {"revision": "tested"}
        assert all(not item["spec"]["replicas"] for item in resources.values())
        for name in teaching.NEW:
            resources[name] = deployment(name, 1)
        if fail:
            raise TimeoutError("simulated failure")
        return {"status": "passed"}

    monkeypatch.setattr(teaching, "OUT", tmp_path)
    monkeypatch.setattr(teaching, "read_resource", read)
    monkeypatch.setattr(teaching, "run", scale)
    monkeypatch.setattr(teaching, "verify_teaching", verify)
    monkeypatch.setattr(sys, "argv", ["teaching_integration.py"])
    monkeypatch.setenv("VERIFY_PETRSU", "true")
    teaching.save("release.json", {"revision": "tested"})

    if fail:
        with pytest.raises(TimeoutError):
            teaching.main()
    else:
        teaching.main()
    assert teaching.snapshot(resources) == initial
    assert (tmp_path / "acceptance.json").exists() == (not fail)
    assert (tmp_path / "previous-labs-restored.json").exists()
    assert "not for export" not in (tmp_path / "previous-labs.json").read_text()
    if not old_count:
        assert changes == [(name, 0) for name in teaching.NEW]

    monkeypatch.setattr(sys, "argv", ["teaching_integration.py", "--restore-only"])
    monkeypatch.setattr(teaching, "restore_labs", lambda _: pytest.fail("double restoration"))
    teaching.main()


def test_restore_step_can_resume_after_runner_interrupt(tmp_path, monkeypatch):
    resources = {name: deployment(name) for name in teaching.NEW + teaching.OLD}
    original = teaching.snapshot(resources)
    monkeypatch.setattr(teaching, "OUT", tmp_path)
    teaching.save("previous-labs.json", original)
    restored = []
    monkeypatch.setattr(teaching, "restore_labs", restored.append)
    monkeypatch.setattr(sys, "argv", ["teaching_integration.py", "--restore-only"])
    teaching.main()
    assert restored == [original]


@pytest.mark.parametrize("wrong_image", [False, True])
def test_gpu_only_checks_installed_images_and_never_starts_ollama(monkeypatch, wrong_image):
    resources = {name: deployment(name) for name in teaching.NEW + teaching.OLD}
    for name in teaching.NEW:
        image = "changed" if wrong_image and name == "kb-mcp" else "immutable"
        resources[name]["spec"]["template"]["spec"] = {"containers": [{"image": image}]}
    calls = []
    monkeypatch.setattr(teaching, "deployments", lambda: resources)
    monkeypatch.setattr(teaching, "scale", lambda counts: calls.append(counts))
    monkeypatch.setattr(teaching, "pod_report", lambda *args: {"kb-mcp": 1, "knowledge-portal": 1})
    monkeypatch.setattr(teaching, "probe_inside_cluster", lambda: calls.append("mcp"))
    monkeypatch.setattr(teaching, "verify_provider", lambda: calls.append("provider"))
    monkeypatch.setattr(teaching, "verify_inside_cluster", calls.append)
    release = {"app": "immutable"}
    if wrong_image:
        with pytest.raises(RuntimeError, match="image"):
            teaching.verify_gpu_only(release)
        assert not calls
        return
    result = teaching.verify_gpu_only(release)
    assert calls == [{"kb-mcp": 1, "knowledge-portal": 1}, "mcp", "provider", "cloud"]
    assert result["cloud"]["control_answers"] == 8
    assert result["cpu"]["status"] == "not_requested"


def test_dont_replace_running_or_unsettled_workloads():
    resources = {name: deployment(name) for name in teaching.NEW + teaching.OLD}
    resources["llm-local"] = deployment("llm-local", 1)
    with pytest.raises(RuntimeError, match="Stop the previous"):
        teaching.snapshot(resources)

    resources["llm-local"] = deployment("llm-local")
    resources["esolovev-iris"]["status"]["observedGeneration"] = 1
    with pytest.raises(RuntimeError, match="desired replica counts"):
        teaching.snapshot(resources)


def test_petrsu_requires_independent_audit_and_rate_limit():
    commands, reports = teaching.checks("cloud")
    command, = commands
    assert command[command.index("--route") + 1] == "cloud"
    assert command[command.index("--expected-provider") + 1] == "petrsu"
    assert command[command.index("--expected-model") + 1] == "assistant-fast"
    assert command[command.index("--min-interval") + 1] == "22"
    assert command[command.index("--privacy-audit") + 1] == "evidence/privacy.json"
    assert "--cases" not in command
    assert "cloud-answers.json" in reports
    assert teaching.PRIVACY.name == "lab3-privacy.json"
    audit = json.loads(teaching.PRIVACY.read_text(encoding="utf-8"))
    assert [row["id"] for row in audit["control_contexts"]] == teaching.CONTROLS
    assert all(row["all_retrieved_and_selected_sources_cloud_ok"] for row in audit["control_contexts"])


def test_partial_or_fallback_evidence_cannot_certify_gpu():
    sample = {
        "status": "passed", "mode": "cloud", "provider": "petrsu",
        "model": "assistant-fast", "calls": {"cloud": 1, "local": 0},
        "missing_facts": [],
    }
    cases = [dict(sample, id=case) for case in teaching.CONTROLS]
    report = {"status": "passed", "cases": cases}
    teaching.check_results(report, "cloud")
    with pytest.raises(RuntimeError, match="Incomplete"):
        teaching.check_results({**report, "cases": cases[:-1]}, "cloud")
    cases[3]["calls"] = {"cloud": 1, "local": 1}
    with pytest.raises(RuntimeError, match="K04"):
        teaching.check_results(report, "cloud")


def test_only_post_restart_can_use_one_control():
    cpu = {
        "id": "K01", "status": "passed", "mode": "local", "provider": "ollama",
        "model": "line-local", "calls": {"cloud": 0, "local": 1}, "missing_facts": [],
    }
    result = {"status": "passed", "cases": [cpu]}
    teaching.check_results(result, "restart")
    with pytest.raises(RuntimeError, match="Incomplete"):
        teaching.check_results(result, "cpu")
    commands, reports = teaching.checks("cpu")
    assert commands[1][0] == "verify_runtime.py"
    assert "queue-and-filter.json" in reports
    assert teaching.checks("restart")[0][0][-2:] == ["--cases", "K01"]
