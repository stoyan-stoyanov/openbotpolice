"""The models.dev registry: only each model's release date is kept, on disk and in memory."""

from __future__ import annotations

import json
import os
import time

from sensor.model_registry import ModelRegistry

REGISTRY = {
    "openai": {
        "id": "openai",
        "name": "OpenAI",
        "doc": "https://example.com",
        "models": {
            "gpt-6": {
                "id": "gpt-6",
                "name": "GPT-6",
                "cost": {"input": 1, "output": 2},
                "limit": {"context": 400000, "input": 272000, "output": 128000},
                "release_date": "2026-08-01",
            },
            "gpt-old": {"id": "gpt-old", "limit": {"context": 8192}, "release_date": "2023-03"},
        },
    },
    "openrouter": {"models": {"openai/gpt-6:free": {"release_date": "2026-08-02"}}},
    "anthropic": {"models": {"claude-x": {"limit": {"input": 200000}, "release_date": "2026-05-01"}}},
}


async def test_a_refresh_keeps_only_release_dates(tmp_path):
    path = tmp_path / "models.json"
    registry = ModelRegistry(path)

    async def fetch() -> bytes:
        return json.dumps(REGISTRY).encode()

    assert await registry.refresh(fetch)
    assert registry.dated("codex", [{"id": "gpt-6"}, {"id": "gpt-old"}]) == [
        {"id": "gpt-6", "release_date": "2026-08-01"},
        {"id": "gpt-old", "release_date": None},
    ]
    # By its exact id, then by its name without a vendor; never from another provider's list.
    assert registry.dated("openrouter", [{"id": "openai/gpt-6:free"}, {"id": "vendor/gpt-6"}]) == [
        {"id": "openai/gpt-6:free", "release_date": "2026-08-02"},
        {"id": "vendor/gpt-6", "release_date": "2026-08-02"},
    ]
    assert registry.dated("ollama", [{"id": "gpt-6"}]) == [{"id": "gpt-6", "release_date": None}]
    assert json.loads(path.read_text()) == {
        "dates": {
            "openai": {"gpt-6": "2026-08-01"},
            "openrouter": {"openai/gpt-6:free": "2026-08-02"},
            "anthropic": {"claude-x": "2026-05-01"},
        }
    }
    # Read back as it was kept.
    assert ModelRegistry(path).dates == registry.dates


def test_a_file_an_earlier_version_kept_is_read(tmp_path):
    path = tmp_path / "models.json"
    kept = {"limits": {"openai": {"gpt-6": 272000}}, "dates": {"openai": {"gpt-6": "2026-08-01"}}}
    path.write_text(json.dumps(kept))
    registry = ModelRegistry(path)
    assert registry.dated("openai", [{"id": "gpt-6"}]) == [{"id": "gpt-6", "release_date": "2026-08-01"}]
    assert not registry.stale()


def test_the_whole_registry_an_earlier_version_kept_is_replaced(tmp_path):
    whole = tmp_path / "models-dev.json"
    whole.write_text(json.dumps(REGISTRY))
    old = time.time() - 3600
    os.utime(whole, (old, old))
    registry = ModelRegistry(tmp_path / "models.json")
    assert registry.dated("anthropic", [{"id": "claude-x"}]) == [
        {"id": "claude-x", "release_date": "2026-05-01"}
    ]
    assert not whole.exists()
    assert (tmp_path / "models.json").exists()


def _registry(**models):
    return {"openai": {"id": "openai", "name": "OpenAI", "models": models}}


GOOD = {"id": "gpt-x", "limit": {"context": 400000, "input": 272000}, "release_date": "2026-01-02"}


async def test_a_malformed_model_costs_only_itself(tmp_path):
    for bad in ({"release_date": 20260102}, {"release_date": ["2026-01-02"]}, {"limit": "128k"}):
        registry = ModelRegistry(tmp_path / "models.json")

        async def fetch(bad=bad) -> bytes:
            content = _registry(**{"gpt-x": GOOD, "odd": {"id": "odd", **bad}})
            return json.dumps({**content, "other": {"models": ["a", "b"]}}).encode()

        assert await registry.refresh(fetch)
        assert registry.dates == {"openai": {"gpt-x": "2026-01-02"}}
        (tmp_path / "models.json").unlink()


async def test_a_migrated_registry_is_as_old_as_it_was(tmp_path):
    whole = tmp_path / "models-dev.json"
    whole.write_text(json.dumps(_registry(**{"gpt-x": GOOD})))
    month = time.time() - 30 * 86400
    os.utime(whole, (month, month))
    registry = ModelRegistry(tmp_path / "models.json")
    assert registry.dates == {"openai": {"gpt-x": "2026-01-02"}}
    assert not whole.exists()
    assert registry.stale()


async def test_a_kept_file_that_cant_be_read_is_fetched_again(tmp_path):
    path = tmp_path / "models.json"
    path.write_text('{"dates": {"openai": {"gpt-x": "2026')  # cut short
    registry = ModelRegistry(path)

    async def fetch() -> bytes:
        return json.dumps(_registry(**{"gpt-x": GOOD})).encode()

    assert registry.stale()
    assert await registry.refresh(fetch)
    assert registry.dates == {"openai": {"gpt-x": "2026-01-02"}}
