# Running Shoebox locally

For the four recorded orbits, unzip the repository and double-click [demo/index.html](../demo/index.html). Leave the MP4 files next to the page. The player runs entirely in your browser with H.264 support.

The rest of this guide covers the **FreeSplatter-O application**. It needs an NVIDIA GPU. The [V21 renderer](../research/README.md) is a separate experiment.

## Environment

Use Linux, Python 3.10, Git, a C++ compiler, the CUDA development toolkit with `nvcc`, and an NVIDIA driver compatible with CUDA 12.8. The reference environment used an RTX 5090. Run the commands below in Bash at the repository root.

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip ninja
python -m pip install torch==2.7.1 torchvision==0.22.1 xformers==0.0.31 \
  --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r requirements/runtime.txt -r requirements/test.txt \
  -c requirements/constraints-5090.txt
python -m pip install -e . --no-deps --no-build-isolation
python -c "import torch; print(torch.__version__, torch.cuda.get_device_name())"
nvcc --version
```

Set `CUDA_HOME` to the CUDA toolkit root if the compiler is outside your normal search path. Review [upstream components](../THIRD_PARTY.md) before downloading them. The native setup script clones two pinned repositories into `third_party/`, initializes renderer submodules and builds the CUDA extension in the active environment.

```bash
bash scripts/setup_native.sh
python scripts/fetch_assets.py --vendor-only
python scripts/fetch_assets.py --weights-only
python -m shoebox.cli serve --host 127.0.0.1 --port 7860
```

Open [the local shoe shelf](http://127.0.0.1:7860). The first background removal may download U2NetP. The Chinese UI accepts JPG, PNG and WebP files up to 20 MB each. Pick one stationary shoe, use a fixed focal length and take overlapping views from the front, both sides and the heel. Try 4–8 images in diffuse light.

## Samples and command line

The sample button needs a separate download. This step fetches three Google Scanned Objects assets and prepares four synthetic previews for the demo. Skip it when using only your own photos.

```bash
python scripts/fetch_assets.py --samples-only
python -m shoebox.cli reconstruct --example
# Or pass your own paths
python -m shoebox.cli reconstruct front.jpg left.jpg heel.jpg right.jpg
```

The server and CLI store jobs in `data/outputs/` by default. A completed job includes the PLY file, a lightweight browser splat, an orbit video and camera diagnostics. The browser preview uses the constant color component. Distances are in arbitrary units. Landmark annotations support diagnostics and do not modify the geometry.

## Configuration and tests

Export variables shown in [the example environment](../.env.example) in your shell before starting. The scripts do not automatically load this file. For example, `export SHOEBOX_DATA_DIR="$HOME/shoebox-data"` changes the data root. Use the same setting for downloads and runtime. `bash scripts/run_server.sh` uses the active interpreter and reads `SHOEBOX_PORT`.

```bash
python -m pytest -q
python -m research.synthetic
```

The unit tests use local fixtures. The optional `scripts/validate_smoke.py` performs a GPU reconstruction with the sample assets and writes a job to your data directory.

**Keep the app private.** There are no user accounts or access controls. Anyone with access to the server can inspect or delete saved jobs. Keep the loopback bind and avoid committing your data directory.
