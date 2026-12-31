"""Youtube-JOMB desktop UI built with PySide6."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import re
import sys
from pathlib import Path

import webbrowser
from PySide6.QtCore import (
    QPoint,
    QPropertyAnimation,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    QEasingCurve,
    Slot,
)
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QImage, QPalette, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizeGrip,
    QSizePolicy,
    QSpacerItem,
    QVBoxLayout,
    QWidget,
)

import storage
from workers import AnalysisWorker, DownloadWorker
from consts import LOCAL_VERSION, GITHUB_REPO
from utils import is_newer_version, tiene_conexion


APP_NAME = "Youtube-JOMB"
AUDIO_QUALITIES = ["320 kb/s", "256 kb/s", "192 kb/s", "128 kb/s"]
ANALYSIS_TIMEOUT_MS = 25000


def resource_path(*parts: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base.joinpath(*parts)


def _icon(name: str) -> QIcon:
    path = resource_path("ui", "icons", name)
    return QIcon(str(path)) if path.is_file() else QIcon()


def _brand_icon() -> QIcon:
    for candidate in (
        resource_path("ui", "logos", "JOMB.svg"),
        resource_path("ui", "logos", "JOMB.webp"),
        resource_path("ui", "logos", "JOMB.png"),
    ):
        if candidate.is_file():
            icon = QIcon(str(candidate))
            if not icon.isNull():
                return icon
    return QIcon()


def _add_shadow(widget: QWidget, blur: int = 30, alpha: int = 85) -> None:
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(blur)
    shadow.setOffset(0, 9)
    shadow.setColor(QColor(0, 0, 0, alpha))
    widget.setGraphicsEffect(shadow)


def _apply_windows_backdrop(hwnd: int) -> str:
    """Apply Windows 11 Mica or Windows 10/11 Acrylic through native APIs."""
    if sys.platform != "win32":
        return "translucent"

    try:
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        window = wintypes.HWND(hwnd)

        dark = ctypes.c_int(1)
        set_dwm_attribute = dwmapi.DwmSetWindowAttribute
        set_dwm_attribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        set_dwm_attribute.restype = ctypes.c_long
        set_dwm_attribute(window, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        backdrop = ctypes.c_int(2)  # DWMSBT_MAINWINDOW (Mica)

        class Margins(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_int),
                ("right", ctypes.c_int),
                ("top", ctypes.c_int),
                ("bottom", ctypes.c_int),
            ]

        margins = Margins(-1, -1, -1, -1)
        dwmapi.DwmExtendFrameIntoClientArea.argtypes = [wintypes.HWND, ctypes.POINTER(Margins)]
        dwmapi.DwmExtendFrameIntoClientArea(window, ctypes.byref(margins))
        result = set_dwm_attribute(
            window, 38, ctypes.byref(backdrop), ctypes.sizeof(backdrop)
        )
        if result == 0:
            return "mica"

        class AccentPolicy(ctypes.Structure):
            _fields_ = [
                ("state", ctypes.c_int),
                ("flags", ctypes.c_int),
                ("gradient_color", ctypes.c_uint32),
                ("animation_id", ctypes.c_int),
            ]

        class CompositionData(ctypes.Structure):
            _fields_ = [
                ("attribute", ctypes.c_int),
                ("data", ctypes.c_void_p),
                ("size", ctypes.c_size_t),
            ]

        accent = AccentPolicy(4, 2, 0xA61A1028, 0)  # ACCENT_ENABLE_ACRYLICBLURBEHIND
        data = CompositionData(
            19,
            ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p),
            ctypes.sizeof(accent),
        )
        apply_composition = user32.SetWindowCompositionAttribute
        apply_composition.argtypes = [wintypes.HWND, ctypes.POINTER(CompositionData)]
        apply_composition.restype = ctypes.c_int
        return "acrylic" if apply_composition(window, ctypes.byref(data)) else "translucent"
    except Exception as exc:
        print(f"No se pudo activar el fondo Acrylic/Mica: {exc!r}")
        return "translucent"


class AlertDialog(QDialog):
    """Alerta modal tipo tarjeta emergente (éxito o error). Bloqueante hasta que el usuario la cierra."""

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        message: str,
        tone: str = "success",
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowIcon(_brand_icon())
        self.setModal(True)
        self.setMinimumWidth(420)
        self.setWindowFlags(
            self.windowFlags()
            & ~Qt.WindowType.WindowContextHelpButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(16)

        # Encabezado con ícono y título
        header_row = QHBoxLayout()
        header_row.setSpacing(12)

        icon_label = QLabel("✔" if tone == "success" else "✖")
        icon_label.setObjectName("alertIcon")
        icon_label.setFixedSize(28, 28)
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_row.addWidget(icon_label)

        title_label = QLabel(title)
        title_label.setObjectName("alertTitle")
        header_row.addWidget(title_label, 1)
        layout.addLayout(header_row)

        # Mensaje
        msg_label = QLabel(message)
        msg_label.setObjectName("alertMessage")
        msg_label.setWordWrap(True)
        msg_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        layout.addWidget(msg_label, 1)

        # Botón aceptar
        btn_ok = QPushButton("Aceptar")
        btn_ok.setObjectName("alertOk")
        btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ok.clicked.connect(self.accept)
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

        # Colores según tono
        if tone == "success":
            bg = QColor("#16a34a")
            text = QColor("#ffffff")
            icon_color = QColor("#ffffff")
        else:
            bg = QColor("#dc2626")
            text = QColor("#ffffff")
            icon_color = QColor("#ffffff")

        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: rgba(17, 13, 31, 230);
                border: 1px solid rgba(255, 255, 255, 40);
                border-radius: 16px;
            }}
            #alertIcon {{
                color: {icon_color.name()};
                font-weight: 800;
                font-size: 16pt;
                background-color: {bg.name()};
                border: none;
                border-radius: 14px;
            }}
            #alertTitle {{
                color: #f6f1ff;
                font-size: 12pt;
                font-weight: 700;
                background: transparent;
                border: none;
            }}
            #alertMessage {{
                color: #d3cae7;
                font-size: 10pt;
                background: transparent;
                border: none;
            }}
            #alertMessage[role="error"] {{
                color: #ff9aa7;
            }}
            QPushButton#alertOk {{
                min-height: 38px;
                min-width: 100px;
                color: #ffffff;
                background-color: #855ce0;
                border: 1px solid #a17bea;
                border-radius: 11px;
                font-weight: 600;
                font-size: 10pt;
            }}
            QPushButton#alertOk:hover {{
                background-color: #9870ed;
                border-color: #c0a8ff;
            }}
            QPushButton#alertOk:pressed {{
                background-color: #7049c5;
            }}
            """
        )

        # Aplicar rol de color al mensaje para tono error
        if tone == "error":
            msg_label.setProperty("role", "error")
            msg_label.style().unpolish(msg_label)
            msg_label.style().polish(msg_label)


