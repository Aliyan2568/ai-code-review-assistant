"""Tests for '# noqa' suppression of static analyzer issues."""
from unittest.mock import patch

from app.schemas.review import Issue
from app.services.static_analyzer import analyze_code, find_suppressions


def rules(code):
    return [i.rule for i in analyze_code(code)]


def test_bare_noqa_silences_every_rule_on_the_line():
    assert rules('x = eval("1")  # noqa\n') == []


def test_noqa_with_rule_silences_only_that_rule():
    code = 'import subprocess\nsubprocess.run(eval("x"), shell=True)  # noqa: shell-true\n'
    assert rules(code) == ["eval-usage"]


def test_noqa_with_several_rules_and_any_case():
    code = 'import subprocess\nsubprocess.run(eval("x"), shell=True)  # NOQA: Eval-Usage , shell-true\n'
    assert rules(code) == []


def test_noqa_only_affects_its_own_line():
    code = 'a = eval("1")  # noqa\nb = eval("2")\n'
    assert [i.line for i in analyze_code(code)] == [2]


def test_other_tools_codes_do_not_silence_our_rules():
    assert rules('x = eval("1")  # noqa: F401\n') == ["eval-usage"]


def test_noqa_inside_a_string_is_ignored():
    assert rules('x = eval("# noqa")\n') == ["eval-usage"]


def test_find_suppressions():
    code = "a = 1  # noqa\nb = 2\nc = 3  # noqa: eval-usage,exec-usage\n"
    assert find_suppressions(code) == {1: None, 3: {"eval-usage", "exec-usage"}}


def test_ai_issues_are_suppressed_too(client):
    ai_issue = Issue(line=1, severity="low", category="style", rule="naming", message="bad name", source="ai")
    with patch("app.routes.review.ai_reviewer.review_with_ai", return_value=("ok", [ai_issue])):
        body = client.post("/review", json={"code": "X = 1  # noqa: naming\n"}).json()
    assert body["issues"] == []
