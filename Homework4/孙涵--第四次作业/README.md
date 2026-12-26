# 孙涵 · 第四次作业｜Shoebox 手机照片三维重建

## 查看 V21.1 离线演示

1. 下载并解压后，用 Chrome 或 Edge 打开 `demo/index.html`，保留同目录下的 4 个 MP4 文件。
2. 选择鞋款，左右拖动旋转。按空格播放或暂停，按左右方向键逐帧查看。

四组环视均已预渲染，无需安装 Python 或配置显卡。

## 运行代码

在本作业目录（含 `pyproject.toml`）下执行 `python -m research.synthetic` 可运行 CPU 测试，需先安装 NumPy。使用自己的照片重建，请参阅 [FreeSplatter-O 安装与运行说明](docs/setup.md)。

![鞋款环视预览](demo/orbit.webp)
