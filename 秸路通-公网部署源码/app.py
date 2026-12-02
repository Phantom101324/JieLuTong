"""秸路通 · 乡村秸秆收储运空间优化与碳测算系统。运行 streamlit run app.py。"""
# 1 IMPORTS & CONFIG
from base64 import b64encode
from datetime import datetime
from hashlib import sha256
from html import escape
from io import BytesIO
from urllib.request import urlopen
import math
import os
import time

import folium
import numpy as np
import pandas as pd
import streamlit as st
from streamlit.components.v1 import html as embed_html
from branca.element import MacroElement
from jinja2 import Template

import report
# ALGORITHM CONSTANTS — 数值由已定稿的报告模块统一维护。
from report import (BASE_COLLECTION_RATE, PLAN_COLLECTION_RATE, BURN_CO2E_FACTOR,
                    DIESEL_PER_TON_KM, EMISSION_FACTOR_COMBINED, EF_CH4, EF_N2O, GWP_CH4, GWP_N2O)

SOURCE = "秸路通_选址参数表.xlsx v1.0（C 级示例）"
DEFAULTS = {"k": 1.5, "radius_km": 5.0, "grid_step_m": 100, "truck_t": 5}
# 地图点选默认开启；部署时设置环境变量 DEMO_MODE=0 可关闭点选入口。
DEMO_MODE = os.getenv("DEMO_MODE", "true").strip().lower() in {"1", "true", "yes", "on"}
MAX_PARTICIPATION, DECAY_KM = 0.95, 4.0
YIELD_PER_HA, COLLECTIBLE_SHARE = 6.5, 0.9
STEPS = ("数据输入", "重心初值", "可行域筛选", "成本搜索", "结果输出", "校验与声明")

# 2 DESIGN SYSTEM (CSS)
CSS = """
:root{--primary:#1B6B4A;--secondary:#2C5F7C;--accent:#E8630A;--danger:#C0392B;--success:#27AE60;
--bg:#F7F9FA;--card:#FFFFFF;--text:#1A1A2E;--text2:#5A6A7A;--line:#E0E6EC;--pale:#EDF5F0;
--farm:#4CAF50;--site:#D32F2F;--existing:#1976D2;--font:"PingFang SC","Noto Sans SC","Microsoft YaHei",sans-serif}
.stApp,.stApp :is(h1,h2,h3,p,label,button,small,summary,table,input){font-family:var(--font);font-variant-numeric:tabular-nums}
.stApp{color:var(--text);background:var(--bg);font-size:14px}
[data-testid="stHeader"]{background:transparent;height:2rem;pointer-events:none}
[data-testid="stHeader"] button,[data-testid="stSidebarCollapsedControl"]{pointer-events:auto}
#MainMenu,.stAppDeployButton,[data-testid="stToolbarActions"]{display:none}
.stMainBlockContainer,main .block-container{max-width:1600px;padding:25px clamp(18px,2.5vw,48px) 30px;margin:auto}
[data-testid="stMainBlockContainer"] [data-testid="stVerticalBlock"]{gap:0.75rem}
[data-testid="stMarkdown"] [data-testid="stMarkdownContainer"]:has(>:is(div,header,footer)):not(:has(>p)){margin-bottom:0!important}
section[data-testid="stSidebar"]{background:white;border-right:1px solid var(--line)}
@media(min-width:768px){section[data-testid="stSidebar"]{width:300px!important;max-width:300px!important}
section[data-testid="stSidebar"][aria-expanded="true"]{min-width:300px!important}}
section[data-testid="stSidebar"] [data-testid="stSidebarContent"]{padding:0!important}
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"]{width:100%;padding:12px 20px 24px}
[data-testid="stSidebarHeader"]{height:30px;min-height:30px;padding:0 12px}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"]{gap:.52rem}
.brandbar,.brand,.badges,.map-heading,.section-heading,.rail-title,.rail-section,.legend{display:flex;align-items:center}
.brandbar{justify-content:space-between;gap:12px;padding:0 0 20px;border-bottom:1px solid var(--line)}
.brand{gap:12px;min-width:0}.brand svg{flex:none}.brand h1{font-size:28px;font-weight:700;line-height:1.1;letter-spacing:.06em;padding:0;margin:0}
.brand p{font-size:12px;color:var(--text2);margin:6px 0 0;line-height:1.45}
.badges{gap:8px;flex-wrap:wrap;justify-content:flex-end}.badge,.map-status{display:inline-flex;align-items:center;gap:6px;
border-radius:5px;font-size:12px;line-height:1.5;padding:5px 9px;white-space:nowrap}
.pilot{color:var(--primary);background:var(--pale)}.grade{background:#FFF2E8;color:#9B450C}
.help{position:relative;color:var(--text2)}.help summary{display:grid;place-items:center;border:1px solid var(--line);border-radius:50%;width:25px;height:25px;background:white;cursor:pointer;font-weight:600}
.help summary::-webkit-details-marker{display:none}.help div{position:absolute;right:0;top:34px;z-index:20;width:230px;padding:14px;border:1px solid var(--line);border-radius:8px;background:white;font-size:13px;line-height:1.75}
.rail-title{color:var(--secondary);font-size:18px;gap:10px;font-weight:600;border-bottom:1px solid var(--line);padding:0 0 16px}
.rail-section{gap:8px;font-size:15px;font-weight:600;color:var(--secondary);margin:8px 0 1px}.rail-section i{width:4px;height:14px;background:var(--secondary);border-radius:2px}
[data-testid="stSidebar"] [data-testid="stWidgetLabel"] p{font-size:14px;color:var(--text);margin:0}
[data-testid="stSidebar"] .stButton button{width:100%;min-height:36px;border-radius:6px;border:1px solid var(--primary);background:transparent;color:var(--primary)}
[data-testid="stSidebar"] .stButton button:hover{background:#e8f1ed}.stButton button:active{transform:translateY(1px)}
[data-testid="stSidebar"] .stButton button[kind="primary"]{min-height:44px;background:var(--primary);border-color:var(--primary);color:white}
[data-testid="stSidebar"] .stButton button[kind="primary"]:hover{background:#185f42}
[data-testid="stSidebar"] .stButton button[kind="primary"] p{font-size:15px;font-weight:600}
[data-testid="stSidebar"] .stDownloadButton button{width:100%;min-height:36px;border-radius:6px}
[data-testid="stSidebar"] .stDownloadButton button:disabled{color:var(--text2);border-color:var(--line);background:var(--bg)}
[data-testid="stFileUploader"] [data-testid="stFileUploaderDropzone"]{position:relative;display:flex;align-items:center;justify-content:center;min-height:120px;border:1px dashed #B0BEC5;background-color:#FAFBFC;border-radius:6px;cursor:pointer}
[data-testid="stFileUploaderDropzone"]:focus-within{outline:2px solid var(--primary)}
[data-testid="stFileUploaderDropzone"]:has([data-testid="stFileUploaderDropzoneInstructions"])::before{content:"选择文件或拖拽至此";position:absolute;inset:0;display:grid;place-content:center;padding-top:4px;font-size:14px;color:var(--secondary);font-weight:500;pointer-events:none;background:transparent}
[data-testid="stFileUploaderDropzone"]:has([data-testid="stFileUploaderDropzoneInstructions"])::after{content:".xlsx 参数工作簿";position:absolute;bottom:20px;left:0;right:0;text-align:center;font-size:12px;color:var(--text2);pointer-events:none}
[data-testid="stFileUploaderDropzone"] button:has([data-testid="stIconMaterial"]),[data-testid="stFileUploaderDropzone"] button[kind="secondary"]{opacity:0}
[data-testid="stFileUploaderDropzone"]:not(:has([data-testid="stFileUploaderDropzoneInstructions"])) button{opacity:1}
[data-testid="stFileUploaderDropzoneInstructions"]{display:none}
[data-testid="stFileUploaderDropzone"]:has([data-testid="stFileUploaderDropzoneInstructions"]){background:#FAFBFC url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='22' height='22' viewBox='0 0 24 24' fill='none' stroke='%235A7887' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M12 16V3m-5 5 5-5 5 5M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5'/%3E%3C/svg%3E") center 17px no-repeat}
.hint{font-size:12px;color:var(--text2);line-height:1.5}.file-ok{color:var(--primary);font-size:12px;overflow-wrap:anywhere}
[data-testid="stSlider"] :is([role="slider"],div:has(>[data-testid="stSliderThumbValue"])){background:white!important;border:2px solid var(--primary);box-shadow:0 1px 4px #1b6b4a35}
[data-testid="stSlider"] [data-baseweb="slider"]>div>div:first-child{background-color:var(--line)}
.note{background:#F5F7FA;border-left:3px solid var(--secondary);padding:12px;font-size:13px;color:var(--text2);line-height:1.65}
.advanced{margin:0;font-size:12px}.advanced div{display:flex;justify-content:space-between;gap:4px;margin:5px 0}.advanced dd{margin:0}
.map-heading{justify-content:space-between;gap:8px;margin:17px 0 2px}.section-heading{gap:10px}
.section-heading h2,.metrics-heading h2{font-size:20px;font-weight:600;color:var(--secondary);padding:0;margin:0}
.section-heading svg{color:var(--secondary)}.map-status{background:white;border:1px solid var(--line);color:var(--text2)}
.map-status i,.legend i{display:inline-block;width:7px;height:7px;border-radius:50%;background:#919fa7}
.map-status.ready i{background:var(--primary)}.map-status.risk i{background:var(--accent)}
.map-shell{position:relative;overflow:hidden;background:#eef3f3;border:1px solid #d5dfe0;border-radius:8px}
.map-paper{position:absolute;inset:0;width:100%;height:100%}.map-canvas{min-height:max(600px,65vh);position:relative;display:grid;place-items:center;text-align:center;padding:28px}
.empty-message{position:relative;color:var(--text2);text-align:center}.empty-message>svg{display:block;margin:0 auto 18px;color:#77918c}
.empty-message b{display:block;font-size:20px;font-weight:600;color:#39564e;margin-bottom:10px}
.empty-message p{font-size:14px;margin:0 0 6px}.empty-message small,.map-ref{font-size:12px}
.map-ref{position:absolute;top:16px;left:16px;padding:5px 9px;border:1px solid #d5dfe0;border-radius:4px;background:#f8fbfa;color:var(--text2)}
.legend{position:relative;gap:16px;flex-wrap:wrap;padding:12px 16px;background:white;border-top:1px solid var(--line);font-size:12px;color:var(--text2)}
.legend span{display:inline-flex;align-items:center;gap:6px}.legend b{color:var(--text);font-weight:500}
[data-testid="stMain"] iframe{border:1px solid var(--line);border-radius:8px;overflow:hidden;display:block;width:100%}
.metrics-heading{display:flex;justify-content:space-between;align-items:baseline;margin:18px 0 2px}.metrics-heading small{font-size:12px;color:var(--text2)}
.decision-metrics,.evidence-grid,[data-testid="stMain"] iframe{animation:reveal .3s ease}
@keyframes reveal{from{opacity:.4}to{opacity:1}}.loading{font-size:13px;color:var(--primary);padding:12px 0}
.loading::after{content:"";display:block;margin-top:8px;height:4px;border-radius:3px;background:var(--primary);animation:pulse 1s ease-in-out infinite alternate}
@keyframes pulse{from{opacity:.25}to{opacity:1}}.foot{border-top:1px solid var(--line);margin-top:28px;padding-top:15px;color:var(--text2);font-size:12px;line-height:1.85}
.foot b{color:var(--secondary);margin-right:8px}
@media(max-width:950px){.brandbar{align-items:flex-start;flex-wrap:wrap}.badges{justify-content:flex-start}.legend{gap:10px}}
@media(max-width:600px){.stMainBlockContainer,main .block-container{padding:34px 12px 22px}.map-canvas{padding:15px}.badges{gap:5px}.map-heading{flex-wrap:wrap}}
@media(prefers-reduced-motion:reduce){*,*::after{animation-duration:.01ms!important}}
.decision-metrics,.evidence-grid{display:grid;gap:16px;grid-template-columns:repeat(4,minmax(0,1fr))}
.decision-card,.evidence-card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:20px}
.decision-card{border-left:4px solid var(--stripe,var(--primary));box-shadow:0 2px 8px rgba(0,0,0,.06)}
.decision-card h3{font-size:16px;font-weight:500;color:var(--text2);margin:0;padding:0}
.decision-card strong{font-size:28px;color:var(--text);line-height:1.6}.decision-card .saving{color:var(--success)}
.decision-card small,.evidence-card small{font-size:12px;color:var(--text2)}.decision-card .unit{margin-left:5px}
.evidence-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:20px;margin-top:32px}
.evidence-card h2{font-size:20px;font-weight:600;color:var(--secondary);margin:0 0 16px;padding:0}
.evidence-card h3{font-size:16px;font-weight:500;color:var(--text);margin:12px 0 4px;padding:0}
.evidence-card p{font-size:13px;color:var(--text2);margin:6px 0;line-height:1.6}
.level-tag{font-size:12px;color:var(--secondary);background:#edf3f5;border-radius:4px;padding:2px 6px;margin-right:6px}
.carbon-row{display:grid;grid-template-columns:5em 1fr 6.5em;align-items:center;gap:10px;font-size:13px;margin:9px 0}
.carbon-row b{text-align:right}.carbon-track{background:#edf1f2;height:10px;border-radius:2px;overflow:hidden}.carbon-track i{display:block;height:100%}
.evidence-card hr{border:0;border-top:1px solid var(--line);margin:16px 0}
.evidence-card table{width:100%;font-size:13px;border-collapse:collapse;margin:8px 0 12px}
.evidence-card table :is(th,td){border:0;border-bottom:1px solid var(--line);text-align:left;padding:9px 4px}
.evidence-card th{color:var(--text2);font-weight:500;background:#f5f7fa}.check-pass{color:var(--success)}.check-fail{color:var(--danger)}
@media(max-width:1100px){.decision-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.evidence-grid{grid-template-columns:1fr}}
@media(max-width:580px){.decision-metrics,.evidence-grid{gap:8px}.decision-card{padding:12px}.decision-card strong{font-size:24px}.evidence-card{padding:14px}}
.workflow{display:flex;align-items:center;height:36px;max-height:40px;box-sizing:border-box;overflow-x:auto;scrollbar-width:none;
border:1px solid var(--line);border-radius:6px;background:var(--card);margin:0;padding:0 8px;list-style:none}
.workflow li{flex:1;display:flex;align-items:center;justify-content:center;gap:6px;white-space:nowrap;color:var(--text2);font-size:12px;margin:0;padding:0 5px}
.workflow li+li{border-left:1px solid var(--line)}.workflow b{border:1px solid var(--line);border-radius:50%;width:19px;line-height:17px;text-align:center}
.workflow .lit{color:var(--primary)}.workflow .lit b{background:var(--primary);border-color:var(--primary);color:white}
.joint-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.joint-grid .decision-card{box-shadow:none}
.data-band{display:flex;flex-wrap:wrap;gap:4px 18px;background:var(--bg);padding:8px 12px;margin:10px 0;color:var(--secondary);font-size:13px}
.bank-table{overflow-x:auto}.bank-table table{min-width:520px}.bank-table tbody tr:last-child{font-weight:600}
.analysis-table{font-size:13px;width:100%;border-collapse:collapse}.analysis-table :is(th,td){text-align:left;padding:8px;border:0;border-bottom:1px solid var(--line)}
.analysis-table th{color:var(--secondary);background:#F0F4F8}.matrix td{width:40%;background:var(--bg)}.matrix td:first-of-type{background:#EFF5F2}
.matrix strong,.matrix small{display:block}.matrix small{color:var(--text2)}
@media(max-width:600px){.joint-grid{grid-template-columns:1fr;gap:8px}.workflow li{justify-content:flex-start}}
"""

