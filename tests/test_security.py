import pytest

from codereview.diff import parse_unified_diff
from codereview.security import RULES, scan_file


def scan(snippet: str, path: str = "sample.py"):
    diff = (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        "@@ -1,0 +1,1 @@\n"
        f"+{snippet}\n"
    )
    files = parse_unified_diff(diff)
    return scan_file(files[0])


def rule_ids(annotations):
    return {annotation.source.split(":", 1)[1] for annotation in annotations}


@pytest.mark.parametrize(
    "snippet,path,expected",
    [
        ('API_TOKEN = "s3cr3t-example-value-do-not-use"', "sample.py", "hardcoded-secret"),
        ('rows = conn.execute(f"SELECT id FROM t WHERE owner = \'{owner}\'")', "sample.py", "sql-f-string"),
        ('query = "SELECT id FROM t WHERE id = " + value', "sample.py", "sql-string-concat"),
        ('cursor.execute("SELECT * FROM t WHERE id = %s" % user_id)', "sample.py", "sql-percent-format"),
        ("result = eval(expression)", "sample.py", "dynamic-execution"),
        ("subprocess.run(cmd, shell=True)", "sample.py", "shell-true"),
        ('os.system("rm -rf " + path)', "sample.py", "os-system"),
        ("data = pickle.loads(payload)", "sample.py", "unsafe-deserialization"),
        ("config = yaml.load(text)", "sample.py", "yaml-load-unsafe"),
        ("digest = hashlib.md5(payload).hexdigest()", "sample.py", "weak-hash"),
        ("requests.get(url, verify=False)", "sample.py", "tls-verification-disabled"),
        ('jwt.verify(token, key, algorithms=["none"])', "auth.ts", "jwt-none-algorithm"),
        ('app.run(host="0.0.0.0", debug=True)', "sample.py", "flask-debug"),
        ("el.innerHTML = html", "view.ts", "xss-innerhtml"),
        ("assert user.is_admin", "sample.py", "assert-for-auth"),
    ],
)
def test_each_rule_fires(snippet, path, expected):
    assert expected in rule_ids(scan(snippet, path))


def test_clean_line_produces_nothing():
    assert scan('total = sum(row["amount"] for row in rows)') == []


def test_language_scoping_skips_python_rules_in_typescript():
    findings = scan('os.system("rm -rf " + path)', path="view.ts")
    assert "os-system" not in rule_ids(findings)


def test_only_added_lines_are_scanned():
    diff = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        ' password = "hunter2hunter2"\n'
        "-old = 1\n"
        "+new = 2\n"
    )
    files = parse_unified_diff(diff)
    assert scan_file(files[0]) == []


def test_severity_and_source_are_set():
    findings = scan("data = pickle.loads(payload)")
    assert findings[0].severity == "high"
    assert findings[0].category == "security"
    assert findings[0].line == 1
    assert findings[0].source == "rule:unsafe-deserialization"


def test_rule_ids_are_unique():
    ids = [rule.id for rule in RULES]
    assert len(ids) == len(set(ids))
