"""Parse unified diffs (git diff / GitHub PR .diff output).

For every changed file we keep the new path, the line numbers that were added
on the new side, and, for newly created files, the full new content (a new
file's diff contains every line, so it can be rebuilt without fetching it).
"""

import re
from dataclasses import dataclass, field

HUNK_HEADER = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class FileDiff:
    path: str
    added_lines: set[int] = field(default_factory=set)
    is_new: bool = False
    is_deleted: bool = False
    new_lines: list[str] = field(default_factory=list)  # only filled for new files

    @property
    def new_content(self) -> str | None:
        """The full file content for a newly created file, else None."""
        if not self.is_new:
            return None
        return "".join(line + "\n" for line in self.new_lines)


def _clean_path(raw: str) -> str | None:
    path = raw.strip().split("\t", 1)[0]
    if path == "/dev/null":
        return None
    if path.startswith(("a/", "b/")):
        path = path[2:]
    return path


def parse_diff(diff: str) -> list[FileDiff]:
    """Split a unified diff into per-file changes."""
    files: list[FileDiff] = []
    current: FileDiff | None = None
    old_path: str | None = None
    new_line = 0
    old_left = new_left = 0  # lines still expected in the current hunk

    for line in diff.splitlines():
        if old_left > 0 or new_left > 0:
            if current is None:
                old_left = new_left = 0
            elif line.startswith("+"):
                current.added_lines.add(new_line)
                if current.is_new:
                    current.new_lines.append(line[1:])
                new_line += 1
                new_left -= 1
                continue
            elif line.startswith("-"):
                old_left -= 1
                continue
            elif line.startswith(" ") or line == "":
                new_line += 1
                old_left -= 1
                new_left -= 1
                continue
            elif line.startswith("\\"):
                continue  # "\ No newline at end of file"
            else:
                old_left = new_left = 0  # malformed hunk; fall through to header parsing

        if line.startswith("diff --git "):
            current, old_path = None, None
        elif line.startswith("--- "):
            old_path = _clean_path(line[4:])
        elif line.startswith("+++ "):
            new_path = _clean_path(line[4:])
            current = FileDiff(path=new_path or old_path or "", is_new=old_path is None, is_deleted=new_path is None)
            files.append(current)
        elif line.startswith("\\"):
            continue
        elif (match := HUNK_HEADER.match(line)) and current is not None:
            old_left = int(match.group(1) or 1)
            new_line = int(match.group(2))
            new_left = int(match.group(3) or 1)

    return [f for f in files if f.path]
