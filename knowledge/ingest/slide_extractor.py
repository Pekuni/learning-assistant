"""Extract per-slide text and images from PPTX files.

Text extraction uses python-pptx (pure Python, always available).
Image export supports two backends:
  1. comtypes + PowerPoint COM (Windows only, highest fidelity)
  2. pdf2image + Poppler (cross-platform, requires Poppler binaries)
If neither is available, text is still extracted but images are skipped.
"""

import json
import logging
import warnings
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def _extract_text_from_pptx(pptx_path: Path) -> List[Dict[str, Any]]:
    """Extract title, body text, and speaker notes from each slide."""
    from pptx import Presentation
    from pptx.util import Inches  # noqa: F401

    prs = Presentation(str(pptx_path))
    slides_data: List[Dict[str, Any]] = []

    for idx, slide in enumerate(prs.slides, start=1):
        title = ""
        body_parts: List[str] = []

        for shape in slide.shapes:
            if shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if not text:
                    continue
                if shape.shape_id == slide.shapes.title.shape_id if slide.shapes.title else False:
                    title = text
                else:
                    body_parts.append(text)

        if not title and slide.shapes.title and slide.shapes.title.has_text_frame:
            title = slide.shapes.title.text_frame.text.strip()

        notes = ""
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()

        slides_data.append({
            "slide_number": idx,
            "title": title,
            "body_text": "\n".join(body_parts),
            "notes": notes,
        })

    return slides_data


def _export_images_comtypes(pptx_path: Path, output_dir: Path, width: int = 1280) -> bool:
    """Export slide images via PowerPoint COM automation (Windows only)."""
    try:
        import comtypes.client  # type: ignore
    except ImportError:
        return False

    try:
        powerpoint = comtypes.client.CreateObject("PowerPoint.Application")
        powerpoint.Visible = 1
        prs = powerpoint.Presentations.Open(
            str(pptx_path.resolve()), ReadOnly=True, WithWindow=False
        )
        for i, slide in enumerate(prs.Slides, start=1):
            img_path = output_dir / f"slide_{i:03d}.png"
            slide.Export(str(img_path), "PNG", width)
        prs.Close()
        return True
    except Exception as e:
        logger.warning("comtypes PowerPoint export failed: %s", e)
        return False


def _export_images_pdf2image(pptx_path: Path, output_dir: Path, dpi: int = 150) -> bool:
    """Convert PPTX to PDF (via LibreOffice), then PDF to images via pdf2image."""
    import subprocess
    import sys

    try:
        from pdf2image import convert_from_path
    except ImportError:
        return False

    pdf_path = output_dir / (pptx_path.stem + ".pdf")

    if not pdf_path.exists():
        try:
            result = subprocess.run(
                ["soffice", "--headless", "--convert-to", "pdf",
                 "--outdir", str(output_dir), str(pptx_path)],
                capture_output=True, text=True, timeout=120,
                shell=(sys.platform == "win32"),
            )
            if result.returncode != 0 or not pdf_path.exists():
                logger.warning("LibreOffice PDF conversion failed: %s", result.stderr[:200])
                return False
        except (FileNotFoundError, subprocess.TimeoutExpired) as e:
            logger.warning("LibreOffice not available or timed out: %s", e)
            return False

    try:
        images = convert_from_path(str(pdf_path), dpi=dpi)
        for i, img in enumerate(images, start=1):
            img.save(str(output_dir / f"slide_{i:03d}.png"), "PNG")
        return True
    except Exception as e:
        logger.warning("pdf2image conversion failed: %s", e)
        return False


