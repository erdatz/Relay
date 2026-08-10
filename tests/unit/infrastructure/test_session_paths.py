"""Tests for :mod:`spotify_to_tidal.infrastructure.session_paths`."""

import os

from spotify_to_tidal.infrastructure.session_paths import (
    ENV_SESSION_DIR,
    chmod_private,
    resolve_session_path,
    session_dir,
)


def test_session_dir_none_when_unset(monkeypatch):
    monkeypatch.delenv(ENV_SESSION_DIR, raising=False)
    assert session_dir() is None


def test_session_dir_creates_and_returns(tmp_path, monkeypatch):
    target = tmp_path / "sessions"
    monkeypatch.setenv(ENV_SESSION_DIR, str(target))
    assert session_dir() == target
    assert target.is_dir()


def test_resolve_rebases_relative_paths(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_SESSION_DIR, str(tmp_path / "sessions"))
    assert resolve_session_path(".session.yml") == str(tmp_path / "sessions" / ".session.yml")


def test_resolve_passes_absolute_paths_through(monkeypatch):
    monkeypatch.setenv(ENV_SESSION_DIR, "/tmp/nonexistent-app-sessions")
    assert resolve_session_path("/abs/path/.session.yml") == "/abs/path/.session.yml"


def test_resolve_unchanged_without_env(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV_SESSION_DIR, raising=False)
    assert resolve_session_path(".session.yml") == ".session.yml"


def test_chmod_private_is_best_effort(tmp_path):
    f = tmp_path / "tok"
    f.write_text("x")
    chmod_private(str(f))
    if os.name == "posix":
        assert (f.stat().st_mode & 0o777) == 0o600
    else:
        # Windows reports st_mode as 0o666 regardless of the chmod bits.
        assert f.exists()
