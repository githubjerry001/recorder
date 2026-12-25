from types import SimpleNamespace

from recorder.models import Recording
from recorder.ui.recorder_window import RecorderWindow
from recorder.ui.reference_widgets import ReferenceListItem
from recorder.ui.theme import ThemeManager


class _AlreadyDeletedFlyout:
    """Stand-in for a Qt popup whose C++ object was removed by WA_DeleteOnClose."""

    def close(self) -> None:
        raise RuntimeError("Internal C++ object already deleted")

    def deleteLater(self) -> None:
        raise RuntimeError("Internal C++ object already deleted")


def test_closing_an_already_deleted_markers_flyout_clears_the_reference() -> None:
    window = SimpleNamespace(_markers_flyout=_AlreadyDeletedFlyout())

    RecorderWindow._close_markers_flyout(window)  # type: ignore[arg-type]

    assert window._markers_flyout is None


def test_destroyed_flyout_only_forgets_itself() -> None:
    old_flyout = object()
    new_flyout = object()
    window = SimpleNamespace(_markers_flyout=new_flyout)

    RecorderWindow._forget_markers_flyout(window, old_flyout)  # type: ignore[arg-type]
    assert window._markers_flyout is new_flyout

    RecorderWindow._forget_markers_flyout(window, new_flyout)  # type: ignore[arg-type]
    assert window._markers_flyout is None


def test_deleted_recording_card_does_not_receive_theme_changes(qapp: object) -> None:
    theme = ThemeManager(qapp)
    recording = Recording(
        id="recording-1",
        file_path="recording.m4a",
        display_name="录音",
        created_at="2026-01-01T00:00:00Z",
        duration=1.0,
        file_size=1,
    )
    card = ReferenceListItem(recording, theme)
    card.deleteLater()
    qapp.processEvents()

    # A stale lambda would call self.accent.setStyleSheet() on a deleted QFrame here.
    theme.changed.emit(True)
