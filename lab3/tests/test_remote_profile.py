import pytest

from scripts.deploy import resources
from scripts.verify_portal import verified_remote


def test_university_backend_has_one_dedicated_mandatory_credential():
    docs = resources("app", "ollama", provider="petrsu")
    total_mib = 0
    for doc in docs:
        if doc["kind"] != "Deployment":
            continue
        spec = doc["spec"]["template"]["spec"]
        for container in spec["containers"]:
            total_mib += int(container["resources"]["limits"]["memory"][:-2])
            env = {e["name"]: e for e in container.get("env", [])}
            assert "LLM7_API_KEY" not in env
            if container["name"] != "portal":
                assert "PETRSU_API_KEY" not in env
                continue
            assert env["CLOUD_PROVIDER"]["value"] == "petrsu"
            assert env["CLOUD_MODEL"]["value"] == "assistant-fast"
            assert env["CLOUD_BASE_URL"]["value"] == "https://llm.cs.petrsu.ru/v1"
            assert env["CLOUD_TIMEOUT_SECONDS"]["value"] == "90"
            assert env["PETRSU_API_KEY"]["valueFrom"]["secretKeyRef"] == {
                "name": "knowledge-petrsu", "key": "api-key"
            }
    assert total_mib == 3776
    assert total_mib * 1024**2 < 4_000_000_000
    assert "PETRSU_API_KEY" not in str(resources("app", "ollama"))


@pytest.mark.parametrize(
    "change",
    [
        {"provider": "mock"}, {"provider": "llm7"}, {"model": "another"},
        {"mode": "local"}, {"reason": "cloud_quota"},
        {"calls": {"local": 1, "cloud": 1}}, {"calls": {"local": 0, "cloud": 2}},
    ],
)
def test_remote_evidence_requires_the_requested_provider_and_one_call(change):
    observed = {
        "mode": "cloud", "reason": "cloud_available", "provider": "petrsu",
        "model": "assistant-fast", "calls": {"local": 0, "cloud": 1},
    }
    assert verified_remote(observed, "petrsu", "assistant-fast")
    assert not verified_remote(observed | change, "petrsu", "assistant-fast")
