"""Verify the selected teaching profile, then restore the exact previous replica counts."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zlib


ROOT = Path(__file__).resolve().parents[2]
LAB = ROOT / 'lab3'
OUT = ROOT / 'lab3/evidence/teaching'
K = ['kubectl', '--request-timeout=20s', '-n', 'itmo-student-01']
PRIVACY = ROOT / 'docs/verification/lab3-privacy.json'
OLD = ['esolovev-iris', 'esolovev-search-staging-mlops-search', 'esolovev-search-prod-mlops-search']
NEW = ['kb-mcp', 'knowledge-portal', 'llm-local']
LABEL = 'app.kubernetes.io/part-of'
GROUP = 'esolovev-knowledge'
CONTROLS = [f'K{i:02}' for i in range(1, 9)]


def run(args, *, timeout=90):
    subprocess.run(args, cwd=ROOT, check=True, timeout=timeout)


def capture(name, args, timeout=50):
    output = subprocess.check_output(K + args, timeout=timeout)
    (OUT / name).write_bytes(output)
    return output.decode('utf-8')


def read_resource(kind, *names):
    return json.loads(subprocess.check_output(K + ['get', kind, *names, '-o', 'json'], timeout=40))


def save(name, value):
    target = OUT / name
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(target)


def verify_provider():
    # Validate the portal container environment. Only a boolean leaves the Pod.
    check = '''import os
print(all((
    os.getenv("CLOUD_PROVIDER") == "petrsu",
    os.getenv("CLOUD_BASE_URL") == "https://llm.cs.petrsu.ru/v1",
    os.getenv("CLOUD_MODEL") == "assistant-fast",
    bool(os.getenv("PETRSU_API_KEY", "").strip()),
    not os.getenv("LLM7_API_KEY"),
)))'''
    value = subprocess.check_output(
        K + ['exec', 'deployment/knowledge-portal', '--', 'python', '-c', check], timeout=45
    )
    if value.strip() != b'True':
        raise RuntimeError('PetrSU profile or knowledge-petrsu is missing')


def probe_inside_cluster():
    # Keep the application's two-second MCP contract on its actual in-cluster
    # boundary. The workstation's multi-roundtrip tunnel is a different path.
    payload = {'script': (LAB / 'scripts/probe_mcp.py').read_text(encoding='utf-8'),
               'controls': (LAB / 'control-questions.json').read_text(encoding='utf-8')}
    runner = '''import json,os,sys
from pathlib import Path
payload=json.load(sys.stdin)
directory=Path('/tmp/teaching-acceptance')
directory.mkdir(exist_ok=True)
os.chdir(directory)
Path('control-questions.json').write_text(payload['controls'],encoding='utf-8')
exec(compile(payload['script'],'/app/scripts/probe_mcp.py','exec'),{'__name__':'__main__','__file__':'/app/scripts/probe_mcp.py'})
print('MCP_ACCEPTANCE_REPORT='+Path('evidence/mcp.json').read_text(encoding='utf-8'))
'''
    raw = subprocess.check_output(K + ['exec', '-i', 'deployment/knowledge-portal', '--', 'python', '-c', runner],
                                  input=json.dumps(payload).encode('utf-8'), timeout=150)
    report = json.loads(raw.decode('utf-8').rsplit('MCP_ACCEPTANCE_REPORT=', 1)[1])
    if report['status'] != 'passed' or [c['id'] for c in report['controls']] != CONTROLS:
        raise RuntimeError('Incomplete MCP acceptance report')
    save('mcp.json', report)
    print('Independent real MCP client passed all controls inside the teaching cluster', flush=True)


def checks(phase):
    output = {
        'cloud': 'cloud-answers.json',
        'cpu': 'control-answers.json',
        'restart': 'after-restart.json',
    }[phase]
    common = ['--base-url', 'http://127.0.0.1:8000', '--portal-token-file', 'portal.token']
    route = 'cloud' if phase == 'cloud' else 'local'
    controls = ['verify_portal.py', *common, '--route', route, '--output', output,
                '--privacy-audit', 'evidence/privacy.json']
    commands = [controls]
    reports = [output, 'verification-stage.json']
    if phase == 'cloud':
        controls.extend(['--expected-provider', 'petrsu', '--expected-model', 'assistant-fast',
                         '--min-interval', '22'])
    elif phase == 'restart':
        controls.extend(['--cases', 'K01'])
    else:
        commands.append(['verify_runtime.py', *common, '--output', 'queue-and-filter.json'])
        reports.append('queue-and-filter.json')
    return commands, reports


def verify_inside_cluster(phase):
    """Keep long-running HTTP verification alive when the operator tunnel drops."""
    commands, reports = checks(phase)
    directory = '/tmp/teaching-acceptance/' + phase
    payload = {'files': {name: (LAB / 'scripts' / name).read_text(encoding='utf-8')
                         for name in ['verify_portal.py', 'verify_runtime.py']},
               'controls': (LAB / 'control-questions.json').read_text(encoding='utf-8'),
               'privacy': PRIVACY.read_text(encoding='utf-8'),
               'directory': directory,
               'commands': commands,
               'guard': """import json,runpy,sys,traceback
