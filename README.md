# gitignore-safety-linter

[![CI](https://github.com/iamumarmushtaq/gitignore-safety-linter/actions/workflows/ci.yml/badge.svg)](https://github.com/iamumarmushtaq/gitignore-safety-linter/actions/workflows/ci.yml) [![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/iamumarmushtaq/gitignore-safety-linter/badge)](https://scorecard.dev/viewer/?uri=github.com/iamumarmushtaq/gitignore-safety-linter) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white) ![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

**Check that a repo's .gitignore really ignores secrets, keys and caches, using real gitignore rules.**

Most .gitignore checks just grep for a line. This one evaluates every `.gitignore` in the tree the way git does (anchoring, trailing-slash folders, `**`, escapes, `!` negations, last match wins, deeper files win, no re-including inside an ignored folder) and then asks whether sample secret paths like `.env`, `certs/server.pem` or `deploy/id_ed25519` would actually be ignored. It also finds secret-looking files already sitting in the folder unignored, flags negations that re-include keys, and prints the exact lines to add.

## Run

No install and no third-party packages. Python 3.10 or newer:

```bash
python3 gitignore_safety_linter.py examples/leaky-repo
```

More ways to use it:

```bash
python3 gitignore_safety_linter.py                     # lint the current repo
python3 gitignore_safety_linter.py ~/code/my-app --json  # machine-readable report
python3 gitignore_safety_linter.py . --fix               # print the lines to append
python3 gitignore_safety_linter.py . --fix --write       # append them to .gitignore
```

Or install it as a command with `pip install git+https://github.com/iamumarmushtaq/gitignore-safety-linter` and run `gitignore-safety-linter`.

## Sample output

```console
$ python3 gitignore_safety_linter.py examples/leaky-repo
examples/leaky-repo: .gitignore (9 rules)
Detected: node, python

Required (secrets)
  PARTIAL  .env                  not ignored: services/api/.env
  ok       .env.local
  MISSING  .env.*.local          framework env overrides
  PARTIAL  *.pem                 not ignored: certs/server.pem
  ok       *.key
  ok       id_rsa
  MISSING  id_ed25519            SSH private key
  MISSING  *.p12 / *.pfx         key stores
  MISSING  credentials.json      cloud service account credentials
  PARTIAL  secrets.yaml          not ignored: secrets.yml
  MISSING  .aws/                 AWS credentials folder
  MISSING  terraform.tfstate*    Terraform state holds plain-text secrets

Recommended (caches, junk, local data)
  MISSING  .npmrc                can hold an npm auth token
  MISSING  *.sqlite / *.db       local databases and dumps
  MISSING  .DS_Store             macOS folder metadata
  MISSING  Thumbs.db             Windows thumbnail cache
  ok       __pycache__/
  MISSING  .venv/                Python virtual environment
  MISSING  node_modules/         npm packages

Problems
  dangerous-negation  .gitignore:14: '!certs/*.pem' re-includes secret files such as certs/server.pem
  exposed-file        config/credentials.json: is here and NOT ignored (if ever committed: git rm --cached, then rotate it)
  exposed-file        deploy/id_ed25519: is here and NOT ignored (if ever committed: git rm --cached, then rotate it)
  exposed-file        infra/terraform.tfstate: is here and NOT ignored (if ever committed: git rm --cached, then rotate it)

Summary: 9 required and 6 recommended rules not fully covered, 4 problems
Run with --fix to print the lines to add, or --fix --write to append them.
```

```console
$ python3 gitignore_safety_linter.py examples/leaky-repo --fix
# Append to examples/leaky-repo/.gitignore:
.env
.env.*
*.pem
id_ed25519
*.p12
*.pfx
credentials.json
secrets.y*ml
.aws/
*.tfstate
*.tfstate.*
.npmrc
*.sqlite
*.sqlite3
*.db
.DS_Store
Thumbs.db
.venv/
node_modules/
!.env.example
```

## What it checks

- Required: `.env`, `.env.local`, `.env.*.local`, `*.pem`, `*.key`, `id_rsa`, `id_ed25519`, `*.p12`/`*.pfx`, `credentials.json`, `secrets.yaml`, `.aws/`, `terraform.tfstate*`, each probed at the root and in a subfolder, so `/.env` shows as PARTIAL
- Recommended: `.npmrc`, local databases, `.DS_Store`, `Thumbs.db`, and caches for the stack it detects (`__pycache__/` and `.venv/` for Python, `node_modules/` for Node, `target/` for Rust or Maven)
- `dangerous-negation`: a `!` rule that wins for a secret path, like `!certs/*.pem`
- `exposed-file`: a secret-looking file in the folder that is not ignored
- `template-ignored`: `.env.example` is ignored too, so nobody can see which variables to set
- `ignore-everything`: a bare `*` with nothing re-included

## Exit codes

| Code | Meaning |
| :--- | :--- |
| `0` | Every required rule is covered and nothing is exposed |
| `1` | A required rule is missing or partial, a secret file is exposed, or a negation re-includes one |
| `2` | The folder does not exist, or a bad option |

## Scope

Reads `.gitignore` files and file names in a folder on your machine. It does not read file contents, run git, or send anything over the network. `--write` only appends to the root `.gitignore`. A `.gitignore` does nothing for files git already tracks: if one was committed, remove it with `git rm --cached` and rotate the secret.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

CI runs the tests on Python 3.10 to 3.13, and an OpenSSF Scorecard workflow checks the repo's supply-chain hygiene every week.

## How this was made

The initial scaffold was written with AI assistance. I reviewed the code, ran the tests and checked the sample output above by hand before publishing.

## License

[MIT](LICENSE) © 2026 Umar Mushtaq
