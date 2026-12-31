#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Sadeem Gallery — معرض سديم
GTK 4 / Libadwaita chronological photo gallery, fast RAW/image viewer,
and calm GNOME/Adwaita 6-section vertical rail image editor.
"""

import concurrent.futures
import os
import shutil
import subprocess
import sys
import threading

import gi
from PIL import Image

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import canvas as canvas_mod
import editor
import i18n
import media

t = i18n.t
APP_ID = "org.sadeem.Gallery"
APP_VERSION = "1.0.6"


def _isolate_ltr(text: str) -> str:
    return f"\u2066{text}\u2069"


def _find_exec_binary(name):
    found = shutil.which(name)
    if found:
        return found
    repo_bin = os.path.normpath(os.path.join(APP_DIR, "..", "..", "..", "bin", name))
    sys_bin = os.path.join("/usr/bin", name)
    for candidate in (repo_bin, sys_bin):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def launch_video_player(video_path):
    """Launch dedicated video player (sadeem-video) or system default non-blockingly."""
    player_bin = _find_exec_binary("sadeem-video")
    if player_bin:
        try:
            subprocess.Popen([player_bin, video_path], start_new_session=True, close_fds=True)
            return True
        except Exception as e:
            sys.stderr.write(f"Failed to launch sadeem-video: {e}\n")

    try:
        uri = GLib.filename_to_uri(os.path.abspath(video_path), None)
        if Gio.AppInfo.launch_default_for_uri(uri, None):
            return True
    except Exception:
        pass

    xdg_bin = shutil.which("xdg-open")
    if xdg_bin:
        try:
            subprocess.Popen([xdg_bin, video_path], start_new_session=True, close_fds=True)
            return True
        except Exception as e:
            sys.stderr.write(f"Failed to open video with xdg-open: {e}\n")
    return False


def launch_video_editor(video_path):
    """Launches sadeem-video-editor non-blockingly for a given video file."""
    editor_bin = _find_exec_binary("sadeem-video-editor") or "sadeem-video-editor"
    try:
        subprocess.Popen([editor_bin, video_path], start_new_session=True, close_fds=True)
        return True
    except Exception as e:
        sys.stderr.write(f"Failed to launch video editor: {e}\n")
        return False


def resolve_local_path(target):
    """Resolve file:// URIs cleanly into absolute local filesystem paths."""
    if not target:
        return target
    s = str(target).strip()
    if s.startswith("file://"):
        try:
            p = Gio.File.new_for_uri(s).get_path()
            if p:
                return os.path.abspath(p)
        except Exception:
            pass
        from urllib.parse import urlparse, unquote
        parsed = urlparse(s)
        if parsed.scheme == "file" and parsed.path:
            return os.path.abspath(unquote(parsed.path))
    return s

MARKUP_COLORS = [
    ("#7a1c33", "Burgundy"),
    ("#0f4c5c", "Teal"),
    ("#ef4444", "Red"),
    ("#facc15", "Yellow"),
    ("#22c55e", "Green"),
    ("#ffffff", "White"),
    ("#111827", "Black"),
]

FORMAT_FILTER_OPTIONS = [
    ("all", "fmt_all", "fmt_short_all", ["view-grid-symbolic"]),
    ("video", "fmt_video", "fmt_short_video", ["video-x-generic-symbolic"]),
    ("jpeg", "fmt_jpeg", "fmt_short_jpeg", ["image-x-generic-symbolic"]),
    ("png", "fmt_png", "fmt_short_png", ["image-x-generic-symbolic"]),
    ("webp", "fmt_webp", "fmt_short_webp", ["image-x-generic-symbolic"]),
    ("heic_avif", "fmt_heic_avif", "fmt_short_heic_avif", ["camera-photo-symbolic"]),
    ("animated", "fmt_animated", "fmt_short_animated", ["media-playback-start-symbolic"]),
    ("raw", "fmt_raw", "fmt_short_raw", ["applications-photography-symbolic"]),
    ("vector", "fmt_vector", "fmt_short_vector", ["applications-graphics-symbolic"]),
    ("other", "fmt_other", "fmt_short_other", ["document-open-symbolic"]),
]

DIMENSION_FILTER_OPTIONS = [
    ("all", "dim_all", "dim_short_all", ["view-grid-symbolic"]),
    ("landscape", "dim_landscape", "dim_short_landscape", ["object-flip-horizontal-symbolic"]),
    ("portrait", "dim_portrait", "dim_short_portrait", ["object-flip-vertical-symbolic"]),
    ("square", "dim_square", "dim_short_square", ["view-grid-symbolic"]),
    ("ultrawide", "dim_ultrawide", "dim_short_ultrawide", ["view-fullscreen-symbolic"]),
    ("standard", "dim_standard", "dim_short_standard", ["zoom-fit-best-symbolic"]),
]

RESOLUTION_FILTER_OPTIONS = [
    ("all", "res_all", "res_short_all", ["view-grid-symbolic"]),
    ("low", "res_low", "res_short_low", ["image-x-generic-symbolic"]),
    ("hd", "res_hd", "res_short_hd", ["video-display-symbolic"]),
    ("fhd", "res_fhd", "res_short_fhd", ["zoom-fit-best-symbolic"]),
    ("2k", "res_2k", "res_short_2k", ["view-fullscreen-symbolic"]),
    ("4k", "res_4k", "res_short_4k", ["starred-symbolic"]),
]

SADEEM_CSS = """
.sadeem-canvas-bg {
    background-color: @view_bg_color;
}
.sadeem-btn {
    background-color: alpha(@window_fg_color, 0.08);
    background-image: none;
    color: @window_fg_color;
    border-radius: 8px;
    border: 1px solid @borders;
    min-height: 30px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 500;
}
.sadeem-btn:hover {
    background-color: alpha(@window_fg_color, 0.14);
}
.sadeem-btn:active {
    background-color: alpha(@window_fg_color, 0.20);
}
button.sadeem-btn-compact,
menubutton.sadeem-btn-compact > button {
    background-color: alpha(@window_fg_color, 0.08);
    background-image: none;
    color: @window_fg_color;
    border-radius: 8px;
    border: 1px solid @borders;
    min-height: 30px;
    padding: 3px 10px;
    font-size: 12px;
    font-weight: 500;
}
button.sadeem-btn-compact:hover,
menubutton.sadeem-btn-compact > button:hover {
    background-color: alpha(@window_fg_color, 0.14);
}
.sadeem-btn-active {
    background-color: @accent_bg_color;
    background-image: none;
    color: @accent_fg_color;
    border: 1px solid alpha(@accent_fg_color, 0.16);
}
.sadeem-btn-active:hover {
    background-color: alpha(@accent_bg_color, 0.88);
}
.sadeem-btn-active label, .sadeem-btn-active image {
    color: @accent_fg_color;
}
.sadeem-btn-danger {
    background-color: alpha(@window_fg_color, 0.08);
    background-image: none;
    color: @error_color;
    border-radius: 8px;
    border: 1px solid alpha(@error_color, 0.35);
    min-height: 30px;
    padding: 4px 10px;
    font-size: 12px;
}
.sadeem-btn-danger:hover {
    background-color: alpha(@error_color, 0.16);
}
.sadeem-sidebar-shell {
    background-color: @window_bg_color;
    border-left: 1px solid @borders;
    border-right: 1px solid @borders;
}
.sadeem-drawer {
    background-color: @window_bg_color;
}
.sadeem-rail {
    background-color: @headerbar_bg_color;
    border-left: 1px solid @borders;
    border-right: 1px solid @borders;
}
.rail-btn {
    background-color: transparent;
    background-image: none;
    color: alpha(@window_fg_color, 0.78);
    border: 1px solid transparent;
    border-radius: 8px;
    min-height: 50px;
    padding: 6px 4px;
    font-size: 11px;
    font-weight: 500;
}
.rail-btn:hover {
    background-color: alpha(@window_fg_color, 0.08);
    color: @window_fg_color;
}
.rail-btn-active {
    background-color: @accent_bg_color;
    background-image: none;
    color: @accent_fg_color;
    border: 1px solid alpha(@accent_fg_color, 0.16);
}
.rail-btn-active:hover {
    background-color: alpha(@accent_bg_color, 0.88);
}
.rail-btn-active label, .rail-btn-active image {
    color: @accent_fg_color;
}
.sadeem-scale trough {
    min-height: 4px;
    border-radius: 3px;
    background-color: alpha(@window_fg_color, 0.16);
}
.sadeem-scale highlight {
    background-color: @accent_bg_color;
    border-radius: 3px;
}
.sadeem-scale slider {
    min-width: 14px;
    min-height: 14px;
    border-radius: 9999px;
    background-color: @window_bg_color;
    border: 2px solid @accent_bg_color;
}
.swatch-dot {
    min-width: 22px;
    min-height: 22px;
    padding: 0;
    border-radius: 9999px;
    border: 2px solid @borders;
}
.swatch-dot-active {
    border: 2px solid @window_bg_color;
    box-shadow: 0 0 0 2px @accent_bg_color;
}
.date-section-title {
    font-size: 15px;
    font-weight: 700;
    margin-top: 6px;
    margin-bottom: 2px;
}
.date-count-lbl {
    background-color: alpha(@window_fg_color, 0.08);
    color: alpha(@window_fg_color, 0.78);
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 600;
}
.thumb-tile {
    padding: 0;
    border-radius: 10px;
    border: 1px solid @borders;
    background-color: @card_bg_color;
}
.thumb-tile:hover {
    border-color: @accent_bg_color;
}
.thumb-badge-raw, .thumb-badge-anim, .thumb-badge-video {
    background-color: rgba(0, 0, 0, 0.74);
    color: #ffffff;
    border: 1px solid rgba(255, 255, 255, 0.22);
    border-radius: 6px;
    padding: 2px 7px;
    font-size: 10px;
    font-weight: 700;
}
.thumb-badge-video {
    font-size: 11px;
    font-weight: 600;
}
.viewer-bottom-bar {
    background-color: @headerbar_bg_color;
    border-top: 1px solid @borders;
    padding: 6px 12px;
}
.zoom-group button {
    background-color: alpha(@window_fg_color, 0.08);
    background-image: none;
    color: @window_fg_color;
    border: 1px solid @borders;
    min-height: 28px;
    padding: 2px 8px;
    font-size: 12px;
}
.zoom-group button:hover {
    background-color: alpha(@window_fg_color, 0.14);
}
.zoom-readout-btn {
    min-width: 52px;
    font-weight: 600;
}
.save-menu-btn {
    border-radius: 6px;
    min-height: 30px;
    padding: 4px 10px;
    font-size: 12px;
}
.editor-drawer {
    background-color: @window_bg_color;
    border-left: 1px solid @borders;
    border-right: 1px solid @borders;
}
.drawer-section-title {
    font-size: 11px;
    font-weight: 700;
    color: alpha(@window_fg_color, 0.60);
    text-transform: uppercase;
    letter-spacing: 0.5px;
    margin-bottom: 4px;
}
.drawer-subtle-label {
    font-size: 11px;
    color: alpha(@window_fg_color, 0.65);
    font-weight: 600;
}
.info-key-lbl {
    font-size: 11px;
    color: alpha(@window_fg_color, 0.65);
}
.info-val-lbl {
    font-size: 12px;
    color: @window_fg_color;
}
.loading-chip {
    background-color: rgba(0, 0, 0, 0.76);
    color: #ffffff;
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 12px;
}
"""


def safe_icon(names, fallback="image-x-generic-symbolic"):
    display = Gdk.Display.get_default()
    if display:
        theme = Gtk.IconTheme.get_for_display(display)
        for name in names:
            if theme.has_icon(name):
                return name
    return fallback


class SadeemGalleryWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        self.set_title(t("app_title"))
        self.set_default_size(1200, 780)
        self.set_size_request(360, 480)

        self.settings = media.load_settings()

        # Gallery state
        self.all_gallery_items = []
        self.filter_format = "all"
        self.filter_dimensions = "all"
        self.filter_resolution = "all"
        self.search_query = ""
        self.thumb_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        self._scan_generation = 0

        # Viewer state
        self.viewer_items = []
        self.viewer_index = 0
        self.current_path = None
        self.current_is_raw = False
        self.current_exif = {}
        self.slideshow_timer = None
        self._load_generation = 0
        self._is_fullscreen = False
        self._pending_enter_edit = False

        # Editor state
        self.edit_mode = False
        self.active_rail_section = "crop"
        self.base_image = None
        self.preview_image = None
        self._preview_scale = 1.0
        self._preview_cache_src = None
        self._preview_cache_proxy = None
        self._preview_cache_scale = 1.0
        self.adjustments = editor.default_adjustments()
        self.strokes = []
        self.straighten_angle = 0.0
        self.history = editor.EditorHistory(max_steps=25)
        self._selected_markup_tool = "none"
        self._adj_debounce_id = None
        self._slider_undo_timer_id = None
        self._active_slider_key = None
        self._destroyed = False
        self._syncing_resize_spins = False
        self._syncing_adj_widgets = False

        self._build_ui()
        self._setup_shortcuts()
        self.connect("close-request", self._on_close_request)

    def _cleanup_before_close(self):
        self._destroyed = True
        if self._adj_debounce_id is not None:
            try:
                GLib.source_remove(self._adj_debounce_id)
            except Exception:
                pass
            self._adj_debounce_id = None
        if self._slider_undo_timer_id is not None:
            try:
                GLib.source_remove(self._slider_undo_timer_id)
            except Exception:
                pass
            self._slider_undo_timer_id = None
        self._stop_slideshow()
        self.canvas.stop_animation()
        self._preview_cache_src = None
        self._preview_cache_proxy = None
        self.thumb_pool.shutdown(wait=False, cancel_futures=True)

    def force_close_window(self):
        self._force_closing = True
        self._cleanup_before_close()
        self.destroy()

    def _discard_all_edits(self):
        self._reset_slider_undo_session()
        if self.history:
            self.history.clear()
        self.strokes = []
        self.adjustments = editor.default_adjustments()
        self._set_straighten_value(0.0)
        self._sync_adjustment_widgets()

    def _prompt_close_unsaved_edits(self):
        responses = [
            ("save", t("btn_save_copy"), Adw.ResponseAppearance.SUGGESTED),
            ("discard", t("btn_discard"), Adw.ResponseAppearance.DESTRUCTIVE),
            ("cancel", t("btn_cancel"), Adw.ResponseAppearance.DEFAULT),
        ]

        def _on_resp(rid):
            if rid == "discard":
                self._discard_all_edits()
                self._force_closing = True
                self.close()
            elif rid == "save":
                self._open_save_copy_dialog(close_after_save=True)

        self._present_alert(
            t("discard_title"),
            t("close_unsaved_body"),
            responses,
            _on_resp,
        )

    def _on_close_request(self, *_args):
        if self._has_edits() and not getattr(self, "_force_closing", False):
            self._prompt_close_unsaved_edits()
            return True
        self._cleanup_before_close()
        return False

    def _confirm_unsaved_then(self, on_continue):
        """Prompt user before discarding unsaved image edits on navigation, exit edit, or gallery return."""
        if not self._has_edits():
            on_continue()
            return

        def _on_resp(resp):
            if resp == "save":
                self._save_copy()
                if not self._has_edits():
                    on_continue()
            elif resp == "discard":
                self._reset_edits_state()
                on_continue()

        responses = [
            ("cancel", t("btn_cancel"), None),
            ("discard", t("btn_discard"), Adw.ResponseAppearance.DESTRUCTIVE),
            ("save", t("btn_save_copy"), Adw.ResponseAppearance.SUGGESTED),
        ]
        self._present_alert(
            t("discard_title"),
            t("close_unsaved_body"),
            responses,
            _on_resp,
        )

    def _reset_edits_state(self):
        """Discard in-memory unsaved edits cleanly."""
        if hasattr(self, "edits") and isinstance(self.edits, dict):
            self.edits = editor.default_edits()
        if hasattr(self, "strokes"):
            self.strokes = []
        if hasattr(self, "undo_stack"):
            self.undo_stack.clear()
        if hasattr(self, "redo_stack"):
            self.redo_stack.clear()
        self.base_dirty = False

    def _on_done_edit_clicked(self, *_args):
        self._confirm_unsaved_then(lambda: self._set_edit_mode(False))

    def _clear_box(self, box):
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    def _toast(self, msg):
        if getattr(self, "_destroyed", False):
            return
        self.toast_overlay.add_toast(Adw.Toast.new(msg))

    def _present_alert(self, heading, body, responses, on_response):
        if hasattr(Adw, "AlertDialog"):
            dlg = Adw.AlertDialog.new(heading, body)
            for rid, lbl, app_style in responses:
                dlg.add_response(rid, lbl)
                if app_style is not None:
                    dlg.set_response_appearance(rid, app_style)
            dlg.set_default_response(responses[0][0])
            dlg.set_close_response("cancel")
            dlg.connect("response", lambda _d, r: on_response(r))
            dlg.present(self)
        else:
            dlg = Adw.MessageDialog(transient_for=self, modal=True, heading=heading, body=body)
            for rid, lbl, app_style in responses:
                dlg.add_response(rid, lbl)
                if app_style is not None:
                    dlg.set_response_appearance(rid, app_style)
            dlg.set_default_response(responses[0][0])
            dlg.set_close_response("cancel")
            dlg.connect("response", lambda _d, r: on_response(r))
            dlg.present()

    # =========================================================================
    # ROOT STACK & KEYBOARD SHORTCUTS
    # =========================================================================
    def _build_ui(self):
        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        self.root_stack = Gtk.Stack()
        self.root_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.root_stack.set_transition_duration(160)
        self.toast_overlay.set_child(self.root_stack)

        self.gallery_page = self._build_gallery_view()
        self.viewer_page = self._build_viewer_and_editor_view()

        self.root_stack.add_named(self.gallery_page, "gallery")
        self.root_stack.add_named(self.viewer_page, "viewer")

    def _setup_shortcuts(self):
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

    def _is_any_popover_open(self):
        for attr in ("filter_popover", "more_popover", "exif_popover", "save_popover"):
            pop = getattr(self, attr, None)
            if pop is not None and pop.get_visible():
                return True
        return False

    def _is_text_or_control_focused(self):
        focus = self.get_focus()
        if focus is None:
            return False, False
        is_editable = (
            isinstance(focus, (Gtk.Editable, Gtk.Text, Gtk.Entry, Gtk.SearchEntry, Gtk.SpinButton))
            or focus.get_ancestor(Gtk.SpinButton) is not None
            or focus.get_ancestor(Gtk.Entry) is not None
        )
        is_scale = isinstance(focus, Gtk.Scale) or focus.get_ancestor(Gtk.Scale) is not None
        return is_editable, is_scale

    def _on_key_pressed(self, _ctrl, keyval, _keycode, state):
        if hasattr(self, "get_visible_dialog") and self.get_visible_dialog() is not None:
            return False
        if self._is_any_popover_open():
            return False

        ctrl_down = bool(state & Gdk.ModifierType.CONTROL_MASK)
        alt_down = bool(state & Gdk.ModifierType.ALT_MASK)
        super_down = bool(state & Gdk.ModifierType.SUPER_MASK)
        plain_no_mods = (not ctrl_down) and (not alt_down) and (not super_down)
        ctrl_only = ctrl_down and (not alt_down) and (not super_down)
        is_editable, is_scale = self._is_text_or_control_focused()

        if ctrl_only and keyval in (Gdk.KEY_q, Gdk.KEY_Q, Gdk.KEY_w, Gdk.KEY_W):
            self.close()
            return True

        cur_child = self.root_stack.get_visible_child_name()
        if cur_child == "gallery":
            if ctrl_only and keyval in (Gdk.KEY_f, Gdk.KEY_F):
                self.search_bar.set_search_mode(True)
                self.search_entry.grab_focus()
                return True
            if plain_no_mods and keyval == Gdk.KEY_Escape and self.search_bar.get_search_mode():
                self.search_entry.set_text("")
                self.search_bar.set_search_mode(False)
                return True
            return False

        if cur_child != "viewer":
            return False

        if plain_no_mods and keyval == Gdk.KEY_F11:
            self._toggle_fullscreen()
            return True

        if ctrl_only:
            if keyval in (Gdk.KEY_c, Gdk.KEY_C) and not is_editable:
                self._copy_current_to_clipboard()
                return True
            if self.edit_mode and keyval in (Gdk.KEY_s, Gdk.KEY_S):
                self._open_save_copy_dialog()
                return True
            if self.edit_mode and not is_editable and keyval in (Gdk.KEY_z, Gdk.KEY_Z):
                self._do_undo()
                return True
            if self.edit_mode and not is_editable and keyval in (Gdk.KEY_y, Gdk.KEY_Y):
                self._do_redo()
                return True
            if keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                self.canvas.zoom_by(1.2)
                return True
            if keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                self.canvas.zoom_by(1.0 / 1.2)
                return True
            if keyval in (Gdk.KEY_0, Gdk.KEY_KP_0):
                self.canvas.zoom_fit()
                return True
            if keyval in (Gdk.KEY_1, Gdk.KEY_KP_1):
                self.canvas.zoom_100()
                return True

        if not plain_no_mods:
            return False

        if not self.edit_mode:
            if is_editable or is_scale:
                return False
            focus = self.get_focus()
            if keyval == Gdk.KEY_space and isinstance(focus, (Gtk.Button, Gtk.ToggleButton, Gtk.MenuButton, Gtk.CheckButton)):
                return False
            if keyval in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
                self._confirm_trash_current()
                return True
            if keyval == Gdk.KEY_Right:
                self._navigate_viewer(-1 if i18n.is_rtl() else 1)
                return True
            if keyval == Gdk.KEY_Left:
                self._navigate_viewer(1 if i18n.is_rtl() else -1)
                return True
            if keyval in (Gdk.KEY_F5, Gdk.KEY_space):
                self._toggle_slideshow()
                return True
            if keyval == Gdk.KEY_Escape:
                if self._is_fullscreen:
                    self._toggle_fullscreen()
                elif self.slideshow_timer is not None:
                    self._stop_slideshow()
                else:
                    self.open_gallery_mode()
                return True
        else:
            if keyval == Gdk.KEY_Escape:
                self._handle_escape_in_editor()
                return True
        return False

    def _has_edits(self):
        return (
            bool(self.history and self.history.can_undo())
            or bool(self.strokes)
            or abs(self.straighten_angle) >= 0.05
            or self.adjustments != editor.default_adjustments()
        )

    def _handle_escape_in_editor(self):
        has_changes = self._has_edits()
        if has_changes:
            responses = [
                ("discard", t("btn_discard"), Adw.ResponseAppearance.DESTRUCTIVE),
                ("cancel", t("btn_cancel"), Adw.ResponseAppearance.DEFAULT),
            ]

            def _on_resp(rid):
                if rid == "discard":
                    self._reset_slider_undo_session()
                    if self.history:
                        self.history.clear()
                    self.strokes = []
                    self.adjustments = editor.default_adjustments()
                    self._set_straighten_value(0.0)
                    self._sync_adjustment_widgets()
                    if getattr(self, "opened_in_edit_mode", False):
                        self.close()
                    else:
                        self._set_edit_mode(False)

            self._present_alert(
                t("discard_title"),
                t("discard_body"),
                responses,
                _on_resp,
            )
        else:
            if getattr(self, "opened_in_edit_mode", False):
                self.close()
            else:
                self._set_edit_mode(False)

    # =========================================================================
    # MODE 1: CHRONOLOGICAL GALLERY
    # =========================================================================
    def _build_gallery_view(self):
        tv = Adw.ToolbarView()

        hb = Adw.HeaderBar()
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ico = Gtk.Image.new_from_icon_name("sadeem-gallery")
        ico.set_pixel_size(20)
        title_box.append(ico)
        lbl_t = Gtk.Label(label=t("app_title"))
        lbl_t.add_css_class("heading")
        title_box.append(lbl_t)
        hb.set_title_widget(title_box)

        # Start side: Unified Filter MenuButton + Search ToggleButton
        self.btn_filter_menu = Gtk.MenuButton()
        self.btn_filter_menu.set_icon_name(safe_icon(["funnel-symbolic", "view-sort-descending-symbolic", "view-more-symbolic"]))
        self.btn_filter_menu.set_tooltip_text(t("btn_filter"))
        self.filter_popover, self.fmt_item_btns, self.dim_item_btns, self.res_item_btns, self.btn_pop_reset_filters = (
            self._build_unified_filter_popover()
        )
        self.btn_filter_menu.set_popover(self.filter_popover)
        hb.pack_start(self.btn_filter_menu)

        self.btn_search_toggle = Gtk.ToggleButton()
        self.btn_search_toggle.set_icon_name(safe_icon(["edit-find-symbolic", "system-search-symbolic"]))
        self.btn_search_toggle.set_tooltip_text(t("btn_search"))
        hb.pack_start(self.btn_search_toggle)

        # End side: Primary Menu + Manage Folders + Refresh (standard Libadwaita header icon buttons)
        menu_model = Gio.Menu()
        menu_model.append(t("menu_shortcuts"), "app.shortcuts")
        menu_model.append(t("menu_about"), "app.about")
        menu_model.append(t("menu_quit"), "app.quit")
        btn_menu = Gtk.MenuButton()
        btn_menu.set_icon_name(safe_icon(["open-menu-symbolic", "view-more-symbolic"]))
        btn_menu.set_menu_model(menu_model)
        hb.pack_end(btn_menu)

        btn_folders = Gtk.Button()
        btn_folders.set_icon_name(safe_icon(["folder-open-symbolic", "folder-symbolic"]))
        btn_folders.set_tooltip_text(t("btn_folders"))
        btn_folders.connect("clicked", lambda _b: self._open_folders_dialog())
        hb.pack_end(btn_folders)

        btn_ref = Gtk.Button()
        btn_ref.set_icon_name(safe_icon(["view-refresh-symbolic"]))
        btn_ref.set_tooltip_text(t("btn_refresh"))
        btn_ref.connect("clicked", lambda _b: self.refresh_gallery())
        hb.pack_end(btn_ref)

        tv.add_top_bar(hb)

        # Collapsible SearchBar beneath HeaderBar
        self.search_bar = Gtk.SearchBar()
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text(t("search_placeholder"))
        self.search_entry.set_size_request(180, -1)
        self.search_bar.set_child(self.search_entry)
        self.search_bar.connect_entry(self.search_entry)
        self.search_bar.set_show_close_button(True)
        self.btn_search_toggle.bind_property(
            "active",
            self.search_bar,
            "search-mode-enabled",
            GObject.BindingFlags.BIDIRECTIONAL,
        )
        self.search_entry.connect("search-changed", self._on_search_changed)
        tv.add_top_bar(self.search_bar)

        self.gallery_stack = Gtk.Stack()
        self.gallery_stack.set_vexpand(True)
        tv.set_content(self.gallery_stack)

        # Loading page
        load_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        load_box.set_valign(Gtk.Align.CENTER)
        load_box.set_halign(Gtk.Align.CENTER)
        self.gallery_spinner = Gtk.Spinner()
        self.gallery_spinner.set_size_request(36, 36)
        self.gallery_spinner.set_spinning(False)
        load_box.append(self.gallery_spinner)
        l_lbl = Gtk.Label(label=t("gallery_scanning"))
        l_lbl.add_css_class("dim-label")
        load_box.append(l_lbl)
        self.gallery_stack.add_named(load_box, "loading")

        # Empty state (distinguishes empty library vs empty search/filter)
        empty_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        empty_box.set_valign(Gtk.Align.CENTER)
        empty_box.set_halign(Gtk.Align.CENTER)
        e_ico = Gtk.Image.new_from_icon_name("sadeem-gallery")
        e_ico.set_pixel_size(64)
        empty_box.append(e_ico)
        self.lbl_empty_title = Gtk.Label(label=t("gallery_no_photos_title"))
        self.lbl_empty_title.add_css_class("title-3")
        empty_box.append(self.lbl_empty_title)
        self.lbl_empty_desc = Gtk.Label(label=t("gallery_no_photos_desc"))
        self.lbl_empty_desc.add_css_class("dim-label")
        self.lbl_empty_desc.set_wrap(True)
        self.lbl_empty_desc.set_justify(Gtk.Justification.CENTER)
        empty_box.append(self.lbl_empty_desc)
        self.btn_empty_folders = Gtk.Button(label=t("btn_folders"))
        self.btn_empty_folders.add_css_class("suggested-action")
        self.btn_empty_folders.add_css_class("pill")
        self.btn_empty_folders.connect("clicked", lambda _b: self._open_folders_dialog())
        empty_box.append(self.btn_empty_folders)
        self.btn_empty_reset = Gtk.Button(label=t("filter_clear_tooltip"))
        self.btn_empty_reset.add_css_class("pill")
        self.btn_empty_reset.set_visible(False)
        self.btn_empty_reset.connect("clicked", lambda _b: self._reset_all_filters())
        empty_box.append(self.btn_empty_reset)
        self.gallery_stack.add_named(empty_box, "empty")

        # Timeline scroll area
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_vexpand(True)
        scroll.set_hexpand(True)
        self.timeline_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.timeline_box.set_margin_top(14)
        self.timeline_box.set_margin_bottom(24)
        self.timeline_box.set_margin_start(18)
        self.timeline_box.set_margin_end(18)
        scroll.set_child(self.timeline_box)
        self.gallery_stack.add_named(scroll, "timeline")

        self._update_filter_styles()
        return tv

    def open_gallery_mode(self):
        if self._has_edits():
            self._confirm_unsaved_then(self._open_gallery_mode_confirmed)
            return
        self._open_gallery_mode_confirmed()

    def _open_gallery_mode_confirmed(self):
        self._stop_slideshow()
        self.canvas.stop_animation()
        self._set_edit_mode(False)
        if getattr(self, "_is_fullscreen", False):
            self.unfullscreen()
            self._is_fullscreen = False
        self.root_stack.set_visible_child_name("gallery")
        if not self.all_gallery_items:
            self.refresh_gallery()

    def _build_unified_filter_popover(self):
        popover = Gtk.Popover()
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_height(True)
        scroll.set_max_content_height(460)
        scroll.set_size_request(280, -1)

        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        pop_box.set_margin_top(10)
        pop_box.set_margin_bottom(10)
        pop_box.set_margin_start(10)
        pop_box.set_margin_end(10)
        scroll.set_child(pop_box)
        popover.set_child(scroll)

        def _add_section(title_key, options, on_select):
            hdr = Gtk.Label(label=t(title_key))
            hdr.add_css_class("drawer-section-title")
            hdr.set_halign(Gtk.Align.START)
            pop_box.append(hdr)

            flow = Gtk.FlowBox()
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_homogeneous(False)
            flow.set_column_spacing(4)
            flow.set_row_spacing(4)
            flow.set_min_children_per_line(2)
            flow.set_max_children_per_line(3)
            pop_box.append(flow)

            btns = {}
            for fid, fkey, fshort, _icons in options:
                cb = Gtk.Button(label=t(fshort if fshort else fkey))
                cb.set_tooltip_text(t(fkey))
                cb.add_css_class("flat")
                cb.add_css_class("save-menu-btn")
                cb.connect("clicked", lambda _b, val=fid: on_select(val))
                flow.append(cb)
                btns[fid] = cb
            return btns

        fmt_btns = _add_section("filter_fmt_prefix", FORMAT_FILTER_OPTIONS, self._on_format_filter_selected)
        pop_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        dim_btns = _add_section("filter_dim_prefix", DIMENSION_FILTER_OPTIONS, self._on_dimension_filter_selected)
        pop_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        res_btns = _add_section("filter_res_prefix", RESOLUTION_FILTER_OPTIONS, self._on_resolution_filter_selected)
        pop_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        btn_reset = Gtk.Button(label=t("filter_clear_tooltip"))
        btn_reset.add_css_class("flat")
        btn_reset.set_sensitive(False)

        def _do_reset(_b):
            popover.popdown()
            self._reset_all_filters()

        btn_reset.connect("clicked", _do_reset)
        pop_box.append(btn_reset)
        return popover, fmt_btns, dim_btns, res_btns, btn_reset

    def _on_search_changed(self, entry):
        self.search_query = entry.get_text().strip().lower()
        self._render_gallery_timeline()

    def _on_format_filter_selected(self, fmt_id):
        self.filter_format = fmt_id
        self._update_filter_styles()
        self._render_gallery_timeline()

    def _on_dimension_filter_selected(self, dim_id):
        self.filter_dimensions = dim_id
        self._update_filter_styles()
        self._render_gallery_timeline()

    def _on_resolution_filter_selected(self, res_id):
        self.filter_resolution = res_id
        self._update_filter_styles()
        self._render_gallery_timeline()

    def _reset_all_filters(self):
        self.filter_format = "all"
        self.filter_dimensions = "all"
        self.filter_resolution = "all"
        if hasattr(self, "search_entry") and self.search_entry.get_text():
            self.search_entry.set_text("")
        self.search_query = ""
        self._update_filter_styles()
        self._render_gallery_timeline()

    def _update_filter_styles(self):
        def _apply_group(btns, active_id):
            for fid, btn in btns.items():
                if fid == active_id:
                    btn.remove_css_class("flat")
                    btn.add_css_class("sadeem-btn-active")
                else:
                    btn.remove_css_class("sadeem-btn-active")
                    btn.add_css_class("flat")

        _apply_group(self.fmt_item_btns, self.filter_format)
        _apply_group(self.dim_item_btns, self.filter_dimensions)
        _apply_group(self.res_item_btns, self.filter_resolution)

        has_active_filter = (
            self.filter_format != "all"
            or self.filter_dimensions != "all"
            or self.filter_resolution != "all"
        )
        if has_active_filter:
            self.btn_filter_menu.add_css_class("accent")
        else:
            self.btn_filter_menu.remove_css_class("accent")
        if hasattr(self, "btn_pop_reset_filters"):
            self.btn_pop_reset_filters.set_sensitive(has_active_filter)
        if hasattr(self, "btn_empty_reset"):
            self.btn_empty_reset.set_visible(has_active_filter or bool(self.search_query))

    def refresh_gallery(self):
        self._scan_generation += 1
        gen = self._scan_generation
        self.gallery_spinner.set_spinning(True)
        self.gallery_stack.set_visible_child_name("loading")
        dirs = media.get_scan_directories(self.settings)

        def _worker():
            items = []
            try:
                items = media.scan_directories(dirs)
            except Exception:
                items = []
            finally:
                GLib.idle_add(self._on_gallery_scanned, gen, items)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_gallery_scanned(self, gen, items):
        if getattr(self, "_destroyed", False) or gen != self._scan_generation:
            return False
        self.gallery_spinner.set_spinning(False)
        self.all_gallery_items = items or []
        self._render_gallery_timeline()
        return False

    def _get_filtered_items(self):
        q = getattr(self, "search_query", "")
        return [
            it for it in self.all_gallery_items
            if media.matches_filters(
                it,
                self.filter_format,
                self.filter_dimensions,
                self.filter_resolution
            ) and (not q or q in it.get("name", "").lower())
        ]

    def _render_gallery_timeline(self):
        self._clear_box(self.timeline_box)
        self.gallery_spinner.set_spinning(False)
        self._update_filter_styles()
        filtered = self._get_filtered_items()
        if not filtered:
            has_any = bool(self.all_gallery_items)
            if hasattr(self, "lbl_empty_title"):
                self.lbl_empty_title.set_text(
                    t("gallery_empty_title") if has_any else t("gallery_no_photos_title")
                )
            if hasattr(self, "lbl_empty_desc"):
                self.lbl_empty_desc.set_text(
                    t("gallery_empty_desc") if has_any else t("gallery_no_photos_desc")
                )
            if hasattr(self, "btn_empty_folders"):
                self.btn_empty_folders.set_visible(not has_any)
            if hasattr(self, "btn_empty_reset"):
                self.btn_empty_reset.set_visible(has_any)
            self.gallery_stack.set_visible_child_name("empty")
            return

        groups = media.group_items_by_date(filtered)
        gen = self._scan_generation

        for label, group_items in groups:
            sec = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.timeline_box.append(sec)

            hdr_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            lbl = Gtk.Label(label=label)
            lbl.add_css_class("date-section-title")
            lbl.set_halign(Gtk.Align.START)
            hdr_row.append(lbl)

            cnt = Gtk.Label(label=i18n.format_item_count(len(group_items)))
            cnt.add_css_class("date-count-lbl")
            cnt.set_valign(Gtk.Align.CENTER)
            hdr_row.append(cnt)
            sec.append(hdr_row)

            flow = Gtk.FlowBox()
            flow.set_selection_mode(Gtk.SelectionMode.NONE)
            flow.set_homogeneous(True)
            flow.set_halign(Gtk.Align.FILL)
            flow.set_column_spacing(12)
            flow.set_row_spacing(12)
            flow.set_min_children_per_line(2)
            flow.set_max_children_per_line(7)
            sec.append(flow)

            for item in group_items:
                tile, pic_widget = self._build_thumb_tile(item, filtered)
                flow.append(tile)
                self._schedule_thumbnail(gen, item, pic_widget)

        self.gallery_stack.set_visible_child_name("timeline")

    def _build_thumb_tile(self, item, context_list):
        TILE_SIZE = 184

        btn = Gtk.Button()
        btn.add_css_class("thumb-tile")
        btn.set_size_request(TILE_SIZE, TILE_SIZE)
        btn.set_hexpand(True)
        btn.set_vexpand(False)
        btn.set_halign(Gtk.Align.FILL)
        btn.set_valign(Gtk.Align.CENTER)
        btn.set_overflow(Gtk.Overflow.HIDDEN)
        btn.set_tooltip_text(item["name"])

        ov = Gtk.Overlay()
        ov.set_size_request(TILE_SIZE, TILE_SIZE)
        ov.set_hexpand(True)
        ov.set_vexpand(False)
        ov.set_overflow(Gtk.Overflow.HIDDEN)
        btn.set_child(ov)

        pic = Gtk.Picture()
        pic.set_size_request(TILE_SIZE, TILE_SIZE)
        pic.set_content_fit(Gtk.ContentFit.COVER)
        pic.set_can_shrink(True)
        ov.set_child(pic)

        if item.get("is_video"):
            v_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            v_box.add_css_class("thumb-badge-video")
            v_box.set_halign(Gtk.Align.END)
            v_box.set_valign(Gtk.Align.END)
            v_box.set_margin_bottom(6)
            v_box.set_margin_end(6)
            ico = Gtk.Image.new_from_icon_name(safe_icon(["media-playback-start-symbolic"]))
            ico.set_pixel_size(11)
            v_box.append(ico)
            v_lbl = Gtk.Label(label=item.get("duration_str", "00:00"))
            v_box.append(v_lbl)
            ov.add_overlay(v_box)
        elif item.get("is_raw"):
            b = Gtk.Label(label=item["ext"].lstrip(".").upper())
            b.add_css_class("thumb-badge-raw")
            b.set_halign(Gtk.Align.END)
            b.set_valign(Gtk.Align.START)
            b.set_margin_top(6)
            b.set_margin_end(6)
            ov.add_overlay(b)
        elif item.get("is_animated"):
            b = Gtk.Label(label="GIF" if item["ext"] == ".gif" else "ANIM")
            b.add_css_class("thumb-badge-anim")
            b.set_halign(Gtk.Align.END)
            b.set_valign(Gtk.Align.START)
            b.set_margin_top(6)
            b.set_margin_end(6)
            ov.add_overlay(b)

        btn.connect("clicked", lambda _b, it=item, lst=context_list: self.open_viewer_from_gallery(it, lst))
        return btn, pic

    def _schedule_thumbnail(self, gen, item, pic_widget):
        def _worker():
            if gen != self._scan_generation:
                return
            thumb_path = media.get_or_create_thumbnail(item)
            if thumb_path and gen == self._scan_generation:
                def _apply():
                    if not getattr(self, "_destroyed", False) and gen == self._scan_generation and pic_widget.get_parent() is not None:
                        pic_widget.set_filename(thumb_path)
                    return False
                GLib.idle_add(_apply)

        try:
            self.thumb_pool.submit(_worker)
        except Exception:
            pass

    def _open_folders_dialog(self):
        """Manage scanned gallery folders using a clean Libadwaita dialog."""
        if getattr(self, "_folders_dialog_open", False):
            return
        if hasattr(self, "get_visible_dialog") and self.get_visible_dialog() is not None:
            return
        self._folders_dialog_open = True

        toolbar = Adw.ToolbarView()
        hbar = Adw.HeaderBar()
        toolbar.add_top_bar(hbar)

        btn_add = Gtk.Button()
        ab_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ab_box.append(Gtk.Image.new_from_icon_name(safe_icon(["folder-new-symbolic", "list-add-symbolic"])))
        ab_box.append(Gtk.Label(label=t("folders_add")))
        btn_add.set_child(ab_box)
        btn_add.add_css_class("suggested-action")
        hbar.pack_start(btn_add)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_propagate_natural_height(False)

        pref_page = Adw.PreferencesPage()
        grp = Adw.PreferencesGroup()
        grp.set_title(t("folders_title"))
        grp.set_description(t("folders_desc"))
        pref_page.add(grp)
        scrolled.set_child(pref_page)
        toolbar.set_content(scrolled)

        if hasattr(Adw, "Dialog"):
            dlg = Adw.Dialog()
            dlg.set_title(t("folders_title"))
            dlg.set_content_width(480)
            dlg.set_content_height(380)
            use_adw_dialog = True
        else:
            dlg = Adw.Window(
                transient_for=self,
                modal=True,
                title=t("folders_title"),
                default_width=480,
                default_height=380,
            )
            use_adw_dialog = False

        folder_rows = []
        primary_dir = os.path.abspath(media.get_default_pictures_dir())

        def _populate():
            for r in folder_rows:
                try:
                    grp.remove(r)
                except Exception:
                    pass
            folder_rows.clear()

            dirs = media.get_scan_directories(self.settings)
            for d in dirs:
                ad = os.path.abspath(d)
                row = Adw.ActionRow()
                row.set_use_markup(False)
                row.set_title(os.path.basename(ad) or ad)
                row.set_subtitle(ad)
                row.add_prefix(Gtk.Image.new_from_icon_name(safe_icon(["folder-symbolic"])))
                if ad == primary_dir:
                    lbl_p = Gtk.Label(label=t("folders_primary"))
                    lbl_p.add_css_class("dim-label")
                    lbl_p.set_valign(Gtk.Align.CENTER)
                    row.add_suffix(lbl_p)
                else:
                    btn_rm = Gtk.Button()
                    btn_rm.set_icon_name(safe_icon(["user-trash-symbolic", "list-remove-symbolic"]))
                    btn_rm.set_tooltip_text(t("folders_remove_tip"))
                    btn_rm.add_css_class("flat")
                    btn_rm.set_valign(Gtk.Align.CENTER)

                    def _rm(_b, target=ad):
                        extras = [
                            x for x in self.settings.get("extra_folders", [])
                            if os.path.abspath(x) != target
                        ]
                        self.settings["extra_folders"] = extras
                        media.save_settings(self.settings)
                        _populate()
                        self.refresh_gallery()

                    btn_rm.connect("clicked", _rm)
                    row.add_suffix(btn_rm)

                grp.add(row)
                folder_rows.append(row)

        def _add_folder(_b):
            fd = Gtk.FileDialog()
            fd.set_title(t("folders_add"))

            def _picked(dialog, res):
                try:
                    gfile = dialog.select_folder_finish(res)
                    if gfile:
                        path = gfile.get_path()
                        if path and os.path.isdir(path):
                            extras = list(self.settings.get("extra_folders", []))
                            ap = os.path.abspath(path)
                            if ap not in [os.path.abspath(x) for x in extras] and ap != primary_dir:
                                extras.append(ap)
                                self.settings["extra_folders"] = extras
                                media.save_settings(self.settings)
                                _populate()
                                self.refresh_gallery()
                except GLib.Error:
                    pass

            fd.select_folder(self, None, _picked)

        btn_add.connect("clicked", _add_folder)
        _populate()

        if use_adw_dialog:
            def _on_folders_closed(*_a):
                self._folders_dialog_open = False
            dlg.connect("closed", _on_folders_closed)
            dlg.set_child(toolbar)
            dlg.present(self)
        else:
            def _on_folders_win_close(*_a):
                self._folders_dialog_open = False
                return False
            dlg.connect("close-request", _on_folders_win_close)
            dlg.set_content(toolbar)
            dlg.present()

    # =========================================================================
    # MODE 2 & 3: FAST VIEWER + CALM 6-RAIL INTEGRATED EDITOR
    # =========================================================================
    def _build_viewer_and_editor_view(self):
        tv = Adw.ToolbarView()

        # --- Unified HeaderBar with clean Viewer vs Edit state switching ---
        hb = Adw.HeaderBar()

        # START SIDE: Viewer controls
        self.btn_back_gallery = Gtk.Button()
        bb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bb.append(Gtk.Image.new_from_icon_name(safe_icon(["view-grid-symbolic", "go-previous-symbolic"])))
        bb.append(Gtk.Label(label=t("btn_back_gallery")))
        self.btn_back_gallery.set_child(bb)
        self.btn_back_gallery.add_css_class("sadeem-btn-compact")
        self.btn_back_gallery.connect("clicked", lambda _b: self.open_gallery_mode())
        hb.pack_start(self.btn_back_gallery)

        self.nav_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.nav_box.add_css_class("linked")
        self.btn_prev_img = Gtk.Button()
        self.btn_prev_img.set_icon_name(safe_icon(["go-previous-symbolic"]))
        self.btn_prev_img.set_tooltip_text(t("btn_prev_img"))
        self.btn_prev_img.connect("clicked", lambda _b: self._navigate_viewer(-1))
        self.nav_box.append(self.btn_prev_img)

        self.btn_next_img = Gtk.Button()
        self.btn_next_img.set_icon_name(safe_icon(["go-next-symbolic"]))
        self.btn_next_img.set_tooltip_text(t("btn_next_img"))
        self.btn_next_img.connect("clicked", lambda _b: self._navigate_viewer(1))
        self.nav_box.append(self.btn_next_img)
        hb.pack_start(self.nav_box)

        # START SIDE: Edit-mode controls (hidden in viewer mode)
        self.edit_start_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.edit_start_box.set_visible(False)

        self.btn_done_edit = Gtk.Button(label=t("btn_done_edit"))
        self.btn_done_edit.add_css_class("sadeem-btn-compact")
        self.btn_done_edit.connect("clicked", self._on_done_edit_clicked)
        self.edit_start_box.append(self.btn_done_edit)

        ur_linked = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        ur_linked.add_css_class("linked")
        self.btn_undo = Gtk.Button()
        self.btn_undo.set_icon_name(safe_icon(["edit-undo-symbolic"]))
        self.btn_undo.set_tooltip_text(t("btn_undo"))
        self.btn_undo.connect("clicked", lambda _b: self._do_undo())
        ur_linked.append(self.btn_undo)

        self.btn_redo = Gtk.Button()
        self.btn_redo.set_icon_name(safe_icon(["edit-redo-symbolic"]))
        self.btn_redo.set_tooltip_text(t("btn_redo"))
        self.btn_redo.connect("clicked", lambda _b: self._do_redo())
        ur_linked.append(self.btn_redo)
        self.edit_start_box.append(ur_linked)
        hb.pack_start(self.edit_start_box)

        # CENTER: WindowTitle (filename + properly oriented Arabic counter)
        self.viewer_title = Adw.WindowTitle()
        self.viewer_title.set_title(t("app_title"))
        hb.set_title_widget(self.viewer_title)

        # END SIDE: Edit-mode single "Save Changes" MenuButton + Popover
        self.btn_save_menu = Gtk.MenuButton()
        sm_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        sm_box.append(Gtk.Image.new_from_icon_name(safe_icon(["document-save-symbolic"])))
        sm_box.append(Gtk.Label(label=t("btn_save_changes")))
        self.btn_save_menu.set_child(sm_box)
        self.btn_save_menu.add_css_class("sadeem-btn-compact")
        self.btn_save_menu.set_visible(False)

        self.save_popover = Gtk.Popover()
        sp_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        sp_box.set_margin_top(6)
        sp_box.set_margin_bottom(6)
        sp_box.set_margin_start(6)
        sp_box.set_margin_end(6)
        self.save_popover.set_child(sp_box)

        for label_key, icon_names, cb, danger in (
            ("btn_save_copy", ["document-save-as-symbolic", "document-save-symbolic"], self._open_save_copy_dialog, False),
            ("btn_overwrite", ["document-save-symbolic"], self._confirm_overwrite_original, True),
            ("btn_copy_clip", ["edit-copy-symbolic"], self._copy_current_to_clipboard, False),
        ):
            mb = Gtk.Button()
            mb.add_css_class("flat")
            mb.add_css_class("save-menu-btn")
            if danger:
                mb.add_css_class("destructive-action")
            r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            r.append(Gtk.Image.new_from_icon_name(safe_icon(icon_names)))
            lbl = Gtk.Label(label=t(label_key))
            lbl.set_halign(Gtk.Align.START)
            r.append(lbl)
            mb.set_child(r)

            def _run(_b, func=cb):
                self.save_popover.popdown()
                func()

            mb.connect("clicked", _run)
            sp_box.append(mb)

        self.btn_save_menu.set_popover(self.save_popover)
        hb.pack_end(self.btn_save_menu)

        # END SIDE: Viewer primary controls + "More" menu
        self.viewer_end_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self.btn_edit_toggle = Gtk.Button(label=t("btn_edit"))
        self.btn_edit_toggle.add_css_class("sadeem-btn-compact")
        self.btn_edit_toggle.connect("clicked", lambda _b: self._on_edit_toggle_clicked())
        self.viewer_end_box.append(self.btn_edit_toggle)

        self.btn_exif = Gtk.MenuButton()
        self.btn_exif.set_icon_name(safe_icon(["info-outline-symbolic", "dialog-information-symbolic"]))
        self.btn_exif.set_tooltip_text(t("btn_exif"))
        self.exif_popover = Gtk.Popover()
        self.exif_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.exif_box.set_margin_top(10)
        self.exif_box.set_margin_bottom(10)
        self.exif_box.set_margin_start(12)
        self.exif_box.set_margin_end(12)
        self.exif_box.set_size_request(280, -1)
        self.exif_popover.set_child(self.exif_box)
        self.btn_exif.set_popover(self.exif_popover)
        self.viewer_end_box.append(self.btn_exif)

        self.btn_fullscreen = Gtk.Button()
        self.btn_fullscreen.set_icon_name(safe_icon(["view-fullscreen-symbolic"]))
        self.btn_fullscreen.set_tooltip_text(t("btn_fullscreen"))
        self.btn_fullscreen.connect("clicked", lambda _b: self._toggle_fullscreen())
        self.viewer_end_box.append(self.btn_fullscreen)

        self.btn_more_menu = Gtk.MenuButton()
        self.btn_more_menu.set_icon_name(safe_icon(["view-more-symbolic"]))
        self.btn_more_menu.set_tooltip_text(t("btn_more"))
        self.more_popover = Gtk.Popover()
        mp_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        mp_box.set_margin_top(6)
        mp_box.set_margin_bottom(6)
        mp_box.set_margin_start(6)
        mp_box.set_margin_end(6)
        mp_box.set_size_request(220, -1)
        self.more_popover.set_child(mp_box)

        def _add_more_item(label_text, icon_names, cb, destructive=False):
            mb = Gtk.Button()
            mb.add_css_class("flat")
            mb.add_css_class("save-menu-btn")
            if destructive:
                mb.add_css_class("destructive-action")
            r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            ico = Gtk.Image.new_from_icon_name(safe_icon(icon_names))
            r.append(ico)
            lbl = Gtk.Label(label=label_text)
            lbl.set_halign(Gtk.Align.START)
            r.append(lbl)
            mb.set_child(r)

            def _run(_b, func=cb):
                self.more_popover.popdown()
                func()

            mb.connect("clicked", _run)
            mp_box.append(mb)
            return mb, ico, lbl

        _add_more_item(t("btn_copy_clip"), ["edit-copy-symbolic"], self._copy_current_to_clipboard)
        self.btn_slideshow_menu, self.ico_slideshow_menu, self.lbl_slideshow_menu = _add_more_item(
            t("btn_slideshow"), ["media-playback-start-symbolic"], self._toggle_slideshow
        )
        _add_more_item(t("btn_wallpaper"), ["preferences-desktop-wallpaper-symbolic", "video-display-symbolic"], self._set_as_wallpaper)
        _add_more_item(t("btn_show_files"), ["folder-open-symbolic", "folder-symbolic"], self._show_in_file_manager)
        mp_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        _add_more_item(t("btn_move_trash"), ["user-trash-symbolic"], self._confirm_trash_current, destructive=True)

        self.btn_more_menu.set_popover(self.more_popover)
        self.viewer_end_box.append(self.btn_more_menu)

        hb.pack_end(self.viewer_end_box)
        tv.add_top_bar(hb)

        # --- Main Workspace: Full Canvas + Slim Sidebar (298px) ---
        main_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        main_row.set_vexpand(True)
        main_row.set_hexpand(True)
        tv.set_content(main_row)

        canvas_overlay = Gtk.Overlay()
        canvas_overlay.set_hexpand(True)
        canvas_overlay.set_vexpand(True)
        canvas_overlay.add_css_class("sadeem-canvas-bg")
        main_row.append(canvas_overlay)

        self.canvas = canvas_mod.ImageCanvas(
            on_zoom_changed=self._on_canvas_zoom_changed,
            on_stroke_finished=self._on_canvas_stroke_finished,
            on_text_click=self._on_canvas_text_click,
        )
        canvas_overlay.set_child(self.canvas)

        self.viewer_spinner_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.viewer_spinner_box.set_halign(Gtk.Align.CENTER)
        self.viewer_spinner_box.set_valign(Gtk.Align.CENTER)
        self.viewer_spinner_box.set_visible(False)
        vsp = Gtk.Spinner()
        vsp.set_size_request(34, 34)
        vsp.set_spinning(True)
        self.viewer_spinner_box.append(vsp)
        vlbl = Gtk.Label(label=t("viewer_loading"))
        vlbl.add_css_class("loading-chip")
        self.viewer_spinner_box.append(vlbl)
        canvas_overlay.add_overlay(self.viewer_spinner_box)

        # Slim Fixed-Width Editor Sidebar (Drawer 226px + 6-Button Rail 72px = 298px)
        self.editor_panel = self._build_editor_sidebar()
        self.editor_panel.set_visible(False)
        main_row.append(self.editor_panel)

        # --- Bottom Status & Unified Compact Zoom Bar ---
        bottom_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bottom_bar.add_css_class("viewer-bottom-bar")
        self.viewer_bottom_bar = bottom_bar

        self.lbl_viewer_meta = Gtk.Label(label="")
        self.lbl_viewer_meta.add_css_class("caption")
        self.lbl_viewer_meta.add_css_class("dim-label")
        self.lbl_viewer_meta.set_hexpand(True)
        self.lbl_viewer_meta.set_halign(Gtk.Align.START)
        self.lbl_viewer_meta.set_ellipsize(Pango.EllipsizeMode.END)
        bottom_bar.append(self.lbl_viewer_meta)

        # Single compact linked zoom group: [ - | 69% (toggle 100%/Fit) | + | Fit ]
        zoom_group = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        zoom_group.add_css_class("linked")
        zoom_group.add_css_class("zoom-group")

        btn_zout = Gtk.Button()
        btn_zout.set_icon_name(safe_icon(["zoom-out-symbolic"]))
        btn_zout.set_tooltip_text(t("btn_zoom_out"))
        btn_zout.connect("clicked", lambda _b: self.canvas.zoom_by(1.0 / 1.25))
        zoom_group.append(btn_zout)

        self.btn_zoom_pct = Gtk.Button(label="100%")
        self.btn_zoom_pct.add_css_class("zoom-readout-btn")
        self.btn_zoom_pct.set_tooltip_text(t("zoom_toggle_tip"))
        self.btn_zoom_pct.connect("clicked", lambda _b: self.canvas.toggle_fit_or_100())
        zoom_group.append(self.btn_zoom_pct)

        btn_zin = Gtk.Button()
        btn_zin.set_icon_name(safe_icon(["zoom-in-symbolic"]))
        btn_zin.set_tooltip_text(t("btn_zoom_in"))
        btn_zin.connect("clicked", lambda _b: self.canvas.zoom_by(1.25))
        zoom_group.append(btn_zin)

        btn_fit = Gtk.Button(label=t("btn_zoom_fit"))
        btn_fit.connect("clicked", lambda _b: self.canvas.zoom_fit())
        zoom_group.append(btn_fit)

        bottom_bar.append(zoom_group)
        tv.add_bottom_bar(bottom_bar)

        self._sync_viewer_header_state()
        return tv

    def _sync_viewer_header_state(self):
        """Enforce clean button visibility between Viewer Mode and Edit Mode."""
        if not hasattr(self, "btn_back_gallery"):
            return
        in_edit = self.edit_mode
        self.btn_back_gallery.set_visible(not in_edit)
        self.nav_box.set_visible(not in_edit)
        self.viewer_end_box.set_visible(not in_edit)

        self.edit_start_box.set_visible(in_edit)
        self.btn_save_menu.set_visible(in_edit)

    # =========================================================================
    # SLIM 5-BUTTON VERTICAL RAIL & COMPACT TOOL DRAWER (298px TOTAL)
    # =========================================================================
    def _build_editor_sidebar(self):
        shell = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        shell.set_hexpand(False)
        shell.set_size_request(298, -1)
        shell.add_css_class("sadeem-sidebar-shell")

        # 1. Compact Tool Drawer (~226px)
        drawer_scroll = Gtk.ScrolledWindow()
        drawer_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        drawer_scroll.set_vexpand(True)
        drawer_scroll.set_hexpand(False)
        drawer_scroll.set_size_request(226, -1)
        drawer_scroll.add_css_class("sadeem-drawer")
        shell.append(drawer_scroll)

        self.drawer_stack = Gtk.Stack()
        self.drawer_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.drawer_stack.set_transition_duration(120)
        self.drawer_stack.set_hexpand(False)
        drawer_scroll.set_child(self.drawer_stack)

        self.drawer_stack.add_named(self._build_drawer_crop(), "crop")
        self.drawer_stack.add_named(self._build_drawer_rotate(), "rotate")
        self.drawer_stack.add_named(self._build_drawer_resize(), "resize")
        self.drawer_stack.add_named(self._build_drawer_draw(), "draw")
        self.drawer_stack.add_named(self._build_drawer_light(), "light")
        self.drawer_stack.add_named(self._build_drawer_filters(), "filters")

        # 2. Slim Vertical 6-Button Navigation Rail (~72px) on outer edge
        rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        rail.set_hexpand(False)
        rail.set_vexpand(True)
        rail.set_size_request(72, -1)
        rail.set_margin_top(8)
        rail.set_margin_bottom(8)
        rail.set_margin_start(4)
        rail.set_margin_end(4)
        rail.add_css_class("sadeem-rail")
        shell.append(rail)

        rail_specs = [
            ("crop", "rail_crop", ["sadeem-crop-symbolic", "edit-cut-symbolic", "view-fullscreen-symbolic"]),
            ("rotate", "rail_rotate", ["object-rotate-right-symbolic", "view-refresh-symbolic"]),
            ("resize", "rail_resize", ["zoom-fit-best-symbolic", "view-fullscreen-symbolic"]),
            ("draw", "rail_draw", ["document-edit-symbolic"]),
            ("light", "rail_light", ["display-brightness-symbolic", "weather-clear-symbolic"]),
            ("filters", "rail_filters", ["applications-graphics-symbolic", "color-select-symbolic"]),
        ]
        self.rail_buttons = {}
        for sid, lkey, icons in rail_specs:
            btn = Gtk.Button()
            btn.add_css_class("rail-btn")
            vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            vb.set_halign(Gtk.Align.CENTER)
            vb.set_valign(Gtk.Align.CENTER)
            ico = Gtk.Image.new_from_icon_name(safe_icon(icons))
            ico.set_pixel_size(18)
            vb.append(ico)
            lbl = Gtk.Label(label=t(lkey))
            vb.append(lbl)
            btn.set_child(vb)
            btn.connect("clicked", lambda _b, name=sid: self._select_rail_section(name))
            rail.append(btn)
            self.rail_buttons[sid] = btn

        return shell

    def _make_drawer_box(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(12)
        box.set_margin_bottom(14)
        box.set_margin_start(10)
        box.set_margin_end(10)
        return box

    # 1. Drawer: Crop (auto-activates crop frame, no redundant toggle or headers)
    def _build_drawer_crop(self):
        box = self._make_drawer_box()

        grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        grid.set_column_homogeneous(True)
        box.append(grid)

        self.ratio_buttons = {}
        ratios = [
            ("free", None, "ratio_free"),
            ("original", "original", "ratio_original"),
            ("1:1", 1.0, "ratio_1_1"),
            ("4:3", 4.0 / 3.0, "ratio_4_3"),
            ("3:4", 3.0 / 4.0, "ratio_3_4"),
            ("3:2", 3.0 / 2.0, "ratio_3_2"),
            ("16:9", 16.0 / 9.0, "ratio_16_9"),
            ("9:16", 9.0 / 16.0, "ratio_9_16"),
        ]
        for idx, (rid, val, key) in enumerate(ratios):
            rb = Gtk.Button(label=t(key))
            rb.add_css_class("sadeem-btn-compact")
            rb.connect("clicked", lambda _b, r=rid, v=val: self._set_crop_ratio(r, v))
            grid.attach(rb, idx % 2, idx // 2, 1, 1)
            self.ratio_buttons[rid] = rb
        self._highlight_ratio_btn("free")

        btn_apply_crop = Gtk.Button(label=t("btn_apply_crop"))
        btn_apply_crop.add_css_class("sadeem-btn")
        btn_apply_crop.add_css_class("sadeem-btn-active")
        btn_apply_crop.set_margin_top(4)
        btn_apply_crop.connect("clicked", lambda _b: self._apply_crop())
        box.append(btn_apply_crop)
        return box

    # 2. Drawer: Rotate, Flip, Straighten & Resize
    def _build_drawer_rotate(self):
        box = self._make_drawer_box()

        # 2x2 grid of compact icon buttons
        tgrid = Gtk.Grid(column_spacing=6, row_spacing=6)
        tgrid.set_column_homogeneous(True)
        box.append(tgrid)

        actions = [
            (t("btn_rot_right"), ["object-rotate-right-symbolic"], lambda _b: self._apply_rotate_90(True)),
            (t("btn_rot_left"), ["object-rotate-left-symbolic"], lambda _b: self._apply_rotate_90(False)),
            (t("btn_flip_h"), ["object-flip-horizontal-symbolic"], lambda _b: self._apply_flip(True)),
            (t("btn_flip_v"), ["object-flip-vertical-symbolic"], lambda _b: self._apply_flip(False)),
        ]
        for idx, (lbl_txt, icons, cb) in enumerate(actions):
            b = Gtk.Button()
            b.add_css_class("sadeem-btn-compact")
            r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
            r.set_halign(Gtk.Align.CENTER)
            ico = Gtk.Image.new_from_icon_name(safe_icon(icons))
            ico.set_pixel_size(14)
            r.append(ico)
            r.append(Gtk.Label(label=lbl_txt))
            b.set_child(r)
            b.connect("clicked", cb)
            tgrid.attach(b, idx % 2, idx // 2, 1, 1)

        box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Fine Straighten slider (-45 to +45)
        st_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        st_lbl = Gtk.Label(label=t("lbl_straighten"))
        st_lbl.add_css_class("drawer-subtle-label")
        st_lbl.set_hexpand(True)
        st_lbl.set_halign(Gtk.Align.START)
        st_hdr.append(st_lbl)
        self.lbl_straighten_val = Gtk.Label(label=_isolate_ltr("+0.0°"))
        self.lbl_straighten_val.add_css_class("drawer-subtle-label")
        st_hdr.append(self.lbl_straighten_val)
        box.append(st_hdr)

        self.scale_straighten = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, -45.0, 45.0, 0.5)
        self.scale_straighten.set_value(0.0)
        self.scale_straighten.set_draw_value(False)
        self.scale_straighten.add_css_class("sadeem-scale")
        self.scale_straighten.connect("value-changed", self._on_straighten_changed)
        box.append(self.scale_straighten)

        btn_apply_rot = Gtk.Button(label=t("btn_apply_straighten"))
        btn_apply_rot.add_css_class("sadeem-btn-compact")
        btn_apply_rot.connect("clicked", lambda _b: self._commit_straighten())
        box.append(btn_apply_rot)
        return box

    # 2b. Dedicated Drawer: Resize (Width x Height px)
    def _build_drawer_resize(self):
        box = self._make_drawer_box()

        r_lbl = Gtk.Label(label=t("lbl_resize_dims"))
        r_lbl.add_css_class("drawer-subtle-label")
        r_lbl.set_halign(Gtk.Align.START)
        box.append(r_lbl)

        sz_grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        lw = Gtk.Label(label=t("lbl_width"))
        lw.add_css_class("caption")
        lw.set_halign(Gtk.Align.START)
        self.spin_w = Gtk.SpinButton.new_with_range(16, 16384, 10)
        self.spin_w.set_hexpand(True)
        self.spin_w.connect("value-changed", self._on_resize_w_changed)
        sz_grid.attach(lw, 0, 0, 1, 1)
        sz_grid.attach(self.spin_w, 1, 0, 1, 1)

        lh = Gtk.Label(label=t("lbl_height"))
        lh.add_css_class("caption")
        lh.set_halign(Gtk.Align.START)
        self.spin_h = Gtk.SpinButton.new_with_range(16, 16384, 10)
        self.spin_h.set_hexpand(True)
        self.spin_h.connect("value-changed", self._on_resize_h_changed)
        sz_grid.attach(lh, 0, 1, 1, 1)
        sz_grid.attach(self.spin_h, 1, 1, 1, 1)
        box.append(sz_grid)

        self.chk_lock_aspect = Gtk.CheckButton(label=t("chk_lock_aspect"))
        self.chk_lock_aspect.set_active(True)
        box.append(self.chk_lock_aspect)

        btn_resize = Gtk.Button(label=t("btn_apply_resize"))
        btn_resize.add_css_class("sadeem-btn")
        btn_resize.add_css_class("sadeem-btn-active")
        btn_resize.connect("clicked", lambda _b: self._apply_resize())
        box.append(btn_resize)
        return box

    # 3. Drawer: Draw / Markup (Cairo) — compact 2-col tool grid + color dots + thickness
    def _build_drawer_draw(self):
        box = self._make_drawer_box()

        tools_grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        tools_grid.set_column_homogeneous(True)
        box.append(tools_grid)

        tools = [
            ("none", "tool_none", ["input-mouse-symbolic", "pan-start-symbolic"]),
            ("freehand", "tool_freehand", ["document-edit-symbolic"]),
            ("highlighter", "tool_highlighter", ["format-text-highlight-symbolic", "edit-select-all-symbolic"]),
            ("arrow", "tool_arrow", ["sadeem-arrow-symbolic", "go-top-symbolic", "mail-forward-symbolic"]),
            ("rect", "tool_rect", ["checkbox-symbolic", "view-grid-symbolic"]),
            ("ellipse", "tool_ellipse", ["radio-symbolic", "media-record-symbolic"]),
            ("text", "tool_text", ["sadeem-text-symbolic", "insert-text-symbolic", "font-x-generic-symbolic"]),
            ("blur", "tool_blur", ["view-conceal-symbolic", "security-high-symbolic"]),
        ]
        self.tool_buttons = {}
        for idx, (tid, key, icons) in enumerate(tools):
            btn = Gtk.Button()
            btn.add_css_class("sadeem-btn-compact")
            btn.set_size_request(-1, 32)
            inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
            inner.set_halign(Gtk.Align.CENTER)
            ico = Gtk.Image.new_from_icon_name(safe_icon(icons))
            ico.set_pixel_size(14)
            inner.append(ico)
            inner.append(Gtk.Label(label=t(key)))
            btn.set_child(inner)
            btn.connect("clicked", lambda _b, tool_id=tid: self._select_markup_tool(tool_id))
            tools_grid.attach(btn, idx % 2, idx // 2, 1, 1)
            self.tool_buttons[tid] = btn

        box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        # Small circular color dots row + custom color picker
        swatch_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        swatch_row.set_halign(Gtk.Align.CENTER)
        self.swatch_buttons = {}
        for idx, (hx, _nm) in enumerate(MARKUP_COLORS):
            sb = Gtk.Button()
            sb.add_css_class("swatch-dot")
            sb.add_css_class(f"swatch-color-{idx}")
            sb.connect("clicked", lambda _b, c=hx: self._select_markup_color(c))
            swatch_row.append(sb)
            self.swatch_buttons[hx] = sb
        box.append(swatch_row)

        custom_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        custom_row.set_halign(Gtk.Align.CENTER)
        c_lbl = Gtk.Label(label=t("lbl_custom_color"))
        c_lbl.add_css_class("drawer-subtle-label")
        custom_row.append(c_lbl)
        if hasattr(Gtk, "ColorDialogButton") and hasattr(Gtk, "ColorDialog"):
            cdlg = Gtk.ColorDialog()
            self.btn_custom_color = Gtk.ColorDialogButton(dialog=cdlg)
            init_rgba = Gdk.RGBA()
            init_rgba.parse("#7a1c33")
            self.btn_custom_color.set_rgba(init_rgba)
            self.btn_custom_color.set_tooltip_text(t("lbl_custom_color"))
            self.btn_custom_color.connect("notify::rgba", self._on_custom_color_changed)
            custom_row.append(self.btn_custom_color)
            box.append(custom_row)

        # Stroke thickness slider
        th_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        th_lbl = Gtk.Label(label=t("lbl_thickness"))
        th_lbl.add_css_class("drawer-subtle-label")
        th_lbl.set_hexpand(True)
        th_lbl.set_halign(Gtk.Align.START)
        th_hdr.append(th_lbl)
        self.lbl_thick_val = Gtk.Label(label="6 px")
        self.lbl_thick_val.add_css_class("drawer-subtle-label")
        th_hdr.append(self.lbl_thick_val)
        box.append(th_hdr)

        self.scale_thick = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 2.0, 40.0, 1.0)
        self.scale_thick.set_value(6.0)
        self.scale_thick.set_draw_value(False)
        self.scale_thick.add_css_class("sadeem-scale")
        self.scale_thick.connect("value-changed", self._on_thickness_changed)
        box.append(self.scale_thick)

        btn_clr = Gtk.Button(label=t("btn_clear_markup"))
        btn_clr.add_css_class("sadeem-btn-danger")
        btn_clr.set_margin_top(4)
        btn_clr.connect("clicked", lambda _b: self._clear_markup())
        box.append(btn_clr)

        # Default tool is "none" (Pan) when not actively drawing
        self._select_markup_tool("none")
        self._select_markup_color("#7a1c33")
        return box

    # 4. Drawer: Light / Adjustments (5 slim sliders + Reset)
    def _build_drawer_light(self):
        box = self._make_drawer_box()

        self.adj_scales = {}
        self.adj_labels = {}
        specs = [
            ("brightness", "adj_brightness", 0.25, 2.0, 1.0, 0.02),
            ("contrast", "adj_contrast", 0.25, 2.0, 1.0, 0.02),
            ("saturation", "adj_saturation", 0.0, 2.2, 1.0, 0.02),
            ("sharpness", "adj_sharpness", 0.0, 3.0, 1.0, 0.05),
            ("warmth", "adj_warmth", -50.0, 50.0, 0.0, 1.0),
        ]
        for key, str_key, vmin, vmax, vdef, step in specs:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            lbl = Gtk.Label(label=t(str_key))
            lbl.add_css_class("drawer-subtle-label")
            lbl.set_hexpand(True)
            lbl.set_halign(Gtk.Align.START)
            row.append(lbl)
            vlbl = Gtk.Label(label=_isolate_ltr("+0") if key == "warmth" else "100%")
            vlbl.add_css_class("drawer-subtle-label")
            row.append(vlbl)
            box.append(row)

            sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, vmin, vmax, step)
            sc.set_value(vdef)
            sc.set_draw_value(False)
            sc.add_css_class("sadeem-scale")
            sc.connect("value-changed", lambda s, k=key: self._on_adj_slider_changed(k, s.get_value()))
            box.append(sc)
            self.adj_scales[key] = sc
            self.adj_labels[key] = vlbl

        btn_rst = Gtk.Button(label=t("btn_reset_adj"))
        btn_rst.add_css_class("sadeem-btn-compact")
        btn_rst.set_margin_top(6)
        btn_rst.connect("clicked", lambda _b: self._reset_adjustments())
        box.append(btn_rst)
        return box

    # 5. Drawer: Preset Filters (2-col thumbnail preview grid + intensity slider)
    def _build_drawer_filters(self):
        box = self._make_drawer_box()

        flt_grid = Gtk.Grid(column_spacing=6, row_spacing=6)
        flt_grid.set_column_homogeneous(True)
        box.append(flt_grid)

        self.filter_preset_btns = {}
        self.filter_preset_pics = {}
        presets = [
            ("original", "flt_original"),
            ("auto", "flt_auto"),
            ("vivid", "flt_vivid"),
            ("bw", "flt_bw"),
            ("warm", "flt_warm"),
            ("cool", "flt_cool"),
        ]
        for idx, (pid, skey) in enumerate(presets):
            b = Gtk.Button()
            b.add_css_class("sadeem-btn-compact")
            vb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            vb.set_halign(Gtk.Align.CENTER)
            pic = Gtk.Picture()
            pic.set_size_request(72, 48)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_can_shrink(True)
            vb.append(pic)
            vb.append(Gtk.Label(label=t(skey)))
            b.set_child(vb)
            b.connect("clicked", lambda _b, f=pid: self._select_preset_filter(f))
            flt_grid.attach(b, idx % 2, idx // 2, 1, 1)
            self.filter_preset_btns[pid] = b
            self.filter_preset_pics[pid] = pic

        box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))

        fi_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        fi_lbl = Gtk.Label(label=t("lbl_filter_intensity"))
        fi_lbl.add_css_class("drawer-subtle-label")
        fi_lbl.set_hexpand(True)
        fi_lbl.set_halign(Gtk.Align.START)
        fi_hdr.append(fi_lbl)
        self.lbl_filter_intensity_val = Gtk.Label(label="100%")
        self.lbl_filter_intensity_val.add_css_class("drawer-subtle-label")
        fi_hdr.append(self.lbl_filter_intensity_val)
        box.append(fi_hdr)

        self.scale_filter_intensity = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.0, 1.0, 0.05)
        self.scale_filter_intensity.set_value(1.0)
        self.scale_filter_intensity.set_draw_value(False)
        self.scale_filter_intensity.add_css_class("sadeem-scale")
        self.scale_filter_intensity.connect("value-changed", self._on_filter_intensity_changed)
        box.append(self.scale_filter_intensity)

        self._highlight_preset_btn("original")
        return box

    def _refresh_filter_previews(self):
        if self.base_image is None or not getattr(self, "filter_preset_pics", None):
            return
        try:
            thumb = self.base_image.copy()
            thumb.thumbnail((112, 84), Image.Resampling.BILINEAR)
            for pid, pic in self.filter_preset_pics.items():
                adj = editor.default_adjustments()
                adj["filter"] = pid
                adj["filter_intensity"] = 1.0
                preview_pil = editor.apply_adjustments_and_filter(thumb, adj)
                pic.set_paintable(editor.pil_to_gdk_texture(preview_pil))
        except Exception:
            pass

    # =========================================================================
    # VIEWER LOADING, NAVIGATION & METADATA
    # =========================================================================
    def open_file_directly(self, file_path):
        items, idx = media.list_sibling_images(file_path)
        self.viewer_items = items
        self.viewer_index = idx
        self.root_stack.set_visible_child_name("viewer")
        self._sync_viewer_header_state()
        self._load_viewer_index(idx)

    def open_viewer_from_gallery(self, item, gallery_list):
        if item.get("is_video") or media.is_video_file(item.get("path", "")):
            launch_video_player(item["path"])
            return

        images_only = [
            it for it in gallery_list
            if not it.get("is_video") and not media.is_video_file(it.get("path", ""))
        ]
        if not images_only:
            return
        self.viewer_items = images_only
        idx = 0
        for i, it in enumerate(self.viewer_items):
            if it["path"] == item["path"]:
                idx = i
                break
        self.viewer_index = idx
        self.root_stack.set_visible_child_name("viewer")
        self._sync_viewer_header_state()
        self._load_viewer_index(idx)

    def _navigate_viewer(self, delta):
        if not self.viewer_items or self.edit_mode:
            return
        if self._has_edits():
            self._confirm_unsaved_then(lambda: self._navigate_viewer_confirmed(delta))
            return
        self._navigate_viewer_confirmed(delta)

    def _navigate_viewer_confirmed(self, delta):
        if not self.viewer_items:
            return
        self.viewer_index = (self.viewer_index + delta) % len(self.viewer_items)
        self._load_viewer_index(self.viewer_index)

    def _on_edit_toggle_clicked(self):
        self._set_edit_mode(True)

    def _load_viewer_index(self, idx):
        if not self.viewer_items:
            return
        idx = max(0, min(idx, len(self.viewer_items) - 1))
        self.viewer_index = idx
        item = self.viewer_items[idx]
        path = item["path"]
        self.current_path = path
        self.current_is_raw = media.is_raw_file(path)

        # Isolate filename left-to-right (LRI) so RTL UI never flips extensions or timestamps
        self.viewer_title.set_title(f"\u2066{item['name']}\u2069")
        self.viewer_title.set_subtitle(
            t("viewer_counter", cur=idx + 1, total=len(self.viewer_items))
        )
        self.btn_prev_img.set_sensitive(len(self.viewer_items) > 1)
        self.btn_next_img.set_sensitive(len(self.viewer_items) > 1)

        if hasattr(self, "viewer_bottom_bar"):
            self.viewer_bottom_bar.set_visible(True)
        self.btn_exif.set_visible(True)
        self.btn_fullscreen.set_visible(True)
        self.btn_more_menu.set_visible(True)
        self.btn_edit_toggle.set_visible(True)
        self.btn_edit_toggle.set_label(t("btn_edit"))

        # Reset editor state for newly loaded image (preserving _pending_enter_edit if queued)
        self._set_edit_mode(False)
        self.base_image = None
        self.preview_image = None
        self._preview_cache_src = None
        self._preview_cache_proxy = None
        self._preview_scale = 1.0
        self._reset_slider_undo_session()
        self.history.clear()
        self.strokes = []
        self.adjustments = editor.default_adjustments()
        self._set_straighten_value(0.0)
        self._sync_adjustment_widgets()

        self._load_generation += 1
        gen = self._load_generation
        self.viewer_spinner_box.set_visible(True)
        self.canvas.stop_animation()

        def _worker():
            try:
                anim_frames = media.load_animated_frames(path)
                if anim_frames:
                    full_img = anim_frames[0][0]
                else:
                    full_img = media.load_full_image(path)
                exif = media.extract_exif_info(path, pil_image=full_img)
                GLib.idle_add(self._on_image_loaded, gen, path, full_img, anim_frames, exif, None)
            except Exception as exc:
                GLib.idle_add(self._on_image_loaded, gen, path, None, None, None, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_image_loaded(self, gen, path, pil_img, anim_frames, exif, err):
        if getattr(self, "_destroyed", False) or gen != self._load_generation:
            return False
        self.viewer_spinner_box.set_visible(False)
        if err or pil_img is None:
            self._pending_enter_edit = False
            self._toast(t("viewer_load_err", err=err or "Unknown"))
            return False

        self.base_image = pil_img
        self.preview_image = pil_img
        self.current_exif = exif or {}
        self.canvas.set_strokes(self.strokes)
        if anim_frames:
            self.canvas.set_animated_frames(anim_frames)
        else:
            self.canvas.set_pil_image(self.preview_image, reset_view=True)

        self._sync_resize_spins()
        self._populate_exif_views(self.current_exif)
        self._update_bottom_meta()
        if getattr(self, "_pending_enter_edit", False):
            self._pending_enter_edit = False
            self._set_edit_mode(True)
        return False

    def _update_bottom_meta(self):
        info = dict(self.current_exif)
        if self.base_image is not None:
            info["dimensions"] = f"{self.base_image.width} × {self.base_image.height} px"
        meta_parts = [info.get("dimensions", ""), info.get("filesize", ""), info.get("format", "")]
        self.lbl_viewer_meta.set_text("  •  ".join([p for p in meta_parts if p and p != t("exif_unknown")]))

    def _populate_exif_views(self, info):
        if self.base_image is not None:
            info = dict(info)
            info["dimensions"] = f"{self.base_image.width} × {self.base_image.height} px"

        rows = [
            ("exif_dimensions", info.get("dimensions")),
            ("exif_filesize", info.get("filesize")),
            ("exif_format", info.get("format")),
            ("exif_date", info.get("date")),
            ("exif_camera", info.get("camera")),
            ("exif_lens", info.get("lens")),
            ("exif_aperture", info.get("aperture")),
            ("exif_iso", info.get("iso")),
            ("exif_shutter", info.get("shutter")),
            ("exif_focal", info.get("focal")),
            ("exif_file", info.get("filename")),
        ]

        # Viewer EXIF Popover (Viewer Mode only)
        self._clear_box(self.exif_box)
        hdr = Gtk.Label(label=t("exif_title"))
        hdr.add_css_class("heading")
        hdr.set_halign(Gtk.Align.START)
        self.exif_box.append(hdr)
        self.exif_box.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        grid = Gtk.Grid(column_spacing=12, row_spacing=5)
        self.exif_box.append(grid)
        for r_idx, (k_str, val) in enumerate(rows):
            kl = Gtk.Label(label=t(k_str))
            kl.set_halign(Gtk.Align.START)
            kl.add_css_class("info-key-lbl")
            vl = Gtk.Label(label=str(val or t("exif_unknown")))
            vl.set_halign(Gtk.Align.START)
            vl.set_wrap(True)
            vl.set_max_width_chars(24)
            vl.set_selectable(True)
            vl.add_css_class("info-val-lbl")
            grid.attach(kl, 0, r_idx, 1, 1)
            grid.attach(vl, 1, r_idx, 1, 1)

    def _on_canvas_zoom_changed(self, pct):
        self.btn_zoom_pct.set_label(f"{pct}%")

    def _toggle_fullscreen(self):
        self._is_fullscreen = not getattr(self, "_is_fullscreen", False)
        if self._is_fullscreen:
            self.fullscreen()
            self.btn_fullscreen.set_icon_name(safe_icon(["view-restore-symbolic"]))
            self.btn_fullscreen.set_tooltip_text(t("btn_exit_fullscreen"))
        else:
            self.unfullscreen()
            self.btn_fullscreen.set_icon_name(safe_icon(["view-fullscreen-symbolic"]))
            self.btn_fullscreen.set_tooltip_text(t("btn_fullscreen"))

    def _show_in_file_manager(self):
        if not self.current_path:
            return
        abs_path = os.path.abspath(self.current_path)
        try:
            uri = GLib.filename_to_uri(abs_path, None)
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            res = bus.call_sync(
                "org.freedesktop.FileManager1",
                "/org/freedesktop/FileManager1",
                "org.freedesktop.FileManager1",
                "ShowItems",
                GLib.Variant("(ass)", ([uri], "")),
                None,
                Gio.DBusCallFlags.NONE,
                3000,
                None,
            )
            if res is not None:
                return
        except Exception:
            pass

        try:
            parent_uri = GLib.filename_to_uri(os.path.dirname(abs_path), None)
            Gio.AppInfo.launch_default_for_uri(parent_uri, None)
        except Exception as exc:
            self._toast(t("toast_files_err", err=str(exc)))

    def _confirm_trash_current(self):
        if not self.current_path or self.edit_mode:
            return
        target_path = self.current_path
        fname = os.path.basename(target_path)
        responses = [
            ("cancel", t("btn_cancel"), Adw.ResponseAppearance.DEFAULT),
            ("trash", t("trash_confirm_btn"), Adw.ResponseAppearance.DESTRUCTIVE),
        ]

        def _on_resp(rid):
            if rid != "trash":
                return
            try:
                gfile = Gio.File.new_for_path(target_path)
                gfile.trash(None)
            except Exception as exc:
                self._toast(t("toast_trash_err", err=str(exc)))
                return

            self._toast(t("toast_trashed", name=fname))
            target_real = os.path.realpath(target_path)
            self.all_gallery_items = [
                it for it in self.all_gallery_items
                if os.path.realpath(it["path"]) != target_real
            ]
            old_idx = self.viewer_index
            self.viewer_items = [
                it for it in self.viewer_items
                if os.path.realpath(it["path"]) != target_real
            ]
            if self.viewer_items:
                next_idx = min(old_idx, len(self.viewer_items) - 1)
                self._load_viewer_index(next_idx)
            else:
                self.current_path = None
                self.base_image = None
                self.open_gallery_mode()
                self._render_gallery_timeline()

        self._present_alert(
            t("trash_confirm_title"),
            t("trash_confirm_body", name=fname),
            responses,
            _on_resp,
        )

    def _toggle_slideshow(self):
        if self.slideshow_timer is not None:
            self._stop_slideshow()
        else:
            if len(self.viewer_items) <= 1 or self.edit_mode:
                return
            if hasattr(self, "ico_slideshow_menu"):
                self.ico_slideshow_menu.set_from_icon_name(safe_icon(["media-playback-stop-symbolic"]))
                self.lbl_slideshow_menu.set_text(t("btn_slideshow_stop"))

            def _advance():
                if self.root_stack.get_visible_child_name() != "viewer" or self.edit_mode:
                    self._stop_slideshow()
                    return False
                self._navigate_viewer(1)
                return True

            self.slideshow_timer = GLib.timeout_add(3500, _advance)

    def _stop_slideshow(self):
        if self.slideshow_timer is not None:
            try:
                GLib.source_remove(self.slideshow_timer)
            except Exception:
                pass
            self.slideshow_timer = None
        if hasattr(self, "ico_slideshow_menu"):
            self.ico_slideshow_menu.set_from_icon_name(safe_icon(["media-playback-start-symbolic"]))
            self.lbl_slideshow_menu.set_text(t("btn_slideshow"))

    def _set_as_wallpaper(self):
        if not self.current_path:
            return
        path = self.current_path
        img_copy = self.base_image.copy() if self.base_image is not None else None

        def _worker():
            try:
                media.set_desktop_wallpaper(path, pil_image=img_copy)
                GLib.idle_add(self._toast, t("wallpaper_set_ok"))
            except Exception as exc:
                GLib.idle_add(self._toast, t("wallpaper_set_err", err=str(exc)))

        threading.Thread(target=_worker, daemon=True).start()

    # =========================================================================
    # EDITOR MODE & 6-BUTTON RAIL STATE MANAGEMENT
    # =========================================================================
    def _set_edit_mode(self, enabled):
        if enabled and self.base_image is None:
            return
        self.edit_mode = bool(enabled)
        self.editor_panel.set_visible(self.edit_mode)
        self._sync_viewer_header_state()

        if self.edit_mode:
            self._stop_slideshow()
            self.canvas.stop_animation()
            self._refresh_editor_preview()
            self._sync_resize_spins()
            self._update_undo_redo_buttons()
            self._select_rail_section("crop")
        else:
            self.canvas.set_crop_active(False)
            self.canvas.markup_tool = "none"

    def _select_rail_section(self, section_id):
        self.active_rail_section = section_id
        self.drawer_stack.set_visible_child_name(section_id)
        for sid, btn in self.rail_buttons.items():
            if sid == section_id:
                btn.add_css_class("rail-btn-active")
            else:
                btn.remove_css_class("rail-btn-active")

        if section_id == "crop":
            # Auto-enable interactive crop frame upon selecting Crop rail button
            self.canvas.markup_tool = "none"
            self.canvas.set_crop_active(True)
        elif section_id == "draw":
            self.canvas.set_crop_active(False)
            self.canvas.markup_tool = self._selected_markup_tool
        elif section_id == "filters":
            self.canvas.set_crop_active(False)
            self.canvas.markup_tool = "none"
            self._refresh_filter_previews()
        else:
            self.canvas.set_crop_active(False)
            self.canvas.markup_tool = "none"

    def _reset_slider_undo_session(self):
        self._active_slider_key = None
        if self._slider_undo_timer_id is not None:
            try:
                GLib.source_remove(self._slider_undo_timer_id)
            except Exception:
                pass
            self._slider_undo_timer_id = None

    def _begin_slider_undo(self, slider_key):
        if self._active_slider_key != slider_key:
            self.history.push(self.base_image, self.strokes, self.adjustments, self.straighten_angle)
            self._update_undo_redo_buttons()
            self._active_slider_key = slider_key
        if self._slider_undo_timer_id is not None:
            try:
                GLib.source_remove(self._slider_undo_timer_id)
            except Exception:
                pass
        self._slider_undo_timer_id = GLib.timeout_add(450, self._expire_slider_undo_session)

    def _expire_slider_undo_session(self):
        self._slider_undo_timer_id = None
        self._active_slider_key = None
        return False

    def _set_straighten_value(self, angle):
        prev = self._syncing_adj_widgets
        self._syncing_adj_widgets = True
        try:
            self.straighten_angle = float(angle)
            self.scale_straighten.set_value(self.straighten_angle)
            self.lbl_straighten_val.set_text(_isolate_ltr(f"{self.straighten_angle:+.1f}°"))
        finally:
            self._syncing_adj_widgets = prev

    def _bake_pending_straighten(self):
        if self.base_image is None or abs(self.straighten_angle) < 0.05:
            return
        old_w, old_h = self.base_image.size
        straightened = editor.straighten_image(self.base_image, self.straighten_angle)
        self.strokes = editor.transform_strokes_straighten(
            self.strokes, old_w, old_h, self.straighten_angle,
            new_w=straightened.width, new_h=straightened.height,
        )
        self.base_image = straightened
        self._set_straighten_value(0.0)

    def _push_history(self):
        self._reset_slider_undo_session()
        self.history.push(self.base_image, self.strokes, self.adjustments, self.straighten_angle)
        self._update_undo_redo_buttons()

    def _update_undo_redo_buttons(self):
        self.btn_undo.set_sensitive(self.history.can_undo())
        self.btn_redo.set_sensitive(self.history.can_redo())

    def _do_undo(self):
        self._reset_slider_undo_session()
        snap = self.history.undo(self.base_image, self.strokes, self.adjustments, self.straighten_angle)
        if snap is None:
            return
        self.base_image, self.strokes, self.adjustments = snap[0], snap[1], snap[2]
        angle = snap[3] if len(snap) > 3 else 0.0
        self._set_straighten_value(angle)
        self._sync_adjustment_widgets()
        self._sync_resize_spins()
        self.canvas.set_strokes(self.strokes)
        self._refresh_editor_preview()
        self._populate_exif_views(self.current_exif)
        self._update_bottom_meta()
        self._update_undo_redo_buttons()

    def _do_redo(self):
        self._reset_slider_undo_session()
        snap = self.history.redo(self.base_image, self.strokes, self.adjustments, self.straighten_angle)
        if snap is None:
            return
        self.base_image, self.strokes, self.adjustments = snap[0], snap[1], snap[2]
        angle = snap[3] if len(snap) > 3 else 0.0
        self._set_straighten_value(angle)
        self._sync_adjustment_widgets()
        self._sync_resize_spins()
        self.canvas.set_strokes(self.strokes)
        self._refresh_editor_preview()
        self._populate_exif_views(self.current_exif)
        self._update_bottom_meta()
        self._update_undo_redo_buttons()

    EDITOR_PREVIEW_MAX_DIM = 1600

    def _get_editor_preview_base(self):
        """
        Return (preview_base_pil, scale_ratio) with longest side capped at 1600px.
        Cached against current self.base_image instance for fluid 24MP-48MP slider drags.
        """
        img = self.base_image
        if img is None:
            return None, 1.0
        w, h = img.size
        longest = max(w, h)
        if longest <= self.EDITOR_PREVIEW_MAX_DIM:
            self._preview_cache_src = img
            self._preview_cache_proxy = img
            self._preview_cache_scale = 1.0
            return img, 1.0
        if getattr(self, "_preview_cache_src", None) is img and getattr(self, "_preview_cache_proxy", None) is not None:
            return self._preview_cache_proxy, self._preview_cache_scale
        scale = float(self.EDITOR_PREVIEW_MAX_DIM) / float(longest)
        pw = max(1, int(round(w * scale)))
        ph = max(1, int(round(h * scale)))
        proxy = img.resize((pw, ph), Image.Resampling.BILINEAR)
        if "exif" in img.info:
            proxy.info["exif"] = img.info["exif"]
        ratio = pw / float(w)
        self._preview_cache_src = img
        self._preview_cache_proxy = proxy
        self._preview_cache_scale = ratio
        return proxy, ratio

    def _sync_canvas_strokes(self):
        if self.base_image is None:
            self.canvas.set_strokes([])
            return
        preview_base, scale = self._get_editor_preview_base()
        self._preview_scale = scale
        if abs(scale - 1.0) > 1e-6:
            scaled = editor.transform_strokes_resize(
                self.strokes,
                self.base_image.width,
                self.base_image.height,
                preview_base.width,
                preview_base.height,
            )
            self.canvas.set_strokes(scaled)
        else:
            self.canvas.set_strokes(self.strokes)

    def _scale_stroke_to_full_res(self, stroke):
        s = getattr(self, "_preview_scale", 1.0)
        if abs(s - 1.0) <= 1e-6 or s <= 0:
            return stroke
        inv = 1.0 / s
        return editor._map_strokes([stroke], lambda x, y: (x * inv, y * inv), width_scale=inv)[0]

    def _refresh_editor_preview(self):
        if self.base_image is None:
            return
        preview_base, scale = self._get_editor_preview_base()
        self._preview_scale = scale
        if abs(scale - 1.0) > 1e-6:
            scaled_strokes = editor.transform_strokes_resize(
                self.strokes,
                self.base_image.width,
                self.base_image.height,
                preview_base.width,
                preview_base.height,
            )
        else:
            scaled_strokes = self.strokes

        if abs(self.straighten_angle) >= 0.05:
            # Match composite_full_image order (adjustments -> blur -> vector strokes -> straighten)
            self.preview_image = editor.composite_full_image(
                preview_base, self.adjustments, scaled_strokes, self.straighten_angle
            )
            self.canvas.set_strokes([])
        else:
            img = editor.apply_adjustments_and_filter(preview_base, self.adjustments)
            for st in scaled_strokes:
                if st.get("tool") == "blur":
                    img = editor.apply_blur_stroke_to_pil(img, st)
            self.preview_image = img
            self.canvas.set_strokes(scaled_strokes)
        self.canvas.set_pil_image(self.preview_image, reset_view=False)

    # --- 1. Crop Handlers ---
    def _highlight_ratio_btn(self, active_id):
        for rid, b in self.ratio_buttons.items():
            if rid == active_id:
                b.add_css_class("sadeem-btn-active")
            else:
                b.remove_css_class("sadeem-btn-active")

    def _set_crop_ratio(self, rid, val):
        self._highlight_ratio_btn(rid)
        if not self.canvas.crop_active:
            self.canvas.set_crop_active(True)
        if val == "original":
            if self.base_image is not None and self.base_image.height > 0:
                val = float(self.base_image.width) / float(self.base_image.height)
            else:
                val = None
        self.canvas.set_crop_aspect(val)

    def _apply_crop(self):
        if self.base_image is None or not self.canvas.crop_active or not self.canvas.crop_rect:
            return
        rx, ry, rw, rh = tuple(self.canvas.crop_rect)
        s = getattr(self, "_preview_scale", 1.0) or 1.0
        if abs(s - 1.0) > 1e-6:
            rect = (rx / s, ry / s, rw / s, rh / s)
        else:
            rect = (rx, ry, rw, rh)
        self._push_history()
        self._bake_pending_straighten()
        old_w, old_h = self.base_image.size
        self.base_image = editor.crop_image(self.base_image, rect)
        self.strokes = editor.transform_strokes_crop(self.strokes, rect, old_w, old_h)
        self._sync_resize_spins()
        self._refresh_editor_preview()
        self.canvas.reset_crop_rect()
        self.canvas.zoom_fit()
        self._populate_exif_views(self.current_exif)
        self._update_bottom_meta()
        self._toast(t("toast_crop_applied"))

    # --- 2. Rotate, Flip, Straighten & Resize Handlers ---
    def _apply_rotate_90(self, clockwise):
        if self.base_image is None:
            return
        self._push_history()
        self._bake_pending_straighten()
        old_w, old_h = self.base_image.size
        self.base_image = editor.rotate_90(self.base_image, clockwise=clockwise)
        self.strokes = editor.transform_strokes_rotate_90(self.strokes, old_w, old_h, clockwise=clockwise)
        self._sync_resize_spins()
        self._refresh_editor_preview()
        self.canvas.zoom_fit()
        self._populate_exif_views(self.current_exif)
        self._update_bottom_meta()

    def _apply_flip(self, horizontal):
        if self.base_image is None:
            return
        self._push_history()
        self._bake_pending_straighten()
        old_w, old_h = self.base_image.size
        self.base_image = editor.flip_image(self.base_image, horizontal=horizontal)
        self.strokes = editor.transform_strokes_flip(self.strokes, old_w, old_h, horizontal=horizontal)
        self._refresh_editor_preview()

    def _on_straighten_changed(self, scale):
        if self._syncing_adj_widgets:
            return
        val = scale.get_value()
        self._begin_slider_undo("straighten")
        self.straighten_angle = val
        self.lbl_straighten_val.set_text(_isolate_ltr(f"{val:+.1f}°"))
        self._schedule_debounced_preview()

    def _commit_straighten(self):
        if self.base_image is None or abs(self.straighten_angle) < 0.05:
            return
        self._push_history()
        self._bake_pending_straighten()
        self._sync_resize_spins()
        self._refresh_editor_preview()
        self._populate_exif_views(self.current_exif)
        self._update_bottom_meta()

    def _sync_resize_spins(self):
        if self.base_image is None:
            return
        self._syncing_resize_spins = True
        self.spin_w.set_value(self.base_image.width)
        self.spin_h.set_value(self.base_image.height)
        self._syncing_resize_spins = False

    def _on_resize_w_changed(self, spin):
        if self._syncing_resize_spins or self.base_image is None or not self.chk_lock_aspect.get_active():
            return
        aspect = self.base_image.height / max(self.base_image.width, 1)
        self._syncing_resize_spins = True
        self.spin_h.set_value(max(16, int(round(spin.get_value() * aspect))))
        self._syncing_resize_spins = False

    def _on_resize_h_changed(self, spin):
        if self._syncing_resize_spins or self.base_image is None or not self.chk_lock_aspect.get_active():
            return
        aspect = self.base_image.width / max(self.base_image.height, 1)
        self._syncing_resize_spins = True
        self.spin_w.set_value(max(16, int(round(spin.get_value() * aspect))))
        self._syncing_resize_spins = False

    def _apply_resize(self):
        if self.base_image is None:
            return
        nw = int(self.spin_w.get_value())
        nh = int(self.spin_h.get_value())
        self._push_history()
        self._bake_pending_straighten()
        old_w, old_h = self.base_image.size
        self.base_image = editor.resize_image(self.base_image, nw, nh)
        self.strokes = editor.transform_strokes_resize(
            self.strokes, old_w, old_h, self.base_image.width, self.base_image.height
        )
        self._sync_resize_spins()
        self._refresh_editor_preview()
        self.canvas.zoom_fit()
        self._populate_exif_views(self.current_exif)
        self._update_bottom_meta()
        self._toast(t("toast_resize_applied", w=nw, h=nh))

    # --- 3. Draw / Markup Handlers ---
    def _select_markup_tool(self, tool_id):
        self._selected_markup_tool = tool_id
        if self.edit_mode and self.active_rail_section == "draw":
            self.canvas.markup_tool = tool_id
        for tid, b in self.tool_buttons.items():
            if tid == tool_id:
                b.add_css_class("sadeem-btn-active")
            else:
                b.remove_css_class("sadeem-btn-active")
        if tool_id == "text" and self.edit_mode:
            self._toast(t("toast_text_hint"))

    def _select_markup_color(self, hex_color):
        self.canvas.markup_color = hex_color
        for hx, sb in self.swatch_buttons.items():
            if hx == hex_color:
                sb.add_css_class("swatch-dot-active")
            else:
                sb.remove_css_class("swatch-dot-active")

    def _on_custom_color_changed(self, btn, _pspec):
        rgba = btn.get_rgba()
        hx = "#{:02x}{:02x}{:02x}".format(
            max(0, min(255, int(round(rgba.red * 255)))),
            max(0, min(255, int(round(rgba.green * 255)))),
            max(0, min(255, int(round(rgba.blue * 255)))),
        )
        self._select_markup_color(hx)

    def _on_thickness_changed(self, scale):
        val = int(round(scale.get_value()))
        self.canvas.markup_width = float(val)
        self.lbl_thick_val.set_text(f"{val} px")

    def _on_canvas_stroke_finished(self, stroke):
        had_straighten = abs(self.straighten_angle) >= 0.05
        full_stroke = self._scale_stroke_to_full_res(stroke)
        self._push_history()
        self._bake_pending_straighten()
        self.strokes.append(full_stroke)
        if had_straighten or full_stroke.get("tool") == "blur":
            self._refresh_editor_preview()
        else:
            self._sync_canvas_strokes()
        self._update_undo_redo_buttons()

    def _on_canvas_text_click(self, ix, iy):
        existing = getattr(self, "_text_dialog", None)
        if existing is not None:
            existing.present()
            return

        dlg = Adw.Window(transient_for=self, modal=True)
        dlg.set_title(t("text_dialog_title"))
        dlg.set_default_size(380, -1)
        dlg.set_resizable(False)
        self._text_dialog = dlg

        def _on_text_close(*_a):
            if getattr(self, "_text_dialog", None) is dlg:
                self._text_dialog = None
            return False

        dlg.connect("close-request", _on_text_close)

        tv = Adw.ToolbarView()
        dlg.set_content(tv)
        hb = Adw.HeaderBar()
        hb.set_show_start_title_buttons(False)
        hb.set_show_end_title_buttons(True)
        tv.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(14)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        tv.set_content(box)

        entry = Gtk.Entry()
        entry.set_placeholder_text(t("text_dialog_placeholder"))
        entry.set_activates_default(True)
        box.append(entry)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btns.set_halign(Gtk.Align.END)
        box.append(btns)

        b_cancel = Gtk.Button(label=t("btn_cancel"))
        b_cancel.add_css_class("sadeem-btn")
        b_cancel.connect("clicked", lambda _b: dlg.close())
        btns.append(b_cancel)

        b_ok = Gtk.Button(label=t("text_dialog_add"))
        b_ok.add_css_class("sadeem-btn")
        b_ok.add_css_class("sadeem-btn-active")

        def _commit(*_a):
            txt = entry.get_text().strip()
            dlg.close()
            if txt:
                had_straighten = abs(self.straighten_angle) >= 0.05
                full_text_stroke = self._scale_stroke_to_full_res({
                    "tool": "text",
                    "text": txt,
                    "color": self.canvas.markup_color,
                    "width": self.canvas.markup_width,
                    "x1": ix,
                    "y1": iy,
                })
                self._push_history()
                self._bake_pending_straighten()
                self.strokes.append(full_text_stroke)
                if had_straighten:
                    self._refresh_editor_preview()
                else:
                    self._sync_canvas_strokes()
                self._update_undo_redo_buttons()

        def _on_dlg_key(_c, keyval, _kc, _st):
            if keyval == Gdk.KEY_Escape:
                dlg.close()
                return True
            return False

        kctrl = Gtk.EventControllerKey()
        kctrl.connect("key-pressed", _on_dlg_key)
        dlg.add_controller(kctrl)

        entry.connect("activate", _commit)
        b_ok.connect("clicked", _commit)
        btns.append(b_ok)
        dlg.set_default_widget(b_ok)
        dlg.present()
        entry.grab_focus()

    def _clear_markup(self):
        if not self.strokes:
            return
        self._push_history()
        self.strokes = []
        self.canvas.set_strokes(self.strokes)
        self._refresh_editor_preview()

    # --- 4 & 5. Light & Filters Handlers ---
    def _schedule_debounced_preview(self):
        if self._adj_debounce_id is not None:
            try:
                GLib.source_remove(self._adj_debounce_id)
            except Exception:
                pass
        self._adj_debounce_id = GLib.timeout_add(45, self._run_debounced_preview)

    def _run_debounced_preview(self):
        self._adj_debounce_id = None
        if getattr(self, "_destroyed", False):
            return False
        self._refresh_editor_preview()
        return False

    def _on_adj_slider_changed(self, key, val):
        if self._syncing_adj_widgets:
            return
        self._begin_slider_undo(f"adj:{key}")
        self.adjustments[key] = val
        if key == "warmth":
            self.adj_labels[key].set_text(_isolate_ltr(f"{int(round(val)):+d}"))
        else:
            self.adj_labels[key].set_text(f"{int(round(val * 100))}%")
        self._schedule_debounced_preview()

    def _on_filter_intensity_changed(self, scale):
        if self._syncing_adj_widgets:
            return
        val = float(scale.get_value())
        self._begin_slider_undo("adj:filter_intensity")
        self.adjustments["filter_intensity"] = val
        if hasattr(self, "lbl_filter_intensity_val"):
            self.lbl_filter_intensity_val.set_text(f"{int(round(val * 100))}%")
        self._schedule_debounced_preview()

    def _sync_adjustment_widgets(self):
        self._syncing_adj_widgets = True
        for key, sc in self.adj_scales.items():
            val = self.adjustments.get(key, 0.0 if key == "warmth" else 1.0)
            sc.set_value(val)
            if key == "warmth":
                self.adj_labels[key].set_text(_isolate_ltr(f"{int(round(val)):+d}"))
            else:
                self.adj_labels[key].set_text(f"{int(round(val * 100))}%")
        fi = float(self.adjustments.get("filter_intensity", 1.0))
        if hasattr(self, "scale_filter_intensity"):
            self.scale_filter_intensity.set_value(fi)
        if hasattr(self, "lbl_filter_intensity_val"):
            self.lbl_filter_intensity_val.set_text(f"{int(round(fi * 100))}%")
        self._highlight_preset_btn(self.adjustments.get("filter", "original"))
        self._syncing_adj_widgets = False

    def _highlight_preset_btn(self, active_id):
        for pid, b in self.filter_preset_btns.items():
            if pid == active_id:
                b.add_css_class("sadeem-btn-active")
            else:
                b.remove_css_class("sadeem-btn-active")

    def _select_preset_filter(self, preset_id):
        self._push_history()
        self.adjustments["filter"] = preset_id
        self._highlight_preset_btn(preset_id)
        self._refresh_editor_preview()

    def _reset_adjustments(self):
        self._push_history()
        self.adjustments = editor.default_adjustments()
        self._sync_adjustment_widgets()
        self._refresh_editor_preview()

    # =========================================================================
    # SAVE / OVERWRITE / CLIPBOARD
    # =========================================================================
    def _build_final_edited_image(self):
        if self.base_image is None:
            return None
        return editor.composite_full_image(
            self.base_image, self.adjustments, self.strokes, self.straighten_angle
        )

    def _copy_current_to_clipboard(self):
        use_edited = self.edit_mode or self._has_edits()
        img = self._build_final_edited_image() if use_edited else self.base_image
        if img is None:
            return
        try:
            display = self.get_display() or Gdk.Display.get_default()
            editor.copy_pil_to_clipboard(img, display)
            self._toast(t("toast_copied" if use_edited else "toast_copied_viewer"))
        except Exception as exc:
            self._toast(t("toast_copy_err", err=str(exc)))

    def _save_copy_to_path(self, final_img, dest, fmt_name, close_after_save=False):
        if getattr(self, "_is_saving", False):
            return
        self._is_saving = True
        cur_path_snap = self.current_path

        def _worker():
            saved_path = None
            err = None
            new_exif = None
            try:
                saved_path = editor.save_pil_image(final_img, dest, fmt=fmt_name)
                if cur_path_snap and os.path.realpath(saved_path) == os.path.realpath(cur_path_snap):
                    new_exif = media.extract_exif_info(saved_path, pil_image=final_img)
            except Exception as exc:
                err = exc

            def _done():
                self._is_saving = False
                if getattr(self, "_destroyed", False):
                    return False
                if err is not None:
                    self._toast(t("toast_save_err", err=str(err)))
                    return False
                self._toast(t("toast_saved", name=os.path.basename(saved_path)))
                self.all_gallery_items = []
                if new_exif is not None and self.current_path and os.path.realpath(saved_path) == os.path.realpath(self.current_path):
                    self.current_exif = new_exif
                    self._populate_exif_views(self.current_exif)
                    self._update_bottom_meta()
                if close_after_save:
                    self._discard_all_edits()
                    self._force_closing = True
                    self.close()
                return False

            GLib.idle_add(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _open_save_copy_dialog(self, close_after_save=False):
        final_img = self._build_final_edited_image()
        if final_img is None or not self.current_path:
            return

        existing = getattr(self, "_save_copy_dialog", None)
        if existing is not None:
            existing.present()
            return

        folder = os.path.dirname(os.path.abspath(self.current_path))
        stem, orig_ext = os.path.splitext(os.path.basename(self.current_path))
        default_fmt_idx = 0
        if orig_ext.lower() in (".jpg", ".jpeg"):
            default_fmt_idx = 1
        elif orig_ext.lower() == ".webp":
            default_fmt_idx = 2

        formats = [("PNG", ".png"), ("JPEG", ".jpg"), ("WebP", ".webp")]

        dlg = Adw.Window(transient_for=self, modal=True)
        dlg.set_title(t("save_dialog_title"))
        dlg.set_default_size(420, -1)
        dlg.set_resizable(False)
        self._save_copy_dialog = dlg

        def _on_save_close(*_a):
            if getattr(self, "_save_copy_dialog", None) is dlg:
                self._save_copy_dialog = None
            return False

        dlg.connect("close-request", _on_save_close)

        tv = Adw.ToolbarView()
        dlg.set_content(tv)
        hb = Adw.HeaderBar()
        hb.set_show_start_title_buttons(False)
        hb.set_show_end_title_buttons(True)
        tv.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(14)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        tv.set_content(box)

        lbl_name = Gtk.Label(label=t("save_dialog_name"))
        lbl_name.add_css_class("drawer-subtle-label")
        lbl_name.set_halign(Gtk.Align.START)
        box.append(lbl_name)

        entry = Gtk.Entry()
        entry.set_text(f"{stem}_edited{formats[default_fmt_idx][1]}")
        entry.set_activates_default(True)
        box.append(entry)

        lbl_fmt = Gtk.Label(label=t("save_dialog_fmt"))
        lbl_fmt.add_css_class("drawer-subtle-label")
        lbl_fmt.set_halign(Gtk.Align.START)
        box.append(lbl_fmt)

        fmt_list = Gtk.StringList.new([f[0] for f in formats])
        dd_fmt = Gtk.DropDown(model=fmt_list)
        dd_fmt.set_selected(default_fmt_idx)

        def _on_fmt_changed(dd, _ps):
            idx = dd.get_selected()
            if 0 <= idx < len(formats):
                target_ext = formats[idx][1]
                updated = editor.sanitize_image_filename(
                    entry.get_text(), f"{stem}_edited{target_ext}", ext=target_ext
                )
                if updated != entry.get_text():
                    entry.set_text(updated)

        dd_fmt.connect("notify::selected", _on_fmt_changed)
        box.append(dd_fmt)

        btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btns.set_halign(Gtk.Align.END)
        btns.set_margin_top(6)
        box.append(btns)

        b_cancel = Gtk.Button(label=t("btn_cancel"))
        b_cancel.add_css_class("sadeem-btn")
        b_cancel.connect("clicked", lambda _b: dlg.close())
        btns.append(b_cancel)

        b_save = Gtk.Button(label=t("save_dialog_save"))
        b_save.add_css_class("sadeem-btn")
        b_save.add_css_class("sadeem-btn-active")

        def _do_save(*_a):
            idx = dd_fmt.get_selected()
            fmt_name, ext = formats[idx] if 0 <= idx < len(formats) else formats[0]
            fname = editor.sanitize_image_filename(
                entry.get_text(), f"{stem}_edited{ext}", ext=ext
            )
            dest = os.path.join(folder, fname)
            dlg.close()

            if os.path.exists(dest):
                responses = [
                    ("replace", t("btn_replace"), Adw.ResponseAppearance.DESTRUCTIVE),
                    ("cancel", t("btn_cancel"), Adw.ResponseAppearance.DEFAULT),
                ]

                def _on_overwrite_resp(rid):
                    if rid == "replace":
                        self._save_copy_to_path(
                            final_img, dest, fmt_name, close_after_save=close_after_save
                        )

                self._present_alert(
                    t("confirm_overwrite_title"),
                    t("confirm_overwrite_body", name=fname),
                    responses,
                    _on_overwrite_resp,
                )
            else:
                self._save_copy_to_path(
                    final_img, dest, fmt_name, close_after_save=close_after_save
                )

        def _on_dlg_key(_c, keyval, _kc, _st):
            if keyval == Gdk.KEY_Escape:
                dlg.close()
                return True
            return False

        kctrl = Gtk.EventControllerKey()
        kctrl.connect("key-pressed", _on_dlg_key)
        dlg.add_controller(kctrl)

        entry.connect("activate", _do_save)
        b_save.connect("clicked", _do_save)
        btns.append(b_save)
        dlg.set_default_widget(b_save)
        dlg.present()

    def _confirm_overwrite_original(self):
        if not self.current_path or self.base_image is None:
            return
        if self.current_is_raw:
            self._toast(t("overwrite_raw_note"))
            self._open_save_copy_dialog()
            return
        is_anim = bool(getattr(self.canvas, "anim_surfaces", None))
        if not editor.can_overwrite_in_place(self.current_path, is_animated=is_anim):
            self._open_save_copy_dialog()
            return

        fname = os.path.basename(self.current_path)
        responses = [
            ("overwrite", t("overwrite_confirm"), Adw.ResponseAppearance.DESTRUCTIVE),
            ("cancel", t("btn_cancel"), Adw.ResponseAppearance.DEFAULT),
        ]

        def _on_resp(rid):
            if rid != "overwrite" or getattr(self, "_is_saving", False):
                return
            self._is_saving = True
            base_snap = self.base_image.copy() if self.base_image is not None else None
            adj_snap = dict(self.adjustments)
            strokes_snap = [dict(s) for s in self.strokes]
            angle_snap = float(self.straighten_angle)
            target_path = self.current_path

            def _worker():
                final_img = None
                saved_path = None
                new_exif = None
                err = None
                try:
                    if base_snap is None:
                        return
                    final_img = editor.composite_full_image(base_snap, adj_snap, strokes_snap, angle_snap)
                    saved_path = editor.save_pil_image(final_img, target_path)
                    new_exif = media.extract_exif_info(saved_path, pil_image=final_img)
                except Exception as exc:
                    err = exc

                def _done():
                    self._is_saving = False
                    if getattr(self, "_destroyed", False):
                        return False
                    if err is not None:
                        self._toast(t("toast_save_err", err=str(err)))
                        return False
                    if final_img is None or not saved_path:
                        return False
                    self._reset_slider_undo_session()
                    self.current_path = saved_path
                    self.base_image = final_img
                    self._preview_cache_src = None
                    self._preview_cache_proxy = None
                    self.strokes = []
                    self.adjustments = editor.default_adjustments()
                    self._set_straighten_value(0.0)
                    self._sync_adjustment_widgets()
                    self.history.clear()
                    self._update_undo_redo_buttons()
                    self._refresh_editor_preview()
                    self.current_exif = new_exif or {}
                    self._populate_exif_views(self.current_exif)
                    self._update_bottom_meta()
                    self.all_gallery_items = []
                    self._toast(t("toast_saved", name=os.path.basename(saved_path)))
                    return False

                GLib.idle_add(_done)

            threading.Thread(target=_worker, daemon=True).start()

        self._present_alert(t("overwrite_title"), t("overwrite_body", name=fname), responses, _on_resp)


class SadeemGalleryApp(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )

    def do_startup(self):
        Adw.Application.do_startup(self)
        if i18n.is_rtl():
            Gtk.Widget.set_default_direction(Gtk.TextDirection.RTL)
        else:
            Gtk.Widget.set_default_direction(Gtk.TextDirection.LTR)
        self._install_css()
        self._register_standard_actions()

    def _register_standard_actions(self):
        about_act = Gio.SimpleAction.new("about", None)
        about_act.connect("activate", self._on_about)
        self.add_action(about_act)

        sc_act = Gio.SimpleAction.new("shortcuts", None)
        sc_act.connect("activate", self._on_shortcuts)
        self.add_action(sc_act)
        self.set_accels_for_action("app.shortcuts", ["F1", "<Primary>question"])

        quit_act = Gio.SimpleAction.new("quit", None)
        quit_act.connect("activate", lambda *_: self.quit())
        self.add_action(quit_act)
        self.set_accels_for_action("app.quit", ["<Primary>q", "<Primary>w"])

    def _on_about(self, *_args):
        dlg = Adw.AboutDialog(
            application_name=t("app_title"),
            application_icon="sadeem-gallery",
            version=APP_VERSION,
            developer_name="Sadeem OS",
            website="https://github.com/saifdiv432/sadeem-gallery",
        )
        dlg.present(self.get_active_window())

    def _on_shortcuts(self, *_args):
        win = Gtk.ShortcutsWindow(transient_for=self.get_active_window(), modal=True)
        sec = Gtk.ShortcutsSection(visible=True)
        grp = Gtk.ShortcutsGroup(title=t("app_title"), visible=True)
        for accel, lbl in [
            ("F1", t("menu_shortcuts")),
            ("<Primary>q", t("menu_quit")),
            ("<Primary>z", t("btn_undo")),
            ("<Primary><Shift>z", t("btn_redo")),
            ("<Primary>c", t("btn_copy")),
        ]:
            grp.append(Gtk.ShortcutsShortcut(accelerator=accel, title=lbl, visible=True))
        sec.append(grp)
        win.add_section(sec)
        win.present()

    def _install_css(self):
        swatch_rules = []
        for idx, (hx, _name) in enumerate(MARKUP_COLORS):
            swatch_rules.append(f".swatch-color-{idx} {{ background-color: {hx}; background-image: none; }}")
        full_css = SADEEM_CSS + "\n" + "\n".join(swatch_rules)

        display = Gdk.Display.get_default()
        if display:
            if os.path.isfile("/usr/share/sadeem-ui/sadeem-ui.css"):
                base_prov = Gtk.CssProvider()
                try:
                    base_prov.load_from_path("/usr/share/sadeem-ui/sadeem-ui.css")
                    Gtk.StyleContext.add_provider_for_display(
                        display, base_prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION - 1
                    )
                except Exception:
                    pass
            prov = Gtk.CssProvider()
            prov.load_from_string(full_css)
            Gtk.StyleContext.add_provider_for_display(
                display, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
            local_icons = os.path.abspath(os.path.join(APP_DIR, "..", "icons"))
            if os.path.isdir(local_icons):
                Gtk.IconTheme.get_for_display(display).add_search_path(local_icons)

    def do_activate(self):
        for win in self.get_windows():
            if isinstance(win, SadeemGalleryWindow) and win.root_stack.get_visible_child_name() == "gallery":
                win.present()
                return
        win = SadeemGalleryWindow(self)
        win.open_gallery_mode()
        win.present()

    def do_command_line(self, command_line):
        args = command_line.get_arguments()[1:]

        edit_path = None
        open_path = None

        if "--edit" in args:
            idx = args.index("--edit")
            if idx + 1 < len(args):
                edit_path = resolve_local_path(args[idx + 1])
        else:
            for a in args:
                if a.startswith("--edit="):
                    edit_path = resolve_local_path(a.split("=", 1)[1])
                    break

        if not edit_path:
            for a in args:
                if not a.startswith("-"):
                    cand = resolve_local_path(a)
                    if cand and os.path.isfile(cand):
                        open_path = cand
                        break

        target_path = edit_path or open_path
        is_edit = bool(edit_path)

        if target_path and os.path.isfile(target_path):
            if media.is_video_file(target_path):
                if is_edit:
                    launch_video_editor(target_path)
                else:
                    launch_video_player(target_path)
                return 0

            target_real = os.path.realpath(target_path)
            # Focus matching window if already open
            for win in self.get_windows():
                if isinstance(win, SadeemGalleryWindow) and win.current_path:
                    if os.path.realpath(win.current_path) == target_real:
                        if is_edit:
                            if win.base_image is not None:
                                win._set_edit_mode(True)
                            else:
                                win._pending_enter_edit = True
                        win.present()
                        return 0

            # Create new window for distinct image file
            win = SadeemGalleryWindow(self)
            win.opened_in_edit_mode = is_edit
            win._pending_enter_edit = is_edit
            win.open_file_directly(target_path)
            win.present()
            return 0

        # No file specified: focus existing gallery window or open a new one
        for win in self.get_windows():
            if isinstance(win, SadeemGalleryWindow) and win.root_stack.get_visible_child_name() == "gallery":
                win.present()
                return 0

        win = SadeemGalleryWindow(self)
        win.open_gallery_mode()
        win.present()
        return 0


def main():
    GLib.set_prgname(APP_ID)
    app = SadeemGalleryApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
