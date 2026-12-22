"""Builds dist/CarnivalAgent-X.Y.Z(.exe): uv run python packaging/build.py

The version from pyproject.toml goes into the file name and into the Windows file properties.
"""

import re
import tomllib
from pathlib import Path

import PyInstaller.__main__

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3F, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable("040904B0", [
      StringStruct("CompanyName", "Fgeeha"),
      StringStruct("FileDescription", "CarnivalAgent"),
      StringStruct("FileVersion", "{version}"),
      StringStruct("InternalName", "CarnivalAgent"),
      StringStruct("OriginalFilename", "{name}.exe"),
      StringStruct("ProductName", "CarnivalAgent"),
      StringStruct("ProductVersion", "{version}")])]),
    VarFileInfo([VarStruct("Translation", [0x0409, 1200])])
  ]
)
"""


def version_info(version: str, name: str) -> str:
    """The PyInstaller version file; Windows wants exactly four numbers."""
    numbers = [int(n) for n in re.findall(r"\d+", version)[:3]]
    return VERSION_INFO.format(numbers=tuple((numbers + [0] * 4)[:4]), version=version, name=name)


def main() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = project["version"]
    name = f"CarnivalAgent-{version}"
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    info = build / "version_info.txt"
    info.write_text(version_info(version, name), encoding="utf-8")
    PyInstaller.__main__.run([
        "--noconfirm", "--onefile", "--windowed", "--name", name,
        "--icon", str(ROOT / "src" / "carnival_agent" / "icon.ico"),
        "--version-file", str(info),
        "--copy-metadata", "carnival-agent",  # the updater reads the version from it
        "--collect-data", "carnival_agent",  # icon.ico for the window
        "--distpath", str(ROOT / "dist"), "--workpath", str(build), "--specpath", str(build),
        str(HERE / "launcher.py"),
    ])


if __name__ == "__main__":
    main()
