"""Demo app for the gitignore-safety-linter example. Not a real project."""
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///app.db")
