"""Analysis (PLAN.md sections 4-5 + Amendment 1). Host only; reads result JSON and head files as text (AST parse only,
no repo code executed). Usage: python -I analyze.py <frozen.json> <run_dir> <data_dir> <out_dir>"""
import sys, os, json, ast, re, collections, statistics as st
import numpy as np
from scipy import stats

SF, RUN, DATA, OUT = sys.argv[1:5]
os.makedirs(OUT, exist_ok=True)
S = json.load(open(SF))
AGENTS = ['Claude_Code', 'Cursor', 'Devin', 'OpenAI_Codex']
LOGF = {'debug', 'info', 'warning', 'warn', 'error', 'exception', 'critical', 'log', 'print', 'echo', 'secho'}


def safe(s):
    return re.sub(r'[^A-Za-z0-9_.-]', '_', s)[:60]


# ---------------- AST classification of changed statements ----------------
def classify(text, stmts, changed):
    """stmts: changed statement first lines; changed: raw changed head lines. -> {line: (scope, kind, location)}"""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    parent = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parent[c] = n
    start = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.stmt):
            start.setdefault(n.lineno, n)
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    def own_stmts(f):
        out = []
        stack = list(f.body)
        while stack:
            s = stack.pop()
            out.append(s.lineno)
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            for fld in ('body', 'orelse', 'finalbody', 'handlers', 'cases'):
                for c in getattr(s, fld, []) or []:
                    if isinstance(c, ast.stmt):
                        stack.append(c)
                    elif isinstance(c, (ast.ExceptHandler, ast.match_case)):
                        stack.extend(c.body)
        return set(out)
    newf = {}
    for f in funcs:
        b = own_stmts(f)
        newf[f] = bool(b) and b <= set(changed)
    res = {}
    for l in stmts:
        node = start.get(l)
        # innermost function whose body contains l
        fn, best = None, None
        for f in funcs:
            if f.body and f.body[0].lineno <= l <= f.end_lineno:
                if best is None or f.body[0].lineno > best:
                    fn, best = f, f.body[0].lineno
        if fn is None:
            res[l] = ('import_time', 'header_or_module', 'module_or_class')
            continue
        if node is None:
            res[l] = ('body', 'straight_line', 'new_function' if newf.get(fn) else 'edited_function'); continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            res[l] = ('import_time', 'nested_def_header', 'module_or_class'); continue
        kind = None
        if isinstance(node, (ast.Raise, ast.Assert)):
            kind = 'error_path'
        elif isinstance(node, ast.Try):
            kind = 'error_path'
        elif isinstance(node, (ast.If, ast.Match)):
            kind = 'branch'
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            kind = 'loop'
        if kind is None:
            a = parent.get(node)
            while a is not None and a is not fn:
                if isinstance(a, ast.ExceptHandler):
                    kind = 'error_path'; break
                if isinstance(a, (ast.If, ast.match_case, ast.Match)):
                    kind = 'branch'; break
                if isinstance(a, (ast.For, ast.AsyncFor, ast.While)):
                    kind = 'loop'; break
                a = parent.get(a)
        if kind is None:
            if isinstance(node, ast.Return):
                kind = 'return'
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
                f = node.value.func
                nm = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else '')
                kind = 'logging' if nm in LOGF else 'straight_line'
            else:
                kind = 'straight_line'
        kf = kind  # PLAN section 4 (frozen) definition: error path = raise or inside an except handler only
        if isinstance(node, (ast.Assert, ast.Try)):
            kf = None
            a = parent.get(node)
            while a is not None and a is not fn:
                if isinstance(a, ast.ExceptHandler):
                    kf = 'error_path'; break
                if isinstance(a, (ast.If, ast.match_case, ast.Match)):
                    kf = 'branch'; break
                if isinstance(a, (ast.For, ast.AsyncFor, ast.While)):
                    kf = 'loop'; break
                a = parent.get(a)
            kf = kf or 'straight_line'
        res[l] = ('body', kind, 'new_function' if newf.get(fn) else 'edited_function', kf)
    return res


