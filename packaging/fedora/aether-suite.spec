# Aether for Fedora (target: Fedora Asahi Remix, aarch64). Built, installed and started in a clean
# Fedora container by packaging/fedora/build.sh, which CI runs. The package is noarch. `armory/` and
# `agentic/` are not packaged: the wheel contains only `aether/`, so the Fleet, Skills and Skill sets
# panels need AETHER_ARMORY_DIR and AETHER_AGENTIC_DIR pointed at a checkout.
Name:           aether-suite
Version:        0.4.0
Release:        1%{?dist}
Summary:        Desktop AI dashboard: fleet, firewall, agent team, toolkit and workspace
License:        MIT
URL:            https://github.com/DaRipper91/aether-suite
# A release build needs the tag v<Version> on GitHub. build.sh makes this archive from the checkout.
Source0:        %{url}/archive/refs/tags/v%{version}/Aether-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  python3-devel
BuildRequires:  pyproject-rpm-macros
BuildRequires:  desktop-file-utils
Requires:       python3-pyside6
Requires:       python3-pyte
Recommends:     qt6-qtwebengine
# Run by name: the repos board and checkpoints, find in files, then copy to phone.
Recommends:     git-core
Recommends:     ripgrep
Suggests:       gh
Suggests:       kde-connect
Suggests:       fuse-sshfs
Requires:       hicolor-icon-theme

%description
Aether is a PySide6 desktop host for an AI setup. The Dashboard shows the fleet, the Mímir
firewall and the Hexmind agent team; the Room, Deck and Mímir views embed those tools when
they are installed; the Workspace has a file tree, an editor and terminals.
Run `aether --check` to see which parts are available on this machine.

%prep
%autosetup -n Aether-%{version}

%generate_buildrequires
%pyproject_buildrequires

%build
%pyproject_wheel

%install
%pyproject_install
%pyproject_save_files -l aether
install -Dpm 0644 packaging/linux/io.github.daripper91.aether.desktop \
    %{buildroot}%{_datadir}/applications/io.github.daripper91.aether.desktop
install -d %{buildroot}%{_datadir}/icons
cp -r packaging/linux/icons/hicolor %{buildroot}%{_datadir}/icons/

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/io.github.daripper91.aether.desktop
%{py3_test_envvars} %{python3} -c "import aether.environment, aether.cli"

%files -f %{pyproject_files}
%{_bindir}/aether
%{_bindir}/aether-termux
%{_datadir}/applications/io.github.daripper91.aether.desktop
%{_datadir}/icons/hicolor/*/apps/io.github.daripper91.aether.png

%changelog
* Fri Dec 18 2026 DaRipper91 <noreply@example.invalid> - 0.4.0-1
- Release 0.4.0: command-line tools (refs, agents, leftovers, docs, sort, depth) with scan and read depth and profiles, guided tour, command palette, terminal control keys, Ctrl+S, live Explorer root

* Wed Dec 16 2026 DaRipper91 <noreply@example.invalid> - 0.3.0-1
- Release 0.3.0: canonical subtrees, verifiable agentic manifest, Skills dashboard card, palette-derived contrast-clamped tokens, dirty-close prompt, mimir extra, and PTY process-group shutdown

* Sat Nov 21 2026 DaRipper91 <noreply@example.invalid> - 0.2.0-1
- Initial package (untested draft)
