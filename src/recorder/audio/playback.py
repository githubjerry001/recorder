"""QtMultimedia playback adapter with rate, volume, seeking and friendly error reporting."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

SUPPORTED_RATES = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)


class PlaybackController(QObject):
    """Thin, UI-friendly wrapper around ``QMediaPlayer`` and its audio output."""

    positionChanged = Signal(int)
    durationChanged = Signal(int)
    playbackStateChanged = Signal(object)
    errorRaised = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output)
        self.audio_output.setVolume(0.8)
        self.player.positionChanged.connect(self._relay_position)
        self.player.durationChanged.connect(self._relay_duration)
        self.player.playbackStateChanged.connect(self._relay_state)
        self.player.errorOccurred.connect(self._on_error)

    @Slot("qlonglong")
    def _relay_position(self, milliseconds: int) -> None:
        self.positionChanged.emit(int(milliseconds))

    @Slot("qlonglong")
    def _relay_duration(self, milliseconds: int) -> None:
        self.durationChanged.emit(int(milliseconds))

    @Slot(object)
    def _relay_state(self, state: object) -> None:
        self.playbackStateChanged.emit(state)

    def load(self, path: str | Path) -> None:
        """Replace the current media source with a local recording."""

        self.player.stop()
        self.player.setSource(QUrl.fromLocalFile(str(Path(path).resolve())))
        self.player.setPosition(0)

    def unload(self) -> None:
        """Stop playback and release the file before rename, trim or delete operations."""

        self.player.stop()
        self.player.setSource(QUrl())

    def play(self) -> None:
        """Start or continue playback."""

        self.player.play()

    def pause(self) -> None:
        """Pause playback while retaining the current position."""

        self.player.pause()

    def toggle(self) -> None:
        """Toggle between playing and paused states."""

        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def stop(self) -> None:
        """Stop playback and rewind to the beginning of the loaded source."""

        self.player.stop()
        self.player.setPosition(0)

    def is_playing(self) -> bool:
        """Return whether QtMultimedia is currently playing."""

        return self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    def seek_ms(self, milliseconds: int) -> None:
        """Seek to an absolute position clamped to known media duration."""

        duration = self.player.duration()
        target = max(0, int(milliseconds))
        if duration > 0:
            target = min(target, duration)
        self.player.setPosition(target)

    def seek_seconds(self, seconds: float) -> None:
        """Seek using the seconds-based recording timeline."""

        self.seek_ms(int(round(max(0.0, seconds) * 1000)))

    def position_ms(self) -> int:
        """Return the current position reported by the media backend."""

        return max(0, int(self.player.position()))

    def duration_ms(self) -> int:
        """Return backend duration, which may be zero until metadata is loaded."""

        return max(0, int(self.player.duration()))

    def set_rate(self, rate: float) -> None:
        """Set the playback speed; the Windows backend performs time stretching."""

        self.player.setPlaybackRate(float(rate))

    def set_volume(self, volume: float) -> None:
        """Set linear output volume in the 0..1 range."""

        self.audio_output.setVolume(max(0.0, min(1.0, float(volume))))

    def volume(self) -> float:
        """Return current linear output volume."""

        return float(self.audio_output.volume())

    def media_status(self) -> QMediaPlayer.MediaStatus:
        """Expose media status so a page can handle end-of-file rewind."""

        return self.player.mediaStatus()

    def _on_error(self, _error: object, error_string: str) -> None:
        del error_string
        self.errorRaised.emit("无法播放此录音，文件可能已损坏或格式不受支持。")
