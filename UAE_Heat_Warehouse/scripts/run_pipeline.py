# ============================================================
# Runs the warehouse pipeline in order, stopping at the first
# failure. 04_load.py rebuilds the database, so every run that
# includes the load also re-runs validation and the heat-profile
# clustering, forecasting and prescriptive steps, so post-load tables are never left empty.
#
#   python run_pipeline.py            # all steps (02-08)
#   python run_pipeline.py --from 04  # reload, validate, cluster, forecast, prescriptive
#   python run_pipeline.py --from 06  # clustering, forecast, prescriptive
# ============================================================
import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STEPS = ["02_extract.py", "03_transform.py", "04_load.py",
         "05_validate.py", "06_cluster_heat_profiles.py", "07_forecast_lst.py", "08_prescriptive_greening.py"]

ap = argparse.ArgumentParser()
ap.add_argument("--from", dest="start", default="02", help="first step number to run (02-08)")
start = ap.parse_args().start.zfill(2)
todo = [s for s in STEPS if s[:2] >= start]
if not todo:
    sys.exit(f"No step {start}; choose one of {[s[:2] for s in STEPS]}")

for step in todo:
    print(f"\n=== {step} " + "=" * (50 - len(step)), flush=True)
    if subprocess.run([sys.executable, str(HERE / step)], cwd=HERE).returncode != 0:
        sys.exit(f"Pipeline stopped: {step} failed")
print("\nPipeline complete:", ", ".join(todo))
