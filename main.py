import os
from pathlib import Path
import sys
import traceback

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
# Keep the runtime's search paths local to this process.
dll_dirs = []
if sys.platform == "win32":
    for directory in (
        ROOT / "runtime/Lib/site-packages/PySide6",
        ROOT / "runtime/Lib/site-packages/shiboken6",
    ):
        if directory.is_dir():
            dll_dirs.append(os.add_dll_directory(str(directory)))
from PySide6 import QtCore as C, QtWidgets as W
from dvc.core import DATA, Library, Store, library_dir
from dvc.window import Window
from dvc.widgets import init_style


def run():
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.CreateMutexW(None, False, r"Local\DotaVoiceControl.Session")
    app = W.QApplication(sys.argv)
    app.setApplicationName("Dota Voice Control")
    DATA.mkdir(parents=True, exist_ok=True)
    lock = C.QLockFile(str(DATA / "application.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        W.QMessageBox.information(
            None,
            "Dota Voice Control",
            "Приложение уже запущено. Откройте его через значок в системном трее.",
        )
        return 0
    init_style(app)
    library = Library(library_dir())
    store = Store(library)
    window = Window(store)
    app.aboutToQuit.connect(window.shutdown)
    if "--tray" not in sys.argv or not window.tray.isVisible():
        window.show()
    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(run())
    except Exception:
        DATA.mkdir(parents=True, exist_ok=True)
        dest = DATA / "startup-error.txt"
        dest.write_text(traceback.format_exc(), encoding="utf8")
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None, "Подробности ошибки записаны в " + str(dest), "Dota Voice Control", 16
            )
        raise