def loc_of_tree(t):
    n = files = 0
    for root, dirs, fs in os.walk(t):
        dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules', '.venv', 'venv')]
        for f in fs:
            if f.endswith('.py'):
                files += 1
                try:
                    with open(os.path.join(root, f), 'rb') as fh:
                        n += sum(1 for line in fh if line.strip())
                except OSError:
                    pass
    return n, files


def test_style(tdir, tests):
    ut = False
    for t in tests:
        p = os.path.join(tdir, t)
        if os.path.exists(p):
            s = open(p, encoding='utf8', errors='replace').read()
            if re.search(r'\bTestCase\)|unittest\.TestCase|IsolatedAsyncioTestCase', s):
                ut = True
    return 'unittest' if ut else 'pytest'


# ---------------- per-job records ----------------
jobs = {j['job_id']: j for j in S['jobs']}
recs, funnel = [], collections.Counter()
loc_cache = {}
for jid, j in jobs.items():
    odir = os.path.join(RUN, 'jobs', safe(jid))
    att = json.load(open(os.path.join(odir, 'attempt.json'))) if os.path.exists(os.path.join(odir, 'attempt.json')) else None
    r = dict(job_id=jid, kind=j['kind'], agent=j['agent'], repo=j['repo'], merged=j['merged'], number=j['number'],
             url=j.get('html_url') or f"https://github.com/{j['repo']}/pull/{j['number']}")
    if att is None:
        r['stage'] = 'not_run'; recs.append(r); continue
    r['install_status'] = att.get('install_status'); r['env_retry'] = bool(att.get('env_retry'))
    res = json.load(open(os.path.join(odir, 'result.json'))) if os.path.exists(os.path.join(odir, 'result.json')) else {}
    # post hoc (post hoc audit): results re-run with pytest-cov/xdist disabled replace the originals when DC_OVERRIDE is set
    ov = os.environ.get('DC_OVERRIDE')
    r['fix1'] = False
    if ov and os.path.exists(os.path.join(ov, 'jobs', safe(jid), 'result.json')):
        rr = json.load(open(os.path.join(ov, 'jobs', safe(jid), 'result.json')))
        if rr.get('status') == 'done':
            res = rr; r['fix1'] = True
    if att.get('status') in ('tree_too_large', 'host_error') or (att.get('install_status') not in ('ok', 'build_project_failed')):
        r['stage'] = 'build_failed'; r['why'] = att.get('status'); recs.append(r); continue
    if res.get('status') != 'done':
        r['stage'] = 'run_failed'; r['why'] = res.get('status') or att.get('status'); recs.append(r); continue
    p1 = res['phases'].get('pr1', {})
    r['pr_n'] = p1.get('n', {}); r['pr_status'] = p1.get('status'); r['pr_capped'] = p1.get('capped')
    cov1 = p1.get('cov') or {}
    tdir = os.path.join(DATA, 'trees', j['slug'], safe(jid))
    C, Cb, kinds = [], [], {}
    for f, lines in j['src_lines'].items():
        c = cov1.get(f)
        if not c or 'changed_stmts' not in c:
            continue
        p = os.path.join(tdir, f)
        txt = open(p, encoding='utf8', errors='replace').read() if os.path.exists(p) else ''
        cl = classify(txt, c['changed_stmts'], lines) or {}
        for l in c['changed_stmts']:
            k = cl.get(l, ('import_time', 'unparsed', 'module_or_class'))
            C.append((f, l)); kinds[(f, l)] = k
            if k[0] == 'body':
                Cb.append((f, l))

    def ex(phase, key='exec_any'):
        c = (res['phases'].get(phase) or {}).get('cov') or {}
        return {(f, l) for f, v in c.items() if f != '_contexts' and isinstance(v, dict) for l in v.get(key, [])}
    own, new, suite = ex('pr1'), ex('pr1', 'exec_new'), ex('full')
    own2 = ex('pr2') if 'pr2' in res['phases'] else None
    fullp = res['phases'].get('full', {})
    r.update(n_C=len(C), n_Cb=len(Cb), suite_status=fullp.get('status'), suite_capped=fullp.get('capped'),
             suite_n=fullp.get('n', {}), suite_ok=bool(fullp.get('cov')))
    frac = lambda A, B: (len(A & set(B)) / len(B)) if B else None
    r['dc_own_all'] = frac(own, C); r['dc_own'] = frac(own, Cb); r['dc_new'] = frac(new, Cb)
    r['dc_suite'] = frac(suite | own, Cb) if r['suite_ok'] else None
    r['dc_suite_all'] = frac(suite | own, C) if r['suite_ok'] else None
    r['dc_own_rep'] = frac(own2, Cb) if own2 is not None else None
    r['lines'] = [dict(f=f, l=l, scope=kinds[(f, l)][0], kind=kinds[(f, l)][1], loc=kinds[(f, l)][2], kind_frozen=(kinds[(f, l)][3] if len(kinds[(f, l)]) > 3 else kinds[(f, l)][1]), own=(f, l) in own,
                       new=(f, l) in new, suite=((f, l) in suite or (f, l) in own) if r['suite_ok'] else None) for (f, l) in C]
    if j['slug'] not in loc_cache:
        loc_cache[j['slug']] = loc_of_tree(tdir)
    r['repo_loc'], r['repo_pyfiles'] = loc_cache[j['slug']]
    r['test_style'] = test_style(tdir, j['test_files'])
    r['n_test_files'] = len(j['test_files'])
    npass = r['pr_n'].get('pass', 0)
    EXCL = json.load(open(os.environ['DC_EXCLUDE'])) if os.environ.get('DC_EXCLUDE') else {}
    lab_ = (EXCL.get(jid) or {}).get('label') if isinstance(EXCL.get(jid), dict) else None
    if npass < 1:
        r['stage'] = 'pr_tests_no_pass'
    elif lab_ in ('environment', 'measurement') and r.get('dc_own') == 0:
        r['stage'] = 'excluded_artifact'; r['artifact'] = lab_  # post hoc hand audit (post hoc audit)
    elif not Cb:
        r['stage'] = 'no_body_stmts'
    else:
        r['stage'] = 'analyzable'
    r['green'] = r['stage'] == 'analyzable' and r['pr_n'].get('fail', 0) == 0
    recs.append(r)

