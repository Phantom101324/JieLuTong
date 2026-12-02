"""秸路通四页测算报告。由调用方传入 app.example_data() 或本次上传的空间数据，无需导入 Streamlit。"""
import json
import logging
import math
import re
import time
from datetime import datetime
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import RLock
from xml.sax.saxutils import escape

import matplotlib as mpl
from matplotlib import font_manager as fm
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFError, TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, Table, TableStyle

__all__ = ["generate_pdf_report"]

# ALGORITHM CONSTANTS — 应用与报告共用的排放因子
EMISSION_FACTOR_COMBINED = 0.11835  # kg CO2 / (t·km)，0.045 × 2.63，含 50% 空驶
DIESEL_PER_TON_KM = 0.045           # L / (t·km)
EF_CH4 = 2.7                         # kg CH4 / t 干物质焚烧量
EF_N2O = 0.07                        # kg N2O / t 干物质焚烧量
GWP_CH4 = 28
GWP_N2O = 265
BURN_CO2E_FACTOR = EF_CH4 * GWP_CH4 + EF_N2O * GWP_N2O
BASE_COLLECTION_RATE, PLAN_COLLECTION_RATE = 0.60, 0.80
# v1.0 固定算例的站址及低洼区范围，用于识别可引用 1230 m 算例距离的几何。
_PILOT_FLOOD = (114.9824, 30.9459, 114.985, 114.995, 30.925, 30.935)

_ID_SLOT = "JLT-00000000-000000"
_TIME_SLOT = "0000-00-00 00:00:00"
_ID_LOCK = RLock()
_last_issued_second = None

_FONT_WHITELIST = (
    "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc",
    "/System/Library/Fonts/PingFang.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
)
_DRAW_LOCK = RLock()
_font_path = None

def register_chinese_font() -> tuple[str, bool]:
    """仅将白名单中能同时供 ReportLab 与 Matplotlib 使用的字体注册为 ChineseFont。"""
    global _font_path
    with _DRAW_LOCK:
        if _font_path in _FONT_WHITELIST and Path(_font_path).is_file():
            return "ChineseFont", True
        _font_path = None
        for path in _FONT_WHITELIST:
            if not Path(path).is_file():
                continue
            try:
                face = TTFont("ChineseFont", path)
                if not all(face.face.charToGlyph.get(ord(ch)) for ch in "秸秆农田沟渠易涝区收储站"):
                    continue
                # 老版黑体只有全角减号。嵌入同字体的减号轮廓，同时保留可提取的 U+2212。
                if 0x2212 not in face.face.charToGlyph:
                    minus = 0xFF0D if 0xFF0D in face.face.charToGlyph else ord("-")
                    face.face.charToGlyph[0x2212] = face.face.charToGlyph[minus]
                    face.face.charWidths[0x2212] = face.face.charWidths[minus]
                family = fm.FontProperties(fname=path).get_name()
                fm.fontManager.addfont(path)
                pdfmetrics.registerFont(face)
                mpl.rcParams.update({"font.sans-serif": [family], "axes.unicode_minus": False})
                _font_path = path
                return "ChineseFont", True
            except (OSError, ValueError, RuntimeError, TTFError) as exc:
                logging.getLogger(__name__).warning("字体注册失败 %s：%s", path, exc)
        return "Helvetica", False

def _segments_intersect(a, b, c, d):
    """在本村经纬度范围内判定两个闭线段是否相交，含端点重合和共线重叠。"""
    def side(p, q, r):
        cross = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(cross) <= 1e-14 else (1 if cross > 0 else -1)

    for axis in (0, 1):
        left, right = sorted((a[axis], b[axis])), sorted((c[axis], d[axis]))
        if left[1] < right[0] - 1e-12 or right[1] < left[0] - 1e-12:
            return False
    return side(a, b, c) * side(a, b, d) <= 0 and side(c, d, a) * side(c, d, b) <= 0

