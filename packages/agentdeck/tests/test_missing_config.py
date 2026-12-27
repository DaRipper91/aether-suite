from agentdeck import health, model


def test_a_missing_config_file_is_normal_not_an_error(tmp_path, monkeypatch, capsys) -> None:
    for module in (model, health):
        monkeypatch.setattr(module, "config_file", lambda: tmp_path / "absent.toml")
    assert model.project_roots()[0].name == "Projects"
    assert not [f for f in health.doctor([]) if "config.toml" in f.message]
    assert capsys.readouterr().err == ""
