#!/usr/bin/env python3
"""Render GitHub release notes for REBLIVION manual releases."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
MAX_COMMITS = 40


def run_git(source_root: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(source_root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if completed.returncode != 0:
        return ""
    return completed.stdout.strip()


def find_curated_notes(source_root: Path, release_tag: str, version: str) -> Path | None:
    candidates = (
        source_root / "docs" / "releases" / f"{release_tag}.md",
        source_root / "docs" / "releases" / f"{version}.md",
    )
    for path in candidates:
        if path.is_file() and not path.is_symlink():
            return path
    return None


def collect_commits(
    source_root: Path,
    *,
    previous_tag: str,
    commit: str,
    limit: int = MAX_COMMITS,
) -> list[tuple[str, str, str]]:
    rev_spec = f"{previous_tag}..{commit}" if previous_tag else commit
    output = run_git(
        source_root,
        "log",
        "--no-merges",
        "--date=short",
        "-n",
        str(limit),
        "--pretty=format:%h%x1f%ad%x1f%s",
        rev_spec,
    )
    if not output:
        return []
    commits: list[tuple[str, str, str]] = []
    for line in output.splitlines():
        parts = line.split("\x1f", 2)
        if len(parts) == 3:
            commits.append((parts[0].strip(), parts[1].strip(), parts[2].strip()))
    return commits


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KiB"
    return f"{num_bytes / (1024 * 1024):.2f} MiB"


def describe_asset(name: str) -> str:
    lower = name.lower()
    if lower.startswith("reblivion-windows-x64-") and lower.endswith(".zip"):
        return "Windows x64 Quake II Rerelease package (`reblivion/`)"
    if lower.startswith("reblivion-leveldesign-") and lower.endswith(".zip"):
        return "Level-design editor packs (NetRadiant-Custom, TrenchBroom, and VibeRadiant when present)"
    if name == "SHA256SUMS.txt":
        return "SHA-256 checksums for all release archives"
    return "Release asset"


def render_notes(
    source_root: Path,
    *,
    version: str,
    release_tag: str,
    commit: str,
    previous_tag: str = "",
    repository: str = "",
    summary: str = "",
    checksums_path: Path | None = None,
    archive_dir: Path | None = None,
    run_url: str = "",
    built_at_utc: str = "",
) -> str:
    timestamp = built_at_utc.strip() or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    short_commit = commit[:8] if commit else "unknown"

    lines: list[str] = [f"## REBLIVION {release_tag}", ""]

    summary_clean = summary.strip()
    if summary_clean:
        lines.extend([summary_clean, ""])

    curated_path = find_curated_notes(source_root, release_tag, version)
    if curated_path is not None:
        curated_body = curated_path.read_text(encoding="utf-8").strip()
        if curated_body:
            lines.extend([curated_body, ""])
    else:
        commits = collect_commits(
            source_root,
            previous_tag=previous_tag.strip(),
            commit=commit or "HEAD",
        )
        lines.append("### Changes")
        lines.append("")
        if commits:
            for short_sha, commit_date, subject in commits:
                lines.append(f"- `{short_sha}` ({commit_date}) {subject}")
        else:
            lines.append("- No new commits recorded since the previous release tag.")
        lines.append("")

    if previous_tag.strip() and repository.strip() and REPO_SLUG_RE.fullmatch(repository.strip()):
        lines.append(
            f"**Full Changelog**: https://github.com/{repository.strip()}/compare/{previous_tag.strip()}...{release_tag}"
        )
        lines.append("")

    if archive_dir is not None and archive_dir.is_dir():
        files = sorted(
            (p for p in archive_dir.iterdir() if p.is_file()),
            key=lambda p: p.name,
        )
        if files:
            lines.extend(
                [
                    "### Downloads",
                    "",
                    "| File | Size | Description |",
                    "| --- | ---: | --- |",
                ]
            )
            for file_path in files:
                lines.append(
                    f"| `{file_path.name}` | {format_size(file_path.stat().st_size)} | {describe_asset(file_path.name)} |"
                )
            lines.append("")

    if checksums_path is not None and checksums_path.is_file():
        checksum_text = checksums_path.read_text(encoding="utf-8").strip()
        if checksum_text:
            lines.extend(
                [
                    "### SHA-256 Checksums",
                    "",
                    "```text",
                    checksum_text,
                    "```",
                    "",
                ]
            )

    lines.extend(
        [
            "### Build Info",
            "",
            f"- **Version**: `{version}` (`{release_tag}`)",
            f"- **Commit**: `{commit or short_commit}`",
            f"- **Built at (UTC)**: `{timestamp}`",
        ]
    )
    if run_url.strip():
        lines.append(f"- **Workflow run**: {run_url.strip()}")
    lines.append("")

    return "\n".join(lines)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render REBLIVION GitHub release notes.")
    parser.add_argument("--source-root", type=Path, default=Path("."))
    parser.add_argument("--version", required=True)
    parser.add_argument("--release-tag", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--previous-tag", default="")
    parser.add_argument("--repository", default="")
    parser.add_argument("--summary", default="")
    parser.add_argument("--checksums", type=Path, default=None)
    parser.add_argument("--archive-dir", type=Path, default=None)
    parser.add_argument("--run-url", default="")
    parser.add_argument("--built-at-utc", default="")
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    rendered = render_notes(
        args.source_root.resolve(),
        version=args.version,
        release_tag=args.release_tag,
        commit=args.commit,
        previous_tag=args.previous_tag,
        repository=args.repository,
        summary=args.summary,
        checksums_path=args.checksums,
        archive_dir=args.archive_dir,
        run_url=args.run_url,
        built_at_utc=args.built_at_utc,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(rendered, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
