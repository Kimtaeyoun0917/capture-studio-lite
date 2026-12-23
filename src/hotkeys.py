import ctypes
from ctypes import wintypes
from typing import Callable, Dict, Tuple
from PyQt5.QtCore import QAbstractNativeEventFilter

try:
    user32 = ctypes.windll.user32
except AttributeError:  # Windows가 아닌 테스트 환경
    user32 = None

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312


def parse_hotkey(seq: str) -> Tuple[int, int]:
    """Parse 'Ctrl+Shift+1' -> (modifiers, vk)."""
    mods = MOD_NOREPEAT
    vk = 0
    parts = [p.strip() for p in seq.split("+") if p.strip()]
    for p in parts:
        low = p.lower()
        if low in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif low == "shift":
            mods |= MOD_SHIFT
        elif low == "alt":
            mods |= MOD_ALT
        elif low in ("win", "meta"):
            mods |= MOD_WIN
        elif len(p) == 1:
            vk = ord(p.upper())
        elif low.startswith("f") and low[1:].isdigit():
            vk = 0x70 + int(low[1:]) - 1
    return mods, vk


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callbacks: Dict[int, Callable[[], None]]):
        super().__init__()
        self.callbacks = callbacks

    def nativeEventFilter(self, eventType, message):
        if eventType in (b"windows_generic_MSG", "windows_generic_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                hk_id = int(msg.wParam)
                cb = self.callbacks.get(hk_id)
                if cb:
                    cb()
                    return True, 0
        return False, 0


class GlobalHotkeyManager:
    def __init__(self, hwnd: int):
        self.hwnd = int(hwnd)
        self.registered_ids = []
        self.callbacks: Dict[int, Callable[[], None]] = {}
        self.filter = GlobalHotkeyFilter(self.callbacks)

    def register_all(self, mapping: Dict[str, Tuple[str, Callable[[], None]]]) -> Dict[str, str]:
        """Register hotkeys. Returns dict of {name: error_msg} for any failed registrations."""
        self.unregister_all()
        errors: Dict[str, str] = {}
        if user32 is None:
            for name, (seq, _cb) in mapping.items():
                errors[name] = "Windows에서만 전역 단축키를 등록할 수 있습니다."
            return errors
        seen = set()
        for idx, (name, (seq, cb)) in enumerate(mapping.items(), start=100):
            if seq in seen:
                errors[name] = f"중복된 단축키입니다: {seq}"
                continue
            seen.add(seq)
            mods, vk = parse_hotkey(seq)
            if vk == 0:
                errors[name] = f"잘못된 단축키 형식: {seq}"
                continue
            ok = user32.RegisterHotKey(self.hwnd, idx, mods, vk)
            if ok:
                self.registered_ids.append(idx)
                self.callbacks[idx] = cb
            else:
                errors[name] = f"다른 프로그램 또는 Windows와 충돌합니다: {seq}"
        return errors

    def unregister_all(self) -> None:
        if user32 is None:
            self.registered_ids.clear()
            self.callbacks.clear()
            return
        for hk_id in self.registered_ids:
            try:
                user32.UnregisterHotKey(self.hwnd, hk_id)
            except Exception:
                pass
        self.registered_ids.clear()
        self.callbacks.clear()
