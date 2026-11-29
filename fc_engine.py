# -*- coding: utf-8 -*-
"""轻量流程图绘制引擎 v2：现代化视觉（投影 / 圆角 / 等宽栅格 / 胶囊标签 / 实心箭头）。"""
import math
import re
from PIL import Image, ImageDraw, ImageFont

_TOK = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.,:;()%<>='\"+,&#*!?|\[\]~^$\-/\\]*| +|.")

FONT_PATHS = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\Deng.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
]
FONT_BOLD_PATHS = [r"C:\Windows\Fonts\msyhbd.ttc"] + FONT_PATHS
_font_cache = {}

SHAPES = {
    "start":    {"fill": (220, 252, 231), "outline": (22, 163, 74),  "text": (21, 87, 36)},
    "end":      {"fill": (220, 252, 231), "outline": (22, 163, 74),  "text": (21, 87, 36)},
    "process":  {"fill": (239, 246, 255), "outline": (37, 99, 235),  "text": (30, 58, 138)},
    "decision": {"fill": (254, 249, 195), "outline": (202, 138, 4),  "text": (146, 64, 14)},
    "data":     {"fill": (237, 233, 254), "outline": (124, 58, 237), "text": (69, 26, 130)},
    "io":       {"fill": (207, 250, 254), "outline": (8, 145, 178),  "text": (22, 78, 99)},
    "note":     {"fill": (248, 250, 252), "outline": (148, 163, 184), "text": (100, 116, 139)},
}
LINE_COLOR = (71, 85, 105)
SHADOW_COLOR = (222, 228, 236)
CHIP_FILL = (255, 255, 255)
CHIP_BORDER = (147, 197, 253)
CHIP_TEXT = (29, 78, 216)


def get_font(size, bold=False):
    key = (size, bold)
    if key in _font_cache:
        return _font_cache[key]
    for p in (FONT_BOLD_PATHS if bold else FONT_PATHS):
        try:
            f = ImageFont.truetype(p, size)
            _font_cache[key] = f
            return f
        except Exception:
            continue
    f = ImageFont.load_default()
    _font_cache[key] = f
    return f


