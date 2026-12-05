"""Write paper/numbers.tex (macros) and paper/tab_*.tex from results JSON. Every number in the paper comes from here.
Usage: python -I make_tex.py <results_dir> <analysis_dir> <paper_dir>"""
import sys, os, json, collections
import numpy as np

RES, AN, PAP = sys.argv[1:4]
fs = json.load(open(os.path.join(RES, 'frame_summary.json')))
fz = json.load(open(os.path.join(RES, 'sample_frozen.json')))
an = json.load(open(os.path.join(AN, 'analysis.json')))
recs = [json.loads(l) for l in open(os.path.join(AN, 'per_job.jsonl'))]
M = {}


def pct(x, d=1):
    return '--' if x is None else f'{100 * x:.{d}f}'


def num(x):
    return f'{x:,}'.replace(',', '{,}')


def p_fmt(p):
    if p is None:
        return '--'
    return '< 0.001' if p < 0.001 else f'= {p:.3f}'


def put(k, v):
    M[k] = v


AGN = {'Claude_Code': 'Claude Code', 'Cursor': 'Cursor', 'Devin': 'Devin', 'OpenAI_Codex': 'Codex', 'Human': 'Human'}
# frame and sample
put('frameprs', num(fs['total']['prs'])); put('framerepos', num(fs['total']['repos']))
put('sampleprs', num(fs['sample']['prs'])); put('samplerepos', num(fs['sample']['repos']))
for a, k in (('Claude_Code', 'Claude'), ('Cursor', 'Cursor'), ('Devin', 'Devin'), ('OpenAI_Codex', 'Codex')):
    put(f'frame{k}', num(fs[a]['prs'])); put(f'frameRepos{k}', num(fs[a]['repos']))
jobs = fz['jobs']
put('jobsagent', num(sum(j['kind'] == 'agent' for j in jobs))); put('jobshuman', num(sum(j['kind'] == 'human' for j in jobs)))
put('jobrepos', num(len(fz['repo_order']))); put('jobsall', num(len(jobs)))
fu = fz['funnel']
put('baseUnresolved', num(fu.get('agent_pr_base_unresolved', 0) + fu.get('agent_pr_head_ref_missing', 0) + fu.get('agent_pr_repo_failed', 0)))
put('noSrcFinal', num(fu.get('agent_pr_no_src_or_test_in_final_diff', 0)))
put('reposHumanCand', num(fu.get('repos_with_human_candidates', 0)))
# run funnel
for kind, K in (('agent', 'Agent'), ('human', 'Human')):
    f = an['funnel'][kind]
    run = f['total'] - f.get('not_run', 0)
    put(f'run{K}', num(run)); put(f'notRun{K}', num(f.get('not_run', 0)))
    put(f'buildFail{K}', num(f.get('build_failed', 0))); put(f'runFail{K}', num(f.get('run_failed', 0)))
    put(f'noPass{K}', num(f.get('pr_tests_no_pass', 0))); put(f'noBody{K}', num(f.get('no_body_stmts', 0)))
    put(f'ana{K}', num(f.get('analyzable', 0))); put(f'anaRepos{K}', num(f['repos_analyzable']))
    put(f'envRetry{K}', num(f['env_retry']))
    put(f'anaPct{K}', pct(f.get('analyzable', 0) / run if run else None, 0))
reps = {r['repo'] for r in recs if r['stage'] != 'not_run'}
put('reposRun', num(len(reps))); put('reposAna', num(len({r['repo'] for r in recs if r['stage'] == 'analyzable'})))
# RQ1
for key, K in (('dc_own', 'own'), ('dc_new', 'new'), ('dc_suite', 'suite'), ('dc_own_all', 'ownAll'), ('dc_suite_all', 'suiteAll')):
    for g, G in (('agent', ''), ('human', 'H'), ('agent_green', 'Green'), ('agent_repo_median', 'Repo')):
        d = an['rq1'][key][g]
        if not d.get('n'):
            continue
        put(f'{K}{G}N', num(d['n'])); put(f'{K}{G}Median', pct(d['median'])); put(f'{K}{G}Mean', pct(d['mean']))
        put(f'{K}{G}SD', pct(d['sd'])); put(f'{K}{G}Qone', pct(d['q1'])); put(f'{K}{G}Qthree', pct(d['q3']))
        put(f'{K}{G}ZeroN', num(d['n_zero'])); put(f'{K}{G}ZeroPct', pct(d['zero'])); put(f'{K}{G}FullN', num(d['n_full']))
        put(f'{K}{G}FullPct', pct(d['full']))
