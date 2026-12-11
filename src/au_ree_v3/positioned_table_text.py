"""Reconstruct text rails on a page from native or OCR word coordinates."""

from statistics import median


def word_rails(words, *, text, box):
    """Group words on physical baselines and use one horizontal scale per page."""
    if not words:
        return [], []
    def pitch(item):
        x0, _, x1, _ = box(item)
        return (x1 - x0) / max(1, len(text(item)))

    step = max(0.5, median(pitch(word) for word in words))
    height = median(box(word)[3] - box(word)[1] for word in words)
    groups = []
    for word in sorted(words, key=lambda w: ((box(w)[1] + box(w)[3]) / 2, box(w)[0])):
        _, y0, _, y1 = box(word)
        center = (y0 + y1) / 2
        if not groups or abs(groups[-1][0] - center) > height * .49:
            groups.append((center, []))
        groups[-1][1].append(word)
    lines, words_at = [], []
    for _, row in groups:
        ordered = sorted(row, key=lambda w: box(w)[0])
        line = ""
        previous = None
        for word in ordered:
            left, _, right, _ = box(word)
            column = round(left / step)
            # Inter-word gaps stay within the same header cell. Larger native
            # gaps separate independent column spans in the shared table parser.
            spaces = 1 if previous is not None and left - previous < step * 1.45 else max(2, column - len(line))
            line += " " * spaces + text(word)
            previous = right
        lines.append(line)
        words_at.append(ordered)
    return lines, words_at


def native_page_rails(raw, pages):
    """Use exact PDF word positions for layout pages without a decoded native row."""
    import pymupdf

    with pymupdf.open(stream=raw, filetype="pdf") as pdf:
        for page in sorted(pages):
            words = pdf[page - 1].get_text("words")
            lines, _ = word_rails(words, text=lambda word: word[4], box=lambda word: word[:4])
            yield page, "\n".join(lines)
