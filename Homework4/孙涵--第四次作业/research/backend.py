"""Single-device gsplat and image sampling helpers."""

import torch
import torch.nn.functional as F
from gsplat import rasterization

auto_deploy = False


def initialize():
    if not torch.cuda.is_available():
        raise RuntimeError("This renderer requires CUDA")
    device = torch.cuda.current_device()
    torch.cuda.set_per_process_memory_fraction(.50, device)
    return device


def gpu(x):
    return torch.as_tensor(x, dtype=torch.float32, device="cuda").contiguous()


def sample(x, uv):
    image = x.permute(2, 0, 1)[None]
    return F.grid_sample(image, uv[None]*2 - 1, align_corners=False)[0].permute(1, 2, 0)


def avg(x, r):
    r = max(1, r)
    image = x.permute(2, 0, 1)[None]
    pooled = F.avg_pool2d(image, (1, 2*r+1), 1, (0, r), count_include_pad=False)
    return F.avg_pool2d(pooled, (2*r+1, 1), 1, (r, 0), count_include_pad=False)[0].permute(1, 2, 0)


def fade(x):
    x = x.clamp(0, 1)
    return x*x*(3 - 2*x)


def grey(x):
    return x @ x.new_tensor([.27, .63, .10])


class Projection:
    def field(self, V, K, w, h):
        rgbd, alpha, _ = rasterization(
            *self.G, V.contiguous()[None], K.contiguous()[None], w, h,
            packed=True, near_plane=.01, render_mode="RGB+ED",
        )
        rgb = (rgbd[0, :, :, :3] + 1 - alpha[0]).clamp(0, 1)
        return rgb, alpha[0], rgbd[0, :, :, 3:4]
