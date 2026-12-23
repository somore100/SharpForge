"""The job queue inside the window: add jobs while others run, remove and
reorder waiting ones, retry failures, and pick up where you left off."""

import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QVBoxLayout, QWidget,
)

from engine.batchtools import parse_prompts
from engine.cleanup_ui import best_mesh
from engine.engine_setup import ensure_engine
from engine.enhance_ui import BUTTON_STYLE
from engine.jobqueue import DONE, FAILED, MAX_QUEUE, QUEUED, RUNNING, JobQueue
from engine.runtime import app_data_dir

GLYPH = {QUEUED: "\u00b7", RUNNING: "\u25b6", DONE: "\u2713", FAILED: "\u2717"}
COLOR = {QUEUED: "#aab4c8", RUNNING: "#7fb0ff", DONE: "#6ee7a0", FAILED: "#ff8a8a"}


class QueueRunner(QThread):
    log = Signal(str)
    job_started = Signal(int)
    job_done = Signal(int, bool)
    drained = Signal(bool)  # True if stopped before the queue was empty

    def __init__(self, queue, run_generator):
        super().__init__()
        self.queue = queue
        self.run_generator = run_generator
        self._stop = False

    def request_stop(self):
        self._stop = True

    def run(self):
        stopped = False
        while True:
            if self._stop:
                stopped = self.queue.has_queued()
                if stopped:
                    self.log.emit("Queue stopped before the next job.")
                break
            job = self.queue.next_queued()
            if job is None:
                break
            counts = self.queue.counts()
            self.job_started.emit(job.id)
            self.log.emit("")
            self.log.emit("=" * 42)
            self.log.emit(f"JOB {job.number}  ({counts[DONE] + counts[FAILED] + 1}/{counts['total']})")
            self.log.emit(f"Prompt: {job.prompt}")
            self.log.emit(f"Output: {job.folder}")
            ok, message = False, ""
            try:
                Path(job.folder).mkdir(parents=True, exist_ok=True)
                code = self.run_generator(job.prompt, Path(job.folder), self.log)
                ok = code == 0
                message = "" if ok else f"exit code {code}"
            except Exception as error:  # a failed job never stops the queue
                message = str(error)
            self.log.emit(f"JOB {job.number}: " + ("COMPLETED" if ok else f"FAILED ({message})"))
            self.queue.finish(job.id, ok, message)
            self.job_done.emit(job.id, ok)
        self.drained.emit(stopped)


