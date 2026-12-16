"""gitignore-safety-linter: check that a repo's .gitignore really ignores secrets, keys and caches, using real gitignore rules."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass

__version__ = "0.1.0"

SKIP_DIRS = {".git", ".hg", ".svn"}


# ---------------------------------------------------------------- gitignore semantics
@dataclass
class Rule:
    source: str      # path of the .gitignore, relative to the repo root
    line: int
    text: str        # the line as written
    base: str        # directory the rule is relative to ("" for the root)
    negate: bool
    dir_only: bool
    regex: re.Pattern

    def matches(self, path: str, is_dir: bool) -> bool:
        if self.dir_only and not is_dir:
            return False
        if self.base:
            if not path.startswith(self.base + "/"):
                return False
            path = path[len(self.base) + 1:]
        return bool(self.regex.match(path))


def _translate(pat: str) -> str:
    """Translate one gitignore glob (no leading `!`, no trailing `/`) into a regex body."""
    out, i, n = [], 0, len(pat)
    while i < n:
        c = pat[i]
        if c == "\\" and i + 1 < n:
            out.append(re.escape(pat[i + 1]))
            i += 2
        elif pat.startswith("**", i):
            j = i
            while j < n and pat[j] == "*":
                j += 1
            starts = i == 0 or pat[i - 1] == "/"
            if starts and j == n:              # "**" or ".../**": everything below
                out.append(".+" if i else ".*")
            elif starts and pat[j] == "/":     # "**/" : zero or more directories
                out.append("(?:.*/)?")
                j += 1
            else:                              # "a**b" is just a "*"
                out.append("[^/]*")
            i = j
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "[":
            j = i + 1
            if j < n and pat[j] in "!^":
                j += 1
            if j < n and pat[j] == "]":
                j += 1
            while j < n and pat[j] != "]":
                j += 1
            if j >= n:
                out.append(re.escape(c))
                i += 1
            else:
                body = pat[i + 1:j]
                neg = body[:1] in ("!", "^")
                body = body[1:] if neg else body
                body = body.replace("\\", "\\\\")
                out.append(f"[^{body}/]" if neg else f"[{body}]")
                i = j + 1
        else:
            out.append(re.escape(c))
            i += 1
    return "".join(out)


def parse_gitignore(text: str, source: str = ".gitignore", base: str = "") -> list[Rule]:
    rules = []
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw
        while line.endswith(" ") and not line.endswith("\\ "):
            line = line[:-1]
        if not line or line.startswith("#"):
            continue
        negate = line.startswith("!")
        body = line[1:] if negate else line
        dir_only = body.endswith("/") and not body.endswith("\\/")
        body = body.rstrip("/") if dir_only else body
        if not body:
            continue
        anchored = "/" in body
        body = body[1:] if body.startswith("/") else body
        rx = _translate(body)
        rx = f"^{rx}$" if anchored else f"^(?:.*/)?{rx}$"
        rules.append(Rule(source, no, raw.strip(), base, negate, dir_only, re.compile(rx, re.S)))
    return rules


class GitIgnore:
    """All .gitignore files of a tree, applied with git's precedence: deeper files and later lines win,
    and nothing inside an ignored directory can be re-included."""

    def __init__(self, files: dict[str, str]):
        # files: {"" : root text, "sub/dir": text of sub/dir/.gitignore}
        self.by_dir = {d: parse_gitignore(t, f"{d}/.gitignore" if d else ".gitignore", d) for d, t in files.items()}

    @classmethod
    def from_tree(cls, root: str) -> "GitIgnore":
        files = {}
        for dirpath, dirs, names in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and d != "node_modules")
            if ".gitignore" in names:
                rel = os.path.relpath(dirpath, root).replace(os.sep, "/")
                with open(os.path.join(dirpath, ".gitignore"), encoding="utf-8", errors="replace") as fh:
                    files["" if rel == "." else rel] = fh.read()
        return cls(files)

    @property
    def rules(self) -> list[Rule]:
        return [r for d in sorted(self.by_dir, key=lambda d: (d.count("/") + bool(d), d)) for r in self.by_dir[d]]

    def _rules_for(self, path: str) -> list[Rule]:
        parts = path.split("/")[:-1]
        dirs = [""] + ["/".join(parts[:i + 1]) for i in range(len(parts))]
        return [r for d in dirs for r in self.by_dir.get(d, [])]

    def match(self, path: str, is_dir: bool = False) -> Rule | None:
        """The rule that decides `path` (last match wins), ignoring parent directories."""
        hit = None
        for r in self._rules_for(path):
            if r.matches(path, is_dir):
                hit = r
        return hit

    def is_ignored(self, path: str, is_dir: bool = False) -> bool:
        parts = path.strip("/").split("/")
        for i in range(1, len(parts)):
            r = self.match("/".join(parts[:i]), True)
            if r and not r.negate:
                return True
        r = self.match("/".join(parts), is_dir)
        return bool(r and not r.negate)


# ---------------------------------------------------------------- what a repo should ignore
# (label, probe paths, is_dir, suggested lines, why)
REQUIRED = [
    (".env", [".env", "services/api/.env"], False, [".env"], "environment file with real secrets"),
    (".env.local", [".env.local", "web/.env.local"], False, [".env.*", "!.env.example"], "per-machine env overrides"),
    (".env.*.local", [".env.development.local", ".env.production.local"], False, [".env.*", "!.env.example"], "framework env overrides"),
    ("*.pem", ["server.pem", "certs/server.pem"], False, ["*.pem"], "certificates and private keys"),
    ("*.key", ["server.key", "certs/tls.key"], False, ["*.key"], "private keys"),
    ("id_rsa", ["id_rsa", "deploy/id_rsa"], False, ["id_rsa"], "SSH private key"),
    ("id_ed25519", ["id_ed25519", "deploy/id_ed25519"], False, ["id_ed25519"], "SSH private key"),
    ("*.p12 / *.pfx", ["cert.p12", "cert.pfx"], False, ["*.p12", "*.pfx"], "key stores"),
    ("credentials.json", ["credentials.json", "config/credentials.json"], False, ["credentials.json"],
     "cloud service account credentials"),
    ("secrets.yaml", ["secrets.yaml", "secrets.yml"], False, ["secrets.y*ml"], "secret config"),
    (".aws/", [".aws"], True, [".aws/"], "AWS credentials folder"),
    ("terraform.tfstate*", ["terraform.tfstate", "infra/terraform.tfstate.backup"], False,
     ["*.tfstate", "*.tfstate.*"], "Terraform state holds plain-text secrets"),
]
RECOMMENDED = [
    (".npmrc", [".npmrc"], False, [".npmrc"], "can hold an npm auth token", None),
    ("*.sqlite / *.db", ["data.sqlite", "data.sqlite3", "app.db"], False, ["*.sqlite", "*.sqlite3", "*.db"],
     "local databases and dumps", None),
    (".DS_Store", [".DS_Store", "docs/.DS_Store"], False, [".DS_Store"], "macOS folder metadata", None),
    ("Thumbs.db", ["Thumbs.db"], False, ["Thumbs.db"], "Windows thumbnail cache", None),
    ("__pycache__/", ["__pycache__", "pkg/__pycache__"], True, ["__pycache__/"], "Python bytecode cache", "python"),
    (".venv/", [".venv"], True, [".venv/"], "Python virtual environment", "python"),
    ("node_modules/", ["node_modules", "web/node_modules"], True, ["node_modules/"], "npm packages", "node"),
    ("target/", ["target"], True, ["target/"], "Rust / Maven build output", "rust-java"),
]
TEMPLATES = (".env.example", ".env.sample", ".env.template")
SENSITIVE_FILE = re.compile(
    r"^(\.env(\..+)?|.+\.(pem|key|p12|pfx|tfstate)|.+\.tfstate\..+|id_(rsa|dsa|ecdsa|ed25519)|"
    r"credentials\.json|secrets\.ya?ml|credentials)$"
)
NEGATION_PROBES = [p for _, probes, is_dir, *_ in REQUIRED if not is_dir for p in probes]


def detect_stack(root: str) -> list[str]:
    found: set[str] = set()
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and d not in ("node_modules", ".venv", "venv", "target")]
        for n in names:
            if n.endswith(".py"):
                found.add("python")
            elif n == "package.json":
                found.add("node")
            elif n in ("Cargo.toml", "pom.xml", "build.gradle", "build.gradle.kts"):
                found.add("rust-java")
    return sorted(found)


def _check(gi: GitIgnore, probes: list[str], is_dir: bool) -> tuple[str, list[str]]:
    exposed = [p for p in probes if not gi.is_ignored(p, is_dir)]
    return ("ok" if not exposed else "missing" if len(exposed) == len(probes) else "partial"), exposed


def present_files(root: str) -> list[str]:
    out = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and d != "node_modules")
        rel = os.path.relpath(dirpath, root).replace(os.sep, "/")
        for n in sorted(names):
            path = n if rel == "." else f"{rel}/{n}"
            if n in TEMPLATES or n.endswith(".pub"):
                continue
            if SENSITIVE_FILE.match(n) and (n != "credentials" or "/.aws" in "/" + path):
                out.append(path)
    return out


def lint(root: str) -> dict:
    gi = GitIgnore.from_tree(root)
    stack = detect_stack(root)
    checks = []
    for label, probes, is_dir, fix, why in REQUIRED:
        status, exposed = _check(gi, probes, is_dir)
        checks.append({"rule": label, "level": "required", "status": status, "not_ignored": exposed,
                       "why": why, "fix": fix})
    for label, probes, is_dir, fix, why, needs in RECOMMENDED:
        if needs and needs not in stack:
            continue
        status, exposed = _check(gi, probes, is_dir)
        checks.append({"rule": label, "level": "recommended", "status": status, "not_ignored": exposed,
                       "why": why, "fix": fix})

    problems = []
    flagged: set[int] = set()
    for probe in NEGATION_PROBES:
        r = gi.match(probe)
        if r and r.negate and id(r) not in flagged:
            flagged.add(id(r))
            problems.append({"code": "dangerous-negation", "where": f"{r.source}:{r.line}",
                             "detail": f"'{r.text}' re-includes secret files such as {probe}"})
    for r in gi.rules:
        if not r.negate and r.regex.pattern in ("^(?:.*/)?[^/]*$", "^[^/]*$", "^(?:.*/)?.*$") and not r.base:
            if not any(x.negate for x in gi.rules):
                problems.append({"code": "ignore-everything", "where": f"{r.source}:{r.line}",
                                 "detail": f"'{r.text}' ignores every file and nothing re-includes the ones to keep"})
    if gi.is_ignored(".env.example"):
        problems.append({"code": "template-ignored", "where": ".env.example",
                         "detail": "the safe template is ignored too; add !.env.example so others know which vars to set"})
    for path in present_files(root):
        if not gi.is_ignored(path):
            problems.append({"code": "exposed-file", "where": path,
                             "detail": "is here and NOT ignored (if ever committed: git rm --cached, then rotate it)"})

    fix: list[str] = []
    for c in checks:
        if c["status"] != "ok":
            fix += [x for x in c["fix"] if not x.startswith("!")]
    if any(c["status"] != "ok" and "!.env.example" in c["fix"] for c in checks) or \
            any(p["code"] == "template-ignored" for p in problems):
        fix.append("!.env.example")
    fix = list(dict.fromkeys(fix))
    if fix and "!.env.example" in fix:
        fix.remove("!.env.example")
        fix.append("!.env.example")
    return {
        "root": root,
        "gitignore_files": {(f"{d}/.gitignore" if d else ".gitignore"): len(r) for d, r in sorted(gi.by_dir.items())},
        "stack": stack,
        "checks": checks,
        "problems": problems,
        "fix": fix,
    }


STATUS = {"ok": "ok     ", "missing": "MISSING", "partial": "PARTIAL"}


def render(rep: dict) -> str:
    files = rep["gitignore_files"]
    out = [f"{rep['root']}: " + (", ".join(f"{f} ({n} rules)" for f, n in files.items()) if files
                                 else "no .gitignore found")]
    out.append("Detected: " + (", ".join(rep["stack"]) if rep["stack"] else "no language files"))
    for level, title in (("required", "Required (secrets)"), ("recommended", "Recommended (caches, junk, local data)")):
        out.append(f"\n{title}")
        for c in (c for c in rep["checks"] if c["level"] == level):
            note = "" if c["status"] == "ok" else f"  {c['why']}"
            if c["status"] == "partial":
                note = "  not ignored: " + ", ".join(c["not_ignored"])
            out.append(f"  {STATUS[c['status']]}  {c['rule']:<20}{note}".rstrip())
    out.append("\nProblems")
    out += [f"  {p['code']:<19} {p['where']}: {p['detail']}" for p in rep["problems"]] or ["  none"]
    req = sum(1 for c in rep["checks"] if c["level"] == "required" and c["status"] != "ok")
    rec = sum(1 for c in rep["checks"] if c["level"] == "recommended" and c["status"] != "ok")
    out.append(f"\nSummary: {req} required and {rec} recommended rules not fully covered, {len(rep['problems'])} problems")
    if rep["fix"]:
        out.append("Run with --fix to print the lines to add, or --fix --write to append them.")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="gitignore-safety-linter", description=__doc__)
    p.add_argument("repo", nargs="?", default=".", help="repository folder (default: current folder)")
    p.add_argument("--fix", action="store_true", help="print the lines to append to the root .gitignore")
    p.add_argument("--write", action="store_true", help="with --fix, append them to the root .gitignore")
    p.add_argument("--json", action="store_true")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args(argv)
    if not os.path.isdir(a.repo):
        print(f"gitignore-safety-linter: {a.repo} is not a folder", file=sys.stderr)
        return 2
    if a.write and not a.fix:
        print("gitignore-safety-linter: --write only works together with --fix", file=sys.stderr)
        return 2
    try:
        rep = lint(a.repo)
    except OSError as exc:
        print(f"gitignore-safety-linter: {exc}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(rep, indent=2))
    elif a.fix:
        target = os.path.join(a.repo, ".gitignore")
        if not rep["fix"]:
            print(f"# {target} already covers everything checked")
        elif a.write:
            prefix = ""
            if os.path.exists(target):
                with open(target, encoding="utf-8", errors="replace") as fh:
                    old = fh.read()
                prefix = "" if not old or old.endswith("\n") else "\n"
            with open(target, "a", encoding="utf-8") as fh:
                fh.write(prefix + "\n# added by gitignore-safety-linter\n" + "\n".join(rep["fix"]) + "\n")
            print(f"Appended {len(rep['fix'])} lines to {target}")
        else:
            print(f"# Append to {target}:")
            print("\n".join(rep["fix"]))
    else:
        print(render(rep))
    missing = any(c["level"] == "required" and c["status"] != "ok" for c in rep["checks"])
    exposed = any(p["code"] in ("exposed-file", "dangerous-negation") for p in rep["problems"])
    return 1 if missing or exposed else 0


if __name__ == "__main__":
    raise SystemExit(main())
