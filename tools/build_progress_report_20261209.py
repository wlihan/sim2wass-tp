"""Build the 2026-12-09 progress report (Markdown + Word)."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"
MD_PATH = REPORTS / "船载视觉波浪周期估计_进展汇报_20261209.md"
DOCX_PATH = REPORTS / "船载视觉波浪周期估计_进展汇报_20261209.docx"

TITLE = "船载单目视觉估计波浪峰值周期"
SUBTITLE = "仿真阶段进展与 Gate 3 验收结果"
META = "组会汇报 · 2026-12-09"

BLOCKS = [
    ("callout", "一句话结论", (
        "仿真数据链已经能稳定批量生成带真值的船载视频；视觉为主、IMU 为辅的模型"
        "在 3–10 秒核心区平均误差约 0.77 秒，R² 约 0.80。这个结果已经接近可用，"
        "但还没有达到最初 0.5 秒 / 10% 的验收线。"
    )),
    ("h1", "1. 研究目标：让无人船自己看懂浪有多“慢”"),
    ("p", (
        "小型无人船只用一台普通相机拍摄海面，估计当前海况的主波周期 Tp。"
        "Tp 可以理解为相邻大浪之间的时间间隔，单位是秒。比如 Tp=8 秒，"
        "就是主要的大浪大约每 8 秒来一次。"
    )),
    ("p", (
        "这件事不容易，因为船在动、相机在晃，长波在画面里占得很大但变化很慢。"
        "模型必须把船自身的上下起伏、左右摇晃，和真实海面的运动分开。"
        "现阶段全部在仿真里做，真实船载数据放到后面。"
    )),
    ("h1", "2. 目前做了什么"),
    ("h2", "2.1 仿真平台"),
    ("bullets", [
        "每次生成 90 秒、1920×1080、2 帧/秒的船载单目视频，共 180 帧。",
        "同一段仿真里记录 49 个固定浮标的水面高度，作为波浪真值；同时记录船上的原生 IMU、姿态、航向和速度。",
        "已有 114 个开发组用于训练和调参；这次新生成 50 个完全独立的 Gate 3 组，使用新 seed 37001–37050。",
        "Gate 3 的 50 组里，46 组落在核心 3–10 秒，18 组是 8–10 秒核心长周期，4 组是 11 秒扩展压力样本。",
        "新数据来自独立的干净仿真构建，构建版本和参数固定。",
    ]),
    ("h2", "2.2 模型"),
    ("p", (
        "模型由两路信息组成。视觉是主路：从 90 秒视频里提取 6×6 网格的亮度、"
        "纹理和时序变化，并做姿态稳定，减少相机自身晃动带来的干扰。IMU 是辅路："
        "提供船体垂荡和加速度谱，帮助模型判断船是在真实起伏，还是只是相机在动。"
    )),
    ("p", (
        "两路特征合起来是 614 维，送进一个带正则化的线性回归模型（ridge，λ=30）。"
        "这不是深度神经网络。选择简单模型，是因为目前独立波浪组只有一百多个，"
        "复杂模型的收益不稳定。"
    )),
    ("h2", "2.3 真值和评估"),
    ("p", (
        "当前主真值用“设定谱峰”tp_cmd，也就是仿真时要求生成的主波周期。"
        "浮标直接测出来的 90 秒峰值 tp_buoy 也保留，但它本身有 1–1.6 秒的随机波动，"
        "不能拿来卡 0.5 秒的验收线。"
    )),
    ("p", (
        "评估按完整波浪组划分，同一个海况的不同船速、航向不会同时出现在训练和测试里。"
        "指标包括平均绝对误差 MAE、平均偏差 Bias、决定系数 R²，以及误差不超过 0.5 秒"
        "和 10% 的比例。核心域是 3–10 秒，11 秒单独作为扩展压力测试。"
    )),
    ("h1", "3. 当前精度"),
    ("p", "Gate 3 使用 50 个全新组，模型在测试前已经冻结，没有在这批数据上调参。"),
    ("table", ["设计 Tp", "组数", "平均绝对误差", "直观解释"], [
        ["3–4 秒", "4", "0.50 秒", "比较准"],
        ["4–5 秒", "6", "0.82 秒", "有一个样本严重跑偏"],
        ["5–6 秒", "6", "0.32 秒", "很准"],
        ["6–7 秒", "6", "0.52 秒", "比较准"],
        ["7–8 秒", "6", "0.74 秒", "一般"],
        ["8–9 秒", "5", "0.79 秒", "一般"],
        ["9–10 秒", "7", "1.07 秒", "偏差明显"],
        ["10 秒左右", "6", "1.28 秒", "偏差较大"],
        ["11 秒", "4", "2.07 秒", "明显低估"],
    ]),
    ("table", ["指标", "核心 3–10 秒", "核心 8–10 秒", "全部 50 组"], [
        ["MAE（平均绝对误差）", "0.771 秒", "1.061 秒", "0.875 秒"],
        ["MAPE（平均相对误差）", "12.0%", "11.6%", "12.5%"],
        ["Bias（平均偏差）", "−0.266 秒", "−0.544 秒", "−0.411 秒"],
        ["R²（趋势拟合）", "0.804", "样本少，不稳定", "0.788"],
        ["误差 ≤0.5 秒", "45.7%", "27.8%", "42.0%"],
        ["误差 ≤10%", "52.2%", "44.4%", "48.0%"],
    ]),
    ("p", (
        "和最初目标对照：最初目标是 0.5 秒、10% 相对误差和 R²0.80。"
        "R² 已经达到 0.80 左右，但 MAE 0.77 秒和 MAPE 12% 还没有达标；"
        "只有约一半的样本进入 0.5 秒或 10% 的范围。"
    )),
    ("h1", "4. 关键发现"),
    ("bullets", [
        "90 秒窗口明显好于 30 秒窗口。25 秒部署分支在长周期上会退化 0.4–0.7 秒，不能直接沿用 90 秒的结论。",
        "视觉为主、IMU 为辅比纯视觉稳定。此前的两个外部批上，融合把 native 总体误差从约 1.01 秒降到 0.83 秒，把 tpval20 从约 1.26 秒降到 1.13 秒。",
        "理想浮标自由水面 heave 可以稳定覆盖长波，但船体自身的 heave 会被船体响应特性滤波，Tp=10 时峰值可能只剩 4.5–7.5 秒。这说明“船体传感器”不能替代自由水面测量。",
        "完整 90 秒世界固定稳定不可行：船在 0.5 m/s 下 90 秒走 45 米，前后帧的公共地面只剩首帧的约 2%。现在用的是姿态稳定，保留随船平移。",
        "Gate 3 的两个主要失败点：一是 g06 这种视觉离群样本，IMU 给出 4.29 秒而模型猜成 1.70 秒；二是 9–11 秒系统性低估。",
        "开发集里 Tp=10 的组数是 0，Tp=11 只有 4 组。长周期训练覆盖不足，是 9–11 秒压缩的直接原因之一。",
    ]),
    ("h1", "5. 目前结论"),
    ("bullets", [
        "仿真平台：已经成熟，能批量生成带视频、浮标真值、原生 IMU 和姿态的完整数据。",
        "算法原型：核心 3–10 秒已经接近可用，5–8 秒段表现最好；但还没有通过最终验收。",
        "Gate 2：在旧的两个外部批上，核心域已经通过初步验收。",
        "Gate 3：覆盖达标（50 组、18 个核心长周期组），但核心 MAE 0.771 > 0.70、8–10 秒 1.061 > 1.00，属于窄幅失败。",
        "这批 50 组已经作为最终测试集使用，不能在上面继续调参；下一步必须做新模型，再用全新的 Gate 4 数据考试。",
    ]),
    ("h1", "6. 下一步计划"),
    ("bullets", [
        "v2 模型：视觉和 IMU 分开预测，出现分歧时加保护，专门修复 g06 这类“视觉看走眼”的样本。",
        "补 Tp=10/11 的定向训练组，使用新 seed，不能复用 Gate 3 的 50 组。",
        "用全新的 Gate 4 批次验收，阈值保持不变：核心 MAE ≤0.70 秒、8–10 秒 ≤1.00 秒、R² ≥0.65。",
        "真实数据迁移不着急；等仿真 v2 稳定后，再按格式、标定、时间对齐、特征分布四步做审计。",
        "当前主要风险：长周期几何/船体响应限制、长周期训练覆盖不足、数据盘剩余空间约 21 GB。",
    ]),
    ("h1", "7. 三分钟口头汇报提纲"),
    ("timeline", [
        ("0:00–0:30", "目标：无人船用一台相机估计主波周期 Tp；Tp 就是相邻大浪的时间间隔。"),
        ("0:30–1:10", "做了什么：90 秒船载视频 + 49 浮标真值 + 原生 IMU；视觉为主、IMU 为辅，614 维 ridge 模型。"),
        ("1:10–2:10", "结果：核心 3–10 秒平均误差 0.77 秒，R²0.80；5–8 秒最好，9–11 秒明显变差；最初 0.5 秒/10% 还没达到。"),
        ("2:10–2:40", "为什么：长周期训练覆盖不足、船体 heave 被 RAO 滤波、个别视觉离群样本没有被融合保护；Gate 3 窄幅失败。"),
        ("2:40–3:00", "下一步：v2 做视觉/IMU 分歧门控，补 Tp=10/11 数据，再用全新 Gate 4 验收；真实数据后移。"),
    ]),
    ("h1", "8. 听众可能追问"),
    ("faq", [
        ("0.77 秒算好吗？",
         "对 5–8 秒的波浪，大约是 10% 左右，已经能用；但离 0.5 秒的最终目标还差一截。"),
        ("为什么不用浮标真值直接验收？",
         "90 秒浮标峰值本身有 1–1.6 秒随机波动，拿它卡 0.5 秒永远过不了。主真值改成设定谱峰，浮标值保留作噪声参照。"),
        ("为什么视觉为主还要用 IMU？",
         "相机能看纹理，但分不清是浪在动还是船在动。IMU 提供船体运动，是辅助信息，不抢视觉的主线。"),
        ("为什么 Gate 3 失败？",
         "覆盖是够的，差在指标：核心误差 0.771 对 0.70，长周期 1.061 对 1.00。主要是一个视觉离群样本和 9–11 秒压缩。"),
        ("为什么不上深度学习？",
         "目前只有一百多个独立波浪组，复杂模型容易过拟合。先把数据覆盖和物理限制搞清楚，再考虑更复杂的模型。"),
        ("11 秒为什么差？",
         "7.5 米高、20° 俯角的相机对 11 秒长波的空间孔径不够；船体 heave 又被 RAO 滤波；训练样本也只有 4 组。"),
    ]),
    ("h1", "9. 术语小抄"),
    ("glossary", [
        ("Tp（峰值周期）", "最主要那一类波浪的周期，单位秒；相邻大浪的时间间隔。"),
        ("Hs（有效波高）", "海况“浪有多大”的常用指标，不是当前主任务。"),
        ("单目视觉", "只用一台普通相机，不用双目立体。"),
        ("IMU", "惯性测量单元，船上的加速度计和陀螺仪，测船体运动。"),
        ("heave（垂荡）", "船身上下起伏的运动。"),
        ("RAO", "船对波浪的跟随比例；船不会 1:1 照抄水面，长波时尤其明显。"),
        ("谱 / PSD", "把波浪能量按周期拆开看，能量最高处就是主周期。"),
        ("Welch / 90 秒窗口", "用一段 90 秒数据估计波浪谱；窗口越长，长周期分辨越清楚。"),
        ("seed / group", "seed 是随机种子；group 是一个独立海况。同一组不能同时出现在训练和测试。"),
        ("ridge", "带正则化的线性回归，不是深度神经网络；λ 是约束强度。"),
        ("MAE", "平均绝对误差，直接回答“平均猜错几秒”。"),
        ("Bias", "平均有符号误差；负数表示整体偏低。"),
        ("RMSE", "对大误差更敏感的误差指标。"),
        ("R²", "趋势拟合分数，1 是完美，0 是跟猜平均值差不多。"),
        ("MAPE", "平均相对误差，用百分比表示。"),
        ("Gate 1/2/3/4", "分阶段考试；Gate 3 是全新独立数据验收，Gate 4 是下一轮新模型的新数据验收。"),
        ("core / extended", "核心 3–10 秒是主战场；10–12 秒是扩展压力区。"),
        ("tp_cmd / tp_buoy", "设定谱峰 / 90 秒浮标实测峰值；前者是主真值，后者是噪声参照。"),
    ]),
    ("h1", "10. 技术附录（给需要细节的人）"),
    ("bullets", [
        "冻结模型：tp_core_visual_imu_20261208，614 维，ridge λ=30，训练集 114 个开发组。",
        "Gate 3：50 组，核心 46 组、核心 8–10 秒 18 组、扩展 11 秒 4 组；全程未在测试集上调参。",
        "核心 3–10 秒：MAE 0.771 秒，95% CI 0.605–0.961；Bias −0.266 秒；R²0.804。",
        "核心 8–10 秒：MAE 1.061 秒，95% CI 0.775–1.378；Bias −0.544 秒。",
        "关键文件：reports/tp_gate3_20261208.md、reports/tp_gate3_20261208_failure_analysis.md、reports/tp_core_freeze_20261208.md。",
    ]),
]


def _set_cell_shading(cell, color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), color)
    tc_pr.append(shd)


def _set_run_font(run, name: str = "Microsoft YaHei", size=None, bold=None, color=None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = RGBColor(*color)


def _style_document(doc: Document) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = "Microsoft YaHei"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    normal.font.size = Pt(10.5)
    normal.paragraph_format.line_spacing = 1.25
    normal.paragraph_format.space_after = Pt(4)
    for name, size, color in (
        ("Title", 22, (0x1F, 0x3A, 0x5F)),
        ("Heading 1", 15, (0x1F, 0x4E, 0x79)),
        ("Heading 2", 12.5, (0x2E, 0x5C, 0x8A)),
    ):
        style = doc.styles[name]
        style.font.name = "Microsoft YaHei"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor(*color)


def _add_table(doc: Document, headers, rows) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for index, text in enumerate(headers):
        cell = table.rows[0].cells[index]
        cell.text = ""
        run = cell.paragraphs[0].add_run(text)
        _set_run_font(run, size=9, bold=True, color=(0xFF, 0xFF, 0xFF))
        _set_cell_shading(cell, "1F4E79")
    for row_index, values in enumerate(rows):
        cells = table.add_row().cells
        for index, text in enumerate(values):
            cells[index].text = ""
            run = cells[index].paragraphs[0].add_run(str(text))
            _set_run_font(run, size=9)
            if row_index % 2 == 1:
                _set_cell_shading(cells[index], "F2F5F9")
    doc.add_paragraph()


def build_docx() -> None:
    doc = Document()
    _style_document(doc)
    section = doc.sections[0]
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.2)

    title = doc.add_paragraph(style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run = title.add_run(TITLE)
    _set_run_font(run, size=22, bold=True, color=(0x1F, 0x3A, 0x5F))
    subtitle = doc.add_paragraph()
    run = subtitle.add_run(SUBTITLE)
    _set_run_font(run, size=12.5, color=(0x59, 0x59, 0x59))
    meta = doc.add_paragraph()
    run = meta.add_run(META)
    _set_run_font(run, size=9.5, color=(0x7F, 0x7F, 0x7F))
    doc.add_paragraph()

    for kind, *payload in BLOCKS:
        if kind == "callout":
            heading, text = payload
            table = doc.add_table(rows=1, cols=1)
            table.alignment = WD_TABLE_ALIGNMENT.CENTER
            cell = table.cell(0, 0)
            _set_cell_shading(cell, "E8F0F8")
            cell.text = ""
            title_run = cell.paragraphs[0].add_run(f"{heading}\n")
            _set_run_font(title_run, size=10, bold=True, color=(0x1F, 0x4E, 0x79))
            body_run = cell.paragraphs[0].add_run(text)
            _set_run_font(body_run, size=10.5)
            doc.add_paragraph()
        elif kind == "h1":
            doc.add_heading(payload[0], level=1)
        elif kind == "h2":
            doc.add_heading(payload[0], level=2)
        elif kind == "p":
            paragraph = doc.add_paragraph(payload[0])
            paragraph.paragraph_format.first_line_indent = Cm(0.0)
        elif kind == "bullets":
            for item in payload[0]:
                doc.add_paragraph(item, style="List Bullet")
        elif kind == "table":
            _add_table(doc, payload[0], payload[1])
        elif kind == "timeline":
            for when, what in payload[0]:
                paragraph = doc.add_paragraph(style="List Bullet")
                run = paragraph.add_run(f"{when}  ")
                _set_run_font(run, size=10.5, bold=True, color=(0x1F, 0x4E, 0x79))
                run = paragraph.add_run(what)
                _set_run_font(run, size=10.5)
        elif kind == "faq":
            for question, answer in payload[0]:
                paragraph = doc.add_paragraph()
                run = paragraph.add_run(question)
                _set_run_font(run, size=10.5, bold=True)
                paragraph = doc.add_paragraph(answer)
                paragraph.paragraph_format.left_indent = Cm(0.5)
        elif kind == "glossary":
            _add_table(doc, ["术语", "通俗解释"], payload[0])

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = footer.add_run("sim2wass · 仿真阶段进展 · 2026-12-09")
    _set_run_font(run, size=8, color=(0x8C, 0x8C, 0x8C))

    DOCX_PATH.parent.mkdir(parents=True, exist_ok=True)
    doc.save(DOCX_PATH)


def build_markdown() -> None:
    lines = [f"# {TITLE}", "", f"**{SUBTITLE}**", "", META, ""]
    for kind, *payload in BLOCKS:
        if kind == "callout":
            lines += [f"> **{payload[0]}**", f"> {payload[1]}", ""]
        elif kind == "h1":
            lines += [f"## {payload[0]}", ""]
        elif kind == "h2":
            lines += [f"### {payload[0]}", ""]
        elif kind == "p":
            lines += [payload[0], ""]
        elif kind == "bullets":
            lines += [f"- {item}" for item in payload[0]] + [""]
        elif kind == "table":
            headers, rows = payload
            lines.append("| " + " | ".join(headers) + " |")
            lines.append("|" + "|".join(["---"] * len(headers)) + "|")
            lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in rows]
            lines.append("")
        elif kind == "timeline":
            lines += [f"- **{when}** {what}" for when, what in payload[0]] + [""]
        elif kind == "faq":
            for question, answer in payload[0]:
                lines += [f"**{question}**", "", answer, ""]
        elif kind == "glossary":
            lines.append("| 术语 | 通俗解释 |")
            lines.append("|---|---|")
            lines += [f"| {term} | {explanation} |" for term, explanation in payload[0]]
            lines.append("")
    MD_PATH.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    build_docx()
    build_markdown()
    print(DOCX_PATH)
    print(MD_PATH)
