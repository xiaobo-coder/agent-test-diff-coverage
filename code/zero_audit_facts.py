"""Post hoc (post hoc audit): facts for the hand audit of zero-coverage PRs. Host only; reads results and head
trees as text. Usage: python -I zero_audit_facts.py <frozen.json> <run_dir> <data_dir> <per_job.jsonl> <out.json>"""
import sys, os, json, re
SF, RUN, DATA, PJ, OUT = sys.argv[1:6]
jobs = {j['job_id']: j for j in json.load(open(SF))['jobs']}
safe = lambda s: re.sub(r'[^A-Za-z0-9_.-]', '_', s)[:60]
out = []
for l in open(PJ):
    r = json.loads(l)
    if r.get('stage') != 'analyzable' or r['dc_own'] != 0:
        continue
    j = jobs[r['job_id']]; jd = os.path.join(RUN, 'jobs', safe(r['job_id']))
    ov = os.environ.get('DC_OVERRIDE')
    if ov and os.path.exists(os.path.join(ov, 'jobs', safe(r['job_id']), 'result.json')):
        jd = os.path.join(ov, 'jobs', safe(r['job_id']))
    res = json.load(open(os.path.join(jd, 'result.json'))); p1 = res['phases']['pr1']
    tdir = os.path.join(DATA, 'trees', j['slug'], safe(r['job_id']))
    body_files = sorted({x['f'] for x in r['lines'] if x['scope'] == 'body'})
    files = []
    for f in body_files:
        c = (p1.get('cov') or {}).get(f, {})
        mod = f[:-3].replace('/', '.'); parts = mod.split('.')
        if parts[-1] == '__init__': parts = parts[:-1]
        cands = {'.'.join(parts[i:]) for i in range(len(parts)) if len(parts) - i >= 1}
        refs = []
        for t in j['test_files']:
            tp = os.path.join(tdir, t)
            if not os.path.exists(tp): continue
            txt = open(tp, encoding='utf8', errors='replace').read()
            hit = [m for m in sorted(cands, key=len, reverse=True) if len(m) > 3 and re.search(r'\b' + re.escape(m) + r'\b', txt)]
            if hit: refs.append((t, hit[0]))
        files.append(dict(file=f, n_body=sum(1 for x in r['lines'] if x['scope'] == 'body' and x['f'] == f),
                          measured=c.get('measured'), n_exec_file=c.get('n_exec_file'), n_stmts_file=c.get('n_stmts_file'),
                          referenced_by_pr_tests=refs[:3]))
    errs = [re.sub(r'#x1B\[[0-9;]*m', '', v)[:200] for v in list((p1.get('errors') or {}).values())[:3]]
    out.append(dict(job_id=r['job_id'], agent=r['agent'], repo=r['repo'], number=r['number'], merged=r['merged'], url=r['url'],
                    pr_n=r['pr_n'], fix1=r.get('fix1'), skipped_sample=[k for k, v in (res.get('a0_outcomes') or {}).items()][:0], n_Cb=r['n_Cb'], dc_suite=r['dc_suite'], test_files=j['test_files'],
                    new_tests=res.get('new_tests'), files=files, errors=errs, env_retry=r.get('env_retry')))
json.dump(out, open(OUT, 'w'), indent=1)
print(len(out))
