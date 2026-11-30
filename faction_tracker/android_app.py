"""Kivy touch UI for the Android APK build.

The APK reuses the same parser, rules, SQLite database, and CSV export code
as the Windows EXE. Only the presentation layer and OCR backend differ:
Tkinter/Tesseract on desktop, Kivy/ML Kit on Android.
"""

from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import Screen, ScreenManager
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

from .android_ocr import AndroidOCRUnavailable, format_score, ocr_image_android, parse_int_input
from .database import Database
from .export import export_event_csv, export_month_csv
from .models import Event, EventType, MemberScore
from .parser import merge_parse_results, parse_milestone_total, parse_screenshot_text
from .rules import Settings, event_score_rows, monthly_stats


# Shared palette (v1.9.3 spacing/color pass): slate surfaces, gold accent,
# and status colors so passes, misses, and flags read at a glance.
SURFACE = (0.16, 0.20, 0.30, 1)
ACCENT = (0.85, 0.68, 0.29, 1)
PASS_GREEN = "7bc47f"
MISS_RED = "e06c60"
WARN_AMBER = "e0b45c"
EXEMPT_BLUE = "7aa7e0"


def _button(text: str, callback, height: int = 64) -> Button:
    button = Button(
        text=text,
        size_hint_y=None,
        height=height,
        font_size=20,
        color=(0.95, 0.96, 0.98, 1),
        background_normal="",
        background_down="",
        background_color=SURFACE,
    )
    button.bind(on_release=lambda *_: callback())
    button.bind(
        state=lambda instance, value: setattr(
            instance,
            "background_color",
            ACCENT if value == "down" else SURFACE,
        )
    )
    return button


def _title(text: str, height: int = 64) -> Label:
    return Label(
        text=text,
        size_hint_y=None,
        height=height,
        bold=True,
        font_size=26,
        color=ACCENT,
        halign="center",
        valign="middle",
    )


def _spacer() -> Widget:
    # Expanding filler: pushes fixed-height content to the top of the screen
    # instead of leaving it pooled at the bottom.
    return Widget(size_hint_y=1)


def _label(text: str, height: int = 36, bold: bool = False, color=(0.92, 0.93, 0.96, 1)) -> Label:
    label = Label(
        text=text,
        size_hint_y=None,
        height=height,
        bold=bold,
        color=color,
        halign="left",
        valign="top",
    )
    label.bind(size=lambda instance, size: setattr(instance, "text_size", (size[0], None)))
    return label


def _input(hint: str, text: str = "", multiline: bool = False, height: int = 56) -> TextInput:
    return TextInput(
        hint_text=hint,
        text=text,
        multiline=multiline,
        size_hint_y=None,
        height=height,
    )


def _scroll(content: BoxLayout) -> ScrollView:
    content.bind(minimum_height=content.setter("height"))
    scroll = ScrollView()
    scroll.scroll_y = 1  # start at the top
    scroll.add_widget(content)
    return scroll


def _status_text(status) -> str:
    if status is None:
        return ""
    return {
        "pass": "Pass",
        "flagged": "Missed minimum",
        "zero": "Zero",
        "exempt": "Exempt",
        "absent": "Absent",
    }.get(status.value, status.value)


def _status_color(status) -> str:
    if status is None:
        return "e8eaf0"
    return {
        "pass": PASS_GREEN,
        "flagged": MISS_RED,
        "zero": MISS_RED,
        "exempt": EXEMPT_BLUE,
        "absent": WARN_AMBER,
    }.get(status.value, "e8eaf0")


class BaseScreen(Screen):
    @property
    def app(self) -> "FactionTrackerAndroidApp":
        return App.get_running_app()  # type: ignore[return-value]

    def go(self, name: str) -> None:
        self.manager.current = name


class HomeScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(name="home", **kwargs)
        layout = BoxLayout(orientation="vertical", padding=24, spacing=18)
        layout.add_widget(_title("WWE Champions Faction Tracker"))
        layout.add_widget(_button("Input new stats", lambda: self.go("input"), 80))
        layout.add_widget(_button("Previous stats", lambda: self.go("previous"), 80))
        layout.add_widget(_button("Member list", lambda: self.go("members"), 80))
        layout.add_widget(_button("Settings", lambda: self.go("settings"), 64))
        layout.add_widget(_label("Android build: same rules/parser as the EXE.", 40))
        layout.add_widget(_spacer())
        self.add_widget(layout)


class InputChoiceScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(name="input", **kwargs)
        layout = BoxLayout(orientation="vertical", padding=22, spacing=14)
        layout.add_widget(_button("< Back", lambda: self.go("home")))
        layout.add_widget(_label("Input new stats", 40, bold=True))
        layout.add_widget(_button("Event", lambda: self.open_import("event"), 64))
        layout.add_widget(_button("Regular feud", lambda: self.open_import("regular_feud"), 64))
        layout.add_widget(_button("Flash feud", lambda: self.go("flash_slots"), 64))
        layout.add_widget(_spacer())
        self.add_widget(layout)

    def open_import(self, mode: str) -> None:
        self.app.import_screen.setup(mode)
        self.go("import")


class FlashSlotsScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(name="flash_slots", **kwargs)
        self.layout = BoxLayout(orientation="vertical", padding=22, spacing=14)
        self.layout.add_widget(_button("< Back", lambda: self.go("input")))
        self.layout.add_widget(_label("Flash feud weekend", 40, bold=True))
        self.weekend_input = _input("Weekend ID", f"Weekend of {date.today().isoformat()}")
        self.layout.add_widget(self.weekend_input)
        self.layout.add_widget(_button("Load weekend", self.refresh))
        self.slots_box = BoxLayout(orientation="vertical", spacing=12, size_hint_y=None)
        self.slots_box.bind(minimum_height=self.slots_box.setter("height"))
        self.layout.add_widget(self.slots_box)
        self.layout.add_widget(_spacer())
        self.add_widget(self.layout)

    def on_pre_enter(self, *args):
        self.refresh()

    def refresh(self) -> None:
        weekend_id = self.weekend_input.text.strip() or self.app.current_weekend_id
        self.app.current_weekend_id = weekend_id
        month = self.app.db.current_month()
        events = {
            event.name: event
            for event in self.app.db.list_events(month.id)
            if event.event_type is EventType.FLASH_FEUD and event.weekend_id == weekend_id
        }
        self.slots_box.clear_widgets()
        for slot in range(1, 5):
            event = events.get(f"Flash Feud {slot}")
            status = "Not entered" if event is None else f"Saved — {len(event.scores)} members"
            self.slots_box.add_widget(
                _button(f"Flash Feud {slot}: {status}", lambda s=slot: self.open_slot(s), 64)
            )

    def open_slot(self, slot: int) -> None:
        self.app.current_weekend_id = self.weekend_input.text.strip() or self.app.current_weekend_id
        self.app.import_screen.setup("flash", slot)
        self.go("import")


class ImportScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(name="import", **kwargs)
        self.mode = "regular_feud"
        self.slot: int | None = None
        self.pending_rows: list[MemberScore] = []

        content = BoxLayout(orientation="vertical", padding=20, spacing=12, size_hint_y=None)
        self.back_button = _button("< Back", self.back)
        content.add_widget(self.back_button)
        self.title_label = _label("Import", 40, bold=True)
        content.add_widget(self.title_label)

        self.event_name = _input("Event name")
        self.event_date = _input("Date YYYY-MM-DD", date.today().isoformat())
        content.add_widget(self.event_name)
        content.add_widget(self.event_date)

        content.add_widget(_label("Step 1 — Faction rank", 36, bold=True))
        self.rank_input = _input("Faction rank")
        self.faction_score_input = _input("Faction score (optional)")
        content.add_widget(self.rank_input)
        content.add_widget(self.faction_score_input)
        content.add_widget(_button("OCR placement screenshot", lambda: self.choose_screenshot("placement")))
        content.add_widget(_button("Paste placement text", lambda: self.paste_text("placement")))

        self.milestone_box = BoxLayout(orientation="vertical", spacing=12, size_hint_y=None)
        self.milestone_box.bind(minimum_height=self.milestone_box.setter("height"))
        self.milestone_box.add_widget(_label("Step 2 — Milestones (faction events)", 36, bold=True))
        self.milestone_input = _input("Bottom milestone value")
        self.minimum_label = _label("", 32)
        self.milestone_input.bind(text=lambda *_: self.update_minimum_label())
        self.milestone_box.add_widget(self.milestone_input)
        self.milestone_box.add_widget(self.minimum_label)
        self.milestone_box.add_widget(_button("OCR milestones screenshot", lambda: self.choose_screenshot("milestone")))
        self.milestone_box.add_widget(_button("Paste milestone text", lambda: self.paste_text("milestone")))
        content.add_widget(self.milestone_box)

        content.add_widget(_button("Continue to member rankings", self.unlock_members, 60))

        self.member_section = BoxLayout(orientation="vertical", spacing=12, size_hint_y=None)
        self.member_section.bind(minimum_height=self.member_section.setter("height"))
        self.member_section.add_widget(_label("Member rankings", 36, bold=True))
        self.member_section.add_widget(_button("OCR member screenshot", lambda: self.choose_screenshot("members")))
        self.member_section.add_widget(_button("Paste member OCR text", lambda: self.paste_text("members")))
        self.member_section.add_widget(_button("Add row manually", self.add_manual_row))
        self.member_section.add_widget(_button("Clear rows", self.clear_rows))
        self.status_label = _label("Rows will appear here.", 64)
        self.member_section.add_widget(self.status_label)
        self.rows_box = BoxLayout(orientation="vertical", spacing=10, size_hint_y=None)
        self.rows_box.bind(minimum_height=self.rows_box.setter("height"))
        self.member_section.add_widget(self.rows_box)
        self.member_section.add_widget(_button("Save", self.save_event, 64))
        content.add_widget(self.member_section)

        self.add_widget(_scroll(content))

    def setup(self, mode: str, slot: int | None = None) -> None:
        self.mode = mode
        self.slot = slot
        self.pending_rows = []
        self.event_date.text = date.today().isoformat()
        self.rank_input.text = ""
        self.faction_score_input.text = ""
        self.milestone_input.text = ""
        self.member_section.disabled = True
        if mode == "event":
            self.title_label.text = "Event import"
            self.event_name.text = ""
            self.milestone_box.opacity = 1
            self.milestone_box.disabled = False
        elif mode == "flash":
            self.title_label.text = f"Flash Feud {slot} import"
            self.event_name.text = f"Flash Feud {slot}"
            self.milestone_box.opacity = 0
            self.milestone_box.disabled = True
            self.load_existing_flash_slot()
        else:
            self.title_label.text = "Regular feud import"
            self.event_name.text = ""
            self.milestone_box.opacity = 0
            self.milestone_box.disabled = True
        self.update_minimum_label()
        self.refresh_rows([])

    def back(self) -> None:
        if self.mode == "flash":
            self.go("flash_slots")
        else:
            self.go("input")

    def load_existing_flash_slot(self) -> None:
        month = self.app.db.current_month()
        for event in self.app.db.list_events(month.id):
            if (
                event.event_type is EventType.FLASH_FEUD
                and event.weekend_id == self.app.current_weekend_id
                and event.name == f"Flash Feud {self.slot}"
            ):
                self.pending_rows = [
                    MemberScore(name=name, score=score)
                    for name, score in sorted(event.scores.items(), key=lambda item: -item[1])
                ]
                self.event_date.text = event.event_date.isoformat()
                if event.faction_rank is not None:
                    self.rank_input.text = str(event.faction_rank)
                if event.faction_score is not None:
                    self.faction_score_input.text = str(event.faction_score)
                self.member_section.disabled = False
                self.refresh_rows([f"Loaded saved Flash Feud {self.slot}; saving replaces it."])
                return

    def update_minimum_label(self) -> None:
        milestone = parse_int_input(self.milestone_input.text)
        if milestone:
            minimum = int(milestone * self.app.settings.faction_event_percent / 100)
            self.minimum_label.text = f"Member minimum: {format_score(minimum)}"
        else:
            self.minimum_label.text = ""

    def validate_rank_and_milestone(self) -> bool:
        rank = parse_int_input(self.rank_input.text)
        if not rank or rank <= 0:
            self.app.show_message("Faction rank needed", "Enter the faction rank first.")
            return False
        if self.mode == "event" and not parse_int_input(self.milestone_input.text):
            self.app.show_message(
                "Milestone needed",
                "Faction events need the bottom milestone value before member rankings.",
            )
            return False
        return True

    def unlock_members(self) -> None:
        if self.validate_rank_and_milestone():
            self.member_section.disabled = False
            self.status_label.text = "Member rankings unlocked. Add screenshots, paste text, or add rows manually."

    def refresh_rows(self, warnings: list[str]) -> None:
        self.rows_box.clear_widgets()
        for index, row in enumerate(self.pending_rows):
            line = BoxLayout(orientation="horizontal", spacing=10, size_hint_y=None, height=66)
            line.add_widget(Label(text=f"{row.name}\n{format_score(row.score)}", halign="left"))
            edit = Button(text="Edit", size_hint_x=None, width=84)
            edit.bind(on_release=lambda *_ , i=index: self.edit_row(i))
            delete = Button(text="Delete", size_hint_x=None, width=96)
            delete.bind(on_release=lambda *_ , i=index: self.delete_row(i))
            line.add_widget(edit)
            line.add_widget(delete)
            self.rows_box.add_widget(line)
        message = f"{len(self.pending_rows)} member rows ready."
        if warnings:
            message += "\nWarnings: " + " | ".join(warnings)
        self.status_label.text = message

    def clear_rows(self) -> None:
        self.pending_rows = []
        self.refresh_rows([])

    def add_manual_row(self) -> None:
        self.row_popup("Add row", "", "", self._append_manual_row)

    def _append_manual_row(self, name: str, score_text: str) -> None:
        score = parse_int_input(score_text)
        if not name.strip() or score is None:
            self.app.show_message("Invalid row", "Enter a member name and numeric score.")
            return
        self.pending_rows.append(MemberScore(name=name.strip(), score=score))
        self.refresh_rows([])

    def edit_row(self, index: int) -> None:
        row = self.pending_rows[index]
        self.row_popup(
            "Correct row",
            row.name,
            str(row.score),
            lambda name, score_text: self._save_edited_row(index, name, score_text),
        )

    def _save_edited_row(self, index: int, name: str, score_text: str) -> None:
        score = parse_int_input(score_text)
        if not name.strip() or score is None:
            self.app.show_message("Invalid row", "Enter a member name and numeric score.")
            return
        old = self.pending_rows[index]
        self.pending_rows[index] = MemberScore(name=name.strip(), score=score, rank=old.rank)
        self.refresh_rows([])

    def delete_row(self, index: int) -> None:
        del self.pending_rows[index]
        self.refresh_rows([])

    def row_popup(self, title: str, name: str, score: str, callback) -> None:
        layout = BoxLayout(orientation="vertical", padding=18, spacing=12)
        name_input = _input("Member name", name)
        score_input = _input("Score", score)
        layout.add_widget(name_input)
        layout.add_widget(score_input)
        popup = Popup(title=title, content=layout, size_hint=(0.92, 0.45))

        def save() -> None:
            callback(name_input.text, score_input.text)
            popup.dismiss()

        layout.add_widget(_button("Save row", save))
        layout.add_widget(_button("Cancel", popup.dismiss))
        popup.open()

    def paste_text(self, kind: str) -> None:
        layout = BoxLayout(orientation="vertical", padding=18, spacing=12)
        text_input = _input("Paste OCR text", "", multiline=True, height=260)
        layout.add_widget(text_input)
        popup = Popup(title="Paste OCR text", content=layout, size_hint=(0.95, 0.75))

        def apply() -> None:
            self.apply_ocr_text(text_input.text, kind)
            popup.dismiss()

        layout.add_widget(_button("Parse", apply))
        layout.add_widget(_button("Cancel", popup.dismiss))
        popup.open()

    def choose_screenshot(self, kind: str) -> None:
        self.app.request_storage_permissions()
        layout = BoxLayout(orientation="vertical", padding=18, spacing=14)
        layout.add_widget(_title("Pick a screenshot", 48))
        popup = Popup(title="", content=layout, size_hint=(0.96, 0.92))

        list_box = BoxLayout(orientation="vertical", spacing=12, size_hint_y=None)
        list_box.bind(minimum_height=list_box.setter("height"))
        files = self._recent_screenshots()
        if files:
            for file_path in files[:30]:
                stamp = datetime.fromtimestamp(file_path.stat().st_mtime).strftime("%b %d, %I:%M %p")
                row = BoxLayout(orientation="horizontal", spacing=14, size_hint_y=None, height=100)
                row.add_widget(
                    Image(
                        source=str(file_path),
                        size_hint_x=None,
                        width=64,
                        allow_stretch=True,
                        keep_ratio=True,
                    )
                )
                row.add_widget(
                    _button(
                        f"{file_path.name}\n{stamp}",
                        lambda p=file_path: self._preview_screenshot(popup, p, kind),
                        88,
                    )
                )
                list_box.add_widget(row)
        else:
            list_box.add_widget(
                _label("No screenshots found in Pictures/Screenshots. Use Browse all files.", 56)
            )
        layout.add_widget(_scroll(list_box))
        layout.add_widget(_button("Browse all files", lambda: self._browse_files(popup, kind)))
        layout.add_widget(_button("Cancel", popup.dismiss))
        popup.open()

    def _recent_screenshots(self) -> list[Path]:
        roots = [
            Path("/storage/emulated/0/Pictures/Screenshots"),
            Path("/storage/emulated/0/DCIM/Screenshots"),
            Path("/storage/emulated/0/Pictures"),
            Path("/storage/emulated/0/Download"),
        ]
        found: dict[str, Path] = {}
        for root in roots:
            try:
                if not root.exists():
                    continue
                for entry in root.iterdir():
                    if entry.is_file() and entry.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                        found[str(entry)] = entry
            except Exception:
                continue
        return sorted(found.values(), key=lambda p: p.stat().st_mtime, reverse=True)

    def _preview_screenshot(self, picker: Popup, path: Path, kind: str) -> None:
        layout = BoxLayout(orientation="vertical", padding=18, spacing=14)
        layout.add_widget(_title(path.name, 44))
        layout.add_widget(Image(source=str(path), allow_stretch=True, keep_ratio=True))
        preview = Popup(title="", content=layout, size_hint=(0.96, 0.94))

        def use() -> None:
            preview.dismiss()
            picker.dismiss()
            self.run_ocr(str(path), kind)

        layout.add_widget(_button("Use this screenshot", use, 64))
        layout.add_widget(_button("Back to list", preview.dismiss))
        preview.open()

    def _pick_screenshot(self, popup: Popup, path: Path, kind: str) -> None:
        popup.dismiss()
        self.run_ocr(str(path), kind)

    def _browse_files(self, popup: Popup, kind: str) -> None:
        popup.dismiss()
        # Prefer Android's own document picker: it has the system previews,
        # search, and navigation Austin asked for. The in-app thumbnail
        # browser below is only a fallback if the system picker is unavailable.
        if self.app.open_system_image_picker(
            lambda uri: self._system_picker_selected(uri, kind)
        ):
            return
        self._open_thumbnail_browser(kind, self.app.screenshot_start_path())

    def _system_picker_selected(self, uri: str | None, kind: str) -> None:
        if uri:
            self.run_ocr(uri, kind)
        else:
            self.status_label.text = "No screenshot selected."

    def _open_thumbnail_browser(self, kind: str, path: Path) -> None:
        layout = BoxLayout(orientation="vertical", padding=18, spacing=14)
        layout.add_widget(_title(path.name or str(path), 44))
        popup = Popup(title="", content=layout, size_hint=(0.96, 0.92))
        list_box = BoxLayout(orientation="vertical", spacing=12, size_hint_y=None)
        list_box.bind(minimum_height=list_box.setter("height"))
        if path.parent != path:
            list_box.add_widget(
                _button(
                    ".. Up one folder",
                    lambda: self._open_thumbnail_browser(kind, path.parent) or popup.dismiss(),
                    56,
                )
            )
        try:
            entries = list(path.iterdir())
        except Exception:
            entries = []
        folders = sorted((entry for entry in entries if entry.is_dir()), key=lambda p: p.name.lower())
        images = sorted(
            (
                entry
                for entry in entries
                if entry.is_file() and entry.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
            ),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for folder in folders[:80]:
            list_box.add_widget(
                _button(
                    f"Folder: {folder.name}",
                    lambda f=folder: self._open_thumbnail_browser(kind, f) or popup.dismiss(),
                    56,
                )
            )
        for file_path in images[:80]:
            stamp = datetime.fromtimestamp(file_path.stat().st_mtime).strftime("%b %d, %I:%M %p")
            row = BoxLayout(orientation="horizontal", spacing=14, size_hint_y=None, height=100)
            row.add_widget(
                Image(
                    source=str(file_path),
                    size_hint_x=None,
                    width=64,
                    allow_stretch=True,
                    keep_ratio=True,
                )
            )
            row.add_widget(
                _button(
                    f"{file_path.name}\n{stamp}",
                    lambda p=file_path: self._preview_screenshot(popup, p, kind),
                    88,
                )
            )
            list_box.add_widget(row)
        if not folders and not images:
            list_box.add_widget(_label("No folders or screenshots here.", 48))
        layout.add_widget(_scroll(list_box))
        layout.add_widget(_button("Cancel", popup.dismiss))
        popup.open()

    def run_ocr(self, path: str, kind: str) -> None:
        self.status_label.text = "Reading screenshot…"

        def work(*_args) -> None:
            # Run on the UI thread: PyJNIus/ML Kit calls from a bare Python
            # thread can take the whole app down instead of raising.
            try:
                text = ocr_image_android(path)
            except AndroidOCRUnavailable as exc:
                self.app.show_message("OCR unavailable", str(exc))
                self.status_label.text = "OCR unavailable; paste text or add rows manually."
                return
            except Exception as exc:  # never let OCR kill the import screen
                self.app.show_message("OCR failed", f"Could not read that screenshot. ({exc})")
                self.status_label.text = "OCR failed; paste text or add rows manually."
                return
            self.apply_ocr_text(text, kind)

        # Next frame, so the status text paints before OCR blocks briefly.
        Clock.schedule_once(work, 0.1)

    def apply_ocr_text(self, text: str, kind: str) -> None:
        if kind == "placement":
            result = parse_screenshot_text(text, self.app.settings.faction_name)
            if result.faction_result:
                if result.faction_result.rank is not None:
                    self.rank_input.text = str(result.faction_result.rank)
                if result.faction_result.score is not None:
                    self.faction_score_input.text = str(result.faction_result.score)
                self.status_label.text = "Placement read. Continue to member rankings when ready."
            else:
                self.app.show_message(
                    "Faction not found",
                    f"Could not find {self.app.settings.faction_name}; type the rank instead.",
                )
            return

        if kind == "milestone":
            total = parse_milestone_total(text)
            if total:
                self.milestone_input.text = str(total)
                self.update_minimum_label()
                self.status_label.text = "Milestone read. Continue to member rankings when ready."
            else:
                self.app.show_message("No milestone found", "No milestone values were read from that text.")
            return

        result = parse_screenshot_text(text, self.app.settings.faction_name)
        merged = merge_parse_results([result])
        if merged.milestone_total and self.mode == "event":
            self.milestone_input.text = str(merged.milestone_total)
            self.update_minimum_label()
        if merged.faction_result:
            if merged.faction_result.rank is not None:
                self.rank_input.text = str(merged.faction_result.rank)
            if merged.faction_result.score is not None:
                self.faction_score_input.text = str(merged.faction_result.score)
        self.merge_rows(merged.member_scores)
        self.member_section.disabled = False
        self.refresh_rows(merged.warnings)

    def merge_rows(self, new_rows: list[MemberScore]) -> None:
        by_name = {row.name.lower(): row for row in self.pending_rows}
        for row in new_rows:
            key = row.name.lower()
            existing = by_name.get(key)
            if existing is None or row.score > existing.score:
                by_name[key] = row
        self.pending_rows = sorted(by_name.values(), key=lambda row: (-row.score, row.name.lower()))

    def save_event(self) -> None:
        if not self.pending_rows:
            self.app.show_message("Nothing to save", "Import screenshots or add rows first.")
            return
        name = self.event_name.text.strip()
        if not name:
            self.app.show_message("Missing name", "Give the event a name.")
            return
        try:
            event_date = date.fromisoformat(self.event_date.text.strip())
        except ValueError:
            self.app.show_message("Invalid date", "Use YYYY-MM-DD.")
            return
        if not self.validate_rank_and_milestone():
            return

        rank = parse_int_input(self.rank_input.text)
        faction_score = parse_int_input(self.faction_score_input.text)
        milestone = parse_int_input(self.milestone_input.text) if self.mode == "event" else None
        event_type = {
            "event": EventType.FACTION_EVENT,
            "regular_feud": EventType.REGULAR_FEUD,
            "flash": EventType.FLASH_FEUD,
        }[self.mode]
        month = self.app.db.current_month()
        if self.mode == "flash":
            for existing in self.app.db.list_events(month.id):
                if (
                    existing.event_type is EventType.FLASH_FEUD
                    and existing.weekend_id == self.app.current_weekend_id
                    and existing.name == f"Flash Feud {self.slot}"
                ):
                    self.app.db.delete_event(existing.id)
            name = f"Flash Feud {self.slot}"

        event = Event(
            id=None,
            month_id=month.id,
            event_type=event_type,
            name=name,
            event_date=event_date,
            milestone_total=milestone,
            faction_rank=rank,
            faction_score=faction_score,
            weekend_id=self.app.current_weekend_id if self.mode == "flash" else None,
            scores={row.name: row.score for row in self.pending_rows},
        )
        self.app.db.add_event(event)
        self.app.show_message("Saved", f"'{name}' saved to {month.label}.")
        self.back()


class PreviousScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(name="previous", **kwargs)
        self.month_by_label: dict[str, int] = {}
        self.selected_event: Event | None = None
        content = BoxLayout(orientation="vertical", padding=20, spacing=12, size_hint_y=None)
        content.add_widget(_button("< Back", lambda: self.go("home")))
        content.add_widget(_label("Previous stats", 40, bold=True))
        self.month_spinner = Spinner(text="", values=[], size_hint_y=None, height=52)
        self.month_spinner.bind(text=lambda *_: self.refresh_events())
        content.add_widget(self.month_spinner)
        content.add_widget(_button("Month total — all events combined", self.show_month_total))
        self.events_box = BoxLayout(orientation="vertical", spacing=10, size_hint_y=None)
        self.events_box.bind(minimum_height=self.events_box.setter("height"))
        content.add_widget(self.events_box)
        self.detail_label = _label("", 360)
        self.detail_label.markup = True
        content.add_widget(self.detail_label)
        content.add_widget(_button("Export month CSV", self.export_month))
        content.add_widget(_button("Export selected event CSV", self.export_event))
        content.add_widget(_button("New month", self.new_month))
        self.add_widget(_scroll(content))

    def on_pre_enter(self, *args):
        self.refresh_months()

    def refresh_months(self) -> None:
        months = self.app.db.list_months()
        self.month_by_label = {}
        values = []
        for month in months:
            label = month.label + (" (archived)" if month.archived else "")
            # Keep labels unique if two months share a display label.
            unique = label
            suffix = 2
            while unique in self.month_by_label:
                unique = f"{label} #{suffix}"
                suffix += 1
            self.month_by_label[unique] = month.id
            values.append(unique)
        self.month_spinner.values = values
        if values and self.month_spinner.text not in values:
            self.month_spinner.text = values[0]
        self.refresh_events()

    def current_month_id(self) -> int | None:
        return self.month_by_label.get(self.month_spinner.text)

    def refresh_events(self) -> None:
        month_id = self.current_month_id()
        self.events_box.clear_widgets()
        self.selected_event = None
        if month_id is None:
            self.detail_label.text = "No month selected."
            return
        events = self.app.db.list_events(month_id)
        if not events:
            self.detail_label.text = "No events saved for this month yet."
            return
        for event in events:
            label = f"{event.event_date.isoformat()} — {event.name} ({len(event.scores)} members)"
            self.events_box.add_widget(_button(label, lambda e=event: self.show_event(e), 58))
        self.show_month_total()

    def show_month_total(self) -> None:
        month_id = self.current_month_id()
        if month_id is None:
            return
        events = self.app.db.list_events(month_id)
        members = self.app.db.list_members()
        stats = monthly_stats(events, members, self.app.settings)
        lines = ["Month total — all events combined", ""]
        for entry in sorted(stats.values(), key=lambda item: (-item.missed_percent, item.member.lower())):
            flag = f" [color={MISS_RED}]FLAGGED[/color]" if entry.flagged(self.app.settings) else ""
            lines.append(
                f"{entry.member}: total {format_score(entry.total_score)}, "
                f"missed {entry.units_missed}/{entry.units_tracked} "
                f"({entry.missed_percent:.1f}%), zeros {entry.zeros}{flag}"
            )
        self.detail_label.text = "\n".join(lines) if lines else "No stats yet."
        self.detail_label.height = max(360, 24 * len(lines))

    def show_event(self, event: Event) -> None:
        self.selected_event = event
        month_id = self.current_month_id()
        events = self.app.db.list_events(month_id) if month_id else []
        weekend_feuds = None
        if event.event_type is EventType.FLASH_FEUD:
            weekend_feuds = [
                item for item in events
                if item.event_type is EventType.FLASH_FEUD and item.weekend_id == event.weekend_id
            ]
        members = self.app.db.list_members()
        rows = event_score_rows(event, members, self.app.settings, weekend_feuds)
        lines = [f"{event.name} — {event.event_date.isoformat()}", ""]
        for name, score, status in rows:
            lines.append(
                f"{name}: {format_score(score)} — "
                f"[color={_status_color(status)}]{_status_text(status)}[/color]"
            )
        self.detail_label.text = "\n".join(lines)
        self.detail_label.height = max(360, 24 * len(lines))

    def export_month(self) -> None:
        month_id = self.current_month_id()
        if month_id is None:
            return
        events = self.app.db.list_events(month_id)
        members = self.app.db.list_members()
        path = self.app.exports_dir / f"month-{month_id}.csv"
        export_month_csv(events, members, self.app.settings, path)
        self.app.show_message("Exported", f"Month CSV saved to:\n{path}")

    def export_event(self) -> None:
        if self.selected_event is None:
            self.app.show_message("No event selected", "Tap an event first, then export it.")
            return
        members = self.app.db.list_members()
        safe_name = "".join(ch if ch.isalnum() else "-" for ch in self.selected_event.name).strip("-")
        path = self.app.exports_dir / f"{safe_name or 'event'}.csv"
        export_event_csv(self.selected_event, members, self.app.settings, path)
        self.app.show_message("Exported", f"Event CSV saved to:\n{path}")

    def new_month(self) -> None:
        month = self.app.db.start_new_month()
        self.refresh_months()
        self.app.show_message("New month", f"Started {month.label}. Previous month archived.")


class MembersScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(name="members", **kwargs)
        content = BoxLayout(orientation="vertical", padding=20, spacing=12, size_hint_y=None)
        content.add_widget(_button("< Back", lambda: self.go("home")))
        content.add_widget(_label("Member list", 40, bold=True))
        self.new_member_input = _input("New member name")
        content.add_widget(self.new_member_input)
        content.add_widget(_button("Add member", self.add_member))
        self.exempt_until_input = _input("Exempt until YYYY-MM-DD (optional)")
        content.add_widget(self.exempt_until_input)
        self.members_box = BoxLayout(orientation="vertical", spacing=10, size_hint_y=None)
        self.members_box.bind(minimum_height=self.members_box.setter("height"))
        content.add_widget(self.members_box)
        self.add_widget(_scroll(content))

    def on_pre_enter(self, *args):
        self.refresh()

    def refresh(self) -> None:
        self.members_box.clear_widgets()
        for member in self.app.db.list_members():
            status = []
            if not member.active:
                status.append("removed")
            if member.exempt:
                status.append("exempt" + (f" until {member.exempt_until.isoformat()}" if member.exempt_until else ""))
            label_text = member.name + (f" ({', '.join(status)})" if status else "")
            label_color = (0.92, 0.93, 0.96, 1)
            if not member.active:
                label_color = (0.55, 0.58, 0.65, 1)
            elif member.exempt:
                label_color = (0.48, 0.65, 0.88, 1)
            row = BoxLayout(orientation="vertical", spacing=8, size_hint_y=None, height=124)
            row.add_widget(_label(label_text, 36, color=label_color))
            buttons = BoxLayout(orientation="horizontal", spacing=10, size_hint_y=None, height=60)
            exempt_text = "Unexempt" if member.exempt else "Exempt"
            exempt_button = Button(text=exempt_text)
            exempt_button.bind(on_release=lambda *_ , m=member: self.toggle_exempt(m.name, not m.exempt))
            active_text = "Restore" if not member.active else "Kick/remove"
            active_button = Button(text=active_text)
            active_button.bind(on_release=lambda *_ , m=member: self.toggle_active(m.name, not m.active))
            buttons.add_widget(exempt_button)
            buttons.add_widget(active_button)
            row.add_widget(buttons)
            self.members_box.add_widget(row)

    def add_member(self) -> None:
        name = self.new_member_input.text.strip()
        if not name:
            return
        self.app.db.upsert_member(name)
        self.new_member_input.text = ""
        self.refresh()

    def toggle_exempt(self, name: str, exempt: bool) -> None:
        until = None
        if exempt and self.exempt_until_input.text.strip():
            try:
                until = date.fromisoformat(self.exempt_until_input.text.strip())
            except ValueError:
                self.app.show_message("Invalid date", "Use YYYY-MM-DD for exempt-until, or leave it blank.")
                return
        self.app.db.set_exempt(name, exempt, until)
        self.refresh()

    def toggle_active(self, name: str, active: bool) -> None:
        if active:
            self.app.db.restore_member(name)
        else:
            self.app.db.kick_member(name)
        self.refresh()


class SettingsScreen(BaseScreen):
    def __init__(self, **kwargs):
        super().__init__(name="settings", **kwargs)
        content = BoxLayout(orientation="vertical", padding=20, spacing=12, size_hint_y=None)
        content.add_widget(_button("< Back", lambda: self.go("home")))
        content.add_widget(_label("Settings", 40, bold=True))
        self.fields: dict[str, TextInput] = {}
        for key, label in (
            ("faction_name", "Faction name"),
            ("regular_feud_min", "Regular feud minimum"),
            ("flash_per_feud_min", "Flash per-feud minimum"),
            ("flash_weekend_total_min", "Flash weekend total minimum"),
            ("flash_min_participation", "Flash minimum participation"),
            ("faction_event_percent", "Faction event percent"),
            ("monthly_flag_percent", "Monthly flag percent"),
        ):
            content.add_widget(_label(label, 28))
            field = _input(label)
            self.fields[key] = field
            content.add_widget(field)
        content.add_widget(_button("Save settings", self.save_settings, 60))
        self.add_widget(_scroll(content))

    def on_pre_enter(self, *args):
        settings = self.app.settings
        values = {
            "faction_name": settings.faction_name,
            "regular_feud_min": str(settings.regular_feud_min),
            "flash_per_feud_min": str(settings.flash_per_feud_min),
            "flash_weekend_total_min": str(settings.flash_weekend_total_min),
            "flash_min_participation": str(settings.flash_min_participation),
            "faction_event_percent": str(settings.faction_event_percent),
            "monthly_flag_percent": str(settings.monthly_flag_percent),
        }
        for key, value in values.items():
            self.fields[key].text = value

    def save_settings(self) -> None:
        settings = Settings(
            faction_name=self.fields["faction_name"].text.strip() or "The Sworn Few",
            regular_feud_min=parse_int_input(self.fields["regular_feud_min"].text) or 150_000_000,
            flash_per_feud_min=parse_int_input(self.fields["flash_per_feud_min"].text) or 25_000_000,
            flash_weekend_total_min=parse_int_input(self.fields["flash_weekend_total_min"].text) or 100_000_000,
            flash_min_participation=parse_int_input(self.fields["flash_min_participation"].text) or 2,
            faction_event_percent=float(self.fields["faction_event_percent"].text or 1.0),
            monthly_flag_percent=float(self.fields["monthly_flag_percent"].text or 50.0),
        )
        self.app.settings = settings
        self.app.db.save_settings(settings)
        self.app.show_message("Saved", "Settings saved.")


class FactionTrackerAndroidApp(App):
    def build(self):
        self.title = "WWE Champions Faction Tracker"
        Window.clearcolor = (0.05, 0.06, 0.09, 1)
        data_dir = Path(self.user_data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        self.exports_dir = data_dir / "exports"
        self.exports_dir.mkdir(parents=True, exist_ok=True)
        self.db = Database(data_dir / "faction_tracker.db")
        self.settings: Settings = self.db.load_settings()
        self.current_weekend_id = f"Weekend of {date.today().isoformat()}"
        self._image_picker_callback = None
        self._image_picker_bound = False

        manager = ScreenManager()
        self.import_screen = ImportScreen()
        manager.add_widget(HomeScreen())
        manager.add_widget(InputChoiceScreen())
        manager.add_widget(FlashSlotsScreen())
        manager.add_widget(self.import_screen)
        manager.add_widget(PreviousScreen())
        manager.add_widget(MembersScreen())
        manager.add_widget(SettingsScreen())
        manager.current = "home"
        return manager

    def show_message(self, title: str, text: str) -> None:
        layout = BoxLayout(orientation="vertical", padding=18, spacing=12)
        layout.add_widget(Label(text=text, halign="left", valign="top"))
        popup = Popup(title=title, content=layout, size_hint=(0.92, 0.5))
        layout.add_widget(_button("OK", popup.dismiss))
        popup.open()

    def request_storage_permissions(self) -> None:
        try:
            from android.permissions import Permission, request_permissions

            request_permissions([Permission.READ_MEDIA_IMAGES, Permission.READ_EXTERNAL_STORAGE])
        except Exception:
            pass

    def open_system_image_picker(self, callback) -> bool:
        """Open Android's document picker for one image; callback gets a URI or None."""
        try:
            from android import activity
            from jnius import autoclass

            Intent = autoclass("android.content.Intent")
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
            intent.addCategory(Intent.CATEGORY_OPENABLE)
            intent.setType("image/*")
            intent.addFlags(
                Intent.FLAG_GRANT_READ_URI_PERMISSION
                | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION
            )
            if not self._image_picker_bound:
                activity.bind(on_activity_result=self._on_image_picker_result)
                self._image_picker_bound = True
            self._image_picker_callback = callback
            PythonActivity.mActivity.startActivityForResult(intent, 9917)
            return True
        except Exception:
            self._image_picker_callback = None
            return False

    def _on_image_picker_result(self, request_code, result_code, intent) -> None:
        if request_code != 9917:
            return
        callback = self._image_picker_callback
        self._image_picker_callback = None
        uri_text = None
        try:
            if result_code == -1 and intent is not None:  # Activity.RESULT_OK
                uri = intent.getData()
                if uri is not None:
                    try:
                        from jnius import autoclass

                        Intent = autoclass("android.content.Intent")
                        PythonActivity = autoclass("org.kivy.android.PythonActivity")
                        PythonActivity.mActivity.getContentResolver().takePersistableUriPermission(
                            uri, Intent.FLAG_GRANT_READ_URI_PERMISSION
                        )
                    except Exception:
                        pass
                    uri_text = str(uri.toString())
        except Exception:
            uri_text = None
        if callback is not None:
            Clock.schedule_once(lambda *_: callback(uri_text), 0)

    def screenshot_start_path(self) -> Path:
        candidates = [
            Path("/storage/emulated/0/Pictures/Screenshots"),
            Path("/storage/emulated/0/Pictures"),
            Path("/storage/emulated/0/Download"),
            Path.home(),
        ]
        for candidate in candidates:
            if candidate.exists():
                return candidate
        return Path(os.getcwd())


def main() -> None:
    FactionTrackerAndroidApp().run()


if __name__ == "__main__":
    main()
