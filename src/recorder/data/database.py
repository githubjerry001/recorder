"""SQLite metadata repository with schema versioning and transactional writes."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from recorder.models import Marker, Recording, WaveformData

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS Recordings (
    Id TEXT PRIMARY KEY NOT NULL,
    FilePath TEXT NOT NULL,
    DisplayName TEXT NOT NULL,
    CreatedAt TEXT NOT NULL,
    Duration REAL NOT NULL CHECK (Duration >= 0),
    FileSize INTEGER NOT NULL CHECK (FileSize >= 0),
    Format TEXT NOT NULL,
    Transcript TEXT NULL,
    TranscriptStatus INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS Markers (
    Id TEXT PRIMARY KEY NOT NULL,
    RecordingId TEXT NOT NULL REFERENCES Recordings(Id) ON DELETE CASCADE,
    TimeOffset REAL NOT NULL CHECK (TimeOffset >= 0),
    Note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS WaveformPeaks (
    RecordingId TEXT PRIMARY KEY NOT NULL REFERENCES Recordings(Id) ON DELETE CASCADE,
    PeaksPerSecond INTEGER NOT NULL CHECK (PeaksPerSecond > 0),
    PeakCount INTEGER NOT NULL CHECK (PeakCount >= 0),
    Peaks BLOB NOT NULL
);

CREATE INDEX IF NOT EXISTS IX_Recordings_CreatedAt ON Recordings(CreatedAt DESC);
CREATE INDEX IF NOT EXISTS IX_Markers_RecordingId_TimeOffset ON Markers(RecordingId, TimeOffset);
"""

_SORT_SQL = {
    "created_desc": "CreatedAt DESC, rowid DESC",
    "name_asc": "DisplayName COLLATE NOCASE ASC, CreatedAt DESC",
    "name_desc": "DisplayName COLLATE NOCASE DESC, CreatedAt DESC",
    "duration_desc": "Duration DESC, CreatedAt DESC",
    "duration_asc": "Duration ASC, CreatedAt DESC",
}


def _row_to_recording(row: sqlite3.Row) -> Recording:
    return Recording(
        id=row["Id"],
        file_path=row["FilePath"],
        display_name=row["DisplayName"],
        created_at=row["CreatedAt"],
        duration=float(row["Duration"]),
        file_size=int(row["FileSize"]),
        format=row["Format"],
        transcript=row["Transcript"],
        transcript_status=int(row["TranscriptStatus"]),
    )


