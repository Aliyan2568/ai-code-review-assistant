from app.services.diff_parser import parse_diff

MODIFIED = """\
diff --git a/app/util.py b/app/util.py
index 1111111..2222222 100644
--- a/app/util.py
+++ b/app/util.py
@@ -1,4 +1,5 @@
 import os
-x = 1
+x = 2
+y = eval("3")

 def f():
@@ -10,2 +11,3 @@ def g():
     a = 1
+    b = 2
     return a
"""

NEW_FILE = """\
diff --git a/new.py b/new.py
new file mode 100644
index 0000000..3333333
--- /dev/null
+++ b/new.py
@@ -0,0 +1,2 @@
+import pickle
+data = pickle.loads(b"")
"""

DELETED_FILE = """\
diff --git a/old.py b/old.py
deleted file mode 100644
--- a/old.py
+++ /dev/null
@@ -1,2 +0,0 @@
-a = 1
-b = 2
"""


def test_added_lines_of_modified_file():
    [f] = parse_diff(MODIFIED)
    assert f.path == "app/util.py"
    assert f.added_lines == {2, 3, 12}
    assert not f.is_new and not f.is_deleted
    assert f.new_content is None


def test_new_file_content_is_rebuilt():
    [f] = parse_diff(NEW_FILE)
    assert f.path == "new.py"
    assert f.is_new
    assert f.added_lines == {1, 2}
    assert f.new_content == 'import pickle\ndata = pickle.loads(b"")\n'


def test_deleted_file_keeps_old_path():
    [f] = parse_diff(DELETED_FILE)
    assert f.path == "old.py"
    assert f.is_deleted
    assert f.added_lines == set()


def test_multiple_files_in_one_diff():
    files = parse_diff(MODIFIED + NEW_FILE + DELETED_FILE)
    assert [f.path for f in files] == ["app/util.py", "new.py", "old.py"]


def test_plain_diff_without_git_headers():
    diff = "--- a.py\n+++ a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n--- b.py\n+++ b.py\n@@ -1 +1,2 @@\n y = 1\n+z = 2\n"
    files = parse_diff(diff)
    assert [(f.path, f.added_lines) for f in files] == [("a.py", {1}), ("b.py", {2})]


def test_removed_line_that_looks_like_header_stays_in_hunk():
    diff = "--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,1 @@\n--- not a header\n+x = 1\n-y\n"
    [f] = parse_diff(diff)
    assert f.added_lines == {1}


def test_no_newline_marker_is_ignored():
    diff = "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x = 1\n\\ No newline at end of file\n+x = 2\n"
    [f] = parse_diff(diff)
    assert f.added_lines == {1}


def test_empty_or_garbage_input():
    assert parse_diff("") == []
    assert parse_diff("hello world\nnot a diff") == []
