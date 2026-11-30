# PyInstaller spec: one folder holding two programs that share their libraries.
#   Course Summarizer.exe         the windowed app (ui/)
#   course-summarizer-cli.exe     main.py, which the app runs for each summary (and anyone can run from a terminal)
# Build with packaging/build.ps1, or: pyinstaller packaging/course_summarizer.spec --noconfirm
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "src" / "__init__.py").read_text()).group(1)
ICON = str(ROOT / "assets" / "icon" / "app.ico")

datas = [
    (str(ROOT / "assets" / "fonts"), "assets/fonts"),
    (str(ROOT / "assets" / "icon"), "assets/icon"),
    (str(ROOT / "cluster"), "cluster"),  # copied byte for byte, so the scripts keep their LF line endings
]
# Qt pieces the app never uses, and Tk (the old UI)
never = ["tkinter", "_tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml",
         "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.QtMultimedia", "PySide6.QtNetwork", "PySide6.Qt3DCore",
         "PySide6.QtCharts", "PySide6.QtDataVisualization", "matplotlib.backends.backend_qtagg",
         "matplotlib.backends.backend_tkagg", "IPython", "pytest"]

app = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    datas=datas + collect_data_files("imageio_ffmpeg", subdir="binaries"),  # ffmpeg.exe for transcription
    hiddenimports=collect_submodules("keyring.backends") + ["win32ctypes.core"],
    excludes=never,
)
cli = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=collect_submodules("keyring.backends") + ["win32ctypes.core"],
    excludes=never + ["PySide6", "shiboken6", "imageio_ffmpeg"],
)

# Qt files that come along with QtGui/QtWidgets but that a widgets app doesn't load
UNUSED_QT = re.compile(r"PySide6[\\/](opengl32sw|Qt6(Qml\w*|Quick\w*|Pdf|VirtualKeyboard|Network|OpenGL)\.dll"
                       r"|translations[\\/]|plugins[\\/](platforminputcontexts|networkinformation|tls|generic)[\\/])",
                       re.I)
app.binaries = [b for b in app.binaries if not UNUSED_QT.search(b[0])]
app.datas = [d for d in app.datas if not UNUSED_QT.search(d[0])]

app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="Course Summarizer", icon=ICON,
              console=False, upx=False, version=None)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="course-summarizer-cli", icon=ICON,
              console=True, upx=False)

COLLECT(app_exe, app.binaries, app.datas, cli_exe, cli.binaries, cli.datas, name="Course Summarizer", upx=False)