d = an['rq1']['suite_minus_own']
if d.get('n'):
    put('gainMedian', pct(d['median'])); put('gainMean', pct(d['mean'])); put('gainSD', pct(d['sd']))
    put('gainZeroPct', pct(d['zero']))
put('ownZeroSuitePos', num(an['rq1']['own_zero_suite_pos'])); put('ownZeroSuiteZero', num(an['rq1']['own_zero_suite_zero']))
put('ownZeroGreen', num(an['rq1']['own_zero_green']))
put('ownZeroClean', num(an['rq1']['own_zero_clean'])); put('ownZeroCleanMerged', num(an['rq1']['own_zero_clean_merged']))
put('ownZeroHumanN', num(an['rq1']['own_zero_human'])); put('ownZeroCleanHuman', num(an['rq1']['own_zero_clean_human']))
put('importExecPct', pct(an['rq3']['import_time_agent']['own'] / an['rq3']['import_time_agent']['n']))
put('importExecN', num(an['rq3']['import_time_agent']['own']))
put('kwOwnN', num(an['rq2']['agent_kw']['dc_own'].get('n', 0)))
put('zeroMergedPct', pct(an['rq4']['zero_merged'] / an['rq4']['merged']['n']))
put('suiteCappedPct', pct(an['rq1']['suite_capped_share'], 0)); put('suiteOkN', num(an['rq1']['suite_ok_n']))
put('ncbMedian', f"{an['rq1']['n_Cb']['agent'].get('median', 0):.0f}"); put('ncbHMedian', f"{an['rq1']['n_Cb']['human'].get('median', 0):.0f}")
# import-time lines
it = an['rq3']['import_time_agent']
put('importN', num(it['n'])); put('importOwnPct', pct(it['own'] / it['n'] if it['n'] else None))
# RQ2 agents
for key, K in (('dc_own', 'own'), ('dc_new', 'new'), ('dc_suite', 'suite')):
    t = an['rq2']['agent_kw'].get(key) or {}
    put(f'kw{K}H', f"{t.get('H', 0):.2f}"); put(f'kw{K}P', p_fmt(t.get('p')))
t = an['rq2'].get('repo_size_spearman') or {}
put('locRho', f"{t.get('rho', 0):.2f}"); put('locP', p_fmt(t.get('p')))
t = an['rq2'].get('pr_size_spearman') or {}
put('prsRho', f"{t.get('rho', 0):.2f}"); put('prsP', p_fmt(t.get('p')))
t = an['rq2'].get('repo_size_kw') or {}
put('locKwH', f"{t.get('H', 0):.2f}"); put('locKwP', p_fmt(t.get('p')))
t = an['rq2'].get('pr_size_kw') or {}
put('prsKwH', f"{t.get('H', 0):.2f}"); put('prsKwP', p_fmt(t.get('p')))
t = an['rq2']['test_style_mwu']
put('styleP', p_fmt(t.get('p'))); put('styleDelta', f"{t.get('cliffs_delta') or 0:.2f}")
for g, G in (('small', 'Small'), ('medium', 'Medium'), ('large', 'Large')):
    put(f'prs{G}Median', pct((an['rq2'].get('pr_size', {}).get(g) or {}).get('median')))
    put(f'loc{G}Median', pct((an['rq2'].get('repo_size', {}).get(g) or {}).get('median')))
for a, k in (('Claude_Code', 'Claude'), ('Cursor', 'Cursor'), ('Devin', 'Devin'), ('OpenAI_Codex', 'Codex')):
    put(f'ana{k}', num(an['rq1']['dc_own'][a].get('n', 0)))
cuts = an['rq2'].get('loc_tertile_cuts', [0, 0]); put('locCutOne', num(int(cuts[0]))); put('locCutTwo', num(int(cuts[1])))
cuts = an['rq2'].get('pr_size_cuts', [0, 0]); put('prsCutOne', f'{cuts[0]:.0f}'); put('prsCutTwo', f'{cuts[1]:.0f}')
# RQ3
K = an['rq3']['kind_agent']
for k, n in (('error_path', 'Err'), ('branch', 'Branch'), ('loop', 'Loop'), ('straight_line', 'Straight'), ('return', 'Ret'), ('logging', 'Log')):
    if k in K:
        put(f'unc{n}', pct(K[k]['uncovered_own'])); put(f'n{n}', num(K[k]['n']))
        put(f'none{n}', pct(K[k]['none'] / K[k]['suite_known'] if K[k]['suite_known'] else None))
