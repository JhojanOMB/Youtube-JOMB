# yt_dlp_adapter.py
"""
Adaptador de yt-dlp que expone una interfaz compatible con pytubefix,
para migrar el motor de descarga sin reescribir toda la GUI.

Clases proporcionadas:
    - YTDLYouTube  (emula pytubefix.YouTube)
    - YTDLStream   (emula pytubefix.Stream)
    - YTDLStreamList (emula pytubefix.StreamQuery / resultado de .filter())

Uso:
    from yt_dlp_adapter import YouTube
    yt = YouTube(url, client="WEB")
    streams = yt.streams.filter(only_audio=True).order_by("abr").desc()
"""
from __future__ import annotations

import os
import shutil
from typing import Callable, List, Optional

import yt_dlp


def _find_node_runtime() -> Optional[str]:
    """Find Node on PATH or in the bundled nodejs-wheel package."""
    node_path = shutil.which("node") or shutil.which("node.exe")
    if node_path:
        return node_path

    try:
        from nodejs_wheel.executable import ROOT_DIR
    except ImportError:
        return None

    if os.name == "nt":
        candidate = os.path.join(ROOT_DIR, "node.exe")
    else:
        candidate = os.path.join(ROOT_DIR, "bin", "node")
    return candidate if os.path.isfile(candidate) else None


class YTDLStream:
    """Emula pytubefix.Stream sobre un formato de yt-dlp."""

    _EXT_MIME = {
        "mp4": "video/mp4",
        "webm": "video/webm",
        "m4a": "audio/mp4",
        "mp3": "audio/mpeg",
        "aac": "audio/aac",
        "flac": "audio/flac",
        "wav": "audio/wav",
        "ogg": "audio/ogg",
        "mkv": "video/x-matroska",
        "avi": "video/x-msvideo",
    }

    def __init__(self, fmt: dict, info: "YTDLYouTube"):
        self._fmt = fmt
        self._info = info
        self._format_id = fmt.get("format_id", "")

    # -------- propiedades compatibles con pytubefix.Stream --------
    @property
    def abr(self):
        """Audio bitrate en kbps (float) o None."""
        return self._fmt.get("abr")

    @property
    def resolution(self):
        """Ej: '1080p', '720p' o None para solo audio."""
        h = self._fmt.get("height")
        if h:
            return f"{h}p"
        return None

    @property
    def fps(self):
        return self._fmt.get("fps")

    @property
    def is_progressive(self):
        """True si el formato trae video y audio juntos."""
        return (
            self._fmt.get("vcodec") not in (None, "none")
            and self._fmt.get("acodec") not in (None, "none")
        )

    @property
    def only_audio(self):
        return (
            self._fmt.get("vcodec") in (None, "none")
            and self._fmt.get("acodec") not in (None, "none")
        )

    @property
    def only_video(self):
        return (
            self._fmt.get("vcodec") not in (None, "none")
            and self._fmt.get("acodec") in (None, "none")
        )

    @property
    def subtype(self):
        """Extensión: mp4, webm, m4a, etc."""
        return self._fmt.get("ext")

    @property
    def mime_type(self):
        ext = self._fmt.get("ext", "")
        return self._EXT_MIME.get(ext, f"application/{ext}")

    @property
    def filesize(self):
        """Tamaño aproximado en bytes (0 si no se conoce)."""
        return self._fmt.get("filesize") or self._fmt.get("filesize_approx") or 0

    @property
    def format_id(self):
        return self._format_id

    # -------- descarga --------
    def download(self, output_path: Optional[str] = None,
                 filename: Optional[str] = None,
                 filename_prefix: Optional[str] = None) -> str:
        """
        Descarga este formato individual usando yt-dlp.
        Retorna la ruta del archivo de salida.
        """
        os.makedirs(output_path or ".", exist_ok=True)

        # Construir plantilla de salida
        if filename:
            out_tmpl = os.path.join(output_path, filename)
        elif filename_prefix:
            ext = self._fmt.get("ext", "mp4")
            out_tmpl = os.path.join(
                output_path,
                f"{filename_prefix}%(title)s.{ext}",
            )
        else:
            ext = self._fmt.get("ext", "mp4")
            out_tmpl = os.path.join(
                output_path,
                f"%(title)s.{ext}",
            )

        # Hook de progreso compatible con pytubefix: on_progress(stream, chunk, bytes_remaining)
        hooks: List[Callable] = []
        if self._info._progress_callbacks:
            def make_hook(stream_obj: "YTDLStream"):
                last_downloaded = [0]

                def hook(d):
                    if d.get("status") == "downloading":
                        downloaded = d.get("downloaded_bytes", 0)
                        total = (
                            d.get("total_bytes")
                            or d.get("total_bytes_estimate")
                            or 0
                        )
                        bytes_remaining = max(0, total - downloaded)
                        chunk = downloaded - last_downloaded[0]
                        last_downloaded[0] = downloaded
                        for cb in self._info._progress_callbacks:
                            try:
                                cb(stream_obj, chunk, bytes_remaining)
                            except Exception:
                                pass

                return hook

            hooks = [make_hook(self)]

        ydl_opts = {
            "format": self._format_id,
            "outtmpl": out_tmpl,
            "quiet": True,
            "no_warnings": True,
            "ffmpeg_location": self._info.ffmpeg_path,
            "progress_hooks": hooks,
        }
        if self._info.extractor_args:
            ydl_opts["extractor_args"] = self._info.extractor_args
        if self._info.js_runtimes:
            ydl_opts["js_runtimes"] = self._info.js_runtimes

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([self._info.url])

        # Devolver ruta del archivo. Si se dio filename exacto, usarla.
        if filename:
            return os.path.join(output_path, filename)
        return out_tmpl