# 3 PAGE SETUP & HEADER
def markup(content):
    st.markdown(content, unsafe_allow_html=True)

def icon(paths, size=22):
    return (f'<svg aria-hidden="true" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">{paths}</svg>')

def render_header():
    logo = ('<svg aria-hidden="true" width="45" height="45" viewBox="0 0 48 48"><rect width="48" height="48" rx="10" fill="#1B6B4A"/>'
            '<g fill="none" stroke="white" stroke-width="2.2" stroke-linejoin="round"><path d="M8 26 24 12l16 14-16 12z"/>'
            '<path d="m13 30 15-14m-9 18 14-13m-2 10 5-5"/></g></svg>')
    location = icon('<path d="M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0Z"/><circle cx="12" cy="10" r="2"/>', 14)
    markup(f'<header class="brandbar"><div class="brand">{logo}<div><h1>秸路通</h1><p>乡村秸秆收储运空间优化与碳测算系统</p></div></div>'
           f'<div class="badges"><span class="badge pilot">{location}试点：武汉市新洲区徐古街道</span>'
           '<span class="badge grade" tabindex="0" title="目估/村干部指认，±100m/±40%">C级示例数据</span>'
           '<details class="help"><summary aria-label="使用帮助" title="使用帮助">?</summary><div><b>使用帮助</b><br>载入参数表或示例，调节参数后点击「一键测算最优选址」。'
           '在地图右上角切换图层，在约束表核对推荐点与风险边界的距离。</div></details></div></header>')

def show_steps(slot, stage):
    items = []
    for i, label in enumerate(STEPS, 1):
        status = "已到达" if i <= stage else "待处理"
        items.append(f'<li class="{"lit" if i <= stage else ""}" aria-label="{i} {label}，{status}"><b>{i}</b>{label}</li>')
    slot.markdown('<ol class="workflow" aria-label="选址决策六步流程">' + ''.join(items) + '</ol>', unsafe_allow_html=True)

