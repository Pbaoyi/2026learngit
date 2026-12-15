"""从归档的子河网、逐站预报和统计表重绘全部 19 幅图，不覆盖原图。"""
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    folder = Path(__file__).resolve().parent
    for script in ("overview.py", "danube_cn.py", "analysis_cn.py"):
        subprocess.run([sys.executable, "-B", str(folder / script)], check=True)
    print("已重绘 A0–A6、B01–B12，输出至", folder.parent / "redrawn")
