# Build with "python -m PyInstaller packaging/windows.spec" from the project root.
from pathlib import Path
from importlib.metadata import distribution
import sys

root = Path(SPECPATH).parent
licenses = [(str(Path(sys.base_prefix) / "LICENSE.txt"), "licenses/python")]
for name in ("cryptography", "cffi", "pycparser"):
    dist = distribution(name)
    for item in dist.files:
        if item.name.startswith("LICENSE"):
            licenses.append((str(dist.locate_file(item)), "licenses/" + name))

analysis = Analysis([str(root / "apimgr.py")], datas=licenses)
pyz = PYZ(analysis.pure)


def launcher(name, console):
    return EXE(
        pyz, analysis.scripts, [], name=name, console=console, exclude_binaries=True, upx=False
    )


cli = launcher("apimgr", True)
gui = launcher("API-Manager", False)
bundle = COLLECT(
    cli, gui, analysis.binaries, analysis.datas, name="apiMgr", upx=False
)
