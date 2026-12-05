"""Recompute the headline numbers of the paper from the released per-PR results and compare them with the
released analysis outputs. Standard library only.

Usage (from the package root):  python3 -I code/reproduce.py [results_dir]
Exit code 0 if every check passes."""
import collections
import gzip
import hashlib
import json
import math
import os
import statistics
import sys

RES = sys.argv[1] if len(sys.argv) > 1 else 'results'
AGENTS = ['Claude_Code', 'Cursor', 'Devin', 'OpenAI_Codex']
# The public sample_frozen.json is a minimal copy of the frozen original: per job it keeps ids, repo, PR number,
# commits, state and date; changed-line lists and commit-author names are omitted (regenerate with make_frozen.py).
# Original frozen file SHA-256 (kept private): 9b5357d294674acff9c12a9037749440e1659216c2485cd06681444606fcb090
FROZEN_SHA256 = '359507a649c8199806422fc0533800fb054b3aa562c9c2de99e2b08bd69c3faa'
fails = []


def check(name, got, want, tol=1e-9):
    if isinstance(want, float) or isinstance(got, float):
        ok = got is not None and want is not None and math.isclose(got, want, rel_tol=0, abs_tol=tol)
    else:
        ok = got == want
    if not ok:
        fails.append(f'{name}: got {got!r}, expected {want!r}')
    return ok


def pctl(a, q):  # numpy.percentile, linear interpolation
    a = sorted(a)
    k = (len(a) - 1) * q / 100
    f = math.floor(k); c = min(f + 1, len(a) - 1)
    return a[f] + (a[c] - a[f]) * (k - f)