def plot_static_map(result: dict, params: dict, sample_data: dict) -> BytesIO:
    """从本次测算的数据快照绘制静态示意图，返回定位到开头的 150 dpi PNG。"""
    with _DRAW_LOCK:
        _, registered = register_chinese_font()
        font = fm.FontProperties(fname=_font_path, size=8) if registered else fm.FontProperties(size=8)
        fig = Figure(figsize=(6.9, 6.25), facecolor="#F7F9FA")
        FigureCanvasAgg(fig)
        ax = fig.add_subplot()
        site = (float(result["lon"]), float(result["lat"]))
        farms = pd.DataFrame(sample_data["farmland"])
        canals = pd.DataFrame(sample_data["canal"])
        existing = pd.DataFrame(sample_data["existing_site"])
        segments = [((r.lon1, r.lat1), (r.lon2, r.lat2)) for r in canals.itertuples()]
        for zone in pd.DataFrame(sample_data["flood_zone"]).itertuples():
            ax.add_patch(Rectangle((zone.lon_min, zone.lat_min), zone.lon_max - zone.lon_min,
                                   zone.lat_max - zone.lat_min, facecolor=mpl.colors.to_rgba("#C0392B", .2),
                                   edgecolor="#C0392B", linestyle="--", linewidth=1.2, zorder=1, label="易涝区"))
        for start, end in segments:
            ax.plot(*zip(start, end), color="#2C5F7C", lw=2, zorder=2, label="沟渠")
        ax.scatter(farms.lon, farms.lat, s=np.clip(farms.yield_t / 10, 4, 12),
                   color="#4CAF50", alpha=.7, zorder=3, label="农田")
        for farm in farms.itertuples():
            point = (farm.lon, farm.lat)
            crosses = any(_segments_intersect(point, site, start, end) for start, end in segments)
            ax.plot(*zip(point, site), ls="--", color="#E8630A" if crosses else "#9E9E9E",
                    linewidth=.85, zorder=4)
            west = farm.lon < site[0]
            ax.annotate(str(farm.id), point, (-4 if west else 4, 3), ha="right" if west else "left", textcoords="offset points", fontsize=7,
                        color="#445963", zorder=7)
        ax.scatter(existing.lon, existing.lat, s=80, marker="s", color="#1976D2",
                   edgecolor="white", linewidth=.8, zorder=5, label="现有站")
        ax.scatter(*site, s=260, marker="*", color="#D32F2F", edgecolor="white",
                   linewidth=1, zorder=6, label="推荐站")
        handles, labels = ax.get_legend_handles_labels()
        symbols = dict(zip(labels, handles))
        symbols["运输路径"] = Line2D([], [], color="#9E9E9E", ls="--", lw=.9)
        symbols["穿渠绕行"] = Line2D([], [], color="#E8630A", ls="--", lw=.9)
        order = ("农田", "沟渠", "易涝区", "现有站", "推荐站", "运输路径", "穿渠绕行")
        ax.legend([symbols[name] for name in order], order, loc="upper right", prop=font,
                  framealpha=1, edgecolor="#E0E6EC", borderpad=.8)
        ax.set_aspect(1 / math.cos(math.radians(site[1])), adjustable="datalim")
        ax.margins(x=.13, y=.10)
        ax.axis("off")
        fig.tight_layout(pad=.8)
        buf = BytesIO()
        fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", pad_inches=.10)
        buf.seek(0)
        return buf

_INK, _MUTED, _LINE = "#1A1A2E", "#5A6A7A", "#E0E6EC"
_GREEN, _BLUE, _GOOD, _BAD = "#1B6B4A", "#2C5F7C", "#27AE60", "#C0392B"
_SOURCE = "秸路通_选址参数表.xlsx v1.0（C 级示例）"
_FONT_ALERT = "中文字体缺失，部分字符可能显示为方块，请安装 Noto Sans CJK 后重新生成。"
_LEFT, _WIDTH = 20 * mm, 170 * mm

def _rich(text):
    """用基线位移排下标，避免黑体缺少 Unicode 下标字形。"""
    text = escape(str(text))
    for glyph, char in zip("₀₂₄ᵢ", "024i"):
        text = text.replace(glyph, f"<sub>{char}</sub>")
    return text

