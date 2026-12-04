"""Review endpoints: run a full review (static + AI) and browse saved reviews.

If the AI step is disabled or fails, the static results are still returned.
If saving to the database fails, the review is still returned with id=null.
"""

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import PlainTextResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_db
from app.rate_limit import rate_limit
from app.schemas.review import (
    MAX_CODE_LENGTH,
    CodeRequest,
    DiffFileReview,
    DiffRequest,
    DiffReviewResponse,
    PullRequestReviewRequest,
    PullRequestReviewResponse,
    ReviewDetail,
    ReviewListItem,
    ReviewResponse,
    ReviewStats,
    Severity,
    summarize,
)
from app.services import ai_reviewer, github_client, review_store
from app.services.diff_parser import parse_diff
from app.services.report import review_to_markdown
from app.services.static_analyzer import analyze_code, apply_suppressions
from app.utils.logger import get_logger

router = APIRouter(tags=["Review"])
logger = get_logger(__name__)


def run_review(code: str, filename: str | None, db: Session, only_lines: set[int] | None = None) -> ReviewResponse:
    """Static + AI review of `code`, saved to history.

    With `only_lines`, issues on other lines are dropped (used for diff reviews);
    issues without a line number are kept.
    """
    static_issues = analyze_code(code)
    issues = list(static_issues)
    ai_summary = None

    if static_issues and static_issues[0].rule == "syntax-error":
        ai_status = "failed"
        ai_summary = "AI review skipped: fix the syntax error first."
    else:
        try:
            ai_summary, ai_issues = ai_reviewer.review_with_ai(code, static_issues)
            issues += apply_suppressions(ai_issues, code)
            ai_status = "ok"
        except ai_reviewer.AIReviewDisabled:
            ai_status = "disabled"
        except ai_reviewer.AIReviewError:
            ai_status = "failed"

    if only_lines is not None:
        issues = [i for i in issues if i.line is None or i.line in only_lines]
    issues.sort(key=lambda i: (i.line or 0, i.rule))
    summary = summarize(issues)

    review_id = None
    try:
        saved = review_store.save_review(
            db, code=code, filename=filename, issues=issues,
            summary=summary, ai_status=ai_status, ai_summary=ai_summary,
        )
        review_id = saved.id
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("Could not save review: %s", exc)

    return ReviewResponse(id=review_id, issues=issues, summary=summary, ai_status=ai_status, ai_summary=ai_summary)


@router.post("/review", response_model=ReviewResponse, dependencies=[Depends(rate_limit)])
def review(request: CodeRequest, db: Session = Depends(get_db)) -> ReviewResponse:
    return run_review(request.code, request.filename, db)


@router.post("/review/file", response_model=ReviewResponse, dependencies=[Depends(rate_limit)])
def review_file(file: UploadFile = File(..., description="A .py file"), db: Session = Depends(get_db)) -> ReviewResponse:
    filename = (file.filename or "").strip()
    if not filename.lower().endswith(".py"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only .py files are supported")

    raw = file.file.read(MAX_CODE_LENGTH * 4 + 1)  # UTF-8 is at most 4 bytes per character
    try:
        code = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File must be UTF-8 encoded text")

    if not code.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File is empty")
    if len(code) > MAX_CODE_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File is larger than {MAX_CODE_LENGTH} characters",
        )

    return run_review(code, filename[:255], db)


def review_diff_files(diff: str, contents: dict[str, str], db: Session) -> DiffReviewResponse:
    """Review every changed .py file in `diff`, reporting only issues on added lines.

    A file's full new content comes from `contents`, or is rebuilt from the diff
    for newly created files. Files without content are listed in `skipped`.
    """
    reviewed: list[DiffFileReview] = []
    skipped: list[str] = []
    for file_diff in parse_diff(diff):
        if file_diff.is_deleted or not file_diff.path.endswith(".py") or not file_diff.added_lines:
            continue
        code = contents.get(file_diff.path) or file_diff.new_content
        if not code or not code.strip() or len(code) > MAX_CODE_LENGTH:
            skipped.append(file_diff.path)
            continue
        result = run_review(code, file_diff.path[-255:], db, only_lines=file_diff.added_lines)
        reviewed.append(DiffFileReview(filename=file_diff.path, changed_lines=sorted(file_diff.added_lines), review=result))
    return DiffReviewResponse(files=reviewed, skipped=skipped)


@router.post("/review/diff", response_model=DiffReviewResponse, dependencies=[Depends(rate_limit)])
def review_diff(request: DiffRequest, db: Session = Depends(get_db)) -> DiffReviewResponse:
    """Review a unified diff. Pass the new version of modified files in `files`
    (path -> content); new files are rebuilt from the diff itself."""
    if not parse_diff(request.diff):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No file changes found in diff")
    return review_diff_files(request.diff, request.files, db)


@router.post("/review/pr", response_model=PullRequestReviewResponse, dependencies=[Depends(rate_limit)])
def review_pull_request(request: PullRequestReviewRequest, db: Session = Depends(get_db)) -> PullRequestReviewResponse:
    """Review the changed lines of a GitHub pull request."""
    try:
        changes = github_client.fetch_pull_request(request.url)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except github_client.GitHubNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except github_client.GitHubError as exc:
        logger.warning("GitHub fetch failed for %s: %s", request.url, exc)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))

    result = review_diff_files(changes.diff, changes.files, db)
    return PullRequestReviewResponse(url=request.url, title=changes.title, files=result.files, skipped=result.skipped)


@router.get("/reviews", response_model=list[ReviewListItem])
def list_reviews(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    filename: str | None = Query(None, max_length=255, description="Case-insensitive substring match"),
    min_severity: Severity | None = Query(None, description="Only reviews with at least one issue this severe"),
    db: Session = Depends(get_db),
) -> list[ReviewListItem]:
    rows = review_store.list_reviews(db, limit, offset, filename=filename, min_severity=min_severity)
    return [ReviewListItem.from_model(r) for r in rows]


# Declared before /reviews/{review_id} so "stats" is not parsed as an id.
@router.get("/reviews/stats", response_model=ReviewStats)
def review_stats(db: Session = Depends(get_db)) -> ReviewStats:
    return ReviewStats(**review_store.get_stats(db))


@router.get("/reviews/{review_id}", response_model=ReviewDetail)
def get_review(review_id: int, db: Session = Depends(get_db)) -> ReviewDetail:
    saved = review_store.get_review(db, review_id)
    if saved is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")
    return ReviewDetail.from_model(saved)


@router.get("/reviews/{review_id}/export", response_class=PlainTextResponse)
def export_review(review_id: int, db: Session = Depends(get_db)) -> PlainTextResponse:
    """Download a review as a Markdown report."""
    saved = review_store.get_review(db, review_id)
    if saved is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")
    return PlainTextResponse(
        review_to_markdown(ReviewDetail.from_model(saved)),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="review-{review_id}.md"'},
    )


@router.delete("/reviews/{review_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_review(review_id: int, db: Session = Depends(get_db)) -> Response:
    if not review_store.delete_review(db, review_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Review not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
