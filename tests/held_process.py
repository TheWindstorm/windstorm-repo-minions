"""Row R405: a process a test did not start itself, whose number it read from a file, a record or a list.

A number is given again to another program once its own has ended, so a signal sent later by that number can end anything
of the account the tests run under. The process is therefore taken once, when its number is read: its command line has to
hold words the test knows, and from then on it is the process itself that is held (Linux: a pidfd; Windows: a handle; on
macOS, which has neither, its start time). A number that names no such process holds nothing, and ending it does nothing."""
import os
import subprocess


class Held:
    def __init__(self, pid, *words):
        self.pid, self._words, self._kept = int(pid), [str(w) for w in words], None
        if not self._words or self.pid <= 1 or self.pid == os.getpid():
            return
        try:
            kept = self._take()
        except OSError:  # it has ended
            return
        if kept is not None and any(w in self._line() for w in self._words):
            self._kept = kept
        elif isinstance(kept, int):
            self._let_go(kept)

    def __bool__(self):
        return self._kept is not None

    if os.name == "nt":
        @staticmethod
        def _api():
            import ctypes
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.OpenProcess.restype = wintypes.HANDLE
            k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, wintypes.LPDWORD]
            k.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            return k

        def _take(self):  # SYNCHRONIZE, PROCESS_QUERY_LIMITED_INFORMATION and PROCESS_TERMINATE
            return self._api().OpenProcess(0x00100000 | 0x1000 | 0x0001, False, self.pid) or None

        def _line(self):  # the program's whole path; its command line is not read here
            import ctypes
            from ctypes import wintypes
            k, room, size = self._api(), ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
            h = k.OpenProcess(0x1000, False, self.pid)
            try:
                return room.value if h and k.QueryFullProcessImageNameW(h, 0, room, ctypes.byref(size)) else ""
            finally:
                if h:
                    k.CloseHandle(h)

        def _let_go(self, kept):
            self._api().CloseHandle(kept)

        def _end(self, num, group):
            self._api().TerminateProcess(self._kept, 1)
    elif os.path.isdir("/proc/self/fd"):
        @staticmethod
        def _call(number, *args):  # 434 pidfd_open, 424 pidfd_send_signal: a Python built for an older system has neither name
            import ctypes
            r = ctypes.CDLL(None, use_errno=True).syscall(ctypes.c_long(number), *map(ctypes.c_int, args[:2]), None, ctypes.c_uint(0)) \
                if number == 424 else ctypes.CDLL(None, use_errno=True).syscall(ctypes.c_long(number), *map(ctypes.c_int, args))
            if r < 0:
                raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
            return r

        def _take(self):
            return self._call(434, self.pid, 0)

        def _line(self):
            try:
                with open(f"/proc/{self.pid}/cmdline", "rb") as f:
                    return f.read().decode("utf-8", "replace")
            except OSError:
                return ""

        def _let_go(self, kept):
            os.close(kept)

        def _end(self, num, group):
            self._call(424, self._kept, 0)  # it still runs (or waits for its parent), so its number is its own
            if group and os.getpgid(self.pid) == self.pid != os.getpgrp():
                os.killpg(self.pid, num)
            else:
                self._call(424, self._kept, num)
    else:
        def _ps(self, what):
            return subprocess.run(["ps", "-ww", "-o", what, "-p", str(self.pid)], capture_output=True, text=True,
                                  encoding="utf-8", timeout=30).stdout.strip()

        def _take(self):
            return self._ps("lstart=") or None

        def _line(self):
            return self._ps("command=")

        def _let_go(self, kept):
            pass

        def _end(self, num, group):
            if self._ps("lstart=") != self._kept or not any(w in self._line() for w in self._words):
                return
            if group and os.getpgid(self.pid) == self.pid != os.getpgrp():
                os.killpg(self.pid, num)
            else:
                os.kill(self.pid, num)

    def end(self, num=9, group=False):
        """End it, and with `group` the group it leads; nothing where nothing is held or it has ended. Once only."""
        if self._kept is None:
            return
        try:
            self._end(num, group)
        except (ProcessLookupError, PermissionError):
            pass
        finally:
            kept, self._kept = self._kept, None
            self._let_go(kept)
