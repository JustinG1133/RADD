"""Time slots: which GEE images each stored value uses.

Times are whole minutes since 1970-01-01 UTC. A dataset's images sit on a
regular grid of nominal stamps (phase + k * step). Each band maps a stamp to
the value's center with its `time_stamp`; a slot falls in the UTC day that
holds its center (spec: Band Tables).
"""

from __future__ import annotations

import datetime as dt

MIN_PER_DAY = 1440
EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


def day_start(d: dt.date) -> int:
    return (d - dt.date(1970, 1, 1)).days * MIN_PER_DAY


def minute_to_datetime(m: int) -> dt.datetime:
    return EPOCH + dt.timedelta(minutes=int(m))


def minute_to_date(m: int) -> dt.date:
    return minute_to_datetime(m).date()


def fmt(m: int) -> str:
    return minute_to_datetime(m).strftime("%Y-%m-%d %H:%M UTC")


def center_offset(time_stamp: str, step_min: int) -> int:
    return {"instant": 0, "start": step_min // 2, "end": -(step_min // 2)}[time_stamp]


class SlotPlan:
    """Slot arithmetic for one time-series dataset."""

    def __init__(self, step_min: int, phase_min: int):
        if MIN_PER_DAY % step_min:
            raise ValueError("step must divide a day")
        self.step = step_min
        self.phase = phase_min % step_min

    def _cphase(self, time_stamp: str) -> int:
        return (self.phase + center_offset(time_stamp, self.step)) % self.step

    def stamp_of(self, time_stamp: str, center: int) -> int:
        return center - center_offset(time_stamp, self.step)

    def day_centers(self, time_stamp: str, d: dt.date) -> list[int]:
        base = day_start(d) + self._cphase(time_stamp)
        return [base + k * self.step for k in range(MIN_PER_DAY // self.step)]

    def day_stamps(self, time_stamp: str, d: dt.date) -> list[int]:
        return [self.stamp_of(time_stamp, c) for c in self.day_centers(time_stamp, d)]

    def overpass_stamps(self, time_stamp: str, d: dt.date, hour: int) -> list[int]:
        """Stamp(s) of the slot whose center is nearest the overpass hour;
        two stamps when two slots are equally close."""
        t = day_start(d) + hour * 60
        cp = self._cphase(time_stamp)
        lo = t - ((t - cp) % self.step)
        if lo == t:
            centers = [t]
        else:
            hi = lo + self.step
            dlo, dhi = t - lo, hi - t
            centers = [lo] if dlo < dhi else [hi] if dhi < dlo else [lo, hi]
        return [self.stamp_of(time_stamp, c) for c in centers]

    def window_ms(self, stamp: int) -> tuple[int, int]:
        """filterDate range (ms) holding the images of one nominal stamp."""
        half = self.step // 2
        return (stamp - half) * 60000, (stamp + self.step - half) * 60000

    def nominal(self, image_minute: int) -> int:
        """Nominal stamp an image belongs to."""
        half = self.step // 2
        k = (image_minute - self.phase + half) // self.step
        return self.phase + k * self.step


def daterange(start: dt.date, end: dt.date) -> list[dt.date]:
    return [start + dt.timedelta(days=i) for i in range((end - start).days + 1)]
