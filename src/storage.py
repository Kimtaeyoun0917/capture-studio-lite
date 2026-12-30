import datetime
import json
import os
import sqlite3
import uuid
from typing import Any, Dict, List

DOCS_DIR = os.path.join(os.path.expanduser("~"), "Documents", "CaptureStudioLite")
CAPTURES_DIR = os.path.join(DOCS_DIR, "Captures")
EXPORTS_DIR = os.path.join(DOCS_DIR, "Exports")
THUMBS_DIR = os.path.join(DOCS_DIR, "Thumbnails")
BACKUP_DIR = os.path.join(DOCS_DIR, "Backup")
_DEFAULT_CAPTURES_DIR = CAPTURES_DIR

APPDATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "CaptureStudioLite")
DB_PATH = os.path.join(APPDATA_DIR, "capture_studio_lite.db")
SETTINGS_PATH = os.path.join(APPDATA_DIR, "settings.json")
_FALLBACK_BACKUP_DIR = os.path.join(APPDATA_DIR, "Backup")
_FALLBACK_CAPTURES_DIR = os.path.join(APPDATA_DIR, "Captures")

DEFAULT_SETTINGS: Dict[str, Any] = {
    "last_fixed_width": 800,
    "last_fixed_height": 600,
    "auto_copy_clipboard": True,
    "auto_save": True,
    "auto_save_dir": CAPTURES_DIR,
    "auto_save_date_subfolder": True,
    "instant_drag_capture": False,
    "max_history": 999,
    "default_format": "PNG",
    "check_updates_on_startup": False,
    "global_hotkeys": {
        "fixed_capture": "Ctrl+Shift+1",
        "freeform_capture": "Ctrl+Shift+2",
        "open_history": "Ctrl+Shift+3",
    },
    "tool_hotkeys": {
        "select": "V",
        "pen": "P",
        "highlighter": "H",
        "rect": "R",
        "circle": "O",
        "arrow": "A",
        "text": "T",
        "mosaic": "M",
        "blur": "B",
        "crop": "C",
        "eraser": "E",
    },
    "action_hotkeys": {
        "save": "Ctrl+S",
        "undo": "Ctrl+Z",
        "redo": "Ctrl+Y",
        "copy": "Ctrl+C",
        "paste": "Ctrl+V",
        "delete": "Delete",
        "fit": "F",
    },
    "editor_prefs": {
        "color": "#EF4444",
        "highlighter_color": "#FACC15",
        "pen_width": 3,
        "highlighter_width": 20,
        "highlighter_opacity": 35,
        "fill_shapes": False,
        "shape_fill_color": "#EF4444",
        "shape_fill_opacity": 100,
        "mosaic_strength": 12,
        "blur_strength": 10,
        "effect_shape": "rect",
        "ui_scale": 100,
        "auto_responsive_toolbar": True,
        "color_hotkeys": {
            "1": "#EF4444",
            "2": "#FFFF00",
            "3": "#2563EB",
            "4": "#22C55E",
            "5": "#111827",
        },
        "fill_color_hotkeys": {
            "1": "#FFFF00",
            "2": "#EF4444",
            "3": "#2563EB",
            "4": "#22C55E",
            "5": "#FFFFFF",
        },
        "last_text_color": "#111827",
        "last_text_bg_color": "",
        "last_text_border_color": "",
        "last_text_border_width": 0,
        "last_text_font": "맑은 고딕",
        "last_text_size": 18,
        "last_text_bold": False,
        "last_text_italic": False,
        "last_text_underline": False,
        "last_text_align": "center",
        "last_text_v_align": "center",
    },
}


def _sanitize_settings(data: Dict[str, Any]) -> None:
    """현재 버전이 쓰지 않는 이전 설정 키(정식 Capture Studio에서 넘어온 백업 등)를 정리한다."""
    th = data.get("tool_hotkeys")
    if isinstance(th, dict):
        valid = set(DEFAULT_SETTINGS["tool_hotkeys"].keys())
        for k in list(th.keys()):
            if k not in valid:
                th.pop(k, None)
    ep = data.get("editor_prefs")
    if isinstance(ep, dict):
        valid_ep = set(DEFAULT_SETTINGS["editor_prefs"].keys())
        for k in list(ep.keys()):
            if k not in valid_ep:
                ep.pop(k, None)


