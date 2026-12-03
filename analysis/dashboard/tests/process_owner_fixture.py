"""Artificial parent exercising the production owned-process helper."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from dashboard_process import run_owned
from dashboard_files import entry_lock
with entry_lock(Path(sys.argv[1]).parent,"single"):
 run_owned([sys.executable,"-B",str(Path(__file__).with_name("process_fixture.py")),"detached",sys.argv[1]],30)
