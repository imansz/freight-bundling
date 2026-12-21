"""EU driver-hours rules (Regulation (EC) No 561/2006), simplified.

The rules that matter most for planning a single multi-stop trip:

* after 4.5 h of driving, a break of at least 45 min;
* at most 9 h of driving per day, then a daily rest of at least 11 h.

Simplifications, all on the conservative or neutral side for trips of a few
days: no 10 h extension days, no reduced 9 h rests, no split breaks
(15 + 30 min), no weekly limits (56 h / 90 h per fortnight), and loading
time counts as work, not as a break. Waiting at a stop for its time window
counts as a break (45 min or more) or a daily rest (11 h or more); in
practice that needs the wait to be known in advance, which it is for a
planned pickup slot.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class DriverRules:
    max_continuous_driving: float = 4.5
    break_hours: float = 0.75
    max_daily_driving: float = 9.0
    daily_rest_hours: float = 11.0
    enabled: bool = True


@dataclass
class DriverClock:
    """Tracks one driver's time through a route and inserts breaks and rests."""

    t: float
    rules: DriverRules = DriverRules()
    since_break: float = 0.0
    today: float = 0.0
    breaks: int = 0
    rests: int = 0
    log: list | None = field(default=None, repr=False)  # (kind, start, end) if a list

    def _event(self, kind: str, start: float, end: float) -> None:
        if self.log is not None and end > start:
            self.log.append((kind, start, end))

    def drive(self, hours: float) -> None:
        r = self.rules
        if not r.enabled:
            self._event("drive", self.t, self.t + hours)
            self.t += hours
            return
        left = hours
        while left > 1e-9:
            if self.today >= r.max_daily_driving - 1e-9:
                self._event("rest", self.t, self.t + r.daily_rest_hours)
                self.t += r.daily_rest_hours
                self.today = self.since_break = 0.0
                self.rests += 1
            elif self.since_break >= r.max_continuous_driving - 1e-9:
                self._event("break", self.t, self.t + r.break_hours)
                self.t += r.break_hours
                self.since_break = 0.0
                self.breaks += 1
            chunk = min(left, r.max_continuous_driving - self.since_break,
                        r.max_daily_driving - self.today)
            self._event("drive", self.t, self.t + chunk)
            self.t += chunk
            self.since_break += chunk
            self.today += chunk
            left -= chunk

    def work(self, hours: float) -> None:
        """Loading or unloading: time passes, but it is not a break."""
        self._event("load", self.t, self.t + hours)
        self.t += hours

    def wait_until(self, t: float) -> None:
        gap = t - self.t
        if gap <= 0:
            return
        if self.rules.enabled:
            if gap >= self.rules.daily_rest_hours:
                self.today = self.since_break = 0.0
            elif gap >= self.rules.break_hours:
                self.since_break = 0.0
        self._event("wait", self.t, t)
        self.t = t
