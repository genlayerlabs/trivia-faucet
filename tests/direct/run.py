"""Run the direct tests against the GenVM runtime the contracts are deployed with.

Requires Python 3.12+, genlayer-test 0.30 or newer and the authenticated GitHub CLI. The first run
caches the public GenVM Manager release; no network is needed after that.
"""
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import zipfile

from gltest.direct import sdk_loader

VERSION = "v0.6.0-rc19"
PINS = {
    "py-genlayer": "kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0",
    "py-lib-genlayer-std": "0v3kztgqgdtwb1v6vape1jcwgf5tbtbdtvymrgnmqg8wf984wjcg",
}


def main():
    root = Path(__file__).resolve().parents[2]
    cache = Path(sdk_loader.CACHE_DIR)
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / f"genvm-universal-{VERSION}.tar.xz"
    if not archive.exists():
        temporary = archive.with_suffix(".download")
        subprocess.run(
            ["gh", "release", "download", VERSION, "--repo", "genlayerlabs/genvm-manager",
             "--pattern", "genvm-universal.tar.xz", "--output", str(temporary), "--clobber"],
            check=True,
        )
        temporary.replace(archive)
    targets = {
        f"runners/{kind}/{pin[:2]}/{pin[2:]}.zip": cache / "extracted" / VERSION / kind / pin
        for kind, pin in PINS.items()
    }
    missing = {name: target for name, target in targets.items() if not target.is_dir()}
    if missing:
        # Manager releases ship ZIP runners; gltest's own downloader only knows the
        # older TAR layout, so unpack the pinned runners into its cache directly.
        with tarfile.open(archive, "r|xz") as bundle:
            for member in bundle:
                if member.name in missing:
                    with zipfile.ZipFile(io.BytesIO(bundle.extractfile(member).read())) as runner:
                        runner.extractall(missing[member.name])
        if any(not target.is_dir() for target in targets.values()):
            raise RuntimeError("Pinned runner missing from the GenVM Manager release")
    os.chdir(root)
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    import pytest

    return pytest.main(["-p", "gltest.direct.pytest_plugin", "tests/direct", "-q", *sys.argv[1:]])


if __name__ == "__main__":
    raise SystemExit(main())
