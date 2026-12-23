import base64
from pathlib import Path

import pytest

from proseview.chat_images import image_content, image_path, prompt_image_inputs, store_image

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jK1sAAAAASUVORK5CYII=")


def test_pasted_images_round_trip_and_are_attached_once(tmp_path):
    image = store_image(tmp_path, base64.b64encode(PNG).decode(), "Clipboard.png")
    prompt = f'Compare ![Clipboard]({image["url"]}) with ![same image]({image["url"]})'
    inputs = prompt_image_inputs(tmp_path, prompt)
    assert len(inputs) == 1
    assert Path(inputs[0]["path"]).read_bytes() == PNG
    assert image_content(inputs[0]["path"]) == ("image/png", base64.b64encode(PNG).decode())


@pytest.mark.parametrize("data", ["not base64!", "", base64.b64encode(b"<svg>not a raster image</svg>").decode()])
def test_upload_rejects_invalid_image_data(tmp_path, data):
    with pytest.raises(ValueError):
        store_image(tmp_path, data)
    assert not list(tmp_path.rglob("*.png"))


def test_managed_image_references_cannot_escape_the_book(tmp_path):
    with pytest.raises(ValueError):
        image_path(tmp_path, "../private.png")
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG)
    directory = tmp_path / ".proseview" / "chat-images"
    directory.mkdir(parents=True)
    name = "a" * 32 + ".png"
    (directory / name).symlink_to(outside)
    with pytest.raises(ValueError):
        image_path(tmp_path, name)
    (directory / name).unlink()
    directory.rmdir()
    directory.symlink_to(tmp_path.parent)
    with pytest.raises(ValueError):
        image_path(tmp_path, name)


def test_prompt_image_limit_and_unrelated_markdown(tmp_path):
    urls = [store_image(tmp_path, base64.b64encode(PNG).decode())["url"] for _ in range(9)]
    with pytest.raises(ValueError, match="8 images"):
        prompt_image_inputs(tmp_path, " ".join(urls))
    assert prompt_image_inputs(tmp_path, "![remote](https://example.com/a.png) [file](/etc/passwd)") == []
