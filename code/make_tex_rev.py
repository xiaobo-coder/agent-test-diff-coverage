"""Macros and tables for the post hoc revision analyses (post hoc audit). Usage:
python -I make_tex_rev.py <analysis_dir> <fix1_analysis_dir> <orig_analysis_dir> <paper_dir>"""
import sys, os, json, math
AN, AF, AO, PAP = sys.argv[1:5]
R = json.load(open(os.path.join(AN, 'revision.json'))); A = json.load(open(os.path.join(AN, 'analysis.json')))
F = json.load(open(os.path.join(AF, 'analysis.json'))); O = json.load(open(os.path.join(AO, 'analysis.json')))
M = {}
pct = lambda x, d=1: '--' if x is None else f'{100 * x:.{d}f}'
num = lambda x: f'{x:,}'.replace(',', '{,}')
def pf(p):
    return '--' if p is None else ('< 0.001' if p < 0.001 else f'= {p:.3f}')
def put(k, v): M[k] = v

# pre-fix and post-fix headline numbers (for the deviation paragraph)
for tag, src in (('Orig', O), ('Fix', F)):
    d = src['rq1']['dc_own']['agent']; h = src['rq1']['dc_own']['human']
    put(f'own{tag}Median', pct(d['median'])); put(f'own{tag}ZeroN', num(d['n_zero'])); put(f'own{tag}ZeroPct', pct(d['zero']))
    put(f'own{tag}HMedian', pct(h['median'])); put(f'own{tag}HZeroN', num(h['n_zero'])); put(f'own{tag}N', num(d['n']))
put('fixJobs', num(R['fix1_jobs']))
_o = {json.loads(l)['job_id']: json.loads(l) for l in open(os.path.join(AO, 'per_job.jsonl'))}
_f = {json.loads(l)['job_id']: json.loads(l) for l in open(os.path.join(AF, 'per_job.jsonl'))}
_rr = sorted(k for k, v in _f.items() if v.get('fix1'))
put('fixRerun', num(len(_rr)))
put('fixRecovered', num(sum(1 for k in _rr if _o[k].get('stage') == 'analyzable' and _o[k]['dc_own'] == 0 and (_f[k].get('dc_own') or 0) > 0)))
au = R['audit']
for k in ('genuine', 'environment', 'measurement', 'uncertain'):
    put(f'aud{k.capitalize()}', num(au['agent'].get(k, 0))); put(f'audH{k.capitalize()}', num(au['human'].get(k, 0)))
put('audN', num(au['agent_n'])); put('audHN', num(au['human_n'])); put('audGreen', num(au['agent_genuine_green']))
put('audClean', num(au['agent_genuine_clean'])); put('audMerged', num(au['agent_genuine_merged']))
put('audExcluded', num(R['corrected']['excluded']))
put('audGenuinePct', pct(au['agent'].get('genuine', 0) / R['corrected']['agent']['n']))
put('rtAgent', num(R['retry']['agent'])); put('rtHuman', num(R['retry']['human']))
put('rtAgentN', num(R['retry']['agent_n'])); put('rtHumanN', num(R['retry']['human_n']))
for k, K in (('sens_noretry', 'Nr'), ('sens_noearly', 'Ne')):
    put(f'sens{K}AgentMedian', pct(R[k]['agent']['median'])); put(f'sens{K}HumanMedian', pct(R[k]['human']['median']))
    put(f'sens{K}AgentN', num(R[k]['agent']['n'])); put(f'sens{K}HumanN', num(R[k]['human']['n']))
put('earlyRepos', num(R['sens_noearly']['repos_early']))
g = R['gate']; put('gateAgent', pct(g['agent'])); put('gateAgentMerged', pct(g['agent_merged'])); put('gateHuman', pct(g['human']))
nt = R['new_test_functions']; put('ntNew', num(nt['wholly_new'])); put('ntEdited', num(nt['edited']))
put('ntEditedPct', pct(nt['edited'] / (nt['wholly_new'] + nt['edited'])))
md = R['mdd_samerepo']; put('mddPts', f"{100 * md['mdd']:.0f}"); put('mddNa', num(md['n1'])); put('mddNh', num(md['n2']))
put('mddAgentMedian', pct(md['median_agent'])); put('mddHumanMedian', pct(md['median_human'])); put('mddP', pf(md['p']))
for k, v in R['holm'].items():
    put('holm' + ''.join(w.capitalize() for w in k.split('_')), pf(v))
