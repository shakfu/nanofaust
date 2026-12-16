#!/usr/bin/env python3
"""Provision a Faust prefix with the static LLVM-enabled libfaust.

Fills thirdparty/faust (build inputs, not committed) with:
    lib/libfaustwithllvm.a   prebuilt libfaust + LLVM (official release)
    include/faust/           headers

With --libraries it also refreshes the vendored Faust *.lib libraries in
src/nanofaust/libraries (committed; embedded/ holds the embedded-target
platform.lib). Use it on macOS after a version bump: the macOS DMG has 55
libraries, while the Linux source tarball lacks dx7.lib and the legacy ones (45).

Sources:
    default       download the official Faust release for this platform
    --from DIR    copy from an existing install prefix (lib/, include/, share/)

Windows is not supported: the prebuilt libfaustwithllvm.lib has MSVC ABI
mismatches (see cyfaust CMakeLists.txt).
"""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

FAUST_VERSION = "2.95.5"
RELEASES = f"https://github.com/grame-cncm/faust/releases/download/{FAUST_VERSION}"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PREFIX = ROOT / "thirdparty" / "faust"
LIBRARIES = ROOT / "src" / "nanofaust" / "libraries"
REFRESH_LIBRARIES = False  # set by --libraries
STATICLIB = "libfaustwithllvm.a"


def log(msg: str) -> None:
    print(f"setup_faust: {msg}", flush=True)


def download(url: str, dest: Path) -> Path:
    log(f"downloading {url}")
    out = dest / url.rsplit("/", 1)[-1]
    with urllib.request.urlopen(url) as r, open(out, "wb") as f:
        shutil.copyfileobj(r, f)
    return out


def copy_libraries(src: Path, dst: Path) -> None:
    """Replace dst with src/*.lib and src/embedded/*.lib; examples/ is left out."""
    if dst.exists():
        shutil.rmtree(dst)
    for sub in ("", "embedded"):
        (dst / sub).mkdir(parents=True)
        for f in (src / sub).glob("*.lib"):
            shutil.copy2(f, dst / sub)


def install(lib: Path, headers: Path, libraries: Path, prefix: Path) -> None:
    for p in (lib, headers, libraries):
        if not p.exists():
            sys.exit(f"setup_faust: missing {p}")
    if prefix.exists():
        shutil.rmtree(prefix)
    (prefix / "lib").mkdir(parents=True)
    shutil.copy2(lib, prefix / "lib" / STATICLIB)
    shutil.copytree(headers, prefix / "include" / "faust")
    log(f"installed faust {FAUST_VERSION} prefix at {prefix}")
    if REFRESH_LIBRARIES:
        copy_libraries(libraries, LIBRARIES)
        log(f"refreshed {LIBRARIES.relative_to(ROOT)}")


def from_prefix(src: Path, prefix: Path) -> None:
    install(
        src / "lib" / STATICLIB,
        src / "include" / "faust",
        src / "share" / "faust",
        prefix,
    )


def from_darwin(tmp: Path, prefix: Path) -> None:
    arch = "arm64" if platform.machine() == "arm64" else "x64"
    dmg = download(f"{RELEASES}/Faust-{FAUST_VERSION}-{arch}.dmg", tmp)
    mnt = tmp / "mnt"
    mnt.mkdir()
    subprocess.run(
        [
            "hdiutil",
            "attach",
            "-nobrowse",
            "-readonly",
            "-mountpoint",
            str(mnt),
            str(dmg),
        ],
        check=True,
    )
    try:
        from_prefix(mnt / f"Faust-{FAUST_VERSION}", prefix)
    finally:
        subprocess.run(["hdiutil", "detach", str(mnt)], check=True)


def extract_tar(archive: Path, dest: Path) -> None:
    with tarfile.open(archive) as t:
        if sys.version_info >= (3, 12):
            t.extractall(dest, filter="data")
        else:
            t.extractall(dest)


def from_linux(tmp: Path, prefix: Path) -> None:
    # The Linux zip holds lib/ only; headers and libraries come from the
    # source tarball.
    arch = "aarch64" if platform.machine() in ("aarch64", "arm64") else "x86_64"
    zdir, sdir = tmp / "zip", tmp / "src"
    zdir.mkdir()
    sdir.mkdir()
    with zipfile.ZipFile(download(f"{RELEASES}/libfaust-ubuntu-{arch}.zip", tmp)) as z:
        z.extractall(zdir)
    extract_tar(download(f"{RELEASES}/faust-{FAUST_VERSION}.tar.gz", tmp), sdir)
    src = sdir / f"faust-{FAUST_VERSION}"
    headers = src / "architecture" / "faust"
    # libfaust.h is not under architecture/ in the source tree.
    shutil.copy2(
        src / "compiler" / "generator" / "libfaust.h", headers / "dsp" / "libfaust.h"
    )
    install(zdir / "lib" / STATICLIB, headers, src / "libraries", prefix)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--from", dest="src", type=Path, help="copy from an existing faust prefix"
    )
    p.add_argument(
        "--prefix", type=Path, default=DEFAULT_PREFIX, help="destination prefix"
    )
    p.add_argument("--force", action="store_true", help="reinstall if already present")
    p.add_argument(
        "--libraries", action="store_true", help="also refresh src/nanofaust/libraries"
    )
    args = p.parse_args()
    global REFRESH_LIBRARIES
    REFRESH_LIBRARIES = args.libraries

    if (args.prefix / "lib" / STATICLIB).exists() and not args.force:
        log(f"{args.prefix / 'lib' / STATICLIB} exists; use --force to reinstall")
        return
    if args.src:
        from_prefix(args.src.expanduser().resolve(), args.prefix)
        return
    with tempfile.TemporaryDirectory() as d:
        system = platform.system()
        if system == "Darwin":
            from_darwin(Path(d), args.prefix)
        elif system == "Linux":
            from_linux(Path(d), args.prefix)
        else:
            sys.exit(f"setup_faust: unsupported platform {system}")


if __name__ == "__main__":
    main()