class _Pages:
    def __init__(self, canvas, font):
        self.c, self.font = canvas, font

    def text(self, x, top, value, size=11, color=_INK, bold=False):
        c = self.c
        c.saveState()
        c.setFillColor(HexColor(color))
        line = c.beginText(x * mm, A4[1] - top * mm)
        line.setFont(self.font, size)
        if bold:  # 白名单内单字重字体，轻描同色轮廓。
            c.setLineWidth(0.32)
            c.setStrokeColor(HexColor(color))
            line.setTextRenderMode(2)
        line.textLine(str(value))
        c.drawText(line)
        c.restoreState()

    def paragraph(self, top, text, size=11, color=_INK, x=20, width=170, leading=None):
        style = ParagraphStyle("正文", fontName=self.font, fontSize=size, leading=leading or size * 1.65,
                               textColor=HexColor(color), wordWrap="CJK")
        par = Paragraph(_rich(text), style)
        _, height = par.wrap(width * mm, A4[1])
        par.drawOn(self.c, x * mm, A4[1] - top * mm - height)
        return top + height / mm

    def rule(self, top, color=_LINE, weight=0.6):
        self.c.setStrokeColor(HexColor(color))
        self.c.setLineWidth(weight)
        self.c.line(_LEFT, A4[1] - top * mm, _LEFT + _WIDTH, A4[1] - top * mm)

    def block(self, top, height, fill, edge, weight=3):
        y = A4[1] - (top + height) * mm
        self.c.setFillColor(HexColor(fill))
        self.c.rect(_LEFT, y, _WIDTH, height * mm, stroke=0, fill=1)
        self.c.setFillColor(HexColor(edge))
        self.c.rect(_LEFT, y, weight, height * mm, stroke=0, fill=1)

    def heading(self, top, title):
        self.text(20, top, title, 17, _BLUE, bold=True)
        self.rule(top + 4, _GREEN, 1.35)
        return top + 9

    def on_page(self, number):
        """每页绘制一次页眉、页脚。封面动态编号与页码彼此独立。"""
        c = self.c
        c.setFillColor(HexColor(_MUTED))
        c.setFont(self.font, 10)
        c.drawRightString(_LEFT + _WIDTH, A4[1] - 16 * mm, "秸路通 · 选址测算报告")
        footer = f"第 {number} 页"
        c.drawString((A4[0] - pdfmetrics.stringWidth(footer, self.font, 10)) / 2, 12 * mm, footer)

    def three_lines(self, top, headers, rows, widths, alignments, verdicts=None):
        cells = []
        for ri, row in enumerate([headers, *rows]):
            values = []
            for ci, value in enumerate(row):
                color = _BLUE if ri == 0 else _INK
                if verdicts is not None and ri and ci == len(row) - 1:
                    verdict = verdicts[ri - 1]
                    color = _MUTED if verdict is None else (_GOOD if verdict else _BAD)
                style = ParagraphStyle("单元格", fontName=self.font, fontSize=10, leading=14,
                                       textColor=HexColor(color), alignment=alignments[ci], wordWrap="CJK")
                values.append(Paragraph(_rich(value), style))
            cells.append(values)
        table = Table(cells, colWidths=[w * mm for w in widths], hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#F0F4F8")),
            ("LINEABOVE", (0, 0), (-1, 0), 1.5, HexColor(_BLUE)),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, HexColor(_BLUE)),
            ("LINEBELOW", (0, -1), (-1, -1), 1.5, HexColor(_BLUE)),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7)]))
        _, height = table.wrap(_WIDTH, A4[1])
        table.drawOn(self.c, _LEFT, A4[1] - top * mm - height)
        return top + height / mm

