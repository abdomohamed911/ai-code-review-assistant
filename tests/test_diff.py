from codereview.diff import language_for_path, parse_unified_diff

TWO_FILES = (
    "diff --git a/app.py b/app.py\n"
    "index 1111111..2222222 100644\n"
    "--- a/app.py\n"
    "+++ b/app.py\n"
    "@@ -1,3 +1,4 @@\n"
    " import os\n"
    "-print(1)\n"
    "+print(2)\n"
    "+print(3)\n"
    " print(4)\n"
    "diff --git a/web.ts b/web.ts\n"
    "index 3333333..4444444 100644\n"
    "--- a/web.ts\n"
    "+++ b/web.ts\n"
    "@@ -10,2 +10,3 @@\n"
    " const a = 1;\n"
    "+const b = 2;\n"
    " const c = 3;\n"
)

NEW_AND_DELETED = (
    "diff --git a/new.py b/new.py\n"
    "new file mode 100644\n"
    "--- /dev/null\n"
    "+++ b/new.py\n"
    "@@ -0,0 +1,2 @@\n"
    "+x = 1\n"
    "+y = 2\n"
    "diff --git a/old.py b/old.py\n"
    "deleted file mode 100644\n"
    "--- a/old.py\n"
    "+++ /dev/null\n"
    "@@ -1 +0,0 @@\n"
    "-z = 3\n"
)


def test_parses_two_files_and_tracks_line_numbers():
    files = parse_unified_diff(TWO_FILES)
    assert [f.path for f in files] == ["app.py", "web.ts"]

    app = files[0]
    assert [line.text for line in app.added_lines] == ["print(2)", "print(3)"]
    assert [line.new_lineno for line in app.added_lines] == [2, 3]
    assert [line.text for line in app.removed_lines] == ["print(1)"]
    assert [line.old_lineno for line in app.removed_lines] == [2]
    assert app.changed_line_count == 3
    assert app.language == "python"

    web = files[1]
    assert [line.new_lineno for line in web.added_lines] == [11]
    assert web.language == "typescript"


def test_new_and_deleted_files():
    files = parse_unified_diff(NEW_AND_DELETED)
    assert files[0].is_new is True
    assert files[0].is_deleted is False
    assert files[0].path == "new.py"
    assert files[1].is_deleted is True
    assert files[1].path == "old.py"


def test_binary_and_no_newline_markers():
    diff = (
        "diff --git a/logo.png b/logo.png\n"
        "Binary files a/logo.png and b/logo.png differ\n"
        "diff --git a/a.py b/a.py\n"
        "--- a/a.py\n"
        "+++ b/a.py\n"
        "@@ -1 +1 @@\n"
        "-x = 1\n"
        "\\ No newline at end of file\n"
        "+x = 2\n"
        "\\ No newline at end of file\n"
    )
    files = parse_unified_diff(diff)
    assert files[0].is_binary is True
    assert files[1].added_lines[0].text == "x = 2"
    assert files[1].removed_lines[0].text == "x = 1"


def test_empty_and_garbage_input():
    assert parse_unified_diff("") == []
    assert parse_unified_diff("just some text\n") == []


def test_patch_text_roundtrip():
    files = parse_unified_diff(TWO_FILES)
    rendered = files[0].patch_text()
    assert rendered.startswith("--- a/app.py\n+++ b/app.py\n@@ -1,3 +1,4 @@")
    assert "+print(2)" in rendered
    assert "-print(1)" in rendered


def test_patch_text_for_hunk_subset():
    files = parse_unified_diff(TWO_FILES)
    only_first = files[0].patch_text(files[0].hunks[:1])
    assert sum(1 for line in only_first.splitlines() if line.startswith("@@")) == 1


def test_language_detection():
    assert language_for_path("src/App.tsx") == "typescript"
    assert language_for_path("main.go") == "go"
    assert language_for_path("Makefile") == "text"
