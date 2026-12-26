"""Select an attention kernel without changing FreeSplatter's learned layers."""
from __future__ import annotations

from functools import partial
from types import SimpleNamespace


def get_attention_operator():
    import torch
    import xformers.ops as xops

    from .config import setting
    choice = setting("ATTENTION_OP", "auto")
    if choice not in {"auto", "cutlass", "default"}:
        raise ValueError("SHOEBOX_ATTENTION_OP must be auto, cutlass or default")
    # The 0.0.31 dispatcher selects its Hopper FA3 kernel on SM 12.0 and
    # fails at launch. Its CUTLASS forward/backward kernels work on this GPU.
    if choice == "cutlass" or (choice == "auto" and torch.cuda.get_device_capability(0)[0] >= 12):
        return xops.fmha.cutlass.FwOp, xops.fmha.cutlass.BwOp
    return None


def configure_freesplatter_attention():
    import xformers.ops as xops
    from freesplatter.models import transformer

    operator = get_attention_operator()
    if operator is None:
        transformer.xops = xops
        return "xformers_auto"
    # This pinned upstream module uses only this one xops function. Replace
    # its module reference, leaving the installed xformers API unchanged.
    transformer.xops = SimpleNamespace(
        memory_efficient_attention=partial(xops.memory_efficient_attention, op=operator))
    return "xformers_cutlass"
