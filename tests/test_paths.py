from pathlib import Path

import pytest

import recorder.paths as paths_module
from recorder.paths import AppPaths


def test_default_paths_prefer_local_appdata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert AppPaths.default().root == tmp_path / "Local" / "Recorder"


def test_default_paths_fall_back_to_working_directory_when_profile_is_denied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = tmp_path / "Local"
    roaming = tmp_path / "Roaming"
    work = tmp_path / "Work"
    work.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.chdir(work)
    real_probe = paths_module._is_writable_directory

    def deny_profile_paths(directory: Path) -> bool:
        if directory.is_relative_to(local) or directory.is_relative_to(roaming):
            return False
        return real_probe(directory)

    monkeypatch.setattr(paths_module, "_is_writable_directory", deny_profile_paths)
    assert AppPaths.default().root == work / "RecorderData"
