"""Per-job diff-coverage measurement. Runs INSIDE the container only (--network none, uid 10001). Never run on the host.
Mounts: /ro head tree (ro), /envro/venv.tar (ro), /job/job.json (ro), /dc this dir (ro), /out (rw).
Phases: PR tests with coverage (dynamic_context=test_function), an optional repeat, full suite with coverage.
Coverage numbers are computed by dc_cov.py with the venv's coverage.py."""
import ast, json, os, shutil, subprocess, time
import xml.etree.ElementTree as ET

T0 = time.time()
JOB = json.load(open('/job/job.json'))
PY = '/opt/venv/bin/python'
RES = dict(job_id=JOB['job_id'], phases={})
os.makedirs('/tmp/home', exist_ok=True); os.makedirs('/tmp/map', exist_ok=True)
shutil.copy('/dc/ma_plug.py', '/tmp/map/ma_plug.py')
if not os.path.exists(PY):
    subprocess.run(['tar', '-xf', '/envro/venv.tar', '-C', '/opt'], check=True)
shutil.copytree('/ro', '/src', dirs_exist_ok=True, symlinks=True)
TEST_ENV = json.load(open('/opt/venv/n4_test_env.json')) if os.path.exists('/opt/venv/n4_test_env.json') else {}
CI_ARGS = (json.load(open('/opt/venv/n4_ci.json')).get('pytest_args') or []) if os.path.exists('/opt/venv/n4_ci.json') else []
FAKE_KEYS = ['ANTHROPIC_API_KEY', 'GOOGLE_API_KEY', 'GEMINI_API_KEY', 'GROQ_API_KEY', 'MISTRAL_API_KEY', 'COHERE_API_KEY',
             'TOGETHER_API_KEY', 'DEEPSEEK_API_KEY', 'OPENROUTER_API_KEY', 'XAI_API_KEY', 'PERPLEXITY_API_KEY', 'EXA_API_KEY',
             'TAVILY_API_KEY', 'FIREWORKS_API_KEY', 'AZURE_OPENAI_API_KEY']
SRC = sorted(f for f in JOB['src_lines'] if os.path.exists('/src/' + f))


def save():
    RES['seconds'] = round(time.time() - T0, 1)
    json.dump(RES, open('/out/result.json', 'w'), indent=1)


def env(extra=None):
    pp = ['/src'] + (['/src/src'] if os.path.isdir('/src/src') else []) + ['/tmp/map']
    e = dict(TEST_ENV)
    e.update(PATH='/opt/venv/bin:/usr/local/bin:/usr/bin:/bin', HOME='/tmp/home', PYTHONPATH=':'.join(pp), PYTHONDONTWRITEBYTECODE='1',
             PYTHONHASHSEED='0', LC_ALL='C.UTF-8', MPLBACKEND='Agg', NO_COLOR='1', QT_QPA_PLATFORM='offscreen',
             MA_TEST_CAP=str(JOB.get('test_cap_s', 60)), OPENAI_API_KEY=TEST_ENV.get('OPENAI_API_KEY', 'sk-fake-test-key'))
    for k in FAKE_KEYS:  # infra fix 01:50: fake provider keys so client constructors work offline (network is off)
        e.setdefault(k, 'fake-test-key')
    e.update(extra or {})
    return e


