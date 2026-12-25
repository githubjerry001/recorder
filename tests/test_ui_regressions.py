from types import SimpleNamespace

import recorder.ui.recorder_window as recorder_window_module
from recorder.audio.capture import AudioDevice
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


def test_mic_button_refresh_discovers_new_bt_default(monkeypatch: object) -> None:
    class Button:
        text = ""

        def set_text(self, value: str) -> None:
            self.text = value

    window = SimpleNamespace(
        _devices=[],
        mic_button=Button(),
        context=SimpleNamespace(
            settings_service=SimpleNamespace(current=SimpleNamespace(default_input_device=None))
        ),
    )
    surface = AudioDevice(14, "麦克风阵列 (Surface High Definition Audio)", "Windows WASAPI", 48000, 2, True)
    headset = AudioDevice(15, "耳机 (Newmine)", "Windows WASAPI", 48000, 2, True)
    surface_only = AudioDevice(14, surface.name, "Windows WASAPI", 48000, 2, False)
    responses = [[surface], [surface_only, headset]]
    monkeypatch.setattr(recorder_window_module, "list_input_devices", lambda *, rescan=False: responses.pop(0))

    RecorderWindow._refresh_mic_button(window)  # type: ignore[arg-type]
    assert window.mic_button.text == surface.name
    RecorderWindow._refresh_mic_button(window, rescan=True)  # type: ignore[arg-type]
    assert window.mic_button.text == headset.name