ss = R['same_subset']; put('ssN', num(ss['n'])); put('ssOwnMedian', pct(ss['own']['median'])); put('ssSuiteMedian', pct(ss['suite']['median']))
av = R['analyzable_vs_not']
put('avSizeAna', f"{av['agent']['size_ana']:.0f}"); put('avSizeNot', f"{av['agent']['size_not']:.0f}"); put('avSizeP', pf(av['agent']['size_p']))
put('avMergedAna', pct(av['agent']['merged_ana'])); put('avMergedNot', pct(av['agent']['merged_not']))
for k, K in (('rq3_frozen', 'Fz'), ('rq3_revised', 'Rv'), ('rq3_frozen_human', 'FzH')):
    r = R[k]; put(f'{K}PairN', num(r['n'])); put(f'{K}ErrMedian', pct(r['err']['median'])); put(f'{K}StrMedian', pct(r['straight']['median']))
    put(f'{K}P', pf(r['p'])); put(f'{K}UncErr', pct(r['unc']['error_path']['mean'])); put(f'{K}UncStr', pct(r['unc']['straight_line']['mean']))
    put(f'{K}UncBranch', pct(r['unc']['branch']['mean']))
for m, K in (('model_all', 'Ma'), ('model_agents', 'Mg'), ('model_samerepo', 'Ms')):
    put(f'{K}N', num(R[m]['n'])); put(f'{K}G', num(R[m]['clusters']))
    for c, v in R[m]['coef'].items():
        cc = c.replace('_', '')
        put(f'{K}{cc}B', f"{v['b']:.2f}"); put(f'{K}{cc}SE', f"{v['se']:.2f}"); put(f'{K}{cc}P', pf(v['p'])); put(f'{K}{cc}OR', f"{v['odds_ratio']:.2f}")
put('MgDoubleOR', f"{math.exp(R['model_agents']['coef']['log_size']['b'] * math.log(2)):.2f}")
for i, b in enumerate(R['size_bins']):
    put(f'bin{"abc"[i]}Agent', pct(b['agent'].get('median'))); put(f'bin{"abc"[i]}Human', pct(b['human'].get('median')))
    put(f'bin{"abc"[i]}AgentN', num(b['agent']['n'])); put(f'bin{"abc"[i]}HumanN', num(b['human']['n']))
d0 = R['defs'][0]['agent_incl_failing']; put('inclN', num(d0['n'])); put('inclMean', pct(d0['mean'])); put('inclZero', pct(d0['zero']))
with open(os.path.join(PAP, 'numbers_rev.tex'), 'w') as fh:
    fh.write('% Generated by code/make_tex_rev.py (post hoc revision analyses). Do not edit.\n')
    for k in sorted(M):
        fh.write(f'\\newcommand{{\\{k}}}{{{M[k]}}}\n')

# Table: metric definitions (this data under each prior study's definition)
LBL = {'dc_own': 'Body lines, PR test files (this study)', 'dc_new': 'Body lines, new or edited test functions',
       'dc_own_all': 'All executable lines, PR test files (Alves-like)', 'dc_suite_all': 'All executable lines, full suite (Dipongkor-like)',
       'dc_suite': 'Body lines, full suite'}
def c3(d):
    return '-- & -- & --' if not d.get('n') else f"{pct(d['mean'])} $\\pm$ {pct(d['sd'])} & {pct(d['median'])} & {pct(d['zero'])}"
def c2(d):
    return '-- & --' if not d.get('n') else f"{pct(d['median'])} & {pct(d['zero'])}"
rows = []
for d in R['defs']:
    rows.append(f"{LBL[d['key']]} & {c3(d['agent'])} & {c2(d['agent_merged'])} & {c2(d['human'])} \\\\")
rows.append('\\midrule')
rows.append(f"Body lines, PR test files, incl.\\ PRs whose tests did not pass & {c3(R['defs'][0]['agent_incl_failing'])} & & & & \\\\")
tab = r"""\begin{table}[t]
\centering
\caption{The same PRs under the metric definitions of this study and of the two closest Python studies. Diff coverage
per PR in percent.}
\label{tab:defs}
\footnotesize
\setlength{\tabcolsep}{4pt}
\begin{tabular}{p{5.2cm}rrrrrrr}
\toprule
 & \multicolumn{3}{c}{Agent PRs} & \multicolumn{2}{c}{Merged agent} & \multicolumn{2}{c}{Human} \\
\cmidrule(lr){2-4}\cmidrule(lr){5-6}\cmidrule(lr){7-8}
Definition (lines, tests credited) & Mean $\pm$ SD & Median & Zero & Median & Zero & Median & Zero \\
\midrule
""" + '\n'.join(rows) + r"""
\bottomrule
\end{tabular}

\vspace{2pt}
\begin{minipage}{\linewidth}\footnotesize
Zero: share of PRs with no counted line run. Alves-like follows Alves and Teixeira\cite{alves2026coverage}; Dipongkor-like follows the
full-suite measurement of Dipongkor et al.\cite{dipongkor2026coverage}, whose main sample is merged PRs. Full-suite rows have fewer PRs
(a usable suite run is needed). The last row adds the agent PRs whose tests ran but none passed, with the coverage they
recorded; build failures are not included. Post hoc analysis.
\end{minipage}
\end{table}
"""
open(os.path.join(PAP, 'tab_defs.tex'), 'w').write(tab)