def _cover(p, report_id, issued_at, result, params, metrics, font_ok):
    c, m = p.c, metrics
    if not font_ok:
        # 警告使用 PDF 阅读器的标准中文字库，独立于本机字体；附拉丁文字备援。
        p.block(23, 14, _BAD, _BAD)
        c.setFillColor(HexColor("#FFFFFF"))
        warning_font = UnicodeCIDFont("STSong-Light")
        warning_font.addObjects(c._doc)  # 仅引用 PDF 标准资源，不注册替代字体。
        ref = c._doc.getInternalFontName(warning_font.name)
        hex_text = _FONT_ALERT.encode("utf-16-be").hex()
        c.addLiteral(f"BT {ref} 9.5 Tf {24 * mm:.3f} {A4[1] - 29 * mm:.3f} Td <{hex_text}> Tj ET")
        c.setFont("Helvetica", 8)
        c.drawString(24 * mm, A4[1] - 34 * mm, "Chinese font unavailable. Install Noto Sans CJK and generate the report again.")
    title = "乡村秸秆收储站选址测算报告"
    title_width = pdfmetrics.stringWidth(title, p.font, 22)
    p.text((A4[0] - title_width) / (2 * mm), 51, title, 22, bold=True)
    p.rule(58, _GREEN, 1.5)
    p.text(20, 75, "报告编号", 10, _MUTED)
    p.text(110, 75, "生成时间", 10, _MUTED)
    # 固定宽度 ASCII 字段分别绘制，可安全签发新的时间戳。
    c.setFillColor(HexColor(_INK))
    c.setFont("Helvetica", 11)
    c.drawString(_LEFT, A4[1] - 83 * mm, report_id)
    c.drawString(110 * mm, A4[1] - 83 * mm, issued_at)
    p.text(20, 97, "数据版本", 10, _MUTED)
    p.text(45, 97, _SOURCE, 10.5)
    p.text(20, 108, "测算参数", 10, _MUTED)
    p.text(45, 108, f'k={params["k"]:g}   R={params["radius_km"]:g} km   步长 {params["grid_step_m"]:g} m   载重 {params["truck_t"]:g} t', 10.5)
    p.block(122, 76, "#F1F7F3", _GREEN, 4)
    p.text(26, 134, "选址测算摘要", 15, _GREEN, bold=True)
    p.paragraph(142, f'推荐坐标  {result["lat"]:.4f}°N，{result["lon"]:.4f}°E（WGS84，可直接导航）', x=26, width=158)
    change = "降低" if m["pct"] >= 0 else "增加"
    p.paragraph(153, f'总吨公里  {m["ton_km"]:.1f} t·km（较现有站{change} {abs(m["pct"]):.1f}%）', x=26, width=158)
    p.paragraph(164, f'年碳减排  {m["co2_save_kg"]:.1f} kg CO₂e（折合柴油 {m["diesel_save_L"]:.1f} L）', x=26, width=158)
    village = result.get("distance_to_village_m", m["distance_to_village_m"])
    flood = m["report_flood_m"]
    p.paragraph(177, f'最近居民点 {village:.0f} m ｜ 最近易涝区边界 {flood:.0f} m ｜ 距沟渠 {m["distance_to_canal_m"]:.0f} m', size=10, x=26, width=158)
    below = m["distance_to_canal_m"] < 50
    p.paragraph(187, ("沟渠退让不足 50 m，请现场复核。" if below else "沟渠退让满足 50 m 要求。") + "各项坐标核验见第 3 页。", 9.5, _BAD if below else _MUTED, x=26, width=158)
    p.block(215, 40, "#F5F7FA", _BLUE)
    p.text(26, 226, "数据等级与使用边界", 11.5, _BLUE, bold=True)
    p.paragraph(231, "本报告基于 C 级示例数据生成，坐标误差约 ±100m，产量误差约 ±40%。选址结果为相对优选，非全局最优。实际建设决策须结合现场踏勘与桥涵标定。", size=10.5, x=26, width=158)

def _map_page(p, png):
    p.heading(33, "一、选址方案示意图")
    image = ImageReader(png)
    w, h = image.getSize()
    height = _WIDTH * h / w
    top = 48
    p.c.drawImage(image, _LEFT, A4[1] - top * mm - height, width=_WIDTH, height=height, mask="auto")
    end = top + height / mm + 6
    p.rule(end)
    end = p.paragraph(end + 5, "示意图基于《秸路通_选址参数表.xlsx》坐标绘制，非卫星影像。红色五角星为推荐站，蓝色方块为现有站，虚线为运输路径，橙色虚线为穿渠绕行路径。", size=12, color=_MUTED)
    top = end + 8
    p.text(20, top, "试点高程参考", 12, _BLUE, bold=True)
    p.block(top + 3, 21, "#F0F4F8", _BLUE)
    existing, proposed = 31.3, 41.7  # 项目展示 PPT 第 4 页，指试点两处站址
    for x, label, value in [(24, "现有站高程", f"{existing:.1f} m"), (65, "推荐站高程", f"{proposed:.1f} m"),
                            (106, "两站高差", f"+{proposed - existing:.1f} m"), (147, "全村地势高差", "约 30 m")]:
        p.text(x, top + 10, label, 9, _MUTED)
        p.text(x, top + 20, value, 14, _INK, bold=True)
    p.paragraph(top + 26, "来源：项目展示 PPT 第 4 页。上述高程仅对应试点算例，其他点位须现场测量。", 9, _MUTED)

