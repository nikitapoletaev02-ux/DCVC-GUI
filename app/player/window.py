from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from app.container.matroska import read_dcvc_mkv
from app.player.rt_decode import RTDecoder


class PlaybackWorker(QThread):
    frame_ready = Signal(QImage)
    metadata_ready = Signal(dict)
    failed = Signal(str)
    finished_playback = Signal()

    def __init__(self, path: str):
        super().__init__()
        self.path = path
        self._stop = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self._pause_started: float | None = None
        self._paused_total = 0.0

    def pause(self) -> None:
        if self._resume.is_set():
            self._pause_started = time.monotonic()
            self._resume.clear()

    def resume(self) -> None:
        if not self._resume.is_set():
            if self._pause_started is not None:
                self._paused_total += time.monotonic() - self._pause_started
                self._pause_started = None
            self._resume.set()

    def stop(self) -> None:
        self._stop.set()
        self.resume()

    def _wait_until_playing(self) -> bool:
        while not self._stop.is_set():
            if self._resume.wait(0.1):
                return True
        return False

    def run(self) -> None:
        try:
            video = read_dcvc_mkv(self.path)
            self.metadata_ready.emit(video.metadata)
            decoder = RTDecoder(video.metadata)
            first_pts = video.packets[0].pts_ms
            clock_start = time.monotonic()
            for packet in video.packets:
                if self._stop.is_set() or not self._wait_until_playing():
                    break

                target = (
                    clock_start
                    + max(0, packet.pts_ms - first_pts) / 1000.0
                    + self._paused_total
                )
                while not self._stop.is_set():
                    if not self._wait_until_playing():
                        break
                    target = (
                        clock_start
                        + max(0, packet.pts_ms - first_pts) / 1000.0
                        + self._paused_total
                    )
                    delay = target - time.monotonic()
                    if delay <= 0:
                        break
                    time.sleep(min(0.03, delay))
                if self._stop.is_set():
                    break

                rgb = decoder.decode(packet.payload)
                height, width, _ = rgb.shape
                image = QImage(
                    rgb.data, width, height, rgb.strides[0], QImage.Format.Format_RGB888
                ).copy()
                self.frame_ready.emit(image)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.finished_playback.emit()


class PlayerWindow(QMainWindow):
    def __init__(self, path: str | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("DCVC Player")
        self.resize(1000, 650)
        self.worker: PlaybackWorker | None = None

        self.video_label = QLabel("Open a DCVC-RT MKV file to play")
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_label.setMinimumSize(640, 360)
        self.video_label.setStyleSheet("background:#101318;color:#cbd5e1;border-radius:8px;")

        self.status_label = QLabel("Ready")
        self.open_button = QPushButton("Open MKV")
        self.play_button = QPushButton("Play")
        self.pause_button = QPushButton("Pause")
        self.stop_button = QPushButton("Stop")
        self.play_button.setEnabled(False)
        self.pause_button.setEnabled(False)
        self.stop_button.setEnabled(False)

        controls = QHBoxLayout()
        for button in (self.open_button, self.play_button, self.pause_button, self.stop_button):
            controls.addWidget(button)
        controls.addStretch(1)

        layout = QVBoxLayout()
        layout.addWidget(self.video_label, 1)
        layout.addLayout(controls)
        layout.addWidget(self.status_label)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)

        self.open_button.clicked.connect(self.open_file)
        self.play_button.clicked.connect(self.play)
        self.pause_button.clicked.connect(self.pause)
        self.stop_button.clicked.connect(self.stop)

        if path:
            self.load_file(path)

    def open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open DCVC-RT Matroska", "", "Matroska video (*.mkv)"
        )
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> None:
        self.stop()
        self._start_worker(path)

    def _start_worker(self, path: str) -> None:
        self.current_path = str(Path(path).resolve())
        self.status_label.setText(f"Opening {Path(path).name}…")
        self.worker = PlaybackWorker(self.current_path)
        self.worker.frame_ready.connect(self.show_frame)
        self.worker.metadata_ready.connect(self.show_metadata)
        self.worker.failed.connect(self.show_error)
        self.worker.finished_playback.connect(self.playback_finished)
        self.play_button.setEnabled(True)
        self.pause_button.setEnabled(True)
        self.stop_button.setEnabled(True)
        self.worker.start()

    def show_metadata(self, metadata: dict) -> None:
        self.status_label.setText(
            f"{Path(self.current_path).name} — {metadata.get('width')}x{metadata.get('height')} "
            f"— DCVC-RT QP {metadata.get('qp')}"
        )

    def show_frame(self, image: QImage) -> None:
        pixmap = QPixmap.fromImage(image)
        self.video_label.setPixmap(
            pixmap.scaled(
                self.video_label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def play(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.resume()

    def pause(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.pause()

    def stop(self) -> None:
        if self.worker:
            self.worker.stop()
            if self.worker.isRunning():
                self.worker.wait()
            self.worker = None
        self.play_button.setEnabled(False)
        self.pause_button.setEnabled(False)
        self.stop_button.setEnabled(False)

    def show_error(self, message: str) -> None:
        self.status_label.setText("Playback error")
        QMessageBox.critical(self, "DCVC Player", message)

    def playback_finished(self) -> None:
        if self.status_label.text() == "Playback error":
            return
        self.status_label.setText(self.status_label.text().split(" — ")[0] + " — Finished")
        self.play_button.setEnabled(False)
        self.pause_button.setEnabled(False)
        self.stop_button.setEnabled(False)

    def closeEvent(self, event) -> None:
        self.stop()
        super().closeEvent(event)