def desc(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return dict(n=0)
    return dict(n=len(xs), mean=statistics.fmean(xs), sd=statistics.stdev(xs) if len(xs) > 1 else 0.0,
                median=statistics.median(xs), q1=pctl(xs, 25), q3=pctl(xs, 75),
                n_zero=sum(1 for x in xs if x == 0), n_full=sum(1 for x in xs if x == 1))


def same(name, got, want):
    for k in ('n', 'n_zero', 'n_full'):
        if k in want:
            check(f'{name}.{k}', got.get(k), want[k])
    for k in ('mean', 'sd', 'median', 'q1', 'q3'):
        if k in want:
            check(f'{name}.{k}', got.get(k), want[k])


def load(p):
    with open(p, encoding='utf8') as fh:
        return [json.loads(l) for l in fh]


# 1. frozen sample
h = hashlib.sha256(open(os.path.join(RES, 'sample_frozen.json'), 'rb').read()).hexdigest()
check('sample_frozen.json sha256', h, FROZEN_SHA256)
fz = json.load(open(os.path.join(RES, 'sample_frozen.json')))
check('frozen jobs', len(fz['jobs']), 495)

# 2. RQ1 per-PR diff coverage
AN = json.load(open(os.path.join(RES, 'analysis_final', 'analysis.json')))
RV = json.load(open(os.path.join(RES, 'analysis_final', 'revision.json')))
recs = load(os.path.join(RES, 'analysis_final', 'per_job.jsonl'))
A = [r for r in recs if r['stage'] == 'analyzable']
AG = [r for r in A if r['kind'] == 'agent']; HU = [r for r in A if r['kind'] == 'human']
for key in ('dc_own', 'dc_new', 'dc_suite', 'dc_own_all', 'dc_suite_all'):
    W = AN['rq1'][key]
    same(f'rq1.{key}.agent', desc([r[key] for r in AG]), W['agent'])
    same(f'rq1.{key}.human', desc([r[key] for r in HU]), W['human'])
    for a in AGENTS:
        same(f'rq1.{key}.{a}', desc([r[key] for r in AG if r['agent'] == a]), W[a])

# 3. zero-coverage audit
LAB = json.load(open(os.path.join(RES, 'zero_audit_labels.json')))
Z = [r for r in recs if (r['stage'] == 'analyzable' and r['dc_own'] == 0) or r['stage'] == 'excluded_artifact']
lab = lambda r: (LAB.get(r['job_id']) or {}).get('label', 'unlabeled')
for kind in ('agent', 'human'):
    got = dict(collections.Counter(lab(r) for r in Z if r['kind'] == kind))
    check(f'audit.{kind}', got, RV['audit'][kind])
genuine_ag = [r for r in Z if r['kind'] == 'agent' and lab(r) == 'genuine']
check('audit.agent_genuine_clean', sum(1 for r in genuine_ag if r['green'] and r['pr_n'].get('skip', 0) == 0),
      RV['audit']['agent_genuine_clean'])

# 4. definitions of prior studies (incl. PRs whose tests ran but did not pass)
for row in RV['defs']:
    key = row['key']
    nopass = [r for r in recs if r['kind'] == 'agent' and r['stage'] in ('pr_tests_no_pass', 'excluded_artifact')
              and r.get(key) is not None]
    same(f'defs.{key}.agent_incl_failing', desc([r[key] for r in AG + nopass]), row['agent_incl_failing'])

# 5. tracer re-run: zero results that became non-zero
orig = {r['job_id']: r for r in load(os.path.join(RES, 'analysis_original', 'per_job.jsonl'))}
fix = {r['job_id']: r for r in load(os.path.join(RES, 'analysis_fix1', 'per_job.jsonl'))}
rerun = [k for k, v in fix.items() if v.get('fix1')]
recovered = sum(1 for k in rerun if orig[k].get('stage') == 'analyzable' and orig[k]['dc_own'] == 0 and (fix[k].get('dc_own') or 0) > 0)
check('rerun.jobs', len(rerun), 23)
check('rerun.recovered', recovered, 14)

# 6. RQ3 per-PR shares by statement kind (planned error-path definition)
lines = {}
with gzip.open(os.path.join(RES, 'analysis_final', 'per_statement.jsonl.gz'), 'rt', encoding='utf8') as fh:
    for l in fh:
        x = json.loads(l); lines[x['job_id']] = x['lines']


def perpr(rs, field):
    res = collections.defaultdict(lambda: dict(unc=[], own=[], suite_only=[], none=[]))
    for r in rs:
        byk = collections.defaultdict(list)
        for x in lines[r['job_id']]:
            if x['scope'] == 'body':
                byk[x[field]].append(x)
        for k, xs in byk.items():
            res[k]['unc'].append(1 - sum(x['own'] for x in xs) / len(xs))
            kn = [x for x in xs if x['suite'] is not None]
            if kn:
                res[k]['own'].append(sum(x['own'] for x in kn) / len(kn))
                res[k]['suite_only'].append(sum((not x['own']) and x['suite'] for x in kn) / len(kn))
                res[k]['none'].append(sum((not x['own']) and (not x['suite']) for x in kn) / len(kn))
    return res


for grp, rs in (('agent', AG), ('human', HU)):
    got = perpr(rs, 'kind_frozen'); want = AN['rq3'][f'perpr_kindfrozen_{grp}']
    for k, d in want.items():
        for m, w in d.items():
            same(f'rq3.{grp}.{k}.{m}', desc(got[k][m]), w)

# summary
o, hz = AN['rq1']['dc_own']['agent'], RV['audit']
print(f"agent PRs analyzable: {o['n']}  own diff coverage median {100 * o['median']:.1f}%  mean {100 * o['mean']:.1f} +/- {100 * o['sd']:.1f}%")
print(f"human PRs analyzable: {AN['rq1']['dc_own']['human']['n']}  median {100 * AN['rq1']['dc_own']['human']['median']:.1f}%")
print(f"genuine zero-coverage agent PRs: {hz['agent'].get('genuine')}  (fully green: {hz['agent_genuine_clean']})")
print(f"Alves-like median {100 * AN['rq1']['dc_own_all']['agent']['median']:.1f}%; incl. failing-test PRs mean "
      f"{100 * RV['defs'][0]['agent_incl_failing']['mean']:.1f}%; tracer re-run recovered {recovered} of {len(rerun)} jobs")
if fails:
    print(f'FAILED {len(fails)} checks:'); [print('  ' + f) for f in fails[:30]]
    sys.exit(1)
print('all checks passed')