def _audit_page(p, result, params, m, checks):
    top = p.heading(33, "二、碳减排测算（L1 运输环节）")
    old, new = m["existing_ton_km"], m["ton_km"]
    rows = []
    for name, factor in [("吨公里 (t·km)", 1), ("柴油消耗 (L)", DIESEL_PER_TON_KM), ("CO₂ 排放 (kg)", EMISSION_FACTOR_COMBINED)]:
        delta = f"{(new - old) * factor:+.1f}".replace("-", "−")
        rows.append((name, f"{old * factor:.1f}", f"{new * factor:.1f}", delta))
    y = p.three_lines(top, ("指标", "现有站", "推荐站", "差值"), rows, [68, 34, 34, 34], [TA_LEFT, TA_RIGHT, TA_RIGHT, TA_RIGHT])
    y = p.paragraph(y + 3, "柴油 = 吨公里 × 0.045；CO₂ = 吨公里 × 0.11835（含 50% 空驶，2.63 kg CO₂/L）。", 10, _MUTED)
    p.text(20, y + 9, "L2 避免露天焚烧 · 情景对照", 12, _BLUE, bold=True)
    y = p.paragraph(y + 12, "秸秆焚烧的生物源 CO₂ 不计入净排放，仅计 CH₄ 和 N₂O。每焚烧 1 t 干秸秆，"
                    f"CH₄ 排放 {EF_CH4:g} kg，按 GWP {GWP_CH4} 折为 {EF_CH4 * GWP_CH4:.2f} kg CO₂e；"
                    f"N₂O 排放 {EF_N2O:g} kg，按 GWP {GWP_N2O} 折为 {EF_N2O * GWP_N2O:.2f} kg CO₂e。"
                    f"两项合计 {BURN_CO2E_FACTOR:.2f} kg CO₂e/t。", 10)
    scenarios = [("现状", f"{BASE_COLLECTION_RATE:.0%}", f'{m["burn_before_t"]:.1f}', "基线"),
                 ("方案", f"{PLAN_COLLECTION_RATE:.0%}", f'{m["burn_after_t"]:.1f}', f'{m["l2_save_t"]:.2f}')]
    y = p.three_lines(y + 2, ("情景", "离田率", "焚烧量（t/年）", "较现状减排（t CO₂e/年）"),
                      scenarios, [30, 30, 48, 62], [TA_LEFT, TA_RIGHT, TA_RIGHT, TA_RIGHT])
    y = p.paragraph(y + 2, f'情景按年产量 {m["total_t"]:g} t 估算，焚烧量 = 年产量 ×（1 − 离田率）。参与率模型 '
                    'r(d)=r₀·exp(−d/d₀) 取 r₀=0.95、d₀=4 km，待试点标定。', 9.5, _MUTED)
    top = p.heading(y + 10, "三、约束校验明细")
    school = m["distance_to_school_m"]
    position = "框外" if checks[0] else "框内"
    tests = [("易涝区避让", "外扩 100 m 后取框外", f'{position}（距边界 {m["report_flood_m"]:.0f}m）'),
             ("居民点距离", "≥ 100 m", f'{m["distance_to_village_m"]:.0f} m'),
             ("学校距离", "≥ 120 m", "缺少学校记录" if school is None else f'{school:.0f} m'),
             ("沟渠退让", "≥ 50 m", f'{m["distance_to_canal_m"]:.0f} m'),
             ("服务半径", f'≤ {params["radius_km"]:g} km', f'{m["max_haul_km"]:.2f} km')]
    rows = [(*entry, "待核验" if ok is None else ("满足" if ok else "不满足")) for entry, ok in zip(tests, checks)]
    y = p.three_lines(top, ("规则", "阈值", "位置 / 距离", "判定"), rows, [37, 52, 56, 25],
                      [TA_LEFT, TA_LEFT, TA_RIGHT, TA_CENTER], checks)
    note = "易涝区沿用参数表名称“西南沿河低洼区”，坐标位于东南侧。框位按外扩矩形核验，距离量至原边界。"
    if m["pilot_flood_distance"]:
        note += f' 表内距离为固定算例值，本次坐标估距 {m["distance_to_flood_m"]:.0f} m。'
    y = p.paragraph(y + 2, note, 9, _MUTED)
    p.paragraph(y + 1, "居民点、学校与沟渠按坐标估距。报告以最远地块至推荐站的折算运距核验服务半径，界面原算例以现有站至推荐站距离核验。", 9, _MUTED)

