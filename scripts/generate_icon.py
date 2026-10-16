import os
import sys
import shutil
import subprocess
from PIL import Image, ImageDraw, ImageFilter, ImageEnhance

# Обеспечиваем корректный вывод UTF-8 в консоль на любой ОС (включая Windows CI)
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def export_icon_assets(canvas):
    """Экспорт иконки во все необходимые форматы для macOS, Windows и Web."""
    os.makedirs("assets", exist_ok=True)
    os.makedirs("static", exist_ok=True)

    # 1. Сохранение PNG 1024x1024
    png_path = "assets/icon.png"
    static_png = "static/icon.png"
    canvas.save(png_path, "PNG")
    canvas.save(static_png, "PNG")
    print(f"[OK] PNG icon created: {png_path} and {static_png}")

    # 2. Сохранение .ico для Windows и favicon для веб-интерфейса
    ico_sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
    ico_images = []
    for s in ico_sizes:
        res = canvas.resize(s, Image.Resampling.LANCZOS)
        if s[0] <= 48:
            res = ImageEnhance.Sharpness(res).enhance(1.35)
        ico_images.append(res)

    ico_path = "assets/icon.ico"
    favicon_path = "static/favicon.ico"
    ico_images[0].save(ico_path, format="ICO", sizes=ico_sizes)
    ico_images[0].save(favicon_path, format="ICO", sizes=ico_sizes)
    print(f"[OK] ICO icon created: {ico_path} and {favicon_path}")

    # 3. Генерация .icns для macOS через iconutil
    try:
        iconset_dir = "assets/icon.iconset"
        os.makedirs(iconset_dir, exist_ok=True)
        sizes_map = {
            "icon_16x16.png": 16,
            "icon_16x16@2x.png": 32,
            "icon_32x32.png": 32,
            "icon_32x32@2x.png": 64,
            "icon_128x128.png": 128,
            "icon_128x128@2x.png": 256,
            "icon_256x256.png": 256,
            "icon_256x256@2x.png": 512,
            "icon_512x512.png": 512,
            "icon_512x512@2x.png": 1024,
        }
        for name, sz in sizes_map.items():
            resized = canvas.resize((sz, sz), Image.Resampling.LANCZOS)
            if sz <= 32:
                resized = ImageEnhance.Sharpness(resized).enhance(1.3)
            resized.save(os.path.join(iconset_dir, name))

        subprocess.run(["iconutil", "-c", "icns", iconset_dir, "-o", "assets/icon.icns"], check=True)
        print("[OK] ICNS icon for macOS created: assets/icon.icns")
        shutil.rmtree(iconset_dir, ignore_errors=True)
    except Exception as e:
        print(f"[INFO] iconutil skipped ({e}), PNG used")


def create_app_icon():
    master_path = "assets/offerly_master.png"
    if os.path.exists(master_path):
        print(f"Building Offerly icons from master: {master_path}")
        img = Image.open(master_path).convert("RGBA")
        cx, cy = 511, 520
        half = 415
        crop_box = (cx - half, cy - half, cx + half, cy + half)
        cropped = img.crop(crop_box).resize((884, 884), Image.Resampling.LANCZOS)

        scale = 4
        mask_hires = Image.new("L", (884 * scale, 884 * scale), 0)
        dm = ImageDraw.Draw(mask_hires)
        dm.rounded_rectangle([0, 0, 884 * scale, 884 * scale], radius=200 * scale, fill=255)
        mask = mask_hires.resize((884, 884), Image.Resampling.LANCZOS)
        cropped.putalpha(mask)

        canvas = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
        sh1 = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
        dsh1 = ImageDraw.Draw(sh1)
        dsh1.rounded_rectangle([70, 78, 1024 - 70, 1024 - 62], radius=200, fill=(0, 0, 0, 140))
        sh1 = sh1.filter(ImageFilter.GaussianBlur(16))

        sh2 = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
        dsh2 = ImageDraw.Draw(sh2)
        dsh2.rounded_rectangle([70, 88, 1024 - 70, 1024 - 52], radius=200, fill=(0, 0, 0, 80))
        sh2 = sh2.filter(ImageFilter.GaussianBlur(40))

        canvas = Image.alpha_composite(canvas, sh2)
        canvas = Image.alpha_composite(canvas, sh1)
        canvas.paste(cropped, (70, 70), cropped)
        export_icon_assets(canvas)
    else:
        print("[WARNING] Master image not found, cannot build icons.")


if __name__ == "__main__":
    create_app_icon()
