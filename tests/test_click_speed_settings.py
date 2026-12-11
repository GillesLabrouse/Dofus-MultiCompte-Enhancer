import tkinter as tk

import pytest

from dofus_panel import DofusPanel, SettingsVariables
from panel_settings import CLICK_SPEED_PRESETS, load_panel_config, save_json


@pytest.mark.parametrize("old_config", [
    {}, {"click_speed": None}, {"click_speed": []}, {"click_speed": "unknown"},
])
def test_missing_or_invalid_speed_keeps_the_previous_click_timing(tmp_path, old_config):
    path = tmp_path / "panel.json"
    save_json(path, {"previous_key": "F2", **old_config})
    config = load_panel_config(path)
    assert config["click_speed"] == "stable"
    assert config["previous_key"] == "F2"


@pytest.mark.parametrize("speed", CLICK_SPEED_PRESETS)
def test_settings_display_save_and_reopen_each_speed(tmp_path, speed):
    path = tmp_path / "panel.json"
    panel = object.__new__(DofusPanel)
    panel.config_data = load_panel_config(path)
    master = tk.Tcl()
    fields = SettingsVariables.from_panel(master, panel)
    assert fields.click_speed.get() == "Stable (15 FPS)"

    label, _ = CLICK_SPEED_PRESETS[speed]
    fields.click_speed.set(label)
    assert panel.config_data["click_speed"] == "stable"
    panel.config_data.update(fields.config_updates())
    save_json(path, panel.config_data)

    panel.config_data = load_panel_config(path)
    assert panel.config_data["click_speed"] == speed
    reopened = SettingsVariables.from_panel(master, panel)
    assert reopened.click_speed.get() == label