class Diagram:
    def __init__(self):
        self.nodes = {}
        self.edges = []
        self._mimg = Image.new("RGB", (8, 8))
        self._mdraw = ImageDraw.Draw(self._mimg)

    # ---------- 文本 ----------
    def tw(self, text, font):
        return self._mdraw.textlength(text, font=font)

    def wrap(self, text, font, max_w):
        lines = []
        for seg in str(text).split("\n"):
            cur = ""
            for tk in _TOK.findall(seg):
                if not cur:
                    if tk.isspace():
                        continue
                    cur = tk
                    continue
                if self.tw(cur + tk, font) <= max_w:
                    cur += tk
                else:
                    lines.append(cur.rstrip())
                    cur = "" if tk.isspace() else tk
            lines.append(cur.rstrip())
        return lines

    # ---------- 节点 ----------
    def node(self, nid, cx, cy, text, shape="process", max_w=225,
             font_size=15, tag=None):
        fs = 13 if shape == "note" else font_size
        font = get_font(fs)
        lh = fs + 7
        lines = self.wrap(text, font, max_w)
        mw = max(self.tw(l, font) for l in lines) if lines else 0
        if shape == "decision":
            w = max(150, int(mw * 1.25) + 60)
            h = len(lines) * lh + 40
        elif shape in ("start", "end"):
            w = max(96, mw + 52)
            h = len(lines) * lh + 20
        elif shape == "data":
            w = max(110, mw + 40)
            h = len(lines) * lh + 26
        elif shape == "io":
            w = max(110, mw + 44)
            h = len(lines) * lh + 20
        elif shape == "note":
            w = max(120, mw + 30)
            h = len(lines) * lh + 20
        else:
            w = max(96, mw + 34)
            h = len(lines) * lh + 22
        tag_lines = []
        if tag:
            tag_lines = self.wrap(tag, get_font(12), w - 20)
            h += len(tag_lines) * 16 + 8
        self.nodes[nid] = {
            "id": nid, "cx": cx, "cy": cy, "w": w, "h": h,
            "lines": lines, "shape": shape, "font": font, "lh": lh,
            "style": SHAPES[shape], "tag_lines": tag_lines,
        }
        return self.nodes[nid]

    # ---------- 边 ----------
    def edge(self, a, b, route="d", label=None, dash=False, rx=None):
        self.edges.append({"a": a, "b": b, "route": route,
                           "label": label, "dash": dash, "rx": rx})

    # ---------- 几何 ----------
    def _anchor(self, n, side):
        x1, y1 = n["cx"] - n["w"] / 2, n["cy"] - n["h"] / 2
        x2, y2 = n["cx"] + n["w"] / 2, n["cy"] + n["h"] / 2
        return {
            "top": (n["cx"], y1), "bottom": (n["cx"], y2),
            "left": (x1, n["cy"]), "right": (x2, n["cy"]),
        }[side]

    def _polyline(self, e):
        a, b = self.nodes[e["a"]], self.nodes[e["b"]]
        r = e["route"]
        if r == "d":
            return [self._anchor(a, "bottom"), self._anchor(b, "top")]
        if r == "u":
            return [self._anchor(a, "top"), self._anchor(b, "bottom")]
        if r == "r":
            return [self._anchor(a, "right"), self._anchor(b, "left")]
        if r == "l":
            return [self._anchor(a, "left"), self._anchor(b, "right")]
        if r == "rd":
            p1 = self._anchor(a, "right"); p2 = self._anchor(b, "top")
            return [p1, (p2[0], p1[1]), p2]
        if r == "ld":
            p1 = self._anchor(a, "left"); p2 = self._anchor(b, "top")
            return [p1, (p2[0], p1[1]), p2]
        if r == "dr":
            p1 = self._anchor(a, "bottom"); p2 = self._anchor(b, "left")
            return [p1, (p1[0], p2[1]), p2]
        if r == "dl":
            p1 = self._anchor(a, "bottom"); p2 = self._anchor(b, "right")
            return [p1, (p1[0], p2[1]), p2]
        if r == "ru":
            p1 = self._anchor(a, "right"); p2 = self._anchor(b, "bottom")
            return [p1, (p2[0], p1[1]), p2]
        if r == "lu":
            p1 = self._anchor(a, "left"); p2 = self._anchor(b, "bottom")
            return [p1, (p2[0], p1[1]), p2]
        if r == "ur":
            p1 = self._anchor(a, "top"); p2 = self._anchor(b, "left")
            return [p1, (p1[0], p2[1]), p2]
        if r == "ul":
            p1 = self._anchor(a, "top"); p2 = self._anchor(b, "right")
            return [p1, (p1[0], p2[1]), p2]
        if r == "od":
            p1 = self._anchor(a, "bottom"); p2 = self._anchor(b, "top")
            my = (p1[1] + p2[1]) / 2
            return [p1, (p1[0], my), (p2[0], my), p2]
        if r == "bypass":
            p1 = self._anchor(a, "right"); p2 = self._anchor(b, "right")
            rxv = e.get("rx", p1[0] + 120)
            return [p1, (rxv, p1[1]), (rxv, p2[1]), p2]
        raise ValueError("unknown route " + r)

    # ---------- 栅格规整：同列等宽、同行等高 ----------
    def _normalize(self):
        colmax, rowmax = {}, {}
        for n in self.nodes.values():
            if n["shape"] in ("process", "io", "data", "note"):
                colmax[n["cx"]] = max(colmax.get(n["cx"], 0), n["w"])
            if n["shape"] in ("process", "io", "data", "note", "decision"):
                rowmax[n["cy"]] = max(rowmax.get(n["cy"], 0), n["h"])
        for n in self.nodes.values():
            if n["shape"] in ("process", "io", "data", "note") and n["cx"] in colmax:
                n["w"] = colmax[n["cx"]]
            if n["shape"] in ("process", "io", "data", "note", "decision") and n["cy"] in rowmax:
                n["h"] = rowmax[n["cy"]]

    # ---------- 渲染 ----------
    def render(self, scale=2, pad=46):
        self._normalize()
        xs, ys = [], []
        for n in self.nodes.values():
            xs += [n["cx"] - n["w"] / 2, n["cx"] + n["w"] / 2]
            ys += [n["cy"] - n["h"] / 2, n["cy"] + n["h"] / 2]
        for e in self.edges:
            for (x, y) in self._polyline(e):
                xs.append(x); ys.append(y)
        x1, y1 = min(xs) - pad, min(ys) - pad
        x2, y2 = max(xs) + pad + 8, max(ys) + pad + 8
        W, H = int((x2 - x1) * scale), int((y2 - y1) * scale)
        img = Image.new("RGB", (W, H), (255, 255, 255))
        dr = ImageDraw.Draw(img)
        lw = max(2, int(1.8 * scale))

        def T(px, py=None):
            if py is None:
                px, py = px
            return ((px - x1) * scale, (py - y1) * scale)

        S = scale

        def shape_draw(n, dx, dy, fill, outline, width):
            cx, cy = n["cx"] + dx, n["cy"] + dy
            w, h = n["w"], n["h"]
            sh = n["shape"]
            x1n, y1n = cx - w / 2, cy - h / 2
            x2n, y2n = cx + w / 2, cy + h / 2
            if sh in ("start", "end"):
                dr.rounded_rectangle([T(x1n, y1n), T(x2n, y2n)],
                                     radius=(h / 2) * S, fill=fill,
                                     outline=outline, width=width)
            elif sh == "process":
                dr.rounded_rectangle([T(x1n, y1n), T(x2n, y2n)],
                                     radius=12 * S, fill=fill,
                                     outline=outline, width=width)
            elif sh == "note":
                dr.rounded_rectangle([T(x1n, y1n), T(x2n, y2n)],
                                     radius=8 * S, fill=fill, width=width)
            elif sh == "decision":
                dr.polygon([T(cx, y1n), T(x2n, cy), T(cx, y2n), T(x1n, cy)],
                           fill=fill, outline=outline, width=width)
            elif sh == "data":
                e_h = min(10 * S, h * 0.22 * S)
                dr.rectangle([T(x1n, y1n + e_h / S), T(x2n, y2n - e_h / S)],
                             fill=fill)
                dr.ellipse([T(x1n, y2n - 2 * e_h / S), T(x2n, y2n)],
                           fill=fill, outline=outline, width=width)
                dr.line([T(x1n, y1n + e_h / S), T(x1n, y2n - e_h / S)],
                        fill=outline, width=width)
                dr.line([T(x2n, y1n + e_h / S), T(x2n, y2n - e_h / S)],
                        fill=outline, width=width)
                dr.arc([T(x1n, y2n - 2 * e_h / S), T(x2n, y2n)], 0, 180,
                       fill=outline, width=width)
                dr.arc([T(x1n, y1n), T(x2n, y1n + 2 * e_h / S)], 0, 360,
                       fill=outline, width=width)
            elif sh == "io":
                off = 20
                dr.polygon([T(x1n + off, y1n), T(x2n, y1n),
                            T(x2n - off, y2n), T(x1n, y2n)],
                           fill=fill, outline=outline, width=width)

        # 边
        for e in self.edges:
            pts = [T(px, py) for (px, py) in self._polyline(e)]
            if e.get("dash"):
                seg, gap = 7 * S, 5 * S
                for i in range(len(pts) - 1):
                    (ax, ay), (bx, by) = pts[i], pts[i + 1]
                    dist = math.hypot(bx - ax, by - ay) or 1
                    ux, uy = (bx - ax) / dist, (by - ay) / dist
                    t = 0.0
                    while t < dist:
                        q = min(t + seg, dist)
                        dr.line([(ax + ux * t, ay + uy * t),
                                 (ax + ux * q, ay + uy * q)],
                                fill=LINE_COLOR, width=lw)
                        t = q + gap
            else:
                dr.line(pts, fill=LINE_COLOR, width=lw, joint="curve")
            (p0x, p0y), (p1x, p1y) = pts[-2], pts[-1]
            ang = math.atan2(p1y - p0y, p1x - p0x)
            size, half = 11 * S, 5.5 * S
            tip = (p1x, p1y)
            b1 = (p1x - size * math.cos(ang) + half * math.sin(ang),
                  p1y - size * math.sin(ang) - half * math.cos(ang))
            b2 = (p1x - size * math.cos(ang) - half * math.sin(ang),
                  p1y - size * math.sin(ang) + half * math.cos(ang))
            dr.polygon([tip, b1, b2], fill=LINE_COLOR)

        # 节点：先投影层
        for n in self.nodes.values():
            shape_draw(n, 4 / S, 5 / S, SHADOW_COLOR, SHADOW_COLOR, 1)
        # 节点本体 + 文本
        for n in self.nodes.values():
            shape_draw(n, 0, 0, n["style"]["fill"], n["style"]["outline"], lw)
            if n["shape"] == "note":
                x1n, y1n = n["cx"] - n["w"] / 2, n["cy"] - n["h"] / 2
                x2n, y2n = n["cx"] + n["w"] / 2, n["cy"] + n["h"] / 2
                seg, gap = 6, 4
                def dashed(pA, pB):
                    dx, dy = pB[0] - pA[0], pB[1] - pA[1]
                    dist = math.hypot(dx, dy) or 1
                    ux, uy = dx / dist, dy / dist
                    t = 0.0
                    while t < dist:
                        q = min(t + seg, dist)
                        dr.line([T(pA[0] + ux * t, pA[1] + uy * t),
                                 T(pA[0] + ux * q, pA[1] + uy * q)],
                                fill=n["style"]["outline"], width=lw)
                        t = q + gap
                dashed((x1n, y1n), (x2n, y1n)); dashed((x2n, y1n), (x2n, y2n))
                dashed((x2n, y2n), (x1n, y2n)); dashed((x1n, y2n), (x1n, y1n))
            cx, cy = T(n["cx"], n["cy"])
            lh = n["lh"] * S
            block_h = len(n["lines"]) * lh
            tag_block = (len(n["tag_lines"]) * 16 * S
                         + (8 * S if n["tag_lines"] else 0))
            y0 = cy - (block_h + tag_block) / 2
            for i, line in enumerate(n["lines"]):
                tw_ = dr.textlength(line, font=n["font"])
                dr.text((cx - tw_ / 2, y0 + i * lh), line,
                        font=n["font"], fill=n["style"]["text"])
            if n["tag_lines"]:
                tf = get_font(12)
                ty = y0 + block_h + 4 * S
                dr.line([T(n["cx"] - n["w"] / 2 + 12, 0)[0], ty - 2 * S,
                         T(n["cx"] + n["w"] / 2 - 12, 0)[0], ty - 2 * S],
                        fill=(203, 213, 225), width=S)
                for i, line in enumerate(n["tag_lines"]):
                    tw_ = dr.textlength(line, font=tf)
                    dr.text((cx - tw_ / 2, ty + i * 16 * S), line,
                            font=tf, fill=(100, 116, 139))

        # 标签胶囊（最上层）
        for e in self.edges:
            if not e["label"]:
                continue
            pts = [T(px, py) for (px, py) in self._polyline(e)]
            lp = pts[0]
            r = e["route"]
            if r == "bypass":
                lpos = (lp[0] - 46 * S, lp[1] - 24 * S)
            elif r in ("d", "dr", "dl", "ur", "ul"):
                lpos = (lp[0] + 7 * S, lp[1] + 5 * S)
            else:
                lpos = (lp[0] + 9 * S, lp[1] - 24 * S)
            lf = get_font(13)
            bb = dr.textbbox(lpos, e["label"], font=lf)
            dr.rounded_rectangle([bb[0] - 6, bb[1] - 3, bb[2] + 6, bb[3] + 3],
                                 radius=6 * S, fill=CHIP_FILL,
                                 outline=CHIP_BORDER, width=max(1, S))
            dr.text(lpos, e["label"], font=lf, fill=CHIP_TEXT)
        return img

    def save(self, path, scale=2, pad=46):
        img = self.render(scale=scale, pad=pad)
        img.save(path)
        return img.size


def grid(col, row, x0=110, y0=70, cw=310, rh=130):
    return (x0 + col * cw, y0 + row * rh)
