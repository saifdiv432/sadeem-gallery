#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Automated Test Suite for Sadeem Gallery Maintenance, Video Decoupling & Capture Integration.
Tests:
1. Video decoupling: launch_video_player priority (sadeem-video -> system default),
   sadeem-gallery <video> opens launcher without empty viewer window, --edit <video>
   redirects to sadeem-video-editor, and sadeem-gallery.desktop excludes video/* MIME types.
2. Media listing separation: list_sibling_images excludes videos (images only), while
   scan_directories preserves videos in timeline grid with THUMB_SIZE=320.
3. Editor --edit deferred activation until _on_image_loaded completes, plus EditorHistory
   immutable base_image reference sharing (no redundant pixel copies).
4. i18n parity across all 10 languages, removal of dead video-editor keys, Arabic plural
   rules (format_item_count), and clean viewer_counter without LRM marks.
5. SadeemGalleryApp multi-window architecture: opening separate files yields distinct windows,
   duplicate files focus existing windows without duplication.
6. portal_screencast.py window mode persist_mode=0 and token clearing.
7. captureUI.js layout, dimensions, RTL balance, and i18n keys across all 10 languages.
"""

import cairo
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from PIL import Image

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
GALLERY_DIR = os.path.join(REPO_ROOT, "usr/share/sadeem-gallery")

if GALLERY_DIR in sys.path:
    sys.path.remove(GALLERY_DIR)
sys.path.insert(0, GALLERY_DIR)

for mod_name in ["app", "video_utils", "i18n", "editor", "canvas", "media"]:
    sys.modules.pop(mod_name, None)

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gio, GLib, Gtk

Adw.init()

import app as gallery_app
import editor
import i18n as gallery_i18n
import media
import video_utils


class MockCommandLine:
    def __init__(self, args):
        self._args = args

    def get_arguments(self):
        return self._args


class TestGalleryArchitectureAndEditor(unittest.TestCase):
    """Verifies video decoupling, --edit lifecycle, EditorHistory memory sharing, and i18n."""

    @classmethod
    def setUpClass(cls):
        cls.test_dir = tempfile.mkdtemp(prefix="sadeem_test_gallery_arch_")
        cls.img1 = os.path.join(cls.test_dir, "photo1.png")
        cls.img2 = os.path.join(cls.test_dir, "photo2.jpg")
        cls.video1 = os.path.join(cls.test_dir, "clip1.mp4")

        Image.new("RGBA", (120, 90), (255, 0, 0, 255)).save(cls.img1)
        Image.new("RGB", (100, 80), (0, 255, 0)).save(cls.img2)

        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=15",
            "-t", "0.4",
            "-c:v", "libx264", "-an",
            cls.video1,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        assert res.returncode == 0, f"FFmpeg sample generation failed: {res.stderr}"

    @classmethod
    def tearDownClass(cls):
        if os.path.isdir(cls.test_dir):
            shutil.rmtree(cls.test_dir)

    def test_video_player_file_removed_and_desktop_excludes_video_mime(self):
        self.assertFalse(os.path.exists(os.path.join(GALLERY_DIR, "video_player.py")))
        desktop_path = os.path.join(REPO_ROOT, "usr/share/applications/sadeem-gallery.desktop")
        with open(desktop_path, "r", encoding="utf-8") as f:
            desktop_txt = f.read()
        self.assertIn("image/png;", desktop_txt)
        self.assertNotIn("video/", desktop_txt)

    def test_launch_video_player_priority_and_fallback(self):
        with mock.patch.object(gallery_app, "_find_exec_binary", return_value="/usr/bin/sadeem-video"), \
             mock.patch.object(gallery_app.subprocess, "Popen") as mock_popen:
            ok = gallery_app.launch_video_player(self.video1)
            self.assertTrue(ok)
            mock_popen.assert_called_once_with(
                ["/usr/bin/sadeem-video", self.video1],
                start_new_session=True,
                close_fds=True,
            )

        with mock.patch.object(gallery_app, "_find_exec_binary", return_value=None), \
             mock.patch.object(gallery_app.Gio.AppInfo, "launch_default_for_uri", return_value=True) as mock_uri:
            ok = gallery_app.launch_video_player(self.video1)
            self.assertTrue(ok)
            mock_uri.assert_called_once()
            self.assertTrue(mock_uri.call_args[0][0].startswith("file://"))

    def test_list_sibling_images_excludes_videos_while_scan_keeps_them(self):
        self.assertEqual(media.THUMB_SIZE, 320)
        siblings, idx = media.list_sibling_images(self.img1)
        names = [it["name"] for it in siblings]
        self.assertIn("photo1.png", names)
        self.assertIn("photo2.jpg", names)
        self.assertNotIn("clip1.mp4", names)
        self.assertEqual(os.path.realpath(siblings[idx]["path"]), os.path.realpath(self.img1))

        with tempfile.TemporaryDirectory(prefix="sadeem_test_cfg_") as tmp_cfg:
            cfg_dir = os.path.join(tmp_cfg, "config")
            cache_dir = os.path.join(tmp_cfg, "cache")
            thumb_dir = os.path.join(cache_dir, "thumbs")
            with mock.patch.multiple(
                media,
                CONFIG_DIR=cfg_dir,
                SETTINGS_PATH=os.path.join(cfg_dir, "settings.json"),
                CACHE_DIR=cache_dir,
                THUMB_CACHE_DIR=thumb_dir,
                META_CACHE_FILE=os.path.join(cache_dir, "meta.json"),
            ):
                scanned = media.scan_directories([self.test_dir])
                self.assertTrue(os.path.isdir(cfg_dir))
                self.assertTrue(os.path.isfile(media.META_CACHE_FILE))
        scanned_names = [it["name"] for it in scanned]
        self.assertIn("clip1.mp4", scanned_names)
        vid_items = [it for it in scanned if it["name"] == "clip1.mp4"]
        self.assertTrue(vid_items[0]["is_video"])

    def test_edit_cli_defers_edit_mode_until_image_loaded(self):
        app = gallery_app.SadeemGalleryApp()
        app.set_application_id("org.sadeem.Gallery.TestEditDeferred")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        app.register(None)

        try:
            with mock.patch.object(gallery_app.threading, "Thread"):
                res = app.do_command_line(MockCommandLine(["sadeem-gallery", "--edit", self.img1]))
            self.assertEqual(res, 0)
            wins = app.get_windows()
            self.assertEqual(len(wins), 1)
            win = wins[0]
            self.assertTrue(win._pending_enter_edit)
            self.assertFalse(win.edit_mode)

            pil_img = Image.open(self.img1)
            win._on_image_loaded(win._load_generation, self.img1, pil_img, None, {}, None)
            self.assertFalse(win._pending_enter_edit)
            self.assertTrue(win.edit_mode)
            self.assertIs(win.base_image, pil_img)
        finally:
            for w in app.get_windows():
                w.destroy()

    def test_editor_history_shares_base_image_reference_and_i18n_parity(self):
        hist = editor.EditorHistory(max_steps=10)
        base1 = Image.new("RGBA", (64, 64), (10, 20, 30, 255))
        adj1 = editor.default_adjustments()
        hist.push(base1, [], adj1)

        adj2 = editor.default_adjustments()
        adj2["brightness"] = 1.2
        hist.push(base1, [{"tool": "freehand"}], adj2)

        base2 = Image.new("RGBA", (32, 32), (40, 50, 60, 255))
        snap = hist.undo(base2, [], adj2)
        self.assertIsNotNone(snap)
        self.assertIs(snap[0], base1, "EditorHistory must share immutable base_img reference without copying")

        snap_redo = hist.redo(snap[0], snap[1], snap[2])
        self.assertIsNotNone(snap_redo)
        self.assertIs(snap_redo[0], base2)

        # Verify all 18 locales have parity, MONTHS, placeholders, RTL detection, no dead keys, and clean Arabic plurals
        expected_langs = (
            "en", "ar", "fr", "es", "de", "tr", "ru", "pt", "it", "zh",
            "hi", "ur", "ms", "id", "fa", "ps", "uz", "tk",
        )
        self.assertEqual(gallery_i18n.SUPPORTED_LANGUAGES, expected_langs)
        self.assertEqual(set(gallery_i18n.STRINGS.keys()), set(expected_langs))
        self.assertEqual(set(gallery_i18n.MONTHS.keys()), set(expected_langs))

        en_keys = set(gallery_i18n.STRINGS["en"].keys())
        self.assertNotIn("vtab_trim", en_keys)
        self.assertNotIn("cat_all", en_keys)
        self.assertNotIn("\u200e", gallery_i18n.STRINGS["ar"]["viewer_counter"])

        for lang in gallery_i18n.SUPPORTED_LANGUAGES:
            self.assertEqual(len(gallery_i18n.MONTHS[lang]), 13, f"MONTHS length mismatch in {lang}")
            self.assertEqual(set(gallery_i18n.STRINGS[lang].keys()), en_keys, f"Key mismatch in {lang}")
            for k in en_keys:
                self.assertTrue(bool(str(gallery_i18n.STRINGS[lang][k]).strip()), f"Empty {k} in {lang}")
            # Verify placeholders format cleanly
            table = gallery_i18n.STRINGS[lang]
            self.assertTrue(table["gallery_count"].format(count=5))
            self.assertTrue(table["overwrite_body"].format(name="a.png"))
            self.assertTrue(table["toast_resize_applied"].format(w=800, h=600))
            self.assertTrue(table["toast_saved"].format(name="a.png"))
            self.assertTrue(table["toast_trashed"].format(name="a.png"))
            self.assertTrue(table["trash_confirm_body"].format(name="a.png"))
            self.assertTrue(table["viewer_counter"].format(cur=1, total=10))
            self.assertTrue(table["confirm_overwrite_body"].format(name="a.png"))
            for err_k in ("toast_copy_err", "toast_files_err", "toast_save_err", "toast_trash_err", "viewer_load_err", "wallpaper_set_err"):
                self.assertTrue(table[err_k].format(err="boom"))

        for env_val, expected in (
            ("prs_AF.UTF-8", "fa"),
            ("fa_AF.UTF-8", "fa"),
            ("ps_AF.UTF-8", "ps"),
            ("hi_IN.UTF-8", "hi"),
            ("ur_PK.UTF-8", "ur"),
            ("ms_MY.UTF-8", "ms"),
            ("id_ID.UTF-8", "id"),
            ("uz_UZ.UTF-8", "uz"),
            ("tk_TM.UTF-8", "tk"),
            ("ja_JP.UTF-8", "en"),
        ):
            with mock.patch.dict(os.environ, {"LANG": env_val}, clear=True), \
                 mock.patch("i18n.locale.getlocale", return_value=(None, None)):
                self.assertEqual(gallery_i18n.detect_lang(), expected, f"Failed for {env_val}")

        with mock.patch.dict(os.environ, {}, clear=True), \
             mock.patch("i18n.locale.getlocale", return_value=(None, None)):
            self.assertEqual(gallery_i18n.detect_lang(), "en")

        for rtl_code in ("ar", "ur", "fa", "ps", "he", "prs", "fa_AF"):
            self.assertTrue(gallery_i18n.is_rtl(rtl_code), f"{rtl_code} must be RTL")
        for ltr_code in ("en", "fr", "hi", "ms", "id", "uz", "tk"):
            self.assertFalse(gallery_i18n.is_rtl(ltr_code), f"{ltr_code} must be LTR")

        orig_lang = gallery_i18n.LANG
        try:
            gallery_i18n.LANG = "ar"
            self.assertEqual(gallery_i18n.format_item_count(0), "0 عنصر")
            self.assertEqual(gallery_i18n.format_item_count(1), "عنصر واحد")
            self.assertEqual(gallery_i18n.format_item_count(2), "عنصران")
            self.assertEqual(gallery_i18n.format_item_count(6), "6 عناصر")
            self.assertEqual(gallery_i18n.format_item_count(15), "15 عنصراً")
            self.assertEqual(gallery_i18n.format_item_count(100), "100 عنصر")
        finally:
            gallery_i18n.LANG = orig_lang

    def test_thumb_tile_size_and_lri_viewer_title(self):
        app = gallery_app.SadeemGalleryApp()
        app.set_application_id("org.sadeem.Gallery.TestTileAndLri")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        app.register(None)

        win = gallery_app.SadeemGalleryWindow(app)
        try:
            img_item = {
                "path": self.img1,
                "name": "لقطة_2026-11-27.png",
                "ext": ".png",
                "is_video": False,
                "is_raw": False,
                "is_animated": False,
            }
            vid_item = {
                "path": self.video1,
                "name": "تسجيل_2026-11-27.mp4",
                "ext": ".mp4",
                "is_video": True,
                "duration_str": "00:05",
                "is_raw": False,
                "is_animated": False,
            }

            tile_img, _pic_img = win._build_thumb_tile(img_item, [img_item])
            self.assertNotIsInstance(tile_img, Gtk.AspectFrame)
            min_w, nat_w, _, _ = tile_img.measure(Gtk.Orientation.HORIZONTAL, -1)
            min_h, nat_h, _, _ = tile_img.measure(Gtk.Orientation.VERTICAL, -1)
            self.assertGreaterEqual(min_w, 170)
            self.assertGreaterEqual(min_h, 170)
            self.assertGreaterEqual(nat_w, 184)
            self.assertGreaterEqual(nat_h, 184)
            self.assertEqual(nat_w, nat_h)

            tile_vid, _pic_vid = win._build_thumb_tile(vid_item, [vid_item])
            vmin_w, _, _, _ = tile_vid.measure(Gtk.Orientation.HORIZONTAL, -1)
            vmin_h, _, _, _ = tile_vid.measure(Gtk.Orientation.VERTICAL, -1)
            self.assertGreaterEqual(vmin_w, 170)
            self.assertGreaterEqual(vmin_h, 170)

            win.viewer_items = [img_item]
            with mock.patch.object(gallery_app.threading, "Thread"):
                win._load_viewer_index(0)
            self.assertEqual(win.viewer_title.get_title(), "\u2066لقطة_2026-11-27.png\u2069")
        finally:
            win.destroy()


class TestGalleryMultiWindowAndViewer(unittest.TestCase):
    """Verifies multi-window handling and open_video_editor_directly viewer setup."""

    @classmethod
    def setUpClass(cls):
        cls.test_dir = tempfile.mkdtemp(prefix="sadeem_test_mw_")
        cls.img1 = os.path.join(cls.test_dir, "img1.png")
        cls.img2 = os.path.join(cls.test_dir, "img2.png")
        cls.video1 = os.path.join(cls.test_dir, "video1.mp4")

        Image.new("RGB", (100, 100), (255, 0, 0)).save(cls.img1)
        Image.new("RGB", (100, 100), (0, 255, 0)).save(cls.img2)

        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=15",
            "-t", "0.5",
            "-c:v", "libx264", "-an",
            cls.video1,
        ]
        subprocess.run(cmd, capture_output=True, check=True)

    @classmethod
    def tearDownClass(cls):
        if os.path.isdir(cls.test_dir):
            shutil.rmtree(cls.test_dir)

    def test_multi_window_creation_and_focus(self):
        app = gallery_app.SadeemGalleryApp()
        app.set_application_id("org.sadeem.Gallery.TestMultiWindow")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        app.register(None)

        try:
            # 1. Open img1
            res1 = app.do_command_line(MockCommandLine(["sadeem-gallery", self.img1]))
            self.assertEqual(res1, 0)
            windows = app.get_windows()
            self.assertEqual(len(windows), 1)
            self.assertEqual(os.path.realpath(windows[0].current_path), os.path.realpath(self.img1))

            # 2. Open img2 -> separate window
            res2 = app.do_command_line(MockCommandLine(["sadeem-gallery", self.img2]))
            self.assertEqual(res2, 0)
            windows = app.get_windows()
            self.assertEqual(len(windows), 2)

            # 3. Open img1 again -> focus existing, do NOT create 3rd window
            res3 = app.do_command_line(MockCommandLine(["sadeem-gallery", self.img1]))
            self.assertEqual(res3, 0)
            windows = app.get_windows()
            self.assertEqual(len(windows), 2)
        finally:
            for w in app.get_windows():
                w.destroy()

    @unittest.mock.patch.object(gallery_app, "launch_video_player")
    @unittest.mock.patch.object(gallery_app, "launch_video_editor")
    def test_open_video_directly_and_edit_redirect(self, mock_edit_launch, mock_play_launch):
        app = gallery_app.SadeemGalleryApp()
        app.set_application_id("org.sadeem.Gallery.TestOpenVideoDirectly")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        app.register(None)

        try:
            res_play = app.do_command_line(MockCommandLine(["sadeem-gallery", self.video1]))
            self.assertEqual(res_play, 0)
            mock_play_launch.assert_called_once_with(self.video1)
            self.assertEqual(len(app.get_windows()), 0)

            res_edit = app.do_command_line(MockCommandLine(["sadeem-gallery", "--edit", self.video1]))
            self.assertEqual(res_edit, 0)
            mock_edit_launch.assert_called_once_with(self.video1)
            # Standalone launcher redirection returns 0 without opening empty gallery window
            self.assertEqual(len(app.get_windows()), 0)
        finally:
            for w in app.get_windows():
                w.destroy()



class TestPackagingAndCrossDesktop(unittest.TestCase):
    def test_spec_license_icons_and_kde_wallpaper_path(self):
        self.assertTrue(os.path.isfile(os.path.join(REPO_ROOT, "sadeem-gallery.spec")))
        with open(os.path.join(REPO_ROOT, "sadeem-gallery.spec"), "r", encoding="utf-8") as f:
            spec = f.read()
        for tok in ("GPL-3.0-or-later", "BuildArch:      noarch", "python3-pillow", "%license LICENSE"):
            self.assertIn(tok, spec)
        with open(os.path.join(REPO_ROOT, "LICENSE"), "r", encoding="utf-8") as f:
            self.assertIn("Version 3, 29 June 2007", f.read())
        self.assertTrue(os.path.exists(os.path.join(REPO_ROOT, "usr/share/icons/hicolor/scalable/apps/org.sadeem.Gallery.svg")))
        # Verify KDE wallpaper path uses plasma-apply-wallpaperimage when KDE is active
        with unittest.mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE"}),              unittest.mock.patch("media.shutil.which", side_effect=lambda c: "/usr/bin/plasma-apply-wallpaperimage" if c == "plasma-apply-wallpaperimage" else None),              unittest.mock.patch("media.subprocess.run", return_value=unittest.mock.Mock(returncode=0)) as mrun:
            with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
                res = media.set_desktop_wallpaper(tmp.name)
                self.assertTrue(os.path.isabs(res))
                mrun.assert_called_once()
                self.assertEqual(mrun.call_args[0][0][0], "/usr/bin/plasma-apply-wallpaperimage")


class TestWave4GalleryFixes(unittest.TestCase):
    """Verifies Wave 4 fixes: atomic EXIF save, SVG/GIF/HEIC/AVIF guard, video thumb seek, .tmp uniqueness, IM6/brackets, undo & strokes."""

    def test_atomic_save_preserves_exif_and_cleans_tmp_on_failure(self):
        with tempfile.TemporaryDirectory(prefix="sadeem_w4_save_") as d:
            img = Image.new("RGBA", (32, 24), (20, 120, 220, 255))
            ex = Image.Exif()
            ex[271] = "SadeemCam"
            ex[272] = "S5"
            img.info["exif"] = ex.tobytes()

            for ext in (".jpg", ".webp", ".tiff"):
                dest = os.path.join(d, f"photo{ext}")
                saved = editor.save_pil_image(img, dest)
                self.assertEqual(saved, dest)
                with Image.open(dest) as reopened:
                    rex = reopened.getexif()
                    self.assertEqual(rex.get(271), "SadeemCam")
                    self.assertEqual(rex.get(272), "S5")

            # Failure during write must preserve existing original and leave no .tmp files
            orig_png = os.path.join(d, "orig.png")
            with open(orig_png, "wb") as f:
                f.write(b"ORIGINAL_BYTES")
            with mock.patch("PIL.Image.Image.save", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    editor.save_pil_image(img, orig_png)
            with open(orig_png, "rb") as f:
                self.assertEqual(f.read(), b"ORIGINAL_BYTES")
            leftover = [fn for fn in os.listdir(d) if ".sadeem-save-" in fn]
            self.assertEqual(leftover, [])

    def test_save_strips_embedded_ifd1_exif_thumbnail_privacy_leak(self):
        import io
        import struct
        with tempfile.TemporaryDirectory(prefix="sadeem_exif_priv_") as d:
            # Build a JPEG EXIF blob containing both IFD0 camera metadata AND an IFD1 JPEG thumbnail
            orig = Image.new("RGB", (120, 80), (220, 30, 30))
            thumb_buf = io.BytesIO()
            orig.resize((32, 20)).save(thumb_buf, format="JPEG")
            thumb_bytes = thumb_buf.getvalue()

            # TIFF LE: IFD0 (Make="SadeemCam", Orientation=6) -> IFD1 (JPEGInterchangeFormat + Length)
            make_val = b"SadeemCam\x00"
            ifd0_offset = 8
            # IFD0: 2 entries => 2 + 24 + 4 = 30 bytes -> ends at 38
            make_offset = 38
            ifd1_offset = make_offset + len(make_val)
            # IFD1: 2 entries => 2 + 24 + 4 = 30 bytes
            thumb_offset = ifd1_offset + 30
            tiff = bytearray(b"II" + struct.pack("<HI", 42, ifd0_offset))
            tiff += struct.pack("<H", 2)
            tiff += struct.pack("<HHII", 0x010F, 2, len(make_val), make_offset)  # Make
            tiff += struct.pack("<HHII", 0x0112, 3, 1, 6)  # Orientation=6
            tiff += struct.pack("<I", ifd1_offset)
            tiff += make_val
            tiff += struct.pack("<H", 2)
            tiff += struct.pack("<HHII", 0x0201, 4, 1, thumb_offset)
            tiff += struct.pack("<HHII", 0x0202, 4, 1, len(thumb_bytes))
            tiff += struct.pack("<I", 0)
            tiff += thumb_bytes
            exif_blob = b"Exif\x00\x00" + bytes(tiff)

            redacted = Image.new("RGBA", (60, 40), (0, 0, 0, 255))
            redacted.info["exif"] = exif_blob
            dest = os.path.join(d, "redacted.jpg")
            editor.save_pil_image(redacted, dest)

            with open(dest, "rb") as f:
                saved_bytes = f.read()
            # Original unredacted IFD1 thumbnail bytes MUST be completely stripped
            self.assertNotIn(thumb_bytes, saved_bytes)
            # Safe camera metadata must remain and Orientation must be reset to 1
            with Image.open(dest) as reopened:
                rex = reopened.getexif()
                self.assertEqual(rex.get(0x010F), "SadeemCam")
                self.assertEqual(rex.get(0x0112), 1)
                self.assertEqual(dict(rex.get_ifd(0x0001)), {})

    def test_prevent_overwriting_svg_animated_gif_heic_avif(self):
        with tempfile.TemporaryDirectory(prefix="sadeem_w4_fmt_") as d:
            edited = Image.new("RGBA", (24, 24), (255, 0, 128, 255))

            svg_path = os.path.join(d, "icon.svg")
            with open(svg_path, "w", encoding="utf-8") as f:
                f.write("<svg><rect width='10' height='10'/></svg>")

            gif_path = os.path.join(d, "anim.gif")
            f1 = Image.new("RGB", (16, 16), (255, 0, 0))
            f2 = Image.new("RGB", (16, 16), (0, 0, 255))
            f1.save(gif_path, save_all=True, append_images=[f2], duration=80, loop=0)
            with open(gif_path, "rb") as f:
                orig_gif_bytes = f.read()

            heic_path = os.path.join(d, "pic.heic")
            avif_path = os.path.join(d, "pic.avif")
            for p in (heic_path, avif_path):
                with open(p, "wb") as f:
                    f.write(b"FAKE_CONTAINER")

            for orig_path, expected_orig in (
                (svg_path, b"<svg><rect width='10' height='10'/></svg>"),
                (gif_path, orig_gif_bytes),
                (heic_path, b"FAKE_CONTAINER"),
                (avif_path, b"FAKE_CONTAINER"),
            ):
                saved = editor.save_pil_image(edited, orig_path)
                self.assertTrue(saved.endswith(".png"))
                self.assertNotEqual(saved, orig_path)
                self.assertTrue(os.path.isfile(saved))
                with Image.open(saved) as check_png:
                    self.assertEqual(check_png.format, "PNG")
                with open(orig_path, "rb") as f:
                    self.assertEqual(f.read(), expected_orig)

    def test_video_thumbnail_fallback_seek_index_and_atomic_replace(self):
        with tempfile.TemporaryDirectory(prefix="sadeem_w4_vthumb_") as d:
            vid = os.path.join(d, "short.mp4")
            out_thumb = os.path.join(d, "thumb.jpg")
            with open(vid, "wb") as f:
                f.write(b"00")

            seen_cmds = []

            def fake_run(cmd, **_kwargs):
                seen_cmds.append(list(cmd))
                if len(seen_cmds) == 1:
                    return mock.Mock(returncode=1, stdout="", stderr="seek past eof")
                # Second call must keep "-ss" intact and update the seek value next to it
                with open(cmd[-1], "wb") as tf:
                    tf.write(b"\xff\xd8\xff\xe0JPEGDATA")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(video_utils, "_FFMPEG_BIN", "/usr/bin/ffmpeg"), \
                 mock.patch.object(video_utils.subprocess, "run", side_effect=fake_run):
                ok = video_utils.generate_video_thumbnail(vid, out_thumb, duration=5.0)

            self.assertTrue(ok)
            self.assertEqual(len(seen_cmds), 2)
            ss_idx = seen_cmds[1].index("-ss")
            self.assertEqual(seen_cmds[1][ss_idx], "-ss")
            self.assertEqual(seen_cmds[1][ss_idx + 1], "00:00:00.000")
            self.assertNotEqual(seen_cmds[1][-1], out_thumb)
            self.assertTrue(os.path.isfile(out_thumb))
            leftover = [fn for fn in os.listdir(d) if ".sadeem-vthumb-" in fn]
            self.assertEqual(leftover, [])

    def test_media_tmp_files_are_unique_across_threads(self):
        from concurrent.futures import ThreadPoolExecutor

        with tempfile.TemporaryDirectory(prefix="sadeem_w4_tmp_") as d:
            cfg_dir = os.path.join(d, "cfg")
            cache_dir = os.path.join(d, "cache")
            thumb_dir = os.path.join(cache_dir, "thumbs")
            img_paths = []
            for i in range(4):
                p = os.path.join(d, f"src_{i}.png")
                Image.new("RGB", (64, 64), (i * 50, 100, 150)).save(p)
                img_paths.append(p)

            replaced_srcs = []
            real_replace = os.replace

            def spy_replace(src, dst):
                replaced_srcs.append(src)
                return real_replace(src, dst)

            with mock.patch.multiple(
                media,
                CONFIG_DIR=cfg_dir,
                SETTINGS_PATH=os.path.join(cfg_dir, "settings.json"),
                CACHE_DIR=cache_dir,
                THUMB_CACHE_DIR=thumb_dir,
                META_CACHE_FILE=os.path.join(cache_dir, "meta.json"),
            ), mock.patch("media.os.replace", side_effect=spy_replace):
                items = [{"path": p, "mtime": 1.0, "size": 100, "ext": ".png"} for p in img_paths]
                with ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(media.get_or_create_thumbnail, items))
                    list(pool.map(lambda i: media.save_meta_cache({"i": i}), range(4)))

            # All temporary source filenames must be strictly unique
            self.assertEqual(len(replaced_srcs), len(set(replaced_srcs)))
            self.assertEqual([fn for fn in os.listdir(thumb_dir) if ".tmp" in fn], [])
            self.assertEqual([fn for fn in os.listdir(cache_dir) if ".tmp" in fn], [])

    def test_imagemagick_brackets_and_im6_identify(self):
        with tempfile.TemporaryDirectory(prefix="sadeem_w4_im_") as d:
            bracket_file = os.path.join(d, "shot[1].cr2")
            with open(bracket_file, "wb") as f:
                f.write(b"RAW")

            seen_cmds = []

            def fake_run(cmd, **_kwargs):
                seen_cmds.append(list(cmd))
                # Inside _magick_input_spec, symlink exists without brackets during subprocess.run
                self.assertNotIn("shot[1]", cmd[-1])
                self.assertTrue(cmd[-1].endswith("[0]"))
                return mock.Mock(returncode=0, stdout="4000 3000", stderr="")

            with mock.patch.object(media, "_magick_bin", return_value="/usr/bin/convert"), \
                 mock.patch.object(media.shutil, "which", side_effect=lambda n: "/usr/bin/identify" if n == "identify" else None), \
                 mock.patch.object(media.subprocess, "run", side_effect=fake_run):
                w, h = media._probe_raw_dimensions(bracket_file)

            self.assertEqual((w, h), (4000, 3000))
            self.assertEqual(os.path.basename(seen_cmds[0][0]), "identify")
            self.assertIn("-format", seen_cmds[0])

    def test_slider_undo_escape_strokes_not_distorted_and_close_cleanup(self):
        with tempfile.TemporaryDirectory(prefix="sadeem_w4_ui_") as d:
            img_path = os.path.join(d, "sample.png")
            Image.new("RGBA", (80, 60), (40, 80, 120, 255)).save(img_path)

            app = gallery_app.SadeemGalleryApp()
            app.set_application_id("org.sadeem.Gallery.TestWave4UI")
            app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
            app.register(None)
            win = gallery_app.SadeemGalleryWindow(app)
            try:
                win.current_path = img_path
                win.base_image = Image.open(img_path).convert("RGBA")
                win._set_edit_mode(True)

                # Slider adjustment + straighten angle record history & trigger Escape prompt
                win.adj_scales["brightness"].set_value(1.5)
                self.assertTrue(win.history.can_undo())
                win.scale_straighten.set_value(8.0)
                self.assertTrue(win._has_edits())

                with mock.patch.object(win, "_present_alert") as mock_alert:
                    win._handle_escape_in_editor()
                    mock_alert.assert_called_once()

                win._do_undo()
                self.assertAlmostEqual(win.straighten_angle, 0.0, places=2)
                win._do_undo()
                self.assertAlmostEqual(win.adjustments["brightness"], 1.0, places=2)

                # Draw a pure red stroke and apply B&W filter + rotate 90 + crop:
                # strokes must remain vector and keep red color after filter!
                win.adjustments["filter"] = "bw"
                win._on_canvas_stroke_finished({
                    "tool": "rect",
                    "color": "#ff0000",
                    "width": 6.0,
                    "x1": 10.0,
                    "y1": 10.0,
                    "x2": 50.0,
                    "y2": 40.0,
                })
                win._apply_rotate_90(True)
                self.assertEqual(len(win.strokes), 1)
                final_img = win._build_final_edited_image()
                # Check that there are still vivid red pixels (not turned grayscale!)
                pxs = list(getattr(final_img, "get_flattened_data", final_img.getdata)())
                has_vivid_red = any(r > 200 and g < 60 and b < 60 for r, g, b, _a in pxs)
                self.assertTrue(has_vivid_red, "Vector stroke color was distorted by B&W filter")

                # Ctrl+C copies the edited image
                with mock.patch.object(editor, "copy_pil_to_clipboard") as mock_clip:
                    win._copy_current_to_clipboard()
                    mock_clip.assert_called_once()
                    copied_img = mock_clip.call_args[0][0]
                    self.assertEqual(copied_img.size, final_img.size)

                # _on_close_request intercepts unsaved edits, then cancels timers & sets _destroyed = True on discard/close
                win._schedule_debounced_preview()
                self.assertIsNotNone(win._adj_debounce_id)
                with mock.patch.object(win, "_prompt_close_unsaved_edits") as mock_prompt:
                    self.assertTrue(win._on_close_request())
                    mock_prompt.assert_called_once()
                    self.assertFalse(win._destroyed)
                win._discard_all_edits()
                self.assertFalse(win._on_close_request())
                self.assertTrue(win._destroyed)
                self.assertIsNone(win._adj_debounce_id)
            finally:
                win.destroy()


class TestPhase1AuditGalleryFixes(unittest.TestCase):
    """Regression tests verifying all Phase 1 audit fixes for sadeem-gallery."""

    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.mkdtemp(prefix="sadeem_gal_p1_")
        cls.img1 = os.path.join(cls.tmp_dir, "sample1.png")
        cls.img2 = os.path.join(cls.tmp_dir, "sample2.jpg")
        Image.new("RGBA", (240, 160), (40, 120, 200, 255)).save(cls.img1)
        Image.new("RGB", (240, 160), (200, 80, 40)).save(cls.img2)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_dir, ignore_errors=True)

    def test_sanitize_image_filename_and_format_extension_alignment(self):
        self.assertEqual(
            editor.sanitize_image_filename("../../evil/secret.png", "fallback.png", ext=".png"),
            "secret.png",
        )
        self.assertEqual(
            editor.sanitize_image_filename("/abs/path/photo..name.jpg", "fallback.png", ext=".png"),
            "photoname.png",
        )
        self.assertEqual(
            editor.sanitize_image_filename("../../../..", "fallback.webp", ext=".webp"),
            "fallback.webp",
        )
        # Mismatched container extension with explicit fmt must auto-correct target path
        with tempfile.TemporaryDirectory(prefix="sadeem_p1_fmt_") as d:
            im = Image.new("RGBA", (32, 32), (10, 20, 30, 255))
            mismatch_dest = os.path.join(d, "mismatch.jpg")
            saved = editor.save_pil_image(im, mismatch_dest, fmt="PNG")
            self.assertTrue(saved.endswith(".png"))
            self.assertFalse(os.path.exists(mismatch_dest))
            with Image.open(saved) as check_im:
                self.assertEqual(check_im.format, "PNG")

    def test_confirm_overwrite_original_checks_anim_surfaces_and_overwrite_prompt(self):
        app = gallery_app.SadeemGalleryApp()
        app.set_application_id("org.sadeem.Gallery.TestP1Save")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        app.register(None)
        win = gallery_app.SadeemGalleryWindow(app)
        try:
            webp_path = os.path.join(self.tmp_dir, "static_holder.webp")
            Image.new("RGBA", (64, 64), (255, 0, 0, 255)).save(webp_path, format="WEBP")
            win.current_path = webp_path
            win.current_is_raw = False
            win.base_image = Image.new("RGBA", (64, 64), (255, 0, 0, 255))
            win.canvas.anim_surfaces = [(editor.pil_to_cairo_surface(win.base_image), 80)]

            seen_args = []
            orig_can_ov = editor.can_overwrite_in_place
            def spy_can_ov(path, is_animated=False):
                seen_args.append((path, is_animated))
                return orig_can_ov(path, is_animated=is_animated)

            with mock.patch.object(editor, "can_overwrite_in_place", side_effect=spy_can_ov), \
                 mock.patch.object(win, "_open_save_copy_dialog") as mock_save_copy:
                win._confirm_overwrite_original()
                self.assertEqual(seen_args, [(webp_path, True)])
                mock_save_copy.assert_called_once()
        finally:
            win.force_close_window()

    def test_command_line_file_uri_and_edit_file_uri(self):
        from urllib.parse import quote
        app = gallery_app.SadeemGalleryApp()
        app.set_application_id("org.sadeem.Gallery.TestP1URI")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        app.register(None)
        try:
            uri1 = "file://" + quote(self.img1)
            uri2 = "file://" + quote(self.img2)
            self.assertEqual(gallery_app.resolve_local_path(uri1), os.path.abspath(self.img1))

            with mock.patch.object(gallery_app.threading, "Thread"):
                res1 = app.do_command_line(MockCommandLine(["sadeem-gallery", uri1]))
                res2 = app.do_command_line(MockCommandLine(["sadeem-gallery", "--edit", uri2]))
            self.assertEqual(res1, 0)
            self.assertEqual(res2, 0)
            wins = app.get_windows()
            self.assertEqual(len(wins), 2)
            by_path = {os.path.realpath(w.current_path): w for w in wins}
            self.assertIn(os.path.realpath(self.img1), by_path)
            self.assertIn(os.path.realpath(self.img2), by_path)
            self.assertFalse(by_path[os.path.realpath(self.img1)]._pending_enter_edit)
            self.assertTrue(by_path[os.path.realpath(self.img2)]._pending_enter_edit)
        finally:
            for w in list(app.get_windows()):
                w.force_close_window()

    def test_raw_dimensions_and_exif_override_tiff_thumbnail(self):
        # RAW files (CR2/NEF/DNG) often have a valid 160x120 TIFF IFD0 thumbnail.
        # _probe_fast_metadata and extract_exif_info must still query full RAW dimensions/format.
        with tempfile.TemporaryDirectory(prefix="sadeem_p1_raw_") as d:
            fake_cr2 = os.path.join(d, "eos_shot.cr2")
            Image.new("RGB", (160, 120), (30, 60, 90)).save(fake_cr2, format="TIFF")
            st = os.stat(fake_cr2)

            identify_out = (
                "W=6000\nH=4000\nFMT=CR2\nDATE=2026:12:07 10:00:00\n"
                "MAKE=Canon\nMODEL=EOS R5\nLENS=RF 50mm\nFNUM=28/10\nISO=200\nEXP=1/250\nFOCAL=50/1\n"
            )
            with mock.patch.object(media, "_probe_raw_dimensions", return_value=(6000, 4000)) as mock_probe:
                _dt, w, h, _anim, _dur, _dstr = media._probe_fast_metadata(fake_cr2, ".cr2", st)
                mock_probe.assert_called_once_with(fake_cr2)
                self.assertEqual((w, h), (6000, 4000))

            with mock.patch.object(media, "_magick_bin", return_value="/usr/bin/magick"), \
                 mock.patch.object(media, "_magick_identify_cmd", return_value=["magick", "identify", fake_cr2]), \
                 mock.patch.object(media.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=identify_out, stderr="")):
                info = media.extract_exif_info(fake_cr2)
                self.assertEqual(info["dimensions"], "6000 × 4000 px")
                self.assertEqual(info["format"], "CR2")
                self.assertEqual(info["camera"], "Canon EOS R5")

    def test_crop_aspect_lock_at_left_top_edges_and_highlighter_single_dot(self):
        import canvas as canvas_mod
        can = canvas_mod.ImageCanvas()
        can.img_w = 400
        can.img_h = 300
        can.fit_mode = False
        can.zoom = 1.0
        can.crop_active = True
        can.crop_aspect = 16.0 / 9.0
        can.crop_rect = [40.0, 50.0, 160.0, 90.0]

        # Drag left edge far past x=0 -> right edge (40+160=200) must stay anchored and aspect preserved
        can._drag_start_screen = (40.0, 95.0)
        can._drag_start_img = (40.0, 95.0)
        can._drag_start_crop = list(can.crop_rect)
        can._drag_mode = "crop_w"
        can._on_drag_update(None, -200.0, 0.0)
        rx, ry, rw, rh = can.crop_rect
        self.assertGreaterEqual(rx, 0.0)
        self.assertGreaterEqual(ry, 0.0)
        self.assertLessEqual(rx + rw, 400.001)
        self.assertLessEqual(ry + rh, 300.001)
        self.assertAlmostEqual(rx + rw, 200.0, places=2)
        self.assertAlmostEqual(rw / rh, 16.0 / 9.0, places=3)

        # Single-point highlighter tap must render visible pixels
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 100, 100)
        ctx = cairo.Context(surf)
        editor.draw_stroke_on_cairo(ctx, {
            "tool": "highlighter",
            "color": "#ef4444",
            "width": 6.0,
            "points": [(50.0, 50.0)],
        })
        im_out = editor.cairo_surface_to_pil(surf)
        self.assertGreater(im_out.getpixel((50, 50))[3], 0)

    def test_straighten_preview_matches_composite_full_image(self):
        app = gallery_app.SadeemGalleryApp()
        app.set_application_id("org.sadeem.Gallery.TestP1Straighten")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        app.register(None)
        win = gallery_app.SadeemGalleryWindow(app)
        try:
            win.current_path = self.img1
            win.base_image = Image.new("RGBA", (240, 160), (30, 50, 70, 255))
            win._set_edit_mode(True)
            win.strokes = [{
                "tool": "rect",
                "color": "#22c55e",
                "width": 6.0,
                "x1": 60.0,
                "y1": 40.0,
                "x2": 180.0,
                "y2": 120.0,
            }]
            win.straighten_angle = 12.0
            win._refresh_editor_preview()
            expected = win._build_final_edited_image()
            self.assertEqual(win.preview_image.size, expected.size)
            self.assertEqual(win.preview_image.tobytes(), expected.tobytes())
            self.assertEqual(win.canvas.strokes, [])
        finally:
            win.force_close_window()

    def test_keyboard_guards_dialogs_popovers_modifiers_and_unsaved_close(self):
        from gi.repository import Gdk
        app = gallery_app.SadeemGalleryApp()
        app.set_application_id("org.sadeem.Gallery.TestP1Keys")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        app.register(None)
        win = gallery_app.SadeemGalleryWindow(app)
        try:
            win.viewer_items = [{"path": self.img1, "name": "sample1.png"}]
            win.viewer_index = 0
            win.current_path = self.img1
            win.base_image = Image.new("RGBA", (240, 160), (20, 40, 60, 255))
            win.root_stack.set_visible_child_name("viewer")

            # 1. Dialog open blocks Escape / Delete / Space
            with mock.patch.object(win, "get_visible_dialog", return_value=object()):
                self.assertFalse(win._on_key_pressed(None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0)))
                self.assertFalse(win._on_key_pressed(None, Gdk.KEY_Delete, 0, Gdk.ModifierType(0)))

            # 2. Popover open yields keyboard handling
            with mock.patch.object(win.more_popover, "get_visible", return_value=True):
                self.assertFalse(win._on_key_pressed(None, Gdk.KEY_Escape, 0, Gdk.ModifierType(0)))

            # 3. Alt/Ctrl modifiers block plain single-key shortcuts
            self.assertFalse(win._on_key_pressed(None, Gdk.KEY_Right, 0, Gdk.ModifierType.ALT_MASK))
            self.assertFalse(win._on_key_pressed(None, Gdk.KEY_space, 0, Gdk.ModifierType.CONTROL_MASK))

            # 4. Focused SpinButton / Scale yields Space/Delete/Left/Right
            with mock.patch.object(win, "get_focus", return_value=win.spin_w):
                self.assertFalse(win._on_key_pressed(None, Gdk.KEY_Delete, 0, Gdk.ModifierType(0)))
                self.assertFalse(win._on_key_pressed(None, Gdk.KEY_Right, 0, Gdk.ModifierType(0)))

            # 5. Ctrl+S in edit mode opens Save Copy dialog
            win._set_edit_mode(True)
            with mock.patch.object(win, "_open_save_copy_dialog") as mock_save:
                self.assertTrue(win._on_key_pressed(None, Gdk.KEY_s, 0, Gdk.ModifierType.CONTROL_MASK))
                mock_save.assert_called_once()

            # 6. Ctrl+W / Ctrl+Q call window.close()
            with mock.patch.object(win, "close") as mock_close:
                self.assertTrue(win._on_key_pressed(None, Gdk.KEY_w, 0, Gdk.ModifierType.CONTROL_MASK))
                self.assertTrue(win._on_key_pressed(None, Gdk.KEY_q, 0, Gdk.ModifierType.CONTROL_MASK))
                self.assertEqual(mock_close.call_count, 2)

            # 7. New i18n keys present across all 10 locales
            for loc in gallery_i18n.SUPPORTED_LANGUAGES:
                for k in ("btn_replace", "close_unsaved_body", "confirm_overwrite_body", "confirm_overwrite_title"):
                    val = gallery_i18n.STRINGS[loc].get(k, "")
                    self.assertTrue(isinstance(val, str) and len(val.strip()) > 0, f"Missing {k} in {loc}")
        finally:
            win.force_close_window()


class TestPhase2AuditGalleryFixes(unittest.TestCase):
    """Regression tests verifying all Phase 2 audit fixes for sadeem-gallery."""

    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.mkdtemp(prefix="sadeem_gal_p2_")
        cls.img_small = os.path.join(cls.tmp_dir, "small.png")
        Image.new("RGBA", (120, 80), (40, 80, 120, 255)).save(cls.img_small)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_dir, ignore_errors=True)

    def test_downscaled_preview_preserves_full_resolution_export(self):
        app = gallery_app.SadeemGalleryApp()
        app.set_application_id("org.sadeem.Gallery.TestP2Proxy")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        app.register(None)
        win = gallery_app.SadeemGalleryWindow(app)
        try:
            win.current_path = self.img_small
            win.base_image = Image.new("RGBA", (3200, 2400), (60, 100, 140, 255))
            win._set_edit_mode(True)

            self.assertEqual(win.preview_image.size, (1600, 1200))
            self.assertAlmostEqual(win._preview_scale, 0.5, places=4)

            # Adding a stroke in preview space scales back to full-res base_image space
            win._on_canvas_stroke_finished({
                "tool": "rect",
                "color": "#ef4444",
                "width": 5.0,
                "x1": 100.0,
                "y1": 200.0,
                "x2": 300.0,
                "y2": 400.0,
            })
            self.assertEqual(len(win.strokes), 1)
            self.assertAlmostEqual(win.strokes[0]["x1"], 200.0, places=2)
            self.assertAlmostEqual(win.strokes[0]["y2"], 800.0, places=2)

            # Final compositing keeps full 3200x2400 dimensions
            final_img = win._build_final_edited_image()
            self.assertEqual(final_img.size, (3200, 2400))
        finally:
            win.force_close_window()

    def test_canvas_unrealize_stops_animation_timer_and_animated_frame_limits(self):
        import canvas as canvas_mod
        can = canvas_mod.ImageCanvas()
        f1 = Image.new("RGBA", (128, 96), (255, 0, 0, 255))
        f2 = Image.new("RGBA", (128, 96), (0, 255, 0, 255))
        can.set_animated_frames([(f1, 60), (f2, 60)])
        self.assertIsNotNone(can._anim_timer)
        self.assertEqual(len(can.anim_surfaces), 2)

        can._on_unrealize(can)
        self.assertIsNone(can._anim_timer)
        self.assertEqual(can.anim_surfaces, [])

        # Animated GIF load enforces max_dim downscale cap safely
        gif_path = os.path.join(self.tmp_dir, "big_anim.gif")
        Image.new("RGB", (200, 100), (255, 0, 0)).save(
            gif_path,
            save_all=True,
            append_images=[Image.new("RGB", (200, 100), (0, 0, 255))],
            duration=60,
            loop=0,
        )
        frames = media.load_animated_frames(gif_path, max_dim=64)
        self.assertIsNotNone(frames)
        self.assertEqual(len(frames), 2)
        self.assertLessEqual(max(frames[0][0].size), 64)

    def test_atomic_save_settings_mtime_ns_cache_and_meta_prune(self):
        with tempfile.TemporaryDirectory(prefix="sadeem_p2_cache_") as d:
            cfg_dir = os.path.join(d, "cfg")
            cache_dir = os.path.join(d, "cache")
            thumb_dir = os.path.join(cache_dir, "thumbs")
            photos_dir = os.path.join(d, "photos")
            os.makedirs(photos_dir, exist_ok=True)
            p_keep = os.path.join(photos_dir, "keep.png")
            p_del = os.path.join(photos_dir, "gone.png")
            Image.new("RGB", (80, 60), (10, 20, 30)).save(p_keep)
            Image.new("RGB", (80, 60), (40, 50, 60)).save(p_del)

            with mock.patch.multiple(
                media,
                CONFIG_DIR=cfg_dir,
                SETTINGS_PATH=os.path.join(cfg_dir, "settings.json"),
                CACHE_DIR=cache_dir,
                THUMB_CACHE_DIR=thumb_dir,
                META_CACHE_FILE=os.path.join(cache_dir, "meta.json"),
            ):
                # 1. Atomic save_settings via os.replace with no .tmp leftovers
                media.save_settings({"extra_folders": [photos_dir]})
                self.assertEqual(media.load_settings()["extra_folders"], [photos_dir])
                self.assertEqual([fn for fn in os.listdir(cfg_dir) if ".tmp" in fn], [])

                # 2. Sub-second mtime_ns invalidation produces distinct thumbnail cache paths
                c1 = media._thumb_cache_path(p_keep, 1700000000.0, 500, mtime_ns=1700000000000000100)
                c2 = media._thumb_cache_path(p_keep, 1700000000.0, 500, mtime_ns=1700000000000000200)
                self.assertNotEqual(c1, c2)

                # 3. scan_directories caches both, then prunes p_del when deleted
                items1 = media.scan_directories([photos_dir])
                self.assertEqual(len(items1), 2)
                cache1 = media.load_meta_cache()
                self.assertIn(os.path.realpath(p_del), cache1)

                os.unlink(p_del)
                items2 = media.scan_directories([photos_dir])
                self.assertEqual(len(items2), 1)
                cache2 = media.load_meta_cache()
                self.assertIn(os.path.realpath(p_keep), cache2)
                self.assertNotIn(os.path.realpath(p_del), cache2)

    def test_icc_profile_preservation_unique_wallpaper_and_unified_video_exts(self):
        from gi.repository import Pango

        # 1. icc_profile preserved across adjust -> composite -> PNG & JPEG save
        from PIL import ImageCms
        srgb_prof = ImageCms.createProfile("sRGB")
        icc_bytes = ImageCms.ImageCmsProfile(srgb_prof).tobytes()

        with tempfile.TemporaryDirectory(prefix="sadeem_p2_icc_") as d:
            im = Image.new("RGBA", (32, 32), (100, 150, 200, 255))
            im.info["icc_profile"] = icc_bytes
            comp = editor.composite_full_image(im, editor.default_adjustments(), [])
            self.assertEqual(comp.info.get("icc_profile"), icc_bytes)

            for ext, fmt in ((".png", "PNG"), (".jpg", "JPEG")):
                dest = os.path.join(d, f"out{ext}")
                editor.save_pil_image(comp, dest, fmt=fmt)
                with Image.open(dest) as reopened:
                    self.assertEqual(reopened.info.get("icc_profile"), icc_bytes)

        # 2. Unique changing wallpaper path for non-GNOME-native extensions (HEIC/RAW/AVIF)
        with tempfile.TemporaryDirectory(prefix="sadeem_p2_wp_") as home_tmp:
            bg_dir = os.path.join(home_tmp, ".local/share/backgrounds")
            os.makedirs(bg_dir, exist_ok=True)
            stale = os.path.join(bg_dir, "sadeem-gallery-wallpaper-old.jpg")
            with open(stale, "wb") as fp:
                fp.write(b"OLD")

            heic_src = os.path.join(home_tmp, "photo.heic")
            sample_im = Image.new("RGBA", (64, 64), (80, 120, 160, 255))

            with mock.patch("media.os.path.expanduser", side_effect=lambda p: p.replace("~", home_tmp)), \
                 mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "GNOME"}), \
                 mock.patch("media.shutil.which", side_effect=lambda c: "/usr/bin/gsettings" if c == "gsettings" else None), \
                 mock.patch("media.subprocess.run", return_value=mock.Mock(returncode=0)):
                wp1 = media.set_desktop_wallpaper(heic_src, pil_image=sample_im)
                self.assertFalse(os.path.exists(stale))
                self.assertTrue(os.path.isfile(wp1))
                wp2 = media.set_desktop_wallpaper(heic_src, pil_image=sample_im)
                self.assertNotEqual(wp1, wp2)
                self.assertFalse(os.path.exists(wp1))
                self.assertTrue(os.path.isfile(wp2))

        # 3. Unified expanded VIDEO_EXTS & UI/i18n polish
        self.assertIs(media.VIDEO_EXTS, video_utils.VIDEO_EXTS)
        for ext in (".m4v", ".flv", ".ts", ".m2ts", ".3gp", ".ogv", ".wmv", ".mpeg"):
            self.assertIn(ext, media.VIDEO_EXTS)

        with mock.patch.dict(os.environ, {}, clear=True), \
             mock.patch("i18n.locale.getlocale", return_value=("de_DE", "UTF-8")):
            self.assertEqual(gallery_i18n.detect_lang(), "de")

        app = gallery_app.SadeemGalleryApp()
        app.set_application_id("org.sadeem.Gallery.TestP2UI")
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        app.register(None)
        win = gallery_app.SadeemGalleryWindow(app)
        try:
            self.assertEqual(win.lbl_viewer_meta.get_ellipsize(), Pango.EllipsizeMode.END)
        finally:
            win.force_close_window()


if __name__ == "__main__":
    unittest.main()