def run(tests, tag, contexts, cap, addopts_off=False):
    jx, data = f'/tmp/{tag}.xml', f'/tmp/{tag}.cov'
    rc = f'/tmp/{tag}.rc'
    open(rc, 'w').write('[run]\nbranch = False\nparallel = False\n' + ('dynamic_context = test_function\n' if contexts else '') +
                        f'data_file = {data}\ninclude =\n' + ''.join(f'    /src/{f}\n' for f in SRC))
    for p in (jx, data, '/tmp/cap.flag'):
        if os.path.exists(p):
            os.remove(p)
    args = ['-m', 'pytest', '-p', 'ma_plug', '-p', 'no:cacheprovider', '-p', 'no:randomly', '-q', '--no-header', '-rN',
            '--junitxml', jx, '-o', 'junit_family=xunit1', '--continue-on-collection-errors'] + (['-p', 'no:cov', '-p', 'no:xdist'] if JOB.get('disable_plugins') else []) + (['-o', 'addopts='] if addopts_off else []) + CI_ARGS + list(tests)
    cmd = [PY, '-m', 'coverage', 'run', f'--rcfile={rc}'] + args
    t = time.time()
    try:
        r = subprocess.run(cmd, cwd='/src', env=env(dict(MA_SESSION_CAP=str(cap), MA_CAPFLAG='/tmp/cap.flag')), capture_output=True,
                           text=True, errors='replace', timeout=cap + 150)
        status, tail = f'rc{r.returncode}', r.stdout[-1500:] + r.stderr[-800:]
    except subprocess.TimeoutExpired:
        status, tail = 'timeout', ''
    if status == 'rc4' and 'unrecognized arguments' in tail and not addopts_off:  # infra fix 01:50: addopts needs absent plugins
        out = run(tests, tag, contexts, cap, addopts_off=True); out['addopts_off'] = True; return out
    out = dict(status=status, s=round(time.time() - t, 1), capped=os.path.exists('/tmp/cap.flag'), outcomes={})
    if os.path.exists(jx):
        try:
            for tc in ET.parse(jx).getroot().iter('testcase'):
                nid = (tc.get('file') or tc.get('classname', '')) + '::' + tc.get('name', '')
                tags = {c.tag for c in tc}
                out['outcomes'][nid] = 'fail' if tags & {'failure', 'error'} else ('skip' if 'skipped' in tags else 'pass')
                if tags & {'failure', 'error'} and len(out.setdefault('errors', {})) < 8:
                    el = [c for c in tc if c.tag in ('failure', 'error')][0]
                    out['errors'][nid] = ((el.get('message') or '') + ' | ' + (el.text or '')[-300:])[:500]
        except ET.ParseError:
            out['junit'] = 'parse_error'
    out['n'] = {x: list(out['outcomes'].values()).count(x) for x in ('pass', 'fail', 'skip')}
    if status != 'rc0':
        out['tail'] = tail[-1200:]
    if os.path.exists(data):
        r = subprocess.run([PY, '/dc/dc_cov.py', data, rc, '/tmp/spec.json', f'/tmp/{tag}.res.json'], cwd='/src', env=env(),
                           capture_output=True, text=True, timeout=600)
        if os.path.exists(f'/tmp/{tag}.res.json'):
            out['cov'] = json.load(open(f'/tmp/{tag}.res.json'))
        else:
            out['cov_error'] = (r.stdout[-400:] + r.stderr[-800:])
    else:
        out['cov_error'] = 'no data file'
    return out


def new_test_functions():
    """Qualnames of test functions (incl. methods) whose lines (decorators included) touch changed test lines."""
    res = {}
    for f, lines in JOB['test_lines'].items():
        p = '/src/' + f
        if not os.path.exists(p):
            continue
        try:
            tree = ast.parse(open(p, encoding='utf8', errors='replace').read())
        except SyntaxError:
            res[f] = dict(error='syntax'); continue
        ch, names = set(lines), []

        def walk(node, prefix):
            for n in ast.iter_child_nodes(node):
                if isinstance(n, ast.ClassDef):
                    walk(n, prefix + [n.name])
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and (n.name.startswith('test') or n.name == 'runTest'):
                    lo = min([n.lineno] + [d.lineno for d in n.decorator_list])
                    if ch & set(range(lo, n.end_lineno + 1)):
                        names.append('.'.join(prefix + [n.name]))
        walk(tree, [])
        mod = f[:-3].replace('/', '.')
        res[f] = dict(module=mod, names=names)
    return res


def main():
    tests = [t for t in JOB['test_files'] if os.path.exists('/src/' + t)]
    RES['tests'] = tests; RES['src_present'] = SRC
    if not tests:
        RES['status'] = 'no_test_files'; return
    if not SRC:
        RES['status'] = 'no_src_files'; return
    RES['new_tests'] = new_test_functions()
    json.dump(dict(src_lines={f: JOB['src_lines'][f] for f in SRC}, new_tests=RES['new_tests']), open('/tmp/spec.json', 'w'))
    p1 = run(tests, 'pr1', True, JOB.get('pr_cap_s', 300)); RES['phases']['pr1'] = p1; save()
    if p1['s'] <= JOB.get('repeat_if_below_s', 120):
        p2 = run(tests, 'pr2', True, JOB.get('pr_cap_s', 300))
        RES['phases']['pr2'] = {k: v for k, v in p2.items() if k != 'outcomes'}; save()
    if time.time() - T0 < JOB.get('wall_s', 1350) - JOB.get('full_cap_s', 420) - 120:
        fs = run([], 'full', False, JOB.get('full_cap_s', 420))
        RES['phases']['full'] = {k: v for k, v in fs.items() if k != 'outcomes'}
        RES['phases']['full']['n_outcomes'] = len(fs['outcomes'])
    else:
        RES['phases']['full'] = dict(status='skipped_wall')
    RES['status'] = 'done'


try:
    main()
except Exception as e:  # noqa: BLE001
    RES['status'] = 'job_error'; RES['error'] = repr(e)[:500]
save()
