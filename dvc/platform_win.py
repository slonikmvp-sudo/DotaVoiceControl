"""Only documented user-mode Windows APIs. No handles for game memory access."""

import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import sys

IS_WIN = sys.platform == "win32"
TOGGLE, PANIC = 0x4411, 0x4412
if IS_WIN:
    user = C.WinDLL("user32", use_last_error=True)
    kernel = C.WinDLL("kernel32", use_last_error=True)

    def api(lib, name, ret, *args):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = ret, list(args)
        return fn

    get_window = api(user, "GetForegroundWindow", W.HWND)
    get_pid = api(user, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
    open_process = api(kernel, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
    query_name = api(
        kernel, "QueryFullProcessImageNameW", W.BOOL, W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)
    )
    close_handle = api(kernel, "CloseHandle", W.BOOL, W.HANDLE)
    register = api(user, "RegisterHotKey", W.BOOL, W.HWND, C.c_int, W.UINT, W.UINT)
    unregister = api(user, "UnregisterHotKey", W.BOOL, W.HWND, C.c_int)
    key_state = api(user, "GetAsyncKeyState", C.c_short, C.c_int)
    map_key = api(user, "MapVirtualKeyW", W.UINT, W.UINT, W.UINT)
    send_input = api(user, "SendInput", W.UINT, W.UINT, C.c_void_p, C.c_int)


def dota_active():
    if not IS_WIN:
        return False
    hwnd = get_window()
    pid = W.DWORD()
    if not hwnd or not get_pid(hwnd, C.byref(pid)):
        return False
    handle = open_process(0x1000, False, pid.value)
    if not handle:
        return False
    try:
        name, size = C.create_unicode_buffer(32768), W.DWORD(32768)
        return bool(
            query_name(handle, 0, name, C.byref(size))
            and Path(name.value).name.casefold() == "dota2.exe"
            and hwnd == get_window()
        )
    finally:
        close_handle(handle)


class Keyboard(C.Structure):
    _fields_ = [
        ("vk", W.WORD),
        ("scan", W.WORD),
        ("flags", W.DWORD),
        ("time", W.DWORD),
        ("extra", C.c_size_t),
    ]


class Payload(C.Union):
    _fields_ = [("keyboard", Keyboard), ("storage", C.c_byte * (32 if C.sizeof(C.c_void_p) == 8 else 24))]


class Input(C.Structure):
    _fields_ = [("type", W.DWORD), ("data", Payload)]


SPECIAL = dict(
    SPACE=32,
    TAB=9,
    ENTER=13,
    ESC=27,
    BACKSPACE=8,
    INSERT=45,
    DELETE=46,
    HOME=36,
    END=35,
    PAGEUP=33,
    PAGEDOWN=34,
    LEFT=37,
    UP=38,
    RIGHT=39,
    DOWN=40,
)
SPECIAL.update(dict(zip(";=,-./`[\\]'", [186, 187, 188, 189, 190, 191, 192, 219, 220, 221, 222])))


def vk(key):
    if key in SPECIAL:
        return SPECIAL[key]
    if key.startswith("F") and key[1:].isdigit():
        return 111 + int(key[1:])
    if key.startswith("NUM"):
        return 96 + int(key[3:])
    return ord(key)


def press(key):
    if not IS_WIN or not dota_active():
        raise OSError("Окно Dota 2 не активно")
    virtual = vk(key)
    if any(key_state(k) & 0x8000 for k in (16, 17, 18, 91, 92, virtual)):
        raise OSError("Клавиша или модификатор уже удерживается")
    scan = map_key(virtual, 4)
    if not scan:
        raise OSError("Нет скан-кода клавиши")
    flags = 8 | (1 if scan >> 8 in (0xE0, 0xE1) else 0)
    events = (Input * 2)()
    for i, event in enumerate(events):
        event.type = 1
        event.data.keyboard = Keyboard(0, scan & 255, flags | (2 if i else 0), 0, 0)
    if not dota_active():
        raise OSError("Окно Dota 2 не активно")
    sent = send_input(2, events, C.sizeof(Input))
    if sent != 2:
        if sent == 1:
            send_input(1, C.byref(events[1]), C.sizeof(Input))
        raise OSError("Windows отклонила ввод")


def set_autostart(on):
    if not IS_WIN:
        if on:
            raise OSError("Автозапуск доступен в Windows")
        return
    import winreg

    launcher = Path(__file__).resolve().parents[1] / "DotaVoiceControl.exe"
    cmd = (
        f'"{launcher}" /tray'
        if launcher.is_file()
        else f'"{sys.executable}" "{Path(__file__).resolve().parents[1] / "main.py"}" --tray'
    )
    with winreg.CreateKey(
        winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"
    ) as reg:
        if on:
            winreg.SetValueEx(reg, "DotaVoiceControl", 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(reg, "DotaVoiceControl")
            except FileNotFoundError:
                pass


def memory_mb():
    if not IS_WIN:
        try:
            return (
                int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576
            )
        except OSError:
            return 0

    class Counters(C.Structure):
        _fields_ = [("cb", W.DWORD), ("faults", W.DWORD)] + [(f"v{i}", C.c_size_t) for i in range(8)]

    data = Counters()
    data.cb = C.sizeof(data)
    if C.windll.psapi.GetProcessMemoryInfo(W.HANDLE(-1), C.byref(data), data.cb):
        return data.v1 / 1048576
    return 0
