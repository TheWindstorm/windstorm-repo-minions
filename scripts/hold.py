"""Windstorm hold files, form 1: the writer's half. Standard library only; copied byte for byte. See HOLD-FILE.md."""
import json, os, re, sys, time

FORM = 1
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
SCOPES = ("session", "machine", "other")


def folder():
    return os.path.join(os.environ.get("WINDSTORM_HOME") or os.path.join(os.path.expanduser("~"), ".windstorm"), "holds")


def _utc(t=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def _is_utc(t):
    try:
        return bool(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", t)) and bool(time.strptime(t, "%Y-%m-%dT%H:%M:%SZ"))
    except (TypeError, ValueError):
        return False


def _path(skill, ident):
    for x in (skill, ident):
        if not NAME.fullmatch(x):
            raise ValueError("a skill or an id is small letters, digits and dashes, 64 at most: %r" % (x,))
    return os.path.join(folder(), "%s.%s.json" % (skill, ident))


def _ident(ident, session):
    return "%s-%s" % (ident, re.sub(r"[^a-z0-9]", "", session.lower())[:8])


def _write(path, obj):
    if sys.platform == "win32":                         # mode 0o700 there writes an access list for the owner alone
        os.makedirs(os.path.dirname(path), exist_ok=True)
    else:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="ascii", newline="\n") as f:
            f.write(json.dumps(obj, ensure_ascii=True) + "\n")
        for n in range(5):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:                      # Windows: a reader has the file open for a moment
                if n == 4:
                    raise
                time.sleep(0.2)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def hold(skill, version, ident, count, cause, step, every_s, scope, session=None, detail=(), tell_after_h=24, ends=None):
    """Say, or say again, that something waits. `since` is kept from the file that is there. A hold about one session
    has scope "session" and that session's id, and its file's id ends in the first eight signs of it. A hold on the whole machine has `ends`: a writer that cannot know
    the end gives the hour at which it will look again and decide anew."""
    if scope not in SCOPES or (scope == "session") != bool(session):
        raise ValueError("scope is session (with the session's id), machine or other")
    if scope == "machine" and not (_is_utc(ends) and ends > _utc()):
        raise ValueError("a hold on the whole machine says when it ends: a UTC time to come, like 2026-12-22T14:30:00Z")
    if scope != "machine" and ends is not None:
        raise ValueError("ends is for scope machine only")
    if ident == "ran":
        raise ValueError("the id ran is taken by ran()")
    if session:
        ident = _ident(ident, session)
    path, now = _path(skill, ident), _utc()
    since = now
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f).get("since")
        if isinstance(old, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", old) and old <= now:
            since = old
    except (OSError, ValueError, AttributeError):
        pass
    _write(path, {"form": FORM, "kind": "hold", "skill": skill, "version": version, "id": ident, "scope": scope,
                  "session": session, "since": since, "stamped": now, "every_s": int(every_s), "count": int(count), "cause": cause[:120], "step": step[:160],
                  "detail": [str(d)[:120] for d in list(detail)[:20]], "tell_after_h": int(tell_after_h), "ends": ends})


def end(skill, ident, session=None):
    """The hold is over: its file goes. Not there is fine."""
    if session:
        ident = _ident(ident, session)
    try:
        os.unlink(_path(skill, ident))
    except FileNotFoundError:
        pass


def ran(skill, version, every_s):
    """At the end of EVERY whole run, also with nothing waiting: this skill's program looked."""
    _write(_path(skill, "ran"), {"form": FORM, "kind": "ran", "skill": skill, "version": version, "id": "ran",
                                 "stamped": _utc(), "every_s": int(every_s)})