L = an['rq3']['loc_agent']
for k, n in (('new_function', 'NewFn'), ('edited_function', 'EditFn')):
    if k in L:
        put(f'unc{n}', pct(L[k]['uncovered_own'])); put(f'n{n}', num(L[k]['n']))
t = an['rq3'].get('error_vs_straight_paired') or {}
if t:
    put('pairN', num(t['n'])); put('pairErrMedian', pct(t['cov_error']['median'])); put('pairStrMedian', pct(t['cov_straight']['median']))
    put('pairErrMean', pct(t['cov_error']['mean'])); put('pairStrMean', pct(t['cov_straight']['mean'])); put('pairP', p_fmt(t['p']))
# RQ4
r4 = an['rq4']
for g, G in (('merged', 'Merged'), ('unmerged', 'Unmerged')):
    put(f'n{G}', num(r4[g].get('n', 0))); put(f'own{G}Median', pct(r4[g].get('median'))); put(f'own{G}Mean', pct(r4[g].get('mean')))
    put(f'own{G}SD', pct(r4[g].get('sd'))); put(f'own{G}ZeroPct', pct(r4[g].get('zero')))
put('mergedP', p_fmt(r4['merged_mwu'].get('p'))); put('mergedDelta', f"{r4['merged_mwu'].get('cliffs_delta') or 0:.2f}")
put('zeroMerged', num(r4['zero_merged']))
sr = r4['same_repos']
put('srRepos', num(sr['repos'])); put('srAgentN', num(sr['agent_merged'].get('n', 0))); put('srHumanN', num(sr['human'].get('n', 0)))
for k, K2 in (('agent_merged', 'Agent'), ('human', 'Human'), ('agent_suite', 'AgentSuite'), ('human_suite', 'HumanSuite')):
    put(f'sr{K2}Median', pct(sr[k].get('median'))); put(f'sr{K2}Mean', pct(sr[k].get('mean'))); put(f'sr{K2}SD', pct(sr[k].get('sd')))
    put(f'sr{K2}ZeroPct', pct(sr[k].get('zero')))
put('srP', p_fmt(sr['mwu'].get('p'))); put('srDelta', f"{sr['mwu'].get('cliffs_delta') or 0:.2f}")
put('srSuiteP', p_fmt(sr['mwu_suite'].get('p'))); put('srSuiteDelta', f"{sr['mwu_suite'].get('cliffs_delta') or 0:.2f}")
put('srAgentNcb', f"{sr['agent_ncb'].get('median', 0):.0f}"); put('srHumanNcb', f"{sr['human_ncb'].get('median', 0):.0f}")
rp = r4.get('repo_paired') or {}
if rp:
    put('rpN', num(rp['n'])); put('rpAgentHigher', num(rp['agent_higher'])); put('rpHumanHigher', num(rp['human_higher']))
    put('rpTies', num(rp['ties'])); put('rpP', p_fmt(rp['p'])); put('rpDiffMedian', pct(rp['diff']['median']))
# stability
s = an['stability']
put('stabN', num(s['n'])); put('stabIdentical', num(s['identical']))
put('stabMean', pct(s['absdiff'].get('mean'), 2)); put('stabSD', pct(s['absdiff'].get('sd'), 2))

# -------- tables --------
def mark(vals, higher=True):
    """bold+underline best, gray underline second (STYLE.md)."""
    xs = [v for v in vals if v is not None]
    if len(set(xs)) < 2:
        return [None] * len(vals)
    srt = sorted(set(xs), reverse=higher)
    return ['best' if v == srt[0] else ('second' if len(srt) > 1 and v == srt[1] else None) for v in vals]


def fmt_m(s, m):
    return f'\\textbf{{\\underline{{{s}}}}}' if m == 'best' else (f'\\textcolor{{hsGray}}{{\\underline{{{s}}}}}' if m == 'second' else s)


A = [r for r in recs if r['stage'] == 'analyzable']
groups = [(AGN[a], [r for r in A if r['agent'] == a]) for a in ('Claude_Code', 'Cursor', 'Devin', 'OpenAI_Codex')]
groups.append(('All agents', [r for r in A if r['kind'] == 'agent'])); groups.append(('Human', [r for r in A if r['kind'] == 'human']))
cols = [('dc_own', 'median'), ('dc_own', 'mean'), ('dc_own', 'zero'), ('dc_new', 'median'), ('dc_suite', 'median'), ('dc_suite', 'zero')]


