#!/usr/bin/env python3
"""Resolve and validate semantic versions for REBLIVION manual releases.

The base version lives in the repository root ``VERSION`` file (``MAJOR.MINOR.PATCH``).
Published manual releases use ``vMAJOR.MINOR.PATCH`` git tags; legacy nightly tags
(``v0.1.0-nightly.*``) are ignored when computing the next semantic release version.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

SEMVER_RE = re.compile(
    r"^(?P<major>0|[1-9][0-9]*)\.(?P<minor>0|[1-9][0-9]*)\.(?P<patch>0|[1-9][0-9]*)$"
)
RELEASE_TAG_RE = re.compile(
    r"^v(?P<version>(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))$"
)

BUMP_MODE_ALIASES = {
    "auto": "auto",
    "major": "major",
    "major (x..)": "major",
    "minor": "minor",
    "minor (.x.)": "minor",
    "patch": "patch",
    "patch (..x)": "patch",
}


class VersionError(Exception):
    """Raised when a version or tag cannot be parsed or violates release rules."""


def parse_semver(text: str) -> tuple[int, int, int]:
    cleaned = text.strip()
    match = SEMVER_RE.fullmatch(cleaned)
    if match is None:
        raise VersionError(
            f"{cleaned!r} is not a valid MAJOR.MINOR.PATCH version "
            "(three non-negative integers without leading zeroes)"
        )
    return (
        int(match.group("major")),
        int(match.group("minor")),
        int(match.group("patch")),
    )


def format_semver(parts: tuple[int, int, int]) -> str:
    return f"{parts[0]}.{parts[1]}.{parts[2]}"


def normalize_bump_mode(value: str) -> str:
    normalized = value.strip().lower()
    if normalized not in BUMP_MODE_ALIASES:
        raise VersionError(
            f"Unsupported bump_mode {value!r}; expected one of: "
            "auto, major (x..), minor (.x.), patch (..x)"
        )
    return BUMP_MODE_ALIASES[normalized]


def bump_semver(parts: tuple[int, int, int], mode: str) -> tuple[int, int, int]:
    major, minor, patch = parts
    if mode == "major":
        return (major + 1, 0, 0)
    if mode == "minor":
        return (major, minor + 1, 0)
    if mode == "patch":
        return (major, minor, patch + 1)
    raise VersionError(f"Unsupported bump increment: {mode!r}")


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


def read_version_file(source_root: Path) -> tuple[int, int, int]:
    version_path = source_root / "VERSION"
    if not version_path.is_file():
        raise VersionError(f"Missing VERSION file: {version_path}")
    return parse_semver(version_path.read_text(encoding="utf-8"))


def list_release_tags(source_root: Path) -> list[tuple[tuple[int, int, int], str]]:
    output = run_git(source_root, "tag", "--list", "v*")
    tags: list[tuple[tuple[int, int, int], str]] = []
    for raw_tag in output.splitlines():
        tag = raw_tag.strip()
        if not tag:
            continue
        match = RELEASE_TAG_RE.fullmatch(tag)
        if match is None:
            continue
        tags.append((parse_semver(match.group("version")), tag))
    tags.sort(key=lambda item: item[0])
    return tags


def resolve_tag_commit(source_root: Path, tag: str) -> str | None:
    sha = run_git(source_root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}")
    return sha or None


def resolve_release(
    source_root: Path,
    *,
    bump_mode: str = "auto",
    version_override: str = "",
    source_sha: str = "",
) -> dict[str, str]:
    mode = normalize_bump_mode(bump_mode)
    configured = read_version_file(source_root)
    release_tags = list_release_tags(source_root)
    latest_tag_entry = release_tags[-1] if release_tags else None
    latest_version = latest_tag_entry[0] if latest_tag_entry else None
    latest_tag = latest_tag_entry[1] if latest_tag_entry else ""

    target_sha = source_sha.strip() or run_git(source_root, "rev-parse", "--verify", "HEAD^{commit}")

    override_raw = version_override.strip()
    if override_raw:
        if override_raw.startswith(("v", "V")):
            override_raw = override_raw[1:]
        resolved = parse_semver(override_raw)
        if latest_version is not None and resolved < latest_version:
            raise VersionError(
                f"Explicit version {format_semver(resolved)} is older than "
                f"the latest published release tag {latest_tag}."
            )
        reason = f"Explicit version override {format_semver(resolved)}."
    elif mode == "auto":
        if latest_version is None:
            resolved = configured
            reason = f"First semantic release using VERSION ({format_semver(configured)})."
        elif configured > latest_version:
            resolved = configured
            reason = (
                f"Using bumped VERSION ({format_semver(configured)}) "
                f"ahead of latest release tag {latest_tag}."
            )
        else:
            resolved = bump_semver(latest_version, "patch")
            reason = (
                f"Auto-bumped patch from latest release tag {latest_tag} "
                f"to {format_semver(resolved)}."
            )
    else:
        baseline = configured if latest_version is None else max(configured, latest_version)
        resolved = bump_semver(baseline, mode)
        baseline_label = (
            f"VERSION ({format_semver(configured)})"
            if latest_version is None or configured > latest_version
            else f"latest release tag {latest_tag}"
        )
        reason = f"Bumped {mode} from {baseline_label} to {format_semver(resolved)}."

    version_str = format_semver(resolved)
    release_tag = f"v{version_str}"

    existing_tag_sha = resolve_tag_commit(source_root, release_tag)
    if existing_tag_sha is not None and target_sha and existing_tag_sha != target_sha:
        raise VersionError(
            f"Release tag {release_tag} already exists at commit {existing_tag_sha}, "
            f"which differs from candidate commit {target_sha}."
        )

    previous_tag = ""
    for tag_version, tag_name in reversed(release_tags):
        if tag_version < resolved:
            previous_tag = tag_name
            break

    return {
        "current_version": format_semver(configured),
        "latest_release_tag": latest_tag,
        "latest_release_version": format_semver(latest_version) if latest_version else "",
        "previous_tag": previous_tag,
        "version": version_str,
        "release_tag": release_tag,
        "release_name": f"REBLIVION {release_tag}",
        "bump_mode": mode,
        "release_reason": reason,
    }


def write_outputs(metadata: dict[str, str], github_output: Path | None) -> None:
    lines = [f"{key}={value}" for key, value in metadata.items()]
    rendered = "\n".join(lines) + "\n"
    if github_output is not None:
        with github_output.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(rendered)
    else:
        sys.stdout.write(rendered)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Resolve and validate the next REBLIVION manual release version."
    )
    parser.add_argument(
        "--source-root",
        type=Path,
        default=Path("."),
        help="REBLIVION repository root (default: current directory).",
    )
    parser.add_argument(
        "--bump-mode",
        default="auto",
        help="Release bump mode: auto, major (x..), minor (.x.), or patch (..x).",
    )
    parser.add_argument(
        "--version-override",
        default="",
        help="Optional explicit semantic version (for example 0.2.0).",
    )
    parser.add_argument(
        "--source-sha",
        default="",
        help="Commit SHA being released (defaults to HEAD).",
    )
    parser.add_argument(
        "--github-output",
        type=Path,
        default=None,
        help="Append key=value outputs to this file (for $GITHUB_OUTPUT).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        metadata = resolve_release(
            args.source_root.resolve(),
            bump_mode=args.bump_mode,
            version_override=args.version_override,
            source_sha=args.source_sha,
        )
    except VersionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    write_outputs(metadata, args.github_output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
