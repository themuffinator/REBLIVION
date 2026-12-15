from __future__ import annotations

import argparse
import shutil
import struct
from pathlib import Path


PAK_HEADER = struct.Struct("<4sii")
PAK_ENTRY = struct.Struct("<56sii")
PAK_MAGIC = b"PACK"
MAX_PAK_PATH = 56

DEFAULT_EXCLUDED_DIR_NAMES = frozenset(
    {
        "__pycache__",
    }
)

DEFAULT_EXCLUDED_FILE_NAMES = frozenset(
    {
        ".ds_store",
        "thumbs.db",
        "desktop.ini",
    }
)

DEFAULT_EXCLUDED_SUFFIXES = (
    ".log",
    ".prt",
    ".pts",
    ".texinfo.json",
    ".bak",
    ".tmp",
    ".swp",
    ".orig",
    ".pyc",
    ".pyo",
    ".zip",
)


def normalize_excludes(exclude_prefixes: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    normalized: list[str] = []
    for prefix in exclude_prefixes:
        cleaned = prefix.replace("\\", "/").strip().strip("/").lower()
        if cleaned:
            normalized.append(cleaned)
    return tuple(normalized)


def is_excluded(rel_path: str, exclude_prefixes: tuple[str, ...]) -> bool:
    rel_lower = rel_path.lower()
    for prefix in exclude_prefixes:
        if rel_lower == prefix or rel_lower.startswith(f"{prefix}/"):
            return True
    return False


def is_non_runtime_artifact(rel_path: str) -> bool:
    parts = rel_path.lower().split("/")
    if any(part in DEFAULT_EXCLUDED_DIR_NAMES for part in parts[:-1]):
        return True
    filename = parts[-1]
    if filename in DEFAULT_EXCLUDED_FILE_NAMES:
        return True
    return filename.endswith(DEFAULT_EXCLUDED_SUFFIXES)


def iter_files(
    root: Path,
    exclude_prefixes: list[str] | tuple[str, ...] = (),
    *,
    include_non_runtime: bool = False,
) -> list[tuple[Path, str]]:
    files: list[tuple[Path, str]] = []
    normalized_excludes = normalize_excludes(exclude_prefixes)

    for path in sorted((p for p in root.rglob("*") if p.is_file()), key=lambda item: item.relative_to(root).as_posix().lower()):
        rel = path.relative_to(root).as_posix()

        if is_excluded(rel, normalized_excludes):
            continue

        if not include_non_runtime and is_non_runtime_artifact(rel):
            continue

        if len(rel.encode("ascii")) >= MAX_PAK_PATH:
            raise ValueError(f"PAK path is too long ({len(rel)} >= {MAX_PAK_PATH}): {rel}")

        files.append((path, rel))

    return files


def build_pak(
    source_dir: Path,
    output_path: Path,
    exclude_prefixes: list[str] | tuple[str, ...] = (),
    *,
    include_non_runtime: bool = False,
) -> None:
    entries: list[tuple[str, int, int]] = []

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("wb") as pak_file:
        pak_file.write(PAK_HEADER.pack(PAK_MAGIC, 0, 0))

        for file_path, rel_path in iter_files(
            source_dir,
            exclude_prefixes=exclude_prefixes,
            include_non_runtime=include_non_runtime,
        ):
            file_offset = pak_file.tell()
            file_size = file_path.stat().st_size

            with file_path.open("rb") as source_file:
                shutil.copyfileobj(source_file, pak_file, length=1024 * 1024)

            entries.append((rel_path, file_offset, file_size))

        dir_offset = pak_file.tell()

        for rel_path, file_offset, file_size in entries:
            name = rel_path.encode("ascii")
            pak_file.write(PAK_ENTRY.pack(name.ljust(MAX_PAK_PATH, b"\0"), file_offset, file_size))

        dir_size = len(entries) * PAK_ENTRY.size
        pak_file.seek(0)
        pak_file.write(PAK_HEADER.pack(PAK_MAGIC, dir_offset, dir_size))

    print(f"Packed {len(entries)} files into {output_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create a Quake II .pak archive from a directory tree.")
    parser.add_argument("source_dir", type=Path, help="Directory whose contents should become the pak root")
    parser.add_argument("output_path", type=Path, help="Destination pak file path")
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="Relative file or directory prefix under source_dir to omit from the pak (repeatable)",
    )
    parser.add_argument(
        "--include-non-runtime",
        action="store_true",
        help="Include map compiler logs/portals, backup/archive files, and OS metadata instead of filtering them",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    source_dir = args.source_dir.resolve()
    output_path = args.output_path.resolve()

    if not source_dir.is_dir():
        raise SystemExit(f"Source directory not found: {source_dir}")

    build_pak(
        source_dir,
        output_path,
        exclude_prefixes=args.exclude,
        include_non_runtime=args.include_non_runtime,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