def stat(rs, key, what):
    xs = [r[key] for r in rs if r[key] is not None]
    if not xs:
        return None, '--'
    a = np.array(xs)
    if what == 'median':
        return float(np.median(a)), pct(float(np.median(a)))
    if what == 'mean':
        return float(a.mean()), f'{pct(float(a.mean()))} $\\pm$ {pct(float(a.std(ddof=1)) if len(a) > 1 else 0.0)}'
    if what == 'zero':
        return float((a == 0).mean()), pct(float((a == 0).mean()))


body = []
cells = [[stat(rs, k, w) for k, w in cols] for _, rs in groups[:4]]
marks = [mark([c[i][0] for c in cells], higher=(cols[i][1] != 'zero')) for i in range(len(cols))]
for gi, (name, rs) in enumerate(groups):
    row = [stat(rs, k, w) for k, w in cols]
    ss = [fmt_m(row[i][1], marks[i][gi]) if gi < 4 else row[i][1] for i in range(len(cols))]
    nrep = len({r['repo'] for r in rs})
    med_cb = int(np.median([r['n_Cb'] for r in rs])) if rs else 0
    if gi == 4:
        body.append('\\midrule')
    body.append(f"{name} & {len(rs)} & {nrep} & {med_cb} & " + ' & '.join(ss) + ' \\\\')
tab = r"""\begin{table}[t]
\centering
\caption{Diff coverage of changed function-body statements per PR, by author. Own: the PR's test files;
New: only the test functions that the PR added or edited; Suite: the full suite at the PR head. Values in percent.}
\label{tab:agents}
\footnotesize
\setlength{\tabcolsep}{4pt}
\begin{tabular}{lrrrrrrrrr}
\toprule
 & & & & \multicolumn{3}{c}{Own} & New & \multicolumn{2}{c}{Suite} \\
\cmidrule(lr){5-7}\cmidrule(lr){8-8}\cmidrule(lr){9-10}
Author & PRs & Repos & $|C_\mathrm{body}|$ & Median & Mean $\pm$ SD & Zero & Median & Median & Zero \\
\midrule
""" + '\n'.join(body) + r"""
\bottomrule
\end{tabular}

\vspace{2pt}
\begin{minipage}{\linewidth}\footnotesize
$|C_\mathrm{body}|$: median number of changed body statements. Zero: share of PRs in which no changed body statement
runs. Best agent value per column in bold and underlined, second in gray and underlined (Zero: lower is better).
Differences between agents are not significant (Section~\ref{sec:rq1}). Human PRs are merged by construction.
\end{minipage}
\end{table}
"""
open(os.path.join(PAP, 'tab_agents.tex'), 'w').write(tab)

# RQ2 table: groups by repo size, PR size, test style; RQ4 merged
r2 = an['rq2']; rows = []
def drow(label, d):
    if not d or not d.get('n'):
        return f'{label} & 0 & -- & -- & -- \\\\'
    return f"{label} & {d['n']} & {pct(d['median'])} & {pct(d['mean'])} $\\pm$ {pct(d['sd'])} & {pct(d['zero'])} \\\\"
rows.append('\\multicolumn{5}{l}{\\textit{Repository size (Python LOC, tertiles)}} \\\\')
for s_ in ('small', 'medium', 'large'):
    rows.append(drow(f'\\quad {s_.capitalize()}', r2.get('repo_size', {}).get(s_)))
rows.append('\\multicolumn{5}{l}{\\textit{PR size ($|C_\\mathrm{body}|$, tertiles)}} \\\\')
for s_ in ('small', 'medium', 'large'):
    rows.append(drow(f'\\quad {s_.capitalize()}', r2.get('pr_size', {}).get(s_)))
rows.append('\\multicolumn{5}{l}{\\textit{Test style of the PR test files}} \\\\')
rows.append(drow('\\quad pytest functions', r2['test_style'].get('pytest')))
rows.append(drow('\\quad unittest classes', r2['test_style'].get('unittest')))
rows.append('\\multicolumn{5}{l}{\\textit{Outcome}} \\\\')
rows.append(drow('\\quad Merged', an['rq4']['merged'])); rows.append(drow('\\quad Not merged', an['rq4']['unmerged']))
tab = r"""\begin{table}[t]
\centering
\caption{Own diff coverage (changed body statements, PR test files) of agent PRs by repository size, PR size, test
style and outcome. Values in percent.}
\label{tab:rq2}
\footnotesize
\begin{tabular}{lrrrr}
\toprule
Group & PRs & Median & Mean $\pm$ SD & Zero \\
\midrule
""" + '\n'.join(rows) + r"""
\bottomrule
\end{tabular}

\vspace{2pt}
\begin{minipage}{\linewidth}\footnotesize
Tertile cuts: repository size """ + M['locCutOne'] + ' and ' + M['locCutTwo'] + r""" non-blank Python lines; PR size
""" + M['prsCutOne'] + ' and ' + M['prsCutTwo'] + r""" changed body statements. Zero: share of PRs with no changed body statement run.
\end{minipage}
\end{table}
"""
open(os.path.join(PAP, 'tab_rq2.tex'), 'w').write(tab)

