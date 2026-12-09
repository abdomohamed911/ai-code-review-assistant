from codereview.annotations import Annotation
from codereview.providers.base import ModelProvider, ProviderError, ProviderResponse
from codereview.reviewer import Reviewer, ReviewOptions, chunk_hunks, merge_findings
from codereview.router import Router
from codereview.diff import parse_unified_diff


class RecordingProvider(ModelProvider):
    def __init__(self, name: str = "recorder", annotations=None, fail: bool = False) -> None:
        super().__init__(model=f"{name}-model")
        self.name = name
        self.requests = []
        self._annotations = annotations or []
        self._fail = fail

    def available(self) -> bool:
        return True

    def review(self, request):
        self.requests.append(request)
        if self._fail:
            raise ProviderError("boom")
        return ProviderResponse(
            annotations=[
                Annotation(file=request.file_path, source=f"model:{self.name}", **annotation)
                for annotation in self._annotations
            ],
            model=self.model,
        )


def make_router(provider):
    """Register the same provider under both names so routing choice cannot hide it."""
    return Router({"openai": provider, "anthropic": provider})


PY_DIFF = (
    "diff --git a/app.py b/app.py\n"
    "--- a/app.py\n"
    "+++ b/app.py\n"
    "@@ -1,2 +1,3 @@\n"
    " import os\n"
    "+API_TOKEN = \"s3cr3t-example-value-do-not-use\"\n"
    " print(os.name)\n"
)


def test_reviews_file_and_merges_rule_findings():
    provider = RecordingProvider()
    report = Reviewer(make_router(provider)).review(PY_DIFF)
    assert len(report.files) == 1
    assert report.files[0].path == "app.py"
    assert report.files[0].task == "security"
    sources = {annotation.source for annotation in report.annotations}
    assert "rule:hardcoded-secret" in sources
    assert len(provider.requests) == 1


def test_model_annotations_are_attached_to_the_right_file():
    provider = RecordingProvider(annotations=[{"severity": "medium", "title": "Off by one", "detail": "x", "line": 3, "category": "bug"}])
    report = Reviewer(make_router(provider)).review(PY_DIFF)
    model_findings = [a for a in report.annotations if a.source.startswith("model:")]
    assert len(model_findings) == 1
    assert model_findings[0].file == "app.py"
    assert model_findings[0].line == 3


def test_lock_files_and_deleted_files_are_skipped():
    diff = (
        "diff --git a/package-lock.json b/package-lock.json\n"
        "--- a/package-lock.json\n"
        "+++ b/package-lock.json\n"
        "@@ -1 +1 @@\n"
        "-{}\n"
        '+{"a": 1}\n'
        "diff --git a/gone.py b/gone.py\n"
        "deleted file mode 100644\n"
        "--- a/gone.py\n"
        "+++ /dev/null\n"
        "@@ -1 +0,0 @@\n"
        "-x = 1\n"
        "diff --git a/keep.py b/keep.py\n"
        "--- a/keep.py\n"
        "+++ b/keep.py\n"
        "@@ -1 +1 @@\n"
        "-x = 1\n"
        "+x = 2\n"
    )
    provider = RecordingProvider()
    report = Reviewer(make_router(provider)).review(diff)
    assert [item["file"] for item in report.skipped] == ["package-lock.json", "gone.py"]
    assert [review.path for review in report.files] == ["keep.py"]


def test_provider_failure_is_recorded_and_other_files_still_review():
    diff = (
        "diff --git a/one.py b/one.py\n"
        "--- a/one.py\n"
        "+++ b/one.py\n"
        "@@ -1 +1 @@\n"
        "-a = 1\n"
        "+a = 2\n"
        "diff --git a/two.py b/two.py\n"
        "--- a/two.py\n"
        "+++ b/two.py\n"
        "@@ -1 +1 @@\n"
        "-b = 1\n"
        "+b = 2\n"
    )
    provider = RecordingProvider(fail=True)
    report = Reviewer(make_router(provider)).review(diff)
    assert len(report.errors) == 2
    assert len(report.files) == 2


def test_no_provider_available_stops_the_run():
    from codereview.providers.base import ModelProvider as Base

    class Unavailable(Base):
        name = "nope"

        def available(self):
            return False

        def review(self, request):  # pragma: no cover
            raise AssertionError

    report = Reviewer(Router({"nope": Unavailable(model="x")})).review(PY_DIFF)
    assert report.errors
    assert "no provider is configured" in report.errors[0]["error"]


def test_empty_diff_reports_an_error():
    report = Reviewer(make_router(RecordingProvider())).review("")
    assert report.errors[0]["error"] == "no file changes found in the diff"


def test_large_files_are_split_into_chunks():
    hunk_lines = "".join(f"+value_{index} = {index}\n" for index in range(12))
    diff = (
        "diff --git a/big.py b/big.py\n"
        "--- a/big.py\n"
        "+++ b/big.py\n"
        "@@ -1,0 +1,12 @@\n" + hunk_lines +
        "@@ -50,0 +60,12 @@\n" + hunk_lines
    )
    provider = RecordingProvider()
    reviewer = Reviewer(make_router(provider), ReviewOptions(max_patch_chars=200))
    report = reviewer.review(diff)
    assert report.files[0].chunks == 2
    assert len(provider.requests) == 2
    assert sum(1 for line in provider.requests[0].patch.splitlines() if line.startswith("@@")) == 1


def test_annotations_are_sorted_by_file_then_severity():
    provider = RecordingProvider(
        annotations=[
            {"severity": "low", "title": "Minor", "detail": "d", "line": 1},
            {"severity": "critical", "title": "Major", "detail": "d", "line": 2},
        ]
    )
    report = Reviewer(make_router(provider)).review(PY_DIFF)
    severities = [annotation.severity for annotation in report.annotations]
    assert severities[0] in ("high", "critical")
    assert severities[-1] in ("low", "medium")


def test_merge_findings_keeps_the_higher_severity():
    low = Annotation(file="a.py", line=1, severity="low", title="Same", detail="from model", source="model:openai")
    high = Annotation(file="a.py", line=1, severity="high", title="Same", detail="from rule", source="rule:x")
    merged = merge_findings([low, high])
    assert len(merged) == 1
    assert merged[0].severity == "high"


def test_chunk_hunks_keeps_every_hunk():
    file_diff = parse_unified_diff(PY_DIFF)[0]
    chunks = chunk_hunks(file_diff, 10)
    assert sum(len(chunk) for chunk in chunks) == len(file_diff.hunks)
