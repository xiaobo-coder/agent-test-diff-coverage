"""Post hoc (post hoc audit): per analyzable job, environment flags that can blind the outer coverage tracer.
pytest-cov installed + '--cov' in the repo's pytest addopts (pyproject/pytest.ini/setup.cfg/tox.ini) or CI args;
pytest-xdist + '-n' in addopts. Host only (text reads). Usage: python -I env_flags.py <run_dir> <data_dir> <per_job.jsonl> <out.json>"""
import sys, os, json, re, configparser
RUN, DATA, PJ, OUT = sys.argv[1:5]
safe = lambda s: re.sub(r'[^A-Za-z0-9_.-]', '_', s)[:60]
try:
    import tomllib
except ImportError:
    tomllib = None


def addopts(tdir):
    out = []
    p = os.path.join(tdir, 'pyproject.toml')
    if os.path.exists(p) and tomllib:
        try:
            a = tomllib.load(open(p, 'rb')).get('tool', {}).get('pytest', {}).get('ini_options', {}).get('addopts')
            out.append(' '.join(a) if isinstance(a, list) else (a or ''))
        except Exception:  # noqa: BLE001
            pass
    for name, sec in (('pytest.ini', 'pytest'), ('setup.cfg', 'tool:pytest'), ('tox.ini', 'pytest')):
        p = os.path.join(tdir, name)
        if os.path.exists(p):
            cp = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                cp.read(p); out.append(cp.get(sec, 'addopts', fallback=''))
            except Exception:  # noqa: BLE001
                pass
    return ' '.join(out)


res = {}
for l in open(PJ):
    r = json.loads(l)
    if r.get('stage') != 'analyzable':
        continue
    jd = os.path.join(RUN, 'jobs', safe(r['job_id']))
    att = json.load(open(os.path.join(jd, 'attempt.json')))
    er = att.get('env_retry') or {}
    env = er.get('env') if er.get('kept') == 'retry' or (er and 'kept' not in er and er.get('install_status') in ('ok', 'build_project_failed')) else att.get('env')
    fr = open(os.path.join(env, 'freeze.txt')).read().lower() if env and os.path.exists(os.path.join(env, 'freeze.txt')) else ''
    ci = (json.load(open(os.path.join(env, 'install.json'))).get('ci') or {}).get('pytest_args') if env and os.path.exists(os.path.join(env, 'install.json')) else []
    slug = r['repo'].replace('/', '__')
    tdir = os.path.join(DATA, 'trees', slug, safe(r['job_id']))
    ao = addopts(tdir) + ' ' + ' '.join(ci or [])
    res[r['job_id']] = dict(pytest_cov=bool(re.search(r'(?m)^pytest[-_]cov==', fr)), xdist=bool(re.search(r'(?m)^pytest[-_]xdist==', fr)),
                            addopts=ao.strip()[:300], cov_in_addopts=bool(re.search(r'--cov\b|--cov=', ao)),
                            n_in_addopts=bool(re.search(r'(^|\s)(-n|--numprocesses)(\s|=)', ao)), env=env)
    res[r['job_id']]['tracer_risk'] = (res[r['job_id']]['pytest_cov'] and res[r['job_id']]['cov_in_addopts']) or \
        (res[r['job_id']]['xdist'] and res[r['job_id']]['n_in_addopts'])
json.dump(res, open(OUT, 'w'), indent=1)
print(sum(v['tracer_risk'] for v in res.values()), 'of', len(res))
