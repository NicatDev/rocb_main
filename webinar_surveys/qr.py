from io import BytesIO

from PIL import Image, ImageOps

from ._vendor.qrcodegen import QrCode


def render_qr_png(url):
    qr = QrCode.encode_text(url, QrCode.Ecc.MEDIUM)
    size = qr.get_size()
    modules = bytes(
        0 if qr.get_module(column, row) else 255
        for row in range(size)
        for column in range(size)
    )
    image = ImageOps.expand(Image.frombytes('L', (size, size), modules), border=4, fill=255)
    image = image.resize((image.width * 10, image.height * 10), Image.Resampling.NEAREST)
    png = BytesIO()
    image.save(png, format='PNG')
    png.seek(0)
    return png
