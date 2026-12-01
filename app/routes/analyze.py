"""Static analysis endpoint (no AI, no database)."""

from fastapi import APIRouter

from app.schemas.review import AnalyzeResponse, CodeRequest, RuleInfo, summarize
from app.services.static_analyzer import RULES, analyze_code

router = APIRouter(tags=["Analysis"])


@router.post("/analyze", response_model=AnalyzeResponse)
def analyze(request: CodeRequest) -> AnalyzeResponse:
    issues = analyze_code(request.code)
    return AnalyzeResponse(issues=issues, summary=summarize(issues))


@router.get("/rules", response_model=list[RuleInfo])
def list_rules() -> list[RuleInfo]:
    """Every rule the static analyzer can report."""
    return [RuleInfo(rule=name, severity=sev, category=cat, description=desc)
            for name, (sev, cat, desc) in RULES.items()]
