"""Empreintes perceptuelles de blocs et correspondances géométriques, en mémoire."""
from __future__ import annotations

import math
import time
from collections import Counter, OrderedDict, defaultdict, deque
from dataclasses import dataclass
from itertools import product
from threading import Lock

from PIL import Image, ImageOps

MAX_SESSIONS = 32
MAX_IMAGES = 6
TTL = 3600
WORK_SIZE = 192
BLOCK_SIZES = (16, 20, 25, 32, 40, 50, 64)
BLOCK_GRID = 9


@dataclass(frozen=True, slots=True)
class Block:
    x: float
    y: float
    size: int
    bits: int


def blocks(img: Image.Image) -> list[Block]:
    gray = ImageOps.exif_transpose(img).convert("L")
    gray.thumbnail((WORK_SIZE, WORK_SIZE), Image.Resampling.LANCZOS)
    fingerprints = []
    for size in BLOCK_SIZES:
        step = size / (BLOCK_GRID - 1)
        width, height = round(gray.width / step), round(gray.height / step)
        if min(width, height) < BLOCK_GRID:
            break
        samples = gray.resize((width, height), Image.Resampling.BOX).tobytes()
        for y in range(0, height - 8, 2):
            for x in range(0, width - 8, 2):
                bits, edges = 0, 0
                for row in range(y, y + 8):
                    start = row * width + x
                    for i in range(start, start + 8):
                        h = samples[i] - samples[i + 1]
                        v = samples[i] - samples[i + width]
                        bits = (bits << 2) | ((h > 0) << 1) | (v > 0)
                        edges += (abs(h) > 5) + (abs(v) > 5)
                if edges >= 38 and 26 <= bits.bit_count() <= 102:
                    fingerprints.append(Block((x + 4.5) * step, (y + 4.5) * step, size, bits))
    return fingerprints


def _chunks(bits: int):
    return tuple((bits >> shift) & 4095 for shift in range(0, 120, 12))


def similarity(current: list[Block], previous: list[Block]) -> int:
    """Score de 0 à 100 fondé sur la concordance des blocs et leur dispersion."""
    index = defaultdict(list)
    for j, b in enumerate(previous):
        for key in enumerate(_chunks(b.bits)):
            index[key].append(j)
    # Un recadrage/redimensionnement conserve les positions relatives : les blocs
    # concordants doivent voter pour une même échelle et un même déplacement.
    votes = Counter()
    matches = []
    for a in current:
        ids = {j for key in enumerate(_chunks(a.bits)) if len(index.get(key, ())) <= 24 for j in index.get(key, ())}
        for j in ids:
            b = previous[j]
            distance = (a.bits ^ b.bits).bit_count()
            if distance > 25:
                continue
            scale = b.size / a.size
            dx, dy = b.x - scale * a.x, b.y - scale * a.y
            s = round(math.log(scale) * 8)
            cells = [(s, int((dx + ox) // 20), int((dy + oy) // 20), ox, oy)
                     for ox, oy in product((0, 10), repeat=2)]
            votes.update(cells)
            matches.append((a, b, distance, cells))
    best = 0
    matches.sort(key=lambda match: match[2])
    for cell, count in votes.most_common(12):
        if count < 5:
            break
        distinct_a, distinct_b, distances = set(), set(), []
        for a, b, distance, cells in matches:
            if cell not in cells:
                continue
            point_a, point_b = (int(a.x // 20), int(a.y // 20)), (int(b.x // 20), int(b.y // 20))
            if point_a in distinct_a or point_b in distinct_b:
                continue
            distinct_a.add(point_a)
            distinct_b.add(point_b)
            distances.append(distance)
        if len(distances) >= 5:
            best = max(best, round((1 - sum(distances) / (128 * len(distances))) * 80 + min(len(distances), 12) * 20 / 12))
    return best


class ImageHistory:
    def __init__(self):
        self._sessions = OrderedDict()
        self._lock = Lock()

    def _purge(self, now: float) -> None:
        while self._sessions and next(iter(self._sessions.values()))[0] <= now - TTL:
            self._sessions.popitem(last=False)

    def purge(self) -> None:
        with self._lock:
            self._purge(time.monotonic())

    def erase(self, sid: str) -> None:
        with self._lock:
            self._sessions.pop(sid, None)

    def analyze(self, sid: str, img: Image.Image, digest: str) -> dict:
        fingerprints = blocks(img)
        with self._lock:
            now = time.monotonic()
            self._purge(now)
            _, number, history = self._sessions.pop(sid, (now, 0, deque(maxlen=MAX_IMAGES)))
            previous = tuple(history)
            number += 1
            history.append((number, digest, fingerprints))
            self._sessions[sid] = now, number, history
            if len(self._sessions) > MAX_SESSIONS:
                self._sessions.popitem(last=False)
        related = []
        for earlier, old_digest, old_blocks in previous:
            if digest != old_digest and (score := similarity(fingerprints, old_blocks)) >= 76:
                related.append({"image": earlier, "score": score})
        return {"number": number, "related": sorted(related, key=lambda match: -match["score"])}


image_history = ImageHistory()
