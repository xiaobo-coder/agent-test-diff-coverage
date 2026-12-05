"""[dc copy of the N4/feasibility-002 installer; only change: optional date pin via PIP_UPLOADED_PRIOR_TO/UV_EXCLUDE_NEWER,
not applied to the pip self-upgrade, the tools step and the CPU torch index; plus a pinned pytest-mock/pytest-asyncio step.]
Dependency install step (runs INSIDE the container, network on, uid 10001). DESIGN.md §5 + DESIGN-amendment-1.md §A1/§A2 + -2.md §B1.

Amendment 2: CPU-only ML wheels. torch/torchvision/torchaudio are pre-installed from the PyTorch CPU index when the repo declares
them (infra fix 20:03: the CPU index is no longer a global extra pip index - it made resolution ~6x slower); uv sync skips nvidia-*/triton packages; a final fix-up replaces any CUDA torch build
by the CPU build of the same version and removes nvidia-* packages; jax[cuda*] in CI commands becomes jax.

Amendment 1 additions: no pip/uv cache in the layer; a throw-away git repo + tag in /src (VCS-versioned builds); uv.lock -> `uv sync`;
install commands, env vars and allowlisted pytest options taken from the repo's own CI workflows (.github/workflows) -> /opt/venv/n4_ci.json.

Mounts: /ro = head tree (read-only), /out = env dir on the host (rw). The venv is built in the container layer (/opt/venv,
fast) and exported as /out/venv.tar (one sequential file); run containers unpack it into their own layer.
Run with /opt/tools/bin/python (has `packaging`). Never run on the host.
"""
import glob, json, os, re, shutil, subprocess, sys, time, tomllib

T0 = time.time(); CAP = int(os.environ.get("N4_INSTALL_CAP", "1500"))
LOG = open("/out/install.log", "a")
res = dict(steps=[], python=sys.version.split()[0])


def step(name, cmd, timeout=900, reserve=0, pin=True):
    left = CAP - (time.time() - T0) - reserve
    if left < 30:
        res["steps"].append(dict(name=name, rc=None, skipped="time_cap")); return None
    t = time.time()
    LOG.write(f"\n=== {name}: {' '.join(cmd)}\n"); LOG.flush()
    try:
        env = dict(os.environ, SETUPTOOLS_SCM_PRETEND_VERSION="0.0.0", PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_CACHE_DIR="1",
                   UV_NO_CACHE="1", UV_PROJECT_ENVIRONMENT="/opt/venv", UV_PYTHON="/opt/venv/bin/python", UV_PYTHON_DOWNLOADS="never",
                   UV_LINK_MODE="copy", UV_TORCH_BACKEND="cpu", UV_DYNAMIC_VERSIONING_BYPASS="0.0.0", POETRY_DYNAMIC_VERSIONING_BYPASS="0.0.0",
                   PATH="/opt/venv/bin:/usr/local/bin:/usr/bin:/bin")
        if not pin:  # dc change: date pin (PIP_UPLOADED_PRIOR_TO / UV_EXCLUDE_NEWER) off for pip itself and the tools
            env.pop("PIP_UPLOADED_PRIOR_TO", None); env.pop("UV_EXCLUDE_NEWER", None)
        r = subprocess.run(cmd, cwd="/src", stdout=LOG, stderr=subprocess.STDOUT, timeout=min(timeout, left), env=env)
        rc = r.returncode
    except subprocess.TimeoutExpired:
        rc = "timeout"
    res["steps"].append(dict(name=name, rc=rc, s=round(time.time() - t, 1)))
    return rc


UV = "/opt/tools/bin/uv"
CPU_INDEX = "https://download.pytorch.org/whl/cpu"
RE_TORCH = re.compile(r"(?m)(^|[\"'\s,\[])(torch|torchvision|torchaudio)\s*(?=[<>=!~;\[,\"'\s]|$)")


def dep_text():
    t = ""
    for f in ["pyproject.toml", "setup.py", "setup.cfg"] + [os.path.relpath(x, "/src") for x in
              glob.glob("/src/requirements*.txt") + glob.glob("/src/*requirements*.txt") + glob.glob("/src/requirements/*.txt")]:
        try:
            t += "\n" + open(os.path.join("/src", f), encoding="utf8", errors="replace").read()
        except OSError:
            pass
    return t


