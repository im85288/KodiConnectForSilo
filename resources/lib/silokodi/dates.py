# -*- coding: utf-8 -*-
"""Days and times as the pages write them, in local time: one set for the
Sports page, the match centre, iPlayer's rows, the Cameras page and the Home
page, which each had their own.

A moment is epoch seconds, or a datetime.date (iPlayer's release days). Days
are compared as dates: a difference of the year's day numbers made 1 January
364 days after 31 December. A day's number is written as a number: strftime's
%-d, which iPlayer's rows had, raises ValueError on Windows. A time of day is
Kodi's (kodi.clock: 21:05 or 9:05 PM, as its Regional settings have it).
"""
import datetime

from . import kodi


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