# RQ3 table (each PR weighted once; pooled share as a second view)
PK, PH = an['rq3']['perpr_kindfrozen_agent'], an['rq3']['perpr_kindfrozen_human']  # frozen (planned) definition
PL, PLH = an['rq3']['perpr_loc_agent'], an['rq3']['perpr_loc_human']
lab = [('straight_line', 'Straight-line statement'), ('return', 'Return'), ('logging', 'Logging or print call'), ('loop', 'Loop header or body'),
       ('branch', 'Branch condition or body'), ('error_path', 'Error path (raise or except block)')]
rows = []
def r3(l, a, pa, ph, pooled):
    if not pa:
        return None
    u = pa['unc']; nn = pa['none']
    hh = f"{ph['unc']['n']} & {pct(ph['unc']['mean'])}" if ph and ph['unc'].get('n') else '0 & --'
    return (f"{l} & {u['n']} & {pct(u['mean'])} $\\pm$ {pct(u['sd'])} & {pct(nn.get('mean'))} & {hh} \\\\")
for k, l in lab:
    x = r3(l, K.get(k), PK.get(k), PH.get(k), K[k]['uncovered_own'] if k in K else None)
    if x: rows.append(x)
rows.append('\\midrule')
for k, l in (('new_function', 'In a new function'), ('edited_function', 'In an edited function')):
    x = r3(l, L.get(k), PL.get(k), PLH.get(k), L[k]['uncovered_own'] if k in L else None)
    if x: rows.append(x)
for k, n in (('error_path', 'Err'), ('branch', 'Branch'), ('loop', 'Loop'), ('straight_line', 'Straight'), ('return', 'Ret'), ('logging', 'Log')):
    if k in PK:
        put(f'pp{n}', pct(PK[k]['unc']['mean'])); put(f'pp{n}N', num(PK[k]['unc']['n'])); put(f'ppNone{n}', pct(PK[k]['none'].get('mean')))
for k, n in (('new_function', 'NewFn'), ('edited_function', 'EditFn')):
    if k in PL:
        put(f'pp{n}', pct(PL[k]['unc']['mean'])); put(f'pp{n}N', num(PL[k]['unc']['n']))
    if k in PLH:
        put(f'ppH{n}', pct(PLH[k]['unc']['mean']))
tab = r"""\begin{table}[t]
\centering
\caption{Changed function-body statements by kind. For each PR and kind we take the share of statements that the PR's
test files never run, then average over PRs (each PR counts once). Values in percent.}
\label{tab:kinds}
\footnotesize
\setlength{\tabcolsep}{4pt}
\begin{tabular}{lrrrrr}
\toprule
 & \multicolumn{3}{c}{Agent PRs} & \multicolumn{2}{c}{Human PRs} \\
\cmidrule(lr){2-4}\cmidrule(lr){5-6}
Statement kind & PRs & Not run by own & Not run by any & PRs & Not run by own \\
\midrule
""" + '\n'.join(rows) + r"""
\bottomrule
\end{tabular}

\vspace{2pt}
\begin{minipage}{\linewidth}\footnotesize
Not run by own: mean $\pm$ SD over PRs that have at least one statement of that kind. Not run by any: the full suite
at head does not run it either (mean over PRs). Kinds come from the innermost enclosing construct in the head file (AST),
with the planned error-path definition; Section~\ref{sec:rq3} gives the broader definition.
\end{minipage}
\end{table}
"""
open(os.path.join(PAP, 'tab_kinds.tex'), 'w').write(tab)
with open(os.path.join(PAP, 'numbers.tex'), 'w') as fh:
    fh.write('% Generated by code/make_tex.py from results/ and analysis/. Do not edit.\n')
    for k in sorted(M):
        fh.write(f'\\newcommand{{\\{k}}}{{{M[k]}}}\n')


print(len(M), 'macros')
