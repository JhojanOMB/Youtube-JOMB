"""Adaptador de yt-dlp compatible con la interfaz de pytubefix."""
from __future__ import annotations

import os
import shutil
import threading
from typing import Callable, List, Optional

import yt_dlp


def _find_node_runtime() -> Optional[str]:
    """Busca Node en PATH o dentro del paquete nodejs-wheel."""
    node_path = shutil.which("node") or shutil.which("node.exe")
    if node_path:
        return node_path

    try:
        from nodejs_wheel.executable import ROOT_DIR
    except ImportError:
        return None

    candidates = [
        os.path.join(ROOT_DIR, "node.exe"),
        os.path.join(ROOT_DIR, "bin", "node.exe"),
        os.path.join(ROOT_DIR, "bin", "node"),
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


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
        self._format_id = str(fmt.get("format_id") or "")

    @property
    def abr(self):
        return self._fmt.get("abr")

    @property
    def resolution(self):
        height = self._fmt.get("height")
        return f"{height}p" if height else None

    @property
    def fps(self):
        return self._fmt.get("fps")

    @property
    def is_progressive(self):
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
        return self._fmt.get("ext")

    @property
    def mime_type(self):
        ext = self._fmt.get("ext", "")
        return self._EXT_MIME.get(ext, f"application/{ext}")

    @property
    def filesize(self):
        return self._fmt.get("filesize") or self._fmt.get("filesize_approx") or 0

    @property
    def format_id(self):
        return self._format_id

    def _build_format_selectors(self) -> List[str]:
        selectors: List[str] = []
        if self._format_id:
            selectors.append(self._format_id)
        if self.only_audio:
            selectors.extend([
                "bestaudio[ext=m4a]/bestaudio/best",
                "bestaudio/best",
            ])
        elif self.only_video:
            selectors.extend([
                "bestvideo[ext=mp4]/bestvideo/best",
                "bestvideo/best",
            ])
        else:
            selectors.extend([
                "best[ext=mp4]/best",
                "bestvideo*+bestaudio/best",
            ])
        return list(dict.fromkeys(selectors))

    def download(
        self,
        output_path: Optional[str] = None,
        filename: Optional[str] = None,
        filename_prefix: Optional[str] = None,
    ) -> str:
        target_dir = output_path or "."
        os.makedirs(target_dir, exist_ok=True)

        if filename:
            out_tmpl = os.path.join(target_dir, filename)
        elif filename_prefix:
            ext = self._fmt.get("ext", "mp4")
            out_tmpl = os.path.join(target_dir, f"{filename_prefix}%(title)s.{ext}")
        else:
            ext = self._fmt.get("ext", "mp4")
            out_tmpl = os.path.join(target_dir, f"%(title)s.{ext}")

        hooks: List[Callable] = []
        callbacks = self._info.get_progress_callbacks()
        if callbacks:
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
                    chunk = max(0, downloaded - last_downloaded[0])
                    last_downloaded[0] = downloaded
                    for cb in callbacks:
                        try:
                            cb(self, chunk, bytes_remaining)
                        except Exception:
                            pass

            hooks = [hook]

        base_opts = {
            "outtmpl": out_tmpl,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": self._info.socket_timeout,
            "retries": 2,
            "fragment_retries": 2,
            "progress_hooks": hooks,
            "js_runtimes": self._info.js_runtimes,
        }
        ffmpeg_path = self._info.ffmpeg_path
        if ffmpeg_path:
            base_opts["ffmpeg_location"] = ffmpeg_path
        if self._info.extractor_args:
            base_opts["extractor_args"] = self._info.extractor_args

        last_exc: Optional[Exception] = None
        for fmt_selector in self._build_format_selectors():
            ydl_opts = dict(base_opts)
            ydl_opts["format"] = fmt_selector
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([self._info.url])
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                if "requested format is not available" not in str(exc).lower():
                    raise

        if last_exc is not None:
            raise last_exc

        if filename:
            return os.path.join(target_dir, filename)
        return out_tmpl


class YTDLStreamList:
    """Emula el resultado de yt.streams.filter(...).order_by(...).desc()."""

    def __init__(self, formats: List, info: "YTDLYouTube"):
        self._streams: List[YTDLStream] = [
            fmt if isinstance(fmt, YTDLStream) else YTDLStream(fmt, info)
            for fmt in formats
        ]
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
        streams = list(self._streams)
        if field == "abr":
            streams.sort(key=lambda s: s.abr or 0, reverse=reverse)
        elif field == "resolution":

            def res_key(s: YTDLStream) -> int:
                res = s.resolution
                if res and res.endswith("p"):
                    try:
                        return int(res[:-1])
                    except ValueError:
                        return 0
                return 0

            streams.sort(key=res_key, reverse=reverse)
        return YTDLStreamList(streams, self._info)

    def first(self) -> Optional[YTDLStream]:
        return self._streams[0] if self._streams else None

    def get_highest_resolution(self) -> Optional[YTDLStream]:
        ordered = self._sort(reverse=True)
        return ordered._streams[0] if ordered._streams else None

    def __iter__(self):
        return iter(self._streams)

    def __len__(self):
        return len(self._streams)

    def __getitem__(self, idx):
        return self._streams[idx]


class YTDLYouTube:
    """Emula pytubefix.YouTube sobre yt-dlp."""

    def __init__(
        self,
        url: str,
        client: str = "WEB",
        on_progress_callback: Optional[Callable] = None,
        socket_timeout: float = 15.0,
    ):
        self.url = url
        self.client = client
        self.socket_timeout = socket_timeout
        self.extractor_args: dict = {}
        node_path = _find_node_runtime()
        self.js_runtimes = {"node": {"path": node_path}} if node_path else {"node": {}}
        self._info: Optional[dict] = None
        self._callbacks_lock = threading.Lock()
        self._progress_callbacks: List[Callable] = []
        if on_progress_callback:
            self._progress_callbacks.append(on_progress_callback)
        self._fetch_info()

    @property
    def ffmpeg_path(self) -> Optional[str]:
        try:
            import imageio_ffmpeg as ffmpeg_mod

            return ffmpeg_mod.get_ffmpeg_exe()
        except Exception:
            return shutil.which("ffmpeg")

    def _fetch_info(self) -> None:
        base_opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "extract_flat": False,
            "socket_timeout": self.socket_timeout,
            "retries": 1,
            "js_runtimes": self.js_runtimes,
        }

        def build_opts(client_name: Optional[str]) -> dict:
            opts = dict(base_opts)
            if client_name:
                opts["extractor_args"] = {
                    "youtube": {"player_client": [client_name.lower()]}
                }
            return opts

        candidates: List[Optional[str]] = [None]
        if self.client:
            candidates.append(self.client)
        candidates.extend(["ANDROID", "WEB", "IOS"])

        seen = set()
        ordered_candidates = []
        for candidate in candidates:
            key = candidate.upper() if isinstance(candidate, str) else None
            if key not in seen:
                seen.add(key)
                ordered_candidates.append(candidate)

        last_error: Optional[Exception] = None
        for attempt_client in ordered_candidates:
            opts = build_opts(attempt_client)
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(self.url, download=False)
                if info:
                    self._info = info
                    self.client = (attempt_client or "default").upper()
                    self.extractor_args = opts.get("extractor_args", {})
                    return
            except Exception as exc:
                last_error = exc

        if last_error is not None:
            raise last_error
        raise RuntimeError("No se pudo obtener información de YouTube")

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
        upload_date = self._info.get("upload_date")
        if upload_date and len(upload_date) == 8:
            return f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}"
        return None

    @property
    def player_response(self):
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
        with self._callbacks_lock:
            self._progress_callbacks.append(cb)

    def unregister_on_progress_callback(self, cb: Callable) -> None:
        with self._callbacks_lock:
            try:
                self._progress_callbacks.remove(cb)
            except ValueError:
                pass

    def get_progress_callbacks(self) -> List[Callable]:
        with self._callbacks_lock:
            return list(self._progress_callbacks)


YouTube = YTDLYouTube
Stream = YTDLStream
