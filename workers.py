"""Background jobs for the Qt interface; no widget work happens here."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any

from PySide6.QtCore import QObject, Signal, Slot

import youtube_core
from yt_dlp_adapter import YouTube


class AnalysisWorker(QObject):
    result_ready = Signal(dict)
    error = Signal(str)
    done = Signal()

    def __init__(self, url: str):
        super().__init__()
        self.url = url

    @Slot()
    def run(self) -> None:
        try:
            video = YouTube(self.url, client="WEB")
            all_video_streams = [
                stream for stream in video.streams
                if getattr(stream, "resolution", None)
            ]
            mp4_streams = [
                stream for stream in video.streams.filter(file_extension="mp4")
                if getattr(stream, "resolution", None)
            ]
            video_streams = mp4_streams or all_video_streams
            video_streams.sort(
                key=lambda stream: int(str(stream.resolution).rstrip("p") or 0),
                reverse=True,
            )
            resolutions = list(dict.fromkeys(stream.resolution for stream in video_streams))
            title = getattr(video, "title", None) or "Video de YouTube"
            raw_info = getattr(video, "_info", {}) or {}
            thumb = youtube_core.fetch_best_thumbnail(video)
            self.result_ready.emit({
                "title": title,
                "author": getattr(video, "author", None) or "Canal de YouTube",
                "duration": raw_info.get("duration"),
                "thumbnail": thumb,
                "resolutions": resolutions or ["Mejor disponible"],
                "has_audio": bool(list(video.streams.filter(only_audio=True))),
                "has_video": bool(all_video_streams),
            })
        except Exception as exc:
            self.error.emit(str(exc))
        finally:
            self.done.emit()


class DownloadWorker(QObject):
    status = Signal(str)
    progress = Signal(int, float)
    completed = Signal(str)
    error = Signal(str)
    done = Signal()

    def __init__(self, url: str, mode: str, quality: str, folder: str, filename: str):
        super().__init__()
        self.url = url
        self.mode = mode
        self.quality = quality
        self.folder = folder
        self.filename = filename

    def _download_stream(
        self,
        yt: Any,
        stream: Any,
        directory: str,
        filename: str,
        progress_start: float,
        progress_end: float,
    ) -> str:
        last_time = [time.monotonic()]

        def on_progress(stream_obj, chunk, bytes_remaining):
            total = getattr(stream_obj, "filesize", 0) or 0
            if not total:
                return
            now = time.monotonic()
            elapsed = max(now - last_time[0], 0.001)
            last_time[0] = now
            fraction = max(0.0, min(1.0, (total - bytes_remaining) / total))
            percent = progress_start + fraction * (progress_end - progress_start)
            self.progress.emit(int(percent), max(0, int(chunk / elapsed)))

        yt.register_on_progress_callback(on_progress)
        try:
            return stream.download(output_path=directory, filename=filename)
        finally:
            try:
                yt.unregister_on_progress_callback(on_progress)
            except (AttributeError, ValueError):
                pass

    @staticmethod
    def _height(stream: Any) -> int:
        try:
            return int(str(getattr(stream, "resolution", "0p")).rstrip("p"))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _abr_value(stream: Any) -> int:
        raw = str(getattr(stream, "abr", "") or "")
        match = re.search(r"\d+", raw)
        return int(match.group(0)) if match else 0

    def _ffmpeg(self, args: list[str]) -> None:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        result = subprocess.run(
            [youtube_core.FFMPEG_PATH, "-hide_banner", "-loglevel", "error", "-y", *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "No se pudo convertir el archivo.")

    def _finish_metadata(self, yt: Any, output: str) -> None:
        self.status.emit("Aplicando título, artista y carátula…")
        self.progress.emit(94, 0)
        thumbnail = youtube_core.fetch_best_thumbnail(yt)
        title, artist = youtube_core.parse_artist_title(
            getattr(yt, "title", None), getattr(yt, "author", None)
        )
        metadata_result = youtube_core.agregar_metadatos_y_miniatura(
            output,
            yt,
            img_data=thumbnail,
            title_override=title,
            artist_override=artist,
        )
        if str(metadata_result).lower().startswith("aviso"):
            self.status.emit("Descarga lista; la carátula no se pudo agregar.")
        else:
            self.status.emit("Descarga completada.")
        self.progress.emit(100, 0)

    @Slot()
    def run(self) -> None:
        try:
            os.makedirs(self.folder, exist_ok=True)
            yt = YouTube(self.url, client="WEB")
            extension = "mp3" if self.mode == "audio" else "mp4"
            output = os.path.join(self.folder, f"{self.filename}.{extension}")
            if os.path.exists(output):
                os.remove(output)

            with tempfile.TemporaryDirectory(prefix="youtube-jomb-") as temp_dir:
                if self.mode == "audio":
                    self.status.emit("Buscando la mejor pista de audio…")
                    audio_streams = list(yt.streams.filter(only_audio=True))
                    if not audio_streams:
                        raise RuntimeError("No se encontró una pista de audio compatible.")
                    audio_streams.sort(key=self._abr_value, reverse=True)
                    audio = audio_streams[0]
                    source_ext = (getattr(audio, "subtype", None) or "m4a").lower()
                    source = self._download_stream(
                        yt, audio, temp_dir, f"audio.{source_ext}", 3, 82
                    )
                    match = re.search(r"\d+", self.quality or "")
                    bitrate = f"{match.group(0)}k" if match else "192k"
                    self.status.emit("Convirtiendo a MP3…")
                    youtube_core.convertir(
                        source,
                        output,
                        bitrate=bitrate,
                        title=title,
                        artist=artist,
                    )
                else:
                    self.status.emit("Buscando la calidad de vídeo…")
                    video_streams = [
                        stream for stream in yt.streams.filter(file_extension="mp4")
                        if getattr(stream, "resolution", None)
                    ]
                    if not video_streams:
                        video_streams = [
                            stream for stream in yt.streams
                            if getattr(stream, "resolution", None)
                        ]
                    requested = re.search(r"\d+", self.quality or "")
                    requested_height = int(requested.group(0)) if requested else None
                    exact = [
                        stream for stream in video_streams
                        if self._height(stream) == requested_height
                    ] if requested_height else []
                    candidates = exact or video_streams
                    candidates.sort(
                        key=lambda stream: (
                            self._height(stream),
                            bool(getattr(stream, "is_progressive", False)),
                        ),
                        reverse=True,
                    )
                    if not candidates:
                        raise RuntimeError("No se encontró vídeo compatible.")
                    video = candidates[0]
                    video_ext = (getattr(video, "subtype", None) or "mp4").lower()
                    video_path = self._download_stream(
                        yt, video, temp_dir, f"video.{video_ext}", 3, 62
                    )

                    if getattr(video, "is_progressive", False):
                        if video_ext == "mp4":
                            shutil.move(video_path, output)
                        else:
                            self.status.emit("Preparando el archivo MP4…")
                            try:
                                youtube_core.convertir(
                                    video_path,
                                    output,
                                    title=title,
                                    artist=artist,
                                )
                            except RuntimeError:
                                self._ffmpeg([
                                    "-i", video_path, "-c:v", "libx264", "-preset", "veryfast",
                                    "-crf", "23", "-c:a", "aac", "-movflags", "+faststart", output,
                                ])
                    else:
                        audio_streams = list(yt.streams.filter(only_audio=True))
                        if not audio_streams:
                            raise RuntimeError("No se encontró una pista de audio compatible.")
                        audio_streams.sort(
                            key=lambda stream: (
                                getattr(stream, "subtype", None) in ("m4a", "mp4"),
                                self._abr_value(stream),
                            ),
                            reverse=True,
                        )
                        audio = audio_streams[0]
                        audio_ext = (getattr(audio, "subtype", None) or "m4a").lower()
                        audio_path = self._download_stream(
                            yt, audio, temp_dir, f"audio.{audio_ext}", 62, 88
                        )
                        self.status.emit("Uniendo vídeo y audio…")
                        merge_args = [
                            "-i", video_path, "-i", audio_path,
                            "-map", "0:v:0", "-map", "1:a:0",
                            "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", output,
                        ]
                        try:
                            self._ffmpeg(merge_args)
                        except RuntimeError:
                            self._ffmpeg([
                                "-i", video_path, "-i", audio_path,
                                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264",
                                "-preset", "veryfast", "-crf", "23", "-c:a", "aac",
                                "-movflags", "+faststart", output,
                            ])

            self._finish_metadata(yt, output)
            self.completed.emit(output)
        except Exception as exc:
            self.error.emit(str(exc))
        finally:
            self.done.emit()