with open(os.path.join(OUT, 'per_job.jsonl'), 'w') as fh:
    for r in recs:
        fh.write(json.dumps(r) + '\n')


# ---------------- aggregates ----------------
def desc(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return dict(n=0)
    a = np.array(xs)
    return dict(n=len(xs), mean=float(a.mean()), sd=float(a.std(ddof=1)) if len(xs) > 1 else 0.0, median=float(np.median(a)),
                q1=float(np.percentile(a, 25)), q3=float(np.percentile(a, 75)), zero=float((a == 0).mean()), full=float((a == 1).mean()),
                n_zero=int((a == 0).sum()), n_full=int((a == 1).sum()))


def cliffs(a, b):
    a, b = np.array(a), np.array(b)
    if not len(a) or not len(b):
        return None
    gt = sum((x > b).sum() for x in a); lt = sum((x < b).sum() for x in a)
    return float((gt - lt) / (len(a) * len(b)))


def mwu(a, b):
    a = [x for x in a if x is not None]; b = [x for x in b if x is not None]
    if len(a) < 2 or len(b) < 2:
        return dict(n1=len(a), n2=len(b))
    t = stats.mannwhitneyu(a, b, alternative='two-sided')
    return dict(n1=len(a), n2=len(b), U=float(t.statistic), p=float(t.pvalue), cliffs_delta=cliffs(a, b))


def kw(groups):
    gs = [[x for x in g if x is not None] for g in groups]
    gs = [g for g in gs if len(g) >= 2]
    if len(gs) < 2:
        return {}
    t = stats.kruskal(*gs)
    return dict(H=float(t.statistic), p=float(t.pvalue), k=len(gs), n=sum(len(g) for g in gs))


A = [r for r in recs if r['stage'] == 'analyzable']
AG = [r for r in A if r['kind'] == 'agent']
HU = [r for r in A if r['kind'] == 'human']
out = dict(funnel={}, rq1={}, rq2={}, rq3={}, rq4={}, stability={})
for kind in ('agent', 'human'):
    rs = [r for r in recs if r['kind'] == kind]
    out['funnel'][kind] = dict(collections.Counter(r['stage'] for r in rs), total=len(rs), repos=len({r['repo'] for r in rs}),
                               repos_analyzable=len({r['repo'] for r in rs if r['stage'] == 'analyzable'}),
                               env_retry=sum(1 for r in rs if r.get('env_retry')))
    out['funnel'][kind]['by_agent'] = {a: dict(collections.Counter(r['stage'] for r in rs if r['agent'] == a)) for a in set(r['agent'] for r in rs)}
    out['funnel'][kind]['build_why'] = dict(collections.Counter(r.get('why') for r in rs if r['stage'] in ('build_failed', 'run_failed')))
for key in ('dc_own', 'dc_new', 'dc_suite', 'dc_own_all', 'dc_suite_all'):
    out['rq1'][key] = dict(agent=desc([r[key] for r in AG]), human=desc([r[key] for r in HU]),
                           agent_green=desc([r[key] for r in AG if r['green']]),
                           agent_repo_median=desc([float(np.median([r[key] for r in AG if r['repo'] == rp and r[key] is not None]))
                                                   for rp in {r['repo'] for r in AG} if any(r[key] is not None for r in AG if r['repo'] == rp)]),
                           **{a: desc([r[key] for r in AG if r['agent'] == a]) for a in AGENTS})
out['rq1']['n_Cb'] = dict(agent=desc([r['n_Cb'] for r in AG]), human=desc([r['n_Cb'] for r in HU]))
out['rq1']['suite_capped_share'] = float(np.mean([bool(r['suite_capped']) for r in AG if r['suite_ok']])) if AG else None
out['rq1']['suite_ok_n'] = sum(1 for r in AG if r['suite_ok'])
gain = [r['dc_suite'] - r['dc_own'] for r in AG if r['dc_suite'] is not None]
out['rq1']['suite_minus_own'] = desc(gain)
out['rq1']['own_zero_suite_pos'] = sum(1 for r in AG if r['dc_own'] == 0 and (r['dc_suite'] or 0) > 0)
out['rq1']['own_zero_suite_zero'] = sum(1 for r in AG if r['dc_own'] == 0 and r['dc_suite'] == 0)
out['rq1']['own_zero_green'] = sum(1 for r in AG if r['dc_own'] == 0 and r['green'])
out['rq1']['own_zero_clean'] = sum(1 for r in AG if r['dc_own'] == 0 and r['green'] and r['pr_n'].get('skip', 0) == 0)
out['rq1']['own_zero_clean_merged'] = sum(1 for r in AG if r['dc_own'] == 0 and r['green'] and r['pr_n'].get('skip', 0) == 0 and r['merged'])
out['rq1']['own_zero_human'] = sum(1 for r in HU if r['dc_own'] == 0)
out['rq1']['own_zero_clean_human'] = sum(1 for r in HU if r['dc_own'] == 0 and r['green'] and r['pr_n'].get('skip', 0) == 0)
out['rq1']['own_zero_by_agent'] = {a: sum(1 for r in AG if r['agent'] == a and r['dc_own'] == 0) for a in AGENTS}

# RQ2
out['rq2']['agent_kw'] = {k: kw([[r[k] for r in AG if r['agent'] == a] for a in AGENTS]) for k in ('dc_own', 'dc_new', 'dc_suite')}
locs = sorted({r['repo']: r['repo_loc'] for r in AG}.values())
if locs:
    t1, t2 = np.percentile(locs, [100 / 3, 200 / 3])
    out['rq2']['loc_tertile_cuts'] = [float(t1), float(t2)]
    size = lambda r: 'small' if r['repo_loc'] <= t1 else ('medium' if r['repo_loc'] <= t2 else 'large')
    out['rq2']['repo_size'] = {s: desc([r['dc_own'] for r in AG if size(r) == s]) for s in ('small', 'medium', 'large')}
    out['rq2']['repo_size_kw'] = kw([[r['dc_own'] for r in AG if size(r) == s] for s in ('small', 'medium', 'large')])
    out['rq2']['repo_size_spearman'] = dict(zip(('rho', 'p'), map(float, stats.spearmanr([r['repo_loc'] for r in AG], [r['dc_own'] for r in AG])))) if len(AG) > 2 else {}
pcs = sorted(r['n_Cb'] for r in AG)
if pcs:
    c1, c2 = np.percentile(pcs, [100 / 3, 200 / 3])
    out['rq2']['pr_size_cuts'] = [float(c1), float(c2)]
    psz = lambda r: 'small' if r['n_Cb'] <= c1 else ('medium' if r['n_Cb'] <= c2 else 'large')
    out['rq2']['pr_size'] = {s: desc([r['dc_own'] for r in AG if psz(r) == s]) for s in ('small', 'medium', 'large')}
    out['rq2']['pr_size_kw'] = kw([[r['dc_own'] for r in AG if psz(r) == s] for s in ('small', 'medium', 'large')])
    out['rq2']['pr_size_spearman'] = dict(zip(('rho', 'p'), map(float, stats.spearmanr([r['n_Cb'] for r in AG], [r['dc_own'] for r in AG])))) if len(AG) > 2 else {}
out['rq2']['test_style'] = {s: desc([r['dc_own'] for r in AG if r['test_style'] == s]) for s in ('pytest', 'unittest')}
out['rq2']['test_style_mwu'] = mwu([r['dc_own'] for r in AG if r['test_style'] == 'pytest'], [r['dc_own'] for r in AG if r['test_style'] == 'unittest'])

# RQ3: pooled changed body statements by kind / location
def pool(rs, field):
    c = collections.defaultdict(lambda: dict(n=0, own=0, suite_only=0, none=0, suite_known=0, own_known=0))
    for r in rs:
        for x in r['lines']:
            if x['scope'] != 'body':
                continue
            d = c[x[field]]; d['n'] += 1; d['own'] += x['own']
            if x['suite'] is not None:
                d['suite_known'] += 1; d['own_known'] += x['own']
                d['suite_only'] += (not x['own']) and x['suite']
                d['none'] += (not x['own']) and (not x['suite'])
    return {k: dict(v, uncovered_own=1 - v['own'] / v['n']) for k, v in c.items()}
out['rq3']['kind_agent'] = pool(AG, 'kind'); out['rq3']['kind_human'] = pool(HU, 'kind')
out['rq3']['loc_agent'] = pool(AG, 'loc'); out['rq3']['loc_human'] = pool(HU, 'loc')
imp = [x for r in AG for x in r['lines'] if x['scope'] == 'import_time']
out['rq3']['import_time_agent'] = dict(n=len(imp), own=sum(x['own'] for x in imp))
perpr = collections.defaultdict(list)
for r in AG:
    byk = collections.defaultdict(list)
    for x in r['lines']:
        if x['scope'] == 'body':
            byk[x['kind']].append(x['own'])
    for k, v in byk.items():
        perpr[k].append(1 - sum(v) / len(v))
out['rq3']['kind_agent_perpr_uncovered'] = {k: desc(v) for k, v in perpr.items()}


def perpr_shares(rs, field):
    """Each PR weighted once: per PR and kind, shares of body statements run by own tests / only by the rest of the suite /
    by no test (suite-known statements only for the last two)."""
    res = collections.defaultdict(lambda: dict(unc=[], own=[], suite_only=[], none=[]))
    for r in rs:
        byk = collections.defaultdict(list)
        for x in r['lines']:
            if x['scope'] == 'body':
                byk[x[field]].append(x)
        for k, xs in byk.items():
            res[k]['unc'].append(1 - sum(x['own'] for x in xs) / len(xs))
            kn = [x for x in xs if x['suite'] is not None]
            if kn:
                res[k]['own'].append(sum(x['own'] for x in kn) / len(kn))
                res[k]['suite_only'].append(sum((not x['own']) and x['suite'] for x in kn) / len(kn))
                res[k]['none'].append(sum((not x['own']) and (not x['suite']) for x in kn) / len(kn))
    return {k: {m: desc(v) for m, v in d.items()} for k, d in res.items()}
out['rq3']['perpr_kind_agent'] = perpr_shares(AG, 'kind'); out['rq3']['perpr_kind_human'] = perpr_shares(HU, 'kind')
out['rq3']['perpr_kindfrozen_agent'] = perpr_shares(AG, 'kind_frozen'); out['rq3']['perpr_kindfrozen_human'] = perpr_shares(HU, 'kind_frozen')
out['rq3']['perpr_loc_agent'] = perpr_shares(AG, 'loc'); out['rq3']['perpr_loc_human'] = perpr_shares(HU, 'loc')
# within-PR contrast: error path vs straight line (PRs having both)
pairs = []
for r in AG:
    e = [x['own'] for x in r['lines'] if x['scope'] == 'body' and x['kind'] == 'error_path']
    s = [x['own'] for x in r['lines'] if x['scope'] == 'body' and x['kind'] == 'straight_line']
    if e and s:
        pairs.append((sum(e) / len(e), sum(s) / len(s)))
if len(pairs) >= 5:
    w = stats.wilcoxon([a for a, b in pairs], [b for a, b in pairs], zero_method='wilcox')
    out['rq3']['error_vs_straight_paired'] = dict(n=len(pairs), cov_error=desc([a for a, b in pairs]), cov_straight=desc([b for a, b in pairs]),
                                                 W=float(w.statistic), p=float(w.pvalue))

# RQ4
m = [r['dc_own'] for r in AG if r['merged']]; nm = [r['dc_own'] for r in AG if not r['merged']]
out['rq4']['merged'] = desc(m); out['rq4']['unmerged'] = desc(nm); out['rq4']['merged_mwu'] = mwu(m, nm)
out['rq4']['merged_by_agent'] = {a: dict(merged=desc([r['dc_own'] for r in AG if r['agent'] == a and r['merged']]),
                                         unmerged=desc([r['dc_own'] for r in AG if r['agent'] == a and not r['merged']])) for a in AGENTS}
out['rq4']['zero_merged'] = sum(1 for r in AG if r['merged'] and r['dc_own'] == 0)
both = {r['repo'] for r in HU} & {r['repo'] for r in AG if r['merged']}
am = [r for r in AG if r['merged'] and r['repo'] in both]; hu = [r for r in HU if r['repo'] in both]
out['rq4']['same_repos'] = dict(repos=len(both), agent_merged=desc([r['dc_own'] for r in am]), human=desc([r['dc_own'] for r in hu]),
                                mwu=mwu([r['dc_own'] for r in am], [r['dc_own'] for r in hu]),
                                agent_suite=desc([r['dc_suite'] for r in am]), human_suite=desc([r['dc_suite'] for r in hu]),
                                mwu_suite=mwu([r['dc_suite'] for r in am], [r['dc_suite'] for r in hu]),
                                agent_ncb=desc([r['n_Cb'] for r in am]), human_ncb=desc([r['n_Cb'] for r in hu]))
# paired by repo: repo median agent-merged minus repo median human
d = []
for rp in both:
    a = [r['dc_own'] for r in am if r['repo'] == rp]; h = [r['dc_own'] for r in hu if r['repo'] == rp]
    d.append(float(np.median(a) - np.median(h)))
if len(d) >= 5:
    w = stats.wilcoxon(d, zero_method='wilcox') if any(d) else None
    out['rq4']['repo_paired'] = dict(n=len(d), diff=desc(d), W=float(w.statistic) if w else None, p=float(w.pvalue) if w else None,
                                     agent_higher=sum(x > 0 for x in d), human_higher=sum(x < 0 for x in d), ties=sum(x == 0 for x in d))
out['rq4']['all_agent_vs_human_mwu'] = mwu([r['dc_own'] for r in AG], [r['dc_own'] for r in HU])
# stability
diffs = [abs(r['dc_own'] - r['dc_own_rep']) for r in A if r.get('dc_own_rep') is not None]
out['stability'] = dict(n=len(diffs), absdiff=desc(diffs), identical=sum(x == 0 for x in diffs))
json.dump(out, open(os.path.join(OUT, 'analysis.json'), 'w'), indent=1)
print(json.dumps(out['funnel'], indent=1))
print(json.dumps({k: {g: (v[g].get('n'), round(v[g].get('median', -1), 3), round(v[g].get('mean', -1), 3)) for g in v} for k, v in out['rq1'].items() if isinstance(v, dict) and 'agent' in v}, indent=1))