class QueueMixin:
    # ---- plumbing
    def _m(self):
        return sys.modules[type(self).__module__]

    def _jobq(self):
        if not hasattr(self, "jobq"):
            self.jobq = JobQueue()
            self.queue_runner = None
            self._queue_live = False  # becomes True once this session adds or restores jobs
        return self.jobq

    def _single_running(self):
        worker = getattr(self, "worker", None)
        return worker is not None and worker.isRunning()

    # ---- batch box
    def update_batch_count(self):
        count = len(parse_prompts(self.batch_prompts.toPlainText()))
        if count == 0:
            text, color = "No prompts yet", "#8892a6"
        elif count > MAX_QUEUE:
            text, color = f"{count} prompts detected - over the limit of {MAX_QUEUE}", "#ff8a8a"
        else:
            noun = "prompt" if count == 1 else "prompts"
            text, color = f"{count} {noun} detected", "#6ee7a0"
        self.batch_count.setText(text)
        self.batch_count.setStyleSheet(f"color: {color};")

    def start_batch(self):
        if not ensure_engine(self):
            return
        prompts = parse_prompts(self.batch_prompts.toPlainText())
        if not prompts:
            QMessageBox.warning(self, "No prompts", "Enter at least one prompt.")
            return
        queue = self._jobq()
        if not (queue.has_queued() or queue.counts()[RUNNING]):
            batch_name = datetime.now().strftime("batch_%Y%m%d_%H%M%S")
            queue.start_session(self._m().BATCH_OUTPUT / batch_name)
            self.results.clear()
        try:
            added = queue.add(prompts)
        except ValueError as error:
            QMessageBox.warning(self, "Too many prompts", str(error))
            return
        self._queue_live = True
        noun = "job" if len(added) == 1 else "jobs"
        self.log.append(f"Added {len(added)} {noun} to the queue.")
        self.refresh_queue()
        self._start_runner()

    # ---- running
    def _start_runner(self):
        queue = self._jobq()
        if getattr(self, "queue_runner", None) is not None and self.queue_runner.isRunning():
            return
        if not queue.has_queued():
            return
        if self._single_running():
            self.status.setText("Queued • starts after the current generation")
            return
        self.set_running(True)
        self.batch_button.setEnabled(True)
        self.batch_button.setText("Add to Queue")
        self.stop_button.setEnabled(True)
        runner = QueueRunner(queue, self._m().run_generator)
        runner.log.connect(self.log.append)
        runner.job_started.connect(self.queue_job_started)
        runner.job_done.connect(self.queue_job_done)
        runner.drained.connect(self.queue_drained)
        self.queue_runner = self.batch_worker = runner
        runner.start()
        self._queue_status()
        self.refresh_queue()

    def queue_after_single(self):
        """Called when a single generation ends: let a waiting queue start."""
        if hasattr(self, "jobq") and self.jobq.has_queued():
            self._start_runner()

    def _queue_status(self):
        c = self._jobq().counts()
        finished = c[DONE] + c[FAILED]
        self.status.setText(f"Queue running • {finished}/{c['total']} finished")

    def queue_job_started(self, job_id):
        self.refresh_queue()
        self._queue_status()

    def queue_job_done(self, job_id, ok):
        job = self._jobq().get(job_id)
        if job is None:
            return
        self.auto_clean_job(ok, job.folder, job.number)
        self.add_result_item(ok, job.prompt, job.folder, job.number)
        self._queue_status()
        if ok:
            self.latest_output_dir = Path(job.folder)
            try:
                self.load_mesh(best_mesh(self.latest_output_dir))
                self.obj_button.setEnabled(True)
                self.ply_button.setEnabled(True)
            except Exception as error:
                self.log.append(f"Preview error for job {job.number}: {error}")
        self.refresh_queue()

    def queue_drained(self, stopped):
        runner = self.queue_runner
        if runner is not None:
            runner.wait()  # let the thread finish before dropping our reference
        self.queue_runner = self.batch_worker = None
        self.set_running(False)
        self.batch_button.setText("Start Batch")
        waiting = self._jobq().counts()[QUEUED]
        if stopped:
            self.status.setText(f"Queue stopped • {waiting} waiting")
            self.log.append(f"Queue stopped. {waiting} job(s) are still waiting; press Resume.")
        elif waiting:  # jobs were added just as the runner finished
            self._start_runner()
            return
        else:
            c = self._jobq().counts()
            self.status.setText("Batch complete!" if not c[FAILED] else f"Done • {c[FAILED]} failed")
            self.log.append("All queued jobs have finished.")
        self.refresh_queue()

    def stop_batch(self):
        runner = getattr(self, "queue_runner", None)
        if runner is not None and runner.isRunning():
            runner.request_stop()
            self.stop_button.setEnabled(False)
            self.status.setText("Stop requested • finishing current generation...")
            self.log.append("Stop requested. The current job will finish first.")

    # ---- queue panel
    def build_queue_ui(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        self.queue_title = QLabel("Queue")
        self.queue_title.setStyleSheet("color: #aab4c8;")
        layout.addWidget(self.queue_title)
        self.queue_list = QListWidget()
        self.queue_list.setStyleSheet(
            "QListWidget { background: #151820; border: 1px solid #414858; border-radius: 7px; }"
            "QListWidget::item { padding: 2px 4px; }"
            "QListWidget::item:selected { background: #2b3140; }")
        self.queue_list.itemClicked.connect(self._queue_item_clicked)
        self.queue_list.itemSelectionChanged.connect(self._queue_buttons)
        layout.addWidget(self.queue_list, 1)
        row = QHBoxLayout()
        specs = [("queue_up", "\u25b2", "Move the selected waiting job up", lambda: self._queue_move(-1)),
                 ("queue_down", "\u25bc", "Move the selected waiting job down", lambda: self._queue_move(1)),
                 ("queue_remove", "Remove", "Remove the selected waiting job", self._queue_remove),
                 ("queue_retry", "Retry", "Put failed jobs back in the queue", self._queue_retry),
                 ("queue_clear", "Clear done", "Remove finished jobs from the list", self._queue_clear),
                 ("queue_resume", "Resume", "Start the waiting jobs", self._start_runner)]
        for name, text, tip, slot in specs:
            button = QPushButton(text)
            button.setStyleSheet(BUTTON_STYLE)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            setattr(self, name, button)
            row.addWidget(button)
        layout.addLayout(row)
        self.queue_panel = panel
        self.refresh_queue()
        return panel

    def _selected_job(self):
        item = self.queue_list.currentItem() if hasattr(self, "queue_list") else None
        return self._jobq().get(item.data(Qt.UserRole)) if item else None

    def _queue_buttons(self):
        if not hasattr(self, "queue_list"):
            return
        job, c = self._selected_job(), self._jobq().counts()
        waiting = job is not None and job.status == QUEUED
        self.queue_up.setEnabled(waiting)
        self.queue_down.setEnabled(waiting)
        self.queue_remove.setEnabled(waiting)
        self.queue_retry.setEnabled(c[FAILED] > 0)
        self.queue_clear.setEnabled(c[DONE] + c[FAILED] > 0)
        running = getattr(self, "queue_runner", None) is not None
        self.queue_resume.setEnabled(c[QUEUED] > 0 and not running)

    def refresh_queue(self):
        if hasattr(self, "queue_list"):
            keep = self._selected_job()
            self.queue_list.blockSignals(True)
            self.queue_list.clear()
            for job in self._jobq().jobs:
                short = job.prompt if len(job.prompt) <= 34 else job.prompt[:33] + "\u2026"
                item = QListWidgetItem(f"{GLYPH[job.status]} {job.number:02d}  {short}")
                item.setData(Qt.UserRole, job.id)
                item.setForeground(QColor(COLOR[job.status]))
                item.setToolTip(job.prompt + (f"\nFAILED: {job.message}" if job.status == FAILED else ""))
                self.queue_list.addItem(item)
                if keep is not None and job.id == keep.id:
                    self.queue_list.setCurrentItem(item)
            self.queue_list.blockSignals(False)
            c = self._jobq().counts()
            self.queue_title.setText(
                f"Queue  \u2022  {c[QUEUED]} waiting, {c[RUNNING]} running, {c[DONE]} done"
                + (f", {c[FAILED]} failed" if c[FAILED] else ""))
            self._queue_buttons()
        self.save_queue()

    def _queue_item_clicked(self, item):
        job = self._jobq().get(item.data(Qt.UserRole))
        if job and job.status == DONE:
            self.latest_output_dir = Path(job.folder)
            try:
                self.load_mesh(best_mesh(self.latest_output_dir))
                self.obj_button.setEnabled(True)
                self.ply_button.setEnabled(True)
                self.status.setText(f"Previewing: {job.prompt}")
            except Exception as error:
                self.log.append(f"Preview error: {error}")

    def _queue_move(self, delta):
        job = self._selected_job()
        if job and self._jobq().move(job.id, delta):
            self.refresh_queue()

    def _queue_remove(self):
        job = self._selected_job()
        if job and self._jobq().remove(job.id):
            self.refresh_queue()

    def _queue_retry(self):
        queue = self._jobq()
        self._queue_live = True
        for job in [j for j in queue.jobs if j.status == FAILED]:
            queue.retry(job.id)
        self.refresh_queue()
        self._start_runner()

    def _queue_clear(self):
        self._jobq().clear_finished()
        self.refresh_queue()

    # ---- remembering the queue between sessions
    def _queue_file(self):
        return app_data_dir() / "queue.json"

    def save_queue(self):
        if not getattr(self, "_queue_live", False):
            return  # never wipe last session's saved queue before it is restored
        try:
            c = self._jobq().counts()
            if c[QUEUED] + c[RUNNING]:
                self.jobq.save(self._queue_file())
            else:
                self._queue_file().unlink(missing_ok=True)
        except OSError:
            pass

    def restore_queue(self):
        """Offer to bring back jobs that were still waiting when the app closed."""
        try:
            queue = JobQueue.load(self._queue_file())
        except (OSError, ValueError, TypeError):
            return False
        waiting = [j for j in queue.jobs if j.status == QUEUED]
        if not waiting or queue.batch_dir is None:
            return False
        answer = QMessageBox.question(
            self, "Unfinished queue",
            f"{len(waiting)} job(s) were still waiting last time. Restore them?")
        if answer != QMessageBox.Yes:
            self._queue_file().unlink(missing_ok=True)
            return False
        queue.jobs = waiting
        self.jobq, self.queue_runner, self._queue_live = queue, None, True
        self.refresh_queue()
        self.status.setText(f"Queue restored • {len(waiting)} waiting (press Resume)")
        return True