class SettingsDialog(QDialog):
    """Diálogo de configuración: muestra versión y permite cambiar el tema."""

    def __init__(self, parent: "MainWindow"):
        super().__init__(parent)
        self.window = parent
        self.setWindowTitle("Configuración")
        self.setWindowIcon(_brand_icon())
        self.setMinimumWidth(420)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(18)

        title = QLabel("Configuración")
        title.setObjectName("settingsTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        ver_card = QFrame()
        ver_card.setObjectName("settingsCard")
        ver_layout = QVBoxLayout(ver_card)
        ver_layout.setContentsMargins(18, 16, 18, 16)
        ver_layout.setSpacing(10)

        ver_label = QLabel("Versión de la aplicación")
        ver_label.setProperty("role", "eyebrow")
        ver_layout.addWidget(ver_label)

        ver_value = QLabel(LOCAL_VERSION or "0.0.0")
        ver_value.setObjectName("settingsVersion")
        ver_layout.addWidget(ver_value)
        layout.addWidget(ver_card)

        theme_card = QFrame()
        theme_card.setObjectName("settingsCard")
        theme_layout = QVBoxLayout(theme_card)
        theme_layout.setContentsMargins(18, 16, 18, 16)
        theme_layout.setSpacing(10)

        theme_label = QLabel("Tema de la interfaz")
        theme_label.setProperty("role", "eyebrow")
        theme_layout.addWidget(theme_label)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["Oscuro", "Claro"])
        current = self.window._state.get("theme", "Oscuro")
        self.theme_combo.setCurrentText(current)
        theme_layout.addWidget(self.theme_combo)
        layout.addWidget(theme_card)

        # --- Actualizaciones ---
        update_card = QFrame()
        update_card.setObjectName("settingsCard")
        update_layout = QVBoxLayout(update_card)
        update_layout.setContentsMargins(18, 16, 18, 16)
        update_layout.setSpacing(10)

        update_label = QLabel("Actualizaciones de la aplicación")
        update_label.setProperty("role", "eyebrow")
        update_layout.addWidget(update_label)

        self.btn_check_updates = QPushButton("Buscar actualizaciones")
        self.btn_check_updates.setObjectName("updateButton")
        self.btn_check_updates.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_updates.clicked.connect(self._check_updates)
        update_layout.addWidget(self.btn_check_updates)

        self.update_status = QLabel("")
        self.update_status.setProperty("role", "small")
        self.update_status.setWordWrap(True)
        update_layout.addWidget(self.update_status)

        last_check = self.window._state.get("ultima_version_check", "")
        if last_check:
            self.update_status.setText(f"Última verificación: {last_check}")

        layout.addWidget(update_card)

        layout.addSpacerItem(QSpacerItem(20, 20, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        buttons.setObjectName("settingsButtons")
        layout.addWidget(buttons)

        self._load_stylesheet()

        self._net_manager = QNetworkAccessManager(self)
        self._net_manager.finished.connect(self._on_update_reply)

    def _load_stylesheet(self) -> None:
        path = resource_path("ui", "styles", "dark.qss")
        try:
            base = path.read_text(encoding="utf-8")
        except OSError:
            base = ""
        extra = """
        #settingsTitle { font-size: 15pt; font-weight: 700; color: #f6f1ff; margin-bottom: 4px; }
        #settingsCard {
            background-color: rgba(34, 25, 54, 160);
            border: 1px solid rgba(255, 255, 255, 28);
            border-radius: 14px;
        }
        #settingsVersion { font-size: 12pt; font-weight: 600; color: #c7bdf5; }
        QDialogButtonBox QPushButton {
            min-height: 38px;
            min-width: 90px;
            font-weight: 600;
        }
        """
        self.setStyleSheet(base + extra)

    def _apply(self) -> None:
        theme = self.theme_combo.currentText()
        self.window._state["theme"] = theme
        storage.save_app_state(self.window._state)
        self.window.apply_theme(theme)
        self.accept()

    def _check_updates(self) -> None:
        if not tiene_conexion():
            self.update_status.setText("Sin conexión a internet.")
            self._show_alert("Sin conexión", "No se pudo conectar a internet para buscar actualizaciones.", tone="error")
            return

        self.btn_check_updates.setEnabled(False)
        self.btn_check_updates.setText("Buscando…")
        self.update_status.setText("Buscando actualizaciones…")

        url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
        request = QNetworkRequest(QUrl(url))
        request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, "Youtube-JOMB Updater")
        self._net_manager.get(request)

    def _on_update_reply(self, reply: QNetworkReply) -> None:
        self.btn_check_updates.setEnabled(True)
        self.btn_check_updates.setText("Buscar actualizaciones")

        error = reply.error()
        if error != QNetworkReply.NetworkError.NoError:
            self.update_status.setText("Error al consultar actualizaciones.")
            reply.deleteLater()
            self._show_alert("Error", "No se pudo comprobar actualizaciones. Inténtalo más tarde.", tone="error")
            return

        data = reply.readAll().data()
        reply.deleteLater()

        try:
            import json
            release = json.loads(data.decode("utf-8"))
        except Exception:
            self.update_status.setText("Respuesta inválida del servidor.")
            return

        tag_name = release.get("tag_name", "")
        html_url = release.get("html_url", "")
        remote_version = tag_name.lstrip("v")

        if not remote_version:
            self.update_status.setText("No se pudo leer la versión remota.")
            return

        from datetime import datetime
        self.window._state["ultima_version_check"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        storage.save_app_state(self.window._state)
        self.update_status.setText(f"Última verificación: {self.window._state['ultima_version_check']}")

        if is_newer_version(remote_version, LOCAL_VERSION or "0.0.0"):
            self._show_alert(
                "Actualización disponible",
                f"Hay una nueva versión {remote_version} disponible (actual: {LOCAL_VERSION}).",
                tone="success",
            )
            resp = QMessageBox.question(
                self,
                "Descargar actualización",
                f"¿Desea abrir la página de descarga de la versión {remote_version}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if resp == QMessageBox.StandardButton.Yes:
                webbrowser.open(html_url)
        else:
            self._show_alert(
                "Sin actualizaciones",
                f"Ya tienes la versión más reciente ({LOCAL_VERSION}).",
                tone="success",
            )


class TitleBar(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__(window)
        self.window = window
        self._drag_offset: QPoint | None = None
        self.setObjectName("titleBar")
        self.setFixedHeight(44)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(8)

        brand = QLabel()
        brand.setObjectName("brandLogo")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.setFixedSize(32, 32)
        brand.setAccessibleName("Youtube JOMB")
        brand_icon = _brand_icon()
        if not brand_icon.isNull():
            brand.setPixmap(brand_icon.pixmap(QSize(27, 27)))
        row.addWidget(brand)

        title = QLabel("Youtube-JOMB")
        title.setObjectName("brandTitle")
        row.addWidget(title)

        self.settings_button = QPushButton("Configuración")
        self.settings_button.setObjectName("titleSettings")
        self.settings_button.setToolTip("Abrir configuración (versión y tema)")
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(self.settings_button)

        row.addStretch(1)

        self.minimize_button = self._control("Minimizar", "minimize.svg")
        self.maximize_button = self._control("Maximizar", "maximize.svg")
        self.close_button = self._control("Cerrar", "close.svg", close=True)
        self.minimize_button.clicked.connect(window.showMinimized)
        self.maximize_button.clicked.connect(window.toggle_maximized)
        self.close_button.clicked.connect(window.close)
        row.addWidget(self.minimize_button)
        row.addWidget(self.maximize_button)
        row.addWidget(self.close_button)

    @staticmethod
    def _control(label: str, icon_name: str, close: bool = False) -> QPushButton:
        button = QPushButton()
        button.setObjectName("closeControl" if close else "titleControl")
        button.setIcon(_icon(icon_name))
        button.setIconSize(QSize(16, 16))
        button.setAccessibleName(label)
        button.setToolTip(label)
        return button

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self.window.isMaximized():
            self._drag_offset = event.globalPosition().toPoint() - self.window.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.window.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(720, 600)
        self.resize(880, 640)
        self._thread: QThread | None = None
        self._worker = None
        self._active_task = ""
        self._analysis_data: dict = {}
        self._closing = False
        self._silent_analysis = False
        self._state = storage.load_app_state()

        self._analysis_watchdog = QTimer(self)
        self._analysis_watchdog.setSingleShot(True)
        self._analysis_watchdog.timeout.connect(self._on_analysis_timeout)

        root = QWidget(self)
        root.setObjectName("windowRoot")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 12)

        self.shell = QFrame()
        self.shell.setObjectName("glassShell")
        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(20, 14, 20, 16)
        shell_layout.setSpacing(14)
        _add_shadow(self.shell, 40, 105)
        outer.addWidget(self.shell)

        self.title_bar = TitleBar(self)
        shell_layout.addWidget(self.title_bar)

        link_card, link_layout = self._card()
        link_row = QHBoxLayout()
        link_row.setSpacing(10)
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("Pega un enlace de YouTube...")
        self.url_input.setAccessibleName("Enlace de YouTube")
        self.url_input.setClearButtonEnabled(True)
        self.url_input.setText(self._state.get("last_url", ""))
        self.url_input.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.analyze_button = QPushButton("Analizar")
        self.analyze_button.setObjectName("primaryButton")
        self.analyze_button.setMinimumWidth(135)
        self.analyze_button.setAccessibleName("Analizar enlace de YouTube")
        self.analyze_button.clicked.connect(lambda: self.analyze_url(silent=False))
        self.url_input.returnPressed.connect(lambda: self.analyze_url(silent=False))
        link_row.addWidget(self.url_input, 1)
        link_row.addWidget(self.analyze_button)
        link_layout.addLayout(link_row)
        shell_layout.addWidget(link_card)

        preview_card, preview_layout = self._card()
        preview_row = QHBoxLayout()
        preview_row.setSpacing(15)
        self.thumbnail = QLabel("Vista previa")
        self.thumbnail.setObjectName("thumbnail")
        self.thumbnail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumbnail.setFixedSize(190, 107)
        self.thumbnail.setProperty("role", "muted")
        self.video_title = QLabel("Esperando un enlace")
        self.video_title.setObjectName("videoTitle")
        self.video_title.setWordWrap(True)
        self.video_title.setProperty("role", "videoTitle")
        self.video_author = QLabel("El título y el canal aparecerán aquí.")
        self.video_author.setProperty("role", "muted")
        self.video_duration = QLabel("")
        self.video_duration.setProperty("role", "small")
        preview_text = QVBoxLayout()
        preview_text.setSpacing(6)
        preview_text.addWidget(self.video_title)
        preview_text.addWidget(self.video_author)
        preview_text.addWidget(self.video_duration)
        preview_text.addStretch(1)
        preview_row.addWidget(self.thumbnail)
        preview_row.addLayout(preview_text, 1)
        preview_layout.addLayout(preview_row)
        _add_shadow(preview_card, 22, 50)
        shell_layout.addWidget(preview_card)

        settings_card, settings_layout = self._card()
        setting_row = QHBoxLayout()
        setting_row.setSpacing(12)
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Vídeo · MP4", "Audio · MP3"])
        self.mode_combo.setAccessibleName("Formato de salida")
        self.mode_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        last_type = self._state.get("last_type", "")
        if last_type in ("Vídeo · MP4", "Audio · MP3"):
            self.mode_combo.setCurrentText(last_type)
        self.quality_combo = QComboBox()
        self.quality_combo.addItem("Analiza un enlace primero")
        self.quality_combo.setAccessibleName("Calidad de salida")
        self.quality_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.mode_combo.currentIndexChanged.connect(self._sync_qualities)
        setting_row.addWidget(self._labeled_control("FORMATO", self.mode_combo), 1)
        setting_row.addWidget(self._labeled_control("CALIDAD", self.quality_combo), 1)
        settings_layout.addLayout(setting_row)

        self.filename_input = QLineEdit()
        self.filename_input.setPlaceholderText("Nombre del archivo")
        self.filename_input.setAccessibleName("Nombre del archivo de salida")
        self.filename_input.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        settings_layout.addWidget(self._labeled_control("GUARDAR COMO", self.filename_input))

        folder_row = QHBoxLayout()
        folder_row.setSpacing(9)
        default_folder = self._state.get("last_folder") or os.path.join(os.path.expanduser("~"), "Downloads")
        self.folder_input = QLineEdit(default_folder)
        self.folder_input.setAccessibleName("Carpeta de destino")
        self.folder_input.setClearButtonEnabled(True)
        self.folder_input.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.browse_button = QPushButton("Elegir")
        self.browse_button.setIcon(_icon("folder.svg"))
        self.browse_button.setAccessibleName("Elegir carpeta de destino")
        self.browse_button.clicked.connect(self.choose_folder)
        folder_row.addWidget(self.folder_input, 1)
        folder_row.addWidget(self.browse_button)
        folder_controls = QWidget()
        folder_controls.setLayout(folder_row)
        settings_layout.addWidget(self._labeled_control("UBICACIÓN", folder_controls))
        shell_layout.addWidget(settings_card)

        footer = QFrame()
        footer.setObjectName("footerCard")
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(4, 2, 4, 2)
        footer_layout.setSpacing(8)
        action_row = QHBoxLayout()
        self.status_label = QLabel("Listo. Pega un enlace y pulsa Analizar.")
        self.status_label.setProperty("role", "status")
        self.speed_label = QLabel("")
        self.speed_label.setProperty("role", "small")
        self.download_button = QPushButton("Descargar")
        self.download_button.setObjectName("primaryButton")
        self.download_button.setMinimumWidth(160)
        self.download_button.setAccessibleName("Iniciar descarga")
        self.download_button.setEnabled(False)
        self.download_button.clicked.connect(self.start_download)
        action_row.addWidget(self.status_label, 1)
        action_row.addWidget(self.speed_label)
        action_row.addWidget(self.download_button)
        footer_layout.addLayout(action_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        footer_layout.addWidget(self.progress_bar)

        footer_row = QHBoxLayout()
        self.log_label = QLabel("")
        self.log_label.setProperty("role", "small")
        footer_row.addWidget(self.log_label, 1)
        self.size_grip = QSizeGrip(self.shell)
        self.size_grip.setToolTip("Redimensionar ventana")
        footer_row.addWidget(self.size_grip, 0, Qt.AlignmentFlag.AlignRight)
        footer_layout.addLayout(footer_row)
        shell_layout.addWidget(footer)
        shell_layout.addStretch(1)

        for field in (self.url_input, self.filename_input, self.folder_input):
            pal = field.palette()
            pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#9388aa"))
            field.setPalette(pal)

        self._load_stylesheet()
        self.apply_theme(self._state.get("theme", "Oscuro"), save=False)

        self.title_bar.settings_button.clicked.connect(self._open_settings)

    @staticmethod
    def _card() -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setProperty("card", True)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(15, 13, 15, 14)
        layout.setSpacing(10)
        return card, layout

    @staticmethod
    def _labeled_control(label_text: str, control: QWidget) -> QWidget:
        wrapper = QWidget()
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        label = QLabel(label_text)
        label.setProperty("role", "eyebrow")
        layout.addWidget(label)
        layout.addWidget(control)
        return wrapper

    def _load_stylesheet(self) -> None:
        stylesheet = resource_path("ui", "styles", "dark.qss")
        try:
            self.setStyleSheet(stylesheet.read_text(encoding="utf-8"))
        except OSError as exc:
            print(f"No se pudo cargar el estilo: {exc!r}")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, lambda: _apply_windows_backdrop(int(self.winId())))

    def toggle_maximized(self) -> None:
        icon_suffix = "_light.svg" if self._state.get("theme", "Oscuro") == "Claro" else ".svg"
        if self.isMaximized():
            self.showNormal()
            self.title_bar.maximize_button.setIcon(_icon(f"maximize{icon_suffix}"))
            self.title_bar.maximize_button.setAccessibleName("Maximizar")
        else:
            self.showMaximized()
            self.title_bar.maximize_button.setIcon(_icon(f"restore{icon_suffix}"))
            self.title_bar.maximize_button.setAccessibleName("Restaurar")

    def choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Elegir carpeta de destino", self.folder_input.text()
        )
        if folder:
            self.folder_input.setText(folder)
            # Guardar la última carpeta elegida internamente
            self._state["last_folder"] = folder
            storage.save_app_state(self._state)

    def _set_busy(self, busy: bool, task: str = "") -> None:
        self._active_task = task if busy else ""
        self.analyze_button.setEnabled(not busy)
        audio_mode = self.mode_combo.currentIndex() == 1
        available = self._analysis_data.get("has_audio" if audio_mode else "has_video", False)
        self.download_button.setEnabled(not busy and bool(self._analysis_data) and available)
        # Mantener url_input editable durante análisis para poder borrar o pegar otro enlace
        self.url_input.setEnabled(not (busy and task == "download"))
        self.mode_combo.setEnabled(not busy)
        self.quality_combo.setEnabled(not busy and bool(self._analysis_data) and available)
        self.filename_input.setEnabled(not busy)
        self.folder_input.setEnabled(not busy)
        self.browse_button.setEnabled(not busy)
        if busy and task == "analysis":
            self.progress_bar.setRange(0, 0)
            self.speed_label.clear()
        elif not busy:
            self.progress_bar.setRange(0, 100)

    def _start_worker(self, worker) -> None:
        if self._thread is not None:
            return
        thread = QThread(self)
        self._thread = thread
        self._worker = worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.done.connect(thread.quit)
        worker.done.connect(worker.deleteLater)
        thread.finished.connect(self._thread_finished)
        thread.start()

    @Slot()
    def _thread_finished(self) -> None:
        self._analysis_watchdog.stop()
        thread = self._thread
        self._worker = None
        self._thread = None
        if thread is not None:
            thread.deleteLater()
        if not self._closing:
            self._set_busy(False)

    @Slot()
    def _on_analysis_timeout(self) -> None:
        if self._active_task != "analysis":
            return
        cancel = getattr(self._worker, "cancel", None)
        if callable(cancel):
            try:
                cancel()
            except Exception:
                pass
        self._worker = None
        self._thread = None
        self._set_busy(False)
        self._show_error(
            "El análisis tardó demasiado. Ya puedes cambiar o borrar el enlace.",
            popup=False,
        )

    @Slot()
    def analyze_url(self, silent: bool = False) -> None:
        if self._thread is not None:
            return
        url = self.url_input.text().strip()
        if not url:
            self._show_error("Pega un enlace de YouTube para continuar.", popup=not silent)
            return
        if not re.match(r"^https?://", url, re.I):
            self._show_error("El enlace debe comenzar con http:// o https://", popup=not silent)
            return

        self._analysis_data = {}
        self._silent_analysis = silent
        self.download_button.setEnabled(False)
        self.video_title.setText("Analizando...")
        self.video_author.setText("Conectando con YouTube")
        self.thumbnail.setPixmap(QPixmap())
        self.thumbnail.setText("Cargando...")
        self.status_label.setProperty("tone", "")
        self._repolish(self.status_label)
        self.status_label.setText("Buscando formatos disponibles…")
        self._set_busy(True, "analysis")
        self._analysis_watchdog.start(ANALYSIS_TIMEOUT_MS)
        self._state["last_url"] = url
        storage.save_app_state(self._state)

        worker = AnalysisWorker(url)
        worker.result_ready.connect(self._on_analysis_ready)
        worker.error.connect(self._on_worker_error)
        self._start_worker(worker)

    @Slot(dict)
    def _on_analysis_ready(self, result: dict) -> None:
        if self._closing:
            return
        self._analysis_watchdog.stop()
        self._analysis_data = result
        self.video_title.setText(result.get("title") or "Video de YouTube")
        self.video_author.setText(result.get("author") or "Canal de YouTube")
        duration = result.get("duration")
        if duration:
            minutes, seconds = divmod(int(duration), 60)
            hours, minutes = divmod(minutes, 60)
            formatted = f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"
            self.video_duration.setText(f"Duración · {formatted}")
        else:
            self.video_duration.setText("")

        image_data = result.get("thumbnail")
        if image_data:
            image = QImage.fromData(image_data)
            if not image.isNull():
                pixmap = QPixmap.fromImage(image).scaled(
                    self.thumbnail.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                x = max(0, (pixmap.width() - self.thumbnail.width()) // 2)
                y = max(0, (pixmap.height() - self.thumbnail.height()) // 2)
                self.thumbnail.setPixmap(pixmap.copy(x, y, self.thumbnail.width(), self.thumbnail.height()))
                self.thumbnail.setText("")
        else:
            self.thumbnail.setText("Sin vista previa")

        safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", result.get("title") or "video")
        self.filename_input.setText(safe_name[:160].strip(" .") or "video")
        self._sync_qualities()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setProperty("tone", "success")
        self._repolish(self.status_label)
        self.status_label.setText("Enlace listo.")
        self.log_label.setText("")

    @Slot()
    def _sync_qualities(self) -> None:
        audio_mode = self.mode_combo.currentIndex() == 1
        self.quality_combo.clear()
        if audio_mode:
            self.quality_combo.addItems(AUDIO_QUALITIES)
            self.quality_combo.setCurrentText("192 kb/s")
            available = self._analysis_data.get("has_audio", False)
        else:
            qualities = self._analysis_data.get("resolutions", [])
            self.quality_combo.addItems(qualities or ["Mejor disponible"])
            available = self._analysis_data.get("has_video", False)
        self.quality_combo.setEnabled(bool(self._analysis_data) and available and not self._active_task)
        self.download_button.setEnabled(bool(self._analysis_data) and available and not self._active_task)

    @Slot()
    def start_download(self) -> None:
        if self._thread is not None:
            return
        if not self._analysis_data:
            self._show_error("Primero analiza un enlace de YouTube.")
            return
        folder = self.folder_input.text().strip()
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", self.filename_input.text()).strip(" .")
        if not folder:
            self._show_error("Elige una carpeta de destino.")
            return
        if not name:
            self._show_error("Escribe un nombre para el archivo.")
            return

        audio = self.mode_combo.currentIndex() == 1
        self._state.update({
            "last_url": self.url_input.text().strip(),
            "last_folder": folder,
            "last_type": self.mode_combo.currentText(),
        })
        storage.save_app_state(self._state)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setProperty("tone", "")
        self._repolish(self.status_label)
        self.status_label.setText("Iniciando descarga…")
        self.speed_label.clear()
        self._set_busy(True, "download")

        worker = DownloadWorker(
            self.url_input.text().strip(),
            "audio" if audio else "video",
            self.quality_combo.currentText(),
            folder,
            name,
        )
        worker.status.connect(self._on_status)
        worker.progress.connect(self._on_progress)
        worker.completed.connect(self._on_download_complete)
        worker.cancelled.connect(self._on_download_cancelled)
        worker.error.connect(self._on_worker_error)
        self._start_worker(worker)

    @Slot(str)
    def _on_status(self, text: str) -> None:
        if self._closing:
            return
        self.status_label.setText(text)
        self.log_label.setText(text)

    @Slot(int, float)
    def _on_progress(self, percent: int, bytes_per_second: float) -> None:
        if self._closing:
            return
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(percent)
        if bytes_per_second > 0:
            if bytes_per_second >= 1_000_000:
                speed = f"{bytes_per_second / 1_000_000:.1f} MB/s"
            elif bytes_per_second >= 1_000:
                speed = f"{bytes_per_second / 1_000:.0f} KB/s"
            else:
                speed = f"{bytes_per_second:.0f} B/s"
            self.speed_label.setText(speed)

    @Slot(str)
    def _on_download_complete(self, output: str) -> None:
        if self._closing:
            return
        self.status_label.setProperty("tone", "success")
        self._repolish(self.status_label)
        self.status_label.setText("Descarga completada.")
        self.log_label.setText(output)
        self.speed_label.clear()
        self.progress_bar.setValue(100)
        self._show_success("Descarga completada correctamente.")

    @Slot()
    def _on_download_cancelled(self) -> None:
        if self._closing:
            return
        self.status_label.setProperty("tone", "")
        self._repolish(self.status_label)
        self.status_label.setText("Descarga cancelada.")
        self.speed_label.clear()
        self.progress_bar.setValue(0)

    @Slot(str)
    def _on_worker_error(self, error: str) -> None:
        if self._closing:
            return
        self._analysis_watchdog.stop()
        silent = self._active_task == "analysis" and self._silent_analysis
        self._show_error(self._friendly_error(error), popup=not silent)

    def _show_alert(self, title: str, message: str, tone: str = "success") -> None:
        """Muestra una alerta modal tipo tarjeta emergente (éxito o error)."""
        dlg = AlertDialog(self, title, message, tone=tone)
        dlg.exec()

    def _show_success(self, message: str) -> None:
        self._show_alert("Descarga exitosa", message, tone="success")

    def _show_error(self, message: str, popup: bool = True) -> None:
        self.status_label.setProperty("tone", "error")
        self._repolish(self.status_label)
        self.status_label.setText(message)
        self.log_label.setText("")
        if self._active_task == "download":
            self.speed_label.clear()
        # Alerta modal tipo tarjeta emergente
        self._show_alert("No se pudo completar", message, tone="error")
        if popup:
            QMessageBox.warning(self, "No se pudo completar", message)

    @staticmethod
    def _friendly_error(error: str) -> str:
        text = (error or "").lower()
        if any(token in text for token in (
            "timed out", "timeout", "urlopen error", "connection", "network is unreachable",
            "name resolution", "getaddrinfo failed", "unable to download webpage",
        )):
            return "No se pudo conectar. Revisa tu conexión a internet e inténtalo de nuevo."
        if "requested format is not available" in text:
            return "La calidad seleccionada ya no está disponible. Vuelve a analizar el enlace."
        if any(token in text for token in ("unsupported url", "private video", "video unavailable", "members-only")):
            return "No se pudo abrir el video. Revisa el enlace o sus permisos."
        if "permission" in text or "access is denied" in text:
            return "No se pudo guardar en esa carpeta. Elige otra ubicación."
        if "ffmpeg" in text or "conversion" in text:
            return "No se pudo convertir el archivo. Prueba otra calidad o recarga la app."
        if "no se pudo" in text and "url" in text:
            return "No se pudo cargar el enlace. Revisa tu conexión e inténtalo otra vez."
        return "La operación no se pudo completar. Inténtalo otra vez; si continúa, recarga la app."

    @staticmethod
    def _repolish(widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()

    def apply_theme(self, theme: str, save: bool = True) -> None:
        """Aplica la hoja de estilos clara u oscura según el tema."""
        file_name = "light.qss" if theme == "Claro" else "dark.qss"
        stylesheet = resource_path("ui", "styles", file_name)
        try:
            self.setStyleSheet(stylesheet.read_text(encoding="utf-8"))
        except OSError as exc:
            print(f"No se pudo cargar el estilo {file_name}: {exc!r}")

        # Actualizar iconos de la barra de título según el tema
        icon_suffix = "_light.svg" if theme == "Claro" else ".svg"
        self.title_bar.minimize_button.setIcon(_icon(f"minimize{icon_suffix}"))
        self.title_bar.maximize_button.setIcon(_icon(f"maximize{icon_suffix}"))
        self.title_bar.close_button.setIcon(_icon(f"close{icon_suffix}"))
        # Restaurar puede estar visible si está maximizado
        if self.title_bar.maximize_button.accessibleName() == "Restaurar":
            self.title_bar.maximize_button.setIcon(_icon(f"restore{icon_suffix}"))

        if save:
            self._state["theme"] = theme
            storage.save_app_state(self._state)

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self)
        dialog.exec()

    def closeEvent(self, event) -> None:
        self._closing = True
        self._analysis_watchdog.stop()
        thread = self._thread
        worker = self._worker
        if thread is not None and thread.isRunning():
            thread.requestInterruption()
            cancel = getattr(worker, "cancel", None)
            if callable(cancel):
                try:
                    cancel()
                except Exception:
                    pass
            thread.quit()
            if not thread.wait(2500):
                print("Advertencia: el hilo de trabajo no cerró a tiempo; se omite terminate().")
        self._worker = None
        self._thread = None
        # Persistir configuración (última carpeta, tema, última URL, último tipo) al cerrar
        try:
            storage.save_app_state(self._state)
        except Exception as exc:
            print(f"No se pudo guardar la configuración al cerrar: {exc!r}")
        event.accept()


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Youtube-JOMB")
    app.setStyle("Fusion")
    icon = _brand_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    font_path = resource_path("ui", "fonts", "Outfit-Variable.ttf")
    if font_path.is_file():
        QFontDatabase.addApplicationFont(str(font_path))
    families = {family.lower() for family in QFontDatabase.families()}
    app.setFont(QFont("Outfit" if "outfit" in families else "Segoe UI", 10))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