# Table: size-adjusted models
def mrow(name, m, keys):
    out = []
    for k, lab in keys:
        v = R[m]['coef'].get(k)
        if v:
            out.append(f"{name if not out else ''} & {lab} & {v['b']:.2f} $\\pm$ {v['se']:.2f} & {v['odds_ratio']:.2f} & {pf(v['p']).replace('= ', '')} \\\\")
    return out
rows = []
rows += mrow(f"All PRs ({R['model_all']['n']} PRs, {R['model_all']['clusters']} repos)", 'model_all', [('log_size', 'log size (centered)'), ('human', 'human (vs.\\ agent)')])
rows.append('\\midrule')
rows += mrow(f"Same repositories ({R['model_samerepo']['n']} PRs, {R['model_samerepo']['clusters']} repos)", 'model_samerepo', [('log_size', 'log size (centered)'), ('human', 'human (vs.\\ agent)')])
rows.append('\\midrule')
rows += mrow(f"Agent PRs ({R['model_agents']['n']} PRs, {R['model_agents']['clusters']} repos)", 'model_agents', [('log_size', 'log size (centered)'), ('Claude_Code', 'Claude Code (vs.\\ Codex)'),
             ('Cursor', 'Cursor (vs.\\ Codex)'), ('Devin', 'Devin (vs.\\ Codex)'), ('merged', 'merged')])
tab = r"""\begin{table}[t]
\centering
\caption{Size-adjusted models of own diff coverage. Fractional logit (one observation per PR, outcome = share of changed
body statements run by the PR's tests) with standard errors clustered by repository.}
\label{tab:model}
\footnotesize
\begin{tabular}{p{3.6cm}lrrr}
\toprule
Model & Term & Coefficient $\pm$ SE & Odds ratio & $p$ \\
\midrule
""" + '\n'.join(rows) + r"""
\bottomrule
\end{tabular}

\vspace{2pt}
\begin{minipage}{\linewidth}\footnotesize
Log size is the natural log of $|C_\mathrm{body}|$, centered. Same repositories: repositories with at least one
analyzable agent PR and one analyzable human PR. Post hoc analysis; no confidence intervals by design.
\end{minipage}
\end{table}
"""
open(os.path.join(PAP, 'tab_model.tex'), 'w').write(tab)

# Table: zero-coverage audit
L = json.load(open(os.path.join(os.path.dirname(AN.rstrip('/')), 'zero_audit_labels.json')))
rows = []
for k, lab in (('genuine', 'Genuine: tests ran, change not reached'), ('environment', 'Environment: target tests failed or skipped offline'),
               ('measurement', 'Measurement: change invisible to coverage.py'), ('uncertain', 'Uncertain')):
    rows.append(f"{lab} & {au['agent'].get(k, 0)} & {au['human'].get(k, 0)} \\\\")
tab = r"""\begin{table}[t]
\centering
\caption{Hand audit of the PRs whose own tests ran none of the changed body statements (after the tracer re-run).}
\label{tab:audit}
\footnotesize
\begin{tabular}{lrr}
\toprule
Label & Agent PRs & Human PRs \\
\midrule
""" + '\n'.join(rows) + r"""
\midrule
Total & """ + str(au['agent_n']) + ' & ' + str(au['human_n']) + r""" \\
\bottomrule
\end{tabular}

\vspace{2pt}
\begin{minipage}{\linewidth}\footnotesize
Labeled by the author's AI assistant from test outcomes, error messages, import references and measured files
(replication package: per-PR reasons). Environment and measurement cases are excluded from all other analyses.
\end{minipage}
\end{table}
"""
open(os.path.join(PAP, 'tab_audit.tex'), 'w').write(tab)
print(len(M), 'rev macros')
