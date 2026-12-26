"""Minimal, replaceable FreeSplatter-O adapter; no diffusion or mesh generation."""
from __future__ import annotations

import gc
import json
from pathlib import Path
import sys
import time

import numpy as np
from PIL import Image

from .config import CHECKPOINT, DATA, UPSTREAM, setting
from .diagnostics import StageRecorder
from .geometry import supported_camera_coverage, rotate_sh1_coefficients, orbit_framing
from .preprocess import prepare_images


class ReconstructionEngine:
    def __init__(self):
        self.model = None
        self.load_seconds = 0.0
        self.attention_backend = None

    def load(self, checkpoint=None):
        if (DATA / "gpu-paused").exists():
            raise RuntimeError("GPU 重建已暂停，请稍后重试。")
        if self.model is not None:
            return
        if not CHECKPOINT.is_file():
            raise RuntimeError("尚未下载重建权重，请先运行 scripts/fetch_assets.py。")
        if not (UPSTREAM / "configs/freesplatter-object.yaml").exists():
            raise RuntimeError("没有找到 FreeSplatter 源码，请先运行 bash scripts/setup_native.sh。")
        mark = checkpoint or (lambda *args, **kwargs: None)
        mark("load.imports.begin")
        sys.path.insert(0, str(UPSTREAM))
        import torch
        from omegaconf import OmegaConf
        from safetensors.torch import load_file
        from freesplatter.models.model import FreeSplatterModel
        mark("load.imports.end")
        if not torch.cuda.is_available():
            raise RuntimeError("GPU 不可用，请检查 CUDA 环境。")
        from .attention import configure_freesplatter_attention
        self.attention_backend = configure_freesplatter_attention()
        mark("load.attention", backend=self.attention_backend)
        torch.set_num_threads(max(1, min(8, int(setting("CPU_THREADS", "8")))))
        t0 = time.perf_counter()
        config = OmegaConf.load(UPSTREAM / "configs/freesplatter-object.yaml")
        mark("load.model_cpu.begin")
        model = FreeSplatterModel(**config.model.params)
        mark("load.model_cpu.end")
        mark("load.weights.begin")
        state = load_file(str(CHECKPOINT), device="cpu")
        model.load_state_dict(state, strict=True)
        del state
        mark("load.weights.end")
        mark("load.cuda_transfer.begin")
        self.model = model.eval().to(device="cuda", dtype=torch.float16)
        torch.cuda.synchronize()
        mark("load.cuda_transfer.end")
        self.load_seconds = time.perf_counter() - t0
        gc.collect()

    def reconstruct(self, paths, directory: Path, remove_background=True, progress=None, provenance="user_upload"):
        if (DATA / "gpu-paused").exists():
            raise RuntimeError("GPU 重建已暂停，请稍后重试。")
        import torch
        import cv2
        from scipy.spatial.transform import Rotation

        def update(stage, percent, message):
            recorder("stage", stage=stage, percent=percent)
            if progress:
                progress(stage, percent, message)

        directory.mkdir(parents=True, exist_ok=True)
        recorder = StageRecorder(directory / "events.jsonl")
        timings = {}
        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
        start = time.perf_counter()
        update("preprocess", 8, "整理照片与前景")
        rgb, alpha, quality = prepare_images(paths, directory / "processed", remove_background)
        timings["preprocess_seconds"] = time.perf_counter() - start
        update("model", 22, "准备重建模型")
        already_loaded = self.model is not None
        self.load(checkpoint=recorder)
        load_seconds = 0.0 if already_loaded else self.load_seconds
        from freesplatter.utils.camera_util import create_camera_to_world
        from freesplatter.utils.recon_util import estimate_focal
        from .camera import estimate_camera

        model = self.model
        preparation_peak_allocated = torch.cuda.max_memory_allocated()
        preparation_peak_reserved = torch.cuda.max_memory_reserved()
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
        images = torch.from_numpy(rgb).to(device="cuda", dtype=torch.float16)
        masks = torch.from_numpy(alpha).to(device="cuda", dtype=torch.float32)
        notices = [warning for item in quality for warning in item["warnings"]]
        update("inference", 35, "融合不同视角")
        t0 = time.perf_counter()
        with torch.inference_mode():
            recorder("inference.begin", input_count=len(paths))
            latent = model.forward_gaussians(images[None]).float()
        torch.cuda.synchronize()
        recorder("inference.end")
        timings["gaussian_inference_seconds"] = time.perf_counter() - t0

        update("poses", 55, "估计相机位置")
        t0 = time.perf_counter()
        points = latent[0, :, :3].reshape(len(paths), 512, 512, 3)
        opacity_grid = latent[0, :, 3 + model.sh_dim].sigmoid().reshape(len(paths), 512, 512)
        pose_masks = (masks[:, 0] > 0.1) & (opacity_grid > 0.05)
        focal = float(estimate_focal(points[0], pp=model.pp.float(), mask=pose_masks[0]).item())
        if not np.isfinite(focal) or focal < 100 or focal > 3000:
            notices.append("焦距估计不稳定，预览采用默认焦距。")
            focal = 550.0
        poses, indices, camera_fits = [], [], []
        for index in range(len(paths)):
            valid_mask = pose_masks[index].cpu().numpy()
            try:
                if valid_mask.sum() < 20:
                    raise ValueError("Insufficient foreground correspondences")
                pose, fit = estimate_camera(points[index].cpu().numpy(), valid_mask,
                                            focal_hint=focal if index == 0 else None)
                if not np.isfinite(pose).all():
                    raise ValueError("PnP failed")
                poses.append(pose)
                indices.append(index)
                camera_fits.append(fit)
                recorder("poses.view.end", index=index, **fit)
                if fit["inlier_fraction"] < 0.35:
                    notices.append(f"第 {index + 1} 张照片的相机拟合支持较少，补拍建议和几何辅助需谨慎参考。")
            except (ValueError, TypeError, RuntimeError, cv2.error):
                notices.append(f"第 {index + 1} 张照片的相机位置未能可靠估计。")
        timings["pose_estimation_seconds"] = time.perf_counter() - t0

        update("export", 67, "保存可交互模型")
        t0 = time.perf_counter()
        raw = latent[0]
        opacity_index = 3 + model.sh_dim
        keep = torch.isfinite(raw).all(dim=1) & (raw[:, opacity_index].sigmoid() > 0.005)
        keep &= torch.linalg.vector_norm(raw[:, -4:], dim=1) > 1e-8
        raw = raw[keep]
        render_latent = latent[:, keep]
        if len(raw) < 128:
            raise ValueError("没有生成足够的有效高斯点，请换一组背景简单、视角有重叠的照片。")
        canonical = create_camera_to_world(torch.tensor([0.0, -2.0, 0.0]), camera_system="opencv").to(raw)
        rotation, translation = canonical[:3, :3], canonical[:3, 3]
        xyz, features, opacity, scaling, quat = raw.split([3, model.sh_dim, 1, 3, 4], dim=-1)
        xyz = xyz @ rotation.T + translation
        features = features.reshape(len(raw), model.sh_dim // 3, 3)
        features = torch.as_tensor(rotate_sh1_coefficients(features.cpu().numpy(), rotation.cpu().numpy()), device="cuda")
        rotation_matrices = Rotation.from_quat(quat.cpu().numpy()[:, [1, 2, 3, 0]]).as_matrix()
        rotation_matrices = rotation.cpu().numpy() @ rotation_matrices
        rotations = Rotation.from_matrix(rotation_matrices).as_quat()[:, [3, 0, 1, 2]]
        rotations = torch.as_tensor(rotations, device="cuda", dtype=torch.float32)
        pc = model.gs_renderer.gaussian_model.set_data(xyz, features, scaling, rotations, opacity)
        recorder("export.ply.begin", gaussian_count=len(raw))
        pc.save_ply(str(directory / "model.ply"))
        recorder("export.ply.end")

        # Standard 32-byte .splat preview: same geometry, DC color only. Full SH1 PLY is retained.
        rows = np.zeros((len(raw), 32), dtype=np.uint8)
        floats = rows.view(np.float32).reshape(-1, 8)
        floats[:, :3] = xyz.cpu().numpy()
        floats[:, 3:6] = pc.get_scaling.cpu().numpy()
        rows[:, 24:27] = np.clip((features[:, 0].cpu().numpy() * 0.28209479177387814 + 0.5) * 255, 0, 255).astype(np.uint8)
        rows[:, 27] = np.clip(opacity.sigmoid().cpu().numpy().ravel() * 255, 0, 255).astype(np.uint8)
        rows[:, 28:32] = np.clip(pc.get_rotation.cpu().numpy() * 128 + 128, 0, 255).astype(np.uint8)
        rows.tofile(directory / "scene.splat")

        framing = orbit_framing(xyz.cpu().numpy(), opacity.sigmoid().cpu().numpy(), focal)
        center = torch.tensor(framing["center"], device="cuda", dtype=torch.float32)
        radius = framing["radius"]
        coverage = None
        if len(poses) >= 2:
            poses_world = canonical.cpu().numpy()[None] @ np.stack(poses)
            try:
                coverage = supported_camera_coverage(poses_world, center.cpu().numpy(), indices, camera_fits, len(paths))
            except ValueError:
                notices.append("相机位置不稳定，暂不提供补拍角度。")
        else:
            notices.append("有效相机位置不足，暂不提供补拍角度。")
        if coverage is None:
            notices.append("可靠位姿不足，暂不显示补拍角度；请先增加相邻且重叠的视角。")
        (directory / "coverage.json").write_text(json.dumps(coverage, indent=2))
        (directory / "cameras.json").write_text(json.dumps({"convention": "opencv", "frame": "first-camera reference", "indices": indices, "c2w": [p.tolist() for p in poses], "focal_pixels": focal,
            "per_view": camera_fits, "intrinsics_note": "Estimated per normalized view; principal point assumed at image center. Not a measured calibration."}, indent=2))
        timings["export_seconds"] = time.perf_counter() - t0

        update("preview", 80, "渲染环绕预览")
        t0 = time.perf_counter()
        import imageio.v2 as imageio
        writer = None
        try:
            writer = imageio.get_writer(str(directory / "orbit.mp4"), fps=24, codec="libx264", quality=8)
            with torch.inference_mode():
                for frame in range(48):
                    recorder("preview.frame.begin", frame=frame)
                    angle = 2 * np.pi * frame / 48
                    position = center + torch.tensor([radius * np.sin(angle), -radius * np.cos(angle), radius * 0.12], device="cuda", dtype=torch.float32)
                    camera_world = create_camera_to_world(position, look_at=center, up_world=torch.tensor([0.0, 0.0, 1.0], device="cuda"), camera_system="opencv")
                    camera = canonical.inverse() @ camera_world
                    intrinsics = torch.tensor([focal / 512, focal / 512, 0.5, 0.5], device="cuda")
                    rendering = model.forward_renderer(render_latent, camera[None, None], intrinsics[None, None])["image"][0, 0]
                    image = (rendering.clamp(0, 1).permute(1, 2, 0).cpu().numpy() * 255).astype(np.uint8)
                    if frame == 0:
                        Image.fromarray(image).save(directory / "preview.jpg", quality=92)
                    writer.append_data(image)
                    recorder("preview.frame.end", frame=frame)
        finally:
            if writer is not None:
                writer.close()
        timings["preview_render_seconds"] = time.perf_counter() - t0
        timings["total_seconds"] = time.perf_counter() - start
        report = {
            "schema_version": 1, "product": "shoebox", "subject": "single_shoe", "backend": "FreeSplatter-O", "precision": "float16", "input_count": len(paths),
            "attention_backend": self.attention_backend,
            "segmentation_methods": sorted({item["segmentation"]["method"] for item in quality}),
            "pipeline_peak_allocated_vram_gib": round(max(preparation_peak_allocated, torch.cuda.max_memory_allocated()) / 1024**3, 3),
            "pipeline_peak_reserved_vram_gib": round(max(preparation_peak_reserved, torch.cuda.max_memory_reserved()) / 1024**3, 3),
            "input_resolution": [512, 512], "provenance": provenance,
            "gaussian_count": len(raw), "timings": {k: round(v, 3) for k, v in timings.items()},
            "model_load_seconds": round(load_seconds, 3),
            "gpu": torch.cuda.get_device_name(0),
            "peak_allocated_vram_gib": round(torch.cuda.max_memory_allocated() / 1024**3, 3),
            "peak_reserved_vram_gib": round(torch.cuda.max_memory_reserved() / 1024**3, 3),
            "ply_bytes": (directory / "model.ply").stat().st_size,
            "splat_bytes": (directory / "scene.splat").stat().st_size,
            "quality": quality, "warnings": list(dict.fromkeys(notices)), "coverage": coverage,
            "viewer_center": [float(center[0]), float(center[2]), -float(center[1])], "viewer_radius": radius,
            "preview_framing": framing,
            "camera_valid_views": [index + 1 for index in indices],
            "preview_note": "The compact splat preview retains DC color; download PLY for full first-order spherical harmonics.",
            "scale_note": "Reconstruction scale is arbitrary; do not interpret coordinates as metres.",
        }
        (directory / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        update("complete", 100, "重建完成")
        del latent, raw, images, masks
        torch.cuda.empty_cache()
        return report
