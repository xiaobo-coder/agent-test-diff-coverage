"""Post hoc analyses for post hoc audit (all labeled post hoc in the paper). Host only.
Usage: python -I revision.py <frozen.json> <analysis_dir> <env_flags.json> <audit_labels.json> <data_dir> <run_dir> <out.json>"""
import sys, os, json, re, ast, math, datetime, collections
import numpy as np
from scipy import stats

SF, AN, EF, AL, DATA, RUN, OUT = sys.argv[1:8]
safe = lambda s: re.sub(r'[^A-Za-z0-9_.-]', '_', s)[:60]
FZ = json.load(open(SF)); JOBS = {j['job_id']: j for j in FZ['jobs']}
recs = [json.loads(l) for l in open(os.path.join(AN, 'per_job.jsonl'))]
EFL = json.load(open(EF)); LAB = json.load(open(AL)) if os.path.exists(AL) else {}
A = [r for r in recs if r['stage'] == 'analyzable']
AG = [r for r in A if r['kind'] == 'agent']; HU = [r for r in A if r['kind'] == 'human']
AGENTS = ['Claude_Code', 'Cursor', 'Devin', 'OpenAI_Codex']
out = {}


def desc(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return dict(n=0)
    a = np.array(xs, float)
    return dict(n=len(a), mean=float(a.mean()), sd=float(a.std(ddof=1)) if len(a) > 1 else 0.0, median=float(np.median(a)),
                zero=float((a == 0).mean()), n_zero=int((a == 0).sum()), full=float((a == 1).mean()))


# 1. prior-study metric definitions on this data
def pooled(rs, scope_all, suite):
    num = den = 0
    for r in rs:
        for x in r['lines']:
            if not scope_all and x['scope'] != 'body':
                continue
            if suite and x['suite'] is None:
                continue
            den += 1; num += (x['suite'] if suite else x['own'])
    return num / den if den else None


merged_ag = [r for r in AG if r['merged']]
defs = []
for key, label, lines, tests in (('dc_own', 'This study', 'body', 'PR test files'),
                                 ('dc_new', 'This study, strict', 'body', 'new/edited test functions'),
                                 ('dc_own_all', 'Alves-like', 'all executable', 'PR test files'),
                                 ('dc_suite_all', 'Dipongkor-like', 'all executable', 'full suite at head'),
                                 ('dc_suite', 'Body, full suite', 'body', 'full suite at head')):
    row = dict(key=key, label=label, lines=lines, tests=tests)
    nopass = [r for r in recs if r['kind'] == 'agent' and r['stage'] in ('pr_tests_no_pass', 'excluded_artifact') and r.get(key) is not None]
    for g, rs in (('agent', AG), ('agent_merged', merged_ag), ('human', HU), ('agent_incl_failing', AG + nopass)):
        row[g] = desc([r[key] for r in rs])
    row['agent_pooled'] = pooled(AG, lines != 'body', 'suite' in key)
    defs.append(row)
# same-subset own vs suite (PRs with a usable suite run)
sub = [r for r in AG if r['dc_suite'] is not None]
out['same_subset'] = dict(n=len(sub), own=desc([r['dc_own'] for r in sub]), suite=desc([r['dc_suite'] for r in sub]))
out['defs'] = defs

# 2. zero-coverage audit (labels by agent = Claude; see zero_audit_labels.json)
Z = [r for r in recs if (r['stage'] == 'analyzable' and r['dc_own'] == 0) or r['stage'] == 'excluded_artifact']
z_ag = [r for r in Z if r['kind'] == 'agent']; z_hu = [r for r in Z if r['kind'] == 'human']
lab = lambda r: (LAB.get(r['job_id']) or {}).get('label', 'unlabeled')
out['audit'] = dict(agent=dict(collections.Counter(lab(r) for r in z_ag)), human=dict(collections.Counter(lab(r) for r in z_hu)),
                    agent_n=len(z_ag), human_n=len(z_hu))
genuine = lambda r: lab(r) == 'genuine'
out['audit']['agent_genuine_green'] = sum(1 for r in z_ag if genuine(r) and r['green'])
out['audit']['agent_genuine_clean'] = sum(1 for r in z_ag if genuine(r) and r['green'] and r['pr_n'].get('skip', 0) == 0)
out['audit']['agent_genuine_merged'] = sum(1 for r in z_ag if genuine(r) and r['merged'])
out['audit']['human_genuine'] = sum(1 for r in z_hu if genuine(r))
excl = {r['job_id'] for r in Z if lab(r) in ('measurement', 'environment')}
AGc = [r for r in AG if r['job_id'] not in excl]; HUc = [r for r in HU if r['job_id'] not in excl]
out['corrected'] = dict(excluded=len(excl), agent=desc([r['dc_own'] for r in AGc]), human=desc([r['dc_own'] for r in HUc]),
                        agent_new=desc([r['dc_new'] for r in AGc]), agent_suite=desc([r['dc_suite'] for r in AGc]),
                        agent_merged=desc([r['dc_own'] for r in AGc if r['merged']]),
                        agent_unmerged=desc([r['dc_own'] for r in AGc if not r['merged']]),
                        human_suite=desc([r['dc_suite'] for r in HUc]),
                        by_agent={a: desc([r['dc_own'] for r in AGc if r['agent'] == a]) for a in AGENTS})
gz = [r['dc_suite'] - r['dc_own'] for r in AGc if r['dc_suite'] is not None]
out['corrected']['gain'] = desc(gz)
out['corrected']['zero_suite_zero'] = sum(1 for r in AGc if r['dc_own'] == 0 and r['dc_suite'] == 0)
t = stats.mannwhitneyu([r['dc_own'] for r in AGc if r['merged']], [r['dc_own'] for r in AGc if not r['merged']])
out['corrected']['merged_p'] = float(t.pvalue)
t = stats.kruskal(*[[r['dc_own'] for r in AGc if r['agent'] == a] for a in AGENTS])
out['corrected']['agent_kw'] = dict(H=float(t.statistic), p=float(t.pvalue))

# 3. sensitivity: without retried environments; without the 16 repos on the pre-fix-2 installer
def kept_retry(jid):
    att = json.load(open(os.path.join(RUN, 'jobs', safe(jid), 'attempt.json')))
    er = att.get('env_retry') or {}
    return er.get('kept') == 'retry'
FIX2 = datetime.datetime(2026, 12, 4, 2, 51).timestamp()
early = set()
for r in A:
    env = EFL.get(r['job_id'], {}).get('env')
    if env and os.path.exists(os.path.join(env, 'install.json')) and os.path.getmtime(os.path.join(env, 'install.json')) < FIX2:
        early.add(r['repo'])
out['retry'] = dict(agent=sum(kept_retry(r['job_id']) for r in AGc), human=sum(kept_retry(r['job_id']) for r in HUc),
                    agent_n=len(AGc), human_n=len(HUc))
nr_ag = [r for r in AGc if not kept_retry(r['job_id'])]; nr_hu = [r for r in HUc if not kept_retry(r['job_id'])]
out['sens_noretry'] = dict(agent=desc([r['dc_own'] for r in nr_ag]), human=desc([r['dc_own'] for r in nr_hu]))
ne_ag = [r for r in AGc if r['repo'] not in early]; ne_hu = [r for r in HUc if r['repo'] not in early]
out['sens_noearly'] = dict(repos_early=len(early), agent=desc([r['dc_own'] for r in ne_ag]), human=desc([r['dc_own'] for r in ne_hu]))


# 4. size-adjusted fractional logit (quasi-binomial GLM), repo-clustered sandwich SEs
def fraclogit(rows, names):
    X = np.array([[1.0] + [x[n] for n in names] for x in rows]); y = np.array([x['y'] for x in rows]); g = [x['g'] for x in rows]
    b = np.zeros(X.shape[1])
    for _ in range(100):
        mu = 1 / (1 + np.exp(-X @ b)); W = mu * (1 - mu)
        H = X.T @ (X * W[:, None]); step = np.linalg.solve(H, X.T @ (y - mu)); b += step
        if np.max(np.abs(step)) < 1e-10:
            break
    mu = 1 / (1 + np.exp(-X @ b)); W = mu * (1 - mu); Hinv = np.linalg.inv(X.T @ (X * W[:, None]))
    meat = np.zeros_like(Hinv)
    for gg in set(g):
        idx = [i for i, v in enumerate(g) if v == gg]
        u = X[idx].T @ (y[idx] - mu[idx]); meat += np.outer(u, u)
    G = len(set(g)); n = len(y); k = X.shape[1]
    V = Hinv @ meat @ Hinv * (G / (G - 1)) * ((n - 1) / (n - k))
    se = np.sqrt(np.diag(V)); z = b / se; p = 2 * (1 - stats.norm.cdf(np.abs(z)))
    return dict(n=n, clusters=G, coef={nm: dict(b=float(b[i]), se=float(se[i]), p=float(p[i]), odds_ratio=float(math.exp(b[i])))
                                       for i, nm in enumerate(['intercept'] + names)})


rows = []
for r in AGc + HUc:
    d = dict(y=r['dc_own'], g=r['repo'], log_size=math.log(r['n_Cb']), human=1.0 if r['kind'] == 'human' else 0.0,
             merged=1.0 if r['merged'] else 0.0)
    for a in ('Claude_Code', 'Cursor', 'Devin'):
        d[a] = 1.0 if r['agent'] == a else 0.0
    rows.append(d)
lm = np.mean([x['log_size'] for x in rows])
for x in rows:
    x['log_size'] -= lm
out['model_all'] = fraclogit(rows, ['log_size', 'human'])
out['model_agents'] = fraclogit([x for x in rows if x['human'] == 0], ['log_size', 'Claude_Code', 'Cursor', 'Devin', 'merged'])
both = {r['repo'] for r in HUc} & {r['repo'] for r in AGc}
out['model_samerepo'] = fraclogit([x for x in rows if x['g'] in both], ['log_size', 'human'])
out['model_samerepo']['repos'] = len(both)
# minimum detectable difference (two-sided 0.05, power 0.8) for the within-repo merged comparison, normal approx.
am = [r['dc_own'] for r in AGc if r['merged'] and r['repo'] in both]; hu = [r['dc_own'] for r in HUc if r['repo'] in both]
sd = float(np.std(am + hu, ddof=1))
out['mdd_samerepo'] = dict(n1=len(am), n2=len(hu), sd=sd, mdd=float((1.96 + 0.84) * sd * math.sqrt(1 / len(am) + 1 / len(hu))),
                           median_agent=float(np.median(am)), median_human=float(np.median(hu)),
                           p=float(stats.mannwhitneyu(am, hu).pvalue))
# size bins
bins = [(1, 10), (11, 50), (51, 10 ** 9)]
out['size_bins'] = [dict(lo=lo, hi=hi, agent=desc([r['dc_own'] for r in AGc if lo <= r['n_Cb'] <= hi]),
                         human=desc([r['dc_own'] for r in HUc if lo <= r['n_Cb'] <= hi])) for lo, hi in bins]

# 5. Holm over the RQ2/RQ4 tests
an = json.load(open(os.path.join(AN, 'analysis.json')))
tests_ = {'agent_kw': an['rq2']['agent_kw']['dc_own'].get('p'), 'repo_size_kw': an['rq2']['repo_size_kw'].get('p'),
          'pr_size_spearman': an['rq2']['pr_size_spearman'].get('p'), 'test_style_mwu': an['rq2']['test_style_mwu'].get('p'),
          'merged_mwu': an['rq4']['merged_mwu'].get('p'), 'samerepo_mwu': an['rq4']['same_repos']['mwu'].get('p')}
items = sorted((v, k) for k, v in tests_.items() if v is not None); m = len(items); holm = {}; run = 0
for i, (p, k) in enumerate(items):
    run = max(run, min(1.0, (m - i) * p)); holm[k] = run
out['holm'] = holm

# 6. analyzable vs not (agent jobs): size, merged, date
def nsrc(j):
    return sum(len(v) for v in j['src_lines'].values())
def stage(jid):
    return next((r['stage'] for r in recs if r['job_id'] == jid), None)
cmp = {}
for kind in ('agent', 'human'):
    js = [j for j in FZ['jobs'] if j['kind'] == kind]
    a = [j for j in js if stage(j['job_id']) == 'analyzable']; na = [j for j in js if stage(j['job_id']) != 'analyzable']
    cmp[kind] = dict(n_ana=len(a), n_not=len(na), size_ana=float(np.median([nsrc(j) for j in a])), size_not=float(np.median([nsrc(j) for j in na])),
                     merged_ana=float(np.mean([j['merged'] for j in a])), merged_not=float(np.mean([j['merged'] for j in na])),
                     size_p=float(stats.mannwhitneyu([nsrc(j) for j in a], [nsrc(j) for j in na]).pvalue),
                     by_agent={g: dict(ana=sum(1 for j in a if j['agent'] == g), total=sum(1 for j in js if j['agent'] == g)) for g in set(j['agent'] for j in js)})
out['analyzable_vs_not'] = cmp

# 7. gate operating point: flag PRs with DC_own = 0
out['gate'] = dict(agent=float(np.mean([r['dc_own'] == 0 for r in AGc])), agent_merged=float(np.mean([r['dc_own'] == 0 for r in AGc if r['merged']])),
                   human=float(np.mean([r['dc_own'] == 0 for r in HUc])))

# 8. RQ3 under the frozen definition (raise + except body) vs revised (adds assert, try header)
def pair(rs, field):
    ps = []
    for r in rs:
        e = [x['own'] for x in r['lines'] if x['scope'] == 'body' and x[field] == 'error_path']
        s_ = [x['own'] for x in r['lines'] if x['scope'] == 'body' and x[field] == 'straight_line']
        if e and s_:
            ps.append((sum(e) / len(e), sum(s_) / len(s_)))
    w = stats.wilcoxon([a for a, b in ps], [b for a, b in ps]) if len(ps) >= 5 else None
    unc = {}
    for k in ('error_path', 'straight_line', 'branch', 'loop', 'return', 'logging'):
        v = []
        for r in rs:
            xs = [x['own'] for x in r['lines'] if x['scope'] == 'body' and x[field] == k]
            if xs:
                v.append(1 - sum(xs) / len(xs))
        unc[k] = desc(v)
    return dict(n=len(ps), err=desc([a for a, b in ps]), straight=desc([b for a, b in ps]), p=float(w.pvalue) if w else None, unc=unc)
out['rq3_frozen'] = pair(AGc, 'kind_frozen'); out['rq3_revised'] = pair(AGc, 'kind')
out['rq3_frozen_human'] = pair(HUc, 'kind_frozen')

# 9. DC_new attribution: credited test functions that are wholly new vs edited old ones
newf = editf = 0
for r in AGc:
    j = JOBS[r['job_id']]; tdir = os.path.join(DATA, 'trees', j['slug'], safe(r['job_id']))
    for f, lines in j['test_lines'].items():
        p = os.path.join(tdir, f)
        if not os.path.exists(p):
            continue
        try:
            tree = ast.parse(open(p, encoding='utf8', errors='replace').read())
        except SyntaxError:
            continue
        ch = set(lines)
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith('test'):
                rng = set(range(min([n.lineno] + [d.lineno for d in n.decorator_list]), n.end_lineno + 1))
                if ch & rng:
                    if rng <= ch:
                        newf += 1
                    else:
                        editf += 1
out['new_test_functions'] = dict(wholly_new=newf, edited=editf)
out['fix1_jobs'] = sum(1 for r in A if r.get('fix1'))
json.dump(out, open(OUT, 'w'), indent=1)
print(json.dumps({k: out[k] for k in ('audit', 'retry', 'gate', 'new_test_functions', 'mdd_samerepo', 'holm', 'fix1_jobs')}, indent=1))
