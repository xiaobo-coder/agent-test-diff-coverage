"""Sampling frame from AIDev parquet (no network). Python agent PRs whose AIDev commit patches change >= 1 source .py file
and >= 1 pytest-style test file. Then the frozen agent sample (PLAN.md section 2).
Usage: python -I frame.py <aidev_dir> <results_dir>"""
import sys, os, json, random, collections
import pyarrow.parquet as pq
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import AGENTS, SEED, is_test, is_src

D, OUT = sys.argv[1], sys.argv[2]
pr = pq.read_table(D + '/pull_request.parquet', columns=['id', 'number', 'agent', 'state', 'merged_at', 'created_at', 'closed_at',
                                                         'html_url', 'repo_url', 'repo_id']).to_pandas()
repo = pq.read_table(D + '/repository.parquet', columns=['id', 'full_name', 'language', 'stars', 'forks', 'is_forked']).to_pandas()
det = pq.read_table(D + '/pr_commit_details.parquet', columns=['pr_id', 'filename']).to_pandas().dropna()
det = det[det.filename.str.endswith('.py')].drop_duplicates()
det['t'] = det.filename.map(is_test); det['s'] = det.filename.map(is_src)
g = det.groupby('pr_id').agg(t=('t', 'any'), s=('s', 'any'), nfiles=('filename', 'nunique'))
ok = set(g[g.t & g.s].index)
pr = pr[pr.id.isin(ok) & pr.agent.isin(AGENTS)].merge(repo.rename(columns={'id': 'repo_id'}), on='repo_id', how='left')
pr = pr[pr.full_name.notna()]
rows = []
for r in pr.itertuples():
    rows.append(dict(pr_id=int(r.id), repo=r.full_name, number=int(r.number), agent=r.agent, state=r.state,
                     merged=bool(isinstance(r.merged_at, str) and r.merged_at), created_at=r.created_at, html_url=r.html_url,
                     stars=int(r.stars) if r.stars == r.stars else None, repo_language=r.language))
rows.sort(key=lambda x: x['pr_id'])
with open(os.path.join(OUT, 'frame.jsonl'), 'w') as fh:
    for x in rows:
        fh.write(json.dumps(x) + '\n')
summ = {a: dict(prs=sum(1 for x in rows if x['agent'] == a), repos=len({x['repo'] for x in rows if x['agent'] == a}),
                merged=sum(1 for x in rows if x['agent'] == a and x['merged'])) for a in AGENTS}
summ['total'] = dict(prs=len(rows), repos=len({x['repo'] for x in rows}))

# ---- frozen agent sample: <= 2 PRs per (repo, agent), seeded; repo processing order = agent round robin ----
rnd = random.Random(SEED)
cells = collections.defaultdict(list)
for x in rows:
    cells[(x['repo'], x['agent'])].append(x)
picked = {}
for k in sorted(cells):
    xs = sorted(cells[k], key=lambda x: x['pr_id']); rnd.shuffle(xs)
    picked[k] = sorted(xs[:2], key=lambda x: x['created_at'])
by_agent = {a: sorted({k[0] for k in picked if k[1] == a}) for a in AGENTS}
for a in AGENTS:
    rnd.shuffle(by_agent[a])
order, seen = [], set()
while any(by_agent.values()):
    for a in AGENTS:  # round robin: Claude_Code, Cursor, Devin, OpenAI_Codex
        while by_agent[a]:
            rp = by_agent[a].pop(0)
            if rp not in seen:
                seen.add(rp); order.append(rp); break
REPO_CAP = 200
order = order[:REPO_CAP]
sample = []
for i, rp in enumerate(order):
    for a in AGENTS:
        for x in picked.get((rp, a), []):
            sample.append(dict(x, repo_rank=i))
summ['sample'] = dict(repos=len(order), prs=len(sample), by_agent=dict(collections.Counter(x['agent'] for x in sample)))
json.dump(dict(repo_order=order, prs=sample), open(os.path.join(OUT, 'sample_agent.json'), 'w'), indent=1)
json.dump(summ, open(os.path.join(OUT, 'frame_summary.json'), 'w'), indent=1)
print(json.dumps(summ, indent=1))
