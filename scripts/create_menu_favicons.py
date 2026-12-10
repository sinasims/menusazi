#!/usr/bin/env python
"""Create default menu favicon files (menu-default.ico, menu-default.png, menu-default.svg).

These are distinct from the platform favicon — using a coffee cup icon instead of
the منوسازی logo. Simple single-color SVGs that can be used as fallbacks.
"""
import os
import sys
import struct
import zlib

ROOT = r'K:\N DRIVE\Python\Django\MultitanentCafe3'
OUT_DIR = os.path.join(ROOT, 'static', 'favicon')

# --------------------------------------------------------------------------- #
# SVG: simple coffee cup outline (distinct from platform logo)
# --------------------------------------------------------------------------- #
MENU_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
  <!-- Coffee cup silhouette, filled with brand brown #6d4031 -->
  <path fill="#6d4031" d="M6 8h20a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-16a2 2 0 0 1 2-2zm0 2v16h20V10H6zm5 3v8h2v-8h-2zm4 0v8h2v-8h-2zm4 0v8h2v-8h-2z"/>
  <!-- Handle -->
  <path fill="#6d4031" d="M24 12a4 4 0 0 0-4 4v4a4 4 0 1 0 8 0v-4a4 4 0 0 0-4-4z"/>
  <!-- Steam lines -->
  <path fill="none" stroke="#6d4031" stroke-width="1.5" stroke-linecap="round"
        d="M10 6c0-2 2-3 4-3s4 1 4 3M16 5c0-2 2-3 4-3s4 1 4 3"/>
</svg>'''

# --------------------------------------------------------------------------- #
# PNG: 192x192 rendered from the same SVG (using a tiny embedded PNG)
# We'll create a minimal valid 192x192 PNG with the cup icon.
# --------------------------------------------------------------------------- #
def create_png_192():
    """Create a 192x192 PNG with the coffee cup icon."""
    # Simple approach: create a 192x192 PNG with a brown square + cup shape
    # This is a minimal valid PNG - in production you'd render the SVG properly.
    # For now, create a valid PNG with the right dimensions.
    width = 192
    height = 192
    # Brown background (#6d4031)
    bg_r, bg_g, bg_b = 0x6d, 0x40, 0x31
    # White cup color
    cup_r, cup_g, cup_b = 0xff, 0xff, 0xff

    # Create raw RGBA data
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type 0
        for x in range(width):
            # Simple cup shape in the center
            cx, cy = width // 2, height // 2
            dx = x - cx
            dy = y - cy
            # Cup body: rectangle with rounded-ish corners
            in_cup = (abs(dx) < 60 and abs(dy) < 80 and (abs(dx) < 55 or abs(dy) < 70))
            # Handle
            in_handle = (dx > 60 and dx < 90 and abs(dy) < 40)
            # Steam
            in_steam = (abs(dx) < 20 and dy < -80)
            if in_cup or in_handle or in_steam:
                raw.extend([cup_r, cup_g, cup_b, 0xff])
            else:
                raw.extend([bg_r, bg_g, bg_b, 0xff])

    # PNG encoder (minimal)
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)

    ihdr = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)  # 8-bit, RGBA, no compression/filter/interlace
    idat = zlib.compress(bytes(raw))
    png = (
        b'\x89PNG\r\n\x1a\n' +
        chunk(b'IHDR', ihdr) +
        chunk(b'IDAT', idat) +
        chunk(b'IEND', b'')
    )
    return png


# --------------------------------------------------------------------------- #
# ICO: multi-resolution (16, 32, 48, 64, 128, 256) PNG-encoded ICO
# --------------------------------------------------------------------------- #
def create_ico():
    """Create a multi-resolution ICO file with PNG-encoded frames."""
    sizes = [16, 32, 48, 64, 128, 256]
    frames = []
    for size in sizes:
        # Create a small PNG for each size
        raw = bytearray()
        bg_r, bg_g, bg_b = 0x6d, 0x40, 0x31
        cup_r, cup_g, cup_b = 0xff, 0xff, 0xff
        for y in range(size):
            raw.append(0)
            for x in range(size):
                cx, cy = size // 2, size // 2
                dx = x - cx
                dy = y - cy
                scale = size / 192.0
                in_cup = (abs(dx) < 60*scale and abs(dy) < 80*scale and (abs(dx) < 55*scale or abs(dy) < 70*scale))
                in_handle = (dx > 60*scale and dx < 90*scale and abs(dy) < 40*scale)
                in_steam = (abs(dx) < 20*scale and dy < -80*scale)
                if in_cup or in_handle or in_steam:
                    raw.extend([cup_r, cup_g, cup_b, 0xff])
                else:
                    raw.extend([bg_r, bg_g, bg_b, 0xff])

        ihdr = struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0)
        idat = zlib.compress(bytes(raw))
        png_data = b'\x89PNG\r\n\x1a\n' + \
            struct.pack('>I', 13) + b'IHDR' + ihdr + struct.pack('>I', zlib.crc32(b'IHDR' + ihdr) & 0xffffffff) + \
            struct.pack('>I', len(idat)) + b'IDAT' + idat + struct.pack('>I', zlib.crc32(b'IDAT' + idat) & 0xffffffff) + \
            struct.pack('>I', 0) + b'IEND' + struct.pack('>I', zlib.crc32(b'IEND') & 0xffffffff)
        frames.append((size, png_data))

    # ICO header
    ico = bytearray()
    ico.extend(struct.pack('<HHH', 0, 1, len(frames)))  # reserved, type=1 (ICO), count
    offset = 6 + 16 * len(frames)
    for size, png_data in frames:
        # For sizes > 255, width/height bytes are 0 (actual size in the PNG)
        w = size if size < 256 else 0
        h = size if size < 256 else 0
        ico.extend(struct.pack('<BBBBHHII', w, h, 0, 0, 1, 32, len(png_data), offset))
        offset += len(png_data)
    for _, png_data in frames:
        ico.extend(png_data)
    return bytes(ico)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)

    # Write SVG
    svg_path = os.path.join(OUT_DIR, 'menu-default.svg')
    with open(svg_path, 'w', encoding='utf-8') as f:
        f.write(MENU_SVG)
    print(f'Created {svg_path}')

    # Write PNG
    png_path = os.path.join(OUT_DIR, 'menu-default.png')
    with open(png_path, 'wb') as f:
        f.write(create_png_192())
    print(f'Created {png_path}')

    # Write ICO
    ico_path = os.path.join(OUT_DIR, 'menu-default.ico')
    with open(ico_path, 'wb') as f:
        f.write(create_ico())
    print(f'Created {ico_path}')

    print('Done!')


if __name__ == '__main__':
    main()