def cpu_fixup(py):
    """Replace a CUDA torch build by the CPU build of the same version; drop nvidia-* packages (amendment 2 §B1)."""
    fr = subprocess.run([py, "-m", "pip", "list", "--format=json"], capture_output=True, text=True)
    try:
        pk = {d["name"].lower(): d["version"] for d in json.loads(fr.stdout)}
    except Exception:  # noqa: BLE001
        return
    nv = sorted(k for k in pk if k.startswith("nvidia-") or k in ("triton", "pytorch-triton"))
    cuda_torch = bool(glob.glob("/opt/venv/lib/python3*/site-packages/torch/lib/libtorch_cuda*.so"))
    res["cuda_packages_found"] = nv; res["cuda_torch_found"] = cuda_torch
    if not nv and not cuda_torch:
        return
    tp = [f"{k}=={pk[k].split('+')[0]}" for k in ("torch", "torchvision", "torchaudio") if k in pk and "+cpu" not in pk[k]] if cuda_torch or nv else []
    if tp:
        step("cpu_torch_reinstall", [py, "-m", "pip", "install", "-q", "--no-deps", "--force-reinstall", "--index-url", CPU_INDEX] + tp, reserve=60, pin=False)
    if nv:
        step("drop_cuda_packages", [py, "-m", "pip", "uninstall", "-y", "-q"] + nv, 300)
RE_INST = re.compile(r"^(?:python3?(?:\.\d+)? -m )?(pip3?|uv pip|uv) (install|sync)\b(.*)$")


def ci_info():
    """Parse .github/workflows/*.y*ml: install commands, static env vars and allowlisted pytest options of jobs that run pytest."""
    import yaml
    cmds, env, pyargs = [], {}, []
    files = sorted(glob.glob("/src/.github/workflows/*.yml") + glob.glob("/src/.github/workflows/*.yaml"))
    for f in files:
        try:
            wf = yaml.safe_load(open(f, encoding="utf8", errors="replace")) or {}
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(wf, dict):
            continue
        for jname, job in (wf.get("jobs") or {}).items():
            if not isinstance(job, dict):
                continue
            steps = [st for st in (job.get("steps") or []) if isinstance(st, dict)]
            runs = [str(st.get("run") or "") for st in steps]
            if not any(re.search(r"\b(pytest|py\.test|tox|nox|hatch (run|test)|make (test|check)|unittest)\b", r) for r in runs):
                continue
            for scope in (wf.get("env"), job.get("env")) + tuple(st.get("env") for st in steps if re.search(r"\bpytest\b", str(st.get("run") or ""))):
                for k, v in (scope or {}).items() if isinstance(scope, dict) else []:
                    v = str(v)
                    if "${{" not in v and not re.search(r"(?i)token|secret|key|password", k) and not k.startswith("GITHUB"):
                        env.setdefault(str(k), v)
            for r in runs:
                for line in r.replace("\\\n", " ").split("\n"):
                    for part in re.split(r"&&|;", line):
                        part = " ".join(part.split())
                        if "pytest" in part:
                            toks = part.split()
                            for t in toks:
                                if re.match(r"--(asyncio-mode|import-mode|ds|dc)=\S+$", t) and "$" not in t and t not in pyargs:
                                    pyargs.append(t)
                        m = RE_INST.match(part)
                        if m and "$" not in part and "sudo" not in part and part not in cmds:
                            cmds.append(part)
    return dict(files=len(files), install_cmds=cmds[:8], env=env, pytest_args=pyargs)


def ci_cmd(c, py):
    m = RE_INST.match(c); tool, verb, rest = m.groups()
    args = [a for a in rest.split() if a not in ("--system", "--user", "--locked", "--break-system-packages", "-U", "--upgrade")]
    args = [re.sub(r"(?i)^jax\[cuda\w*\]", "jax", a.strip("'\"")) for a in args]
    if not args:
        return None
    if tool.startswith("pip"):
        return [py, "-m", "pip", "install", "-q"] + args if verb == "install" else None
    if tool == "uv pip":
        return [UV, "pip", "install", "--python", py] + args if verb == "install" else None
    if tool == "uv" and verb == "sync":
        skip = []
        if os.path.exists("/src/uv.lock"):
            lock = open("/src/uv.lock", encoding="utf8", errors="replace").read()
            skip = sorted(set(re.findall(r'(?m)^name = "((?:nvidia-[\w.-]+)|triton|pytorch-triton)"', lock)))
        return [UV, "sync", "--frozen", "--inexact"] + [a for a in args if a not in ("--frozen", "--inexact")] + \
            [x for n in skip for x in ("--no-install-package", n)]
    return None


