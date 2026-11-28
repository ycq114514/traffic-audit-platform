from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from audit_backend import models  # noqa: F401
from audit_backend.db import Base


def test_frozen_initial_migration_and_repeat_upgrade(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    monkeypatch.setenv("AUDIT_DATABASE_URL", url)
    monkeypatch.setenv("AUDIT_ENVIRONMENT", "test")
    monkeypatch.setenv("AUDIT_TASK_MODE", "manual")
    monkeypatch.setenv("AUDIT_MODEL_PROVIDER", "disabled")
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "migrations"))
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    engine = create_engine(url)
    assert set(Base.metadata.tables).issubset(inspect(engine).get_table_names())
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0001"
        context = MigrationContext.configure(connection)
        assert compare_metadata(context, Base.metadata) == []
    engine.dispose()