def initialize():
    defaults = dict(params=DEFAULTS.copy(), result=None, data=None, uploaded_file=None, input_error="",
                    upload_version=0, is_calculating=False, used_params=None, map_view=None,
                    sample_data=st.session_state.get("data"), pdf_bytes=None, pdf_cache_key=None, pdf_issued_at=None,
                    entry_revision=0, supplemental_count=0)
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)

# 4 SIDEBAR
def set_input(data=None, file=None, error=""):
    st.session_state.update(data=data, sample_data=data, uploaded_file=file, input_error=error, result=None,
                            used_params=None, map_view=None, is_calculating=False, just_finished=False,
                            pdf_cache_key=None, pdf_bytes=None, supplemental_count=0,
                            entry_revision=st.session_state.entry_revision + 1)

def load_example():
    st.session_state.upload_version += 1  # 清空旧上传控件，包括上一次校验错误。
    set_input(example_data())

def accept_upload(key):
    file = st.session_state[key]
    if file is None:
        set_input()
        return
    try:
        data = read_workbook(file.getvalue())
    except ValueError as exc:
        set_input(file=file, error=str(exc))
    else:
        set_input(data, file)

def start_calculation():
    st.session_state.is_calculating = st.session_state.data is not None

def section(title):
    markup(f'<div class="rail-section"><i></i>{title}</div>')

def prepare_next_export():
    # 浏览器先下载按钮上已绑定的文件。下一次渲染为下次下载签发新的时间戳。
    st.session_state.pdf_bytes = None

def render_report_download():
    s = st.session_state
    ready = s.result is not None and not s.is_calculating
    label = "导出测算报告 (PDF)"
    button_slot = st.empty()
    if ready:
        # set_input 已在上传、更换或清除数据时同步清空缓存。滑块草稿不会改变已算结果。
        cache_key = (tuple(sorted(s.result.items())), tuple(sorted(s.used_params.items())))
        if s.pdf_cache_key != cache_key or s.pdf_bytes is None:
            now = datetime.now()
            if now.replace(microsecond=0) == s.pdf_issued_at:
                button_slot.download_button(label, b"", disabled=True, key="await_report_second",
                                            use_container_width=True)
            while now.replace(microsecond=0) == s.pdf_issued_at:
                time.sleep(1 - now.microsecond / 1_000_000)
                now = datetime.now()
            issued_at = now.replace(microsecond=0)
            try:
                pdf = report.generate_pdf_report(result_data={**s.result, "_issued_at": issued_at},
                                                 params=s.used_params, sample_data=s.sample_data)
            except Exception as exc:
                s.pdf_bytes = None
                st.error(f"报告生成失败，请核对运行依赖与本次测算数据。{exc}")
                ready = False
            else:
                s.update(pdf_bytes=pdf, pdf_cache_key=cache_key, pdf_issued_at=issued_at)
    name = f"秸路通选址报告{s.pdf_issued_at:%Y%m%d_%H%M%S}.pdf" if ready else "秸路通选址报告.pdf"
    button_slot.download_button(label, data=s.pdf_bytes if ready else b"", file_name=name, mime="application/pdf",
                                key=f"download_{name}", on_click=prepare_next_export, disabled=not ready,
                                type="primary" if ready else "secondary", use_container_width=True)

def render_sidebar():
    s = st.session_state
    panel = icon('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16m4-10h5m-5 4h3"/>')
    with st.sidebar:
        markup(f'<div class="rail-title">{panel}测算控制台</div>')
        section("数据输入")
        key = f"workbook_{s.upload_version}"
        st.file_uploader("上传选址参数表（.xlsx）", type=["xlsx"], key=key, on_change=accept_upload, args=(key,),
                         help="使用 v1.0 八表模板，含 farmland、flood_zone、canal、village、existing_site 五张空间数据表。")
        if s.input_error:
            st.error("参数表校验失败\n\n" + s.input_error.replace("\n", "\n\n"))
        elif s.data is not None:
            file = s.uploaded_file
            origin = f"{escape(file.name)} · {file.size / 1024:.1f} KB" if file is not None else "试点参数"
            extra = f' · 另行录入 {s.supplemental_count} 块' if s.supplemental_count else ''
            farms = s.data["farmland"]
            markup(f'<div class="file-ok">✓ {origin}{extra} · {len(farms)} 个地块 / {farms.yield_t.sum():g} 吨</div>')
        st.button("加载示例数据", on_click=load_example, use_container_width=True)
        with st.expander("其他录入方式", expanded=False):
            render_other_input()
        section("参数调节")
        settings = [
            ("k", "沟渠绕行系数 k", "桥涵绕行的里程倍数 · 敏感性取 1.3 / 1.5 / 1.8", 1.0, 2.0, 0.1),
            ("radius_km", "服务半径 R（km）", "超出服务半径，农户送料意愿显著下降", 1.0, 10.0, 0.5),
            ("grid_step_m", "网格搜索步长（m）", "100 m 约为一个宅基地尺度", 50, 500, 50),
        ]
        for key, label, hint, low, high, step in settings:
            markup(f'<div class="hint">{hint}</div>')
            s.params[key] = st.slider(label, low, high, DEFAULTS[key], step, format="%d" if isinstance(step, int) else "%.1f", key=f"setting_{key}")
        s.params["truck_t"] = st.selectbox("单车载重 Q（t）", [5, 10], format_func=lambda q: "5 t（农用车）" if q == 5 else "10 t",
                                          help="载重影响车次，不影响吨公里。")
        with st.expander("高级参数与口径说明", expanded=False):
            markup('<p class="hint">情景假设，待标定</p><dl class="advanced">' + ''.join(
                f'<div><dt>{name}</dt><dd>{value}</dd></div>' for name, value in [
                    ("油耗率", "0.03 L/(t·km)"), ("空驶率", "0.5"), ("有效油耗率", "0.045 L/(t·km)"),
                    ("柴油 EF", "2.63 kg CO₂/L"), ("焚烧 CH₄", f"{EF_CH4:g} kg/t"), ("焚烧 N₂O", f"{EF_N2O:g} kg/t"),
                    ("GWP（CH₄ / N₂O）", f"{GWP_CH4} / {GWP_N2O}"), ("两项当量合计", f"{BURN_CO2E_FACTOR:.2f} kg CO₂e/t"),
                    ("零距离参与率 r₀", "0.95"), ("特征距离 d₀", "4 km")]) + '</dl><p class="hint">焚烧的生物源 CO₂ 不计入净排放。</p>')
        section("测算操作")
        if s.pop("just_finished", False):
            markup('<style>.stButton button[kind="primary"]{position:relative}.stButton button[kind="primary"]::after{content:"✓ 已计算";position:absolute;inset:0;display:grid;place-items:center;border-radius:5px;background:var(--primary);animation:done 1.6s forwards}@keyframes done{0%,85%{opacity:1}100%{opacity:0;visibility:hidden}}</style>')
        st.button("正在测算…" if s.is_calculating else "一键测算最优选址", type="primary", use_container_width=True,
                  disabled=s.is_calculating or s.data is None, on_click=start_calculation)
        render_report_download()
        if s.supplemental_count:
            st.caption(f"本次含另行录入的 {s.supplemental_count} 个地块。报告的参数表版本指试点底表，地块图与情景表采用本次录入值。")
        markup('<div class="note">C级示例数据<br>坐标与产量来自目估及村干部指认，选址前须现场复核。</div>')

# 5 · DATA LOADING & VALIDATION
SHEETS = ("说明", "参数", "farmland", "flood_zone", "canal", "village", "existing_site", "校验")
# v1.0 原表第 4 行为中文表头。内部英文字段按原表顺序映射，不修改上传文件。
SCHEMAS = {
    "farmland": (("编号", "经度", "纬度", "产量(t)", "渠位"), ("id", "lon", "lat", "yield_t", "side")),
    "flood_zone": (("名称", "经度最小", "经度最大", "纬度最小", "纬度最大"),
                   ("name", "lon_min", "lon_max", "lat_min", "lat_max")),
    "canal": (("编号", "名称", "起点经度", "起点纬度", "终点经度", "终点纬度"),
              ("id", "name", "lon1", "lat1", "lon2", "lat2")),
    "village": (("编号", "名称", "经度", "纬度"), ("id", "name", "lon", "lat")),
    "existing_site": (("编号", "名称", "经度", "纬度"), ("id", "name", "lon", "lat")),
}
SAMPLE_ROWS = {
    "farmland": [
        ("F01", 114.975, 30.956, 45, "渠北"), ("F02", 114.981, 30.958, 62, "渠北"),
        ("F03", 114.987, 30.955, 80, "渠北"), ("F04", 114.992, 30.952, 55, "渠北"),
        ("F05", 114.970, 30.953, 38, "渠北"), ("F06", 114.984, 30.962, 95, "渠北"),
        ("F07", 114.978, 30.965, 70, "渠北"), ("F08", 114.980, 30.938, 48, "渠南"),
        ("F09", 114.986, 30.936, 66, "渠南"), ("F10", 114.973, 30.942, 52, "渠南"),
        ("F11", 114.990, 30.939, 44, "渠南"), ("F12", 114.968, 30.947, 58, "渠南"),
        ("F13", 114.993, 30.948, 85, "渠北"), ("F14", 114.976, 30.933, 40, "渠南"),
        ("F15", 114.988, 30.930, 73, "渠南"),
    ],
    "flood_zone": [("西南沿河低洼区", 114.985, 114.995, 30.925, 30.935)],
    "canal": [("C1", "徐古土河支渠", 114.972, 30.950, 114.995, 30.940)],
    "village": [("V1", "徐古街中心小学", 114.9805, 30.9448), ("V2", "徐古街村委会", 114.9790, 30.9460),
                ("V3", "徐古卫生院", 114.9812, 30.9438), ("V4", "徐古集贸市场", 114.9772, 30.9452)],
    "existing_site": [("E0", "现有收储点", 114.9777, 30.9461)],
}