def main():
    shutil.copytree("/ro", "/src", dirs_exist_ok=True, symlinks=True)
    G = ["git", "-c", "user.name=n4", "-c", "user.email=n4@localhost", "-c", "init.defaultBranch=main"]
    subprocess.run(G + ["init", "-q"], cwd="/src", capture_output=True)
    subprocess.run(G + ["add", "-A"], cwd="/src", capture_output=True, timeout=600)
    subprocess.run(G + ["commit", "-q", "-m", "n4", "--no-verify"], cwd="/src", capture_output=True, timeout=600)
    subprocess.run(G + ["tag", "v0.0.0"], cwd="/src", capture_output=True)
    pp = {}
    if os.path.exists("/src/pyproject.toml"):
        try:
            pp = tomllib.load(open("/src/pyproject.toml", "rb"))
        except Exception as e:  # noqa: BLE001
            res["pyproject_error"] = str(e)[:200]
    req_py = (pp.get("project") or {}).get("requires-python") or (pp.get("tool", {}).get("poetry", {}).get("dependencies", {}) or {}).get("python")
    res["requires_python"] = req_py
    if req_py and isinstance(req_py, str):
        try:
            from packaging.specifiers import SpecifierSet
            spec = req_py.replace("^", ">=") if req_py.startswith("^") else req_py
            if not SpecifierSet(spec).contains(res["python"]):
                res["status"] = "build_python_incompatible"; return
        except Exception as e:  # noqa: BLE001
            res["requires_python_parse_error"] = str(e)[:120]
    py = "/opt/venv/bin/python"
    if not os.path.exists(py):
        step("venv", ["/usr/local/bin/python", "-m", "venv", "/opt/venv"], 300)
    step("pip_upgrade", [py, "-m", "pip", "install", "-q", "--upgrade", "pip", "setuptools", "wheel"], 300, pin=False)
    tnames = sorted({m.group(2) for m in RE_TORCH.finditer(dep_text())})
    res["torch_declared"] = tnames
    if tnames:
        step("cpu_torch", [py, "-m", "pip", "install", "-q", "--index-url", CPU_INDEX] + tnames, 900, pin=False)  # dc: CPU index has no upload-time metadata
    has_proj = os.path.exists("/src/setup.py") or os.path.exists("/src/setup.cfg") or "project" in pp or \
        "poetry" in pp.get("tool", {}) or "build-system" in pp
    extras = list(((pp.get("project") or {}).get("optional-dependencies") or {}).keys())
    want = [e for e in extras if re.fullmatch(r"(?i)(tests?|testing|dev|develop|development|test-?deps)", e)]
    res["extras"] = want
    proj_rc = None
    if has_proj:
        if want:
            proj_rc = step("project_extras", [py, "-m", "pip", "install", "-q", "-e", f".[{','.join(want)}]"])
        if proj_rc != 0:
            proj_rc = step("project", [py, "-m", "pip", "install", "-q", "-e", "."])
    res["project_rc"] = proj_rc
    reqs = sorted(set(glob.glob("/src/requirements*.txt") + glob.glob("/src/*requirements*.txt") + glob.glob("/src/requirements/*.txt")))
    reqs = [r for r in reqs if os.path.basename(r) in ("requirements.txt",) or re.search(r"(?i)test|dev", os.path.basename(r))]
    for r in reqs[:6]:
        step("req:" + os.path.relpath(r, "/src"), [py, "-m", "pip", "install", "-q", "-r", r])
    groups = [g for g in (pp.get("dependency-groups") or {}) if re.fullmatch(r"(?i)(tests?|testing|dev)", g)]
    for g in groups:
        step("group:" + g, [py, "-m", "pip", "install", "-q", "--group", g])
    pg = pp.get("tool", {}).get("poetry", {}).get("group", {}) or {}
    pdeps = []
    for g, v in pg.items():
        if re.fullmatch(r"(?i)(tests?|testing|dev)", g):
            pdeps += [k for k in (v.get("dependencies") or {}) if k.lower() != "python"]
    pdeps += [k for k in (pp.get("tool", {}).get("poetry", {}).get("dev-dependencies") or {}) if k.lower() != "python"]
    if pdeps:
        step("poetry_dev", [py, "-m", "pip", "install", "-q"] + sorted(set(pdeps)))
    # hatch test envs and tox [testenv] deps (simple requirement strings only), plus their env vars for test runs
    hdeps, tenv = [], {}
    henvs = pp.get("tool", {}).get("hatch", {}).get("envs", {}) or {}
    for name in ("hatch-test", "test", "tests", "default", "dev"):
        e = henvs.get(name) or {}
        hdeps += [d for d in (e.get("dependencies") or []) + (e.get("extra-dependencies") or []) if isinstance(d, str)]
        tenv.update({k: str(v) for k, v in (e.get("env-vars") or {}).items()})
    if os.path.exists("/src/tox.ini"):
        import configparser
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            cp.read("/src/tox.ini")
            if cp.has_section("testenv"):
                for l in cp.get("testenv", "deps", fallback="").split("\n"):
                    l = l.strip()
                    if l and not l.startswith(("-", "#", ".")) and "{" not in l and ":" not in l.split(";")[0]:
                        hdeps.append(l)
                for l in cp.get("testenv", "setenv", fallback="").split("\n"):
                    if "=" in l and "{" not in l:
                        k, v = l.split("=", 1); tenv[k.strip()] = v.strip()
        except Exception as e:  # noqa: BLE001
            res["tox_error"] = str(e)[:120]
    hdeps += [d for d in (pp.get("tool", {}).get("uv", {}).get("dev-dependencies") or []) if isinstance(d, str)]
    if hdeps:
        step("hatch_tox_deps", [py, "-m", "pip", "install", "-q"] + sorted(set(hdeps)))
    try:
        ci = ci_info()
    except Exception as e:  # noqa: BLE001
        ci = dict(error=str(e)[:200], install_cmds=[], env={}, pytest_args=[])
    res["ci"] = ci
    if os.path.exists("/src/uv.lock") and not any(c.startswith("uv sync") for c in ci["install_cmds"]):
        ex = list(((pp.get("project") or {}).get("optional-dependencies") or {}).keys())
        w = [e for e in ex if re.fullmatch(r"(?i)(tests?|testing|dev|develop|development|test-?deps)", e)]
        lock = open("/src/uv.lock", encoding="utf8", errors="replace").read()
        skip = sorted(set(re.findall(r'(?m)^name = "((?:nvidia-[\w.-]+)|triton|pytorch-triton)"', lock)))
        step("uv_sync", [UV, "sync", "--frozen", "--inexact"] + [x for e in w for x in ("--extra", e)] +
             [x for n in skip for x in ("--no-install-package", n)], reserve=180)
    for c in ci["install_cmds"]:
        cmd = ci_cmd(c, py)
        if cmd and not re.search(r"nightly|--pre\b|--index-url|--extra-index-url|-i https?://", c):  # matrix-specific variants
            step("ci:" + c[:80], cmd, reserve=180)
    res["test_env"] = tenv
    for k, v in (ci.get("env") or {}).items():
        tenv.setdefault(k, v)
    json.dump(tenv, open("/opt/venv/n4_test_env.json", "w"))
    json.dump(dict(pytest_args=ci.get("pytest_args") or []), open("/opt/venv/n4_ci.json", "w"))
    cpu_fixup(py)
    step("pytest_pinned", [py, "-m", "pip", "install", "-q", "pytest"], 300)  # dc: pytest from the head date if absent
    step("tools", [py, "-m", "pip", "install", "-q", "pytest", "coverage==7.17.3"], 300, pin=False)
    # dc (infra fix 02:55): common pytest plugins if absent (pinned to the head date; pip leaves installed ones alone)
    step("test_plugins", [py, "-m", "pip", "install", "-q", "pytest-mock", "pytest-asyncio"], 300)
    fr = subprocess.run([py, "-m", "pip", "freeze"], capture_output=True, text=True)
    open("/out/freeze.txt", "w").write(fr.stdout)
    chk = subprocess.run([py, "-c", "import pytest, coverage; print(pytest.__version__)"], capture_output=True, text=True)
    res["pytest_ok"] = chk.returncode == 0
    any_ci = any(st["name"].startswith(("ci:", "uv_sync")) and st.get("rc") == 0 for st in res["steps"])
    res["status"] = "ok" if chk.returncode == 0 and (proj_rc in (0, None) or reqs or groups or any_ci) else \
        ("build_project_failed" if chk.returncode == 0 else "build_no_pytest")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        res["status"] = "build_error"; res["error"] = str(e)[:300]
    if os.path.exists("/opt/venv/bin/python") and res.get("status") in ("ok", "build_project_failed"):
        t = time.time()
        r = subprocess.run(["tar", "-cf", "/out/venv.tar", "-C", "/opt", "venv"], capture_output=True)
        res["tar_rc"] = r.returncode; res["tar_s"] = round(time.time() - t, 1)
        res["tar_bytes"] = os.path.getsize("/out/venv.tar") if os.path.exists("/out/venv.tar") else 0
        if r.returncode != 0:
            res["status"] = "build_export_failed"
    res["seconds"] = round(time.time() - T0)
    json.dump(res, open("/out/install.json", "w"), indent=1)
