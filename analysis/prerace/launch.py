"""Select isolated, pinned venv without modifying system or model files."""
import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from analysis.prerace.term_contract import read_json,TermError
ROOT=Path(__file__).resolve().parents[2]


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--runtime-settings',required=True);a,rest=ap.parse_known_args()
    try:
        path=Path(a.runtime_settings);st=path.stat()
        if path.is_symlink()or st.st_uid!=os.getuid()or stat.S_IMODE(st.st_mode)!=0o600:raise TermError('PRIVATE_RUNTIME_SETTINGS_REQUIRED')
        cfg=read_json(path)
        if set(cfg)!={'format','legacy141','modern191'}or cfg['format']!='prerace-runtime-settings/v1':raise TermError('RUNTIME_SETTINGS_FORMAT')
        place=rest[rest.index('--place')+1]if '--place'in rest else None
        six=['AMG','ASY','BWK','EDG','HWJ','MKN'];label='legacy141'if place in six else'modern191';runtime=cfg[label]
        if set(runtime)!={'root','native_library_dir','sklearn','numpy'}:raise TermError('RUNTIME_PROFILE_FIELDS')
        v=Path(runtime['root']);python=v/'bin/python';native=Path(runtime['native_library_dir'])
        if not v.is_absolute()or v.is_symlink()or not python.is_file()or v.stat().st_uid!=os.getuid()or stat.S_IMODE(v.stat().st_mode)!=0o700 or native.parent!=v/'lib':raise TermError('PRIVATE_VENV_REQUIRED')
        env={k:val for k,val in os.environ.items()if not k.startswith('PG')and k not in ('PYTHONPATH','LD_PRELOAD','LD_LIBRARY_PATH')};env.update(LD_LIBRARY_PATH=str(native),PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',NUMEXPR_NUM_THREADS='1')
        q=subprocess.run([str(python),'-B','-c','import importlib.metadata as m,json;print(json.dumps({k:m.version(k)for k in ["scikit-learn","numpy"]}))'],env=env,capture_output=True,text=True,timeout=10)
        expected={'scikit-learn':runtime['sklearn'],'numpy':runtime['numpy']}
        if q.returncode or json.loads(q.stdout)!=expected:raise TermError('PINNED_RUNTIME_MISMATCH')
        os.chdir(ROOT);os.execve(str(python),[str(python),'-B','-m','analysis.prerace.predict',*rest],env)
    except Exception as ex:
        print(json.dumps({'status':'held','reason':str(ex)if isinstance(ex,TermError)else type(ex).__name__}),file=sys.stderr);return 2
if __name__=='__main__':raise SystemExit(main())
