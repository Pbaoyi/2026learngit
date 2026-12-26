from __future__ import annotations

import hashlib
from pathlib import Path
import warnings

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

Image.MAX_IMAGE_PIXELS = 24_000_000


def source_observation_mask(quality, size=512):
    """Pixels backed by the photograph, excluding padding outside its frame."""
    width, height = quality["original_size"]
    inverse = np.linalg.inv(np.asarray(quality["source_to_processed"], dtype=np.float64))
    ys, xs = np.mgrid[:512, :512]
    pixels = np.stack([xs, ys, np.ones_like(xs)], axis=-1) @ inverse.T
    sx, sy = pixels[:, :, 0] / pixels[:, :, 2], pixels[:, :, 1] / pixels[:, :, 2]
    observed = ((sx >= -0.5) & (sx < width - 0.5) & (sy >= -0.5) & (sy < height - 0.5)).astype(np.float32)
    return observed if size == 512 else cv2.resize(observed, (size, size), interpolation=cv2.INTER_AREA)


def prepare_images(paths, output_dir: Path, remove_background=True):
    output_dir.mkdir(parents=True, exist_ok=True)
    prepared, masks, reports = [], [], []
    hashes = set()
    for index, path in enumerate(paths):
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        if digest in hashes:
            raise ValueError("有重复照片。请为每个视角选择不同的照片。")
        hashes.add(digest)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(path) as original:
                    original.load()
                    image = ImageOps.exif_transpose(original).convert("RGBA")
        except (UnidentifiedImageError, OSError, Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
            raise ValueError("照片无法读取或像素数量过大，请使用有效的 JPG、PNG 或 WebP，分辨率不超过 2400 万像素。") from exc
        width, height = image.size
        if min(width, height) < 128:
            raise ValueError("照片分辨率过低，请使用短边至少 128 像素的原图。")
        # Retain supplied alpha; otherwise use generic foreground matting.
        has_alpha = np.asarray(image.getchannel("A")).min() < 250
        segmentation = {"method": "supplied_alpha" if has_alpha else "disabled", "seconds": 0.0}
        if remove_background and not has_alpha:
            from .segmentation import segment_foreground
            image, segmentation = segment_foreground(image)
        array = np.asarray(image)
        ys, xs = np.where(array[:, :, 3] > 32)
        if len(xs) < 64:
            raise ValueError("没有识别到足够的前景，请换一张主体清晰的照片，或关闭自动去背景。")
        bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
        crop = image.crop(bbox)
        side = max(1, int(np.ceil(max(crop.size) / 0.9)))
        canvas = Image.new("RGBA", (side, side), (255, 255, 255, 0))
        pad_x, pad_y = (side - crop.width) // 2, (side - crop.height) // 2
        canvas.paste(crop, (pad_x, pad_y))
        canvas = canvas.resize((512, 512), Image.Resampling.LANCZOS)
        rgba = np.asarray(canvas).astype(np.float32) / 255
        alpha = rgba[:, :, 3:4]
        rgb = rgba[:, :, :3] * alpha + 1 - alpha
        gray = cv2.cvtColor((rgb * 255).astype(np.uint8), cv2.COLOR_RGB2GRAY)
        blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        notices = []
        if segmentation.get("selection_ambiguous"):
            notices.append("检测到大小接近的多个主体，请检查处理后的照片是否只保留了目标鞋子。")
        if segmentation.get("fallback_reason"):
            notices.append("已回退到通用去背景，请检查是否混入其他物品。")
        if blur < 40:
            notices.append("这张照片可能偏模糊，建议使用对焦清晰的原图。")
        if min(width, height) < 512:
            notices.append("原图短边低于 512 像素，细节可能不足。")
        touches_boundary = bbox[0] <= 1 or bbox[1] <= 1 or bbox[2] >= width - 1 or bbox[3] >= height - 1
        foreground_fraction = len(xs) / (width * height)
        if (remove_background or has_alpha) and touches_boundary:
            notices.append("主体掩膜接触原图边缘，可能有鞋子裁切或背景分割失败，请检查这张照片。")
        if remove_background and foreground_fraction > 0.95:
            notices.append("前景几乎覆盖整张照片，请检查去背景结果。")
        factor = 512 / side
        source_to_processed = [[factor, 0, factor * (pad_x - bbox[0] + 0.5) - 0.5],
                               [0, factor, factor * (pad_y - bbox[1] + 0.5) - 0.5], [0, 0, 1]]
        canvas.save(output_dir / f"{index + 1:02d}.png")
        prepared.append(np.transpose(rgb, (2, 0, 1)))
        masks.append(np.transpose(alpha, (2, 0, 1)))
        reports.append({"index": index + 1, "original_size": [width, height],
                        "foreground_bbox": list(bbox), "blur_score": round(blur, 2),
                        "alpha_supplied": bool(has_alpha), "warnings": notices, "sha256": digest,
                        "touches_image_boundary": bool(touches_boundary),
                        "foreground_fraction": round(foreground_fraction, 5),
                        "segmentation": segmentation,
                        "source_to_processed": source_to_processed,
                        "point_coordinate_note": "EXIF-oriented original pixel centers to 512px normalized pixel centers"})
    strip = Image.new("RGB", (256 * len(prepared), 256), "white")
    for index, rgb in enumerate(prepared):
        preview = Image.fromarray((np.transpose(rgb, (1, 2, 0)) * 255).astype(np.uint8)).resize((256, 256))
        strip.paste(preview, (256 * index, 0))
    strip.save(output_dir.parent / "inputs.jpg", quality=90)
    return np.stack(prepared), np.stack(masks), reports
