# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Capture Studio Lite (optimised v1.1.0+).

Build modes (set env CSL_ONEFILE=1 for the portable single-file EXE):
  onedir (installer payload, fast start - no _MEI extraction on every launch):
      pyinstaller --noconfirm --clean --distpath dist packaging/CaptureStudioLite.spec
  onefile (portable EXE):
      CSL_ONEFILE=1 pyinstaller --noconfirm --clean --distpath dist_portable packaging/CaptureStudioLite.spec

Only QtCore/QtGui/QtWidgets are imported by the app. Unused PyQt5 modules,
stdlib modules, Qt DLLs/plugins/translations and Pillow extensions are
excluded/pruned to shrink both artifacts and cut memory and start-up time.
UPX stays off (avoids decompression delay and antivirus false positives).
"""

import os
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
SRC = os.path.join(ROOT, "src")
ICON = os.path.join(ROOT, "installer", "capture_studio.ico")
ONEFILE = os.environ.get("CSL_ONEFILE") == "1"

# --- unused PyQt5 modules (app imports only QtCore, QtGui, QtWidgets) ---
QT_EXCLUDES = [
    "PyQt5.QtBluetooth",
    "PyQt5.QtDBus",
    "PyQt5.QtDesigner",
    "PyQt5.QtHelp",
    "PyQt5.QtLocation",
    "PyQt5.QtMultimedia",
    "PyQt5.QtMultimediaWidgets",
    "PyQt5.QtNetwork",
    "PyQt5.QtNfc",
    "PyQt5.QtOpenGL",
    "PyQt5.QtPositioning",
    "PyQt5.QtPrintSupport",
    "PyQt5.QtQml",
    "PyQt5.QtQuick",
    "PyQt5.QtQuick3D",
    "PyQt5.QtQuickWidgets",
    "PyQt5.QtRemoteObjects",
    "PyQt5.QtSensors",
    "PyQt5.QtSerialPort",
    "PyQt5.QtSql",
    "PyQt5.QtSvg",
    "PyQt5.QtTest",
    "PyQt5.QtTextToSpeech",
    "PyQt5.QtWebChannel",
    "PyQt5.QtWebEngine",
    "PyQt5.QtWebEngineCore",
    "PyQt5.QtWebEngineWidgets",
    "PyQt5.QtWebSockets",
    "PyQt5.QtWinExtras",
    "PyQt5.QtX11Extras",
    "PyQt5.QtXml",
    "PyQt5.QtXmlPatterns",
]

# --- unused Python standard library modules ---
# NOTE: zipfile, shutil, pathlib, urllib.parse and ipaddress are kept because PyInstaller's
# pyi_rth_inspect runtime hook imports zipfile at startup (via dataclasses -> inspect).
# src/updater.py uses urllib.request over HTTPS + subprocess + tempfile/shutil for the detached
# update helper, so everything those modules import (http, email, ssl, socket, subprocess,
# hashlib, bisect, quopri, random, calendar, getpass, mimetypes, nturl2path, stringprep,
# unicodedata) must NOT be excluded.
STDLIB_EXCLUDES = [
    "unittest", "pydoc", "pydoc_data", "tkinter", "_tkinter", "turtle", "turtledemo",
    "xml", "xmlrpc",
    "bz2", "_bz2", "lzma", "_lzma", "gzip", "tarfile",
    "statistics", "fractions", "decimal", "_decimal",
    "csv", "colorsys", "shlex", "tracemalloc", "argparse",
    "asyncio", "concurrent", "multiprocessing", "webbrowser", "socketserver",
    "imaplib", "poplib", "smtplib", "telnetlib", "wsgiref", "curses", "dbm",
    "doctest", "ensurepip", "idlelib", "lib2to3", "pdb", "profile", "pstats",
    "shelve", "venv", "wave", "xdrlib", "zoneinfo",
]

# --- Pillow: only the GaussianBlur path (Image + ImageFilter + _imaging) is needed ---
KEEP_PIL = {
    "PIL",
    "PIL.Image",
    "PIL.ImageFilter",
    "PIL.ImageMode",
    "PIL.ImageColor",
    "PIL.ImageFile",
    "PIL.ImagePalette",
    "PIL.ImageOps",
    "PIL.ImageChops",
    "PIL.ImageSequence",
    "PIL.ImageTransform",
    "PIL.ExifTags",
    "PIL.TiffTags",
    "PIL._binary",
    "PIL._deprecate",
    "PIL._imaging",
    "PIL._util",
    "PIL._typing",
    "PIL._version",
    "PIL.features",
}

PIL_PLUGIN_EXCLUDES = [
    "PIL.AvifImagePlugin", "PIL.BlpImagePlugin", "PIL.BmpImagePlugin", "PIL.BufrStubImagePlugin",
    "PIL.CurImagePlugin", "PIL.DcxImagePlugin", "PIL.DdsImagePlugin", "PIL.EpsImagePlugin",
    "PIL.FitsImagePlugin", "PIL.FliImagePlugin", "PIL.FpxImagePlugin", "PIL.FtexImagePlugin",
    "PIL.GbrImagePlugin", "PIL.GifImagePlugin", "PIL.GimpGradientFile", "PIL.GimpPaletteFile",
    "PIL.GribStubImagePlugin", "PIL.Hdf5StubImagePlugin", "PIL.IcnsImagePlugin", "PIL.IcoImagePlugin",
    "PIL.ImImagePlugin", "PIL.ImtImagePlugin", "PIL.IptcImagePlugin", "PIL.Jpeg2KImagePlugin",
    "PIL.JpegImagePlugin", "PIL.JpegPresets", "PIL.McIdasImagePlugin", "PIL.MicImagePlugin",
    "PIL.MpegImagePlugin", "PIL.MpoImagePlugin", "PIL.MspImagePlugin", "PIL.PaletteFile",
    "PIL.PalmImagePlugin", "PIL.PcdImagePlugin", "PIL.PcxImagePlugin", "PIL.PdfImagePlugin",
    "PIL.PdfParser", "PIL.PixarImagePlugin", "PIL.PngImagePlugin", "PIL.PpmImagePlugin",
    "PIL.PsdImagePlugin", "PIL.QoiImagePlugin", "PIL.SgiImagePlugin", "PIL.SpiderImagePlugin",
    "PIL.SunImagePlugin", "PIL.TgaImagePlugin", "PIL.TiffImagePlugin", "PIL.WebPImagePlugin",
    "PIL.WmfImagePlugin", "PIL.XVThumbImagePlugin", "PIL.XbmImagePlugin", "PIL.XpmImagePlugin",
    "PIL.ImageTk", "PIL.ImageQt", "PIL.ImageShow", "PIL.ImageCms", "PIL.ImageWin",
]

# --- DLLs / plugins / translations never loaded by this app ---
DROP_BIN_NAMES = {
    "opengl32sw.dll", "d3dcompiler_47.dll", "libegl.dll", "libglesv2.dll",
    "qt5quick.dll", "qt5quickwidgets.dll", "qt5qml.dll", "qt5qmlmodels.dll",
    "qt5network.dll", "qt5dbus.dll", "qt5svg.dll", "qt5websockets.dll",
    "qt5webchannel.dll", "qt5xml.dll", "qt5printsupport.dll", "qt5sql.dll",
    "qt5test.dll", "qt5multimedia.dll", "qt5opengl.dll",
    "pyexpat.pyd", "_elementtree.pyd", "_decimal.pyd", "_bz2.pyd", "_lzma.pyd", "unicodedata.pyd",
    "_avif.cp311-win_amd64.pyd", "_webp.cp311-win_amd64.pyd",
    "_imagingcms.cp311-win_amd64.pyd", "_imagingtk.cp311-win_amd64.pyd",
}
KEEP_QT_PLUGINS = {
    # Windows release set
    "qwindows.dll", "qoffscreen.dll", "qminimal.dll", "qwindowsvistastyle.dll",
    "qico.dll", "qjpeg.dll", "qwebp.dll", "qgif.dll",
    # Linux equivalents (only used for local smoke builds; absent on Windows)
    "libqoffscreen.so", "libqxcb.so", "libqminimal.so",
}

# PyQt5 5.15 wheels bundle an old Visual C++ runtime (14.26, VS2019) under PyQt5/Qt5/bin.
# Loading that old msvcp140.dll first mixes it with the newer vcruntime140.dll/python311.dll
# and causes intermittent 0xC0000005 access violations on startup. Drop the PyQt5 copies and
# ship one consistent, newer set from the build machine's System32 at the archive root instead.
CRT_DLLS = {
    "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
    "vcruntime140.dll", "vcruntime140_1.dll", "concrt140.dll",
}


def should_drop(entry_name: str) -> bool:
    n = entry_name.replace("\\", "/").lower()
    base = n.rsplit("/", 1)[-1]
    if base in DROP_BIN_NAMES:
        return True
    if "pyqt5/" in n and base in CRT_DLLS:
        return True
    if "/qt5/translations/" in n:
        return True
    if "/qt5/plugins/" in n:
        if base.startswith("libq") and base.endswith(".so"):
            return base not in KEEP_QT_PLUGINS
        return base not in KEEP_QT_PLUGINS
    if n.startswith("pil/"):
        # Keep only the _imaging extension used by ImageFilter.GaussianBlur.
        if base.startswith("_") and not (base == "_imaging" or base.startswith("_imaging.")):
            return True
    return False


# --- Guard against PyInstaller's QtLibraryInfo occasionally failing / resolving a wrong Qt prefix ---
# On some CI runs the isolated probe subprocess cannot import PyQt5.QtCore or reports
# <python>/plugins instead of <site-packages>/PyQt5/Qt5/plugins, which makes PyInstaller's
# Qt hooks fail ("Qt plugin directory ... does not exist!") or silently skip PyQt5's
# hiddenimports (pkgutil, PyQt5.sip). Validate the Qt info against the actual PyQt5 package
# and rebuild it from a plain probe subprocess if needed.
def _ensure_qt_locations():
    try:
        import importlib.util
        import json as _json
        import pathlib
        import subprocess as _sp
        from PyInstaller.utils.hooks import qt as _pqt

        info = _pqt.get_qt_library_info("PyQt5")
        spec = importlib.util.find_spec("PyQt5")
        if not spec or not spec.submodule_search_locations:
            return
        pkg_dir = None
        qt5 = None
        for cand_pkg in list(spec.submodule_search_locations):
            cand = os.path.join(cand_pkg, "Qt5")
            if os.path.isdir(os.path.join(cand, "plugins")):
                pkg_dir = cand_pkg
                qt5 = cand
                break
        if not qt5:
            return
        try:
            cur_loc = getattr(info, "location", None)
        except Exception:
            cur_loc = None
        cur_ver = getattr(info, "version", None)
        cur_ok = (
            isinstance(cur_loc, dict)
            and os.path.isdir(str(cur_loc.get("PluginsPath", "")))
            and os.path.isdir(str(cur_loc.get("TranslationsPath", "")))
            and cur_ver is not None
        )
        if cur_ok:
            return
        probe = (
            "import json\n"
            "from PyQt5.QtCore import QLibraryInfo as Q\n"
            "names = ['PrefixPath','DocumentationPath','HeadersPath','LibrariesPath','BinariesPath',"
            "'PluginsPath','ImportsPath','Qml2ImportsPath','ArchDataPath','DataPath','TranslationsPath',"
            "'ExamplesPath','TestsPath','SettingsPath']\n"
            "loc = {}\n"
            "for n in names:\n"
            "    try:\n"
            "        loc[n] = Q.location(getattr(Q, n))\n"
            "    except Exception:\n"
            "        pass\n"
            "print(json.dumps({'version': Q.version().segments(), 'location': loc}))\n"
        )
        probed = None
        try:
            res = _sp.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=60)
            if res.returncode == 0 and res.stdout.strip():
                probed = _json.loads(res.stdout.strip().splitlines()[-1])
        except Exception:
            probed = None
        if probed and probed.get("version"):
            version = probed["version"]
            loc = dict(probed.get("location") or {})
        else:
            version = [5, 15, 2]
            loc = {}
        if not os.path.isdir(str(loc.get("PluginsPath", ""))):
            loc.update({
                "PrefixPath": qt5,
                "BinariesPath": os.path.join(qt5, "bin"),
                "LibrariesPath": os.path.join(qt5, "lib"),
                "PluginsPath": os.path.join(qt5, "plugins"),
                "TranslationsPath": os.path.join(qt5, "translations"),
                "DataPath": qt5,
                "LibraryExecutablesPath": os.path.join(qt5, "bin"),
            })
        info.version = version
        info.is_debug_build = False
        info.location = loc
        info.package_location = pathlib.Path(pkg_dir).resolve()
        info.qt_inside_package = True
        info.qt_lib_dir = pathlib.Path(qt5, "bin").resolve()
        print("[capture-studio-lite] patched QtLibraryInfo: version=%s plugins=%s" % (version, loc.get("PluginsPath")))
    except Exception as _e:  # never let diagnostics break the build
        print("[capture-studio-lite] QtLibraryInfo check skipped: %r" % (_e,))


_ensure_qt_locations()

a = Analysis(
    [os.path.join(SRC, "main.py")],
    pathex=[SRC],
    binaries=[],
    datas=[],
    hiddenimports=[
        "updater",
        "update_dialog",
        "urllib.request",
        "urllib.error",
        "urllib.parse",
        "http.client",
        "email.message",
        "email.parser",
        "email.utils",
        "encodings.idna",
        "ssl",
        "socket",
        "subprocess",
        "tempfile",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=QT_EXCLUDES + STDLIB_EXCLUDES + PIL_PLUGIN_EXCLUDES,
    noarchive=False,
    optimize=0,
)

# Drop unused PIL pure modules collected by PyInstaller's PIL hook.
_before_pure = len(a.pure)
a.pure = [m for m in a.pure if (not m[0].startswith("PIL")) or (m[0] in KEEP_PIL)]

# Drop unused Qt DLLs/plugins/translations and Pillow extensions from binaries/datas.
_before_bins = len(a.binaries)
a.binaries = [b for b in a.binaries if not should_drop(b[0])]
_dropped_bins = _before_bins - len(a.binaries)
_before_datas = len(a.datas)
a.datas = [d for d in a.datas if not should_drop(d[0])]
_dropped_datas = _before_datas - len(a.datas)

print(
    f"[capture-studio-lite] spec pruning: pure {_before_pure}->{len(a.pure)}, "
    f"binaries dropped {_dropped_bins}, datas dropped {_dropped_datas}, onefile={ONEFILE}"
)

# Replace the bundled VC runtime with one consistent newer set from System32 (Windows builds).
_system_crt_dir = os.environ.get("CSL_SYSTEM_CRT_DIR", "")
if os.name == "nt" and _system_crt_dir and os.path.isdir(_system_crt_dir):
    for _crt in ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        _src = os.path.join(_system_crt_dir, _crt)
        if os.path.isfile(_src):
            a.binaries = [b for b in a.binaries if b[0].replace("\\", "/").lower() != _crt]
            a.binaries.append((_crt, _src, "BINARY"))
    print("[capture-studio-lite] system VC runtime added at archive root from " + _system_crt_dir)

pyz = PYZ(a.pure)

if ONEFILE:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="CaptureStudioLite",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=ICON if sys.platform.startswith("win") else None,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="CaptureStudioLite",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=ICON if sys.platform.startswith("win") else None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="CaptureStudioLite",
    )
