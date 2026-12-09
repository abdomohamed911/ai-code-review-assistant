"""Command-line entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from codereview.annotations import SEVERITY_ORDER
from codereview.config import Settings
from codereview.providers import (
    AnthropicProvider,
    MockProvider,
    ModelProvider,
    OpenAIProvider,
)
from codereview.reviewer import Reviewer, ReviewOptions
from codereview.router import NoProviderAvailable, Router

FORMATS = ("text", "markdown", "json")
PROVIDERS = ("auto", "openai", "anthropic", "mock")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codereview",
        description="Review a unified diff and print structured annotations.",
    )
    parser.add_argument(
        "--diff",
        dest="diffs",
        action="append",
        metavar="PATH",
        help="Unified diff to review. Repeat for several files, or pass - to read stdin. "
        "Defaults to stdin.",
    )
    parser.add_argument("--format", choices=FORMATS, default="text", help="Report format.")
    parser.add_argument("--out", metavar="PATH", help="Write the report to a file instead of stdout.")
    parser.add_argument("--provider", choices=PROVIDERS, default=None, help="Force one provider.")
    parser.add_argument(
        "--fail-on",
        choices=("none",) + tuple(SEVERITY_ORDER),
        default=None,
        help="Exit 1 when a finding at or above this severity exists.",
    )
    parser.add_argument("--max-files", type=int, default=None, help="Review at most N files.")
    parser.add_argument(
        "--max-patch-chars",
        type=int,
        default=None,
        help="Split a file into model calls above this patch size.",
    )
    parser.add_argument("--instructions", default="", help="Extra review instructions for the model.")
    parser.add_argument("--show-routing", action="store_true", help="Print the routing table and exit.")
    parser.add_argument("--quiet", action="store_true", help="Suppress the per-file summary on stderr.")
    return parser


def read_diff(paths: list[str] | None) -> str:
    if not paths:
        return sys.stdin.read()
    parts: list[str] = []
    for path in paths:
        if path == "-":
            parts.append(sys.stdin.read())
        else:
            parts.append(Path(path).read_text(encoding="utf-8"))
    return "\n".join(parts)


def build_providers(settings: Settings, requested: str) -> dict[str, ModelProvider]:
    providers: dict[str, ModelProvider] = {
        "openai": OpenAIProvider(model=settings.openai_model, api_key=settings.openai_api_key),
        "anthropic": AnthropicProvider(
            model=settings.anthropic_model, api_key=settings.anthropic_api_key
        ),
    }
    if requested == "mock":
        providers["mock"] = MockProvider()
    return providers


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:  # python-dotenv is optional at runtime
        pass

    settings = Settings.from_env().with_overrides(
        provider=args.provider,
        fail_on=args.fail_on,
        max_files=args.max_files,
        max_patch_chars=args.max_patch_chars,
    )
    providers = build_providers(settings, settings.provider)
    router = Router(providers, preference=settings.provider)

    if settings.provider != "auto":
        requested = providers.get(settings.provider)
        if requested is None or not requested.available():
            print(
                f"codereview: provider {settings.provider!r} was requested but is not configured",
                file=sys.stderr,
            )
            return 2

    if args.show_routing:
        for task, description in router.describe().items():
            print(f"{task:10s} -> {description}")
        return 0

    try:
        diff_text = read_diff(args.diffs)
    except OSError as exc:
        print(f"codereview: cannot read diff: {exc}", file=sys.stderr)
        return 2

    if not diff_text.strip():
        print("codereview: the diff is empty", file=sys.stderr)
        return 2

    reviewer = Reviewer(
        router,
        ReviewOptions(
            max_patch_chars=settings.max_patch_chars,
            max_files=settings.max_files,
            max_annotations=settings.max_annotations,
            instructions=args.instructions,
        ),
    )
    try:
        report = reviewer.review(diff_text)
    except NoProviderAvailable as exc:
        print(f"codereview: {exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        output = report.to_json()
    elif args.format == "markdown":
        output = report.to_markdown()
    else:
        output = report.to_text()

    if args.out:
        Path(args.out).write_text(output if output.endswith("\n") else output + "\n", encoding="utf-8")
        if not args.quiet:
            print(f"codereview: wrote {args.out}", file=sys.stderr)
    else:
        print(output)

    for error in report.errors:
        print(f"codereview: {error['file']}: {error['error']}", file=sys.stderr)

    return report.exit_code(settings.fail_on)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
