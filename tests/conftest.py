from __future__ import annotations

import gc
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QSettings
from PySide6.QtWidgets import QApplication

from aether.config.settings import APPLICATION, ORGANIZATION, SettingsStore
from aether.theme.tokens import Theme

# Python's cycle collector runs on whichever thread happens to allocate when a threshold trips.
# In this suite that can be a dashboard fetch on a QThreadPool thread, and a collection there
# finalizes Qt objects left in reference cycles by earlier tests (views, signal relays, pools)
# off the GUI thread. That fits the intermittent "Fatal Python error: Segmentation fault" in CI:
# one Ubuntu trace shows the crashing thread as a pooled fetch, "Garbage-collecting".
# So the automatic collector stays off for the run, and _free_windows collects after every test
# on the main thread instead.
gc.disable()


@pytest.fixture(scope="session")
def qapp(tmp_path_factory):
    # Keep test settings out of the developer's real ~/.config, and isolate each run.
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope,
                      str(tmp_path_factory.mktemp("aether-settings")))
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _reset_settings():
    QSettings(ORGANIZATION, APPLICATION).clear()
    yield
    QSettings(ORGANIZATION, APPLICATION).clear()


@pytest.fixture
def settings() -> SettingsStore:
    return SettingsStore()


@pytest.fixture
def theme(settings: SettingsStore) -> Theme:
    return Theme(settings)


@pytest.fixture(autouse=True)
def _no_real_projects(monkeypatch, tmp_path_factory):
    """The dashboard's repos board must not run git over the developer's own projects in tests."""
    monkeypatch.setenv("AETHER_PROJECTS_DIR", str(tmp_path_factory.mktemp("projects")))


@pytest.fixture(autouse=True)
def _no_real_phone(monkeypatch):
    """No test may reach the developer's KDE Connect: it would list, or mount, a real phone."""
    from aether.moves import kdeconnect

    def refused(*_args, **_kwargs):
        raise kdeconnect.Unavailable("tests never talk to KDE Connect")

    monkeypatch.setattr(kdeconnect, "_call", refused)


@pytest.fixture(autouse=True)
def _free_windows():
    """Delete what a test built. Kept alive, each main window holds some 250 MB until the run ends.

    ``shutdown`` rather than ``close``: closing a window with unsaved text opens a modal question.
    """
    yield
    app = QApplication.instance()
    if app is None:
        gc.collect()
        return
    from aether.ui.main_window import AetherMainWindow

    freed = False
    for widget in app.topLevelWidgets():
        if isinstance(widget, AetherMainWindow):     # only ours: Qt manages its own popups
            widget.shutdown()
            widget.deleteLater()
            freed = True
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # Collect here, on the GUI thread, since the automatic collector is off (see the top of this
    # file). A full pass after a main window goes, a cheap young-generation pass otherwise.
    if freed:
        gc.collect()
    else:
        gc.collect(1)
