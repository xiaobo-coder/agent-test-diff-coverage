"""Public-git access (no credentials, no code execution).

Per repository: fetch the commit graph (tree:0) of the default branch and refs/pull/<N>/head, resolve base/head per PR,
then fetch base/head commits (depth 1, blob:none); blobs needed for a diff arrive in one batch via `git diff` prefetch.
"""
import os, re, subprocess, time

ENV_BASE = dict(PATH="/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin", GIT_CONFIG_NOSYSTEM="1",
                GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="/bin/false", LC_ALL="C")
GITC = ["git", "-c", "core.hooksPath=/dev/null", "-c", "credential.helper=", "-c", "protocol.file.allow=never",
        "-c", "core.quotePath=false", "-c", "diff.renames=true", "-c", "core.fsmonitor=false"]


class Git:
    def __init__(self, home):
        os.makedirs(home, exist_ok=True)
        self.env = dict(ENV_BASE, HOME=home)

    def run(self, cwd, *args, timeout=900, check=True, text=True, inp=None):
        r = subprocess.run(GITC + list(args), cwd=cwd, env=self.env, capture_output=True, timeout=timeout, text=text,
                           errors="replace" if text else None, input=inp)
        if check and r.returncode != 0:
            raise RuntimeError(f"git {' '.join(args[:3])}: {(r.stderr if text else r.stderr.decode('utf8', 'replace')).strip()[:300]}")
        return r.stdout

    def prepare_repo(self, rdir, full, prs):
        """prs: list of dicts with number, created_at, first_sha, last_sha. Returns (meta, plan)."""
        meta = dict(full_name=full)
        if not os.path.exists(os.path.join(rdir, ".git")):
            os.makedirs(rdir, exist_ok=True); self.run(rdir, "init", "-q")
            self.run(rdir, "remote", "add", "origin", f"https://github.com/{full}.git")
        head_line = self.run(rdir, "ls-remote", "--symref", "origin", "HEAD", timeout=120).split("\n")[0]
        default = head_line.split("refs/heads/")[1].split("\t")[0]
        meta["default_branch"] = default
        specs = [f"+refs/heads/{default}:refs/remotes/origin/{default}"] + \
                [f"+refs/pull/{p['number']}/head:refs/pr/{p['number']}" for p in prs]
        tf = time.time()
        for i in range(0, len(specs), 40):
            r = subprocess.run(GITC + ["fetch", "-q", "--filter=tree:0", "origin"] + specs[i:i + 40], cwd=rdir, env=self.env,
                               capture_output=True, text=True, timeout=1800)
            if r.returncode != 0:
                for s in specs[i:i + 40]:
                    subprocess.run(GITC + ["fetch", "-q", "--filter=tree:0", "origin", s], cwd=rdir, env=self.env,
                                   capture_output=True, text=True, timeout=1800)
        meta["fetch_commits_s"] = round(time.time() - tf)
        plan = []
        for p in prs:
            rec = dict(p)
            try:
                head = self.run(rdir, "rev-parse", "--verify", "-q", f"refs/pr/{p['number']}^{{commit}}").strip()
            except Exception:  # noqa: BLE001
                rec["status"] = "head_ref_missing"; plan.append(rec); continue
            if p.get("last_sha"):
                ok = subprocess.run(GITC + ["cat-file", "-e", p["last_sha"] + "^{commit}"], cwd=rdir, env=self.env,
                                    capture_output=True).returncode == 0
                rec["aidev_last_sha_reachable"] = ok
                if ok and p["last_sha"] != head:
                    rec["head_ref_differs_from_aidev"] = True; head = p["last_sha"]
            at = self.run(rdir, "rev-list", "-1", "--first-parent", f"--before={p['created_at']}",
                          f"refs/remotes/origin/{default}", check=False).strip()
            base = self.run(rdir, "merge-base", at, head, check=False).strip() if at else ""
            rec["base_method"] = "merge_base_at_creation"
            if not base and p.get("first_sha"):
                base = self.run(rdir, "rev-parse", "-q", "--verify", p["first_sha"] + "^1", check=False).strip()
                rec["base_method"] = "first_commit_parent"
            if not base or base == head:
                rec["status"] = "base_unresolved"; plan.append(rec); continue
            rec.update(base=base, head=head, status="planned"); plan.append(rec)
        shas = sorted({x for r in plan if r["status"] == "planned" for x in (r["base"], r["head"])})
        tf = time.time()
        for i in range(0, len(shas), 40):
            self.run(rdir, "fetch", "-q", "--refetch", "--depth=1", "--filter=blob:none", "origin", *shas[i:i + 40],
                     timeout=3600, check=False)
        meta["fetch_trees_s"] = round(time.time() - tf)
        return meta, plan

    def changed_py(self, rdir, base, head):
        """[(status, old_path, new_path)] for .py files, rename-aware."""
        out = self.run(rdir, "diff", "--name-status", "-M", "--no-color", base, head, "--", "*.py", timeout=900)
        res = []
        for line in out.split("\n"):
            if not line.strip():
                continue
            parts = line.split("\t")
            st = parts[0][0]
            if st == "R" or st == "C":
                res.append((st, parts[1], parts[2]))
            elif st == "A":
                res.append(("A", None, parts[1]))
            elif st == "D":
                res.append(("D", parts[1], None))
            else:
                res.append((st, parts[1], parts[1]))
        return res

    def versions(self, rdir, base, head, items):
        """items: [(status, old_path, new_path)] -> {new_path or old_path: (old_text|None, new_text|None)}.
        One full-context diff per batch: both versions are reconstructed from it (git prefetches missing blobs in batch)."""
        res = {}
        paths = sorted({p for _, a, b in items for p in (a, b) if p})
        for i in range(0, len(paths), 200):
            chunk = paths[i:i + 200]
            d = self.run(rdir, "diff", "-M", "-U100000000", "--no-color", "--no-ext-diff", "--text", base, head, "--", *chunk,
                         timeout=1800)
            res.update(parse_full_diff(d))
        out = {}
        for st, a, b in items:
            key = (a, b)
            v = res.get(key)
            if v is None and st in ("R", "C"):
                # pure rename (100 % similar): no hunks; content unchanged
                v = ("<same>", "<same>")
            out[key] = v
        return out

    def show(self, rdir, sha, path):
        return self.run(rdir, "show", f"{sha}:{path}", timeout=600)

    def archive(self, rdir, sha, dest, timeout=3600):
        """Full tree of sha into dest (fetches all blobs of that commit)."""
        os.makedirs(dest, exist_ok=True)
        self.run(rdir, "fetch", "-q", "--depth=1", "origin", sha, timeout=timeout, check=False)
        p1 = subprocess.Popen(GITC + ["archive", "--format=tar", sha], cwd=rdir, env=self.env, stdout=subprocess.PIPE)
        p2 = subprocess.run(["tar", "-x", "-C", dest, "--no-same-owner", "--no-same-permissions"], stdin=p1.stdout,
                            capture_output=True, timeout=timeout)
        p1.wait(timeout=timeout)
        if p1.returncode != 0 or p2.returncode != 0:
            raise RuntimeError(f"archive failed {p1.returncode} {p2.stderr[:200]}")

    def diff_new_lines(self, rdir, base, head, paths):
        """{new_path: set(changed/added line numbers in head)} for given paths."""
        d = self.run(rdir, "diff", "-M", "--unified=0", "--no-color", base, head, "--", *paths, timeout=1800)
        out, cur, nl = {}, None, 0
        for line in d.split("\n"):
            if line.startswith("+++ "):
                cur = line[6:] if line.startswith("+++ b/") else None
                if cur: out.setdefault(cur, set())
            elif line.startswith("@@") and cur:
                m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
                start, cnt = int(m.group(1)), int(m.group(2) or 1)
                out[cur].update(range(start, start + cnt))
        return out