def _priority_matrix(p, top):
    """项目展示 PPT 第 10 页的定性矩阵。四格在同一组成本、减排轴上定位。"""
    p.text(20, top, "实施优先级 · 减排量与实施成本", 12, _BLUE, bold=True)
    x, y, w, h = 37, top + 6, 76.5, 16
    for col, row, title, action, fill in [
        (0, 0, "A  优先实施", "选址优化", "#EAF5EF"),
        (1, 0, "B  规划实施", "压块站及配套投资", "#EEF3F7"),
        (0, 1, "C  顺手做", "运输路径与系数标定", "#F3F5F6"),
        (1, 1, "D  暂缓", "自建遥感识别地块", "#F3F5F6"),
    ]:
        left, edge = x + w * col, y + h * row
        p.c.setFillColor(HexColor(fill))
        p.c.rect(left * mm, A4[1] - (edge + h) * mm, (w - .6) * mm, (h - .6) * mm, stroke=0, fill=1)
        p.text(left + 3, edge + 6, title, 10.5, _GREEN if title.startswith("A") else _BLUE, bold=True)
        p.text(left + 3, edge + 12.5, action, 9.5)
    p.text(20, y + 6, "年减排", 9, _MUTED)
    p.text(25, y + 12, "高", 9, _MUTED)
    p.text(25, y + 27, "低", 9, _MUTED)
    p.text(x + 3, y + 37, "低成本", 9, _MUTED)
    p.text(x + w + 3, y + 37, "高成本", 9, _MUTED)
    p.paragraph(y + 40, "分区取自项目展示 PPT 第 10 页，表示实施顺序；具体投资额与减排量须经试点核算。", 9, _MUTED)

