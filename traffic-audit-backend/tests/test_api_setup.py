import pytest
from dotenv import dotenv_values
from pydantic import ValidationError

from scripts import configure_transcend


def test_setup_preserves_existing_config_and_hides_key(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "AUDIT_DATABASE_URL=sqlite:///existing.db\nKEEP_ME=value\n", encoding="utf-8"
    )
    key = "fixture-private-token"
    monkeypatch.setattr(configure_transcend.getpass, "getpass", lambda prompt: key)
    configure_transcend.main()
    values = dotenv_values(tmp_path / ".env")
    assert values["AUDIT_DATABASE_URL"] == "sqlite:///existing.db"
    assert values["KEEP_ME"] == "value"
    assert values["AUDIT_CHAT_MODEL"] == "gpt-5.6-sol"
    assert values["AUDIT_MODEL_API_BASE_URL"] == "https://transcendapi.xyz/v1"
    assert values["AUDIT_MODEL_API_KEY"] == key
    assert key not in capsys.readouterr().out


def test_setup_preserves_current_workspace_demo_database(tmp_path, monkeypatch):
    root = tmp_path / "outputs" / "backend"
    root.mkdir(parents=True)
    demo = tmp_path / "work" / "backend-running"
    demo.mkdir(parents=True)
    (demo / "audit.db").touch()
    monkeypatch.chdir(root)
    monkeypatch.setattr(configure_transcend.getpass, "getpass", lambda prompt: "fixture-private-token")
    configure_transcend.main()
    values = dotenv_values(root / ".env")
    assert values["AUDIT_DATABASE_URL"] == "sqlite:///" + (demo / "audit.db").as_posix()
    assert values["AUDIT_DATA_DIR"] == demo.as_posix()


def test_empty_key_does_not_create_incomplete_env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(configure_transcend.getpass, "getpass", lambda prompt: " ")
    with pytest.raises(ValidationError):
        configure_transcend.main()
    assert not (tmp_path / ".env").exists()
