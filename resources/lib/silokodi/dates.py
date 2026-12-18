# -*- coding: utf-8 -*-
"""Days and times as the pages write them, in local time: one set for the
Sports page, the match centre, iPlayer's rows, the Cameras page and the Home
page, which each had their own.

A moment is epoch seconds, or a datetime.date (iPlayer's release days). Days
are compared as dates: a difference of the year's day numbers made 1 January
364 days after 31 December. A day's number is written as a number: strftime's
%-d, which iPlayer's rows had, raises ValueError on Windows. A time of day is
Kodi's (kodi.clock: 21:05 or 9:05 PM, as its Regional settings have it).

Dates in text are read by hand, not with strptime: Kodi's embedded Python can
lose _strptime after its first use ("'NoneType' object is not callable",
channels.utc_seconds), and %b and %p read Kodi's language, not the English
the BBC and Kodi's guide labels write.
"""
import datetime
import re
import time

from . import kodi

MONTHS = ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec')
DAY_MONTH_YEAR = re.compile(r'(\d{1,2})\s+([a-z]{3})[a-z]*\.?\s+(\d{4})$', re.I)
DAY_FIRST_TIME = re.compile(r'(\d{1,2})([/-])(\d{1,2})\2(\d{4})\s+(\d{1,2}):(\d{2})(?:\s*([ap])\.?m\.?)?$', re.I)


def read_day(text):
    """'21 Nov 2026' (or '21 November 2026') as a date, or None."""
    found = DAY_MONTH_YEAR.match((text or '').strip())
    month = found and found.group(2).lower()
    if month not in MONTHS:
        return None
    try:
        return datetime.date(int(found.group(3)), MONTHS.index(month) + 1, int(found.group(1)))
    except ValueError:
        return None


def read_day_first(label):
    """A day-first date and time ('27/11/2026 22:40', '27/11/2026 10:40 PM',
    '27-11-2026 22:40') as epoch seconds, in local time, or None."""
    found = DAY_FIRST_TIME.match((label or '').strip())
    if not found:
        return None
    day, _, month, year, hour, minute, half = found.groups()
    hour = int(hour)
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half.lower() == 'p' else 0)
    try:
        datetime.datetime(int(year), int(month), int(day), hour, int(minute))  # a real day and time
    except ValueError:
        return None
    return int(time.mktime((int(year), int(month), int(day), hour, int(minute), 0, 0, 0, -1)))


def day_of(moment):
    """The local date of a moment (a date is its own)."""
    if isinstance(moment, datetime.datetime):
        return moment.date()
    if isinstance(moment, datetime.date):
        return moment
    return datetime.date.fromtimestamp(moment)


def days_between(moment, now):
    """Whole days from moment's date to now's: 0 the same day, 1 the day before."""
    return (day_of(now) - day_of(moment)).days


def clock(moment):
    """'21:05' or '9:05 PM' (epoch seconds)."""
    return kodi.clock(moment)


def short_day(moment):
    """'Sat 12 Dec'."""
    day = day_of(moment)
    return '%s %d %s' % (day.strftime('%a'), day.day, day.strftime('%b'))


def long_day(moment):
    """'Saturday 12 December'."""
    day = day_of(moment)
    return '%s %d %s' % (day.strftime('%A'), day.day, day.strftime('%B'))


def day_month(moment, year_unless=None):
    """'12 Dec'; '12 Dec 2025' when it's in another year than year_unless (a moment), if given."""
    day = day_of(moment)
    text = '%d %s' % (day.day, day.strftime('%b'))
    if year_unless is not None and day.year != day_of(year_unless).year:
        text += ' %d' % day.year
    return text


def weekday_time(moment):
    """'Fri 23:30' (epoch seconds)."""
    return '%s %s' % (day_of(moment).strftime('%a'), clock(moment))


def kick_off(moment):
    """'Sat 12 Dec  ·  15:00' (epoch seconds)."""
    return '%s  ·  %s' % (short_day(moment), clock(moment))


def recent_day(moment, now, other=day_month):
    """'Today', 'Yesterday', else other(moment): '12 Dec'."""
    days = days_between(moment, now)
    if days == 0:
        return 'Today'
    if days == 1:
        return 'Yesterday'
    return other(moment)


def time_ago(moment, now):
    """'14:32' today, 'yesterday 17:50', 'Wed 17:50' before that (epoch seconds)."""
    days = days_between(moment, now)
    if days == 0:
        return clock(moment)
    if days == 1:
        return 'yesterday %s' % clock(moment)
    return weekday_time(moment)


def day_and_time(moment, now):
    """'15:49' today, 'yesterday 15:49', 'Sat 13:00' in the six days to come, else '14 Dec' (epoch seconds)."""
    days = days_between(moment, now)
    if days == 0:
        return clock(moment)
    if days == 1:
        return 'yesterday %s' % clock(moment)
    if 0 < moment - now < 6 * 86400:
        return weekday_time(moment)
    return day_month(moment)


def time_or_day(moment, now):
    """'23:30' today, else 'Fri 23:30' (epoch seconds)."""
    return clock(moment) if days_between(moment, now) == 0 else weekday_time(moment)
