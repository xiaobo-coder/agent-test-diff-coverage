"""Post hoc re-run (post hoc audit): jobs whose coverage tracer may have been displaced by pytest-cov ('--cov' in
addopts) or pytest-xdist ('-n'). Same image, same kept environment, same job spec plus disable_plugins (-p no:cov
-p no:xdist; on the resulting usage error dc_job retries with -o addopts=). Repo code only inside Docker,
--network none. Usage: python -I rerun.py <env_flags.json> <run_dir> <data_dir> <out_dir> <worker> <n_workers>"""
import sys, os, json, re, subprocess, time
EF, RUN, DATA, OUT, WI, NW = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]), int(sys.argv[6])
INC = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'incontainer')
LIMITS = ['--cpus', '2', '--memory', '3g', '--memory-swap', '3g', '--pids-limit', '1024', '--user', '10001:10001',
          '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '-e', 'HOME=/tmp/home']
safe = lambda s: re.sub(r'[^A-Za-z0-9_.-]', '_', s)[:60]
flags = json.load(open(EF))
ids = sorted(k for k, v in flags.items() if v['tracer_risk'] or v['cov_in_addopts'] or v['n_in_addopts'])
LOG = open(os.path.join(OUT, f'progress_w{WI}.log'), 'a')
for i, jid in enumerate(ids):
    if i % NW != WI:
        continue
    od = os.path.join(OUT, 'jobs', safe(jid))
    if os.path.exists(os.path.join(od, 'attempt.json')):
        continue
    os.makedirs(od, exist_ok=True)
    src = os.path.join(RUN, 'jobs', safe(jid))
    att0 = json.load(open(os.path.join(src, 'attempt.json'))); job = json.load(open(os.path.join(src, 'job.json')))
    er = att0.get('env_retry') or {}
    kept_retry = er.get('kept') == 'retry' or (er and 'kept' not in er and er.get('install_status') in ('ok', 'build_project_failed'))
    env, image = (er['env'], er['image']) if kept_retry else (att0['env'], att0['image'])
    job['disable_plugins'] = True
    json.dump(job, open(os.path.join(od, 'job.json'), 'w'), indent=1)
    slug = att0['repo'].replace('/', '__')
    tdir = os.path.join(DATA, 'trees', slug, safe(jid))
    t = time.time()
    r = subprocess.run(['docker', 'run', '--rm', '--name', f'dc_r_fix_{safe(jid)[:40]}'] + LIMITS + ['--network', 'none',
                       '-v', f'{tdir}:/ro:ro', '-v', f'{od}/job.json:/job/job.json:ro', '-v', f'{env}/venv.tar:/envro/venv.tar:ro',
                       '-v', f'{INC}:/dc:ro', '-v', f'{od}:/out', image, '/opt/tools/bin/python', '/dc/dc_job.py'],
                       capture_output=True, text=True, timeout=1500)
    json.dump(dict(job_id=jid, env=env, image=image, rc=r.returncode, s=round(time.time() - t), source_attempt=src),
              open(os.path.join(od, 'attempt.json'), 'w'), indent=1)
    LOG.write(time.strftime('%H:%M:%S ') + f'{jid} rc={r.returncode} {round(time.time() - t)}s\n'); LOG.flush()
LOG.write('WORKER DONE\n'); LOG.flush()
