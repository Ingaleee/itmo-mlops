"""Public-fixture portal -> real MCP -> fault cloud -> real CPU acceptance.

Only the cloud is simulated. The portal runs locally against port-forwarded
Kubernetes services. This does not certify external llm7 connectivity or quality.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.verify_portal import facts


def create_app():
    """Record prompt hashes at both real HTTP call boundaries, never bodies."""
    from app.generation import ModelGateway
    from app.portal import create_app as portal_app

    generate = ModelGateway.generate

    async def observed(self, messages, local=False):
        encoded = json.dumps(messages, ensure_ascii=False, sort_keys=True).encode()
        with Path(os.environ['FAILOVER_TRACE']).open('a', encoding='utf-8') as trace:
            trace.write(json.dumps({
                'local': local,
                'messages_sha256': hashlib.sha256(encoded).hexdigest(),
            }) + '\n')
        return await generate(self, messages, local=local)

    ModelGateway.generate = observed
    return portal_app()


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def start(module, port, environment):
    child = subprocess.Popen(
        [sys.executable, '-m', 'uvicorn', module, '--factory', '--host',
         '127.0.0.1', '--port', str(port), '--no-access-log'],
        cwd=ROOT, env=environment,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return child


def mock_app():
    from testing.cloud_mock import app
    return app


def wait_ready(http, url, children):
    for _ in range(100):
        assert all(child.poll() is None for child in children), 'Test service exited'
        try:
            if http.get(url).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise AssertionError('Test service did not become ready')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--local-base-url', required=True)
    parser.add_argument('--mcp-url', required=True)
    parser.add_argument('--mcp-token-file', required=True, type=Path)
    parser.add_argument('--portal-token-file', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    for url in (args.local_base_url, args.mcp_url):
        parsed = urlparse(url)
        assert parsed.scheme == 'http' and parsed.hostname == '127.0.0.1'

    children = []
    with tempfile.TemporaryDirectory(prefix='knowledge-failover-') as temporary:
        trace = Path(temporary) / 'calls.jsonl'
        cloud_url = f'http://127.0.0.1:{free_port()}'
        portal_url = f'http://127.0.0.1:{free_port()}'
        env = os.environ.copy()
        env.pop("PETRSU_API_KEY", None)
        env.pop("CLOUD_QUOTA_FILE", None)
        env.update(
            CLOUD_PROVIDER="llm7",
            MCP_URL=args.mcp_url,
            MCP_SERVICE_TOKEN=args.mcp_token_file.read_text().strip(),
            PORTAL_ACCESS_TOKEN=args.portal_token_file.read_text().strip(),
            LOCAL_BASE_URL=args.local_base_url,
            LOCAL_MODEL='line-local',
            CLOUD_BASE_URL=cloud_url + '/v1',
            CLOUD_MODEL='fault-fixture',
            CLOUD_QUOTA_CODES='mock_confirmed_quota',
            LLM7_API_KEY='mock-key-not-secret',
            FAILOVER_TRACE=str(trace),
        )
        mock_headers = {'Authorization': 'Bearer mock-key-not-secret'}
        report = {
            'status': 'failed',
            'cloud_provider': 'local fault simulator, not llm7',
            'local_provider': 'real Ollama CPU in isolated Kubernetes',
            'portal_location': 'CI runner, loopback only',
            'mcp_location': 'isolated Kubernetes, public acceptance fixture',
            'real_cloud_key_used': False,
            'checks': [],
        }
        try:
            with httpx.Client(timeout=120, trust_env=False) as http:
                model_url = args.local_base_url.removesuffix('/v1') + '/api/ps'
                running = http.get(model_url)
                running.raise_for_status()
                models = running.json()['models']
                assert len(models) == 1 and models[0]['size_vram'] == 0
                assert models[0]['size'] > 1_000_000_000
                report['ollama_cpu_verified'] = True

                children.append(start('scripts.verify_real_failover:mock_app',
                                      urlparse(cloud_url).port, env))
                children.append(start('scripts.verify_real_failover:create_app',
                                      urlparse(portal_url).port, env))
                wait_ready(http, portal_url + '/readyz', children)
                wait_ready(http, cloud_url + '/openapi.json', children)
                http.post(portal_url + '/api/login', json={
                    'token': env['PORTAL_ACCESS_TOKEN'],
                }).raise_for_status()
                question = next(case for case in json.loads(
                    (ROOT / 'control-questions.json').read_text(encoding='utf-8')
                ) if case['id'] == 'K04')
                body = {'query': question['question'], 'statuses': question['statuses']}

                def ask():
                    response = http.post(portal_url + '/api/ask', json=body)
                    response.raise_for_status()
                    return response.json()

                def control(mode):
                    http.post(cloud_url + '/control', headers=mock_headers,
                              json={'mode': mode}).raise_for_status()

                control('ok')
                baseline = ask()
                assert baseline['mode'] == 'cloud'
                assert baseline['reason'] == 'cloud_available'
                assert all(card['visibility'] == 'cloud_ok' for card in baseline['cards'])
                found = {card['id'] + '@' + card['version'] for card in baseline['cards']}
                assert set(question['required_documents']) <= found
                expected_hash = baseline['context_sha256']
                for mode, reason in [('429', 'cloud_rate_limit'), ('quota', 'cloud_quota')]:
                    control(mode)
                    first_call = len(trace.read_text().splitlines())
                    fallback = ask()
                    assert fallback['mode'] == 'local' and fallback['reason'] == reason
                    assert not facts('K04', fallback['answer'])
                    assert fallback['context_sha256'] == expected_hash
                    calls = [json.loads(line) for line in trace.read_text().splitlines()]
                    calls = calls[first_call:]
                    assert [call['local'] for call in calls] == [False, True]
                    assert len({call['messages_sha256'] for call in calls}) == 1
                    inspection = http.get(cloud_url + '/inspection', headers=mock_headers)
                    inspection.raise_for_status()
                    assert len(inspection.json()['requests']) == 1
                    assert calls[0]['messages_sha256'] == inspection.json()['requests'][0]['sha256']

                    # The simulator returns Retry-After: 1. Respect it even if
                    # future CPU runtimes complete in less than one second.
                    time.sleep(1.05)
                    control('ok')
                    recovered = ask()
                    assert recovered['mode'] == 'cloud'
                    assert recovered['reason'] == 'cloud_available'
                    assert recovered['context_sha256'] == expected_hash
                    report['checks'].append({
                        'cloud_fault': mode,
                        'fallback_route': fallback['mode'],
                        'fallback_reason': reason,
                        'factual_control': 'K04',
                        'missing_facts': [],
                        'answer': fallback['answer'],
                        'context_sha256': expected_hash,
                        'cloud_and_cpu_messages_identical': True,
                        'cloud_attempts_before_fallback': 1,
                        'latency_ms': fallback['latency_ms'],
                        'recovered_route': recovered['mode'],
                    })
                report['status'] = 'passed'
                print('Real CPU fallback and simulated cloud recovery passed')
        finally:
            for child in children:
                child.terminate()
            for child in children:
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=10)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
