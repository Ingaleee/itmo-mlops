"""Verify the caller and content of the release selected for the student namespace."""

import hashlib
import io
import json
from zipfile import ZipFile

import pytest

from scripts import teaching_release as release


REVISION = "a" * 40


def digest(payload):
    return "sha256:" + hashlib.sha256(payload).hexdigest()


RUN = {
    "head_repository": {"full_name": "Ingaleee/itmo-mlops"},
    "head_sha": REVISION,
    "head_branch": "main",
    "event": "push",
    "path": ".github/workflows/lab3.yml",
    "status": "completed",
    "conclusion": "success",
}
IMAGES = {
    "revision": REVISION,
    "app": "ghcr.io/ingaleee/esolovev-knowledge@" + digest(b"portal"),
    "ollama": "ghcr.io/ingaleee/esolovev-ollama-cpu@" + digest(b"ollama"),
}


@pytest.mark.parametrize("override", [
    {"head_branch": "other"},
    {"event": "pull_request"},
    {"path": ".github/workflows/lab3-teaching.yml"},
    {"head_repository": {"full_name": "other/itmo-mlops"}},
    {"conclusion": "failure"},
    {"status": "in_progress"},
])
def test_require_successful_main_build(override):
    with pytest.raises(ValueError):
        release.verify_run({**RUN, **override}, REVISION)


@pytest.mark.parametrize("path", [
    "lab3/app/portal.py", "lab3/scripts/verify_portal.py", "lab3/control-questions.json",
    "docs/verification/lab3-privacy.json", "lab3/deploy/base.yaml", "lab3/Dockerfile",
])
def test_delivery_patch_cannot_change_inputs_or_runtime(monkeypatch, path):
    files = [".github/workflows/lab3-teaching.yml", "lab3/scripts/teaching_integration.py",
             "lab3/scripts/teaching_release.py", "lab3/tests/test_teaching.py", "lab3/DEMO.md"]
    monkeypatch.setattr(release.subprocess, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(release.subprocess, "check_output", lambda *args: b"\0".join(p.encode() for p in files))
    assert release.verify_run(RUN, "b" * 40) == REVISION
    files.append(path)
    with pytest.raises(ValueError, match="current code"):
        release.verify_run(RUN, "b" * 40)


def test_require_immutable_verified_artifact(monkeypatch):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr("knowledge-images.json", json.dumps(IMAGES))
    artifact = {
        "id": 42, "expired": False, "name": "knowledge-images",
        "digest": digest(buffer.getvalue()),
    }
    api = {
        "runs/123": json.dumps(RUN),
        "runs/123/artifacts": json.dumps({"artifacts": [artifact]}),
        "artifacts/42/zip": buffer.getvalue(),
    }
    monkeypatch.setattr(release, "api", api.__getitem__)

    assert release.load_images("123", REVISION) == IMAGES
    api["artifacts/42/zip"] += b"modified"
    with pytest.raises(ValueError, match="checksum"):
        release.load_images("123", REVISION)
    api["runs/123/artifacts"] = json.dumps({"artifacts": [{**artifact, "expired": True}]})
    with pytest.raises(ValueError, match="current"):
        release.load_images("123", REVISION)


def test_registry_must_match_source_digest(monkeypatch):
    inspected = []

    def manifest(args, timeout):
        image = args[-1]
        assert args[:-1] == ["docker", "buildx", "imagetools", "inspect", "--raw"]
        inspected.append(image)
        return b"portal" if "esolovev-knowledge@" in image else b"ollama"

    monkeypatch.setattr(release.subprocess, "check_output", manifest)
    target = release.verify_images(IMAGES, "docker.io")
    assert inspected == [IMAGES["app"], target["app"], IMAGES["ollama"], target["ollama"]]
    for key in ("app", "ollama"):
        assert target[key] == IMAGES[key].replace("ghcr.io/ingaleee", "docker.io/inga1e")
    assert release.verify_images(IMAGES, "ghcr.io") == IMAGES
    with pytest.raises(ValueError, match="immutable"):
        release.verify_images({**IMAGES, "app": "other/knowledge:latest"}, "docker.io")
    monkeypatch.setattr(release.subprocess, "check_output", lambda *a, **k: b"repacked")
    with pytest.raises(ValueError, match="OCI manifest"):
        release.verify_images(IMAGES, "docker.io")
