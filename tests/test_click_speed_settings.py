import tkinter as tk

import pytest

from dofus_panel import DofusPanel, SettingsVariables
from localization import LANGUAGE_LABELS
from panel_settings import load_panel_config, save_json


@pytest.mark.parametrize("old_config", [
    {}, {"click_speed": None}, {"click_speed": []}, {"click_speed": "unknown"},
])
def test_missing_or_invalid_speed_keeps_the_previous_click_timing(tmp_path, old_config):
    path = tmp_path / "panel.json"
    save_json(path, {"previous_key": "F2", **old_config})
    config = load_panel_config(path)
    assert config["click_speed"] == "stable"
    assert config["previous_key"] == "F2"


@pytest.mark.parametrize("speed, french, english", [
    ("fast", "Rapide (60 FPS)", "Fast (60 FPS)"),
    ("balanced", "Équilibré (30 FPS)", "Balanced (30 FPS)"),
    ("stable", "Stable (15 FPS)", "Stable (15 FPS)"),
])
@pytest.mark.parametrize("language, new_language", [("fr", "en"), ("en", "fr")])
def test_settings_display_save_and_reopen_each_speed(
    tmp_path, speed, french, english, language, new_language,
):
    path = tmp_path / "panel.json"
    panel = object.__new__(DofusPanel)
    save_json(path, {"language": language, "click_speed": "balanced"})
    panel.config_data = load_panel_config(path)
    master = tk.Tcl()
    fields = SettingsVariables.from_panel(master, panel)
    assert fields.click_speed.get() == ("Équilibré (30 FPS)" if language == "fr" else "Balanced (30 FPS)")

    labels = {"fr": french, "en": english}
    assert fields.click_speed_labels[speed] == labels[language]
    fields.click_speed.set(labels[language])
    fields.language.set(LANGUAGE_LABELS[new_language])
    assert panel.config_data["click_speed"] == "balanced"
    panel.config_data.update(fields.config_updates())
    save_json(path, panel.config_data)

    panel.config_data = load_panel_config(path)
    assert panel.config_data["click_speed"] == speed
    assert panel.config_data["language"] == new_language
    reopened = SettingsVariables.from_panel(master, panel)
    assert reopened.click_speed.get() == labels[new_language]
