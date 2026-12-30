"""Youtube-JOMB desktop UI built with PySide6."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import re
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QThread, QTimer, Slot
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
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
    QVBoxLayout,
    QWidget,
)

import storage
from workers import AnalysisWorker, DownloadWorker


APP_NAME = "Youtube-JOMB"
AUDIO_QUALITIES = ["320 kb/s", "256 kb/s", "192 kb/s", "128 kb/s"]


def resource_path(*parts: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base.joinpath(*parts)


def _icon(name: str) -> QIcon:
    path = resource_path("ui", "icons", name)
    return QIcon(str(path)) if path.is_file() else QIcon()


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
            _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int),
                        ("top", ctypes.c_int), ("bottom", ctypes.c_int)]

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
        data = CompositionData(19, ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p), ctypes.sizeof(accent))
        apply_composition = user32.SetWindowCompositionAttribute
        apply_composition.argtypes = [wintypes.HWND, ctypes.POINTER(CompositionData)]
        apply_composition.restype = ctypes.c_int
        return "acrylic" if apply_composition(window, ctypes.byref(data)) else "translucent"
    except Exception as exc:
        print(f"No se pudo activar el fondo Acrylic/Mica: {exc!r}")
        return "translucent"


class TitleBar(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__(window)
        self.window = window
        self._drag_offset: QPoint | None = None
        self.setObjectName("titleBar")
        self.setFixedHeight(48)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(8)

        brand = QLabel("J")
        brand.setObjectName("brandMark")
        brand.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.setFixedSize(34, 34)
        row.addWidget(brand)

        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        title = QLabel("Youtube JOMB")
        title.setObjectName("brandTitle")
        subtitle = QLabel("VIDEO  ·  AUDIO")
        subtitle.setObjectName("brandSubtitle")
        brand_text.addWidget(title)
        brand_text.addWidget(subtitle)
        row.addLayout(brand_text)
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
        self.setMinimumSize(760, 700)
        self.resize(960, 760)
        self._thread: QThread | None = None
        self._worker = None
        self._active_task = ""
        self._analysis_data: dict = {}
        self._state = storage.load_app_state()

        root = QWidget(self)
        root.setObjectName("windowRoot")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 12, 12, 12)

        self.shell = QFrame()
        self.shell.setObjectName("glassShell")
        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(20, 14, 20, 16)
        shell_layout.setSpacing(13)
        _add_shadow(self.shell, 40, 105)
        outer.addWidget(self.shell)

        self.title_bar = TitleBar(self)
        shell_layout.addWidget(self.title_bar)

        hero = QVBoxLayout()
        hero.setSpacing(3)
        eyebrow = QLabel("DESCARGAS CON CALIDAD ORIGINAL")
        eyebrow.setProperty("role", "eyebrow")
        self.heading = QLabel("Tu contenido, listo para guardar.")
        self.heading.setProperty("role", "heading")
        self.description = QLabel("Pega un enlace de YouTube para analizar audio y vídeo disponibles.")
        self.description.setProperty("role", "muted")
        hero.addWidget(eyebrow)
        hero.addWidget(self.heading)
        hero.addWidget(self.description)
        shell_layout.addLayout(hero)

        link_card, link_layout = self._card()
        link_heading = QLabel("ENLACE DE YOUTUBE")
        link_heading.setProperty("role", "eyebrow")
        link_layout.addWidget(link_heading)
        link_row = QHBoxLayout()
        link_row.setSpacing(10)
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://www.youtube.com/watch?v=…")
        self.url_input.setAccessibleName("Enlace de YouTube")
        self.url_input.setClearButtonEnabled(True)
        self.url_input.setText(self._state.get("last_url", ""))
        self.analyze_button = QPushButton("Analizar enlace")
        self.analyze_button.setObjectName("primaryButton")
        self.analyze_button.setMinimumWidth(150)
        self.analyze_button.setAccessibleName("Analizar enlace de YouTube")
        self.analyze_button.clicked.connect(self.analyze_url)
        self.url_input.returnPressed.connect(self.analyze_url)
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
        preview_text.setSpacing(7)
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
        self.quality_combo = QComboBox()
        self.quality_combo.addItem("Analiza un enlace primero")
        self.quality_combo.setAccessibleName("Calidad de salida")
        self.mode_combo.currentIndexChanged.connect(self._sync_qualities)
        setting_row.addWidget(self._labeled_control("FORMATO", self.mode_combo), 1)
        setting_row.addWidget(self._labeled_control("CALIDAD", self.quality_combo), 1)
        settings_layout.addLayout(setting_row)

        self.filename_input = QLineEdit()
        self.filename_input.setPlaceholderText("Nombre del archivo")
        self.filename_input.setAccessibleName("Nombre del archivo de salida")
        settings_layout.addWidget(self._labeled_control("GUARDAR COMO", self.filename_input))

        folder_row = QHBoxLayout()
        folder_row.setSpacing(9)
        default_folder = self._state.get("last_folder") or os.path.join(os.path.expanduser("~"), "Downloads")
        self.folder_input = QLineEdit(default_folder)
        self.folder_input.setAccessibleName("Carpeta de destino")
        self.folder_input.setClearButtonEnabled(True)
        self.browse_button = QPushButton("Elegir carpeta")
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
        self.status_label = QLabel("Listo para analizar un enlace.")
        self.status_label.setProperty("role", "status")
        self.speed_label = QLabel("")
        self.speed_label.setProperty("role", "small")
        self.download_button = QPushButton("Iniciar descarga")
        self.download_button.setObjectName("primaryButton")
        self.download_button.setMinimumWidth(185)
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
        self.log_label = QLabel("Privado · los archivos se guardan en tu equipo")
        self.log_label.setProperty("role", "small")
        footer_row = QHBoxLayout()
        footer_row.addWidget(self.log_label, 1)
        self.size_grip = QSizeGrip(self.shell)
        self.size_grip.setToolTip("Redimensionar ventana")
        footer_row.addWidget(self.size_grip, 0, Qt.AlignmentFlag.AlignRight)
        footer_layout.addLayout(footer_row)
        shell_layout.addWidget(footer)

        self._load_stylesheet()
        if self._state.get("last_url"):
            QTimer.singleShot(220, self.analyze_url)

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
        if self.isMaximized():
            self.showNormal()
            self.title_bar.maximize_button.setIcon(_icon("maximize.svg"))
            self.title_bar.maximize_button.setAccessibleName("Maximizar")
        else:
            self.showMaximized()
            self.title_bar.maximize_button.setIcon(_icon("restore.svg"))
            self.title_bar.maximize_button.setAccessibleName("Restaurar")

    def choose_folder(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        folder = QFileDialog.getExistingDirectory(
            self, "Elegir carpeta de destino", self.folder_input.text()
        )
        if folder:
            self.folder_input.setText(folder)

    def _set_busy(self, busy: bool, task: str = "") -> None:
        self._active_task = task if busy else ""
        self.analyze_button.setEnabled(not busy)
        audio_mode = self.mode_combo.currentIndex() == 1
        available = self._analysis_data.get("has_audio" if audio_mode else "has_video", False)
        self.download_button.setEnabled(not busy and bool(self._analysis_data) and available)
        self.url_input.setEnabled(not busy)
        self.mode_combo.setEnabled(not busy)
        self.quality_combo.setEnabled(not busy)
        self.filename_input.setEnabled(not busy)
        self.folder_input.setEnabled(not busy)
        self.browse_button.setEnabled(not busy)
        if busy and task == "analysis":
            self.progress_bar.setRange(0, 0)
            self.speed_label.clear()
        elif not busy:
            self.progress_bar.setRange(0, 100)

    def _start_worker(self, worker) -> None:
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
        thread = self._thread
        self._worker = None
        self._thread = None
        if thread:
            thread.deleteLater()
        self._set_busy(False)

    @Slot()
    def analyze_url(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            self._show_error("Pega un enlace de YouTube para continuar.")
            return
        if not re.match(r"^https?://", url, re.I):
            self._show_error("El enlace debe comenzar con https://")
            return

        self._analysis_data = {}
        self.download_button.setEnabled(False)
        self.video_title.setText("Analizando el enlace…")
        self.video_author.setText("Conectando con YouTube")
        self.thumbnail.setPixmap(QPixmap())
        self.thumbnail.setText("Cargando vista previa")
        self.status_label.setProperty("tone", "")
        self._repolish(self.status_label)
        self.status_label.setText("Conectando y buscando formatos disponibles…")
        self._set_busy(True, "analysis")
        self._state["last_url"] = url
        storage.save_app_state(self._state)

        worker = AnalysisWorker(url)
        worker.result_ready.connect(self._on_analysis_ready)
        worker.error.connect(self._on_worker_error)
        self._start_worker(worker)

    @Slot(dict)
    def _on_analysis_ready(self, result: dict) -> None:
        self._analysis_data = result
        self.video_title.setText(result.get("title") or "Video de YouTube")
        self.video_author.setText(result.get("author") or "Canal de YouTube")
        duration = result.get("duration")
        if duration:
            minutes, seconds = divmod(int(duration), 60)
            hours, minutes = divmod(minutes, 60)
            formatted = f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"
            self.video_duration.setText(f"Duración  ·  {formatted}")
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
            self.thumbnail.setText("Vista previa no disponible")

        safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", result.get("title") or "video")
        self.filename_input.setText(safe_name[:160].strip(" .") or "video")
        self._sync_qualities()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setProperty("tone", "success")
        self._repolish(self.status_label)
        self.status_label.setText("Enlace listo. Elige formato y calidad.")
        self.log_label.setText("Formatos disponibles cargados")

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
        worker.error.connect(self._on_worker_error)
        self._start_worker(worker)

    @Slot(str)
    def _on_status(self, text: str) -> None:
        self.status_label.setText(text)
        self.log_label.setText(text)

    @Slot(int, float)
    def _on_progress(self, percent: int, bytes_per_second: float) -> None:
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
        self.status_label.setProperty("tone", "success")
        self._repolish(self.status_label)
        self.status_label.setText("Descarga completada.")
        self.log_label.setText(output)
        self.speed_label.clear()
        self.progress_bar.setValue(100)

    @Slot(str)
    def _on_worker_error(self, error: str) -> None:
        self._show_error(self._friendly_error(error))

    def _show_error(self, message: str) -> None:
        self.status_label.setProperty("tone", "error")
        self._repolish(self.status_label)
        self.status_label.setText(message)
        self.log_label.setText("La operación no se pudo completar")
        if self._active_task == "download":
            self.speed_label.clear()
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

    def closeEvent(self, event) -> None:
        if self._thread and self._thread.isRunning():
            QMessageBox.information(
                self,
                "Trabajo en curso",
                "Espera a que termine el análisis o la descarga antes de cerrar la app.",
            )
            event.ignore()
            return
        event.accept()


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Youtube-JOMB")
    app.setStyle("Fusion")
    icon_path = resource_path("iconos", "icono.ico")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    font_path = resource_path("ui", "fonts", "Outfit-Variable.ttf")
    if font_path.is_file():
        QFontDatabase.addApplicationFont(str(font_path))
    families = {family.lower() for family in QFontDatabase.families()}
    app.setFont(QFont("Outfit" if "outfit" in families else "Segoe UI", 10))

    window = MainWindow()
    app.aboutToQuit.connect(lambda: None)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