def _use_appdata_fallback_dirs() -> None:
    """Documents 폴더 쓰기가 막힌 PC(보안 폴더 보호·리디렉션 오류 등)에서도 시작할 수 있게 LOCALAPPDATA로 경로를 옮긴다."""
    global DOCS_DIR, CAPTURES_DIR, EXPORTS_DIR, THUMBS_DIR, BACKUP_DIR
    DOCS_DIR = os.path.join(APPDATA_DIR, "Documents")
    CAPTURES_DIR = _FALLBACK_CAPTURES_DIR
    EXPORTS_DIR = os.path.join(DOCS_DIR, "Exports")
    THUMBS_DIR = os.path.join(DOCS_DIR, "Thumbnails")
    BACKUP_DIR = _FALLBACK_BACKUP_DIR
    if DEFAULT_SETTINGS.get("auto_save_dir") == _DEFAULT_CAPTURES_DIR:
        DEFAULT_SETTINGS["auto_save_dir"] = CAPTURES_DIR


def ensure_dirs() -> None:
    dirs = (CAPTURES_DIR, EXPORTS_DIR, THUMBS_DIR, BACKUP_DIR, APPDATA_DIR)
    try:
        for d in dirs:
            os.makedirs(d, exist_ok=True)
        return
    except OSError:
        pass
    _use_appdata_fallback_dirs()
    for d in (CAPTURES_DIR, EXPORTS_DIR, THUMBS_DIR, BACKUP_DIR, APPDATA_DIR):
        os.makedirs(d, exist_ok=True)


