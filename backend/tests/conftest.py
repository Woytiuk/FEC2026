import os
import sys
from pathlib import Path

# Use a throwaway DB for tests; must be set before app.db is imported.
os.environ["WILDFIRE_DB_URL"] = "sqlite:///" + str(Path(__file__).parent / "test.db")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
