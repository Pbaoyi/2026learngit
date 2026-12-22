"""运行完整分析。在当前 Python 环境按固定顺序调用各步骤。"""
import subprocess, sys
from pathlib import Path
root=Path(__file__).resolve().parent
commands=['analyze','spatial','verify','verify_spatial','plot','spatial_plot','presentation']
if '--full' in sys.argv or not (root/'数据/suzhou.json').exists():commands.insert(0,'extract')
for script in commands:
    print(f'正在运行 {script}.py',flush=True)
    subprocess.run([sys.executable,'-X','utf8',str(root/'代码'/f'{script}.py')],cwd=root,check=True)
print('完成。查看结果、图件和逐页讲稿。')
