"""The API key file: private, quoted, overridden by the environment, gone when empty."""

from __future__ import annotations

import stat

import pytest

from sensor.providers.api_keys import KeyFile


@pytest.fixture(autouse=True)
def no_keys_in_the_environment(monkeypatch):
    for name in (
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        "AI_GATEWAY_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def test_a_key_is_kept_private_and_quoted(tmp_path):
    keys = KeyFile(tmp_path / "data" / ".sensor.env")
    keys.set("openrouter_api_key", 'sk-or-"quoted"\\')
    keys.set("openai_api_key", "sk-plain")
    path = tmp_path / "data" / ".sensor.env"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.read_text().splitlines() == [
        "# Open Bot Police local credentials. Keep this file private and out of Git.",
        'OPENAI_API_KEY="sk-plain"',
        'OPENROUTER_API_KEY="sk-or-\\"quoted\\"\\\\"',
    ]
    assert keys.get("openrouter_api_key") == 'sk-or-"quoted"\\'
    assert [p.name for p in path.parent.iterdir()] == [".sensor.env"]


def test_a_file_written_by_hand_is_read(tmp_path):
    path = tmp_path / ".sensor.env"
    path.write_text(
        "# a comment\n"
        "OPENAI_API_KEY=sk-bare\n"
        "ANTHROPIC_API_KEY='sk-single'\n"
        'GEMINI_API_KEY="unterminated\n'
        "AI_GATEWAY_API_KEY = vck-spaced \n"
        "SOMETHING_ELSE=ignored\n"
        "not a line\n"
    )
    keys = KeyFile(path)
    assert [
        keys.get(key) for key in ("openai_api_key", "anthropic_api_key", "gemini_api_key", "vercel_api_key")
    ] == ["sk-bare", "sk-single", "unterminated", "vck-spaced"]
    assert keys.get("openrouter_api_key") is None


def test_the_environment_wins_over_the_file(tmp_path, monkeypatch):
    keys = KeyFile(tmp_path / ".sensor.env")
    keys.set("vercel_api_key", "vck-file")
    monkeypatch.setenv("AI_GATEWAY_API_KEY", "vck-environment")
    assert keys.get("vercel_api_key") == "vck-environment"
    assert "vck-file" in (tmp_path / ".sensor.env").read_text()


def test_the_file_goes_with_its_last_key(tmp_path):
    keys = KeyFile(tmp_path / ".sensor.env")
    keys.set("gemini_api_key", "AIza-synthetic")
    keys.set("openai_api_key", "sk-synthetic")
    keys.delete("gemini_api_key")
    assert keys.get("openai_api_key") == "sk-synthetic" and keys.get("gemini_api_key") is None
    keys.delete("openai_api_key")
    assert not (tmp_path / ".sensor.env").exists()


def test_an_unknown_key_is_refused(tmp_path):
    keys = KeyFile(tmp_path / ".sensor.env")
    with pytest.raises(ValueError):
        keys.set("github_token", "ghp")
    with pytest.raises(ValueError):
        keys.get("github_token")
