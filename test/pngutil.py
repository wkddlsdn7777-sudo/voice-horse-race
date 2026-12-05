#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""테스트용 작은 PNG 만들기 (Pillow 없이 표준 라이브러리만).

사진 업로드 기능을 실제 파일로 확인하려면 이미지 파일이 필요한데,
테스트 환경에 Pillow가 없어도 돌도록 zlib로 직접 만든다.
"""
import base64
import struct
import zlib


def make_png(size=64, rgb=(255, 59, 92), checker=False):
    """size x size 단색(또는 체커) PNG 바이트."""
    rows = []
    for y in range(size):
        row = bytearray(b"\x00")          # filter type 0
        for x in range(size):
            if checker and ((x // 8) + (y // 8)) % 2 == 0:
                row += bytes((255, 255, 255))
            else:
                row += bytes(rgb)
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def png_data_url(size=64, rgb=(255, 59, 92), checker=False):
    return "data:image/png;base64," + base64.b64encode(make_png(size, rgb, checker)).decode()