class YTDLStreamList:
    """Emula el resultado de yt.streams.filter(...).order_by(...).desc()"""

    def __init__(self, formats: List, info: "YTDLYouTube"):
        self._streams = []
        for f in formats:
            if isinstance(f, YTDLStream):
                self._streams.append(f)
            else:
                self._streams.append(YTDLStream(f, info))
        self._info = info
        self._field: Optional[str] = None

    def filter(self, **kwargs) -> "YTDLStreamList":
        result = list(self._streams)

        if kwargs.get("only_audio"):
            result = [s for s in result if s.only_audio]
        if kwargs.get("only_video"):
            result = [s for s in result if s.only_video]
        if kwargs.get("progressive"):
            result = [s for s in result if s.is_progressive]
        if "file_extension" in kwargs:
            ext = kwargs["file_extension"]
            result = [s for s in result if s.subtype == ext]

        return YTDLStreamList(result, self._info)

    def order_by(self, field: str) -> "YTDLStreamList":
        self._field = field
        return self

    def desc(self) -> "YTDLStreamList":
        return self._sort(reverse=True)

    def asc(self) -> "YTDLStreamList":
        return self._sort(reverse=False)

    def _sort(self, reverse: bool) -> "YTDLStreamList":
        field = self._field
        if field == "abr":
            self._streams.sort(key=lambda s: s.abr or 0, reverse=reverse)
        elif field == "resolution":

            def res_key(s):
                r = s.resolution
                if r and r.endswith("p"):
                    try:
                        return int(r[:-1])
                    except ValueError:
                        return 0
                return 0

            self._streams.sort(key=res_key, reverse=reverse)
        return self

    def first(self):
        return self._streams[0] if self._streams else None

    def get_highest_resolution(self):
        self._sort(reverse=True)
        return self._streams[0] if self._streams else None

    def __iter__(self):
        return iter(self._streams)

    def __len__(self):
        return len(self._streams)

    def __getitem__(self, idx):
        return self._streams[idx]


class YTDLYouTube:
    """Emula pytubefix.YouTube sobre yt-dlp."""

    def __init__(self, url: str, client: str = "WEB",
                 on_progress_callback: Optional[Callable] = None):
        self.url = url
        self.client = client
        self.extractor_args = {}
        node_path = _find_node_runtime()
        self.js_runtimes = {"node": {"path": node_path}} if node_path else {}
        self._info: Optional[dict] = None
        self._progress_callbacks: List[Callable] = []
        if on_progress_callback:
            self._progress_callbacks.append(on_progress_callback)
        self._fetch_info()

    @property
    def ffmpeg_path(self) -> str:
        import imageio_ffmpeg as ffmpeg_mod

        return ffmpeg_mod.get_ffmpeg_exe()

    def _fetch_info(self) -> None:
        # Opciones base: NO usamos 'format: all' porque hace que yt-dlp
        # filtre incorrectamente los formatos disponibles.
        base_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": False,
        }
        if self.js_runtimes:
            base_opts["js_runtimes"] = self.js_runtimes

        def build_opts(client_name: str) -> dict:
            opts = dict(base_opts)
            if client_name == "ANDROID":
                opts["extractor_args"] = {"youtube": {"player_client": ["android"]}}
            elif client_name == "WEB":
                opts["extractor_args"] = {"youtube": {"player_client": ["web"]}}
            elif client_name == "IOS":
                opts["extractor_args"] = {"youtube": {"player_client": ["ios"]}}
            return opts

        # Intentar clientes en orden: el solicitado por el usuario, luego predeterminado,
        # luego ANDROID, WEB, IOS como fallback.
        candidates = [self.client] if self.client else []
        candidates += [None, "ANDROID", "WEB", "IOS"]
        # Eliminar duplicados preservando orden
        seen = set()
        candidates = [c for c in candidates if not (c in seen or seen.add(c))]

        last_error = None
        for attempt_client in candidates:
            opts = build_opts(attempt_client) if attempt_client else base_opts
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    self._info = ydl.extract_info(self.url, download=False)
                self.client = attempt_client or "default"
                self.extractor_args = opts.get("extractor_args", {})
                return
            except Exception as e:
                last_error = e
                continue

        # Si todos fallan, lanzar el último error
        raise last_error if last_error else RuntimeError("No se pudo obtener información de YouTube")

    # -------- propiedades compatibles con pytubefix.YouTube --------
    @property
    def title(self):
        return self._info.get("title") if self._info else None

    @property
    def author(self):
        return self._info.get("uploader") if self._info else None

    @property
    def video_id(self):
        return self._info.get("id") if self._info else None

    @property
    def thumbnail_url(self):
        return self._info.get("thumbnail") if self._info else None

    @property
    def publish_date(self):
        if not self._info:
            return None
        d = self._info.get("upload_date")
        if d and len(d) == 8:
            return f"{d[:4]}-{d[4:6]}-{d[6:]}"
        return None

    @property
    def player_response(self):
        """Estructura mínima para compatibilidad con fetch_best_thumbnail."""
        if not self._info:
            return {}
        thumbnails = self._info.get("thumbnails", []) or []
        return {
            "videoDetails": {
                "thumbnail": {
                    "thumbnails": thumbnails,
                },
            },
        }

    @property
    def streams(self) -> YTDLStreamList:
        formats = self._info.get("formats", []) if self._info else []
        return YTDLStreamList(formats, self)

    def register_on_progress_callback(self, cb: Callable) -> None:
        self._progress_callbacks.append(cb)

    def unregister_on_progress_callback(self, cb: Callable) -> None:
        """Remove one UI progress listener after its download has finished."""
        try:
            self._progress_callbacks.remove(cb)
        except ValueError:
            pass


# Alias para importación directa como en pytubefix
YouTube = YTDLYouTube
Stream = YTDLStream
