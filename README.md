# AI Code Review Assistant

**Personal project.** I built this to learn how far a review pipeline can get with structured
model output instead of free-form chat replies, and to have a review step that runs on its own
on every pull request.

It takes a unified diff, splits it per file, decides what kind of review each file needs, sends
that file's patch to the model that fits the job (OpenAI or Anthropic), and gets the findings
back as validated JSON through tool calling rather than prose. A set of deterministic security
rules runs alongside the model and is merged into the same report, so the obvious classes of
bug are caught even if the model has an off day.

## What it does

- Parses `git diff` output into files, hunks and line numbers, so every annotation points at a
  line in the new version of the file.
- Classifies each changed file as a security, logic or style review, then routes it to the
  provider the routing table assigns to that task.
- Asks the model for structured annotations through a forced tool call
  (`report_annotations`), validates each item, and drops anything malformed with a warning
  instead of failing the run.
- Runs 15 deterministic security rules over added lines and merges those findings with the
  model's, deduplicating by file/line/title and keeping the higher severity.
- Splits large files into several model calls at hunk boundaries.
- Prints a text, Markdown or JSON report and can fail the build above a severity threshold.

## Architecture

```
 diff ──► diff.py ──► security.py (rules)  ──┐
            │                                ├──► merge ──► ReviewReport ──► text / markdown / json
            └──► router.py ──► providers ────┘
                 (classify)     openai.py
                                anthropic.py
                                mock.py (offline)
```

| Module | Responsibility |
| --- | --- |
| `codereview/diff.py` | Parses unified diffs into `FileDiff`/`Hunk`/`Line`, tracks old and new line numbers, detects language from the extension. |
| `codereview/security.py` | 15 compiled regex rules, scoped by language, run over added lines only. |
| `codereview/router.py` | `classify()` picks the task type; `Router` maps task to provider, honours `--provider`, and falls back when a key is missing. |
| `codereview/providers/` | One contract (`review(ReviewRequest) -> ProviderResponse`) with an OpenAI implementation, an Anthropic implementation and a deterministic offline mock. |
| `codereview/reviewer.py` | The pipeline: skip rules, rule scan, classification, chunking, model calls, merge, sort. |
| `codereview/cli.py` | Argument parsing, report rendering, exit codes. |

### Routing

`python -m codereview --show-routing` prints the live table:

```
security   -> anthropic (security review goes to the long-instruction model, which holds the checklist and produces fewer missed classes of issue)
logic      -> openai (correctness review is high volume, so it goes to the cheaper fast model)
style      -> openai (cosmetic review is the cheapest job of all and never needs the larger model)
summary    -> anthropic (change summaries are written for humans and benefit from the stronger writer)
```

The router is not a load balancer. It encodes a judgement: security review is where a missed
class of issue costs the most, so it goes to the model that follows a long checklist most
reliably; correctness and style review are high volume and go to the cheaper, faster model.
If only one API key is present, everything falls back to that provider and the report says
which provider actually ran.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env      # add OPENAI_API_KEY and/or ANTHROPIC_API_KEY

# review the bundled example diffs
codereview --diff examples/01-sql-injection.diff
codereview --diff examples/02-auth-and-xss.diff --format markdown --out review.md --fail-on high
```

No API key yet? `--provider mock` runs the whole pipeline offline with a tiny deterministic
provider, so you can see the report format without spending tokens. The security rules are real
either way; only the model annotations are mocked.

## Real terminal output

Run against `examples/01-sql-injection.diff` with the offline provider:

```
$ codereview --diff examples/01-sql-injection.diff --provider mock --format text
1 file(s) reviewed, 4 finding(s): high=4
  - api/reports.py (python) -> security review via mock/offline-mock-v1, +28/-1

api/reports.py:7 [HIGH] Credential-looking literal in source
    A credential-shaped value is hard-coded in the patch. Once committed it is in the history forever, and anyone with read access has it. Matched: `API_TOKEN = "s3cr3t-example-value-do-not-use"`
    fix: Read the value from the environment or a secret store and rotate the exposed value.
    source: rule:hardcoded-secret / category: security
api/reports.py:16 [HIGH] SQL statement built with an f-string
    User-controlled values interpolated into SQL allow injection. The database cannot tell the query from the data. Matched: `rows = conn.execute(f"SELECT id, title FROM reports WHERE owner = '{owner}'").fetchall()`
    fix: Use a parameterised query (cursor.execute(sql, params)) and pass values separately.
    source: rule:sql-f-string / category: security
api/reports.py:31 [HIGH] yaml.load without a safe loader
    The default YAML loader can construct arbitrary Python objects. Matched: `return yaml.load(handle.read())`
    fix: Use yaml.safe_load() or pass Loader=yaml.SafeLoader.
    source: rule:yaml-load-unsafe / category: security
