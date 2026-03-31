"""单门课（强化学习）常量；多课时可改为读取环境变量。"""

import os

COURSE_ID = os.getenv("COURSE_ID", "rl")

# 教师上传资料类型（其它类型预留，接口返回 501）
MATERIAL_KIND_PDF_BOOK = "pdf_book"
MATERIAL_KIND_PDF_SLIDES = "pdf_slides"

SUPPORTED_MATERIAL_KINDS = frozenset({MATERIAL_KIND_PDF_BOOK, MATERIAL_KIND_PDF_SLIDES})

MATERIAL_KIND_LABELS = {
    MATERIAL_KIND_PDF_BOOK: "教材 PDF",
    MATERIAL_KIND_PDF_SLIDES: "课件 PDF",
}