def example_data():
    return {name: pd.DataFrame(rows, columns=SCHEMAS[name][1]) for name, rows in SAMPLE_ROWS.items()}

def in_pilot(lon, lat):
    return 114.968 <= lon <= 114.993 and 30.930 <= lat <= 30.965

def segments_intersect(a, b, c, d):
    """村域平面上两条有限线段相交，含端点接触与共线重叠。"""
    def orientation(p, q, r):
        value = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(value) <= 1e-14 else math.copysign(1, value)
    for axis in (0, 1):
        x1, x2 = sorted((a[axis], b[axis]))
        y1, y2 = sorted((c[axis], d[axis]))
        if x2 < y1 - 1e-12 or y2 < x1 - 1e-12:
            return False
    return orientation(a, b, c) * orientation(a, b, d) <= 0 and orientation(c, d, a) * orientation(c, d, b) <= 0

def polygon_measure(ring):
    """WGS84 闭合环转为村域局部等距平面，求面积（公顷）及几何重心。"""
    points = [tuple(map(float, p)) for p in ring]
    if points and points[-1] == points[0]:
        points.pop()
    if len(points) < 3 or len(set(points)) != len(points):
        raise ValueError("至少需要三个不同的角点，请检查重复点。")
    if not all(in_pilot(*p) for p in points):
        raise ValueError("角点超出试点地块范围，请在边框内重新勾画。")
    edges = list(zip(points, points[1:] + points[:1]))
    for i, (a, b) in enumerate(edges):
        for j in range(i + 2, len(edges)):
            if not (i == 0 and j == len(edges) - 1) and segments_intersect(a, b, *edges[j]):
                raise ValueError("地块边界自相交，请按顺时针或逆时针重新勾画。")
    lon, lat = points[0]
    sy = math.pi * 6_371_000 / 180
    sx = sy * math.cos(math.radians(sum(p[1] for p in points) / len(points)))
    xy = [((x - lon) * sx, (y - lat) * sy) for x, y in points]
    double_area = x_sum = y_sum = 0.
    for (x, y), (u, v) in zip(xy, xy[1:] + xy[:1]):
        cross = x * v - y * u
        double_area += cross
        x_sum += (x + u) * cross
        y_sum += (y + v) * cross
    if abs(double_area) < 1e-6:
        raise ValueError("角点共线或面积为零，请重新勾画。")
    return abs(double_area) / 20_000, lon + x_sum / (3 * double_area * sx), lat + y_sum / (3 * double_area * sy)

def draw_parcel(data, revision):
    """独立点选地图。浏览器完成勾画后一次性返回完整边界，不逐点触发测算。"""
    from streamlit_folium import st_folium
    view = folium.Map(location=[30.948, 114.981], zoom_start=14, tiles="OpenStreetMap",
                      control_scale=True, double_click_zoom=False)
    configure_leaflet(view)
    folium.Rectangle([(30.930, 114.968), (30.965, 114.993)], color="#1B6B4A", weight=1,
                     fill=False, dash_array="4 4", interactive=False).add_to(view)
    for c in data["canal"].itertuples():
        folium.PolyLine([(c.lat1, c.lon1), (c.lat2, c.lon2)], color="#2C5F7C", weight=3, interactive=False).add_to(view)
    for farm in data["farmland"].itertuples():
        folium.CircleMarker((farm.lat, farm.lon), radius=3, stroke=False, fill=True, fill_color="#4CAF50",
                            fill_opacity=.7, interactive=False).add_to(view)
    drawing = MacroElement()
    drawing._template = Template("""{% macro script(this, kwargs) %}
    (function(map) {
      const vertices = [], dots = L.layerGroup().addTo(map);
      const shape = L.polygon([], {color:'#1B6B4A', weight:2, interactive:false}).addTo(map);
      const controls = L.control({position:'bottomleft'});
      let done = false;
      controls.onAdd = function() {
        const panel = L.DomUtil.create('div', 'leaflet-bar');
        panel.style.cssText = 'background:white;padding:4px;display:flex;gap:4px';
        L.DomEvent.disableClickPropagation(panel);
        const undo = L.DomUtil.create('button', '', panel), finish = L.DomUtil.create('button', '', panel);
        undo.textContent = '撤销角点'; finish.textContent = '完成勾画';
        undo.disabled = finish.disabled = true;
        const redraw = () => {
          dots.clearLayers(); shape.setLatLngs(vertices);
          vertices.forEach(p => L.circleMarker(p, {radius:3, color:'#1B6B4A', interactive:false}).addTo(dots));
          undo.disabled = !vertices.length; finish.disabled = vertices.length < 3;
        };
        undo.onclick = () => {vertices.pop(); redraw();};
        finish.onclick = () => {
          done = true; undo.disabled = finish.disabled = true; finish.textContent = '已闭合';
          map.fire('draw:created', {layer:shape, layerType:'polygon'});
        };
        map.on('click', e => {if (!done) {vertices.push(e.latlng); redraw();}});
        return panel;
      };
      controls.addTo(map);
    })({{ this._parent.get_name() }});
    {% endmacro %}""")
    drawing.add_to(view)
    state = st_folium(view, key=f"parcel_map_{revision}", height=260, use_container_width=True,
                      returned_objects=["last_active_drawing"])
    feature = (state or {}).get("last_active_drawing") or {}
    geom = feature.get("geometry") or {}
    if geom.get("type") == "Polygon" and geom.get("coordinates"):
        return polygon_measure(geom["coordinates"][0])
    return None

def render_other_input():
    s = st.session_state
    modes = ["坐标录入", "地图点选"] if DEMO_MODE else ["坐标录入"]
    mode = st.radio("录入方式", modes, horizontal=True, key="field_input_mode")
    picked = mode == "地图点选"
    source = s.data if s.data is not None else example_data()
    farms = source["farmland"] if s.data is not None else source["farmland"].iloc[:0]
    st.caption("新地块加入本次测算。未加载参数表时，沿用试点沟渠、易涝区与站点。")
    revision = s.entry_revision
    if picked:
        st.caption("在绿色边框内依次点击地块角点，再点「完成勾画」。")
        try:
            measurement = draw_parcel(source, revision)
        except ValueError as exc:
            st.error(str(exc))
            measurement = None
        if st.button("重新勾画", key="clear_polygon"):
            s.entry_revision += 1
            st.rerun()
        if measurement is None:
            return
        area, lon, lat = measurement
        tons = area * YIELD_PER_HA * COLLECTIBLE_SHARE
        st.caption(f"面积 {area:.3f} hm² × 单产 {YIELD_PER_HA:g} t/hm² × 可收集系数 {COLLECTIBLE_SHARE:g} = {tons:.2f} t。"
                   f"地块重心 {lon:.5f}°E，{lat:.5f}°N。")
    with st.form(f"parcel_entry_{mode}_{revision}"):
        number = st.text_input("地块编号", max_chars=32)
        if not picked:
            lon = st.number_input("经度（°E）", value=114.9820, format="%.6f", step=.0001)
            lat = st.number_input("纬度（°N）", value=30.9460, format="%.6f", step=.0001)
            tons = st.number_input("可收集产量（t）", min_value=0., value=0., step=.1)
        side = st.selectbox("登记渠位", ["渠北", "渠南"])
        submit = st.form_submit_button("加入本次地块")
    if submit:
        number = number.strip()
        if not number or number in set(farms.id):
            st.error("请填写尚未使用的地块编号。")
        elif not in_pilot(lon, lat) or not math.isfinite(tons) or tons <= 0:
            st.error("请核对坐标与产量。经度须在 114.968–114.993°、纬度须在 30.930–30.965°，产量须大于零。")
        else:
            new = pd.DataFrame([dict(id=number, lon=lon, lat=lat, yield_t=tons, side=side)])
            data = {**source, "farmland": pd.concat([farms, new], ignore_index=True)}
            extra = s.supplemental_count + 1
            if s.input_error:
                s.upload_version += 1
            set_input(data, s.uploaded_file if s.data is not None else None)
            s.supplemental_count = extra
            st.rerun()

