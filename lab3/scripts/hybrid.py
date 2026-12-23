"""Use a loopback portal with Kubernetes MCP and Ollama, keeping the key on this host."""

import argparse
import asyncio
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.generation import CloudCircuit
from app.portal import create_app

ROOT = Path(__file__).resolve().parents[1]
LLM7 = "https://api.llm7.io/v1"


def credential(path):
    value = path.read_text(encoding="utf-8-sig").strip()
    if len(value) < 24 or any(char.isspace() for char in value):
        raise ValueError("Invalid credential file")
    return value


@contextmanager
def process(command, **kwargs):
    child = subprocess.Popen(command, cwd=ROOT, **kwargs)
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


@contextmanager
def forward(config, service, remote_port, env):
    command = [
        "kubectl",
        "--kubeconfig",
        str(config),
        "-n",
        "itmo-student-01",
        "port-forward",
        "--address=127.0.0.1",
        "service/" + service,
        f":{remote_port}",
    ]
    # Read the port chosen by the process instead of probing an unrelated listener.
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "startup.log"
        with (
            path.open("wb") as stream,
            process(command, stdout=stream, env=env) as child,
        ):
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline and child.poll() is None:
                match = re.search(
                    rb"Forwarding from 127\.0\.0\.1:(\d+) ->", path.read_bytes()
                )
                if match:
                    yield f"http://127.0.0.1:{int(match[1])}"
                    return
                time.sleep(0.2)
            raise RuntimeError(f"Could not forward service {service}")


def check_catalog(model):
    with httpx.Client(timeout=12, trust_env=False) as client:
        response = client.get(LLM7 + "/models")
        response.raise_for_status()
        for item in response.json()["data"]:
            if (
                item["id"] == model
                and item.get("json_mode") is True
                and item.get("usage_based_only") is False
            ):
                return
    raise RuntimeError("Model missing or no longer eligible for the free JSON profile")


async def check_portal(app, args, client_env):
    server = uvicorn.Server(uvicorn.Config(app, access_log=False))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    raise RuntimeError("Portal stopped during startup")
                await asyncio.sleep(0.1)
            async with httpx.AsyncClient(timeout=15, trust_env=False) as http:
                response = await http.get(base + "/readyz")
                response.raise_for_status()
            verify = [
                sys.executable,
                "scripts/verify_portal.py",
                "--route",
                args.check,
                "--base-url",
                base,
                "--portal-token-file",
                str(args.portal_token.resolve()),
                "--privacy-audit",
                str(args.privacy_audit.resolve()),
                "--output",
                str(args.output.resolve()),
            ]
            if args.cases:
                verify.extend(["--cases", *args.cases])
            if args.check == "cloud":
                verify.extend(["--expected-provider", "llm7", "--expected-model", args.model])
            await asyncio.to_thread(
                subprocess.run, verify, cwd=ROOT, env=client_env, check=True
            )
            checked = len(set(args.cases)) if args.cases else 8
            expected = (
                {"cloud": 0, "local": checked}
                if args.check == "quota"
                else {"cloud": checked, "local": 0}
            )
            if app.state.gateway.calls != expected:
                raise RuntimeError("Unexpected provider call counts")
        finally:
            server.should_exit = True
            await task


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("kubeconfig", "mcp-token", "portal-token", "cloud-key", "quota-file"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--model", default="gemma4:31b")
    parser.add_argument("--port", type=int, default=18081)
    parser.add_argument("--check", choices=["cloud", "quota"])
    parser.add_argument("--cases", nargs="+")
    parser.add_argument(
        "--privacy-audit",
        type=Path,
        default=ROOT.parent / "docs/verification/lab3-privacy.json",
    )
    parser.add_argument("--output", type=Path, default=ROOT / "evidence/hybrid.json")
    args = parser.parse_args()
    quota = args.quota_file.resolve()
    if not quota.parent.is_dir():
        parser.error("The quota directory must already exist")
    inputs = {
        path.resolve()
        for path in (args.kubeconfig, args.mcp_token, args.portal_token, args.cloud_key)
    }
    outputs = {
        args.output.resolve(),
        args.output.with_name("verification-stage.json").resolve(),
    }
    if quota in inputs or (
        args.check and (outputs & (inputs | {quota}) or len(outputs) != 2)
    ):
        parser.error("Use separate paths for credentials, quota and report")
    remaining = CloudCircuit(quota).until - time.monotonic()
    if args.check == "quota":
        # A check must not overlap the first allowed live probe after the pause.
        check_budget = 180 + 430 * (len(args.cases) if args.cases else 8)
        if remaining <= check_budget:
            parser.error(
                "Insufficient quota pause left. Use the cloud check after recovery"
            )
    if args.check == "cloud" and remaining > 0:
        parser.error("Wait for the recorded Retry-After before a cloud check")
    if args.check != "quota":
        check_catalog(args.model)
    client_env = os.environ.copy()
    for key in ("MCP_SERVICE_TOKEN", "PORTAL_ACCESS_TOKEN", "LLM7_API_KEY", "PETRSU_API_KEY"):
        client_env.pop(key, None)
    config = args.kubeconfig.resolve()
    with (
        forward(config, "kb-mcp", 8000, client_env) as mcp,
        forward(config, "llm-local", 11434, client_env) as cpu,
    ):
        os.environ.update(
            MCP_URL=mcp + "/mcp",
            MCP_TIMEOUT_SECONDS="10",
            LOCAL_BASE_URL=cpu + "/v1",
            LOCAL_MODEL="line-local",
            LOCAL_BUDGET_SECONDS="360",
            CLOUD_PROVIDER="llm7",
            CLOUD_BASE_URL=LLM7,
            CLOUD_MODEL=args.model,
            CLOUD_QUOTA_CODES="quota_exceeded",
            CLOUD_QUOTA_FILE=str(quota),
            MCP_SERVICE_TOKEN=credential(args.mcp_token),
            PORTAL_ACCESS_TOKEN=credential(args.portal_token),
            LLM7_API_KEY=credential(args.cloud_key),
        )
        app = create_app()
        if args.check:
            asyncio.run(check_portal(app, args, client_env))
        else:
            uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
