"""`agent_message_peers.<name>.show_tabs`: what is of the shape is read, and a mistake costs only itself."""
import json
import logging

import pytest

import backend._common.config as config_mod

SHOWN = {"agent": "a", "as_agent": "b", "tiers": ["normal", "tiers/A", "tiers/A/tiers/B"]}


def _configure(tmp_path, monkeypatch, show_tabs: object) -> None:
    entry = {"url": "http://home.test", "address": "100.64.0.9", "show_tabs": show_tabs}
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"agents": {"b": {}}, "agent_message_peers": {"home": entry}}))
    monkeypatch.setattr(config_mod, "CONFIG_PATH", path)
    config_mod.get_config.cache_clear()


def test_a_setting_of_the_shape_is_read(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch, SHOWN)
    assert config_mod.AGENT_MESSAGE_PEERS["home"]["show_tabs"] == SHOWN


@pytest.mark.parametrize("wrong", [
    "normal", {}, {**SHOWN, "tiers": []}, {**SHOWN, "tiers": "normal"}, {**SHOWN, "tiers": ["A"]},
    {**SHOWN, "tiers": ["tiers/.."]}, {**SHOWN, "agent": ""}, {**SHOWN, "as_agent": 1}, {**SHOWN, "extra": 1},
])
def test_a_wrong_setting_is_dropped_alone_and_said_once_at_the_start(tmp_path, monkeypatch, caplog, wrong):
    _configure(tmp_path, monkeypatch, wrong)
    peer = config_mod.AGENT_MESSAGE_PEERS["home"]
    assert peer["url"] == "http://home.test" and "show_tabs" not in peer
    with caplog.at_level(logging.WARNING, logger=config_mod.__name__):
        config_mod.validate_runtime_paths()
    assert len([line for line in caplog.messages if "home.show_tabs" in line]) == 1
