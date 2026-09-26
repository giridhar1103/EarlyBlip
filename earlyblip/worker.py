"""Background loops. Each is restartable at any point; schedules are wall-clock intervals."""
import signal
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone

from .status import beat

STOP = threading.Event()


def _log(*parts):
    print(datetime.now(timezone.utc).strftime('%H:%M:%S'), *parts, flush=True)


def _signals():
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())


class Every:
    """Run a job at most once per interval; a failure is logged and retried next interval."""
    def __init__(self, seconds, job, name, initial_delay=0):
        self.seconds, self.job, self.name = seconds, job, name
        self.next = time.monotonic() + initial_delay

    def tick(self):
        if time.monotonic() < self.next or STOP.is_set():
            return
        self.next = time.monotonic() + self.seconds
        try:
            self.job()
        except Exception as exc:
            _log(f'{self.name} failed: {type(exc).__name__}: {str(exc)[:300]}')
            traceback.print_exc(limit=3)


def _run(worker, jobs, idle):
    _signals()
    while not STOP.is_set():
        for job in jobs:
            job.tick()
        beat(worker, next_jobs={j.name: round(max(0, j.next - time.monotonic())) for j in jobs})
        STOP.wait(idle)
    beat(worker, stopped=True)


def counter_loop():
    """Processing identity: recount recent days and refresh trends hourly; rebuild the vocabulary weekly."""
    from . import terms, trends

    def hourly():
        terms.refresh_recent(3)
        _log('trends refreshed', trends.refresh())

    def weekly():
        terms.build_vocabulary(log=_log)
        today = datetime.now(timezone.utc).date()
        terms.count_range(today - timedelta(days=183), today, log=lambda *a: None)

    _run('counter', [Every(3600, hourly, 'terms', 60), Every(7 * 86400, weekly, 'vocabulary', 6 * 3600)], 30)


def operator_loop():
    """Model identity: classify new movers, keep co-mentions and notes current."""
    from . import canon, techbrief

    def classify():
        _log('canon', canon.run(log=_log))
        canon.compute_pairs(log=_log)

    def notes():
        _log('notes', techbrief.refresh(log=_log))

    _run('operator', [Every(6 * 3600, classify, 'classify', 600), Every(6 * 3600, notes, 'notes', 3 * 3600)], 20)
