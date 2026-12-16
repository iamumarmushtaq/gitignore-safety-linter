import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout

import gitignore_safety_linter as gsl

EX = os.path.join(os.path.dirname(__file__), "..", "examples", "leaky-repo")
GOOD = """.env
.env.*
!.env.example
*.pem
*.key
id_rsa
id_ed25519
*.p12
*.pfx
credentials.json
secrets.y*ml
.aws/
*.tfstate
*.tfstate.*
"""


def ignored(text, path, is_dir=False, nested=None):
    files = {"": text, **(nested or {})}
    return gsl.GitIgnore(files).is_ignored(path, is_dir)


def make_repo(d, files):
    for rel, text in files.items():
        full = os.path.join(d, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(text)


def quiet(argv):
    with redirect_stdout(io.StringIO()):
        return gsl.main(argv)


class SemanticsTests(unittest.TestCase):
    def test_anchoring_and_dir_only(self):
        self.assertTrue(ignored("*.pem", "a/b/c.pem"))
        self.assertTrue(ignored("/.env", ".env"))
        self.assertFalse(ignored("/.env", "app/.env"))
        self.assertFalse(ignored("logs/", "logs", is_dir=False))
        self.assertTrue(ignored("logs/", "logs/today.txt"))
        self.assertFalse(ignored("doc/*.txt", "doc/sub/a.txt"))

    def test_negation_last_match_and_parent_dirs(self):
        self.assertFalse(ignored("*.pem\n!keep.pem", "keep.pem"))
        self.assertTrue(ignored("!keep.pem\n*.pem", "keep.pem"))
        # a file inside an ignored folder can't be re-included
        self.assertTrue(ignored("build/\n!build/keep.txt", "build/keep.txt"))
        # deeper .gitignore files win
        self.assertFalse(ignored("*.pem", "sub/ca.pem", nested={"sub": "!ca.pem"}))

    def test_double_star_escapes_and_classes(self):
        self.assertTrue(ignored("**/secret", "a/b/secret"))
        self.assertTrue(ignored("a/**/b", "a/b"))
        self.assertTrue(ignored("a/**/b", "a/x/y/b"))
        self.assertTrue(ignored("abc/**", "abc/d/e"))
        self.assertTrue(ignored("\\#notes", "#notes"))
        self.assertTrue(ignored("\\!bang", "!bang"))
        self.assertTrue(ignored("file[0-9].txt", "file5.txt"))
        self.assertFalse(ignored("file[!0-9].txt", "file5.txt"))


class LintTests(unittest.TestCase):
    def test_example_repo(self):
        rep = gsl.lint(EX)
        status = {c["rule"]: c["status"] for c in rep["checks"]}
        self.assertEqual(status[".env"], "partial")
        self.assertEqual(status["credentials.json"], "missing")
        self.assertEqual(status["*.key"], "ok")
        codes = sorted(p["code"] for p in rep["problems"])
        self.assertEqual(codes, ["dangerous-negation", "exposed-file", "exposed-file", "exposed-file"])
        self.assertEqual(rep["stack"], ["node", "python"])

    def test_clean_repo_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            make_repo(d, {".gitignore": GOOD, "README.md": "hi\n"})
            self.assertEqual(quiet([d]), 0)
            make_repo(d, {".gitignore": "*.pem\n"})
            self.assertEqual(quiet([d]), 1)
            self.assertEqual(quiet([os.path.join(d, "nope")]), 2)

    def test_present_env_file_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            make_repo(d, {".gitignore": GOOD.replace(".env\n", "").replace(".env.*\n", ""),
                          ".env": "DEBUG=1\n", ".env.example": "DEBUG=\n"})
            rep = gsl.lint(d)
            exposed = [p["where"] for p in rep["problems"] if p["code"] == "exposed-file"]
            self.assertEqual(exposed, [".env"])

    def test_fix_write_makes_repo_clean(self):
        with tempfile.TemporaryDirectory() as d:
            make_repo(d, {".gitignore": "node_modules/", "app.py": "", "package.json": "{}"})
            self.assertEqual(quiet([d, "--fix", "--write"]), 1)
            self.assertEqual(quiet([d]), 0)
            with open(os.path.join(d, ".gitignore")) as fh:
                lines = fh.read().splitlines()
            self.assertEqual(lines[-1], "!.env.example")
            self.assertFalse(gsl.GitIgnore.from_tree(d).is_ignored(".env.example"))


if __name__ == "__main__":
    unittest.main()
