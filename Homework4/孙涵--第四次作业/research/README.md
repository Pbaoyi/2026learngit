# V21 research renderer

Render an existing 3D Gaussian cloud from a new camera using registered input photos. This extraction includes the V21 two-layer depth estimator, visibility-aware reprojection, optical flow, bounded luminance transfer, and optional planar charts. Bring your own geometry, poses, and masks. Training, pose estimation, photo segmentation, and viewer asset packing are outside this module.

## Smoke tests

Run from the repository root. The first test needs only NumPy and checks two numerical primitives used by the renderer. The second also needs a CUDA-enabled PyTorch environment, a compatible gsplat build with arbitrary-channel rasterization and RGB+ED support, and OpenCV with DIS and ECC. It exercises a synthetic cloud without charts. Both tests passed on a CUDA 12.8 host with PyTorch 2.7.1, gsplat 1.5.3 and OpenCV 4.10.0.

```sh
python -m research.synthetic
python -m research.synthetic --cuda
```

## Render

```python
from research.renderer21 import LayeredProjection

model = LayeredProjection(
    means, quats, scales, opacities, colors, views, focal, rgba,
    anchors=(),  # optional input annotations
)
result = model.render(target_view, target_K, 896, 896, variant="joint")
```

Use NumPy arrays or tensors on the current CUDA device. See [synthetic.py](synthetic.py) for a complete example.

- Supply world-space means and positive linear scales as N×3 arrays, quaternions as N×4 in wxyz order, opacities as N, and constant RGB as N×3. Opacity and RGB are in [0, 1]. Centre the object at the origin. Camera-space near clipping is 0.01 scene units.
- Pass B×4×4 world-to-camera matrices with positive z forward and y down. Input photos are B×S×S×4 uint8 RGBA with an even side of at least 64. Use unpremultiplied RGB and foreground coverage in alpha. All sources share a centred principal point and a single focal length divided by S. Correct lens distortion beforehand.
- The target takes a 4×4 world-to-camera matrix, a 3×3 pinhole matrix in pixels with zero skew, width, and height. Pixel centres start at 0.5. The H×W×4 CUDA result contains RGB **already composited over white** and the original coverage. Applying alpha to RGB again would whiten the edges.
- An optional chart is a tuple `(input_index, label, cx, cy, half_width, half_height, clockwise_degrees)`. Index from zero. Coordinates and extents are fractions of the square source image. Select a small, visible, approximately planar patch. Use `"patch"` for generic regions. The special label `"footbed"` requires red ink. Unsupported plane fits raise an error. Charts are manually selected input regions.

| Variant | Two layers | Detail transfer | Optional charts |
|---|---|---|---|
| sync | No | No | No |
| layers | Yes | No | No |
| uv | No | Yes | No |
| texture | No | Yes | Yes |
| auto | Yes | Yes | No |
| joint | Yes | Yes | Yes |

The constructor rebuilds source depth from the supplied cloud, retains the source images and depth buffers in GPU memory, and sets the process-wide PyTorch CUDA allocator fraction to 0.50 on the current device. This limit does not cover all native allocations. Use a dedicated process. Automatic deployment is disabled.

Depth separation is estimated from visible mass in 32 bins. Fully occluded surfaces cannot be recovered. Registration can fail around reflections, grazing views, and fine lettering. The public adapter omits the historical stale-cache baseline and private experiment annotations. No dataset or trained weights are bundled.
