"""Pin calculation code and frozen model/term manifests into each task identity."""
import hashlib
from pathlib import Path
from analysis.prerace.term_contract import digest
ROOT=Path(__file__).resolve().parents[2]
def fingerprint():
 import json
 paths=json.loads((ROOT/'config/prediction_flow_dependency_files.json').read_text())
 if not isinstance(paths,list)or paths!=sorted(set(paths))or len(paths)>256:raise ValueError('unsafe recipe dependency manifest')
 for name in paths:
  p=ROOT/name
  if not isinstance(name,str)or Path(name).is_absolute()or '..'in Path(name).parts or p.is_symlink()or ROOT not in p.resolve().parents:raise ValueError('unsafe recipe path')
 return digest({p:(None if p=='config/kimarite_head_model.php' and not (ROOT/p).exists() else hashlib.sha256((ROOT/p).read_bytes()).hexdigest())for p in paths})
def task_key(request):return digest({k:v for k,v in request.items()if k!='exported_snapshot'})
