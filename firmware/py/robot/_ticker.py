"""One shared 20 ms machine.Timer driving every running player."""
from machine import Timer

TICK_MS = 20


class Ticker:
    def __init__(self):
        self.jobs = []
        self.timer = None

    def add(self, job):
        if job not in self.jobs:
            self.jobs.append(job)
        if self.timer is None:
            self.timer = Timer(0)
            self.timer.init(period=TICK_MS, mode=Timer.PERIODIC, callback=self._fire)

    def remove(self, job):
        if job in self.jobs:
            self.jobs.remove(job)
        if not self.jobs and self.timer is not None:
            self.timer.deinit()
            self.timer = None

    def _fire(self, _timer):
        for job in list(self.jobs):
            job.tick()


ticker = Ticker()
