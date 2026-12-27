# Mímir for Fedora (built for Fedora Asahi Remix on aarch64; the package is noarch).
Name:           mimir-agents
Version:        0.2.3
Release:        1%{?dist}
Summary:        Review and safely edit the rules, memory, hooks and settings your AI coding agents load
License:        MIT
URL:            https://github.com/DaRipper91/mimir
Source0:        %{url}/archive/refs/tags/v%{version}/mimir-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  desktop-file-utils
BuildRequires:  appstream
BuildRequires:  python3 >= 3.11
BuildRequires:  systemd-rpm-macros
Requires:       python3 >= 3.11
Requires:       python3-fastapi
Requires:       python3-uvicorn
Requires:       xdg-utils
Requires:       hicolor-icon-theme
Recommends:     libnotify

%description
Mímir finds every rule, memory, hook, setting, skill and command that your AI
coding agents load (Claude Code, Codex, opencode, agy/Gemini, Copilot CLI,
Cursor, Kimi, hcom) and shows them in one local panel at 127.0.0.1. It is
read-only until you turn on Write, previews every change as a diff, backs up
before writing, never deletes (it quarantines), and can undo any change.

%prep
%autosetup -n mimir-%{version}

%build
# Pure Python and static files: nothing to build.

%install
sh packaging/linux/stage.sh %{buildroot}

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/io.github.daripper91.mimir.desktop
appstreamcli validate --no-net --explain %{buildroot}%{_metainfodir}/io.github.daripper91.mimir.metainfo.xml
PYTHONPATH=%{buildroot}/usr/lib/mimir /usr/bin/python3 -c "import mimir.__main__, mimir.scan, mimir.edits, mimir.hooks"

%files
%license LICENSE
%{_docdir}/mimir/
%{_bindir}/mimir
/usr/lib/mimir/
%{_userunitdir}/mimir.service
%{_datadir}/applications/io.github.daripper91.mimir.desktop
%{_metainfodir}/io.github.daripper91.mimir.metainfo.xml
%{_datadir}/icons/hicolor/*/apps/io.github.daripper91.mimir.*

%changelog
* Fri Nov 20 2026 DaRipper91 - 0.2.3-1
- Security fixes from review: undo and restore re-validate paths read from the journal and manifest; non-ASCII
  credentials return 401 instead of 500; unquoted KEY=value secrets and Bearer tokens are masked

* Sat Nov 07 2026 DaRipper91 - 0.2.2-1
- Security fixes from review: quarantine now runs the same safety checks as editing; previews are masked and
  refuse secrets; wider secret patterns; launcher runs python with -P; malformed agent configs no longer crash the scan

* Sat Nov 07 2026 DaRipper91 - 0.2.1-1
- Fix the app icon SVG: it was not well-formed XML, so strict loaders could show no icon

* Sat Nov 07 2026 DaRipper91 - 0.2.0-1
- First packaged release: app-drawer launcher with one-time login, AppStream metadata, icons
