"""One background writer per app. Pause only at safe checkpoints."""

from threading import Condition, Thread, local
from uuid import uuid4

_current = local()


class Cancelled(Exception):
    pass


def progress(phase=None, done=0, total=0):
    job = getattr(_current, "job", None)
    if job:
        job.update(phase, done, total)


class Job:
    def __init__(self, name, work):
        self.cv = Condition()
        self.state = dict(id=uuid4().hex, name=name, status="running", phase="Starting", done=0, total=0)
        self.worker = Thread(target=self.run, args=(work,), daemon=True)
        self.worker.start()

    def snapshot(self):
        with self.cv:
            return dict(self.state)

    def control(self, action):
        with self.cv:
            current = self.state["status"]
            if action == "pause" and current == "running":
                self.state.update(status="pausing")
            if action == "resume" and current in ("pausing", "paused"):
                self.state.update(status="running")
            if action == "cancel" and current in ("pausing", "paused", "running"):
                self.state.update(status="cancelling")
            self.cv.notify_all()

    def update(self, phase=None, done=0, total=0):
        with self.cv:
            if phase:
                self.state.update(phase=phase, done=done, total=total)
            if self.state["status"] == "pausing":
                self.state.update(status="paused")
            self.cv.wait_for(lambda: self.state["status"] != "paused")
            if self.state["status"] == "cancelling":
                raise Cancelled

    def run(self, work):
        _current.job = self
        try:
            self.update()
            result = work()
            final = dict(status="finished", result=result)
        except Cancelled:
            final = dict(status="cancelled", phase="Cancelled. Completed batches are safe.")
        except Exception as exc:
            final = dict(status="failed", phase=str(exc)[:500] or type(exc).__name__)
        finally:
            del _current.job
        with self.cv:
            self.state.update(final)