api/reports.py:38 [HIGH] TLS certificate verification disabled
    Skipping verification makes every request on that connection interceptable. Matched: `verify=False,`
    fix: Remove the override and fix the certificate chain or CA bundle instead.
    source: rule:tls-verification-disabled / category: security
```

Against `examples/02-auth-and-xss.diff` with `--fail-on high` (exit code 1, because the JWT
rule is critical):

```
$ codereview --diff examples/02-auth-and-xss.diff --provider mock --format text --fail-on high
1 file(s) reviewed, 3 finding(s): medium=1, high=1, critical=1
  - web/src/auth/session.ts (typescript) -> security review via mock/offline-mock-v1, +8/-1

web/src/auth/session.ts:6 [CRITICAL] JWT accepted with the none algorithm
    With 'none' allowed, an attacker forges tokens by dropping the signature. Matched: `algorithms: ["none"],`
    fix: Pin an explicit algorithm list, for example algorithms=['RS256'], and reject 'none'.
    source: rule:jwt-none-algorithm / category: security
web/src/auth/session.ts:14 [HIGH] TLS certificate verification disabled
    Skipping verification makes every request on that connection interceptable. Matched: `export const internalAgent = new https.Agent({ rejectUnauthorized: false });`
    fix: Remove the override and fix the certificate chain or CA bundle instead.
    source: rule:tls-verification-disabled / category: security
web/src/auth/session.ts:11 [MEDIUM] HTML assigned from a string
    Assigning HTML bypasses escaping, so any interpolated value can inject markup or script. Matched: `el.innerHTML = `<h2>${name}</h2>`;`
    fix: Use textContent, or render through the framework's escaping and sanitise explicitly.
    source: rule:xss-innerhtml / category: security
echo "exit=$?"
exit=1
```

`examples/03-clean-refactor.diff` produces no findings, which is the case I care about most:
a review tool that cries wolf on a small refactor gets switched off.

## Tests

```
$ pytest
...................................................................      [100%]
```

Everything runs offline: the provider tests inject a stub client that returns a canned tool call,
so no network and no API key is needed. The suite covers diff parsing (including new, deleted,
binary and no-newline files), every security rule, routing and fallback, chunking, merging,
malformed model output, and the CLI's exit codes.

## Security rules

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

Rules are regex-based on purpose: they are predictable, explainable and free. They are not a
substitute for the model, which is why both sources land in one report with the source labelled
(`rule:sql-f-string` versus `model:anthropic`).

## GitHub Actions

`.github/workflows/code-review.yml` runs on every pull request: it installs the package, runs
the test suite, builds the PR diff with `git diff base...head`, reviews it, uploads the Markdown
report as an artifact, and posts it as a PR comment with `gh pr comment`.

It runs with `--fail-on none` so a review never blocks a merge by itself. Set the two API keys
as repository secrets (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`); with one key the router falls back
to that provider, and with neither the workflow still passes because the security rules alone
produce a report.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `OPENAI_API_KEY` | – | Enables the OpenAI provider |
| `ANTHROPIC_API_KEY` | – | Enables the Anthropic provider |
| `CODEREVIEW_OPENAI_MODEL` | `gpt-4o-mini` | Model for logic and style review |
| `CODEREVIEW_ANTHROPIC_MODEL` | `claude-3-5-sonnet-20241022` | Model for security review |
| `CODEREVIEW_PROVIDER` | `auto` | Force `openai`, `anthropic` or `mock` |
| `CODEREVIEW_FAIL_ON` | `none` | Severity threshold for exit code 1 |
| `CODEREVIEW_MAX_PATCH_CHARS` | `6000` | Split a file above this patch size |
| `CODEREVIEW_MAX_FILES` | `40` | Stop after this many files |
| `CODEREVIEW_MAX_ANNOTATIONS` | `25` | Per-file annotation cap |

## What it does not do

- It reviews one file at a time. Cross-file problems (a changed signature with a stale caller)
  are out of reach; that needs repository context in the prompt, which I have not built.
- The rules are regexes, so they match text, not semantics. A string that merely looks like SQL
  can trip `sql-string-concat`.
- There is no baseline: it reviews a diff, not a repository snapshot.
- The mock provider is a demo and a test double, not a review tool.

## Layout

```
ai-code-review-assistant/
  src/codereview/          package (diff, security, router, reviewer, cli, providers/)
  tests/                   67 tests, all offline
  examples/                three real diffs: injection, auth/XSS, clean refactor
  .github/workflows/       PR review workflow
  pyproject.toml
```
