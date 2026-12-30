"""Background jobs for the Qt interface; no widget work happens here."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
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

    @staticmethod
    def _parse_height(stream: Any) -> int:
        raw = str(getattr(stream, "resolution", "") or "")
        match = re.search(r"\d+", raw)
        return int(match.group(0)) if match else 0

    @Slot()
    def run(self) -> None:
        try:
            video = YouTube(self.url, client="WEB")
            streams = list(video.streams)

            all_video_streams = [
                stream for stream in streams
                if getattr(stream, "resolution", None)
            ]
            mp4_streams = [
                stream for stream in all_video_streams
                if (getattr(stream, "subtype", None) or "").lower() == "mp4"
            ]
            video_streams = mp4_streams or all_video_streams
            video_streams.sort(key=self._parse_height, reverse=True)

            resolutions = list(dict.fromkeys(stream.resolution for stream in video_streams))
            has_audio = any(getattr(stream, "is_audio_only", False) or (
                not getattr(stream, "resolution", None) and getattr(stream, "abr", None)
            ) for stream in streams)
            if not has_audio:
                has_audio = bool(list(video.streams.filter(only_audio=True)))

            title = getattr(video, "title", None) or "Video de YouTube"
            raw_info = getattr(video, "_info", {}) or {}
            thumb = youtube_core.fetch_best_thumbnail(video)

            self.result_ready.emit({
                "title": title,
                "author": getattr(video, "author", None) or "Canal de YouTube",
                "duration": raw_info.get("duration"),
                "thumbnail": thumb,
                "resolutions": resolutions or ["Mejor disponible"],
                "has_audio": has_audio,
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
    cancelled = Signal()
    error = Signal(str)
    done = Signal()

    def __init__(self, url: str, mode: str, quality: str, folder: str, filename: str):
        super().__init__()
        self.url = url
        self.mode = mode
        self.quality = quality
        self.folder = folder
        self.filename = filename
        self._cancel_requested = threading.Event()
        self._process_lock = threading.Lock()
        self._active_process: subprocess.Popen | None = None

    def cancel(self) -> None:
        self._cancel_requested.set()
        with self._process_lock:
            process = self._active_process
        if process and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass

    def _check_cancelled(self) -> None:
        if self._cancel_requested.is_set():
            raise InterruptedError("Descarga cancelada.")

    def _download_stream(
        self,
        yt: Any,
        stream: Any,
        directory: str,
        filename: str,
        progress_start: float,
        progress_end: float,
    ) -> str:
        last_emit = [0.0]
        last_time = [time.monotonic()]

        def on_progress(stream_obj, chunk, bytes_remaining):
            self._check_cancelled()
            total = getattr(stream_obj, "filesize", 0) or 0
            if not total:
                return
            now = time.monotonic()
            elapsed = max(now - last_time[0], 0.001)
            last_time[0] = now
            fraction = max(0.0, min(1.0, (total - bytes_remaining) / total))
            percent = progress_start + fraction * (progress_end - progress_start)
            if (now - last_emit[0]) >= 0.08 or fraction >= 1.0:
                last_emit[0] = now
                self.progress.emit(int(percent), max(0.0, chunk / elapsed))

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
        raw = str(getattr(stream, "resolution", "") or "")
        match = re.search(r"\d+", raw)
        return int(match.group(0)) if match else 0

    @staticmethod
    def _abr_value(stream: Any) -> int:
        raw = str(getattr(stream, "abr", "") or "")
        match = re.search(r"\d+", raw)
        return int(match.group(0)) if match else 0

    def _ffmpeg(self, args: list[str]) -> None:
        self._check_cancelled()
        if not youtube_core.FFMPEG_PATH:
            raise RuntimeError("No se encontró ffmpeg configurado.")

        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        process = subprocess.Popen(
            [youtube_core.FFMPEG_PATH, "-hide_banner", "-loglevel", "error", "-y", *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )
        with self._process_lock:
            self._active_process = process
        try:
            _, stderr = process.communicate()
        finally:
            with self._process_lock:
                self._active_process = None

        if process.returncode:
            self._check_cancelled()
            raise RuntimeError((stderr or "").strip() or "No se pudo convertir el archivo.")

    def _finish_metadata(self, yt: Any, target_file: str) -> str:
        self.status.emit("Aplicando título, artista y carátula…")
        self.progress.emit(94, 0)
        thumbnail = youtube_core.fetch_best_thumbnail(yt)
        title, artist = youtube_core.parse_artist_title(
            getattr(yt, "title", None), getattr(yt, "author", None)
        )
        metadata_result = youtube_core.agregar_metadatos_y_miniatura(
            target_file,
            yt,
            img_data=thumbnail,
            title_override=title,
            artist_override=artist,
        )
        if str(metadata_result).lower().startswith("aviso"):
            return "Descarga lista; la carátula no se pudo agregar."
        return "Descarga completada."

    @Slot()
    def run(self) -> None:
        partial_output: str | None = None
        replaced = False
        try:
            self._check_cancelled()
            safe_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", self.filename).strip(" .")
            if not safe_name:
                raise ValueError("Nombre de archivo inválido.")

            os.makedirs(self.folder, exist_ok=True)
            yt = YouTube(self.url, client="WEB")
            title, artist = youtube_core.parse_artist_title(
                getattr(yt, "title", None), getattr(yt, "author", None)
            )

            extension = "mp3" if self.mode == "audio" else "mp4"
            output = os.path.join(self.folder, f"{safe_name}.{extension}")
            partial_output = os.path.join(
                self.folder, f".{safe_name}.partial.{extension}"
            )
            if os.path.exists(partial_output):
                os.remove(partial_output)

            streams = list(yt.streams)
            with tempfile.TemporaryDirectory(prefix="youtube-jomb-") as temp_dir:
                if self.mode == "audio":
                    self._check_cancelled()
                    self.status.emit("Buscando la mejor pista de audio…")
                    audio_streams = [
                        s for s in streams
                        if not getattr(s, "resolution", None) and getattr(s, "abr", None)
                    ] or list(yt.streams.filter(only_audio=True))
                    if not audio_streams:
                        raise RuntimeError("No se encontró una pista de audio compatible.")
                    audio_streams.sort(key=self._abr_value, reverse=True)
                    audio = audio_streams[0]
                    source_ext = (getattr(audio, "subtype", None) or "m4a").lower()
                    source = self._download_stream(
                        yt, audio, temp_dir, f"audio.{source_ext}", 3, 82
                    )
                    self._check_cancelled()
                    match = re.search(r"\d+", self.quality or "")
                    bitrate = f"{match.group(0)}k" if match else "192k"
                    self.status.emit("Convirtiendo a MP3…")
                    youtube_core.convertir(
                        source,
                        partial_output,
                        bitrate=bitrate,
                        title=title,
                        artist=artist,
                    )
                else:
                    self._check_cancelled()
                    self.status.emit("Buscando la calidad de vídeo…")
                    all_video = [s for s in streams if getattr(s, "resolution", None)]
                    mp4_video = [
                        s for s in all_video
                        if (getattr(s, "subtype", None) or "").lower() == "mp4"
                    ]
                    video_streams = mp4_video or all_video
                    requested = re.search(r"\d+", self.quality or "")
                    requested_height = int(requested.group(0)) if requested else None
                    exact = [
                        s for s in video_streams
                        if self._height(s) == requested_height
                    ] if requested_height else []
                    candidates = exact or video_streams
                    candidates.sort(
                        key=lambda s: (
                            self._height(s),
                            bool(getattr(s, "is_progressive", False)),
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
                    self._check_cancelled()

                    if getattr(video, "is_progressive", False):
                        if video_ext == "mp4":
                            shutil.move(video_path, partial_output)
                        else:
                            self.status.emit("Preparando el archivo MP4…")
                            try:
                                youtube_core.convertir(
                                    video_path,
                                    partial_output,
                                    title=title,
                                    artist=artist,
                                )
                            except RuntimeError:
                                self._ffmpeg([
                                    "-i", video_path, "-c:v", "libx264", "-preset", "veryfast",
                                    "-crf", "23", "-c:a", "aac", "-movflags", "+faststart", partial_output,
                                ])
                    else:
                        audio_streams = [
                            s for s in streams
                            if not getattr(s, "resolution", None) and getattr(s, "abr", None)
                        ] or list(yt.streams.filter(only_audio=True))
                        if not audio_streams:
                            raise RuntimeError("No se encontró una pista de audio compatible.")
                        audio_streams.sort(
                            key=lambda s: (
                                (getattr(s, "subtype", None) or "").lower() in ("m4a", "mp4"),
                                self._abr_value(s),
                            ),
                            reverse=True,
                        )
                        audio = audio_streams[0]
                        audio_ext = (getattr(audio, "subtype", None) or "m4a").lower()
                        audio_path = self._download_stream(
                            yt, audio, temp_dir, f"audio.{audio_ext}", 62, 88
                        )
                        self._check_cancelled()
                        self.status.emit("Uniendo vídeo y audio…")
                        merge_args = [
                            "-i", video_path, "-i", audio_path,
                            "-map", "0:v:0", "-map", "1:a:0",
                            "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", partial_output,
                        ]
                        try:
                            self._ffmpeg(merge_args)
                        except RuntimeError:
                            self._ffmpeg([
                                "-i", video_path, "-i", audio_path,
                                "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264",
                                "-preset", "veryfast", "-crf", "23", "-c:a", "aac",
                                "-movflags", "+faststart", partial_output,
                            ])

            self._check_cancelled()
            os.replace(partial_output, output)
            replaced = True
            final_msg = self._finish_metadata(yt, output)
            self.status.emit(final_msg)
            self.progress.emit(100, 0)
            self.completed.emit(output)
        except InterruptedError:
            self.cancelled.emit()
        except Exception as exc:
            self.error.emit(str(exc))
        finally:
            if not replaced and partial_output and os.path.exists(partial_output):
                try:
                    os.remove(partial_output)
                except OSError:
                    pass
            self.done.emit()
