"""Application entry point for Youtube-JOMB."""
from __future__ import annotations

import sys
import traceback


def main() -> int:
    try:
        from qt_app import main as qt_main
        return qt_main()
    except ModuleNotFoundError as exc:
        if exc.name == "PySide6":
            print("No se pudo iniciar: instala las dependencias con python -m pip install -r requirements.txt")
            return 1
        print(f"No se pudo iniciar la app: {exc}")
        traceback.print_exc()
        return 1
    except Exception as exc:
        print(f"No se pudo iniciar la app: {exc!r}")
        traceback.print_exc()
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            app = QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(
                None,
                "No se pudo iniciar Youtube-JOMB",
                "La app tuvo un problema al iniciar. Vuelve a abrirla; si continúa, reinstala sus dependencias.",
            )
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
