"""Fetch sampled repos over public git HTTPS (no token, never push, no repo code executed on the host).
Per repo: (1) agent PRs: base/head via gitwork.prepare_repo (unmodified copy), changed .py files and changed head lines;
(2) human baseline: up to 2 merged human PRs from default-branch history (PLAN.md section 2.3).
Usage: python -I fetch.py <results_dir> <data_dir> [n_threads]"""
import sys, os, json, re, random, time, datetime, collections, traceback
from concurrent.futures import ThreadPoolExecutor
import pyarrow.parquet as pq
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gitwork import Git
from common import SEED, is_test, is_src, BOT_AUTHOR, AGENT_TRAILER

RES, DATA = sys.argv[1], sys.argv[2]
NT = int(sys.argv[3]) if len(sys.argv) > 3 else 4
G = Git(os.path.join(DATA, 'githome'))
S = json.load(open(os.path.join(RES, 'sample_agent.json')))
AIDEV = os.environ.get('AIDEV_DIR', 'aidev')  # local copy of the AIDev parquet files
allpr = pq.read_table(AIDEV + '/pull_request.parquet', columns=['number', 'repo_id']).to_pandas()
repo = pq.read_table(AIDEV + '/repository.parquet', columns=['id', 'full_name']).to_pandas()
allpr = allpr.merge(repo.rename(columns={'id': 'repo_id'}), on='repo_id')
AGENT_NUMS = collections.defaultdict(set)
for r in allpr.itertuples():
    AGENT_NUMS[r.full_name].add(int(r.number))
LOG = open(os.path.join(DATA, 'fetch.log'), 'a')
SUBJ = re.compile(r'\(#(\d+)\)\s*$|^Merge pull request #(\d+)')


def log(*a):
    LOG.write(time.strftime('%T ') + ' '.join(str(x) for x in a) + '\n'); LOG.flush()


def diff_info(rdir, base, head):
    items = G.changed_py(rdir, base, head)
    newp = [b for st, a, b in items if b]
    lines = {k: sorted(v) for k, v in (G.diff_new_lines(rdir, base, head, newp) if newp else {}).items()}
    src = {p: l for p, l in lines.items() if is_src(p) and l}
    tests = sorted(p for st, a, p in items if p and is_test(p))
    return dict(src_lines=src, test_files=tests, test_lines={p: lines.get(p, []) for p in tests},
                n_changed_py=len(items), deleted_src=[a for st, a, b in items if st == 'D' and a and is_src(a)])


def human(rdir, full, default, agent_prs):
    ts = [datetime.datetime.fromisoformat(p['created_at'].replace('Z', '+00:00')) for p in agent_prs]
    lo = (min(ts) - datetime.timedelta(days=180)).strftime('%Y-%m-%dT%H:%M:%SZ')
    hi = min(max(ts) + datetime.timedelta(days=30), datetime.datetime(2025, 8, 31, tzinfo=datetime.timezone.utc)).strftime('%Y-%m-%dT%H:%M:%SZ')
    out = G.run(rdir, 'log', '--first-parent', f'--since={lo}', f'--until={hi}', '--format=%H%x1f%P%x1f%an%x1f%ae%x1f%cI%x1f%B%x1e',
                f'refs/remotes/origin/{default}', check=False, timeout=600)
    cands = []
    for rec in out.split('\x1e'):
        f = rec.strip('\n').split('\x1f')
        if len(f) < 6:
            continue
        sha, parents, an, ae, ci, body = f[0].strip(), f[1].split(), f[2], f[3], f[4], f[5]
        subj = body.strip().split('\n')[0]
        m = SUBJ.search(subj)
        if not m or not parents:
            continue
        num = int(m.group(1) or m.group(2))
        if num in AGENT_NUMS[full] or BOT_AUTHOR.search(an + ' ' + ae) or AGENT_TRAILER.search(body):
            continue
        cands.append(dict(sha=sha, base=parents[0], number=num, author=an, committed_at=ci, subject=subj[:200],
                          merge_commit=len(parents) > 1))
    n_c = len(cands)
    rnd = random.Random(f'{SEED}:{full}')
    cands.sort(key=lambda c: c['sha']); rnd.shuffle(cands)
    chosen, tried = [], 0
    for i in range(0, min(len(cands), 60), 20):
        batch = cands[i:i + 20]
        shas = sorted({x for c in batch for x in (c['sha'], c['base'])})
        G.run(rdir, 'fetch', '-q', '--refetch', '--depth=1', '--filter=blob:none', 'origin', *shas, timeout=3600, check=False)
        for c in batch:
            tried += 1
            try:
                d = diff_info(rdir, c['base'], c['sha'])
            except Exception as e:  # noqa: BLE001
                c['status'] = 'diff_failed'; continue
            if d['src_lines'] and d['test_files']:
                chosen.append(dict(c, **d))
            if len(chosen) >= 2:
                break
        if len(chosen) >= 2:
            break
    return dict(window=[lo, hi], n_candidates=n_c, n_tried=tried, chosen=chosen)


def do_repo(full):
    slug = full.replace('/', '__')
    rdir = os.path.join(DATA, 'repos', slug)
    of = os.path.join(DATA, 'prs', slug + '.json')
    if os.path.exists(of):
        return
    prs = [p for p in S['prs'] if p['repo'] == full]
    t = time.time()
    rec = dict(repo=full, slug=slug, agent=[], human=None)
    try:
        meta, plan = G.prepare_repo(rdir, full, [dict(number=p['number'], created_at=p['created_at'], pr_id=p['pr_id']) for p in prs])
        rec['meta'] = meta
        for p, q in zip(prs, plan):
            x = dict(p, **{k: q.get(k) for k in ('status', 'base', 'head', 'base_method')})
            if q['status'] == 'planned':
                try:
                    x.update(diff_info(rdir, q['base'], q['head']))
                except Exception as e:  # noqa: BLE001
                    x['status'] = 'diff_failed'; x['error'] = str(e)[:300]
            rec['agent'].append(x)
        try:
            rec['human'] = human(rdir, full, meta['default_branch'], prs)
        except Exception as e:  # noqa: BLE001
            rec['human'] = dict(error=str(e)[:300])
        rec['status'] = 'ok'
    except Exception as e:  # noqa: BLE001
        rec['status'] = 'prepare_failed'; rec['error'] = str(e)[:300]
    rec['fetch_s'] = round(time.time() - t)
    json.dump(rec, open(of, 'w'))
    log(full, rec['status'], rec['fetch_s'], 's agent', len(rec['agent']), 'human', len((rec.get('human') or {}).get('chosen', [])))


os.makedirs(os.path.join(DATA, 'prs'), exist_ok=True)
with ThreadPoolExecutor(NT) as ex:
    list(ex.map(lambda r: (do_repo(r) if True else None), S['repo_order']))
log('ALL DONE')
