"""Build the frozen job list from fetched PR records (PLAN.md section 2.4). Host only, no network.
Usage: python -I make_frozen.py <results_dir> <data_dir> <out.json>"""
import sys, os, json, collections

RES, DATA, OUTF = sys.argv[1:4]
S = json.load(open(os.path.join(RES, 'sample_agent.json')))
jobs, funnel = [], collections.Counter()
repos_done = []
for repo in S['repo_order']:
    slug = repo.replace('/', '__')
    p = os.path.join(DATA, 'prs', slug + '.json')
    if not os.path.exists(p):
        funnel['repo_not_fetched'] += 1; continue
    r = json.load(open(p))
    if r.get('status') != 'ok':
        funnel['repo_prepare_failed'] += 1
        for _ in [x for x in S['prs'] if x['repo'] == repo]:
            funnel['agent_pr_repo_failed'] += 1
        continue
    repos_done.append(repo)
    for a in r['agent']:
        funnel['agent_pr_' + str(a.get('status'))] += 1
        if a.get('status') != 'planned':
            continue
        if not a.get('src_lines') or not a.get('test_files'):
            funnel['agent_pr_no_src_or_test_in_final_diff'] += 1; continue
        funnel['agent_pr_job'] += 1
        jobs.append(dict(job_id=f"a{a['pr_id']}", kind='agent', agent=a['agent'], repo=repo, slug=slug, number=a['number'],
                         pr_id=a['pr_id'], merged=a['merged'], state=a['state'], html_url=a['html_url'], when=a['created_at'],
                         base=a['base'], head=a['head'], src_lines=a['src_lines'], test_files=a['test_files'],
                         test_lines=a['test_lines']))
    h = r.get('human') or {}
    funnel['repos_with_human_candidates'] += 1 if h.get('n_candidates') else 0
    for c in h.get('chosen', []):
        funnel['human_job'] += 1
        jobs.append(dict(job_id=f"h_{slug}_{c['number']}", kind='human', agent='Human', repo=repo, slug=slug, number=c['number'],
                         merged=True, state='merged', when=c['committed_at'], base=c['base'], head=c['sha'], author=c['author'],
                         subject=c['subject'], src_lines=c['src_lines'], test_files=c['test_files'], test_lines=c['test_lines']))
out = dict(repo_order=repos_done, jobs=jobs, funnel=dict(funnel))
json.dump(out, open(OUTF, 'w'), indent=1, sort_keys=True)
print(json.dumps(dict(funnel), indent=1, sort_keys=True), len(jobs))
