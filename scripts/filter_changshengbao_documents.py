#!/usr/bin/env python3
"""递归 OCR 文档，将包含“长生保”的原文件复制到一个汇总目录。"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


KEYWORD = "长生保"
DEFAULT_OCR_URL = "http://192.168.2.124:18000/ocr"
SUPPORTED_SUFFIXES = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
}


def compact_text(text: str) -> str:
    """去掉 OCR 可能插入的空白，让“长 生 保”也能命中。"""
    return "".join(text.split())


def parse_ocr_payload(payload: object) -> str:
    if not isinstance(payload, dict):
        return ""
    text = payload.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    lines = payload.get("lines")
    if not isinstance(lines, list):
        return ""
    return "\n".join(
        str(item.get("text")).strip()
        for item in lines
        if isinstance(item, dict) and item.get("text")
    )


def call_ocr_service(image_path: Path, ocr_url: str, timeout: float) -> str:
    boundary = f"----changshengbao-{uuid.uuid4().hex}"
    content_type = mimetypes.guess_type(image_path.name)[0] or "application/octet-stream"
    file_bytes = image_path.read_bytes()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{image_path.name}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8") + file_bytes + f"\r\n--{boundary}--\r\n".encode("ascii")
    request = Request(
        ocr_url,
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OCR 接口返回 HTTP {exc.code}: {detail[:200]}") from exc
    except URLError as exc:
        raise RuntimeError(f"无法连接 OCR 接口：{exc.reason}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("OCR 接口未返回有效 JSON") from exc
    return parse_ocr_payload(payload)


def pdf_contains_keyword(
    pdf_path: Path,
    ocr: Callable[[Path], str],
    keyword: str = KEYWORD,
) -> bool:
    try:
        import fitz
    except ImportError as exc:
        raise RuntimeError("处理 PDF 需要 PyMuPDF，请先执行：pip install pymupdf") from exc

    with fitz.open(pdf_path) as document, tempfile.TemporaryDirectory(prefix="ocr_pages_") as tmp:
        tmp_dir = Path(tmp)
        for page_number, page in enumerate(document, start=1):
            pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            page_image = tmp_dir / f"page_{page_number}.png"
            pixmap.save(page_image)
            if keyword in compact_text(ocr(page_image)):
                return True
    return False


def document_contains_keyword(
    path: Path,
    ocr: Callable[[Path], str],
    keyword: str = KEYWORD,
) -> bool:
    if path.suffix.lower() == ".pdf":
        return pdf_contains_keyword(path, ocr, keyword)
    return keyword in compact_text(ocr(path))


def iter_documents(root: Path, output_dir: Path) -> list[Path]:
    output_resolved = output_dir.resolve()
    documents: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        try:
            path.resolve().relative_to(output_resolved)
        except ValueError:
            documents.append(path)
    return sorted(documents)


def same_file_contents(left: Path, right: Path) -> bool:
    if left.stat().st_size != right.stat().st_size:
        return False
    with left.open("rb") as first, right.open("rb") as second:
        while True:
            left_chunk = first.read(1024 * 1024)
            right_chunk = second.read(1024 * 1024)
            if left_chunk != right_chunk:
                return False
            if not left_chunk:
                return True


def copy_flat_without_overwrite(source: Path, output_dir: Path) -> tuple[Path, bool]:
    output_dir.mkdir(parents=True, exist_ok=True)
    candidate = output_dir / source.name
    index = 2
    while candidate.exists():
        if same_file_contents(source, candidate):
            return candidate, False
        candidate = output_dir / f"{source.stem}__{index}{source.suffix}"
        index += 1
    shutil.copy2(source, candidate)
    return candidate, True


def run(
    root: Path,
    output_dir: Path,
    ocr: Callable[[Path], str],
    *,
    dry_run: bool = False,
) -> int:
    documents = iter_documents(root, output_dir)
    matched = copied = skipped_existing = failed = 0
    print(f"扫描目录：{root}")
    print(f"输出目录：{output_dir}")
    print(f"待识别文档：{len(documents)}")

    for number, path in enumerate(documents, start=1):
        relative_path = path.relative_to(root)
        print(f"[{number}/{len(documents)}] OCR：{relative_path}")
        try:
            if not document_contains_keyword(path, ocr):
                print("  未命中")
                continue
            matched += 1
            if dry_run:
                print("  命中（演练模式，不复制）")
                continue
            target, was_copied = copy_flat_without_overwrite(path, output_dir)
            if was_copied:
                copied += 1
                print(f"  已复制 -> {target.name}")
            else:
                skipped_existing += 1
                print(f"  已存在相同文件 -> {target.name}")
        except Exception as exc:
            failed += 1
            print(f"  失败：{exc}", file=sys.stderr)

    print(
        f"\n完成：扫描 {len(documents)}，命中 {matched}，"
        f"新复制 {copied}，已存在 {skipped_existing}，失败 {failed}"
    )
    return 1 if failed else 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="递归 OCR PDF/图片，将包含“长生保”的原文件复制到一个新文件夹。",
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=".",
        type=Path,
        help="要扫描的总文件夹，默认是当前目录",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="汇总输出目录，默认是总文件夹下的“长生保筛选结果”",
    )
    parser.add_argument(
        "--ocr-url",
        default=os.getenv("OCR_SERVICE_URL", DEFAULT_OCR_URL),
        help=f"PaddleOCR 接口地址（默认读取 OCR_SERVICE_URL，否则使用 {DEFAULT_OCR_URL}）",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.getenv("OCR_SERVICE_TIMEOUT_SECONDS", "120")),
        help="每次 OCR 请求超时秒数，默认 120",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只识别和打印结果，不复制文件",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = args.root.expanduser().resolve()
    if not root.is_dir():
        print(f"错误：扫描目录不存在或不是文件夹：{root}", file=sys.stderr)
        return 2
    output_dir = (
        args.output.expanduser().resolve()
        if args.output
        else root / "长生保筛选结果"
    )
    ocr = lambda image_path: call_ocr_service(image_path, args.ocr_url, args.timeout)
    return run(root, output_dir, ocr, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
