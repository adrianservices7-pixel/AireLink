import multiprocessing
import sys


def main():
    from PySide6.QtCore import QLockFile, QStandardPaths
    from PySide6.QtWidgets import QApplication

    from airelink.ui import Window

    app = QApplication(sys.argv)
    app.setApplicationName("AireLink")
    app.setStyle("Fusion")
    lock = QLockFile(
        QStandardPaths.writableLocation(QStandardPaths.TempLocation)
        + "/airelink-session.lock"
    )
    if not lock.tryLock(50):
        return
    w = Window()
    if "--self-test" in sys.argv:
        from PySide6.QtCore import Qt, QTimer

        from airelink.mirror import HELPER
        from airelink.model import ASSETS, DATA

        w.setAttribute(Qt.WA_DontShowOnScreen)

        def check():
            report = [
                w.diag.text(),
                w.hardware.text(),
                w.network.text(),
                f"Mirror {HELPER.exists()}",
                f"SVG {(ASSETS / 'airelink.svg').exists()}",
            ]
            DATA.mkdir(exist_ok=True, parents=True)
            (DATA / "self-test.txt").write_text("\n".join(report), encoding="utf-8")
            w.close()

        w.page(2)
        QTimer.singleShot(9500, check)
    w.show()
    app.exec()
    lock.unlock()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if len(sys.argv) > 1 and sys.argv[1] == "--airplay-worker":
        from airelink.worker import run

        sys.exit(run(sys.argv[2:]))
    main()