def _method_page(p, params):
    y = p.heading(33, "四、数据来源与算法说明")
    for i, item in enumerate([
        f"农田产量、站址、沟渠、易涝区及居民点坐标：{_SOURCE}。",
        "试点高程、学校退让门槛、离田率情景与实施优先级：项目展示 PPT 第 4、9、10 页。",
        "L1 柴油排放按项目参数表取 2.63 kg CO₂/L。L2 生物源碳边界参考《2006 IPCC 国家温室气体清单指南》第 4 卷第 5 章，气体因子与 GWP 取值见第 3 页。"], 1):
        y = p.paragraph(y + 1.5, f"{i}. {item}", size=10.5)
    p.text(20, y + 12, "网格搜索方法", 13, _BLUE, bold=True)
    step = params["grid_step_m"]
    count = (int(6000 // step) + 1) ** 2
    y = p.paragraph(y + 16, f'拟以加权重心为初值，在其 ±3 km 内按 {step:g} m 步长生成约 {count} 个候选点。先筛查易涝区外扩 100 m、居民点 100 m、学校 120 m、沟渠 50 m 及服务半径 {params["radius_km"]:g} km 五项约束，再对可行点最小化加权吨公里 F(p)=Σ wᵢ·d′(p,i)。d′ 含穿渠绕行系数 k={params["k"]:g}，敏感性取 1.3、1.5、1.8。', size=10.5)
    y = p.paragraph(y + 2, "当前版本返回固定算例，尚未执行上述网格搜索。约束表按本次输入坐标核验。", size=10, color=_MUTED)
    p.text(20, y + 12, "局限性声明", 13, _BAD, bold=True)
    y += 15
    for item in ["当前为 C 级示例数据演示，坐标精度 ±100m，产量误差 ±40%。",
                 "离田率模型参数 r₀=0.95、d₀=4 km 为情景假设，待实地标定。",
                 "选址结果为相对优选，非绝对最优。最终选址须结合土地性质、电力接入、道路承载力等现场因素。",
                 "本报告为演示版，正式报批须替换为 A 级台账数据后重新生成。"]:
        y = p.paragraph(y + 1.5, "· " + item, size=10.5)
    _priority_matrix(p, y + 10)
    p.rule(259)
    p.text(20, 269, "编制单位：秸路通项目组", 10)
    p.text(99, 269, "审核（签字）：_________  日期：_________", 10)

def _render_pdf(report_id, issued_at, result, params, metrics, checks, map_png, font_name, font_ok):
    output = BytesIO()
    c = Canvas(output, pagesize=A4, pageCompression=0)
    c.setTitle("乡村秸秆收储站选址测算报告")
    c.setAuthor("秸路通项目组")
    pages = _Pages(c, font_name)
    for number, draw, args in [(1, _cover, (report_id, issued_at, result, params, metrics, font_ok)),
                               (2, _map_page, (map_png,)), (3, _audit_page, (result, params, metrics, checks)),
                               (4, _method_page, (params,))]:
        c.setPageCompression(int(number > 1))
        pages.on_page(number)
        draw(pages, *args)
        c.showPage()
    c.save()
    return output.getvalue()

def _assessment(result, params, data):
    """按未舍入坐标校验五项规则，缺少学校资料时保留待核验状态。"""
    lon, lat = result["lon"], result["lat"]
    meters = math.pi * 6_371_000 / 180
    east = meters * math.cos(math.radians(lat))

    def xy(x, y):
        return np.array([(x - lon) * east, (y - lat) * meters])

    def distance_km(x, y):
        h = (math.sin(math.radians(y - lat) / 2) ** 2 + math.cos(math.radians(lat)) *
             math.cos(math.radians(y)) * math.sin(math.radians(x - lon) / 2) ** 2)
        return 12_742 * math.asin(math.sqrt(min(1.0, h)))

    zones = data["flood_zone"]
    flood_edges, boundary_distances = [], []
    for z in zones:
        west, south = xy(z["lon_min"], z["lat_min"])
        east_edge, north = xy(z["lon_max"], z["lat_max"])
        nearest = np.array([np.clip(0, west, east_edge), np.clip(0, south, north)])
        flood_edges.append(nearest)
        inside = west <= 0 <= east_edge and south <= 0 <= north
        boundary_distances.append(min(-west, east_edge, -south, north) if inside else np.linalg.norm(nearest))
    flood_m = min(boundary_distances)
    flood_ok = all(np.max(np.abs(edge)) > 100 for edge in flood_edges)
    bounds = tuple(zones[0][key] for key in ("lon_min", "lon_max", "lat_min", "lat_max"))
    pilot_flood = len(zones) == 1 and (lon, lat, *bounds) == _PILOT_FLOOD and "distance_to_flood_m" in result

    segments, setbacks = [], []
    for c in data["canal"]:
        start, end = (c["lon1"], c["lat1"]), (c["lon2"], c["lat2"])
        segments.append((start, end))
        a, b = xy(*start), xy(*end)
        direction = b - a
        length_sq = direction @ direction
        ratio = np.clip(-(a @ direction) / length_sq, 0, 1) if length_sq else 0
        setbacks.append(np.linalg.norm(a + ratio * direction))
    canal_m = min(setbacks)
    village_distances = [(v, 1000 * distance_km(v["lon"], v["lat"])) for v in data["village"]]
    village_m = min(distance for _, distance in village_distances)
    school_m = min((distance for v, distance in village_distances
                    if any(word in str(v.get("name", "")) for word in ("学校", "小学", "中学", "幼儿园", "学院", "大学"))),
                   default=None)
    hauls = []
    for farm in data["farmland"]:
        point = (farm["lon"], farm["lat"])
        crosses = any(_segments_intersect(point, (lon, lat), a, b) for a, b in segments)
        hauls.append(distance_km(*point) * (params["k"] if crosses else 1.0))

    base, plan = result["existing_ton_km"], result["ton_km"]
    if base <= 0 or plan < 0:
        raise ValueError("现有站吨公里须大于零，推荐站吨公里须为非负数。")
    saved = base - plan
    tons = sum(f["yield_t"] for f in data["farmland"])
    burn_before = tons * (1 - BASE_COLLECTION_RATE)
    burn_after = tons * (1 - PLAN_COLLECTION_RATE)
    metrics = dict(existing_ton_km=base, ton_km=plan, pct=100 * saved / base,
                   diesel_save_L=saved * DIESEL_PER_TON_KM, co2_save_kg=saved * EMISSION_FACTOR_COMBINED,
                   distance_to_flood_m=flood_m, distance_to_village_m=village_m, distance_to_canal_m=canal_m,
                   report_flood_m=result["distance_to_flood_m"] if pilot_flood else flood_m,
                   pilot_flood_distance=pilot_flood, distance_to_school_m=school_m,
                   max_haul_km=max(hauls), total_t=tons, burn_before_t=burn_before, burn_after_t=burn_after,
                   l2_save_t=(burn_before - burn_after) * BURN_CO2E_FACTOR / 1000)
    checks = (flood_ok, village_m >= 100, school_m >= 120 if school_m is not None else None,
              canal_m >= 50, max(hauls) <= params["radius_km"])
    return metrics, checks

@lru_cache(maxsize=8)
def _prepared_pdf(snapshot, font_name, font_ok):
    """同一测算快照只绘图排版一次。缓存上限限制常驻内存。"""
    result, params, data = json.loads(snapshot)
    metrics, checks = _assessment(result, params, data)
    with plot_static_map(result, params, data) as png:
        return _render_pdf(_ID_SLOT, _TIME_SLOT, result, params, metrics, checks, png, font_name, font_ok)

def generate_report_id() -> str:
    """秒级真实时间戳。同一进程内的无参签发如遇同秒，等待下一秒。"""
    global _last_issued_second
    with _ID_LOCK:
        now = datetime.now()
        while now.replace(microsecond=0) == _last_issued_second:
            time.sleep(1 - now.microsecond / 1_000_000)
            now = datetime.now()
        _last_issued_second = now.replace(microsecond=0)
        return f"JLT-{now:%Y%m%d-%H%M%S}"


def generate_pdf_report(result_data: dict, params: dict, sample_data: dict) -> bytes:
    """返回四页 A4 PDF。sample_data 接受 app.example_data() 或上传校验后的五张表。
    参数采用已测算的 k、radius_km、grid_step_m 和 truck_t。可选的
    result_data['_issued_at'] 为本次签发时间，便于下载文件名与页内编号同步。
    """
    result = {key: float(result_data[key]) for key in ("lon", "lat", "ton_km", "existing_ton_km")}
    for key in ("distance_to_flood_m", "distance_to_village_m"):
        if result_data.get(key) is not None:
            result[key] = float(result_data[key])
    settings = {key: float(params[key]) for key in ("k", "radius_km", "grid_step_m", "truck_t")}
    if min(settings.values()) <= 0:
        raise ValueError("报告使用的测算参数须大于零。")
    tables = {key: pd.DataFrame(sample_data[key]).to_dict("records")
              for key in ("farmland", "canal", "flood_zone", "existing_site", "village")}
    if not all(tables.values()):
        raise ValueError("参数表缺少地块、沟渠、易涝区、现有站或居民点记录。")
    snapshot = json.dumps((result, settings, tables), sort_keys=True, ensure_ascii=False, allow_nan=False)
    with _DRAW_LOCK:
        template = _prepared_pdf(snapshot, *register_chinese_font())
    issued_at = result_data.get("_issued_at")
    if issued_at is None:
        issued_at = datetime.strptime(generate_report_id(), "JLT-%Y%m%d-%H%M%S")
    if not isinstance(issued_at, datetime):
        raise ValueError("签发时间须为 datetime。")
    # 两个独立的等长 ASCII 文本域位于未压缩封面流中。替换后 PDF 交叉引用偏移仍有效。
    fields = [(_ID_SLOT, f"JLT-{issued_at:%Y%m%d-%H%M%S}"), (_TIME_SLOT, f"{issued_at:%Y-%m-%d %H:%M:%S}")]
    for token, value in fields:
        marker = f"({token})".encode("ascii")
        if template.count(marker) != 1:
            raise ValueError("报告签发字段校验失败。")
        template = template.replace(marker, f"({value})".encode("ascii"))
    return re.sub(rb"(/(?:CreationDate|ModDate) \(D:)\d{14}",
                  lambda match: match[1] + issued_at.strftime("%Y%m%d%H%M%S").encode(), template)