def _row_to_marker(row: sqlite3.Row) -> Marker:
    return Marker(
        id=row["Id"],
        recording_id=row["RecordingId"],
        time_offset=float(row["TimeOffset"]),
        note=row["Note"],
    )


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class Database:
    """Thread-safe repository; every operation owns its short-lived SQLite connection."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._lock = threading.RLock()
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._lock, self._connection() as connection:
            if self.path != ":memory:":
                connection.execute("PRAGMA journal_mode = WAL")
            version = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if version > SCHEMA_VERSION:
                raise RuntimeError(
                    f"录音数据库版本 {version} 高于当前支持的版本 {SCHEMA_VERSION}，请升级 Recorder。"
                )
            if version == 0:
                connection.executescript(_SCHEMA)
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def add_recording(
        self,
        recording: Recording,
        markers: Iterable[tuple[float, str]] = (),
        waveform: WaveformData | None = None,
    ) -> Recording:
        """Insert a recording together with optional markers and waveform peaks."""

        with self._lock, self._connection() as connection:
            connection.execute(
                """
                INSERT INTO Recordings
                    (Id, FilePath, DisplayName, CreatedAt, Duration, FileSize, Format, Transcript, TranscriptStatus)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    recording.id,
                    recording.file_path,
                    recording.display_name,
                    recording.created_at,
                    float(recording.duration),
                    int(recording.file_size),
                    recording.format,
                    recording.transcript,
                    int(recording.transcript_status),
                ),
            )
            for time_offset, note in markers:
                connection.execute(
                    "INSERT INTO Markers (Id, RecordingId, TimeOffset, Note) VALUES (?, ?, ?, ?)",
                    (str(uuid.uuid4()), recording.id, max(0.0, float(time_offset)), note),
                )
            if waveform is not None:
                self._write_waveform(connection, recording.id, waveform)
        return recording

    def get_recording(self, recording_id: str) -> Recording | None:
        """Return one recording by id, or ``None`` when it does not exist."""

        with self._lock, self._connection() as connection:
            row = connection.execute("SELECT * FROM Recordings WHERE Id = ?", (recording_id,)).fetchone()
            return _row_to_recording(row) if row is not None else None

    def list_recordings(
        self,
        search: str = "",
        sort: str = "created_desc",
        transcript_status: int | None = None,
    ) -> list[Recording]:
        """List recordings with name/transcript search, sorting and optional status filtering."""

        order = _SORT_SQL.get(sort, _SORT_SQL["created_desc"])
        clauses: list[str] = []
        params: list[object] = []
        term = search.strip()
        if term:
            pattern = f"%{_escape_like(term)}%"
            clauses.append(
                "(DisplayName LIKE ? ESCAPE '\\' COLLATE NOCASE OR IFNULL(Transcript, '') LIKE ? ESCAPE '\\' COLLATE NOCASE)"
            )
            params.extend([pattern, pattern])
        if transcript_status is not None:
            clauses.append("TranscriptStatus = ?")
            params.append(int(transcript_status))
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"SELECT * FROM Recordings{where} ORDER BY {order}"
        with self._lock, self._connection() as connection:
            rows = connection.execute(query, params).fetchall()
            return [_row_to_recording(row) for row in rows]

    def update_recording(self, recording: Recording) -> None:
        """Replace mutable metadata for an existing recording."""

        with self._lock, self._connection() as connection:
            connection.execute(
                """
                UPDATE Recordings
                SET FilePath = ?, DisplayName = ?, CreatedAt = ?, Duration = ?, FileSize = ?,
                    Format = ?, Transcript = ?, TranscriptStatus = ?
                WHERE Id = ?
                """,
                (
                    recording.file_path,
                    recording.display_name,
                    recording.created_at,
                    float(recording.duration),
                    int(recording.file_size),
                    recording.format,
                    recording.transcript,
                    int(recording.transcript_status),
                    recording.id,
                ),
            )
            if connection.total_changes == 0:
                raise KeyError(recording.id)

    def delete_recording(self, recording_id: str) -> None:
        """Delete a recording; foreign keys cascade to markers and waveform peaks."""

        with self._lock, self._connection() as connection:
            connection.execute("DELETE FROM Recordings WHERE Id = ?", (recording_id,))

    def list_markers(self, recording_id: str) -> list[Marker]:
        """Return markers ordered by their position on the timeline."""

        with self._lock, self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM Markers WHERE RecordingId = ? ORDER BY TimeOffset ASC, rowid ASC",
                (recording_id,),
            ).fetchall()
            return [_row_to_marker(row) for row in rows]

    def add_marker(self, recording_id: str, time_offset: float, note: str = "") -> Marker:
        """Insert one marker and return its persisted representation."""

        marker = Marker(
            id=str(uuid.uuid4()),
            recording_id=recording_id,
            time_offset=max(0.0, float(time_offset)),
            note=note,
        )
        with self._lock, self._connection() as connection:
            connection.execute(
                "INSERT INTO Markers (Id, RecordingId, TimeOffset, Note) VALUES (?, ?, ?, ?)",
                (marker.id, marker.recording_id, marker.time_offset, marker.note),
            )
        return marker

    def update_marker(self, marker_id: str, *, time_offset: float, note: str) -> None:
        """Change a marker's timestamp and note."""

        with self._lock, self._connection() as connection:
            cursor = connection.execute(
                "UPDATE Markers SET TimeOffset = ?, Note = ? WHERE Id = ?",
                (max(0.0, float(time_offset)), note, marker_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(marker_id)

    def delete_marker(self, marker_id: str) -> None:
        """Remove one marker."""

        with self._lock, self._connection() as connection:
            connection.execute("DELETE FROM Markers WHERE Id = ?", (marker_id,))

    def set_waveform(self, recording_id: str, waveform: WaveformData) -> None:
        """Persist or replace a recording's normalized peak samples."""

        with self._lock, self._connection() as connection:
            self._write_waveform(connection, recording_id, waveform)

    @staticmethod
    def _write_waveform(connection: sqlite3.Connection, recording_id: str, waveform: WaveformData) -> None:
        peaks = np.asarray(waveform.peaks, dtype="<f4").reshape(-1)
        connection.execute(
            """
            INSERT INTO WaveformPeaks (RecordingId, PeaksPerSecond, PeakCount, Peaks)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(RecordingId) DO UPDATE SET
                PeaksPerSecond = excluded.PeaksPerSecond,
                PeakCount = excluded.PeakCount,
                Peaks = excluded.Peaks
            """,
            (recording_id, int(waveform.peaks_per_second), int(peaks.size), peaks.tobytes()),
        )

    def get_waveform(self, recording_id: str) -> WaveformData | None:
        """Load a recording's peaks, or ``None`` when no waveform has been computed."""

        with self._lock, self._connection() as connection:
            row = connection.execute(
                "SELECT PeaksPerSecond, PeakCount, Peaks FROM WaveformPeaks WHERE RecordingId = ?",
                (recording_id,),
            ).fetchone()
        if row is None:
            return None
        peaks = np.frombuffer(row["Peaks"], dtype="<f4", count=int(row["PeakCount"])).astype(np.float32)
        return WaveformData(peaks_per_second=int(row["PeaksPerSecond"]), peaks=peaks)

    def apply_audio_edit(
        self,
        recording: Recording,
        waveform: WaveformData | None,
        markers: Sequence[Marker],
    ) -> None:
        """Atomically replace audio metadata, waveform and markers after a trim or undo."""

        with self._lock, self._connection() as connection:
            connection.execute(
                """
                UPDATE Recordings
                SET FilePath = ?, DisplayName = ?, CreatedAt = ?, Duration = ?, FileSize = ?,
                    Format = ?, Transcript = ?, TranscriptStatus = ?
                WHERE Id = ?
                """,
                (
                    recording.file_path,
                    recording.display_name,
                    recording.created_at,
                    float(recording.duration),
                    int(recording.file_size),
                    recording.format,
                    recording.transcript,
                    int(recording.transcript_status),
                    recording.id,
                ),
            )
            if waveform is None:
                connection.execute("DELETE FROM WaveformPeaks WHERE RecordingId = ?", (recording.id,))
            else:
                self._write_waveform(connection, recording.id, waveform)
            connection.execute("DELETE FROM Markers WHERE RecordingId = ?", (recording.id,))
            for marker in markers:
                connection.execute(
                    "INSERT INTO Markers (Id, RecordingId, TimeOffset, Note) VALUES (?, ?, ?, ?)",
                    (marker.id, recording.id, marker.time_offset, marker.note),
                )

    def close(self) -> None:
        """Drop cached state; connections are already short-lived, so this is a no-op hook."""
