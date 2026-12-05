"""Host orchestrator. Runs repo code ONLY inside Docker.
Usage: python -I run.py <sample_frozen.json> <data_dir> <out_dir> <worker_name>
Workers share the frozen repo order; a repo is claimed atomically (mkdir), so two workers never run the same repo."""
import sys, os, json, re, subprocess, time, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitwork import Git

SF, DATA, OUT, WN = sys.argv[1], os.path.abspath(sys.argv[2]), os.path.abspath(sys.argv[3]), sys.argv[4]
INC = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'incontainer')
G = Git(os.path.join(DATA, 'githome'))
LIMITS = ['--cpus', '2', '--memory', '3g', '--memory-swap', '3g', '--pids-limit', '1024', '--user', '10001:10001',
          '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '-e', 'HOME=/tmp/home']
INSTALL_CAP, JOB_WALL = 900, 1500
ENVROOT = os.environ.get('DC_ENVROOT', 'envs_v2')
STOP = datetime.datetime(2026, 12, 4, 15, 0).timestamp()  # time box (PLAN.md section 3), local time
os.makedirs(os.path.join(OUT, 'claims'), exist_ok=True)
LOG = open(os.path.join(OUT, f'progress_{WN}.log'), 'a')


def log(*a):
    LOG.write(time.strftime('%H:%M:%S ') + ' '.join(str(x) for x in a) + '\n'); LOG.flush()


def n_mine():
    r = subprocess.run(['docker', 'ps', '--filter', 'name=dc_', '--format', '{{.Names}}'], capture_output=True, text=True)
    return len([x for x in r.stdout.split() if x.startswith(('dc_i_', 'dc_r_'))])


def docker(args, timeout, name):
    t = time.time()
    try:
        r = subprocess.run(['docker', 'run', '--rm', '--name', name] + args, capture_output=True, text=True, timeout=timeout)
        return dict(rc=r.returncode, s=round(time.time() - t), err=r.stderr[-500:])
    except subprocess.TimeoutExpired:
        subprocess.run(['docker', 'kill', name], capture_output=True)
        return dict(rc='wall_timeout', s=round(time.time() - t))


def du(p):
    r = subprocess.run(['du', '-sk', p], capture_output=True, text=True)
    return int(r.stdout.split()[0]) * 1024 if r.returncode == 0 and r.stdout else 0


def safe(s):
    return re.sub(r'[^A-Za-z0-9_.-]', '_', s)[:60]


def tree(job):
    tdir = os.path.join(DATA, 'trees', job['slug'], safe(job['job_id']))
    if not os.path.exists(os.path.join(tdir, '.dc_done')):
        G.archive(os.path.join(DATA, 'repos', job['slug']), job['head'], tdir)
        open(os.path.join(tdir, '.dc_done'), 'w').close()
    return tdir


def pin_date(job):
    """Head commit time + 1 day (UTC), for PIP_UPLOADED_PRIOR_TO / UV_EXCLUDE_NEWER (infra fix 01:50)."""
    try:
        ci = G.run(os.path.join(DATA, 'repos', job['slug']), 'show', '-s', '--format=%cI', job['head'], timeout=120).strip()
        t = datetime.datetime.fromisoformat(ci)
    except Exception:  # noqa: BLE001
        t = datetime.datetime.fromisoformat(job['when'].replace('Z', '+00:00'))
    return (t.astimezone(datetime.timezone.utc) + datetime.timedelta(days=1)).strftime('%Y-%m-%dT%H:%M:%SZ')


def ensure_env(env_base, tdir, tag, pin):
    st, e, image = 'build_no_result', env_base, 'n4-base:a2-py312'
    for image in ('n4-base:a2-py312', 'n4-base:a2-py313'):
        e = env_base + ('' if image.endswith('312') else '_py313')
        if not os.path.exists(os.path.join(e, 'install.json')):
            os.makedirs(e, exist_ok=True)
            r = docker(LIMITS + ['-e', f'N4_INSTALL_CAP={INSTALL_CAP}', '-e', f'PIP_UPLOADED_PRIOR_TO={pin}', '-e', f'UV_EXCLUDE_NEWER={pin}', '-v', f'{tdir}:/ro:ro', '-v', f'{e}:/out', '-v', f'{INC}:/n4:ro',
                                 image, '/opt/tools/bin/python', '/n4/install_dc.py'], INSTALL_CAP + 300, f'dc_i_{safe(tag)[:45]}')
            log('install', tag, image, pin, r)
        st = json.load(open(os.path.join(e, 'install.json'))).get('status') if os.path.exists(os.path.join(e, 'install.json')) else 'build_no_result'
        if st != 'build_python_incompatible':
            break
    return e, st, image


def run_job(job, env, image, tdir, odir):
    os.makedirs(odir, exist_ok=True)
    spec = dict(job_id=job['job_id'], test_files=job['test_files'], test_lines=job['test_lines'], src_lines=job['src_lines'],
                pr_cap_s=300, test_cap_s=60, full_cap_s=420, repeat_if_below_s=120, wall_s=JOB_WALL - 150)
    json.dump(spec, open(os.path.join(odir, 'job.json'), 'w'), indent=1)
    d = docker(LIMITS + ['--network', 'none', '-v', f'{tdir}:/ro:ro', '-v', f'{odir}/job.json:/job/job.json:ro',
                         '-v', f'{env}/venv.tar:/envro/venv.tar:ro', '-v', f'{INC}:/dc:ro', '-v', f'{odir}:/out', image,
                         '/opt/tools/bin/python', '/dc/dc_job.py'], JOB_WALL, f'dc_r_{safe(job["job_id"])[:45]}')
    res = json.load(open(os.path.join(odir, 'result.json'))) if os.path.exists(os.path.join(odir, 'result.json')) else {}
    return d, res


IMPORT_ERR = re.compile(r'ModuleNotFoundError|ImportError|cannot import name')


def needs_env_retry(res):
    p = (res.get('phases') or {}).get('pr1') or {}
    if not p:
        return False
    if p.get('n', {}).get('pass', 0) > 0:  # infra fix 01:58: also retry when some PR test file fails to collect on an import
        return any('collection failure' in v and IMPORT_ERR.search(v) for v in (p.get('errors') or {}).values())
    txt = json.dumps(p.get('errors', {})) + (p.get('tail') or '')
    return bool(IMPORT_ERR.search(txt))


def main():
    S = json.load(open(SF))
    for repo in S['repo_order']:
        jobs = [j for j in S['jobs'] if j['repo'] == repo]
        if not jobs:
            continue
        try:
            os.mkdir(os.path.join(OUT, 'claims', safe(repo)))
        except FileExistsError:
            continue
        jobs.sort(key=lambda j: j['when'])
        slug = jobs[0]['slug']
        env = st = image = None
        for job in jobs:
            if time.time() > STOP:
                log('TIME BOX reached; not starting', job['job_id']); log('WORKER DONE'); return
            while n_mine() >= 2:
                time.sleep(15)
            odir = os.path.join(OUT, 'jobs', safe(job['job_id']))
            if os.path.exists(os.path.join(odir, 'attempt.json')):
                continue
            os.makedirs(odir, exist_ok=True)
            att = dict(job_id=job['job_id'], repo=repo, kind=job['kind'], start=time.strftime('%Y-%m-%dT%H:%M:%S'))
            try:
                tdir = tree(job)
                att['tree_bytes'] = du(tdir)
                if att['tree_bytes'] > 1_500_000_000:
                    att['status'] = 'tree_too_large'; raise StopIteration
                if env is None:
                    pin = pin_date(job); att['pin_date'] = pin
                    env, st, image = ensure_env(os.path.join(DATA, ENVROOT, slug), tdir, slug, pin)
                    att['env_built_here'] = True
                att.update(env=env, install_status=st, image=image)
                if st not in ('ok', 'build_project_failed'):
                    att['status'] = st; raise StopIteration
                d, res = run_job(job, env, image, tdir, odir)
                att['job_docker'] = d; att['status'] = res.get('status', 'no_result')
                if needs_env_retry(res) and not att.get('env_built_here') and time.time() < STOP:
                    os.rename(os.path.join(odir, 'result.json'), os.path.join(odir, 'result_sharedenv.json'))
                    pin2 = pin_date(job)
                    e2, st2, im2 = ensure_env(os.path.join(DATA, ENVROOT, slug + '__' + safe(job['job_id'])), tdir, job['job_id'], pin2)
                    att['env_retry'] = dict(pin_date=pin2, env=e2, install_status=st2, image=im2, first_status=att['status'])
                    if st2 in ('ok', 'build_project_failed'):
                        d, res = run_job(job, e2, im2, tdir, odir)
                        att['job_docker_retry'] = d; att['status'] = res.get('status', 'no_result')
                        # keep the run with more passing PR tests as result.json (infra fix 01:58)
                        old = json.load(open(os.path.join(odir, 'result_sharedenv.json')))
                        npass = lambda x: ((x.get('phases') or {}).get('pr1') or {}).get('n', {}).get('pass', 0)
                        if npass(old) > npass(res):
                            os.rename(os.path.join(odir, 'result.json'), os.path.join(odir, 'result_retryenv.json'))
                            os.rename(os.path.join(odir, 'result_sharedenv.json'), os.path.join(odir, 'result.json'))
                            att['status'] = old.get('status', 'no_result'); att['env_retry']['kept'] = 'shared'
                        else:
                            att['env_retry']['kept'] = 'retry'
                    else:
                        os.rename(os.path.join(odir, 'result_sharedenv.json'), os.path.join(odir, 'result.json'))
            except StopIteration:
                pass
            except Exception as e:  # noqa: BLE001
                att['status'] = 'host_error'; att['error'] = str(e)[:300]
            att['end'] = time.strftime('%Y-%m-%dT%H:%M:%S')
            json.dump(att, open(os.path.join(odir, 'attempt.json'), 'w'), indent=1)
            log(repo, job['job_id'], att.get('status'), att.get('install_status'), 'retry' if att.get('env_retry') else '')
    log('WORKER DONE')


main()
