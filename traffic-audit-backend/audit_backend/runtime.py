from .config import Settings
from .db import Database
from .jobs import JobRunner


class Runtime:
    def __init__(self, settings: Settings):
        self.settings = settings
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        (settings.data_dir / "uploads").mkdir(exist_ok=True)
        self.db = Database(settings.database_url)
        self.jobs = JobRunner(self)
