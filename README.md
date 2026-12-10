# AI code review assistant


**Live demo:** <https://abdomohamed911.github.io/ai-code-review-assistant/>

A personal project. It reviews a pull request diff: it splits the diff per file, works out what
kind of review each file needs, sends that file's patch to OpenAI or Anthropic, and gets the
findings back as JSON through a forced tool call. A set of regex security rules runs alongside
the model and both land in one report.

![The review page: a diff on the left, findings on the right](screenshots/demo.png)

**Try it:** <https://abdomohamed911.github.io/ai-code-review-assistant/> runs the 15 security
rules on a diff you paste, in the browser, with no API key. The model findings on that page are
a captured example from a real CLI run, labelled as such.

**Run it in three commands**, offline, no key needed:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
codereview --diff examples/01-sql-injection.diff --provider mock
```

`pytest` runs the 67 tests with no network and no key. Python 3.10 or newer.

## What it does

- Reads `git diff` output and keeps track of line numbers in the new file, so every annotation
  points at a real line.
- Sorts each changed file into a security, logic or style review and routes it to the provider
  the routing table assigns to that task.
- Asks the model for annotations through a forced tool call (`report_annotations`), validates
  each item, and drops malformed ones with a warning instead of failing the run.
- Runs 15 security rules over added lines and merges those findings with the model's, keeping
  the higher severity when both describe the same line.
- Splits a large file into several model calls at hunk boundaries.
- Prints text, Markdown or JSON, and can exit non-zero above a severity threshold.

## How it fits together

```
 diff ──► diff.py ──► security.py (rules)  ──┐
            │                                ├──► merge ──► report ──► text / markdown / json
            └──► router.py ──► providers ────┘
                 (classify)     openai.py
                                anthropic.py
                                mock.py (offline)
```

| Module | Job |
| --- | --- |
| `codereview/diff.py` | Turns a unified diff into files, hunks and lines with old and new line numbers. |
| `codereview/security.py` | 15 regex rules, scoped by language, run over added lines only. |
| `codereview/router.py` | Picks the task type, maps it to a provider, honours `--provider`, falls back when a key is missing. |
| `codereview/providers/` | One `review()` contract with an OpenAI implementation, an Anthropic implementation and an offline mock. |
| `codereview/reviewer.py` | The pipeline: skip rules, rule scan, classification, chunking, model calls, merge, sort. |
| `codereview/cli.py` | Flags, report rendering, exit codes. |

### Routing

`python -m codereview --show-routing` prints the table:

```
security   -> anthropic (security review goes to the long-instruction model, which holds the checklist and produces fewer missed classes of issue)
logic      -> openai (correctness review is high volume, so it goes to the cheaper fast model)
style      -> openai (cosmetic review is the cheapest job of all and never needs the larger model)
summary    -> anthropic (change summaries are written for humans and benefit from the stronger writer)
```

The router is a judgement call, not a load balancer. A missed security class costs more than a
slow review, so security goes to the model that follows a long checklist best. Correctness and
style review are high volume and go to the cheaper model. With one key set, everything falls
back to that provider and the report says which one ran.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env      # add OPENAI_API_KEY and/or ANTHROPIC_API_KEY

codereview --diff examples/01-sql-injection.diff
codereview --diff examples/02-auth-and-xss.diff --format markdown --out review.md --fail-on high
```

Without a key, `--provider mock` runs the whole pipeline offline with a small deterministic
provider. The rules are real either way; only the model annotations are mocked.

## Output from a real run

```
1 file(s) reviewed, 5 finding(s): high=5
  - api/reports.py (python) -> security review via mock/offline-mock-v1, +28/-1

api/reports.py:7 [HIGH] Credential-looking literal in source
    A credential-shaped value is hard-coded in the patch. Once committed it is in the history forever, and anyone with read access has it. Matched: `API_TOKEN = "s3cr3t-example-value-do-not-use"`
    fix: Read the value from the environment or a secret store and rotate the exposed value.
    source: rule:hardcoded-secret / category: security
api/reports.py:16 [HIGH] SQL statement built with an f-string
    User-controlled values interpolated into SQL allow injection. The database cannot tell the query from the data. Matched: `rows = conn.execute(f"SELECT id, title FROM reports WHERE owner = '{owner}'").fetchall()`
    fix: Use a parameterised query (cursor.execute(sql, params)) and pass values separately.
    source: rule:sql-f-string / category: security
api/reports.py:23 [HIGH] SQL statement built by concatenation
    Concatenating values into SQL allows injection. Matched: `query = "SELECT id, title FROM reports WHERE title LIKE '%" + term + "%'"`
    fix: Use a parameterised query, or a query builder that binds values.
    source: rule:sql-string-concat / category: security
api/reports.py:31 [HIGH] yaml.load without a safe loader
    The default YAML loader can construct arbitrary Python objects. Matched: `return yaml.load(handle.read())`
    fix: Use yaml.safe_load() or pass Loader=yaml.SafeLoader.
    source: rule:yaml-load-unsafe / category: security
api/reports.py:38 [HIGH] TLS certificate verification disabled
    Skipping verification makes every request on that connection interceptable. Matched: `verify=False,`
    fix: Remove the override and fix the certificate chain or CA bundle instead.
    source: rule:tls-verification-disabled / category: security
```

