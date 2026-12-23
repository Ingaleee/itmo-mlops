"""Resolve the immutable app and Ollama images before loading teaching credentials."""

import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / "lab3/evidence/teaching/release.json"
REPOSITORY = "Ingaleee/itmo-mlops"
SOURCE = "ghcr.io/ingaleee"
MIRROR = "docker.io/inga1e"


def verify_run(run, checkout):
    revision = run["head_sha"]
    if not (
        run["head_repository"]["full_name"] == REPOSITORY
        and run["head_branch"] == "main"
        and run["event"] in {"push", "workflow_dispatch"}
        and run["path"] == ".github/workflows/lab3.yml"
        and run["status"] == "completed"
        and run["conclusion"] == "success"
        and re.fullmatch("[0-9a-f]{40}", revision)
    ):
        raise ValueError("Expected a successful Knowledge Portal run from this repository's main")
    if revision != checkout:
        subprocess.run(["git", "merge-base", "--is-ancestor", revision, checkout], check=True)
        paths = subprocess.check_output(
            ["git", "diff", "--no-renames", "--name-only", "-z", revision, checkout]
        ).decode().split("\0")
        # A delivery-only change can reuse the tested images. Keep the application,
        # question verifier, input corpus audit and Kubernetes definitions pinned.
        delivery_only = {
            ".github/workflows/lab3-teaching.yml",
            "lab3/scripts/teaching_integration.py", "lab3/scripts/teaching_release.py",
            "lab3/tests/test_teaching.py", "lab3/tests/test_teaching_release.py",
            "docs/verification/lab3-gpu.json", "docs/verification/current-delivery.json",
            "docs/verification/lab3-gpu-teaching.json", "docs/verification/lab3-release-ci.json",
        }
        for path in filter(None, paths):
            if path not in delivery_only and not re.fullmatch(r"README\.md|lab3/[^/]+\.md|docs/.+\.md", path):
                raise ValueError("Run Knowledge Portal on the current code before deployment")
    return revision


def api(path):
    return subprocess.check_output(
        ["gh", "api", f"repos/{REPOSITORY}/actions/{path}"], timeout=60
    )


def load_images(run_id, checkout):
    if not re.fullmatch("[1-9][0-9]*", run_id):
        raise ValueError("Expected a numeric Knowledge Portal run ID")
    run = json.loads(api(f"runs/{run_id}"))
    revision = verify_run(run, checkout)
    artifacts = json.loads(api(f"runs/{run_id}/artifacts"))["artifacts"]
    matches = [a for a in artifacts if a["name"] == "knowledge-images" and not a["expired"]]
    if len(matches) != 1:
        raise ValueError("Expected one current knowledge-images artifact")
    artifact = matches[0]
    archive = api(f"artifacts/{artifact['id']}/zip")
    if "sha256:" + hashlib.sha256(archive).hexdigest() != artifact["digest"]:
        raise ValueError("Image artifact failed its GitHub checksum")
    with ZipFile(io.BytesIO(archive)) as zipped:
        images = json.loads(zipped.read("knowledge-images.json"))
    if images["revision"] != revision:
        raise ValueError("Image artifact belongs to another revision")
    return images


def verify_images(images, registry):
    target = {"docker.io": MIRROR, "ghcr.io": SOURCE}[registry]
    release = {"revision": images["revision"]}
    for key, name in (("app", "knowledge"), ("ollama", "ollama-cpu")):
        repository, _, digest = images[key].partition("@")
        if repository != f"{SOURCE}/esolovev-{name}" or not re.fullmatch("sha256:[0-9a-f]{64}", digest):
            raise ValueError("Expected the immutable lab 3 image from GHCR")
        release[key] = f"{target}/esolovev-{name}@{digest}"
        for image in dict.fromkeys([images[key], release[key]]):
            manifest = subprocess.check_output(
                ["docker", "buildx", "imagetools", "inspect", "--raw", image], timeout=60
            )
            if "sha256:" + hashlib.sha256(manifest).hexdigest() != digest:
                raise ValueError("OCI manifest does not match the successful CI build")
    return release


def main():
    if os.environ["GITHUB_REPOSITORY"] != REPOSITORY or os.environ["GITHUB_REF"] != "refs/heads/main":
        raise ValueError("Only this repository's main may deploy to the teaching cluster")
    checkout = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if checkout != os.environ["GITHUB_SHA"]:
        raise ValueError("Teaching checkout differs from the selected commit")
    run_id = os.environ["SOURCE_RUN_ID"]
    images = load_images(run_id, checkout)
    release = verify_images(images, os.environ["TEACHING_REGISTRY"])
    release.update(ci_run_id=run_id, checkout=checkout)
    RELEASE.parent.mkdir(parents=True, exist_ok=True)
    RELEASE.write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8")
    print(f"Verified the two published images of Knowledge Portal run {run_id}")


if __name__ == "__main__":
    main()
