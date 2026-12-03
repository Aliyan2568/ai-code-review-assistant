import pytest
from app.services.static_analyzer import analyze_code

def rules(code: str) -> list[str]:
    return [issue.rule for issue in analyze_code(code)]


def test_clean_code_has_no_issues():
    assert analyze_code("def add(a, b):\n    return a + b\n") == []


def test_syntax_error_is_reported():
    issues = analyze_code("def broken(:\n    pass\n")
    assert len(issues) == 1
    assert issues[0].rule == "syntax-error"
    assert issues[0].severity == "high"


def test_bare_except():
    assert rules("try:\n    x = 1\nexcept:\n    pass\n") == ["bare-except"]


def test_specific_except_is_fine():
    assert rules("try:\n    x = 1\nexcept ValueError:\n    pass\n") == []


@pytest.mark.parametrize("default", ["[]", "{}", "{1}"])
def test_mutable_default(default):
    assert rules(f"def f(x={default}):\n    return x\n") == ["mutable-default"]


def test_mutable_kwonly_default_in_async_function():
    assert rules("async def f(*, x=[]):\n    return x\n") == ["mutable-default"]


@pytest.mark.parametrize("call", ["eval", "exec"])
def test_eval_and_exec(call):
    assert rules(f"{call}(user_input)\n") == [f"{call}-usage"]


def test_shell_true():
    assert rules("import subprocess\nsubprocess.run(cmd, shell=True)\n") == ["shell-true"]


def test_none_comparison():
    assert rules("if x == None:\n    pass\n") == ["none-comparison"]


def test_hardcoded_secret():
    issues = analyze_code('API_KEY = "abc123"\n')
    assert [i.rule for i in issues] == ["hardcoded-secret"]
    assert issues[0].line == 1


def test_empty_secret_string_not_flagged():
    assert rules('password = ""\n') == []


def test_issues_sorted_by_line():
    code = "x = eval('1')\ntry:\n    pass\nexcept:\n    pass\n"
    assert [i.line for i in analyze_code(code)] == [1, 4]


def test_analyze_endpoint(client):
    response = client.post("/analyze", json={"code": "x = eval('1')\n"})
    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == {"total": 1, "high": 1, "medium": 0, "low": 0}
    assert body["issues"][0]["rule"] == "eval-usage"


def test_analyze_endpoint_rejects_empty_code(client):
    response = client.post("/analyze", json={"code": ""})
    assert response.status_code == 422


@pytest.mark.parametrize("call", ["pickle.load(f)", "pickle.loads(data)", "yaml.load(text)"])
def test_unsafe_deserialization(call):
    assert rules(f"{call}\n") == ["unsafe-deserialization"]


@pytest.mark.parametrize("call", ["yaml.safe_load(text)", "yaml.load(text, Loader=yaml.SafeLoader)", "json.loads(s)"])
def test_safe_deserialization_is_fine(call):
    assert rules(f"{call}\n") == []


@pytest.mark.parametrize("call", ["hashlib.md5(data)", "hashlib.sha1(data)", "hashlib.new('MD5')"])
def test_weak_hash(call):
    assert rules(f"{call}\n") == ["weak-hash"]


@pytest.mark.parametrize("call", ["hashlib.sha256(data)", "hashlib.new('sha256')"])
def test_strong_hash_is_fine(call):
    assert rules(f"{call}\n") == []


@pytest.mark.parametrize("call", ["requests.get(url)", "requests.post(url, json=body)"])
def test_request_without_timeout(call):
    assert rules(f"{call}\n") == ["request-without-timeout"]


def test_request_with_timeout_is_fine():
    assert rules("requests.get(url, timeout=5)\n") == []


@pytest.mark.parametrize("call", ["system", "popen"])
def test_os_system(call):
    assert rules(f"import os\nos.{call}('ls ' + path)\n") == ["os-system"]


def test_subprocess_list_args_is_fine():
    assert rules("import subprocess\nsubprocess.run(['ls', path])\n") == []


@pytest.mark.parametrize("exc", ["Exception", "BaseException"])
def test_swallowed_exception(exc):
    assert rules(f"try:\n    x = 1\nexcept {exc}:\n    pass\n") == ["swallowed-exception"]


def test_broad_except_that_handles_error_is_fine():
    assert rules("try:\n    x = 1\nexcept Exception as e:\n    log(e)\n") == []


def test_wildcard_import():
    assert rules("from os.path import *\n") == ["wildcard-import"]


def test_explicit_import_is_fine():
    assert rules("from os.path import join\n") == []


@pytest.mark.parametrize("call", ["breakpoint()", "import pdb\npdb.set_trace()", "import ipdb\nipdb.set_trace()"])
def test_debugger_call(call):
    assert rules(f"{call}\n") == ["debugger-call"]


def test_ssl_verify_disabled():
    assert rules("import requests\nrequests.get(u, timeout=5, verify=False)\n") == ["ssl-verify-disabled"]
    assert rules("import requests\nrequests.get(u, timeout=5, verify=True)\n") == []


def test_insecure_tempfile():
    assert rules("import tempfile\ntempfile.mktemp()\n") == ["insecure-tempfile"]
    assert rules("import tempfile\ntempfile.mkstemp()\n") == []


ALL_RULES_SAMPLE = """
from os.path import *
import os, pickle, hashlib, requests, subprocess, tempfile
API_KEY = "abc"
def f(x=[]):
    try:
        eval(x); exec(x)
    except:
        pass
    try:
        pass
    except Exception:
        pass
    subprocess.run(x, shell=True); os.system(x); pickle.loads(x)
    hashlib.md5(x); requests.get(x, verify=False); breakpoint()
    tempfile.mktemp()
    return x == None
"""


def test_every_reported_rule_is_registered():
    from app.services.static_analyzer import RULES

    found = set(rules(ALL_RULES_SAMPLE)) | {"syntax-error"}
    assert found == set(RULES)
    for issue in analyze_code(ALL_RULES_SAMPLE):
        assert (issue.severity, issue.category) == RULES[issue.rule][:2]


def test_rules_endpoint(client):
    body = client.get("/rules").json()
    names = [r["rule"] for r in body]
    assert "os-system" in names and "syntax-error" in names
    assert set(body[0]) == {"rule", "severity", "category", "description"}
