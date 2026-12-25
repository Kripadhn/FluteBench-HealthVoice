"""Document adapters. Each one turns a page image into words and line breaks."""

import csv
import io
import subprocess

from .schema import Word


class Tesseract:
    name = "tesseract-5"
    provider = "local (tesseract)"
    model = "tesseract 5 eng"

    def read(self, page) -> tuple[list[Word], list[int]]:
        buf = io.BytesIO()
        page.save(buf, "PNG")
        out = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "6", "-l", "eng", "tsv"],
            input=buf.getvalue(),
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout.decode()
        words, lines, last = [], [], None
        for row in csv.DictReader(io.StringIO(out), delimiter="\t", quoting=csv.QUOTE_NONE):
            text = (row["text"] or "").strip()
            if not text:
                continue
            key = (row["block_num"], row["par_num"], row["line_num"])
            if key != last:
                lines.append(len(words))
                last = key
            words.append(Word(word=text, confidence=round(float(row["conf"]) / 100, 4)))
        return words, lines


class RapidOCR:
    name = "rapidocr-ppocr"
    provider = "local (rapidocr)"
    model = "PP-OCR via rapidocr-onnxruntime"

    def __init__(self):
        from rapidocr_onnxruntime import RapidOCR as Engine

        self._engine = Engine()

    def read(self, page) -> tuple[list[Word], list[int]]:
        import numpy as np

        boxes, _ = self._engine(np.asarray(page.convert("RGB")))
        rows: list[tuple[float, float, float, str, float]] = []
        for box, text, score in boxes or []:
            ys = [p[1] for p in box]
            rows.append((sum(ys) / 4, max(ys) - min(ys), box[0][0], text, float(score)))
        rows.sort()
        grouped: list[list] = []
        for r in rows:  # boxes at the same height belong to one line
            if grouped and r[0] - grouped[-1][0][0] < 0.5 * r[1]:
                grouped[-1].append(r)
            else:
                grouped.append([r])
        words, lines = [], []
        for g in grouped:
            lines.append(len(words))
            for r in sorted(g, key=lambda r: r[2]):
                # The engine scores a whole line, so every word in it shares that score.
                words += [Word(word=w, confidence=round(r[4], 4)) for w in r[3].split()]
        return words, lines


DOCUMENTS = {"tesseract-5": Tesseract, "rapidocr-ppocr": RapidOCR}
