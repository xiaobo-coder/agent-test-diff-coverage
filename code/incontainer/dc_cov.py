"""Runs INSIDE the container with the venv python (coverage.py 7.17.3). Never run on the host.
Usage: dc_cov.py <data_file> <rcfile> <spec.json> <out.json>
For each changed source file: changed lines -> first lines of their statements; keep executable statements; report
which were executed (any context) and which were executed under a context of a new/edited test function."""
import json, sys
import coverage
from coverage.parser import PythonParser
from coverage.misc import join_regex

data_file, rc, spec_p, out_p = sys.argv[1:5]
spec = json.load(open(spec_p))
cov = coverage.Coverage(data_file=data_file, config_file=rc)
cov.load()
data = cov.get_data()
excl = getattr(cov.config, 'report_exclude_list', None) or getattr(cov.config, 'exclude_list', None) or []
# test-function contexts of new/edited tests: match "<...module suffix>.<qualname>"
want = []
for f, v in spec['new_tests'].items():
    for q in v.get('names', []):
        want.append((v['module'].split('.'), q))


def is_new_ctx(c):
    for mod, q in want:
        if c.endswith('.' + q):
            m = c[:-(len(q) + 1)].split('.')
            if m and m[-1] == mod[-1] and all(a == b for a, b in zip(reversed(m), reversed(mod))):
                return True
    return False


out = {}
for f, lines in spec['src_lines'].items():
    p = '/src/' + f
    rec = {}
    try:
        _, stmts, excluded, missing, _ = cov.analysis2(p)
        parser = PythonParser(filename=p, exclude=join_regex(excl) if excl else None)
        parser.parse_source()
        stmts = set(stmts)
        mapped = set()
        for l in lines:
            try:
                fl = parser.first_line(l)
            except Exception:  # noqa: BLE001
                fl = l
            if fl in stmts:
                mapped.add(fl)
        executed = set(data.lines(p) or [])
        rec['changed_stmts'] = sorted(mapped)
        rec['exec_any'] = sorted(mapped & executed)
        rec['n_stmts_file'] = len(stmts)
        rec['n_exec_file'] = len(stmts & executed)
        if data.has_arcs() is False and want:
            cbl = data.contexts_by_lineno(p) or {}
            rec['exec_new'] = sorted(l for l in mapped if any(is_new_ctx(c) for c in cbl.get(l, [])))
        else:
            rec['exec_new'] = []
        rec['measured'] = p in set(data.measured_files())
    except Exception as e:  # noqa: BLE001
        rec['error'] = repr(e)[:300]
    out[f] = rec
out['_contexts'] = sorted(data.measured_contexts())[:400]
json.dump(out, open(out_p, 'w'))
