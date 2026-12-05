import os
import tempfile

# isolate tests from the real data folder (must run before kilowatcher.config is imported)
os.environ["KILOWATCHER_DATA"] = tempfile.mkdtemp(prefix="kilowatcher-test-")
