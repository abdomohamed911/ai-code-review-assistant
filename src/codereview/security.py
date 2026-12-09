"""Deterministic security rules.

The model catches intent and context; these rules catch patterns that are
objectively wrong no matter what the surrounding code looks like. They run on
added lines only, so a review reports the risk a patch introduces rather than
everything already in the file. Rule findings are merged with the model's
annotations and are tagged `rule:<id>` so the two sources stay distinguishable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from codereview.annotations import Annotation
from codereview.diff import FileDiff


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: str
    category: str
    pattern: re.Pattern[str]
    message: str
    suggestion: str
    languages: frozenset[str] | None = None


def _rule(
    rule_id: str,
    title: str,
    severity: str,
    category: str,
    pattern: str,
    message: str,
    suggestion: str,
    languages: set[str] | None = None,
) -> Rule:
    return Rule(
        id=rule_id,
        title=title,
        severity=severity,
        category=category,
        pattern=re.compile(pattern, re.VERBOSE),
        message=message,
        suggestion=suggestion,
        languages=frozenset(languages) if languages else None,
    )


PYTHON = {"python"}
JS_TS = {"javascript", "typescript"}
PY_JS = {"python", "javascript", "typescript"}

RULES: tuple[Rule, ...] = (
    _rule(
        "hardcoded-secret",
        "Credential-looking literal in source",
        "high",
        "security",
        r"""(?ix)
        (?<![A-Za-z0-9]) (api[_-]?key | apikey | secret[_-]?key | secret | access[_-]?key
            | auth[_-]?token | token | password | passwd | private[_-]?key) (?![A-Za-z0-9])
        \s* [:=] \s*
        ["'] [^"'\s]{8,} ["']
        """,
        "A credential-shaped value is hard-coded in the patch. Once committed it is in the "
        "history forever, and anyone with read access has it.",
        "Read the value from the environment or a secret store and rotate the exposed value.",
    ),
    _rule(
        "sql-f-string",
        "SQL statement built with an f-string",
        "high",
        "security",
        r"""(?ix) \bf (["']) [^\n]*? \b (select|insert|update|delete) \b [^\n]*? \{ """,
        "User-controlled values interpolated into SQL allow injection. The database cannot "
        "tell the query from the data.",
        "Use a parameterised query (cursor.execute(sql, params)) and pass values separately.",
        PYTHON,
    ),
    _rule(
        "sql-string-concat",
        "SQL statement built by concatenation",
        "high",
        "security",
        r"""(?ix) ["'] [^\n]*? \b (select|insert|update|delete) \b [^\n]*? ["'] \s* \+ """,
        "Concatenating values into SQL allows injection.",
        "Use a parameterised query, or a query builder that binds values.",
        PY_JS,
    ),
    _rule(
        "sql-percent-format",
        "SQL statement formatted with the % operator",
        "high",
        "security",
        r"""(?ix) ["'] [^"']* \b (select|insert|update|delete) \b [^"']* %s [^"']* ["'] \s* % """,
        "The % operator substitutes before the driver sees the query, so values can change its shape.",
        "Pass parameters to the driver instead: cursor.execute(sql, (value,)).",
        PYTHON,
    ),
    _rule(
        "dynamic-execution",
        "eval/exec on a value",
        "high",
        "security",
        r""" \b (eval|exec) \s* \( """,
        "Executing a string as code turns any injection into remote code execution.",
        "Replace it with an explicit dispatch table, json.loads, or ast.literal_eval for literals.",
        PY_JS,
    ),
    _rule(
        "shell-true",
        "Subprocess started with shell=True",
        "high",
        "security",
        r""" (?ix) \b shell \s* = \s* True """,
        "With a shell in the middle, an argument containing a metacharacter becomes another command.",
        "Pass an argument list and leave shell=False, or use shlex.quote on every value.",
        PYTHON,
    ),
    _rule(
        "os-system",
        "os.system with an interpolated command",
        "high",
        "security",
        r""" \b os\.system \s* \( """,
        "os.system always runs through a shell, so any interpolation is command injection.",
        "Use subprocess.run([...], check=True) with an argument list.",
        PYTHON,
    ),
    _rule(
        "unsafe-deserialization",
        "Unsafe deserialization of untrusted data",
        "high",
        "security",
        r""" \b (pickle\.loads?|cPickle\.loads?|marshal\.loads) \s* \( """,
        "Unpickling attacker-influenced bytes executes arbitrary code during loading.",
        "Use a data format such as JSON, or sign the payload and verify before loading.",
        PYTHON,
    ),
    _rule(
        "yaml-load-unsafe",
        "yaml.load without a safe loader",
        "high",
        "security",
        r""" \b yaml\.load \s* \( (?! [^)]* Loader ) """,
        "The default YAML loader can construct arbitrary Python objects.",
        "Use yaml.safe_load() or pass Loader=yaml.SafeLoader.",
        PYTHON,
    ),
    _rule(
        "weak-hash",
        "MD5/SHA-1 used for hashing",
        "medium",
        "security",
        r""" (?ix) ( \b hashlib\. (md5|sha1) \s* \( | createHash \s* \( \s* ["'] (md5|sha1) ["'] ) """,
        "MD5 and SHA-1 are broken for collision resistance and too fast for password storage.",
        "Use hashlib.sha256 for integrity, and argon2/bcrypt/scrypt for passwords.",
        PY_JS,
    ),
    _rule(
        "tls-verification-disabled",
        "TLS certificate verification disabled",
        "high",
        "security",
        r""" (?ix) ( \b verify \s* = \s* False | rejectUnauthorized \s* : \s* false | InsecureSkipVerify \s* : \s* true ) """,
        "Skipping verification makes every request on that connection interceptable.",
        "Remove the override and fix the certificate chain or CA bundle instead.",
    ),
    _rule(
        "jwt-none-algorithm",
        "JWT accepted with the none algorithm",
        "critical",
        "security",
        r""" (?ix) ( algorithms? \s* [=:] \s* \[? \s* ["'] none ["'] | \b alg \s* [=:] \s* ["'] none ["'] ) """,
        "With 'none' allowed, an attacker forges tokens by dropping the signature.",
        "Pin an explicit algorithm list, for example algorithms=['RS256'], and reject 'none'.",
    ),
    _rule(
        "flask-debug",
        "Debug mode enabled in a server entry point",
        "medium",
        "security",
        r""" (?ix) \.run \s* \( [^)]* debug \s* = \s* True """,
        "Debug mode exposes an interactive traceback console to anyone who can reach the port.",
        "Keep debug off in anything reachable, and drive it from an env var set only locally.",
        PYTHON,
    ),
    _rule(
        "xss-innerhtml",
        "HTML assigned from a string",
        "medium",
        "security",
        r""" ( \.innerHTML \s* = | dangerouslySetInnerHTML ) """,
        "Assigning HTML bypasses escaping, so any interpolated value can inject markup or script.",
        "Use textContent, or render through the framework's escaping and sanitise explicitly.",
        JS_TS,
    ),
    _rule(
        "assert-for-auth",
        "Authorization enforced with assert",
        "medium",
        "security",
        r""" (?ix) \b assert \s+ [^\n]* (is_admin|is_authenticated|has_permission|role \s* == ) """,
        "assert statements disappear under python -O, which silently removes the check.",
        "Raise an explicit exception (or return 403) instead of asserting on authorization.",
        PYTHON,
    ),
)


def rules_for_language(language: str) -> list[Rule]:
    return [rule for rule in RULES if rule.languages is None or language in rule.languages]


def scan_file(file_diff: FileDiff) -> list[Annotation]:
    """Run every applicable rule over the added lines of one file."""
    findings: list[Annotation] = []
    seen: set[tuple[str, int | None, str]] = set()
    language = file_diff.language
    applicable = rules_for_language(language)
    for line in file_diff.added_lines:
        text = line.text
        if not text.strip():
            continue
        for rule in applicable:
            if not rule.pattern.search(text):
                continue
            key = (file_diff.path, line.new_lineno, rule.id)
            if key in seen:
                continue
            seen.add(key)
            excerpt = text.strip()
            if len(excerpt) > 160:
                excerpt = excerpt[:157] + "..."
            findings.append(
                Annotation(
                    file=file_diff.path,
                    line=line.new_lineno,
                    severity=rule.severity,
                    category=rule.category,
                    title=rule.title,
                    detail=f"{rule.message} Matched: `{excerpt}`",
                    suggestion=rule.suggestion,
                    source=f"rule:{rule.id}",
                )
            )
    return findings