def read_workbook(raw: bytes):
    try:
        sheets = pd.read_excel(BytesIO(raw), sheet_name=None, header=None, engine="openpyxl")
    except Exception as exc:
        raise ValueError("无法读取工作簿，请选择可正常打开的 .xlsx 文件。") from exc
    errors = [f"缺少工作表 {name}" for name in SHEETS if name not in sheets]
    tables = {}
    for name, (labels, keys) in SCHEMAS.items():
        if name not in sheets:
            continue
        sheet = sheets[name]
        header = 3 if len(sheet) > 3 else 0
        if len(sheet) and any(cell in (*labels, *keys) for cell in sheet.iloc[0]):
            header = 0
        columns = list(sheet.iloc[header]) if len(sheet) else []
        fields = keys if any(key in columns for key in keys) else labels
        missing = [field for field in fields if field not in columns]
        if missing:
            errors.append(f"{name} 缺失字段：{'、'.join(missing)}")
            continue
        if [c for c in columns if c in fields] != list(fields):
            errors.append(f"{name} 字段顺序或重复列异常，请保留原表列名与顺序")
            continue
        table = sheet.iloc[header + 1:, [columns.index(field) for field in fields]].copy()
        table.columns = keys
        first = table.iloc[:, 0].astype(str)
        footnote = first.str.startswith("注：") & table.iloc[:, 1:].isna().all(axis=1)
        summary = first.eq("合计") if name == "farmland" else False
        table = table.loc[~(footnote | summary)].dropna(how="all").reset_index(drop=True)
        tables[name] = table
        expected = SAMPLE_ROWS[name]
        if len(table) != len(expected):
            message = f"{name} 应有 {len(expected)} 行，实际 {len(table)} 行"
            errors.append(message + ("，超出 15 个地块请同步计算机组" if name == "farmland" and len(table) > 15 else ""))
        if "id" in table and table["id"].tolist() != [row[0] for row in expected]:
            errors.append(f"{name} 编号或行序与 v1.0 参数表不一致")
        for field in keys:
            series = table[field]
            if field.startswith(("lon", "lat")) or field == "yield_t":
                values = pd.to_numeric(series, errors="coerce")
                table[field] = values
                if not np.isfinite(values).all():
                    errors.append(f"{name} 字段 {field} 含空值或非有限数值")
                elif field.startswith(("lon", "lat")):
                    limit = 180 if field.startswith("lon") else 90
                    if not values.between(-limit, limit).all():
                        errors.append(f"{name} 字段 {field} 超出经纬度有效范围")
            elif series.fillna("").astype(str).str.strip().eq("").any():
                errors.append(f"{name} 字段 {field} 不得为空")
        if name == "farmland":
            if not table.yield_t.gt(0).all() or abs(table.yield_t.sum() - 911) > 1e-7:
                errors.append("地块产量须为正数且合计 911 吨")
            if table.side.value_counts().to_dict() != {"渠北": 8, "渠南": 7}:
                errors.append("渠位应为渠北 8 个、渠南 7 个")
            if not (table.lon.between(114.968, 114.993) & table.lat.between(30.930, 30.965)).all():
                errors.append("地块坐标须在东经 114.968–114.993°、北纬 30.930–30.965° 范围内")
        elif name == "flood_zone" and not ((table.lon_min < table.lon_max) & (table.lat_min < table.lat_max)).all():
            errors.append("易涝区边界的最小坐标须小于最大坐标")
        elif name == "canal" and ((table.lon1 == table.lon2) & (table.lat1 == table.lat2)).any():
            errors.append("沟渠的起点与终点不能重合")
    if errors:
        raise ValueError("\n".join(f"• {item}" for item in errors))
    return tables

# 6 ALGORITHM PLACEHOLDER
def distance_km(point, site):
    """以 WGS84 经纬度和地球平均半径估算球面距离。"""
    lon, lat = map(math.radians, point)
    x, y = map(math.radians, site)
    h = math.sin((lat - y) / 2) ** 2 + math.cos(lat) * math.cos(y) * math.sin((lon - x) / 2) ** 2
    return 12742 * math.asin(math.sqrt(min(1.0, h)))

def bank_contributions(data, result, k):
    existing = data["existing_site"].iloc[0]
    sites = {"old": (existing.lon, existing.lat), "plan": (result["lon"], result["lat"])}
    segments = [((c.lon1, c.lat1), (c.lon2, c.lat2)) for c in data["canal"].itertuples()]
    banks = []
    for side in ("渠北", "渠南"):
        farms = data["farmland"].loc[lambda frame: frame.side == side]
        row = dict(side=side, count=len(farms), yield_t=float(farms.yield_t.sum()),
                   old_cost=0., plan_cost=0., old_collected=0., plan_collected=0., max_haul_km=0.)
        for farm in farms.itertuples():
            point = (farm.lon, farm.lat)
            for name, site in sites.items():
                crosses = any(segments_intersect(point, site, a, b) for a, b in segments)
                distance = distance_km(point, site) * (k if crosses else 1.)
                row[name + "_cost"] += farm.yield_t * distance
                row[name + "_collected"] += farm.yield_t * MAX_PARTICIPATION * math.exp(-distance / DECAY_KM)
                if name == "plan":
                    row["max_haul_km"] = max(row["max_haul_km"], distance)
        banks.append(row)
    total = {key: sum(row[key] for row in banks) for key in banks[0] if key != "side"}
    total["max_haul_km"] = max(row["max_haul_km"] for row in banks)
    return [*banks, {"side": "全村", **total}]

def site_distances(data, site, max_haul, radius):
    """框位对外扩矩形判定，距离量到原边界，退让按未舍入值判定。"""
    lon, lat = site
    meters = math.pi * 6_371_000 / 180
    east = meters * math.cos(math.radians(lat))
    flood_clear, boundaries = True, []
    for z in data["flood_zone"].itertuples():
        west, right = (z.lon_min - lon) * east, (z.lon_max - lon) * east
        south, north = (z.lat_min - lat) * meters, (z.lat_max - lat) * meters
        dx, dy = max(0, west, -right), max(0, south, -north)
        flood_clear &= max(dx, dy) > 100
        boundaries.append(math.hypot(dx, dy) if dx or dy else min(-west, right, -south, north))
    setbacks = []
    for c in data["canal"].itertuples():
        x, y = (c.lon1 - lon) * east, (c.lat1 - lat) * meters
        vx, vy = (c.lon2 - c.lon1) * east, (c.lat2 - c.lat1) * meters
        t = max(0., min(1., -(x * vx + y * vy) / (vx * vx + vy * vy)))
        setbacks.append(math.hypot(x + t * vx, y + t * vy))
    places = [(str(v.name), 1000 * distance_km((v.lon, v.lat), site)) for v in data["village"].itertuples()]
    village = min(dist for _, dist in places)
    school = min((dist for name, dist in places if any(w in name for w in ("学校", "小学", "中学", "幼儿园", "学院", "大学"))), default=None)
    canal = min(setbacks)
    return dict(measured_flood_m=min(boundaries), measured_village_m=village, distance_to_school_m=school,
                distance_to_canal_m=canal, max_haul_km=max_haul,
                checks=[flood_clear, village >= 100, None if school is None else school >= 120, canal >= 50, max_haul <= radius])

def enrich_result(base, params, data):
    """固定算例与逐块复核分字段保存；报告和页面按同一套几何规则核验。"""
    existing = data["existing_site"].iloc[0]
    pilot_existing = (existing.lon, existing.lat) == (114.9777, 30.9461)
    site = (base["lon"], base["lat"])
    pilot_plan = site == (114.9824, 30.9459)
    bounds = data["flood_zone"][["lon_min", "lon_max", "lat_min", "lat_max"]].values.tolist()
    pilot_flood = pilot_plan and bounds == [[114.985, 114.995, 30.925, 30.935]]
    banks = bank_contributions(data, base, params["k"])
    total = banks[-1]
    distances = site_distances(data, site, total["max_haul_km"], params["radius_km"])
    saved = base["existing_ton_km"] - base["ton_km"]
    burn_before = total["yield_t"] * (1 - BASE_COLLECTION_RATE)
    burn_after = total["yield_t"] * (1 - PLAN_COLLECTION_RATE)
    return {
        **base, **distances, "diesel_save_L": round(saved * DIESEL_PER_TON_KM, 1), "co2_save_kg": round(saved * EMISSION_FACTOR_COMBINED, 1),
        "report_flood_m": base["distance_to_flood_m"] if pilot_flood else distances["measured_flood_m"],
        "pilot_flood_distance": pilot_flood,
        "existing_elevation_m": 31.3 if pilot_existing else None, "recommended_elevation_m": 41.7 if pilot_plan else None,
        "elevation_gain_m": 10.4 if pilot_existing and pilot_plan else None, "village_relief_m": 30,
        "total_t": total["yield_t"], "burn_before_t": burn_before, "burn_after_t": burn_after,
        "l2_save_t": (burn_before - burn_after) * BURN_CO2E_FACTOR / 1000, "bank_contributions": banks,
        "transport_cost_ton_km": total["plan_cost"], "participation_rate": total["plan_collected"] / total["yield_t"],
    }

