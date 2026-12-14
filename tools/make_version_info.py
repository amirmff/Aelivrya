"""Emit the Windows version resource PyInstaller embeds in the exe.

Run from anywhere: the repository root is derived from this file's location.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.version import VERSION

parts = [int(p) for p in (VERSION.split(".") + ["0", "0", "0"])[:4]]
quad = f"{parts[0]}, {parts[1]}, {parts[2]}, {parts[3]}"

content = f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({quad}),
    prodvers=({quad}),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'amirmff'),
        StringStruct('FileDescription', 'Aelivrya - VPN Share'),
        StringStruct('FileVersion', '{VERSION}'),
        StringStruct('InternalName', 'Aelivrya'),
        StringStruct('LegalCopyright', 'MIT - based on Unteonm/VPNShare'),
        StringStruct('OriginalFilename', 'Aelivrya.exe'),
        StringStruct('ProductName', 'Aelivrya'),
        StringStruct('ProductVersion', '{VERSION}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""

target = ROOT / "build" / "version_info.txt"
target.parent.mkdir(exist_ok=True)
target.write_text(content, encoding="utf-8")
print(f"{target} for {VERSION}")