from pathlib import Path
sys.argv=sys.argv[1:]
sys.path.insert(0,str(Path(sys.argv[0]).resolve().parent))
try:
 runpy.run_path(sys.argv[0],run_name='__main__')
except BaseException as error:
 report={'exception_type':type(error).__name__,'frames':[{'file':Path(frame.filename).name,'line':frame.lineno,'function':frame.name} for frame in traceback.extract_tb(error.__traceback__) if Path(frame.filename).name in ['verify_portal.py','verify_runtime.py']]}
 Path('verifier-error.json').write_text(json.dumps(report))
 raise
"""}

    payload['worker'] = """import json,subprocess,sys
from pathlib import Path
d=Path(__file__).parent
result={'status':'failed'}
try:
 for command in json.loads((d/'commands.json').read_text()):
  result['check']=Path(command[1]).name
  subprocess.run([command[0],str(d/'guard.py'),*command[1:]],check=True,timeout=1650)
 result={'status':'passed'}
except BaseException as error:
 result['exception_type']=type(error).__name__
 if (d/'verifier-error.json').exists(): result['diagnostic']=json.loads((d/'verifier-error.json').read_text())
 raise
finally:
 (d/'portal.token').unlink(missing_ok=True)
 (d/'runner-result.json').write_text(json.dumps(result))
"""
    launcher = '''import json,os,subprocess,sys
from pathlib import Path
p=json.load(sys.stdin)
os.umask(0o077)
d=Path(p['directory'])
(d/'scripts').mkdir(parents=True,exist_ok=True)
(d/'evidence').mkdir(exist_ok=True)
if not (d/'model').exists(): (d/'model').symlink_to('/app/model',target_is_directory=True)
for name,source in p['files'].items(): (d/'scripts'/name).write_text(source,encoding='utf-8')
(d/'control-questions.json').write_text(p['controls'],encoding='utf-8')
(d/'evidence/privacy.json').write_text(p['privacy'],encoding='utf-8')
token=d/'portal.token'
token.write_text(os.environ['PORTAL_ACCESS_TOKEN'],encoding='utf-8')
token.chmod(0o600)
commands=[[sys.executable,str(d/'scripts'/name),*args] for name,*args in p['commands']]
(d/'commands.json').write_text(json.dumps(commands))
worker=d/'worker.py'
(d/'guard.py').write_text(p['guard'],encoding='utf-8')
worker.write_text(p['worker'],encoding='utf-8')
(d/'runner-result.json').unlink(missing_ok=True)
(d/'verifier-error.json').unlink(missing_ok=True)
(d/'verification-stage.json').unlink(missing_ok=True)
env={'PYTHONPATH':'/app','PYTHONUNBUFFERED':'1','PYTHONDONTWRITEBYTECODE':'1',
     'PYTHONUTF8':'1','TOKENIZERS_PARALLELISM':'false'}
with (d/'worker.log').open('w') as log:
 child=subprocess.Popen([sys.executable,str(worker)],cwd=d,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True,close_fds=True)
print(json.dumps({'pid':child.pid,'started':True,'server_start':Path('/proc/1/stat').read_text().split()[21]}))
'''
    launched = json.loads(subprocess.check_output(
        K + ['exec', '-i', 'deployment/knowledge-portal', '--', 'python', '-c', launcher],
        input=json.dumps(payload).encode('utf-8'), timeout=60))
    probe = '''import json,sys
from pathlib import Path
d=Path(sys.argv[1])
result=json.loads((d/'runner-result.json').read_text()) if (d/'runner-result.json').exists() else {'status':'running'}
result['server_start']=Path('/proc/1/stat').read_text().split()[21]
p=d/sys.argv[2]
if p.exists():
 try:
  data=json.loads(p.read_text())
  result['controls']=[{'id':c['id'],'status':c['status'],'latency_ms':c['latency_ms']} for c in data['cases'] if c['id'] in ['K01','K02','K03','K04','K05','K06','K07','K08'] and c['status'] in ['passed','failed'] and isinstance(c['latency_ms'],int)]
 except ValueError: pass
print(json.dumps(result))
'''
    previous = ''
    deadline = time.monotonic() + (1700 if phase == 'cloud' else 1200)
    while time.monotonic() < deadline:
        try:
            state = json.loads(subprocess.check_output(
                K + ['exec', 'deployment/knowledge-portal', '--', 'python', '-c', probe,
                     directory, reports[0]], timeout=35))
        except (subprocess.SubprocessError, json.JSONDecodeError):
            time.sleep(10)
            continue
        if state['server_start'] != launched['server_start']:
            raise RuntimeError('Portal container restarted during acceptance; inspect Pod termination reason')
        progress = json.dumps(state)
        if progress != previous:
            print(progress, flush=True)
            previous = progress
        if state['status'] != 'running':
            break
        time.sleep(10)
    else:
        raise RuntimeError('In-cluster acceptance exceeded bounded wait')
    save('runner-' + phase + '.json', state)
    for name in reports:
        remote = """import base64,sys,zlib