def calculate_site(params: dict, data=None, on_step=None) -> dict:
    """保留固定选址算例；对本次输入补算依据，不执行候选点搜索。"""
    for step in (2, 3, 4):
        if on_step:
            on_step(step)
        time.sleep(.5)
    base = {"lat": 30.9459, "lon": 114.9824, "ton_km": 1501.5, "total_distance_km": 24.69,
            "distance_to_flood_m": 1230, "distance_to_village_m": 220, "existing_ton_km": 1714.7}
    return enrich_result(base, params, data if data is not None else example_data())

# 7 MAP ───────────────────────────────────────────────────────────────────────
@st.cache_data(show_spinner=False, persist="disk")
def leaflet_asset(ext, digest):
    """固定版本与指纹，只缓存公共地图库，不缓存上传表。"""
    for host in ("https://unpkg.com/leaflet@1.9.4/dist", "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist"):
        try:
            with urlopen(f"{host}/leaflet.{ext}", timeout=3) as response:
                raw = response.read(200_000)
            if b64encode(sha256(raw).digest()).decode() == digest:
                mime = "text/css" if ext == "css" else "text/javascript"
                return f"data:{mime};base64," + b64encode(raw).decode()
        except OSError:
            continue
    raise OSError("地图资源尚未缓存")

def configure_leaflet(view):
    for ext, digest in [("js", "20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo="), ("css", "p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=")]:
        try:
            asset = leaflet_asset(ext, digest)
        except OSError:
            asset = f"https://unpkg.com/leaflet@1.9.4/dist/leaflet.{ext}"
        setattr(view, f"default_{ext}", [("leaflet" if ext == "js" else "leaflet_css", asset)])

def map_text(value):
    """保护嵌入 Leaflet HTML 和 JavaScript 模板的上传文本。"""
    return escape(str(value)).translate({ord(c): f"&#{ord(c)};" for c in "\\`${}"})

def build_map(data, result, violated=False):
    from branca.element import Element, MacroElement
    from jinja2 import Template
    site = (result["lat"], result["lon"])
    view = folium.Map(location=[30.9460, 114.9820], zoom_start=13, tiles=None,
                      zoom_control=False, prefer_canvas=False)
    folium.TileLayer(tiles="OpenStreetMap", control=False).add_to(view)
    configure_leaflet(view)
    view.get_root().header.add_child(Element('<style>.leaflet-container{font:13px "Microsoft YaHei",sans-serif}.leaflet-control-layers label{font:13px/1.8 "Microsoft YaHei",sans-serif}.leaflet-control-layers input{accent-color:#1B6B4A}.leaflet-tooltip{font:12px/1.6 "Microsoft YaHei",sans-serif}.leaflet-control-attribution{font-size:10px}</style>'))
    # 图例和勾选控件共用符号。绘图窗格固定叠放顺序，反复切换图层仍可点选站点。
    panes = {}

    def layer(name, pane, z, style, show=True):
        folium.map.CustomPane(pane, z_index=z, pointer_events=True).add_to(view)
        swatch = f'<i style="display:inline-block;width:13px;height:8px;margin:0 6px;{style}"></i>'
        panes[pane] = folium.FeatureGroup(name=swatch + name, show=show).add_to(view)
        return panes[pane]

    flood = layer("东南侧沿河低洼区", "flood", 401, "border:1px dashed #C0392B;background:#F6E1DE")
    canals = layer("沟渠", "canal", 402, "height:0;border-top:3px solid #2C5F7C")
    fields = layer("农田地块", "farm", 403, "width:8px;border-radius:50%;background:#4CAF50")
    direct = layer("同侧运输", "direct", 404, "height:0;border-top:2px dashed #9E9E9E")
    detour = layer("穿渠绕行", "detour", 405, "height:0;border-top:2px dashed #E8630A")
    villages = layer("居民点与设施", "village", 406, "width:8px;border:1px solid #2C5F7C", False)
    existing = layer("现有收储站", "existing", 407, "width:8px;border-radius:50%;background:#1976D2")
    recommended = layer("推荐收储站", "recommended", 408, "width:8px;border-radius:50%;background:#D32F2F")
    for r in data["flood_zone"].itertuples(index=False):
        corners = [(r.lat_min, r.lon_min), (r.lat_min, r.lon_max),
                   (r.lat_max, r.lon_max), (r.lat_max, r.lon_min)]
        folium.Polygon(corners, color="#C0392B", weight=2, dash_array="6 4", fill=True,
                       fill_opacity=.12, pane="flood", tooltip="东南侧沿河低洼区").add_to(flood)
    for r in data["canal"].itertuples(index=False):
        folium.PolyLine([(r.lat1, r.lon1), (r.lat2, r.lon2)], color="#2C5F7C", weight=3,
                        pane="canal", tooltip=map_text(r.name)).add_to(canals)
    # 参数表以主渠为地块分侧依据；连线表达同侧/跨侧关系，不虚构桥位和路网。
    canal = data["canal"].iloc[0]
    dx, dy = canal.lon2 - canal.lon1, canal.lat2 - canal.lat1
    cross = dx * (site[0] - canal.lat1) - dy * (site[1] - canal.lon1)
    site_side = "渠北" if cross * (1 if dx >= 0 else -1) >= 0 else "渠南"
    for r in data["farmland"].itertuples(index=False):
        point = (r.lat, r.lon)
        label = f"{map_text(r.id)} | {r.yield_t:g}t | {map_text(r.side)}"
        folium.CircleMarker(point, radius=min(12, max(4, r.yield_t / 10)), color="#4CAF50",
                            weight=1, fill=True, fill_opacity=.65, pane="farm",
                            tooltip=label).add_to(fields)
        crosses = r.side != site_side
        folium.PolyLine([point, site], color="#E8630A" if crosses else "#9E9E9E", weight=2,
                        opacity=.8, dash_array="6 4", interactive=False,
                        pane="detour" if crosses else "direct").add_to(detour if crosses else direct)
    for r in data["village"].itertuples(index=False):
        folium.CircleMarker((r.lat, r.lon), radius=4, color="#2C5F7C", fill=True, fill_color="white",
                            fill_opacity=1, pane="village", tooltip=map_text(r.name)).add_to(villages)
    for r in data["existing_site"].itertuples(index=False):
        folium.CircleMarker((r.lat, r.lon), radius=7, color="white", weight=2, fill=True,
                            fill_color="#1976D2", fill_opacity=1, pane="existing",
                            tooltip=f"现有收储站 · {map_text(r.id)}").add_to(existing)
    if violated:
        ring = '<style>@keyframes sitepulse{to{transform:scale(1.9);opacity:0}}</style><i style="display:block;width:28px;height:28px;border:2px solid #C0392B;border-radius:50%;animation:sitepulse 1.6s ease-out infinite"></i>'
        icon = folium.DivIcon(html=ring, icon_size=(28, 28), icon_anchor=(14, 14), class_name="risk-ring")
        folium.Marker(site, icon=icon, interactive=False, pane="recommended").add_to(recommended)
    label = f"<b>推荐收储站</b><br>东经 {site[1]:.4f} · 北纬 {site[0]:.4f}"
    folium.CircleMarker(site, radius=8, color="white", weight=2, fill=True, fill_color="#D32F2F",
                        fill_opacity=1, pane="recommended", tooltip=folium.Tooltip(label, permanent=True,
                        direction="bottom", sticky=False, offset=(0, 9), style="background:white;color:#1A1A2E")).add_to(recommended)
    # Folium 0.14 的 path_options 会过滤 pane 和 interactive，需写回 Leaflet 选项。
    for pane, group in panes.items():
        for item in group._children.values():
            item.options["pane"] = pane
            if pane in ("direct", "detour"):
                item.options["interactive"] = False
    folium.LayerControl(position="topright", collapsed=False).add_to(view)
    controls = MacroElement()
    controls._template = Template("""{% macro script(this, kwargs) %}
    (function(map) {
      L.control.zoom({zoomInTitle:'放大地图',zoomOutTitle:'缩小地图'}).addTo(map);
      L.control.scale({imperial:false}).addTo(map);
      map.eachLayer(layer => { if (layer.options?.pane === 'farm' && layer.getTooltip?.()) layer.bindPopup(layer.getTooltip().getContent()); });
      const box = map.getContainer(), style = box.style;
      const refreshLabels = () => map.eachLayer(layer => layer.getTooltip?.()?.update());
      box.querySelectorAll('.leaflet-tooltip').forEach(el => new ResizeObserver(refreshLabels).observe(el));
      style.background = '#F5F7FA';
      style.backgroundImage = 'linear-gradient(#E0E6EC 1px,transparent 1px),linear-gradient(90deg,#E0E6EC 1px,transparent 1px)';
      style.backgroundSize = '48px 48px';
      const note = L.DomUtil.create('div'), status = L.control({position:'bottomleft'});
      note.setAttribute('role','status');
      note.style.cssText = 'display:none;padding:5px 9px;background:white;color:#5A6A7A;border:1px solid #E0E6EC;border-radius:4px;font-size:12px;pointer-events:none';
      note.textContent = '底图暂不可用，已显示参数表图层';
      status.onAdd = () => note; status.addTo(map);
      map.eachLayer(layer => {
        if (!(layer instanceof L.TileLayer)) return;
        let timer;
        function update() {
          const tiles = [...layer.getContainer().querySelectorAll('img.leaflet-tile')];
          const unavailable = tiles.some(t => t.dataset.failed) && !tiles.some(t => t.complete && t.naturalWidth);
          note.style.display = unavailable ? 'block' : 'none';
        }
        const schedule = () => { clearTimeout(timer); timer = setTimeout(update, 300); };
        layer.on('tileerror', e => { e.tile.dataset.failed = '1'; e.tile.style.visibility = 'hidden'; schedule(); });
        layer.on('tileload tileunload', schedule);
        const retry = () => layer.redraw();
        window.addEventListener('online', retry);
        map.on('unload', () => { clearTimeout(timer); window.removeEventListener('online', retry); });
      });
    })({{ this._parent.get_name() }});
    {% endmacro %}""")
    controls.add_to(view)
    return view

