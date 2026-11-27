from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.engine.naming import output_path_for
from app.engine.probe import MediaToolError, find_tool, probe_video
from app.engine.rt_encode import EncoderError, encode_video
from app.player.window import PlayerWindow


class DropArea(QFrame):
    files_dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            "QFrame { border: 2px dashed #64748b; border-radius: 12px; "
            "background: #151b26; }"
        )
        layout = QVBoxLayout(self)
        title = QLabel("Drop video files here")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size:18px;font-weight:600;color:#e2e8f0;border:0;")
        subtitle = QLabel("MP4 · MKV · MOV · AVI · WebM")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet("color:#94a3b8;border:0;")
        layout.addStretch(1)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addStretch(1)
        self.setMinimumHeight(115)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        self.files_dropped.emit(paths)
        event.acceptProposedAction()


class EncodeWorker(QThread):
    progress = Signal(int, int, str)
    succeeded = Signal(int, str)
    failed = Signal(int, str)

    def __init__(self, row: int, source: str, qp: int, output: str):
        super().__init__()
        self.row = row
        self.source = source
        self.qp = qp
        self.output = output

    def run(self) -> None:
        try:
            def report(percent: int, message: str) -> None:
                self.progress.emit(self.row, percent, message)

            result = encode_video(self.source, self.qp, self.output, report)
            self.succeeded.emit(self.row, str(result))
        except Exception as exc:
            self.failed.emit(self.row, str(exc))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("DCVC Encoder")
        self.resize(950, 680)
        self.queue: list[str] = []
        self.pending_rows: list[int] = []
        self.worker: EncodeWorker | None = None
        self.player_windows: list[PlayerWindow] = []

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        top = QHBoxLayout()
        title = QLabel("DCVC Encoder")
        title.setStyleSheet("font-size:25px;font-weight:700;")
        self.runtime_label = QLabel("Checking FFmpeg and CUDA…")
        self.runtime_label.setStyleSheet("color:#94a3b8;")
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(self.runtime_label)
        layout.addLayout(top)

        self.drop_area = DropArea()
        self.drop_area.files_dropped.connect(self.add_files)
        layout.addWidget(self.drop_area)

        buttons = QHBoxLayout()
        add_button = QPushButton("Add videos")
        remove_button = QPushButton("Remove selected")
        self.encode_button = QPushButton("Encode queue")
        self.player_button = QPushButton("Open DCVC Player")
        self.encode_button.setDefault(True)
        buttons.addWidget(add_button)
        buttons.addWidget(remove_button)
        buttons.addStretch(1)
        buttons.addWidget(self.player_button)
        buttons.addWidget(self.encode_button)
        layout.addLayout(buttons)

        queue_title = QLabel("Encoding queue")
        queue_title.setStyleSheet("font-size:16px;font-weight:600;")
        layout.addWidget(queue_title)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Source", "Video", "Status", "Progress"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        layout.addWidget(self.table, 1)

        settings = QFrame()
        settings.setStyleSheet("QFrame { background:#151b26;border-radius:10px; }")
        settings_layout = QVBoxLayout(settings)
        settings_row = QHBoxLayout()
        settings_label = QLabel("DCVC-RT quantization (QP)")
        settings_label.setStyleSheet("font-weight:600;")
        self.qp_value = QLabel("32")
        self.qp_value.setStyleSheet("font-size:20px;font-weight:700;")
        settings_row.addWidget(settings_label)
        settings_row.addStretch(1)
        settings_row.addWidget(QLabel("Higher QP = smaller file"))
        settings_row.addWidget(self.qp_value)
        settings_layout.addLayout(settings_row)
        self.qp_slider = QSlider(Qt.Orientation.Horizontal)
        self.qp_slider.setRange(0, 63)
        self.qp_slider.setValue(32)
        self.qp_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.qp_slider.setTickInterval(8)
        self.qp_slider.valueChanged.connect(lambda value: self.qp_value.setText(str(value)))
        settings_layout.addWidget(self.qp_slider)
        layout.addWidget(settings)

        self.status_label = QLabel(
            "MVP: DCVC-RT → custom Matroska video track (V_DCV/RT). Audio is not included yet."
        )
        self.status_label.setStyleSheet("color:#94a3b8;")
        layout.addWidget(self.status_label)

        self.setCentralWidget(root)
        add_button.clicked.connect(self.choose_files)
        remove_button.clicked.connect(self.remove_selected)
        self.encode_button.clicked.connect(self.start_queue)
        self.player_button.clicked.connect(self.open_player)
        self._check_runtime()

    def _check_runtime(self) -> None:
        ffmpeg_ok = True
        try:
            find_tool("ffmpeg")
            find_tool("ffprobe")
        except MediaToolError:
            ffmpeg_ok = False
        try:
            import torch
            if torch.cuda.is_available():
                gpu = torch.cuda.get_device_name(0)
                major, minor = torch.cuda.get_device_capability(0)
                cuda_text = f"{gpu} · SM {major}.{minor}"
            else:
                cuda_text = "CUDA not available"
        except Exception:
            cuda_text = "PyTorch not installed"
        self.runtime_label.setText(
            f"FFmpeg: {'OK' if ffmpeg_ok else 'missing'} · {cuda_text}"
        )

    def choose_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add source videos", "",
            "Video files (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.ts);;All files (*.*)"
        )
        self.add_files(paths)

    def add_files(self, paths: list[str]) -> None:
        for raw_path in paths:
            path = str(Path(raw_path).expanduser().resolve())
            if not Path(path).is_file() or path in self.queue:
                continue
            self.queue.append(path)
            row = self.table.rowCount()
            self.table.insertRow(row)
            source_item = QTableWidgetItem(Path(path).name)
            source_item.setData(Qt.ItemDataRole.UserRole, path)
            self.table.setItem(row, 0, source_item)
            self.table.setItem(row, 1, QTableWidgetItem("Reading…"))
            self.table.setItem(row, 2, QTableWidgetItem("Queued"))
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            self.table.setCellWidget(row, 3, bar)
            try:
                info = probe_video(path)
                self.table.item(row, 1).setText(
                    f"{info.width}×{info.height} · {info.fps:.3f} FPS · {info.frame_count} frames"
                )
            except Exception as exc:
                self.table.item(row, 1).setText("Probe failed")
                self.table.item(row, 2).setText(str(exc)[:70])

    def remove_selected(self) -> None:
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Queue is active", "Wait until the active encode finishes.")
            return
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            source = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            if source in self.queue:
                self.queue.remove(source)
            self.table.removeRow(row)

    def start_queue(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        self.pending_rows = [
            row for row in range(self.table.rowCount())
            if self.table.item(row, 2).text() in ("Queued", "Failed")
        ]
        self.encode_button.setEnabled(False)
        self._start_next()

    def _start_next(self) -> None:
        if not self.pending_rows:
            self.encode_button.setEnabled(True)
            self.status_label.setText("Queue finished.")
            return
        row = self.pending_rows.pop(0)
        source = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if not source or not Path(source).is_file():
            self.table.item(row, 2).setText("Source missing")
            self._start_next()
            return
        qp = self.qp_slider.value()
        output = output_path_for(source, qp)
        self.table.item(row, 2).setText("Encoding")
        self.worker = EncodeWorker(row, source, qp, str(output))
        self.worker.progress.connect(self._on_progress)
        self.worker.succeeded.connect(self._on_success)
        self.worker.failed.connect(self._on_failure)
        self.worker.start()

    def _on_progress(self, row: int, percent: int, message: str) -> None:
        bar = self.table.cellWidget(row, 3)
        if bar:
            bar.setValue(percent)
        self.status_label.setText(message[:180])

    def _on_success(self, row: int, output: str) -> None:
        self.table.item(row, 2).setText("Complete")
        self.table.item(row, 0).setToolTip(f"Output: {output}")
        bar = self.table.cellWidget(row, 3)
        if bar:
            bar.setValue(100)
        self.status_label.setText(f"Created: {output}")
        self._start_next()

    def _on_failure(self, row: int, message: str) -> None:
        self.table.item(row, 2).setText("Failed")
        self.table.item(row, 2).setToolTip(message)
        self.status_label.setText(message[:220])
        QMessageBox.critical(
            self, "Encoding failed",
            f"{self.table.item(row, 0).text()}\n\n{message}"
        )
        self._start_next()

    def open_player(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open DCVC-RT MKV", "", "DCVC Matroska (*.mkv)"
        )
        if not path:
            return
        window = PlayerWindow(path, self)
        self.player_windows.append(window)
        window.show()

    def closeEvent(self, event) -> None:
        if self.worker and self.worker.isRunning():
            # Keep the QThread alive until its subprocess has finished.
            self.worker.wait()
        for player in self.player_windows:
            player.close()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    return app.exec()
