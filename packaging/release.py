"""Bundle the tested Windows portable folder, Linux script and SHA-256 checksums."""

import hashlib
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
BUNDLE = DIST / "apiMgr"


def main():
    for name in ("API-Manager.exe", "apimgr.exe", "_internal"):
        if not (BUNDLE / name).exists():
            raise SystemExit("Build packaging/windows.spec before creating the release.")

    portable = DIST / "apiMgr-windows-x64.zip"
    linux = DIST / "apimgr.py"
    with zipfile.ZipFile(portable, "w", zipfile.ZIP_DEFLATED) as archive:
        for f in sorted(BUNDLE.rglob("*")):
            if f.is_file():
                rel = f.relative_to(BUNDLE)
                if rel.parts[0] not in ("_internal", "API-Manager.exe", "apimgr.exe"):
                    raise ValueError(f"Unexpected bundle entry: {rel}")
                if f.name in (".key", ".env") or f.suffix.lower() in (".api", ".apimgr", ".pem"):
                    raise ValueError(f"Unexpected private file: {rel}")
                archive.write(f, Path("apiMgr") / rel)
        for f in ("README.md", "packaging/README.md", "docs/guide.md", "skills/apimgr/SKILL.md"):
            archive.write(ROOT / f, "apiMgr/" + f)
        for f in sorted((ROOT / "docs/images").glob("*.png")):
            archive.write(f, "apiMgr/docs/images/" + f.name)
    shutil.copyfile(ROOT / "apimgr.py", linux)
    sums = [f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in (portable, linux)]
    (DIST / "SHA256SUMS.txt").write_bytes("".join(sums).encode("ascii"))


if __name__ == "__main__":
    main()
