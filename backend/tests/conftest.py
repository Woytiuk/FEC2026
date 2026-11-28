import os
import sys
import tempfile
from pathlib import Path

# Throwaway DB and data folder for tests; must be set before app modules are imported.
_TMP = Path(tempfile.mkdtemp(prefix="wildfire-test-"))
os.environ["WILDFIRE_DATA_DIR"] = str(_TMP)
os.environ["WILDFIRE_DB_URL"] = f"sqlite:///{_TMP / 'test.db'}"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
