Name:           sadeem-gallery
Version:        %{?pkg_version}%{!?pkg_version:1.0.4}
Release:        1
Summary:        Sadeem Gallery — Fast GTK4 + Libadwaita Media Gallery & Photo Editor
License:        GPL-3.0-or-later
URL:            https://github.com/saifdiv432/sadeem-gallery
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

Requires:       python3
Requires:       python3-gobject
Requires:       gtk4
Requires:       libadwaita
Requires:       gdk-pixbuf2
Requires:       python3-cairo
Requires:       python3-pillow
Requires:       hicolor-icon-theme
Recommends:     ImageMagick
Recommends:     libheif
Recommends:     libavif
Recommends:     libjxl
Recommends:     LibRaw
Recommends:     (ffmpeg or ffmpeg-free)
Recommends:     sadeem-video
Recommends:     sadeem-video-editor

%description
Sadeem Gallery (معرض سديم) is a chronological media gallery, fast image and RAW
viewer, and built-in non-destructive photo editor built on GTK4 and Libadwaita,
compatible with Fedora Silverblue (GNOME) and Fedora Kinoite (KDE).

%prep
%setup -q

%build
# Pure Python + GTK4/Libadwaita UI; no native compilation required.

%install
install -D -m 0755 usr/bin/sadeem-gallery %{buildroot}%{_bindir}/sadeem-gallery
install -D -m 0644 usr/share/applications/sadeem-gallery.desktop %{buildroot}%{_datadir}/applications/sadeem-gallery.desktop
install -D -m 0644 usr/share/icons/hicolor/scalable/apps/sadeem-gallery.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/sadeem-gallery.svg
ln -sfn sadeem-gallery.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/org.sadeem.Gallery.svg
install -d -m 0755 %{buildroot}%{_datadir}/sadeem-gallery
install -m 0644 usr/share/sadeem-gallery/*.py %{buildroot}%{_datadir}/sadeem-gallery/

%files
%license LICENSE
%doc README.md
%attr(0755,root,root) %{_bindir}/sadeem-gallery
%{_datadir}/applications/sadeem-gallery.desktop
%{_datadir}/icons/hicolor/scalable/apps/sadeem-gallery.svg
%{_datadir}/icons/hicolor/scalable/apps/org.sadeem.Gallery.svg
%{_datadir}/sadeem-gallery/

%changelog
* Thu Dec 03 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 1.0.2-1
- Wave 4 fixes: atomic EXIF save, SVG/GIF/HEIC/AVIF overwrite guard, video thumbnail seek/tmp fixes, IM6/brackets handling, undo history & stroke transform fixes

* Sun Nov 29 2026 Sadeem OS <saifdiv432@users.noreply.github.com> - 1.0.0-1
- Initial standalone RPM release (v1.0.0) split from Sadeem OS