def extract_slides(
    pptx_path: Path,
    assets_dir: Path,
    image_width: int = 1280,
    image_dpi: int = 150,
) -> List[Dict[str, Any]]:
    """
    Extract text and images from a PPTX file.

    Returns a list of per-slide dicts:
        {
            "source_file": "lecture01.pptx",
            "slide_number": 1,
            "title": "...",
            "body_text": "...",
            "notes": "...",
            "image_path": "assets/slides/lecture01/slide_001.png" or None,
        }
    """
    pptx_path = Path(pptx_path)
    if not pptx_path.exists():
        raise FileNotFoundError(f"PPTX file not found: {pptx_path}")
    if pptx_path.suffix.lower() not in (".pptx", ".ppt"):
        raise ValueError(f"Not a PowerPoint file: {pptx_path}")

    stem = pptx_path.stem
    slide_img_dir = Path(assets_dir) / "slides" / stem
    slide_img_dir.mkdir(parents=True, exist_ok=True)

    slides_data = _extract_text_from_pptx(pptx_path)

    images_ok = _export_images_comtypes(pptx_path, slide_img_dir, width=image_width)
    if not images_ok:
        images_ok = _export_images_pdf2image(pptx_path, slide_img_dir, dpi=image_dpi)
    if not images_ok:
        warnings.warn(
            "无法导出幻灯片图片。需要 PowerPoint (comtypes) 或 LibreOffice + Poppler (pdf2image)。"
            "文本提取正常，但图片引用将为空。",
            UserWarning,
        )

    for slide in slides_data:
        num = slide["slide_number"]
        img_file = slide_img_dir / f"slide_{num:03d}.png"
        slide["source_file"] = pptx_path.name
        if img_file.exists() and img_file.stat().st_size > 0:
            slide["image_path"] = f"assets/slides/{stem}/slide_{num:03d}.png"
        else:
            slide["image_path"] = None

    return slides_data


def extract_all_slides(
    docs_dir: Path,
    assets_dir: Path,
    save_index: bool = True,
    processed_dir: Optional[Path] = None,
    **kwargs: Any,
) -> List[Dict[str, Any]]:
    """
    Extract slides from all PPTX files in docs_dir.

    If save_index=True, writes slide_index.json to processed_dir.
    Returns the combined list of all slide data.
    """
    docs_dir = Path(docs_dir)
    all_slides: List[Dict[str, Any]] = []

    pptx_files = sorted(docs_dir.glob("*.pptx")) + sorted(docs_dir.glob("*.ppt"))
    if not pptx_files:
        logger.info("No PPTX files found in %s", docs_dir)
        return all_slides

    for pptx_path in pptx_files:
        try:
            slides = extract_slides(pptx_path, assets_dir, **kwargs)
            all_slides.extend(slides)
            logger.info("Extracted %d slides from %s", len(slides), pptx_path.name)
        except Exception as e:
            logger.error("Failed to extract %s: %s", pptx_path.name, e)

    if save_index and all_slides:
        out_dir = Path(processed_dir) if processed_dir else docs_dir.parent / "processed"
        out_dir.mkdir(parents=True, exist_ok=True)
        index_path = out_dir / "slide_index.json"
        index_path.write_text(
            json.dumps(all_slides, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.info("Slide index written to %s", index_path)

    return all_slides


def slides_to_chunks(slides_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Convert slide data into structured chunks compatible with the existing
    cleaned_chunks.json format, so they can be indexed alongside other content.
    """
    chunks: List[Dict[str, Any]] = []
    for slide in slides_data:
        source = slide.get("source_file", "unknown.pptx")
        num = slide["slide_number"]
        stem = Path(source).stem

        title = slide.get("title", "")
        body = slide.get("body_text", "")
        notes = slide.get("notes", "")

        parts = []
        if title:
            parts.append(title)
        if body:
            parts.append(body)
        centext = "\n".join(parts)

        description = f"PPT「{source}」第{num}页"
        if title:
            description += f"：{title}"
        if notes:
            description += f"\n讲者备注：{notes}"

        chunk = {
            "H1": stem,
            "H2": f"Slide {num}",
            "H3": title,
            "centext": centext,
            "description": description,
            "metadata": {
                "chunk_id": f"slide_{stem}_{num:03d}",
                "source_type": "ppt",
                "slide_number": num,
                "slide_image_path": slide.get("image_path"),
            },
            "source_file": source,
            "artifacts": {},
        }
        chunks.append(chunk)

    return chunks
