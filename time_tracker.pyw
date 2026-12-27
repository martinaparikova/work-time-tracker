"""Sledování pracovní doby z ikony v systémové liště Windows.

Spuštění:  pythonw time_tracker.pyw
Závislosti: pip install pystray Pillow

Na liště jsou dvě ikony. Kulatá je Start, za běhu Pauza a po pauze Pokračovat.
Čtvercová je Stop. Pauza se do odpracované doby nepočítá. Stop směnu uloží.
"""

from __future__ import annotations

import csv
import ctypes
import os
import sys
import threading
import time
import traceback
import winreg
from ctypes import wintypes
from datetime import datetime

import pystray
from PIL import Image, ImageDraw, ImageTk
import tkinter as tk


def application_dir() -> str:
    """Vedle skriptu, nebo vedle exe, když je program zabalený."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = application_dir()
CSV_PATH = os.path.join(APP_DIR, "working_hours.csv")
LOG_PATH = os.path.join(APP_DIR, "time_tracker_error.log")
HEADERS = ["Date", "Start_Time", "End_Time", "Duration_Hours", "Note"]

# Klidné barvy: šedá a červená = stojím, zelená = měřím.
INK = "#1B1F24"
MUTED = "#5C656E"
PAPER = "#F3F5F7"
LINE = "#D0D5DB"
GREEN = "#0F6E48"
GREEN_HOVER = "#0C5C3C"
TRAY_GREEN = (31, 157, 90, 255)
TRAY_GREEN_RING = (12, 92, 58, 255)
TRAY_GRAY = (110, 116, 124, 255)
TRAY_GRAY_RING = (62, 67, 74, 255)
TRAY_RED = (214, 69, 69, 255)
TRAY_AMBER = (196, 132, 42, 255)
TRAY_AMBER_RING = (122, 78, 20, 255)
TRAY_WHITE = (255, 255, 255, 235)

HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SPI_GETWORKAREA = 0x0030
SM_CXSCREEN = 0
SM_CYSCREEN = 1
DOUBLE_CLICK_GUARD_SECONDS = 0.5
HOTKEY_ID = 1
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
VK_T = 0x54
# První volná zkratka vyhraje. Druhá je záloha, kdyby Ctrl+Alt+T už něco drželo.
HOTKEY_CANDIDATES = (
    (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_T, "Ctrl+Alt+T"),
    (MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_T, "Ctrl+Alt+Shift+T"),
)
HOTKEY_DEBOUNCE_SECONDS = 0.4
NIF_GUID = 0x00000020
# Bez vlastního GUID Windows 11 obě ikony téhož pythonw.exe slepí do jedné
# a ta druhá není ani na liště, ani pod šipkou.
GUID_START = (0x6F0E2A14, 0x9C3B, 0x4D55, (0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x01))
GUID_STOP = (0x6F0E2A14, 0x9C3B, 0x4D55, (0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x02))


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)

_user32.GetParent.argtypes = [wintypes.HWND]
_user32.GetParent.restype = wintypes.HWND
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
_user32.GetWindowRect.restype = wintypes.BOOL
_user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
_user32.SetWindowPos.restype = wintypes.BOOL
_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.SetForegroundWindow.restype = wintypes.BOOL
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
_user32.AttachThreadInput.restype = wintypes.BOOL
_user32.SystemParametersInfoW.argtypes = [
    wintypes.UINT,
    wintypes.UINT,
    ctypes.c_void_p,
    wintypes.UINT,
]
_user32.SystemParametersInfoW.restype = wintypes.BOOL
_user32.GetSystemMetrics.argtypes = [ctypes.c_int]
_user32.GetSystemMetrics.restype = ctypes.c_int
_user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
_user32.MessageBoxW.restype = ctypes.c_int
_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.RegisterHotKey.restype = wintypes.BOOL
_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.UnregisterHotKey.restype = wintypes.BOOL
_user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_user32.GetMessageW.restype = ctypes.c_int
_user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.TranslateMessage.restype = wintypes.BOOL
_user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.DispatchMessageW.restype = ctypes.c_ssize_t
_user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.PostThreadMessageW.restype = wintypes.BOOL
_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.PostMessageW.restype = wintypes.BOOL
_kernel32.GetCurrentThreadId.argtypes = []
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD
_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
_shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.HRESULT

_mutex_handle = None


def log_exception(exc_type, exc, tb) -> None:
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S} ---\n")
            traceback.print_exception(exc_type, exc, tb, file=handle)
    except OSError:
        pass


def show_error(text: str) -> None:
    # Samostatné systémové okno, aby skrytý kořen Tk nebliknul na ploše.
    _user32.MessageBoxW(None, text, "Pracovní doba", 0x10 | 0x00010000 | 0x00040000)


def enable_dpi() -> None:
    """Ostré písmo. Musí se zavolat dřív, než vznikne první okno Tk."""
    try:
        shcore = ctypes.WinDLL("shcore", use_last_error=True)
        shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        shcore.SetProcessDpiAwareness.restype = ctypes.HRESULT
        shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            _user32.SetProcessDPIAware()
        except Exception:
            pass


def _is_our_tray_entry(path: str, tooltip: str) -> bool:
    normalized = os.path.normcase(path)
    executable = os.path.normcase(os.path.abspath(sys.executable))
    if normalized == executable:
        return True
    name = os.path.basename(normalized)
    ours = tooltip.startswith(("Nepracuji", "Měřím", "Pauza", "Pokračovat", "Stop", "Start"))
    return ours and name in {"python.exe", "pythonw.exe", "py.exe", "pyw.exe"}


def promote_tray_icon() -> bool:
    """Přesuň ikonu z nabídky pod šipkou přímo na lištu.

    Windows si volbu pamatuje v IsPromoted. Ikona se nesmí z lišty mazat a znovu
    přidávat, protože tím Windows hodnotu zase smaže a ikona spadne zpátky do šipky.
    """
    changed = False
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\NotifyIconSettings")
    except OSError:
        return False
    with root:
        index = 0
        while True:
            try:
                name = winreg.EnumKey(root, index)
            except OSError:
                break
            index += 1
            try:
                sub = winreg.OpenKey(root, name, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE)
            except OSError:
                continue
            with sub:
                try:
                    path, _ = winreg.QueryValueEx(sub, "ExecutablePath")
                except OSError:
                    continue
                try:
                    tooltip, _ = winreg.QueryValueEx(sub, "InitialTooltip")
                except OSError:
                    tooltip = ""
                if not _is_our_tray_entry(str(path), str(tooltip)):
                    continue
                current = 0
                try:
                    current, _ = winreg.QueryValueEx(sub, "IsPromoted")
                except OSError:
                    current = 0
                if current != 1:
                    winreg.SetValueEx(sub, "IsPromoted", 0, winreg.REG_DWORD, 1)
                    changed = True
    return changed


def bind_tray_guid(icon: pystray.Icon, guid: tuple) -> None:
    """Každá ikona má vlastní GUID, takže Windows je vede jako dvě aplikace."""
    from pystray._util import win32 as traywin32

    item = traywin32.NOTIFYICONDATAW.GUID(
        guid[0],
        guid[1],
        guid[2],
        (ctypes.c_ubyte * 8)(*guid[3]),
    )

    def _message(code: int, flags: int, **kwargs) -> None:
        if not getattr(icon, "_hwnd", None):
            return
        payload = traywin32.NOTIFYICONDATAW(
            cbSize=ctypes.sizeof(traywin32.NOTIFYICONDATAW),
            hWnd=icon._hwnd,
            hID=id(icon) & 0xFFFFFFFF,
            uFlags=int(flags) | NIF_GUID,
            guidItem=item,
            **kwargs,
        )
        # Kód 1 je úprava ikony, která ještě není na liště. Pystray to zkouší schválně
        # těsně před přidáním a neúspěch se má ignorovat.
        ok = traywin32.Shell_NotifyIcon(code, payload)
        if code != 1 and not ok:
            log_exception(OSError, OSError(f"Ikonu na lištu se nepodařilo zapsat ({code})."), None)

    icon._message = _message


def register_startup() -> None:
    """Zabalený program se po prvním spuštění zapíná s Windows."""
    if not getattr(sys, "frozen", False):
        return
    command = f'"{os.path.abspath(sys.executable)}"'
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.SetValueEx(key, "WorkTimeTracker", 0, winreg.REG_SZ, command)
    except OSError:
        log_exception(*sys.exc_info())


def acquire_single_instance() -> bool:
    """Druhé spuštění jen skončí. Jinak by na liště běžely dvě aplikace."""
    global _mutex_handle
    _mutex_handle = _kernel32.CreateMutexW(None, False, "Local\\WorkTimeTracker.SingleInstance")
    if not _mutex_handle:
        return True
    return ctypes.get_last_error() != 183


def render_icon(outer: tuple, inner: tuple, ring: tuple) -> Image.Image:
    size = 256
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((2, 2, size - 3, size - 3), fill=ring)
    draw.ellipse((16, 16, size - 17, size - 17), fill=outer)
    inset = 70
    draw.ellipse((inset, inset, size - inset - 1, size - inset - 1), fill=inner)
    return image.resize((64, 64), Image.Resampling.LANCZOS)


def render_bars(outer: tuple, ring: tuple) -> Image.Image:
    size = 256
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((2, 2, size - 3, size - 3), fill=ring)
    draw.ellipse((16, 16, size - 17, size - 17), fill=outer)
    draw.rounded_rectangle((86, 74, 114, 182), radius=10, fill=TRAY_WHITE)
    draw.rounded_rectangle((142, 74, 170, 182), radius=10, fill=TRAY_WHITE)
    return image.resize((64, 64), Image.Resampling.LANCZOS)


def render_play(outer: tuple, ring: tuple) -> Image.Image:
    size = 256
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((2, 2, size - 3, size - 3), fill=ring)
    draw.ellipse((16, 16, size - 17, size - 17), fill=outer)
    draw.polygon([(96, 68), (96, 188), (184, 128)], fill=TRAY_WHITE)
    return image.resize((64, 64), Image.Resampling.LANCZOS)


def render_stop_icon(fill: tuple) -> Image.Image:
    size = 256
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    # Světlý rámeček, ať šedý čtverec na tmavé liště nezmizí.
    draw.rounded_rectangle((12, 12, size - 13, size - 13), radius=44, fill=TRAY_WHITE)
    draw.rounded_rectangle((40, 40, size - 41, size - 41), radius=24, fill=fill)
    return image.resize((64, 64), Image.Resampling.LANCZOS)


ICON_IDLE = render_icon(TRAY_GRAY, TRAY_RED, TRAY_GRAY_RING)
ICON_RUN = render_icon(TRAY_GREEN, TRAY_WHITE, TRAY_GREEN_RING)
ICON_PAUSE = render_bars(TRAY_GREEN, TRAY_GREEN_RING)
ICON_RESUME = render_play(TRAY_AMBER, TRAY_AMBER_RING)
ICON_STOP = render_stop_icon(TRAY_RED)
ICON_STOP_IDLE = render_stop_icon(TRAY_GRAY)


def format_duration(seconds: float) -> str:
    hours = max(0.0, seconds) / 3600.0
    # Český Excel bere desetinnou čárku. Středník je oddělovač sloupců.
    return f"{hours:.2f}".replace(".", ",")


def format_hours(start: datetime, end: datetime) -> str:
    return format_duration((end - start).total_seconds())


def ensure_csv(path: str) -> None:
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle, delimiter=";").writerow(HEADERS)


def append_row(
    path: str,
    start: datetime,
    end: datetime,
    note: str,
    seconds: float | None = None,
) -> None:
    new_file = not os.path.exists(path) or os.path.getsize(path) == 0
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    # BOM se zapisuje jen při vzniku souboru. V režimu append by se vložil znovu.
    encoding = "utf-8-sig" if new_file else "utf-8"
    mode = "w" if new_file else "a"
    row = [
        start.strftime("%d.%m.%Y"),
        start.strftime("%H:%M:%S"),
        end.strftime("%H:%M:%S"),
        format_duration((end - start).total_seconds() if seconds is None else seconds),
        note.strip(),
    ]
    with open(path, mode, encoding=encoding, newline="") as handle:
        writer = csv.writer(handle, delimiter=";", quoting=csv.QUOTE_MINIMAL)
        if new_file:
            writer.writerow(HEADERS)
        writer.writerow(row)


def work_area(win: tk.Misc) -> tuple[int, int, int, int]:
    rect = RECT()
    ok = _user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
    screen_w = win.winfo_screenwidth()
    screen_h = win.winfo_screenheight()
    if not ok or rect.right <= rect.left or rect.bottom <= rect.top:
        return 0, 0, screen_w, screen_h
    metrics_w = _user32.GetSystemMetrics(SM_CXSCREEN) or screen_w
    metrics_h = _user32.GetSystemMetrics(SM_CYSCREEN) or screen_h
    if abs(metrics_w - screen_w) > 2 or abs(metrics_h - screen_h) > 2:
        scale_x = screen_w / metrics_w
        scale_y = screen_h / metrics_h
        return (
            round(rect.left * scale_x),
            round(rect.top * scale_y),
            round(rect.right * scale_x),
            round(rect.bottom * scale_y),
        )
    return rect.left, rect.top, rect.right, rect.bottom


def restore_foreground(previous: int) -> None:
    if not previous:
        return
    if _user32.GetForegroundWindow() == previous:
        return
    foreground_thread = _user32.GetWindowThreadProcessId(previous, None)
    this_thread = _kernel32.GetCurrentThreadId()
    if not foreground_thread or foreground_thread == this_thread:
        _user32.SetForegroundWindow(previous)
        return
    attached = _user32.AttachThreadInput(this_thread, foreground_thread, True)
    _user32.SetForegroundWindow(previous)
    if attached:
        _user32.AttachThreadInput(this_thread, foreground_thread, False)


def frame_hwnd(win: tk.Misc) -> int:
    """Okno včetně rámu. U bezrámové lišty je rodič skrytý kořen Tk, ten neposouvat."""
    child = int(win.winfo_id())
    parent = int(_user32.GetParent(child) or 0)
    owner = getattr(win, "master", None)
    owner_id = int(owner.winfo_id()) if owner is not None else 0
    if parent and parent != owner_id:
        return parent
    return child


def present_quietly(win: tk.Toplevel, width: int, height: int, lift_by: int = 0) -> None:
    """Ukaž okno nad ostatními, ale nech fokus v programu, ve kterém uživatel píše.

    Velikost nechává na Tk (šířka a výška v geometry jsou jen plocha uvnitř rámu).
    SetWindowPos by z té hodnoty udělal celý rám a obsah by ořízl.
    """
    previous = _user32.GetForegroundWindow()
    win.geometry(f"{int(width)}x{int(height)}")
    win.deiconify()
    win.lift()
    win.attributes("-topmost", True)
    win.update_idletasks()
    hwnd = frame_hwnd(win)
    rect = RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        restore_foreground(previous)
        return
    outer_w = max(1, rect.right - rect.left)
    outer_h = max(1, rect.bottom - rect.top)
    left, top, right, bottom = work_area(win)
    margin = 12
    x = max(left + margin, right - outer_w - margin)
    y = max(top + margin, bottom - outer_h - margin - int(lift_by))
    _user32.SetWindowPos(
        hwnd,
        HWND_TOPMOST,
        int(x),
        int(y),
        0,
        0,
        SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOSIZE,
    )
    restore_foreground(previous)


class Tracker:
    def __init__(self, root: tk.Tk, csv_path: str = CSV_PATH) -> None:
        self.root = root
        self.csv_path = csv_path
        self.running = False
        self.paused = False
        self.origin: datetime | None = None
        self.run_from: datetime | None = None
        self.banked = 0.0
        self.note = ""
        self.note_window: tk.Toplevel | None = None
        self.note_var: tk.StringVar | None = None
        self._button_label: tk.Label | None = None
        self._icon_photo: ImageTk.PhotoImage | None = None
        self.hotkey_label = ""
        self._hotkey_tid = 0
        self._last_hotkey = 0.0
        self._pending_image = ICON_IDLE
        self._pending_title = "Nepracuji"
        self._stop_image = ICON_STOP_IDLE
        self._stop_title = "Stop"
        tail = (
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Otevřít CSV", self._on_open_csv),
            pystray.MenuItem("Ukončit", self._on_quit),
        )
        self.icon = pystray.Icon(
            "work_time_tracker",
            ICON_IDLE,
            "Nepracuji",
            menu=pystray.Menu(
                pystray.MenuItem(
                    self._start_label,
                    self._on_toggle,
                    default=lambda _item: not self.in_session(),
                    visible=lambda _item: not self.in_session(),
                ),
                pystray.MenuItem(
                    self._pause_label,
                    self._on_pause,
                    default=lambda _item: self.in_session(),
                    visible=lambda _item: self.in_session(),
                ),
                *tail,
            ),
        )
        self.stop_icon = pystray.Icon(
            "work_time_stop",
            ICON_STOP_IDLE,
            "Stop",
            menu=pystray.Menu(
                pystray.MenuItem(self._stop_label, self._on_stop_click, default=True),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Otevřít CSV", self._on_open_csv),
                pystray.MenuItem("Ukončit", self._on_quit),
            ),
        )

    def in_session(self) -> bool:
        return self.running or self.paused

    def _start_label(self, _item: pystray.MenuItem) -> str:
        if self.hotkey_label:
            return f"Start    {self.hotkey_label}"
        return "Start"

    def _pause_label(self, _item: pystray.MenuItem) -> str:
        return "Pokračovat" if self.paused else "Pauza"

    def _stop_label(self, _item: pystray.MenuItem) -> str:
        if self.hotkey_label:
            return f"Stop    {self.hotkey_label}"
        return "Stop"

    def _on_toggle(self) -> None:
        self.root.after(0, self.toggle)

    def _on_pause(self) -> None:
        self.root.after(0, self.pause_or_resume)

    def _on_stop_click(self) -> None:
        self.root.after(0, self._stop_from_tray)

    def _stop_from_tray(self) -> None:
        if self.in_session():
            self.stop_session()

    def _on_hotkey(self) -> None:
        now = time.monotonic()
        # Jedno stisknutí občas pošle zprávu dvakrát. Druhá by měření hned zase zapnula.
        if now - self._last_hotkey < HOTKEY_DEBOUNCE_SECONDS:
            return
        self._last_hotkey = now
        self.toggle(from_hotkey=True)

    def _on_open_csv(self) -> None:
        self.root.after(0, self.open_csv)

    def _on_quit(self) -> None:
        self.root.after(0, self.quit)

    def _clock(self, end: datetime | None = None) -> str:
        elapsed = max(0, int(self.elapsed_seconds(end)))
        hours, remainder = divmod(elapsed, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours}:{minutes:02d}:{seconds:02d}"

    def elapsed_seconds(self, end: datetime | None = None) -> float:
        end = end or datetime.now()
        banked = self.banked
        if self.running and self.run_from is not None:
            banked += max(0.0, (end - self.run_from).total_seconds())
        return banked

    def action_tip(self) -> str:
        shortcut = f" · {self.hotkey_label}" if self.hotkey_label else ""
        if self.running:
            return f"Pauza · {self._clock()}{shortcut}"[:127]
        if self.paused:
            return f"Pokračovat · {self._clock()}{shortcut}"[:127]
        return f"Nepracuji{shortcut}"[:127]

    def set_tray(self) -> None:
        if self.running:
            self._pending_image = ICON_PAUSE
        elif self.paused:
            self._pending_image = ICON_RESUME
        else:
            self._pending_image = ICON_IDLE
        self._pending_title = self.action_tip()
        self._stop_image = ICON_STOP if self.in_session() else ICON_STOP_IDLE
        self._stop_title = "Stop"
        self._paint_icon(self.icon, self._pending_image, self._pending_title)
        self._paint_icon(self.stop_icon, self._stop_image, self._stop_title)

    def _paint_icon(self, icon: pystray.Icon, image: Image.Image, title: str) -> None:
        """Překreslí ikonu i nápis jedním zápisem, aby po Stop nezůstala zelená."""
        icon._icon = image
        icon._title = title
        icon._icon_valid = False
        try:
            if icon.visible and getattr(icon, "_hwnd", None):
                icon._release_icon()
                icon._assert_icon_handle()
                from pystray._util import win32 as traywin32

                icon._message(
                    traywin32.NIM_MODIFY,
                    traywin32.NIF_MESSAGE | traywin32.NIF_ICON | traywin32.NIF_TIP,
                    uCallbackMessage=traywin32.WM_NOTIFY,
                    hIcon=icon._icon_handle,
                    szTip=title,
                )
                icon._icon_valid = True
            icon.update_menu()
        except Exception:
            log_exception(*sys.exc_info())

    def _push_tip(self, icon: pystray.Icon, title: str) -> None:
        if not (icon.visible and getattr(icon, "_hwnd", None)):
            return
        try:
            from pystray._util import win32 as traywin32

            icon._message(traywin32.NIM_MODIFY, traywin32.NIF_TIP, szTip=title)
        except Exception:
            log_exception(*sys.exc_info())

    def tick(self) -> None:
        if self.running and self.run_from is not None:
            text = self.action_tip()
            if self._pending_title != text:
                self._pending_title = text
                self.icon._title = text
                self._push_tip(self.icon, text)
        self.root.after(1000, self.tick)

    def start_hotkey(self) -> None:
        threading.Thread(target=self._hotkey_loop, name="hotkey", daemon=True).start()

    def _hotkey_loop(self) -> None:
        self._hotkey_tid = _kernel32.GetCurrentThreadId()
        for modifiers, virtual_key, label in HOTKEY_CANDIDATES:
            if _user32.RegisterHotKey(None, HOTKEY_ID, modifiers, virtual_key):
                self.hotkey_label = label
                self.root.after(0, self.set_tray)
                break
        else:
            log_exception(OSError, OSError("Klávesovou zkratku se nepodařilo zaregistrovat."), None)
        message = wintypes.MSG()
        try:
            while True:
                result = _user32.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result <= 0:
                    break
                if message.message == WM_HOTKEY and int(message.wParam) == HOTKEY_ID:
                    self.root.after(0, self._on_hotkey)
                else:
                    _user32.TranslateMessage(ctypes.byref(message))
                    _user32.DispatchMessageW(ctypes.byref(message))
        finally:
            if self.hotkey_label:
                _user32.UnregisterHotKey(None, HOTKEY_ID)

    def pin_to_taskbar(self, tries: int = 0) -> None:
        if self.icon.visible or tries >= 8:
            try:
                promote_tray_icon()
            except OSError:
                log_exception(*sys.exc_info())
        if tries < 20:
            self.root.after(1000, lambda: self.pin_to_taskbar(tries + 1))

    def toggle(self, from_hotkey: bool = False) -> None:
        if self.in_session():
            if not from_hotkey and self.running and self.run_from is not None:
                age = (datetime.now() - self.run_from).total_seconds()
                if age < DOUBLE_CLICK_GUARD_SECONDS:
                    return
            self.stop_session()
        else:
            self.start_session()

    def start_session(self) -> None:
        if self.running:
            return
        resuming = self.paused
        now = datetime.now()
        self.running = True
        self.paused = False
        self.run_from = now
        if resuming:
            self.set_tray()
            return
        self.origin = now
        self.banked = 0.0
        self.note = ""
        self.set_tray()
        self.open_note_window()

    def pause_or_resume(self) -> None:
        if self.running:
            self.pause_session()
        elif self.paused:
            self.start_session()

    def pause_session(self) -> None:
        if not self.running or self.run_from is None:
            return
        now = datetime.now()
        if (now - self.run_from).total_seconds() < DOUBLE_CLICK_GUARD_SECONDS:
            return
        self.banked += max(0.0, (now - self.run_from).total_seconds())
        self.note = self.current_note()
        self.running = False
        self.paused = True
        self.run_from = None
        self.set_tray()

    def stop_session(self) -> bool:
        if not self.in_session() or self.origin is None:
            self._clear_session()
            return True
        note = self.current_note()
        end = datetime.now()
        try:
            append_row(self.csv_path, self.origin, end, note, self.elapsed_seconds(end))
        except PermissionError:
            show_error(
                "Soubor working_hours.csv je otevřený v jiném programu, nejspíš v Excelu.\n\n"
                "Zavři ho a klikni na Stop znovu. Měření času běží dál."
            )
            return False
        except OSError as exc:
            show_error(f"Záznam se nepodařilo uložit ({exc}).\n\nMěření času běží dál.")
            return False
        self._clear_session()
        return True

    def _clear_session(self) -> None:
        self.close_note()
        self.running = False
        self.paused = False
        self.origin = None
        self.run_from = None
        self.banked = 0.0
        self.note = ""
        self.set_tray()

    def current_note(self) -> str:
        if self.note_var is not None:
            try:
                return self.note_var.get().strip()
            except tk.TclError:
                pass
        return self.note

    def open_note_window(self) -> None:
        if self.note_window is not None:
            try:
                self.note_window.lift()
                return
            except tk.TclError:
                self.note_window = None

        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title("Poznámka")
        win.attributes("-toolwindow", True)
        win.attributes("-topmost", True)
        win.resizable(False, False)
        win.configure(bg=PAPER)
        win.protocol("WM_DELETE_WINDOW", self.close_note)

        self._icon_photo = ImageTk.PhotoImage(ICON_RUN)
        win.iconphoto(False, self._icon_photo)

        outer = tk.Frame(win, bg=PAPER)
        outer.pack(fill="both", expand=True)
        rail = tk.Frame(outer, bg=GREEN, width=4)
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)

        body = tk.Frame(outer, bg=PAPER)
        body.pack(side="left", fill="both", expand=True, padx=16, pady=14)

        tk.Label(
            body,
            text="Poznámka je volitelná. Pauza a Stop jsou dvě ikony na liště.",
            bg=PAPER,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
            justify="left",
            wraplength=280,
        ).pack(fill="x")

        self.note_var = tk.StringVar()
        entry = tk.Entry(
            body,
            textvariable=self.note_var,
            font=("Segoe UI", 11),
            bg="#FFFFFF",
            fg=INK,
            relief="flat",
            highlightthickness=1,
            highlightbackground=LINE,
            highlightcolor=GREEN,
            insertbackground=INK,
            width=32,
        )
        entry.pack(fill="x", pady=(8, 10), ipady=5)
        self.note_var.trace_add("write", self._sync_button_label)

        button = tk.Frame(body, bg=GREEN, cursor="hand2", highlightthickness=0)
        label = tk.Label(
            button,
            text="Zavřít",
            bg=GREEN,
            fg="#FFFFFF",
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
            padx=8,
            pady=6,
        )
        label.pack(fill="both", expand=True)
        button.pack(fill="x")
        self._button_label = label

        def press(_event=None) -> None:
            self.close_note()

        def hover_on(_event=None) -> None:
            button.configure(bg=GREEN_HOVER)
            label.configure(bg=GREEN_HOVER)

        def hover_off(_event=None) -> None:
            button.configure(bg=GREEN)
            label.configure(bg=GREEN)

        for widget in (button, label):
            widget.bind("<Button-1>", press)
            widget.bind("<Enter>", hover_on)
            widget.bind("<Leave>", hover_off)

        win.bind("<Return>", press)
        win.bind("<Escape>", press)

        self.note_window = win
        win.update_idletasks()
        width = max(win.winfo_reqwidth(), 300)
        height = win.winfo_reqheight()
        present_quietly(win, width, height)

    def _sync_button_label(self, *_args) -> None:
        if self._button_label is None or self.note_var is None:
            return
        text = "Uložit" if self.note_var.get().strip() else "Zavřít"
        if self._button_label.cget("text") != text:
            self._button_label.configure(text=text)

    def close_note(self, _event=None) -> None:
        if self.note_window is None:
            return
        self.note = self.current_note()
        win = self.note_window
        self.note_window = None
        self.note_var = None
        self._button_label = None
        try:
            win.destroy()
        except tk.TclError:
            pass

    def open_csv(self) -> None:
        try:
            ensure_csv(self.csv_path)
            os.startfile(self.csv_path)
        except OSError as exc:
            show_error(f"Soubor working_hours.csv se nepodařilo otevřít ({exc}).")

    def quit(self) -> None:
        if self.in_session() and not self.stop_session():
            return
        try:
            if self._hotkey_tid:
                _user32.PostThreadMessageW(self._hotkey_tid, WM_QUIT, 0, 0)
            self.icon.stop()
            self.stop_icon.stop()
        except Exception:
            log_exception(*sys.exc_info())
        self.root.after(50, self.root.destroy)


def main() -> None:
    sys.excepthook = log_exception
    threading.excepthook = lambda args: log_exception(args.exc_type, args.exc_value, args.exc_traceback)

    try:
        _shell32.SetCurrentProcessExplicitAppUserModelID("WorkTimeTracker.TimeTracker")
    except OSError:
        pass

    if not acquire_single_instance():
        return

    register_startup()
    enable_dpi()
    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = log_exception

    tracker = Tracker(root)
    bind_tray_guid(tracker.icon, GUID_START)
    bind_tray_guid(tracker.stop_icon, GUID_STOP)
    tracker.start_hotkey()
    tracker.icon.run_detached()
    tracker.stop_icon.run_detached()
    tracker.pin_to_taskbar()
    tracker.tick()
    root.mainloop()


if __name__ == "__main__":
    main()
