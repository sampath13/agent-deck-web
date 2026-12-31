"""Process and timing helpers shared by every provider's ownership logic."""

from __future__ import annotations

import os
import time

import psutil

LIVE_MAX_AGE_S = 2 * 3600
WORKING_MAX_AGE_S = 60

_OWN_TTL_S = 1.0
_own_cache: tuple[float, frozenset[int]] = (0.0, frozenset())
_own_cache_wall = 0.0  # wall-clock time the cache was built, to compare with process start times


def pid_alive(pid: int) -> bool:
    """True if the process exists and is not a zombie. Works on macOS, Linux and Windows."""
    try:
        return bool(psutil.Process(pid).status() != psutil.STATUS_ZOMBIE)
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        return True  # it exists but belongs to someone else: still a living holder


def is_own(pid: int) -> bool:
    """Is ``pid`` this process or one of its descendants (an SDK-spawned runtime)?

    A cache hit is trusted. A miss is settled exactly, without re-reading the process table every
    time: a process that already existed when the cache was built was either captured then or is
    not our descendant, so it is foreign. Only a process created AFTER the cache was built (a
    runtime spawned a moment ago) triggers a fresh look.
    """
    if pid in own_pids():
        return True
    try:
        created = psutil.Process(pid).create_time()
    except psutil.Error:
        return False  # gone, or unreadable: not ours
    if created < _own_cache_wall - 0.01:
        return False
    clear_own_pids_cache()
    return pid in own_pids()


def clear_own_pids_cache() -> None:
    global _own_cache, _own_cache_wall
    _own_cache, _own_cache_wall = (0.0, frozenset()), 0.0


def own_pids() -> frozenset[int]:
    """This process and every descendant (the SDK-spawned runtimes).

    Cached for a second: listing 2000 sessions would otherwise walk the process table 2000 times.
    """
    global _own_cache, _own_cache_wall
    now = time.monotonic()
    if now - _own_cache[0] < _OWN_TTL_S and _own_cache[1]:
        return _own_cache[1]
    me = psutil.Process(os.getpid())
    pids = frozenset({me.pid, *(c.pid for c in me.children(recursive=True))})
    _own_cache, _own_cache_wall = (now, pids), time.time()
    return pids


def _age(seconds: float) -> str:
    if seconds < 60:
        return "under a minute"
    if seconds < 3600:
        return f"{round(seconds / 60)} min"
    if seconds < 48 * 3600:
        return f"{round(seconds / 3600)} h"
    return f"{round(seconds / 86400)} d"


def describe_holder(pid: int) -> str:
    """Where a holding process lives, e.g. ``terminal ttys005 · pid 17539 · running 2 d``.

    Shown when a session is read-only, so the person can find the terminal and exit it.
    """
    try:
        proc = psutil.Process(pid)
        tty = proc.terminal()
        running = _age(time.time() - proc.create_time())
    except psutil.Error:
        return f"pid {pid}"
    where = f"terminal {tty.removeprefix('/dev/')}" if tty else "a background process"
    return f"{where} · pid {pid} · running {running}"
