"""Smoke-test the extracted Windows distribution without touching the user's vault."""

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def main():
    archive = Path(__file__).resolve().parents[1] / "dist/apiMgr-windows-x64.zip"
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        env = {**os.environ, "LOCALAPPDATA": str(base / "user")}
        with zipfile.ZipFile(archive) as z:
            z.extractall(base)
        exe = base / "apiMgr/apimgr.exe"

        def run(*args, data=None):
            return subprocess.run(
                [exe, *args],
                cwd=base,
                env=env,
                input=data,
                capture_output=True,
                encoding="utf-8",
                check=True,
                timeout=20,
            ).stdout

        assert not run("list")
        run("add", "sample", "--stdin", "--source", "demo", data="fake-portable-key\n")
        assert run("list").strip() == "sample.api"
        assert "fake-portable-key" not in run("info", "sample")
        assert "sample.api" in run("agent", "sample")
        assert b"fake-portable-key" not in (base / "user/apiMgr/sample.api").read_bytes()
        run(
            "run",
            "sample",
            "TEST_SAMPLE_KEY",
            "--",
            sys.executable,
            "-I",
            "-c",
            "import os;assert os.environ['TEST_SAMPLE_KEY']=='fake-portable-key'",
        )
        run(
            "pipe",
            "sample",
            "--",
            sys.executable,
            "-I",
            "-c",
            "import sys;assert sys.stdin.read()=='fake-portable-key'",
        )
        run("delete", "sample", data="sample.api\n")
        assert not run("list")
        print("Portable CLI passed")


if __name__ == "__main__":
    main()
