"""Virtual A and B tiles: scripted work drawn as in-memory SVG.

Nothing here starts an app, a process or a connection. The wall draws the
dedicated pointer over the tile, so the SVG itself contains none.
"""
from html import escape
from time import monotonic

from .strings import t
from .worker import Worker

WIDTH, HEIGHT = 960, 600
GLIDE_STEPS = 22  # about 60 Hz over 0.36 s
AMOUNTS = (128, 256)
# Text origins: the title, then a label and an amount for each row.
FIELDS = ((80, 138),) + tuple((x, y) for y in (268, 364, 484) for x in (152, 752))
KEYS = {key: (464 + column * 116, 48 + row * 130)
        for row, keys in enumerate(("789÷", "456×", "123−", "0.=+"))
        for column, key in enumerate(keys)}
KEY_WIDTH, KEY_HEIGHT = 100, 114


def _text(x, y, size, fill, value, extra="", suffix=""):
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" {extra}>'
            f'{escape(value[:40])}{suffix}</text>')


def _svg(background, parts):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
            f'width="{WIDTH}" height="{HEIGHT}" '
            'font-family="-apple-system, \'Hiragino Sans\', sans-serif" '
            'style="font-variant-numeric:tabular-nums">'
            f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{background}"/>'
            + "".join(parts) + "</svg>").encode()


def sheet_svg(fields, active=None):
    parts = []
    if active is not None:
        y = FIELDS[active][1]
        parts.append(f'<rect x="56" y="{y - 56}" width="848" height="84" rx="16" fill="#1c1f27"/>')
    parts += [f'<path d="M80 {y}H880" stroke="{color}" stroke-width="2"/>'
              for y, color in ((184, "#2b303b"), (404, "#ff7847"))]
    for number, row in enumerate((1, 3, 5), 1):
        parts.append(_text(80, FIELDS[row][1], 30, "#ff7847", str(number), 'font-weight="600"'))
    for index, ((x, y), value) in enumerate(zip(FIELDS, fields)):
        size, weight = (52, 700) if index == 0 else (40, 700) if index >= 5 else (34, 400)
        fill = "#ff9a73" if index == 6 else "#e9ecf2"
        caret = '<tspan fill="#ff7847" font-weight="300">|</tspan>' if index == active else ""
        parts.append(_text(x, y, size, fill, value, f'font-weight="{weight}"', caret))
    return _svg("#12141a", parts)


def calculator_svg(expression, value, pressed=None):
    parts = [_text(56, 104, 26, "#7f93a6", t("calc")),
             _text(56, 330, 36, "#8fb4c8", expression.replace("+", " + ").replace("=", " =")),
             _text(52, 456, 124, "#f2f7fb", value, 'font-weight="300"')]
    for key, (x, y) in KEYS.items():
        fill, color = "#1d242e", "#e6edf4"
        if key in "÷×−+":
            fill, color = "#143241", "#5fd3ff"
        elif key == "=":
            fill, color = "#47c2ff", "#07131b"
        if key == pressed:
            fill, color = "#c4f0ff", "#07131b"
        parts.append(f'<rect x="{x}" y="{y}" width="{KEY_WIDTH}" height="{KEY_HEIGHT}" rx="28" fill="{fill}"/>')
        parts.append(_text(x + KEY_WIDTH // 2, y + 71, 40, color, key, 'text-anchor="middle"'))
    return _svg("#0d1218", parts)


class DemoWorker(Worker):
    def __init__(self, slot, name, color, emit):
        super().__init__(slot, name, color, emit)
        self.idle_svg = sheet_svg([""] * len(FIELDS)) if slot == "a" else calculator_svg("", "0")
        self.svg = self.idle_svg

    def reset_preview(self):
        self.svg = self.idle_svg

    def run_task(self, kind, payload=None):
        self.status = "working"
        if kind == "report":
            self._report()
        elif kind == "calc":
            self._calculate()
        else:
            self.say_view(t("unsupported_task", kind=kind))
        self.status = "done"

    def _glide(self, x, y):
        start, target = self.pointer, {"x": x / WIDTH, "y": y / HEIGHT}
        deadline, revision = monotonic(), self.lane.revision
        for step in range(1, GLIDE_STEPS + 1):
            deadline += .36 / GLIDE_STEPS
            self.lane.wait(max(0, deadline - monotonic()))
            if revision != self.lane.revision:  # paused: carry on from now, do not catch up
                deadline, revision = monotonic(), self.lane.revision
            progress = step / GLIDE_STEPS
            eased = progress * progress * (3 - 2 * progress)  # smoothstep
            self.pointer = {axis: start[axis] + (target[axis] - start[axis]) * eased for axis in "xy"}
        self.lane.wait(.15)

    def _report(self):
        texts = (t("budget_title"), t("budget_design"), str(AMOUNTS[0]), t("budget_engineering"),
                 str(AMOUNTS[1]), t("budget_total"), str(sum(AMOUNTS)))
        fields = [""] * len(FIELDS)
        self.svg = sheet_svg(fields)
        self.say_view(t("report_start"))
        for index, (text, (x, y)) in enumerate(zip(texts, FIELDS)):
            self._glide(x + 10, y + 14)
            if index % 2:
                self.say_view(t("report_line", n=index // 2 + 1, line=text))
            self.svg = sheet_svg(fields, index)
            delay = min(.11, .8 / len(text))
            for end in range(1, len(text) + 1):
                self.lane.wait(delay)
                fields[index] = text[:end]
                self.svg = sheet_svg(fields, index)
            self.lane.wait(.9 - delay * len(text))
        self.svg = sheet_svg(fields)
        self.say_view(t("report_done"))

    def _calculate(self):
        expression, value = "", "0"
        self.svg = calculator_svg(expression, value)
        self.say_view(t("calc_start", expr=" + ".join(map(str, AMOUNTS))))
        for key in "+".join(map(str, AMOUNTS)) + "=":
            x, y = KEYS[key]
            self._glide(x + KEY_WIDTH * .62, y + KEY_HEIGHT * .68)
            if key == "=":
                value = str(sum(int(number) for number in expression.split("+")))
            expression += key
            if key.isdigit():
                value = expression.rpartition("+")[2]
            self.svg = calculator_svg(expression, value, key)
            self.lane.wait(.3)
            self.svg = calculator_svg(expression, value)
            self.lane.wait(.4)
        self.say_view(t("calc_done", expr=" + ".join(map(str, AMOUNTS)) + " = " + value))
