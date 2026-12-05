"""Figures per paper-figure-style/STYLE.md. Usage: python -I figures.py <analysis_dir> <fig_dir>"""
import sys, os, json
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

AN, FIG = sys.argv[1:3]
os.makedirs(FIG, exist_ok=True)
plt.rcParams.update({'font.family': 'Arial', 'font.size': 8.5, 'legend.fontsize': 8, 'xtick.labelsize': 8, 'ytick.labelsize': 8, 'axes.spines.top': False, 'axes.spines.right': False,
                     'axes.linewidth': 0.8, 'legend.frameon': False, 'pdf.fonttype': 42, 'svg.fonttype': 'none',
                     'savefig.dpi': 300, 'xtick.direction': 'out', 'ytick.direction': 'out', 'text.color': '#0B0B0B',
                     'axes.labelcolor': '#0B0B0B'})
BLUE, ORANGE, GREEN, AMBER, INK = '#2A78D6', '#EB6834', '#1BAF7A', '#EDA100', '#0B0B0B'  # 922 palette, no gray
# color meaning shared with the TikZ overview: blue = PR's own tests, green = other tests, orange = no test / ZERO
recs = [json.loads(l) for l in open(os.path.join(AN, 'per_job.jsonl'))]
A = [r for r in recs if r['stage'] == 'analyzable']
# color + marker + line style per series, so the figure stays readable in grayscale
AGL = [('Claude_Code', 'Claude Code', BLUE, 'o', '-'), ('Cursor', 'Cursor', ORANGE, 's', (0, (5, 1.5))),
       ('Devin', 'Devin', GREEN, '^', (0, (1, 1.2))), ('OpenAI_Codex', 'Codex', AMBER, 'D', (0, (5, 1.5, 1, 1.5)))]

# Fig 1: ECDF of own-test diff coverage (body statements), agents vs human
fig, axes = plt.subplots(1, 2, figsize=(6.5, 2.6), sharey=True)  # drawn at final width (\linewidth = 6.5 in)
for ax, key, title in ((axes[0], 'dc_own', '(a) PR test files'), (axes[1], 'dc_suite', '(b) Full suite at head')):
    for a, lab, col, mk, ls in AGL:
        xs = np.sort([r[key] for r in A if r['agent'] == a and r[key] is not None])
        if len(xs):
            y = np.arange(1, len(xs) + 1) / len(xs)
            ax.step(xs, y, where='post', color=col, lw=1.3, ls=ls)
            ax.plot(xs[::max(1, len(xs) // 6)], y[::max(1, len(xs) // 6)], mk, color=col, ms=3.2, lw=0, mec='#0B0B0B', mew=0.4)
            ax.plot([], [], color=col, lw=1.3, ls=ls, marker=mk, ms=3.2, mec='#0B0B0B', mew=0.4, label=lab)
    xs = np.sort([r[key] for r in A if r['kind'] == 'human' and r[key] is not None])
    if len(xs):
        ax.step(xs, np.arange(1, len(xs) + 1) / len(xs), where='post', color=INK, lw=2.0, ls='-', solid_capstyle='butt', zorder=1, label='Human (same repos)')
    ax.set_xlabel('Share of changed body statements executed'); ax.set_xlim(-0.02, 1.02); ax.set_ylim(0, 1.02)
    ax.text(-0.02, 1.08, title, transform=ax.transAxes, fontweight='bold', va='bottom')
    ax.grid(axis='y', color='#E1ECF9', lw=0.5)
axes[0].set_ylabel('Cumulative share of PRs')
leg = axes[1].legend(loc='upper left', fontsize=8, handlelength=2.6, frameon=True, framealpha=0.9, facecolor='white', edgecolor='none')
fig.tight_layout(pad=1)
fig.savefig(os.path.join(FIG, 'fig_ecdf.pdf'))

# Fig 2: RQ3, share of changed body statements by kind: run by own tests / only by the rest of the suite / by none
an = json.load(open(os.path.join(AN, 'analysis.json')))
K = an['rq3']['kind_agent']; PK = an['rq3']['perpr_kindfrozen_agent']  # planned definition
order = [k for k in ('straight_line', 'return', 'logging', 'loop', 'branch', 'error_path') if k in PK]
lab = {'straight_line': 'Straight-line', 'return': 'Return', 'logging': 'Logging/print', 'loop': 'Loop body',
       'branch': 'Branch', 'error_path': 'Error path'}
fig, ax = plt.subplots(figsize=(3.9, 2.7))  # drawn at final width (3.9 in)
y = np.arange(len(order))
own = np.array([PK[k]['own']['mean'] for k in order])
so = np.array([PK[k]['suite_only']['mean'] for k in order])
no = 1 - own - so
plt.rcParams['hatch.linewidth'] = 0.6
ax.barh(y, own, color=BLUE, edgecolor='white', lw=0.8, label='Run by PR tests')  # solid
ax.barh(y, so, left=own, color=GREEN, edgecolor='white', lw=0.8, hatch='////', label='Run only by other tests')  # white hatching
ax.barh(y, no, left=own + so, color=ORANGE, edgecolor='white', lw=0.8, hatch='....', label='Run by no test')  # white dots
ax.set_yticks(y, [f"{lab[k]} ({PK[k]['own']['n']} PRs)" for k in order]); ax.set_xlim(0, 1)
ax.set_xlabel('Mean share of changed body statements')
ax.legend(loc='lower center', bbox_to_anchor=(0.35, 1.0), ncol=2, fontsize=8, handlelength=1.2, columnspacing=0.8)
fig.tight_layout(pad=1)
fig.savefig(os.path.join(FIG, 'fig_kinds.pdf'))
print('ok')