class StorageService:
    def __init__(self):
        ensure_dirs()
        self.settings = self._load_settings()
        self._init_db()

    def _load_settings(self) -> Dict[str, Any]:
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
        try:
            if os.path.exists(SETTINGS_PATH):
                with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                for k, v in loaded.items():
                    if isinstance(v, dict) and isinstance(data.get(k), dict):
                        data[k].update(v)
                    else:
                        data[k] = v
        except Exception:
            pass
        _sanitize_settings(data)
        save_dir = data.get("auto_save_dir") or CAPTURES_DIR
        try:
            os.makedirs(save_dir, exist_ok=True)
        except OSError:
            save_dir = CAPTURES_DIR
        data["auto_save_dir"] = save_dir
        return data

    def save_settings(self) -> None:
        ensure_dirs()
        save_dir = self.settings.get("auto_save_dir", CAPTURES_DIR) or CAPTURES_DIR
        try:
            os.makedirs(save_dir, exist_ok=True)
        except OSError:
            save_dir = CAPTURES_DIR
            self.settings["auto_save_dir"] = save_dir
            os.makedirs(save_dir, exist_ok=True)
        with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(self.settings, f, ensure_ascii=False, indent=2)

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(DB_PATH)

    def _init_db(self) -> None:
        with self._conn() as con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS Captures (
                    id TEXT PRIMARY KEY,
                    file_path TEXT NOT NULL,
                    capture_type TEXT NOT NULL,
                    width INTEGER NOT NULL,
                    height INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS Presets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    width INTEGER NOT NULL,
                    height INTEGER NOT NULL
                )
                """
            )
            cnt = con.execute("SELECT COUNT(*) FROM Presets").fetchone()[0]
            if cnt == 0:
                con.executemany(
                    "INSERT INTO Presets (name, width, height) VALUES (?, ?, ?)",
                    [
                        ("400 × 300", 400, 300),
                        ("600 × 400", 600, 400),
                        ("800 × 600", 800, 600),
                        ("1200 × 800", 1200, 800),
                    ],
                )

    def next_capture_path(self) -> str:
        now = datetime.datetime.now()
        base_dir = self.settings.get("auto_save_dir", CAPTURES_DIR) or CAPTURES_DIR
        if self.settings.get("auto_save_date_subfolder", True):
            target_dir = os.path.join(base_dir, now.strftime("%Y-%m-%d"))
        else:
            target_dir = base_dir
        try:
            os.makedirs(target_dir, exist_ok=True)
        except OSError:
            target_dir = CAPTURES_DIR
            os.makedirs(target_dir, exist_ok=True)
        prefix = now.strftime("%Y-%m-%d_%H-%M-%S")
        seq = 1
        while True:
            path = os.path.join(target_dir, f"{prefix}_{seq:03d}.png")
            if not os.path.exists(path):
                return path
            seq += 1

    def record_capture(self, file_path: str, capture_type: str, width: int, height: int) -> str:
        cid = str(uuid.uuid4())
        now_iso = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._conn() as con:
            con.execute(
                "INSERT INTO Captures (id, file_path, capture_type, width, height, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (cid, file_path, capture_type, width, height, now_iso),
            )
        self._enforce_history_limit()
        return cid

    def _enforce_history_limit(self) -> None:
        limit = int(self.settings.get("max_history", 999))
        with self._conn() as con:
            rows = con.execute("SELECT id FROM Captures ORDER BY created_at DESC").fetchall()
            if len(rows) > limit:
                old_ids = [(r[0],) for r in rows[limit:]]
                con.executemany("DELETE FROM Captures WHERE id = ?", old_ids)

    def list_captures(self, query: str = "", newest_first: bool = True, include_folder_scan: bool = False) -> List[Dict[str, Any]]:
        order = "DESC" if newest_first else "ASC"
        with self._conn() as con:
            if query.strip():
                q = f"%{query.strip()}%"
                rows = con.execute(
                    f"SELECT id, file_path, capture_type, width, height, created_at FROM Captures "
                    f"WHERE file_path LIKE ? ORDER BY created_at {order}",
                    (q,),
                ).fetchall()
            else:
                rows = con.execute(
                    f"SELECT id, file_path, capture_type, width, height, created_at FROM Captures "
                    f"ORDER BY created_at {order}"
                ).fetchall()
        results = [
            {
                "id": r[0],
                "file_path": r[1],
                "capture_type": r[2],
                "width": r[3],
                "height": r[4],
                "created_at": r[5],
            }
            for r in rows
            if os.path.exists(r[1])
        ]

        if include_folder_scan and query.strip():
            seen_paths = {os.path.normcase(os.path.abspath(x["file_path"])) for x in results}
            base_dir = self.settings.get("auto_save_dir", CAPTURES_DIR) or CAPTURES_DIR
            q_low = query.strip().lower()
            if os.path.isdir(base_dir):
                for root_dir, _, files in os.walk(base_dir):
                    for fn in files:
                        low = fn.lower()
                        if low.endswith((".png", ".jpg", ".jpeg", ".bmp", ".webp")) and q_low in low:
                            full = os.path.join(root_dir, fn)
                            norm = os.path.normcase(os.path.abspath(full))
                            if norm not in seen_paths:
                                seen_paths.add(norm)
                                mtime = datetime.datetime.fromtimestamp(os.path.getmtime(full)).strftime("%Y-%m-%d %H:%M:%S")
                                results.append(
                                    {
                                        "id": f"file:{norm}",
                                        "file_path": full,
                                        "capture_type": "file",
                                        "width": 0,
                                        "height": 0,
                                        "created_at": mtime,
                                    }
                                )
            results.sort(key=lambda x: x["created_at"], reverse=newest_first)
        return results

    def delete_capture(self, capture_id: str, delete_file: bool = True) -> None:
        with self._conn() as con:
            row = con.execute("SELECT file_path FROM Captures WHERE id = ?", (capture_id,)).fetchone()
            con.execute("DELETE FROM Captures WHERE id = ?", (capture_id,))
        if delete_file and row and os.path.exists(row[0]):
            try:
                os.remove(row[0])
            except Exception:
                pass

    def list_presets(self) -> List[Dict[str, Any]]:
        with self._conn() as con:
            rows = con.execute("SELECT id, name, width, height FROM Presets ORDER BY id ASC").fetchall()
        return [{"id": r[0], "name": r[1], "width": r[2], "height": r[3]} for r in rows]

    def add_preset(self, width: int, height: int) -> None:
        name = f"{width} × {height}"
        with self._conn() as con:
            con.execute("INSERT INTO Presets (name, width, height) VALUES (?, ?, ?)", (name, width, height))

    def export_backup_dict(self) -> Dict[str, Any]:
        """Export all settings, hotkeys, editor preferences, and custom size presets."""
        return {
            "version": 2,
            "settings": self.settings,
            "presets": self.list_presets(),
        }

    def reset_hotkeys_to_default(self) -> None:
        self.settings["global_hotkeys"] = json.loads(json.dumps(DEFAULT_SETTINGS["global_hotkeys"]))
        self.settings["tool_hotkeys"] = json.loads(json.dumps(DEFAULT_SETTINGS["tool_hotkeys"]))
        self.settings["action_hotkeys"] = json.loads(json.dumps(DEFAULT_SETTINGS["action_hotkeys"]))
        self.save_settings()

    def reset_all_settings_to_default(self) -> None:
        self.settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        self.save_settings()

    def import_backup_dict(self, data: Dict[str, Any]) -> None:
        """Restore settings, hotkeys, and presets from a backup dictionary."""
        if not isinstance(data, dict):
            return
        loaded_settings = data.get("settings")
        if isinstance(loaded_settings, dict):
            for k, v in loaded_settings.items():
                if isinstance(v, dict) and isinstance(self.settings.get(k), dict):
                    self.settings[k].update(v)
                else:
                    self.settings[k] = v
            _sanitize_settings(self.settings)
            self.save_settings()
        presets = data.get("presets")
        if isinstance(presets, list) and presets:
            with self._conn() as con:
                con.execute("DELETE FROM Presets")
                for p in presets:
                    w = int(p.get("width", 800))
                    h = int(p.get("height", 600))
                    name = p.get("name") or f"{w} × {h}"
                    con.execute("INSERT INTO Presets (name, width, height) VALUES (?, ?, ?)", (name, w, h))