def empty_map(data):
    # 空状态采用无地理含义的等高线纹样，与实际地理底图分开。
    lines = []
    for x, y, step in [(-100, 620, 1), (1160, -120, -1)]:
        for level in range(19):
            scale = .40 + level * .10
            lines.append(f'<path vector-effect="non-scaling-stroke" transform="translate({x} {y}) scale({scale * step} {scale})" '
                         'd="M-210 -80C-174 -167 -82 -202 -1 -180S96 -149 137 -156S232 -145 218 -92'
                         'S124 -33 157 25S234 130 164 158S71 112 17 161S-82 235 -132 171S-245 3 -210 -80Z"/>')
    paper = ('<svg class="map-paper" viewBox="0 0 1120 600" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
             '<defs><pattern id="mesh" width="36" height="36" patternUnits="userSpaceOnUse"><path d="M36 0H0V36" fill="none" stroke="#dce5e3" stroke-width=".85"/>'
             '<path d="M16 18h4m-2-2v4" fill="none" stroke="#dce4e2" stroke-width=".6"/></pattern></defs>'
             '<rect width="1120" height="600" fill="url(#mesh)"/><g fill="none" stroke="#c4d3ce" opacity=".65" stroke-width=".8">'
             + ''.join(lines) + '</g></svg>')
    glyph = icon('<path d="m2 6 6-2.5 8 3 6-2v14l-6 2-8-3-6 2.5z" fill="#f7faf8"/><path d="M8 3.5v14m8-11v14" stroke-dasharray="1.5 1.5"/>'
                 '<path d="m4 12 3-2m3 .5 4 1.5m3-.4 3-1" stroke-width="1"/>', 60)
    loaded = data is not None
    title = "数据已就绪，等待测算" if loaded else "等待载入选址数据"
    note = (f'{len(data["farmland"])} 个地块 · {data["farmland"].yield_t.sum():g} 吨秸秆 · {len(data["village"])} 处居民点与公共设施'
            if loaded else "或点击侧边栏「加载示例数据」快速体验")
    prompt = "点击侧边栏「一键测算最优选址」查看推荐站点" if loaded else "上传参数表后点击「一键测算」开始选址分析"
    symbols = [("农田地块", "background:var(--farm)"), ("现有收储站", "background:var(--existing)"),
               ("推荐收储站", "background:var(--site)"), ("沟渠", "background:var(--secondary);width:14px;height:3px"),
               ("穿渠绕行", "width:16px;height:0;border-top:2px dashed var(--accent);background:none"),
               ("易涝区", "width:12px;height:9px;background:#C0392B1F;border:1px dashed var(--danger);border-radius:2px")]
    legend = ''.join(f'<span><i style="{style}"></i>{label}</span>' for label, style in symbols)
    markup(f'<div class="map-shell">{paper}<div class="map-canvas"><div class="map-ref">WGS84 地理坐标</div>'
           f'<div class="empty-message">{glyph}<b>{title}</b><p>{prompt}</p><small>{note}</small></div></div>'
           f'<div class="legend"><b>图例</b>{legend}</div></div>')

# 8 METRICS & CARBON
def render_metrics(result):
    r = result or {}
    delta = (1 - r["ton_km"] / r["existing_ton_km"]) * 100 if r else 0
    cards = [
        ("推荐坐标", f'{r["lat"]:.4f}', "°N", f'东经 {r["lon"]:.4f}°', "primary"),
        ("总吨公里", f'{r["ton_km"]:.1f}', "t·km", f'<span class="check-pass">▼ {delta:.1f}%</span> 较现有站', "secondary"),
        ("CO₂ 年减排", f'−{r["co2_save_kg"]:.1f}', "kg/年", f'年节省柴油 {r["diesel_save_L"]:.1f} L', "success"),
        ("最近居民点距离", f'{r["distance_to_village_m"]:.0f}', "m", f'距易涝区 {r["distance_to_flood_m"]:.0f} m', "secondary"),
    ] if r else [(name, "—", "", "待测算", "line") for name in ("推荐坐标", "总吨公里", "CO₂ 年减排", "最近居民点距离")]
    tiles = []
    for title, value, unit, detail, color in cards:
        style = "saving" if color == "success" else ""
        tiles.append(f'<article class="decision-card" style="--stripe:var(--{color})"><h3>{title}</h3>'
                     f'<strong class="{style}">{value}</strong><small class="unit">{unit}</small><br><small>{detail}</small></article>')
    st.markdown('<div class="decision-metrics">' + "".join(tiles) + '</div>', unsafe_allow_html=True)

def carbon_panel(result):
    bars = []
    base = result["existing_ton_km"] * EMISSION_FACTOR_COMBINED if result else 0
    for name, key, color in (("现有收储站", "existing_ton_km", "#a8b4bc"), ("推荐收储站", "ton_km", "var(--primary)")):
        emission = result[key] * EMISSION_FACTOR_COMBINED if result else 0
        width = 100 * emission / base if base else 0
        label = f'{emission:.1f} kg' if result else '—'
        bars.append(f'<div class="carbon-row"><span>{name}</span><div class="carbon-track"><i style="width:{width:.2f}%;background:{color}"></i></div><b>{label}</b></div>')
    scenario = (f'焚烧量由 {result["burn_before_t"]:.1f} t 降至 {result["burn_after_t"]:.1f} t，'
                f'潜在减排 <b class="check-pass">{result["l2_save_t"]:.2f} t CO₂e/年</b>' if result else "测算后显示潜在减排量")
    return ('<article class="evidence-card"><h2>碳账分层</h2><h3><span class="level-tag">L1</span>运输环节</h3>'
            '<p>年柴油 CO₂ 排放量 = 吨公里 × 0.045 L/(t·km) × 2.63 kg/L</p>' + ''.join(bars) +
            '<hr><h3><span class="level-tag">L2</span>避免露天焚烧</h3>'
            f'<p>假设离田率由 60% 提升至 80%，{scenario}。</p>'
            f'<small>焚烧的生物源 CO₂ 不计入净排放。每吨干秸秆仅计 CH₄（{EF_CH4:g} × {GWP_CH4}）与 N₂O（{EF_N2O:g} × {GWP_N2O}），'
            f'合计 {BURN_CO2E_FACTOR:.2f} kg CO₂e。情景假设待试点标定。</small></article>')

