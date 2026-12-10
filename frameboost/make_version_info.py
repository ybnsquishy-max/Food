"""Writes version_info.txt: the name, description and version Windows shows in the .exe's Properties > Details.
Used by the build (pyinstaller --version-file). Run: python make_version_info.py [build number]"""
import sys

from frameboost import APP_NAME, __version__

build = int(sys.argv[1]) if len(sys.argv) > 1 else 0
nums = tuple(int(x) for x in __version__.split(".")[:3]) + (build,)
text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', '{APP_NAME}'),
      StringStruct('FileDescription', '{APP_NAME} - free, reversible gaming optimizer for Windows'),
      StringStruct('FileVersion', '{".".join(map(str, nums))}'),
      StringStruct('InternalName', '{APP_NAME}'),
      StringStruct('LegalCopyright', 'Open source: github.com/ybnsquishy-max/Food'),
      StringStruct('OriginalFilename', '{APP_NAME}.exe'),
      StringStruct('ProductName', '{APP_NAME}'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
with open("version_info.txt", "w", encoding="utf-8") as f:
    f.write(text)
print(text)