`examples/03-clean-refactor.diff` produces no findings. That case matters: a review tool that
cries wolf on a small refactor gets switched off.

## Tests

```
$ pytest
67 passed in 0.06s
```

Everything runs offline. The provider tests inject a stub client that returns a canned tool
call, so there is no network and no key. The suite covers diff parsing (new, deleted, binary
and no-newline files), every rule, routing and fallback, chunking, merging, malformed model
output and the CLI's exit codes.

## Rules

| Rule | Severity | Catches |
| --- | --- | --- |
| `hardcoded-secret` | high | Credential-shaped literals in source |
| `sql-f-string` | high | SQL built with an f-string |
| `sql-string-concat` | high | SQL built by concatenation |
| `sql-percent-format` | high | SQL formatted with `%` |
| `dynamic-execution` | high | `eval` / `exec` |
| `shell-true` | high | `subprocess(..., shell=True)` |
| `os-system` | high | `os.system` |
| `unsafe-deserialization` | high | `pickle.loads`, `marshal.loads` |
| `yaml-load-unsafe` | high | `yaml.load` without a safe loader |
| `weak-hash` | medium | MD5 / SHA-1 |
| `tls-verification-disabled` | high | `verify=False`, `rejectUnauthorized: false` |
| `jwt-none-algorithm` | critical | JWT accepted with `none` |
| `flask-debug` | medium | Debug mode in a server entry point |
| `xss-innerhtml` | medium | HTML assigned from a string |
| `assert-for-auth` | medium | Authorization enforced with `assert` |

The rules are regexes because they are predictable, explainable and free. They do not replace
the model, which is why both sources appear in the report with a label (`rule:sql-f-string`
next to `model:anthropic`).

## Pull request workflow

`.github/workflows/code-review.yml` runs on every pull request. It installs the package, runs
the tests, builds the diff with `git diff base...head`, reviews it, uploads the Markdown report
as an artifact and posts it as a PR comment with `gh pr comment`.

It runs with `--fail-on none`, so a review never blocks a merge by itself. Add `OPENAI_API_KEY`
and `ANTHROPIC_API_KEY` as repository secrets; with one key the router falls back to it, and
with none the workflow still passes because the rules alone produce a report.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `OPENAI_API_KEY` | none | Enables the OpenAI provider |
| `ANTHROPIC_API_KEY` | none | Enables the Anthropic provider |
| `CODEREVIEW_OPENAI_MODEL` | `gpt-4o-mini` | Model for logic and style review |
| `CODEREVIEW_ANTHROPIC_MODEL` | `claude-3-5-sonnet-20241022` | Model for security review |
| `CODEREVIEW_PROVIDER` | `auto` | Force `openai`, `anthropic` or `mock` |
| `CODEREVIEW_FAIL_ON` | `none` | Severity threshold for exit code 1 |
| `CODEREVIEW_MAX_PATCH_CHARS` | `6000` | Split a file above this patch size |
| `CODEREVIEW_MAX_FILES` | `40` | Stop after this many files |
| `CODEREVIEW_MAX_ANNOTATIONS` | `25` | Per-file annotation cap |

## Limits

- It reviews one file at a time. A changed signature with a stale caller is out of reach; that
  needs repository context in the prompt, which I have not built.
- The rules match text, not meaning. A string that only looks like SQL can trip
  `sql-string-concat`.
- It reviews a diff, not a snapshot of the repository, so there is no baseline.
- The mock provider is a test double and a demo aid, not a reviewer.

## Layout

```
ai-code-review-assistant/
  src/codereview/       the package
  tests/                67 tests, all offline
  examples/             three real diffs: injection, auth and XSS, clean refactor
  docs/                 the static demo behind the GitHub Pages link
  .github/workflows/    PR review workflow
```