#!/usr/bin/env python3
"""
Đồng bộ các thư mục ảnh theo ngày (vd: 23dec, 23DEC ..., 24dec ...) vào thư mục media/
của repo tiktok-auto-poster và tự động chuyển ảnh PNG -> JPG (chuẩn bắt buộc của TikTok Photo API).

Vì sao cần bước này?
1. TikTok Content Posting API (PHOTO + PULL_FROM_URL) CHỈ nhận .jpg/.jpeg/.webp, từ chối .png.
2. Nén chuẩn JPG quality=92 giữ nguyên độ nét trên điện thoại nhưng giảm dung lượng ~10-20 lần
   (33 MB/ngày xuống ~1.5 MB/ngày), giúp repo GitHub nhẹ và tải nhanh.
3. Chuẩn hóa tên file thành slide_01.jpg, slide_02.jpg... theo đúng thứ tự trang 1 -> 5,
   tránh lỗi mã hóa ký tự tiếng Việt / dấu "&" trên URL khi server TikTok tải ảnh.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

try:
    from PIL import Image, ImageOps
except ImportError:
    print("[ERROR] Thiếu thư viện Pillow. Hãy cài bằng lệnh: pip install Pillow", file=sys.stderr)
    sys.exit(1)

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE_DIR = ROOT_DIR.parent
MEDIA_DIR = ROOT_DIR / "media"

MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MONTH_PATTERN = "|".join(MONTHS)
DATE_FOLDER_RE = re.compile(rf"^(0?\d{{1,2}})({MONTH_PATTERN})(?![a-z])(.*)$", re.IGNORECASE)

RAW_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
TIKTOK_READY_EXTS = {".jpg", ".jpeg", ".webp"}
IGNORE_DIRS = {"tiktok-auto-poster", "facbook fun", ".git", ".github", "node_modules", "__pycache__"}


def parse_date_folder_name(folder_name: str) -> tuple[str, str] | None:
    """
    Tách tên thư mục dạng '23dec 5 câu hỏi...' hoặc '23DEC' thành:
      - canonical_key: '23dec' (bỏ số 0 ở đầu ngày nếu có, viết thường để đồng nhất URL)
      - trailing_topic: '5 câu hỏi...' (phần chữ phía sau nếu có)
    """
    m = DATE_FOLDER_RE.match(folder_name.strip())
    if not m:
        return None
    day_num = int(m.group(1))
    if not (1 <= day_num <= 31):
        return None
    mon = m.group(2).lower()
    topic = m.group(3).strip(" -_:\t")
    return f"{day_num}{mon}", topic


def slide_sort_key(path: Path) -> tuple:
    """
    Sắp xếp đúng thứ tự slide 1 -> 2 -> 3 -> 4 -> 5 cho mọi kiểu đặt tên:
      - STT17_Anh_1.png .. STT17_Anh_5.png
      - 1.png .. 5.png
      - 1Gemini_Generated_Image_...png .. 5Gemini_...png
      - 1 Gemini_...(1).png
      - Rớt visa Mỹ bao lâu thì nên nộp lại1.png .. 5.png
      - slide_01.jpg .. slide_05.jpg
    """
    stem = path.stem

    # 1. Có từ khóa slide/anh/img/page kèm số (vd: STT17_Anh_1, slide_02)
    m = re.search(r"(?:anh|slide|img|image|page|trang)[\s_-]*(\d+)", stem, re.IGNORECASE)
    if m:
        return (1, int(m.group(1)), stem.lower())

    # 2. Bắt đầu bằng chữ số (vd: 1.png, 1Gemini..., 2 Gemini...)
    m = re.match(r"^\s*(\d+)", stem)
    if m:
        return (2, int(m.group(1)), stem.lower())

    # 3. Kết thúc bằng chữ số (vd: ...nộp lại1.png .. 5.png)
    m = re.search(r"(\d+)\s*$", stem)
    if m:
        return (3, int(m.group(1)), stem.lower())

    # 4. Natural sort dự phòng
    parts = [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", stem)]
    return (4, parts, stem.lower())


def convert_to_jpg(src: Path, dst: Path, quality: int = 92, max_side: int = 2160) -> None:
    """Chuyển ảnh bất kỳ sang RGB JPEG sắc nét, tương thích 100% TikTok Photo API."""
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")

        w, h = im.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)

        dst.parent.mkdir(parents=True, exist_ok=True)
        im.save(dst, format="JPEG", quality=quality, optimize=True, progressive=True)


def build_source_signature(files: list[Path]) -> list[dict]:
    return [
        {
            "name": f.name,
            "size": f.stat().st_size,
            "mtime_ns": f.stat().st_mtime_ns,
        }
        for f in files
    ]


def sync_single_folder(src_dir: Path, date_key: str, topic: str, force: bool = False) -> tuple[bool, int]:
    """
    Đồng bộ 1 thư mục ngày từ src_dir sang MEDIA_DIR / date_key.
    Trả về (changed, num_slides).
    """
    raw_files = sorted(
        [p for p in src_dir.iterdir() if p.is_file() and p.suffix.lower() in RAW_IMAGE_EXTS],
        key=slide_sort_key,
    )
    if not raw_files:
        return False, 0

    target_dir = MEDIA_DIR / date_key
    meta_path = target_dir / "meta.json"
    src_sig = build_source_signature(raw_files)

    if not force and meta_path.exists():
        try:
            old_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            expected_slides = [target_dir / item["slide"] for item in old_meta.get("slides", [])]
            if (
                old_meta.get("source_signature") == src_sig
                and expected_slides
                and all(p.exists() for p in expected_slides)
            ):
                return False, len(expected_slides)
        except Exception:
            pass

    if target_dir.exists() and target_dir.resolve() != src_dir.resolve():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    slides_meta = []
    for idx, src_file in enumerate(raw_files, start=1):
        slide_name = f"slide_{idx:02d}.jpg"
        dst_file = target_dir / slide_name
        convert_to_jpg(src_file, dst_file)
        slides_meta.append(
            {
                "index": idx,
                "slide": slide_name,
                "original_name": src_file.name,
                "size_bytes": dst_file.stat().st_size,
            }
        )

    meta = {
        "date_key": date_key,
        "source_folder": src_dir.name,
        "topic": topic,
        "slide_count": len(slides_meta),
        "slides": slides_meta,
        "source_signature": src_sig,
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return True, len(slides_meta)


def normalize_media_in_place(only_date_key: str | None = None) -> bool:
    """
    Phòng trường hợp người dùng kéo/thả trực tiếp thư mục chứa ảnh .png hoặc tên tiếng Việt
    vào thẳng media/ trên giao diện web GitHub: tự động chuẩn hóa thành media/<date_key>/slide_XX.jpg.
    Trả về True nếu có file được chuyển đổi/chuẩn hóa mới.
    """
    if not MEDIA_DIR.exists():
        return False

    changed_any = False
    for sub in sorted([d for d in MEDIA_DIR.iterdir() if d.is_dir()], key=lambda p: p.name.lower()):
        parsed = parse_date_folder_name(sub.name)
        if not parsed:
            continue
        date_key, topic = parsed
        if only_date_key and date_key.lower() != only_date_key.lower():
            continue

        imgs = sorted(
            [p for p in sub.iterdir() if p.is_file() and p.suffix.lower() in RAW_IMAGE_EXTS],
            key=slide_sort_key,
        )
        if not imgs:
            continue

        needs_clean_folder = sub.name != date_key
        has_non_ascii_or_png = any(
            p.suffix.lower() not in TIKTOK_READY_EXTS or not re.fullmatch(r"[A-Za-z0-9._-]+", p.name)
            for p in imgs
        )
        if not needs_clean_folder and not has_non_ascii_or_png:
            continue

        print(f"[NORMALIZE] Chuẩn hóa thư mục trực tiếp trong media/: '{sub.name}' -> 'media/{date_key}/'")
        tmp_dir = MEDIA_DIR / f"__tmp_{date_key}"
        if tmp_dir.exists():
            shutil.rmtree(tmp_dir)
        tmp_dir.mkdir(parents=True, exist_ok=True)

        slides_meta = []
        for idx, src_file in enumerate(imgs, start=1):
            slide_name = f"slide_{idx:02d}.jpg"
            dst_file = tmp_dir / slide_name
            if src_file.suffix.lower() in {".jpg", ".jpeg"}:
                shutil.copy2(src_file, dst_file)
            else:
                convert_to_jpg(src_file, dst_file)
            slides_meta.append(
                {
                    "index": idx,
                    "slide": slide_name,
                    "original_name": src_file.name,
                    "size_bytes": dst_file.stat().st_size,
                }
            )

        meta = {
            "date_key": date_key,
            "source_folder": sub.name,
            "topic": topic,
            "slide_count": len(slides_meta),
            "slides": slides_meta,
        }
        (tmp_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        target_dir = MEDIA_DIR / date_key
        if sub.resolve() != target_dir.resolve() and sub.exists():
            shutil.rmtree(sub)
        if target_dir.exists():
            shutil.rmtree(target_dir)
        tmp_dir.rename(target_dir)
        changed_any = True

    return changed_any


def sync_from_source(source_dir: Path, only_date_key: str | None = None, force: bool = False) -> int:
    if not source_dir.exists():
        raise FileNotFoundError(f"Không tìm thấy thư mục nguồn: {source_dir}")

    MEDIA_DIR.mkdir(parents=True, exist_ok=True)

    candidates: list[tuple[str, str, Path]] = []
    for entry in sorted(source_dir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name.lower() in IGNORE_DIRS:
            continue
        parsed = parse_date_folder_name(entry.name)
        if not parsed:
            continue
        date_key, topic = parsed
        if only_date_key and date_key.lower() != only_date_key.lower():
            continue
        candidates.append((date_key, topic, entry))

    if not candidates:
        print(f"[WARN] Không tìm thấy thư mục ngày nào (vd: 23dec...) trong {source_dir}")
        return 0

    updated = 0
    skipped = 0
    for date_key, topic, src_folder in candidates:
        changed, count = sync_single_folder(src_folder, date_key, topic, force=force)
        if count == 0:
            print(f"  - [BỎ QUA] {src_folder.name}: không có file ảnh")
            continue
        if changed:
            updated += 1
            print(f"  + [ĐÃ ĐỒNG BỘ] {date_key:<6} ({count} ảnh -> JPG) <= {src_folder.name}")
        else:
            skipped += 1
            print(f"  = [KHÔNG ĐỔI]  {date_key:<6} ({count} ảnh) <= {src_folder.name}")

    print(f"\nHoàn tất: {updated} thư mục cập nhật mới, {skipped} thư mục giữ nguyên. Lưu tại: {MEDIA_DIR}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Đồng bộ & chuẩn hóa ảnh theo ngày cho TikTok Auto-Poster.")
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE_DIR,
        help="Thư mục nguồn chứa các folder 23dec, 24dec... (mặc định: thư mục cha của repo)",
    )
    parser.add_argument(
        "--date",
        type=str,
        default="",
        help="Chỉ xử lý 1 ngày cụ thể (vd: 23dec hoặc 23DEC)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ép chuyển đổi lại toàn bộ ảnh kể cả khi file gốc không đổi",
    )
    parser.add_argument(
        "--normalize-in-place",
        action="store_true",
        help="Chỉ chuẩn hóa các thư mục có sẵn bên trong media/ (dùng trên GitHub Actions)",
    )
    args = parser.parse_args()

    only_key = None
    if args.date.strip():
        parsed = parse_date_folder_name(args.date.strip())
        only_key = parsed[0] if parsed else args.date.strip().lower()

    if args.normalize_in_place:
        changed = normalize_media_in_place(only_date_key=only_key)
        print(f"normalize_in_place changed={changed}")
        return 0

    rc = sync_from_source(args.source, only_date_key=only_key, force=args.force)
    normalize_media_in_place(only_date_key=only_key)
    return rc


if __name__ == "__main__":
    sys.exit(main())