from pathlib import Path
p = Path(sys.argv[1]) / sys.argv[2]
if p.exists():
    import json
    data = json.loads(p.read_bytes())
    # Publish references, never the retrieved document text or search fragments.
    for case in data.get('cases', []):
        for field in ('cards', 'sources'):
            case[field] = [{key: item[key] for key in ('number', 'id', 'version', 'anchor',
                            'visibility', 'status', 'url') if key in item}
                           for item in case[field]]
    print(base64.b64encode(zlib.compress(json.dumps(data).encode())).decode())
"""
        raw = subprocess.check_output(
            K + ['exec', 'deployment/knowledge-portal', '--', 'python', '-c', remote,
                 directory, name], timeout=60)
        if raw.strip():
            target = phase + '-' + name if name == 'verification-stage.json' else name
            save(target, json.loads(zlib.decompress(base64.b64decode(raw))))
        elif state['status'] != 'failed':
            raise RuntimeError(f'Missing {phase} report: {name}')
    if state['status'] != 'passed':
        raise RuntimeError(f'In-cluster {phase} verification failed, see runner-{phase}.json')
    result = json.loads((OUT / reports[0]).read_text(encoding='utf-8'))
    check_results(result, phase)
    if phase == 'cpu':
        queue = json.loads((OUT / 'queue-and-filter.json').read_text(encoding='utf-8'))
        if queue['status'] != 'passed':
            raise RuntimeError('Queue and cancellation verification failed')


def check_results(result, phase):
    expected = CONTROLS[:1] if phase == 'restart' else CONTROLS
    if result['status'] != 'passed' or [c['id'] for c in result['cases']] != expected:
        raise RuntimeError(f'Incomplete {phase} acceptance evidence')

    gpu = phase == 'cloud'
    route = 'cloud' if gpu else 'local'
    provider = 'petrsu' if gpu else 'ollama'
    model = 'assistant-fast' if gpu else 'line-local'
    calls = {'cloud': 1, 'local': 0} if gpu else {'cloud': 0, 'local': 1}
    for case in result['cases']:
        if not (
            case['status'] == 'passed'
            and case['mode'] == route
            and case['provider'] == provider
            and case['model'] == model
            and case['calls'] == calls
            and not case['missing_facts']
        ):
            raise RuntimeError(f"Unexpected {phase} result for {case['id']}")


def deployments():
    items = read_resource('deployments', *OLD, *NEW)['items']
    resources = {item['metadata']['name']: item for item in items}
    if set(resources) != set(OLD + NEW):
        raise RuntimeError('Expected the six existing course deployments')
    return resources


def at_count(resource, count):
    status = resource.get('status', {})
    # Kubernetes omits zero-valued status fields for parked workloads.
    return (
        resource['spec']['replicas'] == count
        and status.get('observedGeneration', 0) >= resource['metadata']['generation']
        and status.get('replicas', 0) == status.get('readyReplicas', 0) == count
    )


def template_hash(resource):
    data = json.dumps(resource['spec']['template'], sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def snapshot(resources):
    replicas = {name: item['spec']['replicas'] for name, item in resources.items()}
    for name in NEW:
        item = resources[name]
        if replicas[name] or item['metadata']['labels'].get(LABEL) != GROUP:
            raise RuntimeError('Stop the previous lab 3 profile before replacing it')
    if not all(at_count(resources[name], count) for name, count in replicas.items()):
        raise RuntimeError('Wait until all deployments reach their desired replica counts')
    return {
        'replicas': replicas,
        'templates': {name: template_hash(resources[name]) for name in OLD},
    }


def scale(counts):
    resources = deployments()
    for name, count in counts.items():
        current = resources[name]['spec']['replicas']
        if current != count:
            run(K + ['scale', 'deployment/' + name, f'--current-replicas={current}',
                     f'--replicas={count}'], timeout=40)
    deadline = time.monotonic() + 210
    while time.monotonic() < deadline:
        resources = deployments()
        if all(at_count(resources[name], count) for name, count in counts.items()):
            # A terminating Pod can still consume quota after status reaches zero.
            for name, count in counts.items():
                if count:
                    continue
                labels = resources[name]['spec']['selector']['matchLabels']
                selector = ','.join(f'{key}={value}' for key, value in labels.items())
                if read_resource('pods', '-l', selector)['items']:
                    break
            else:
                return resources
        time.sleep(3)
    raise RuntimeError('Replica counts did not converge within the teaching budget')


def restore_labs(original):
    replicas = original['replicas']
    if set(replicas) != set(OLD + NEW) or any(replicas[name] for name in NEW):
        raise RuntimeError('Invalid teaching profile snapshot')
    scale({name: 0 for name in NEW})
    final = scale({name: replicas[name] for name in OLD})
    if snapshot(final) != original:
        raise RuntimeError('Replica counts or lab 1/2 Pod templates changed')
    save('previous-labs-restored.json', {
        'status': 'passed', 'replicas': replicas, 'previous_templates_unchanged': True,
    })
    print('Original replica counts restored; Helm releases and PVC preserved', flush=True)


def pod_report(filename, release, expected=NEW):
    pods = read_resource('pods', '-l', f'{LABEL}={GROUP}')['items']
    details = {}
    for pod in pods:
        name = pod['metadata']['labels']['app']
        if name not in expected or name in details or pod['metadata'].get('deletionTimestamp'):
            raise RuntimeError('Unexpected teaching Pod set')
        image = release['ollama'] if name == 'llm-local' else release['app']
        container, = pod['spec']['containers']
        status, = pod['status']['containerStatuses']
        if container['image'] != image or not status['ready'] or status['restartCount']:
            raise RuntimeError(f'Unexpected image, readiness or restart count for {name}')
        details[name] = {
            'name': pod['metadata']['name'], 'uid': pod['metadata']['uid'],
            'image': image, 'image_id': status['imageID'],
            'ready': status['ready'], 'restarts': status['restartCount'],
            'resources': container['resources'],
        }
    if set(details) != set(expected):
        raise RuntimeError('Missing lab 3 Pod')
    save(filename, details)
    return details


def measure_cpu(stage):
    metric = ['exec', 'deployment/llm-local', '--', 'sh', '-c',
              'cat /sys/fs/cgroup/memory.current /sys/fs/cgroup/memory.peak '
              '/sys/fs/cgroup/memory.events /sys/fs/cgroup/cpu.stat']
    data = capture(f'resources-{stage}.txt', metric)
    for line in data.splitlines():
        if line.startswith(('oom ', 'oom_kill ')) and int(line.split()[1]):
            raise RuntimeError('Ollama exceeded its memory budget')


def verify_weights(stage):
    sha = json.loads((LAB / 'model/runtime.json').read_text(encoding='utf-8'))['weights_sha256']
    path = '/models/blobs/sha256-' + sha
    observed = capture(f'weights-{stage}.txt', [
        'exec', 'deployment/llm-local', '--request-timeout=95s', '--', 'sha256sum', path,
    ], timeout=100)
    if observed.split()[0] != sha:
        raise RuntimeError('Unexpected model weights on the teaching PVC')


def verify_gpu_only(release):
    # A separate milestone for the external model. Reuse the installed release
    # without changing its templates, reserving CPU-model memory or touching PVCs.
    required = ('kb-mcp', 'knowledge-portal')
    resources = deployments()
    for name in required:
        container, = resources[name]['spec']['template']['spec']['containers']
        if container['image'] != release['app']:
            raise RuntimeError(f'Installed image for {name} differs from tested release')
    scale({name: 1 for name in required})
    before = pod_report('pods-before.json', release, required)
    probe_inside_cluster()
    verify_provider()
    verify_inside_cluster('cloud')
    if pod_report('pods-after.json', release, required) != before:
        raise RuntimeError('Unexpected change of the serving Pods during GPU acceptance')
    return {
        **release, 'status': 'passed', 'environment': 'personal teaching Kubernetes',
        'namespace': 'itmo-student-01', 'mcp': 'passed', 'privacy': 'passed',
        'cloud': {'status': 'passed', 'provider': 'petrsu', 'model': 'assistant-fast',
                  'control_answers': len(CONTROLS)},
        'cpu': {'status': 'not_requested'},
    }


def verify_teaching(release, gpu):
    provider = 'petrsu' if gpu else 'llm7'
    run([sys.executable, 'lab3/scripts/deploy.py', '--kubeconfig', os.environ['KUBECONFIG'],
         '--provider', provider, '--app-image', release['app'], '--ollama-image', release['ollama'],
         '--apply'], timeout=1100)
    before = pod_report('pods-before.json', release)
    save('pvc.json', read_resource('pvc', 'knowledge-models')['status'])
    save('quota.json', read_resource('quota', 'student-budget')['status'])
    measure_cpu('before')
    capture('ollama-ps.txt', ['exec', 'deployment/llm-local', '--', 'ollama', 'ps'])
    verify_weights('before')
    probe_inside_cluster()
    if gpu:
        verify_provider()
        verify_inside_cluster('cloud')
        print('PetrSU verified on all eight questions without a local fallback', flush=True)
    verify_inside_cluster('cpu')
    measure_cpu('after-generation')

    print('Checking model persistence across Pod recreation', flush=True)
    old = before['llm-local']
    run(K + ['delete', 'pod', old['name'], '--wait=true', '--request-timeout=90s'], timeout=100)
    run(K + ['rollout', 'status', 'deployment/llm-local', '--timeout=8m',
             '--request-timeout=8m'], timeout=500)
    verify_inside_cluster('restart')
    verify_weights('after')
    measure_cpu('after-restart')
    after = pod_report('pods-after-restart.json', release)
    if old['uid'] == after['llm-local']['uid'] or any(
        before[name]['uid'] != after[name]['uid'] for name in ('kb-mcp', 'knowledge-portal')
    ):
        raise RuntimeError('Unexpected Pod replacement during acceptance')
    return {
        **release, 'status': 'passed', 'environment': 'personal teaching Kubernetes',
        'namespace': 'itmo-student-01', 'cpu_control_answers': len(CONTROLS),
        'mcp': 'passed', 'privacy': 'passed', 'queue_and_cancellation': 'passed',
        'pod_uid_before': old['uid'], 'pod_uid_after': after['llm-local']['uid'],
        'weights_unchanged': True,
        'cloud': {'status': 'passed', 'provider': 'petrsu', 'model': 'assistant-fast',
                  'control_answers': len(CONTROLS)} if gpu else {'status': 'not_requested'},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--restore-only', action='store_true')
    args = parser.parse_args()
    saved = OUT / 'previous-labs.json'
    restored = OUT / 'previous-labs-restored.json'
    if args.restore_only:
        if saved.exists() and not restored.exists():
            restore_labs(json.loads(saved.read_text(encoding='utf-8')))
        return

    if saved.exists():
        raise RuntimeError('Use a clean evidence directory for each teaching run')
    release = json.loads((OUT / 'release.json').read_text(encoding='utf-8'))
    privacy = json.loads(PRIVACY.read_text(encoding='utf-8'))
    if not (
        privacy['status'] == 'passed' and privacy['external_requests'] == 0
        and privacy['closed_quote_excluded']
        and [row['id'] for row in privacy['control_contexts']] == CONTROLS
        and all(row['all_retrieved_and_selected_sources_cloud_ok'] for row in privacy['control_contexts'])
    ):
        raise RuntimeError('Missing complete privacy audit of the original corpus')
    save('privacy.json', privacy)
    gpu = os.environ.get('VERIFY_PETRSU', 'false').lower() == 'true'
    gpu_only = os.environ.get('GPU_ONLY', 'false').lower() == 'true'
    if gpu_only and not gpu:
        raise RuntimeError('GPU-only acceptance requires verify_petrsu')
    original = snapshot(deployments())
    save('previous-labs.json', original)
    try:
        if not gpu_only and any(original['replicas'][name] for name in OLD):
            scale({name: 0 for name in OLD})
        report = verify_gpu_only(release) if gpu_only else verify_teaching(release, gpu)
    except Exception as error:
        save('failure.json', {'type': type(error).__name__})
        raise
    finally:
        restore_labs(original)
    save('acceptance.json', report)
    print('TEACHING_LAB3_ACCEPTANCE_PASSED', flush=True)


if __name__ == '__main__':
    main()