def parse_full_diff(d):
    """Parse `git diff -U<huge>` output into {(old_path, new_path): (old_text, new_text)}."""
    res = {}
    blocks = re.split(r"(?m)^diff --git ", d)
    for b in blocks[1:]:
        lines = b.split("\n")
        old = new = None
        is_new = is_del = False
        i = 1
        while i < len(lines) and not lines[i].startswith("@@"):
            l = lines[i]
            if l.startswith("--- "):
                old = None if l == "--- /dev/null" else l[6:] if l.startswith("--- a/") else l[4:]
            elif l.startswith("+++ "):
                new = None if l == "+++ /dev/null" else l[6:] if l.startswith("+++ b/") else l[4:]
            elif l.startswith("new file mode"):
                is_new = True
            elif l.startswith("deleted file mode"):
                is_del = True
            elif l.startswith("rename from "):
                old = l[len("rename from "):]
            elif l.startswith("rename to "):
                new = l[len("rename to "):]
            elif l.startswith("Binary files"):
                break
            i += 1
        if i >= len(lines):
            continue
        o, n = [], []
        last = None
        for l in lines[i:]:
            if l.startswith("@@"):
                continue
            if l.startswith("\\"):
                # "\ No newline at end of file" applies to the previous line's side
                if last == "-": o[-1] += "\x00"
                elif last == "+": n[-1] += "\x00"
                else:
                    o[-1] += "\x00"; n[-1] += "\x00"
                continue
            if not l:
                continue
            s, t = l[0], l[1:]
            if s == " ":
                o.append(t); n.append(t)
            elif s == "-":
                o.append(t)
            elif s == "+":
                n.append(t)
            last = s
        def join(xs):
            txt = "\n".join(xs) + "\n"
            return txt.replace("\x00\n", "")
        res[(None if is_new else old, None if is_del else new)] = (None if is_new else join(o), None if is_del else join(n))
    return res
