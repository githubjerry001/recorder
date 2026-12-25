"""Application errors that carry stable codes and user-readable messages."""

from __future__ import annotations


class RecorderError(Exception):
    """Base error for expected failures shown to the user."""

    def __init__(self, message: str, *, code: str = "recorder_error") -> None:
        super().__init__(message)
        self.code = code
        self.user_message = message


class AudioDeviceError(RecorderError):
    """The requested microphone cannot be opened or stopped unexpectedly."""

    def __init__(self, message: str, *, permission_denied: bool = False) -> None:
        super().__init__(message, code="audio_device")
        self.permission_denied = permission_denied


class AudioProcessingError(RecorderError):
    """FFmpeg failed to decode, encode or process an audio file."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="audio_processing")


class TranscriptionError(RecorderError):
    """Local speech transcription could not be completed."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="transcription")


class InvalidNameError(RecorderError):
    """A recording display name is empty or contains unsupported characters."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="invalid_name")


class NameConflictError(RecorderError):
    """A recording with the requested name already exists."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="name_conflict")


class RecordingNotFoundError(RecorderError):
    """The requested recording does not exist in the metadata database."""

    def __init__(self, recording_id: str) -> None:
        super().__init__("未找到该录音，可能已被删除。", code="recording_not_found")
        self.recording_id = recording_id


class DiskSpaceError(RecorderError):
    """There is not enough free space to record or save safely."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="disk_space")
