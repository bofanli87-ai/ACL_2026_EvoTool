import os
import subprocess
import sys
from pathlib import Path
here=Path(__file__).resolve().parent
os.environ['PYTHONDONTWRITEBYTECODE']='1'
os.environ['PYTHONIOENCODING']='utf-8'
subprocess.run([sys.executable,str(here/'run_experiment.py'),'--out',str(here/'repeat_r2_r3'),'--repeat-start','2','--repeats','2'],check=True)
subprocess.run([sys.executable,str(here/'run_experiment.py'),'--out',str(here/'controls_r1_r3'),'--cases','bfcl_44','bfcl_63','bfcl_58','bfcl_145','bfcl_27','--repeats','3'],check=True)
subprocess.run([sys.executable,str(here/'analyze_results.py')],check=True)
