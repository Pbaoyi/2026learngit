from PIL import Image
import numpy as np
import pytest

from shoebox.preprocess import prepare_images, source_observation_mask


def test_transparent_portrait_is_padded_without_clipping_subject(tmp_path):
    image = Image.new("RGBA", (200, 500), (0, 0, 0, 0))
    image.paste((220, 40, 30, 255), (20, 10, 180, 490))
    path = tmp_path / "portrait.png"
    image.save(path)
    rgb, mask, quality = prepare_images([path], tmp_path / "job/processed", False)
    assert rgb.shape == (1, 3, 512, 512)
    assert np.all(mask[0, :, [0, -1], :] == 0)
    assert np.all(mask[0, :, :, [0, -1]] == 0)
    assert quality[0]["foreground_bbox"] == [20, 10, 180, 490]
    assert rgb[0, 0, 256, 256] > rgb[0, 1, 256, 256]
    transform = np.array(quality[0]["source_to_processed"])
    source_point = np.array([80, 250, 1])
    processed_point = transform @ source_point
    np.testing.assert_allclose(np.linalg.inv(transform) @ processed_point, source_point)
    assert not quality[0]["touches_image_boundary"]


def test_foreground_touching_original_border_is_reported(tmp_path):
    image = Image.new("RGBA", (600, 400), (0, 0, 0, 0))
    image.paste((20, 30, 40, 255), (0, 30, 580, 370))
    path = tmp_path / "clipped.png"
    image.save(path)
    _, _, quality = prepare_images([path], tmp_path / "processed", False)
    assert quality[0]["touches_image_boundary"]
    assert any("原图边缘" in notice for notice in quality[0]["warnings"])


def test_identical_photographs_are_rejected(tmp_path):
    path = tmp_path / "photo.png"
    Image.new("RGB", (256, 256), "red").save(path)
    with pytest.raises(ValueError, match="重复"):
        prepare_images([path, path], tmp_path / "processed", False)


def test_corrupt_image_has_an_actionable_error(tmp_path):
    path = tmp_path / "broken.jpg"
    path.write_bytes(b"This is not an image")
    with pytest.raises(ValueError, match="照片无法读取"):
        prepare_images([path], tmp_path / "processed", False)


def test_padding_beyond_the_original_photo_is_not_a_background_observation():
    quality = {"original_size": [200, 200], "source_to_processed": [[1, 0, 50], [0, 1, 30], [0, 0, 1]]}
    observed = source_observation_mask(quality)
    assert observed[100, 100] == 1
    assert observed[15, 100] == 0
    assert observed[100, 20] == 0
    assert observed[300, 300] == 0


def test_padding_covered_by_the_original_photo_remains_observed():
    quality = {"original_size": [1000, 800], "source_to_processed": [[1, 0, -200], [0, 1, -100], [0, 0, 1]]}
    assert source_observation_mask(quality).all()
