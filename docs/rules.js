/* Browser port of the 15 rules in src/codereview/security.py.
 * Same ids, titles and severities, so the demo output matches the CLI. */

const RULES = [
  { id: "hardcoded-secret", title: "Credential-looking literal in source", severity: "high", category: "security",
    pattern: /(?<![A-Za-z0-9])(api[_-]?key|apikey|secret[_-]?key|secret|access[_-]?key|auth[_-]?token|token|password|passwd|private[_-]?key)(?![A-Za-z0-9])\s*[:=]\s*["'][^"'\s]{8,}["']/i,
    detail: "A credential-shaped value is hard-coded in the patch. Once committed it is in the history, and anyone with read access has it.",
    fix: "Read the value from the environment or a secret store and rotate the exposed value." },
  { id: "sql-f-string", title: "SQL statement built with an f-string", severity: "high", category: "security", languages: ["python"],
    pattern: /\bf(["'])[^\n]*?\b(select|insert|update|delete)\b[^\n]*?\{/i,
    detail: "User-controlled values interpolated into SQL allow injection. The database cannot tell the query from the data.",
    fix: "Use a parameterised query and pass values separately." },
  { id: "sql-string-concat", title: "SQL statement built by concatenation", severity: "high", category: "security", languages: ["python", "javascript", "typescript"],
    pattern: /["'][^\n]*?\b(select|insert|update|delete)\b[^\n]*?["']\s*\+/i,
    detail: "Concatenating values into SQL allows injection.",
    fix: "Use a parameterised query, or a builder that binds values." },
  { id: "sql-percent-format", title: "SQL statement formatted with the % operator", severity: "high", category: "security", languages: ["python"],
    pattern: /["'][^\n]*?\b(select|insert|update|delete)\b[^\n]*?%s[^\n]*?["']\s*%/i,
    detail: "The % operator substitutes before the driver sees the query, so values can change its shape.",
    fix: "Pass parameters to the driver instead." },
  { id: "dynamic-execution", title: "eval/exec on a value", severity: "high", category: "security", languages: ["python", "javascript", "typescript"],
    pattern: /\b(eval|exec)\s*\(/,
    detail: "Executing a string as code turns any injection into remote code execution.",
    fix: "Use an explicit dispatch table or a safe parser for literals." },
  { id: "shell-true", title: "Subprocess started with shell=True", severity: "high", category: "security", languages: ["python"],
    pattern: /\bshell\s*=\s*True/i,
    detail: "With a shell in the middle, an argument containing a metacharacter becomes another command.",
    fix: "Pass an argument list and leave shell=False." },
  { id: "os-system", title: "os.system with an interpolated command", severity: "high", category: "security", languages: ["python"],
    pattern: /\bos\.system\s*\(/,
    detail: "os.system always runs through a shell, so any interpolation is command injection.",
    fix: "Use subprocess.run([...], check=True) with an argument list." },
  { id: "unsafe-deserialization", title: "Unsafe deserialization of untrusted data", severity: "high", category: "security", languages: ["python"],
    pattern: /\b(pickle\.loads?|cPickle\.loads?|marshal\.loads)\s*\(/,
    detail: "Unpickling attacker-influenced bytes executes arbitrary code during loading.",
    fix: "Use a data format such as JSON, or sign the payload and verify it." },
  { id: "yaml-load-unsafe", title: "yaml.load without a safe loader", severity: "high", category: "security", languages: ["python"],
    pattern: /\byaml\.load\s*\((?![^)]*Loader)/,
    detail: "The default YAML loader can construct arbitrary Python objects.",
    fix: "Use yaml.safe_load() or pass Loader=yaml.SafeLoader." },
  { id: "weak-hash", title: "MD5/SHA-1 used for hashing", severity: "medium", category: "security", languages: ["python", "javascript", "typescript"],
    pattern: /(\bhashlib\.(md5|sha1)\s*\(|createHash\s*\(\s*["'](md5|sha1)["'])/i,
    detail: "MD5 and SHA-1 are broken for collision resistance and too fast for password storage.",
    fix: "Use SHA-256 for integrity, and argon2 or bcrypt for passwords." },
  { id: "tls-verification-disabled", title: "TLS certificate verification disabled", severity: "high", category: "security",
    pattern: /(\bverify\s*=\s*False|rejectUnauthorized\s*:\s*false|InsecureSkipVerify\s*:\s*true)/i,
    detail: "Skipping verification makes every request on that connection interceptable.",
    fix: "Remove the override and fix the certificate chain." },
  { id: "jwt-none-algorithm", title: "JWT accepted with the none algorithm", severity: "critical", category: "security",
    pattern: /(algorithms?\s*[=:]\s*\[?\s*["']none["']|\balg\s*[=:]\s*["']none["'])/i,
    detail: "With none allowed, an attacker forges tokens by dropping the signature.",
    fix: "Pin an explicit algorithm list, for example algorithms=['RS256']." },
  { id: "flask-debug", title: "Debug mode enabled in a server entry point", severity: "medium", category: "security", languages: ["python"],
    pattern: /\.run\s*\([^)]*debug\s*=\s*True/i,
    detail: "Debug mode exposes an interactive traceback console to anyone who can reach the port.",
    fix: "Keep debug off in anything reachable and drive it from an env var." },
  { id: "xss-innerhtml", title: "HTML assigned from a string", severity: "medium", category: "security", languages: ["javascript", "typescript"],
    pattern: /(\.innerHTML\s*=|dangerouslySetInnerHTML)/,
    detail: "Assigning HTML bypasses escaping, so any interpolated value can inject markup or script.",
    fix: "Use textContent, or render through the framework's escaping." },
  { id: "assert-for-auth", title: "Authorization enforced with assert", severity: "medium", category: "security", languages: ["python"],
    pattern: /\bassert\s+[^\n]*(is_admin|is_authenticated|has_permission|role\s*==)/i,
    detail: "assert statements disappear under python -O, which silently removes the check.",
    fix: "Raise an explicit exception or return 403 instead of asserting." },
];

const LANGUAGE_BY_EXT = {
  py: "python", pyi: "python", ts: "typescript", tsx: "typescript", js: "javascript",
  jsx: "javascript", mjs: "javascript", go: "go", java: "java", rb: "ruby", rs: "rust",
  php: "php", cs: "csharp", sql: "sql", sh: "shell",
};

function languageFor(path) {
  const ext = (path.split(".").pop() || "").toLowerCase();
  return LANGUAGE_BY_EXT[ext] || "text";
}

/* Parses a unified diff into { path, language, added: [{ line, text }] }. */
function parseDiff(text) {
  const files = [];
  let current = null;
  let newLine = 0;
  let remainingNew = 0;

  for (const raw of text.split("\n")) {
    if (raw.startsWith("diff --git ")) {
      const match = raw.match(/^diff --git a\/(.+?) b\/(.+)$/);
      current = { path: match ? match[2] : raw.split(" ").pop(), language: "text", added: [] };
      current.language = languageFor(current.path);
      files.push(current);
      continue;
    }
    if (!current) continue;
    const hunk = raw.match(/^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@/);
    if (hunk) {
      newLine = Number(hunk[1]);
      remainingNew = hunk[2] === undefined ? 1 : Number(hunk[2]);
      continue;
    }
    if (raw.startsWith("+++") || raw.startsWith("---") || raw.startsWith("index ")) continue;
    if (raw.startsWith("+")) {
      current.added.push({ line: newLine, text: raw.slice(1) });
      newLine += 1;
      remainingNew -= 1;
    } else if (raw.startsWith("-")) {
      // removed lines do not advance the new-file counter
    } else {
      newLine += 1;
      remainingNew -= 1;
    }
  }
  return files.filter((file) => file.added.length > 0);
}

function scan(files) {
  const findings = [];
  for (const file of files) {
    for (const added of file.added) {
      if (!added.text.trim()) continue;
      for (const rule of RULES) {
        if (rule.languages && !rule.languages.includes(file.language)) continue;
        if (!rule.pattern.test(added.text)) continue;
        findings.push({
          file: file.path,
          line: added.line,
          severity: rule.severity,
          category: rule.category,
          title: rule.title,
          detail: rule.detail,
          fix: rule.fix,
          source: "rule:" + rule.id,
        });
      }
    }
  }
  return findings;
}

window.DiffReview = { RULES, parseDiff, scan, languageFor };
