"""Render a saved review as a Markdown report."""

from app.schemas.review import ReviewDetail


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def review_to_markdown(review: ReviewDetail) -> str:
    s = review.summary
    lines = [
        f"# Code review #{review.id}" + (f" — {review.filename}" if review.filename else ""),
        "",
        f"- **Created:** {review.created_at:%Y-%m-%d %H:%M} UTC",
        f"- **AI review:** {review.ai_status}",
        f"- **Issues:** {s.total} (high: {s.high}, medium: {s.medium}, low: {s.low})",
        "",
    ]
    if review.ai_summary:
        lines += ["## AI summary", "", review.ai_summary, ""]

    lines += ["## Issues", ""]
    if review.issues:
        lines += ["| Line | Severity | Category | Rule | Source | Message |",
                  "|------|----------|----------|------|--------|---------|"]
        for i in review.issues:
            lines.append(f"| {i.line if i.line is not None else '-'} | {i.severity} | {i.category} "
                         f"| `{i.rule}` | {i.source} | {_cell(i.message)} |")
    else:
        lines.append("No issues found.")

    fence = "````" if "```" in review.code else "```"
    lines += ["", "## Code", "", f"{fence}python", review.code.rstrip("\n"), fence, ""]
    return "\n".join(lines)
