"""A small, Qt-free job queue shared by the app, the command line and MCP.

Jobs run one at a time. You can add jobs while others are running, remove or
reorder the ones still waiting, retry failed ones, and save/restore the queue.
"""

import json
import re
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

MAX_QUEUE = 500
QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"


def slugify(prompt):
    return re.sub(r"[^a-zA-Z0-9]+", "_", prompt.lower()).strip("_")[:35] or "model"


@dataclass
class Job:
    id: int
    number: int          # position inside its batch folder (01, 02, ...)
    prompt: str
    folder: str
    status: str = QUEUED
    message: str = ""


class JobQueue:
    def __init__(self):
        self._lock = threading.RLock()
        self.jobs = []
        self.batch_dir = None
        self._next_id = 1
        self._count = 0  # jobs created in the current batch folder

    # -- building the queue
    def start_session(self, batch_dir):
        """New batch folder: forget finished jobs, keep anything still waiting."""
        with self._lock:
            self.jobs = [j for j in self.jobs if j.status in (QUEUED, RUNNING)]
            self.batch_dir = str(batch_dir)
            self._count = len(self.jobs)

    def add(self, prompts):
        """Append prompts; returns the new Jobs. Raises ValueError over the limit."""
        with self._lock:
            waiting = sum(1 for j in self.jobs if j.status in (QUEUED, RUNNING))
            if waiting + len(prompts) > MAX_QUEUE:
                raise ValueError(f"The queue can hold {MAX_QUEUE} waiting jobs.")
            if self.batch_dir is None:
                raise RuntimeError("start_session() must be called first.")
            added = []
            for prompt in prompts:
                self._count += 1
                job = Job(self._next_id, self._count, prompt,
                          str(Path(self.batch_dir) / f"{self._count:02d}_{slugify(prompt)}"))
                self._next_id += 1
                self.jobs.append(job)
                added.append(job)
            return added

    # -- running
    def next_queued(self):
        with self._lock:
            for job in self.jobs:
                if job.status == QUEUED:
                    job.status = RUNNING
                    return job
            return None

    def finish(self, job_id, ok, message=""):
        with self._lock:
            job = self.get(job_id)
            if job:
                job.status, job.message = (DONE if ok else FAILED), message

    # -- editing
    def get(self, job_id):
        with self._lock:
            return next((j for j in self.jobs if j.id == job_id), None)

    def remove(self, job_id):
        with self._lock:
            job = self.get(job_id)
            if job and job.status == QUEUED:
                self.jobs.remove(job)
                return True
            return False

    def move(self, job_id, delta):
        """Move a waiting job up (-1) or down (+1) among the waiting jobs."""
        with self._lock:
            job = self.get(job_id)
            if not job or job.status != QUEUED:
                return False
            waiting = [i for i, j in enumerate(self.jobs) if j.status == QUEUED]
            pos = waiting.index(self.jobs.index(job))
            target = pos + delta
            if not 0 <= target < len(waiting):
                return False
            a, b = waiting[pos], waiting[target]
            self.jobs[a], self.jobs[b] = self.jobs[b], self.jobs[a]
            return True

    def retry(self, job_id):
        with self._lock:
            job = self.get(job_id)
            if job and job.status == FAILED:
                job.status, job.message = QUEUED, ""
                return True
            return False

    def clear_finished(self):
        with self._lock:
            self.jobs = [j for j in self.jobs if j.status in (QUEUED, RUNNING)]

    # -- inspecting
    def has_queued(self):
        with self._lock:
            return any(j.status == QUEUED for j in self.jobs)

    def counts(self):
        with self._lock:
            out = {QUEUED: 0, RUNNING: 0, DONE: 0, FAILED: 0}
            for job in self.jobs:
                out[job.status] += 1
            out["total"] = len(self.jobs)
            return out

    # -- saving
    def to_dict(self):
        with self._lock:
            return {"batch_dir": self.batch_dir, "count": self._count,
                    "next_id": self._next_id, "jobs": [asdict(j) for j in self.jobs]}

    def save(self, path):
        data = self.to_dict()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        tmp.replace(path)

    @classmethod
    def load(cls, path):
        """Restore a saved queue. A job that was running is waiting again."""
        queue = cls()
        data = json.loads(Path(path).read_text())
        queue.batch_dir = data.get("batch_dir")
        queue._count = int(data.get("count", 0))
        queue._next_id = int(data.get("next_id", 1))
        for raw in data.get("jobs", []):
            job = Job(**raw)
            if job.status == RUNNING:
                job.status = QUEUED
            queue.jobs.append(job)
        return queue
