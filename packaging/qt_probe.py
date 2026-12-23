"""Diagnostic: print how PyQt5 resolves its bundled Qt paths in this process."""
import os
import sys

import PyQt5
import PyQt5.QtCore as QtCore
from PyQt5.QtCore import QCoreApplication, QLibraryInfo

print("exe:", sys.executable)
print("cwd:", os.getcwd())
print("qtcore file:", QtCore.__file__)
print("pyqt5 dir:", os.path.dirname(QtCore.__file__))
pkg_dir = os.path.dirname(QtCore.__file__)
for cand in ("Qt5", "Qt"):
    p = os.path.join(pkg_dir, cand)
    print(f"  {cand} exists={os.path.isdir(p)} {p}")
print("sys.path:", sys.path)
print("PYTHONPATH env:", os.environ.get("PYTHONPATH"))
print("CSL env:", {k: v for k, v in os.environ.items() if k.startswith("CSL")})
app = QCoreApplication(sys.argv)
print("PrefixPath:", QLibraryInfo.location(QLibraryInfo.PrefixPath))
print("PluginsPath:", QLibraryInfo.location(QLibraryInfo.PluginsPath))
print("TranslationsPath:", QLibraryInfo.location(QLibraryInfo.TranslationsPath))
