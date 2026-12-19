"""Rule-based static analyzer: parses Python code with ast (never runs it) and reports issues.

Add new rules to the RULES registry so GET /rules lists them.
"""

import ast
import io
import re
import tokenize

from app.schemas.review import Issue

SECRET_NAME = re.compile(r"(password|passwd|secret|api_?key|token)", re.IGNORECASE)
DANGEROUS_CALLS = {"eval", "exec"}
WEAK_HASHES = {"md5", "sha1"}
NOQA = re.compile(r"#\s*noqa\b(?::\s*(?P<rules>[\w\-]+(?:\s*,\s*[\w\-]+)*))?", re.IGNORECASE)
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "request"}

# rule -> (severity, category, description); served by GET /rules.
RULES: dict[str, tuple[str, str, str]] = {
    "syntax-error": ("high", "syntax", "Code that cannot be parsed"),
    "bare-except": ("medium", "bug", "'except:' with no exception type"),
    "swallowed-exception": ("medium", "bug", "'except Exception: pass' that silently hides errors"),
    "mutable-default": ("medium", "bug", "List/dict/set used as a default argument"),
    "eval-usage": ("high", "security", "Call to eval()"),
    "exec-usage": ("high", "security", "Call to exec()"),
    "shell-true": ("high", "security", "subprocess call with shell=True"),
    "os-system": ("high", "security", "os.system() / os.popen() shell commands"),
    "unsafe-deserialization": ("high", "security", "pickle.load(s) or yaml.load without a Loader"),
    "weak-hash": ("medium", "security", "hashlib MD5 or SHA-1"),
    "insecure-tempfile": ("medium", "security", "tempfile.mktemp(), which is open to race conditions"),
    "request-without-timeout": ("medium", "bug", "requests call with no timeout"),
    "ssl-verify-disabled": ("high", "security", "verify=False turns off TLS certificate checks"),
    "debugger-call": ("medium", "bug", "Leftover breakpoint() / pdb.set_trace()"),
    "wildcard-import": ("low", "style", "'from module import *'"),
    "none-comparison": ("low", "style", "'== None' / '!= None' instead of 'is'"),
    "hardcoded-secret": ("high", "security", "String literal assigned to a password/secret/key/token name"),
}


