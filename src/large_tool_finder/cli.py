import argparse
import concurrent.futures
import json
import os
import stat
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

DEFAULT_TOP = 50
DEFAULT_MIN_SIZE = "50M"


def parse_size(spec: str) -> int:
    s = spec.strip().upper()
    mult = 1
    if s.endswith("B"):
        s = s[:-1]
    units = {
        "K": 1024,
        "M": 1024 ** 2,
        "G": 1024 ** 3,
        "T": 1024 ** 4,
    }
    if s and s[-1] in units:
        mult = units[s[-1]]
        s = s[:-1]
    try:
        return int(float(s) * mult)
    except ValueError:
        raise argparse.ArgumentTypeError(f"Invalid size: {spec}")


def human_size(n: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def is_executable_file(p: Path) -> bool:
    try:
        st = p.stat()
    except Exception:
        return False
    if not p.is_file():
        return False
    return bool(st.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))


def iter_path_bins() -> Iterable[Path]:
    seen = set()
    for d in os.environ.get("PATH", "").split(":"):
        if not d:
            continue
        p = Path(d).expanduser()
        if p.exists() and p.is_dir():
            rp = p.resolve()
            if rp in seen:
                continue
            seen.add(rp)
            yield rp


def iter_app_dirs() -> Iterable[Path]:
    # macOS common application dirs
    candidates = [
        Path("/Applications"),
        Path.home() / "Applications",
    ]
    for p in candidates:
        if p.exists() and p.is_dir():
            yield p


def dir_size_bytes(root: Path, follow_symlinks: bool = False) -> int:
    total = 0
    try:
        with os.scandir(root) as it:
            for entry in it:
                try:
                    if entry.is_symlink() and not follow_symlinks:
                        continue
                    if entry.is_file(follow_symlinks=follow_symlinks):
                        try:
                            total += entry.stat(follow_symlinks=follow_symlinks).st_size
                        except Exception:
                            pass
                    elif entry.is_dir(follow_symlinks=follow_symlinks):
                        total += dir_size_bytes(Path(entry.path), follow_symlinks)
                except Exception:
                    continue
    except Exception:
        return 0
    return total


def size_of(path: Path, follow_symlinks: bool = False) -> int:
    try:
        if path.is_symlink() and not follow_symlinks:
            return 0
        if path.is_file():
            return path.stat().st_size
        if path.is_dir():
            return dir_size_bytes(path, follow_symlinks)
    except Exception:
        return 0
    return 0


def gather_candidates(include: List[Path], include_apps: bool) -> List[Tuple[Path, str]]:
    candidates: List[Tuple[Path, str]] = []

    # PATH executables
    for bindir in iter_path_bins():
        try:
            for child in bindir.iterdir():
                if child.is_file() and is_executable_file(child):
                    candidates.append((child, "executable"))
        except Exception:
            continue

    # Included paths
    for p in include:
        if p.is_file():
            candidates.append((p, "file"))
        elif p.is_dir():
            try:
                for child in p.iterdir():
                    if child.is_file() and is_executable_file(child):
                        candidates.append((child, "executable"))
                    elif include_apps and child.is_dir() and child.name.endswith(".app"):
                        candidates.append((child, "app"))
            except Exception:
                continue

    # macOS applications
    if include_apps:
        for appdir in iter_app_dirs():
            try:
                for child in appdir.iterdir():
                    if child.is_dir() and child.name.endswith(".app"):
                        candidates.append((child, "app"))
            except Exception:
                continue

    # Deduplicate by resolved path
    dedup: dict[Path, Tuple[Path, str]] = {}
    for p, kind in candidates:
        try:
            rp = p.resolve()
        except Exception:
            rp = p
        dedup[rp] = (rp, kind)
    return list(dedup.values())


def scan_sizes(candidates: List[Tuple[Path, str]], follow_symlinks: bool) -> List[Tuple[Path, str, int]]:
    results: List[Tuple[Path, str, int]] = []

    def compute(item: Tuple[Path, str]) -> Optional[Tuple[Path, str, int]]:
        p, kind = item
        sz = size_of(p, follow_symlinks)
        return (p, kind, sz) if sz > 0 else None

    with concurrent.futures.ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as ex:
        futures = [ex.submit(compute, it) for it in candidates]
        for fut in concurrent.futures.as_completed(futures):
            try:
                r = fut.result()
                if r is not None:
                    results.append(r)
            except Exception:
                continue
    return results


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="large-tool-finder",
        description="Find large software/CLI tools by size to help reclaim disk space.",
    )
    p.add_argument("--top", type=int, default=DEFAULT_TOP, help=f"show top N results (default {DEFAULT_TOP})")
    p.add_argument("--min-size", type=parse_size, default=parse_size(DEFAULT_MIN_SIZE), help=f"minimum size threshold (e.g., 200M, default {DEFAULT_MIN_SIZE})")
    p.add_argument("--include", action="append", default=[], help="additional directories or files to include (repeatable)")
    p.add_argument("--no-apps", action="store_true", help="exclude macOS .app bundles")
    p.add_argument("--json", action="store_true", help="output JSON instead of text")
    p.add_argument("--follow-symlinks", action="store_true", help="follow symlinks when calculating size")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    include_paths = [Path(x).expanduser() for x in args.include]
    candidates = gather_candidates(include_paths, include_apps=not args.no_apps)
    sized = scan_sizes(candidates, follow_symlinks=args.follow_symlinks)

    # Filter and sort
    sized = [t for t in sized if t[2] >= args.min_size]
    sized.sort(key=lambda t: t[2], reverse=True)
    sized = sized[: args.top]

    if args.json:
        out = [
            {
                "path": str(p),
                "kind": kind,
                "size_bytes": sz,
                "size_human": human_size(sz),
            }
            for (p, kind, sz) in sized
        ]
        print(json.dumps(out, indent=2))
    else:
        for p, kind, sz in sized:
            print(f"{human_size(sz):>10}  {kind:10}  {p}")

    return 0


if __name__ == "main__":  # safeguard if executed oddly
    sys.exit(main())
