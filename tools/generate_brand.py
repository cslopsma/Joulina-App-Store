from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUTPUT = Path("custom_components/joulina_app_store/brand")
OUTPUT.mkdir(parents=True, exist_ok=True)
FONT_PATH = "C:/Windows/Fonts/arialbd.ttf"


def create_icon(size: int, name: str) -> None:
    image = Image.new("RGBA", (size, size), (8, 127, 140, 255))
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(FONT_PATH, int(size * 0.62))
    bbox = draw.textbbox((0, 0), "J", font=font)
    text_width = bbox[2] - bbox[0]
    draw.text(
        ((size - text_width) / 2, -int(size * 0.075)),
        "J",
        font=font,
        fill=(255, 255, 255, 255),
    )
    draw.rectangle((0, int(size * 0.94), int(size * 0.38), size), fill=(237, 106, 90, 255))
    image.save(OUTPUT / name)


create_icon(256, "icon.png")
create_icon(512, "icon@2x.png")