class _Visitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.issues: list[Issue] = []

    def _add(self, node: ast.AST, severity, category, rule, message) -> None:
        self.issues.append(
            Issue(line=getattr(node, "lineno", None), severity=severity, category=category, rule=rule, message=message)
        )

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is None:
            self._add(node, "medium", "bug", "bare-except",
                      "Bare 'except:' also catches KeyboardInterrupt and SystemExit; catch a specific exception.")
        elif self._is_broad(node.type) and all(isinstance(stmt, ast.Pass) for stmt in node.body):
            self._add(node, "medium", "bug", "swallowed-exception",
                      "Catching Exception and doing nothing hides real errors; handle it, log it, or narrow the type.")
        self.generic_visit(node)

    @staticmethod
    def _is_broad(exc_type: ast.expr) -> bool:
        return isinstance(exc_type, ast.Name) and exc_type.id in {"Exception", "BaseException"}

    def _check_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for default in node.args.defaults + [d for d in node.args.kw_defaults if d is not None]:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self._add(default, "medium", "bug", "mutable-default",
                          f"Function '{node.name}' uses a mutable default argument; it is shared between calls. "
                          "Use None and create the value inside the function.")

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._check_defaults(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._check_defaults(node)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id in DANGEROUS_CALLS:
            self._add(node, "high", "security", f"{node.func.id}-usage",
                      f"'{node.func.id}()' can execute arbitrary code; avoid it on untrusted input.")
        for kw in node.keywords:
            if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                self._add(node, "high", "security", "shell-true",
                          "shell=True enables shell injection; pass a list of arguments instead.")
            if kw.arg == "verify" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                self._add(node, "high", "security", "ssl-verify-disabled",
                          "verify=False disables TLS certificate checks and allows man-in-the-middle attacks.")
        self._check_os_system(node)
        self._check_tempfile(node)
        self._check_debugger(node)
        self._check_deserialization(node)
        self._check_weak_hash(node)
        self._check_request_timeout(node)
        self.generic_visit(node)

    def _check_os_system(self, node: ast.Call) -> None:
        func = node.func
        if (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
                and func.value.id == "os" and func.attr in {"system", "popen"}):
            self._add(node, "high", "security", "os-system",
                      f"os.{func.attr}() runs a shell command and is open to injection; "
                      "use subprocess.run with a list of arguments.")

    def _check_tempfile(self, node: ast.Call) -> None:
        func = node.func
        if (isinstance(func, ast.Attribute) and func.attr == "mktemp"
                and isinstance(func.value, ast.Name) and func.value.id == "tempfile"):
            self._add(node, "medium", "security", "insecure-tempfile",
                      "tempfile.mktemp() returns a name another process can grab first; "
                      "use tempfile.mkstemp() or NamedTemporaryFile instead.")

    def _check_debugger(self, node: ast.Call) -> None:
        func = node.func
        is_breakpoint = isinstance(func, ast.Name) and func.id == "breakpoint"
        is_set_trace = (isinstance(func, ast.Attribute) and func.attr == "set_trace"
                        and isinstance(func.value, ast.Name) and func.value.id in {"pdb", "ipdb"})
        if is_breakpoint or is_set_trace:
            self._add(node, "medium", "bug", "debugger-call",
                      "Debugger call left in the code will pause execution; remove it before shipping.")

    def _check_weak_hash(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "hashlib":
            algo = func.attr
            if algo == "new" and node.args and isinstance(node.args[0], ast.Constant):
                algo = str(node.args[0].value).lower()
            if algo in WEAK_HASHES:
                self._add(node, "medium", "security", "weak-hash",
                          f"{algo.upper()} is broken for security use; use hashlib.sha256 (or bcrypt/argon2 for passwords).")

    def _check_request_timeout(self, node: ast.Call) -> None:
        func = node.func
        if (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
                and func.value.id == "requests" and func.attr in HTTP_METHODS
                and not any(kw.arg == "timeout" for kw in node.keywords)):
            self._add(node, "medium", "bug", "request-without-timeout",
                      f"requests.{func.attr}() has no timeout and can hang forever; pass timeout=<seconds>.")

    def _check_deserialization(self, node: ast.Call) -> None:
        func = node.func
        if not (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)):
            return
        module, method = func.value.id, func.attr
        if module == "pickle" and method in {"load", "loads"}:
            self._add(node, "high", "security", "unsafe-deserialization",
                      "pickle can execute arbitrary code when loading untrusted data; use json instead.")
        elif module == "yaml" and method == "load" and not any(kw.arg == "Loader" for kw in node.keywords):
            self._add(node, "high", "security", "unsafe-deserialization",
                      "yaml.load without a Loader is unsafe; use yaml.safe_load instead.")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if any(alias.name == "*" for alias in node.names):
            self._add(node, "low", "style", "wildcard-import",
                      f"'from {node.module or '.'} import *' hides where names come from; import them explicitly.")
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        for op, comparator in zip(node.ops, node.comparators):
            if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(comparator, ast.Constant) and comparator.value is None:
                self._add(node, "low", "style", "none-comparison",
                          "Compare to None with 'is' / 'is not' instead of '==' / '!='.")
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str) and node.value.value:
            for target in node.targets:
                name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)
                if name and SECRET_NAME.search(name):
                    self._add(node, "high", "security", "hardcoded-secret",
                              f"'{name}' looks like a hardcoded secret; load it from an environment variable.")
        self.generic_visit(node)


def analyze_code(code: str) -> list[Issue]:
    """Return the issues found in `code`, sorted by line number."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [Issue(line=exc.lineno, severity="high", category="syntax", rule="syntax-error",
                      message=f"Syntax error: {exc.msg}")]

    visitor = _Visitor()
    visitor.visit(tree)
    return sorted(apply_suppressions(visitor.issues, code), key=lambda i: (i.line or 0, i.rule))


def find_suppressions(code: str) -> dict[int, set[str] | None]:
    """Map line number -> rules silenced by a `# noqa` comment on that line.

    `# noqa` alone silences every rule (value None); `# noqa: eval-usage, shell-true`
    silences only those rules. Only real comments count, not text inside strings.
    """
    found: dict[int, set[str] | None] = {}
    try:
        for token in tokenize.generate_tokens(io.StringIO(code).readline):
            if token.type != tokenize.COMMENT:
                continue
            match = NOQA.search(token.string)
            if not match:
                continue
            rules = match.group("rules")
            found[token.start[0]] = {r.strip().lower() for r in rules.split(",")} if rules else None
    except (tokenize.TokenError, SyntaxError):
        pass  # keep what was found before the error
    return found


def apply_suppressions(issues: list[Issue], code: str) -> list[Issue]:
    """Drop issues silenced by `# noqa` comments. Issues without a line are kept."""
    suppressed = find_suppressions(code)
    if not suppressed:
        return issues
    kept = []
    for issue in issues:
        if issue.line in suppressed:
            rules = suppressed[issue.line]
            if rules is None or issue.rule.lower() in rules:
                continue
        kept.append(issue)
    return kept
