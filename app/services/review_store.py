"""Database reads and writes for saved reviews and their issues."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Review, ReviewIssue
from app.schemas.review import AnalysisSummary, Issue


def save_review(
    db: Session,
    *,
    code: str,
    filename: str | None,
    issues: list[Issue],
    summary: AnalysisSummary,
    ai_status: str,
    ai_summary: str | None,
) -> Review:
    """Persist a review with its issues and return the saved row."""
    review = Review(
        code=code,
        filename=filename,
        ai_status=ai_status,
        ai_summary=ai_summary,
        total_issues=summary.total,
        high_count=summary.high,
        medium_count=summary.medium,
        low_count=summary.low,
        issues=[ReviewIssue(**issue.model_dump()) for issue in issues],
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return review


def list_reviews(
    db: Session,
    limit: int,
    offset: int,
    filename: str | None = None,
    min_severity: str | None = None,
) -> list[Review]:
    stmt = select(Review)
    if filename:
        stmt = stmt.where(Review.filename.ilike(f"%{filename}%"))
    if min_severity == "high":
        stmt = stmt.where(Review.high_count > 0)
    elif min_severity == "medium":
        stmt = stmt.where((Review.high_count > 0) | (Review.medium_count > 0))
    elif min_severity == "low":
        stmt = stmt.where(Review.total_issues > 0)
    stmt = stmt.order_by(Review.created_at.desc(), Review.id.desc()).limit(limit).offset(offset)
    return list(db.scalars(stmt))


def get_review(db: Session, review_id: int) -> Review | None:
    stmt = select(Review).where(Review.id == review_id).options(selectinload(Review.issues))
    return db.scalar(stmt)


def delete_review(db: Session, review_id: int) -> bool:
    """Delete a review and its issues. Return False if it did not exist."""
    review = db.get(Review, review_id)
    if review is None:
        return False
    db.delete(review)
    db.commit()
    return True


def get_stats(db: Session, top_n: int = 5) -> dict:
    """Aggregate counts across all saved reviews."""
    totals = db.execute(
        select(
            func.count(Review.id),
            func.coalesce(func.sum(Review.total_issues), 0),
            func.coalesce(func.sum(Review.high_count), 0),
            func.coalesce(func.sum(Review.medium_count), 0),
            func.coalesce(func.sum(Review.low_count), 0),
        )
    ).one()
    top_rules = db.execute(
        select(ReviewIssue.rule, func.count().label("n"))
        .group_by(ReviewIssue.rule)
        .order_by(func.count().desc(), ReviewIssue.rule)
        .limit(top_n)
    ).all()
    return {
        "total_reviews": totals[0],
        "issues": {"total": totals[1], "high": totals[2], "medium": totals[3], "low": totals[4]},
        "top_rules": [{"rule": rule, "count": n} for rule, n in top_rules],
    }