def render_joint(result):
    markup('<div class="metrics-heading"><h2>联合判定指标</h2><small>按本次地块逐块复核</small></div>')
    banks = result["bank_contributions"] if result else []
    total = banks[-1] if banks else None
    cost = f'{total["plan_cost"]:,.1f}' if total else "—"
    rate = f'{result["participation_rate"]:.1%}' if total else "—"
    old_cost = f'现有站 {total["old_cost"]:,.1f} t·km' if total else "待测算"
    old_rate = f'现有站 {total["old_collected"] / total["yield_t"]:.1%}' if total else "待测算"
    markup(f'<div class="joint-grid"><article class="decision-card"><h3>运输成本 · 推荐站</h3><strong>{cost}</strong>'
           f'<small class="unit">t·km</small><br><small>{old_cost} ｜ F = Σ 产量 × 折算运距</small></article>'
           f'<article class="decision-card" style="--stripe:var(--secondary)"><h3>预计参与率 · 推荐站</h3><strong>{rate}</strong>'
           f'<br><small>{old_rate} ｜ 按各地块产量加权</small></article></div>')
    rows = []
    for row in banks:
        tons = row["yield_t"]
        saving = row["old_cost"] - row["plan_cost"]
        part = f'{row["plan_collected"] / tons:.1%}' if tons else "—"
        rows.append(f'<tr><td>{row["side"]}</td><td>{row["count"]}</td><td>{tons:g}</td>'
                    f'<td>{row["old_cost"]:.1f}</td><td>{row["plan_cost"]:.1f}</td><td>{saving:+.1f}</td>'
                    f'<td>{saving * EMISSION_FACTOR_COMBINED:+.1f}</td><td>{part}</td></tr>')
    if not rows:
        rows.append('<tr><td colspan="8">测算后显示渠北、渠南及全村汇总。</td></tr>')
    markup('<article class="evidence-card bank-table"><h3>渠北 / 渠南真实贡献对比</h3>'
           '<table><thead><tr><th>登记渠位</th><th>地块数</th><th>产量（t）</th><th>现有站（t·km）</th>'
           '<th>推荐站（t·km）</th><th>节省（t·km）</th><th>L1 减排（kg CO₂）</th><th>预计参与率</th></tr></thead>'
           '<tbody>' + ''.join(rows) + '</tbody></table><small>按登记渠位汇总。折算运距 d′ 取球面距离，连线与渠段相交时乘 k。'
           '正值表示节省，负值表示增加。每块预计参与率 r(d′) = 0.95 × exp(−d′ / 4 km)，待试点标定。'
           '全村合计按未舍入值计算。上方四项决策指标沿用固定算例，此表按输入坐标计算。</small></article>')

def render_scenarios(result):
    left, right = st.columns(2)
    with left.expander("离田率情景对照表", expanded=False):
        before, after, saved = ("—", "—", "—") if result is None else (
            f'{result["burn_before_t"]:.1f}', f'{result["burn_after_t"]:.1f}', f'{result["l2_save_t"]:.2f}')
        markup('<table class="analysis-table"><thead><tr><th>情景</th><th>离田率</th><th>年焚烧量（t）</th>'
               '<th>较现状减排（t CO₂e/年）</th></tr></thead><tbody>'
               f'<tr><td>现状</td><td>{BASE_COLLECTION_RATE:.0%}</td><td>{before}</td><td>基线</td></tr>'
               f'<tr><td>方案</td><td>{PLAN_COLLECTION_RATE:.0%}</td><td>{after}</td><td>{saved}</td></tr></tbody></table>')
        st.caption("两档离田率为情景假设。焚烧量 = 总产量 ×（1 − 离田率）；减排仅计 CH₄ 和 N₂O 当量。")
    with right.expander("年减排量与实施成本四象限图", expanded=False):
        markup('<table class="analysis-table matrix"><thead><tr><th>年减排量</th><th>低实施成本</th><th>高实施成本</th>'
               '</tr></thead><tbody><tr><th>高</th><td><strong>A 优先实施</strong><small>选址优化</small></td>'
               '<td><strong>B 规划实施</strong><small>压块站及配套投资</small></td></tr><tr><th>低</th>'
               '<td><strong>C 顺手做</strong><small>运输路径与系数标定</small></td>'
               '<td><strong>D 暂缓</strong><small>自建遥感识别地块</small></td></tr></tbody></table>')
        st.caption("项目展示材料第 10 页的定性实施顺序。实际投资与年减排量须经试点核算。")

# 9 CONSTRAINT TABLE
def constraint_rows(result, params):
    limits = [("易涝区避让", "外扩 100 m 取框外"), ("居民点距离", "≥ 100 m"), ("学校距离", "≥ 120 m"),
              ("沟渠退让", "≥ 50 m"), ("服务半径", f'≤ {params["radius_km"]:g} km')]
    if not result:
        return [(name, limit, "—", None) for name, limit in limits]
    outside = "框外" if result["checks"][0] else "框内"
    school = result["distance_to_school_m"]
    values = [f'{outside}（距边界 {result["report_flood_m"]:.0f}m）', f'{result["measured_village_m"]:.0f} m',
              "缺少学校记录" if school is None else f'{school:.0f} m', f'{result["distance_to_canal_m"]:.0f} m',
              f'{result["max_haul_km"]:.2f} km']
    return [(name, limit, value, ok) for (name, limit), value, ok in zip(limits, values, result["checks"])]

def render_evidence(result, params):
    lines = []
    for name, limit, value, ok in constraint_rows(result, params):
        state = ("待核验" if result else "待测算") if ok is None else ('<b class="check-pass">满足</b>' if ok else '<b class="check-fail">不满足</b>')
        lines.append(f'<tr><td>{name}</td><td>{limit}</td><td>{value}</td><td>{state}</td></tr>')
    flood_note = (f'试点边界距离沿用算例，本次坐标估距 {result["measured_flood_m"]:.0f} m。'
                  if result and result["pilot_flood_distance"] else "")
    table = ('<article class="evidence-card"><h2>约束校验明细</h2><p>以最远地块到推荐站的折算运距校验服务半径。</p>'
             '<table><thead><tr><th>规则</th><th>阈值</th><th>坐标估距</th><th>判定</th></tr></thead><tbody>' + ''.join(lines) +
             '</tbody></table><small>' + flood_note + '东南侧沿河低洼区名称沿用参数表“西南沿河低洼区”，方位以坐标为准。</small></article>')
    st.markdown('<div class="evidence-grid">' + carbon_panel(result) + table + '</div>', unsafe_allow_html=True)
    if result:
        def elevation(key, signed=False):
            value = result[key]
            return "待实测" if value is None else format(value, "+.1f" if signed else ".1f") + " m"
        markup('<div class="data-band"><b>试点高程参考</b>'
               f'<span>现有站 {elevation("existing_elevation_m")}</span><span>推荐站 {elevation("recommended_elevation_m")}</span>'
               f'<span>两站高差 {elevation("elevation_gain_m", True)}</span><span>全村地势高差约 {result["village_relief_m"]} m</span></div>')

# 10 FOOTER
def render_footer():
    markup(f'<footer class="foot"><b>数据来源</b>{SOURCE}<br><b>使用边界</b>'
           'C级示例数据，坐标误差约 ±100 m，产量误差约 ±40%。选址接口返回占位假数据，示例假数据，仅演示。'
           '实际桥涵、油耗与离田率待标定，建设决策须结合现场踏勘。</footer>')

def main():
    st.set_page_config(page_title="秸路通 · 收储站选址决策", layout="wide", initial_sidebar_state="auto")
    initialize()
    markup("<style>" + CSS + "</style>")
    render_header()
    s = st.session_state
    flow = st.empty()
    if s.result is not None and "bank_contributions" not in s.result:
        s.result = enrich_result(s.result, s.used_params, s.data)
        s.risk = False in s.result["checks"]
        s.map_view = build_map(s.data, s.result, violated=s.risk).get_root().render()
    show_steps(flow, 1 if s.is_calculating else 6 if s.result else int(s.data is not None))
    render_sidebar()
    if s.is_calculating:
        candidates = (6000 // s.params["grid_step_m"] + 1) ** 2
        markup(f'<div class="loading" role="status">正在执行网格搜索（{candidates} 候选点）…<br>'
               '<small>固定算例 · 示例假数据，仅演示</small></div>')
        try:
            params = s.params.copy()
            result = calculate_site(params, s.data, lambda step: show_steps(flow, step))
            show_steps(flow, 5)
            risk = False in result["checks"]
            view = build_map(s.data, result, violated=risk).get_root().render()
            s.update(result=result, used_params=params, map_view=view, risk=risk, just_finished=True)
        finally:
            s.is_calculating = False
        st.rerun()
    dirty = s.result is not None and s.params != s.used_params
    status = "待载入数据" if s.data is None else "待测算"
    if s.result:
        status = "存在未满足约束" if s.risk else "有约束待核验" if None in s.result["checks"] else "坐标校验通过"
    symbol = icon('<path d="m2 6 6-2 8 3 6-2v14l-6 2-8-3-6 2zm6-2v14m8-11v14"/>', 22)
    state_class = "risk" if s.result and s.risk else "ready" if s.data is not None else ""
    markup(f'<div class="map-heading"><div class="section-heading">{symbol}<h2>选址决策地图</h2></div>'
           f'<span class="map-status {state_class}"><i></i>{status}</span></div>')
    notice = st.empty()  # 固定地图在页面中的位置，调参提示不会移动或重建地图组件。
    if dirty:
        notice.markdown('<div class="note" role="status">参数已变更，请重新计算。当前展示上次测算结果。</div>', unsafe_allow_html=True)
    if s.result:
        getattr(st, "iframe", embed_html)(s.map_view, height=600)
        st.caption("WGS84 · 虚线表示地块与收储站的运输关系，实际道路及过渠桥位待核实。")
    else:
        empty_map(s.data)
    markup('<div class="metrics-heading"><h2>决策指标</h2><small>占位假数据 · 仅演示</small></div>')
    render_metrics(s.result)
    render_joint(s.result)
    render_evidence(s.result, s.used_params or s.params)
    render_scenarios(s.result)
    render_footer()


if __name__ == "__main__":
    main()
