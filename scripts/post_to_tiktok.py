#!/usr/bin/env python3
"""
Tự động chọn đúng thư mục ngày (vd: 23dec / 23DEC..., bỏ qua phần chữ phía sau) theo giờ Việt Nam (UTC+7),
lấy toàn bộ ảnh trong thư mục ngày đó theo đúng thứ tự slide 1 -> N và gửi sang Hộp thư nháp TikTok
(TikTok Content Posting API — Cách A: post_mode = MEDIA_UPLOAD, media_type = PHOTO).

Tính năng nổi bật:
1. Tự khớp thư mục ngày không phân biệt hoa/thường (23dec, 23DEC, 05jan, 5JAN...) và bỏ qua mọi chữ phía sau.
2. Tự gia hạn TikTok Access Token hàng ngày bằng Refresh Token (v2/oauth/token) và lưu Refresh Token mới
   dưới dạng mã hóa chuẩn AES-256-GCM (khóa dẫn xuất từ TIKTOK_CLIENT_SECRET) trong token_vault.json,
   giúp token sống liên tục 365 ngày trên GitHub Actions mà không lộ thông tin nhạy cảm.
3. Chờ kiểm tra URL ảnh trên GitHub Pages trả HTTP 200 trước khi gọi TikTok PULL_FROM_URL.
4. Tự theo dõi trạng thái xử lý của TikTok (/v2/post/publish/status/fetch/) tới khi SEND_TO_USER_INBOX
   và ghi posted_log.json để chống đẩy nháp trùng trong cùng một ngày.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
MEDIA_DIR = ROOT_DIR / "media"
POSTED_LOG = ROOT_DIR / "posted_log.json"
TOKEN_VAULT = ROOT_DIR / "token_vault.json"

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
TIKTOK_PHOTO_EXTS = {".jpg", ".jpeg", ".webp"}
ALL_IMAGE_EXTS = {".jpg", ".jpeg", ".webp", ".png"}
MAX_TIKTOK_PHOTOS = 35

TIKTOK_OAUTH_URL = "https://open.tiktokapis.com/v2/oauth/token/"
TIKTOK_CONTENT_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/content/init/"
TIKTOK_STATUS_FETCH_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"


def slide_sort_key(path: Path) -> tuple:
    stem = path.stem
    m = re.search(r"(?:anh|slide|img|image|page|trang)[\s_-]*(\d+)", stem, re.IGNORECASE)
    if m:
        return (1, int(m.group(1)), stem.lower())
    m = re.match(r"^\s*(\d+)", stem)
    if m:
        return (2, int(m.group(1)), stem.lower())
    m = re.search(r"(\d+)\s*$", stem)
    if m:
        return (3, int(m.group(1)), stem.lower())
    parts = [int(tok) if tok.isdigit() else tok.lower() for tok in re.split(r"(\d+)", stem)]
    return (4, parts, stem.lower())


def resolve_target_date() -> tuple[str, str]:
    """
    Trả về (iso_date, date_key), ví dụ ('2026-12-23', '23dec').
    Hỗ trợ TARGET_DATE ở cả 2 dạng:
      - '2026-12-23'
      - '23dec' hoặc '23DEC'
    """
    now_vn = datetime.now(timezone.utc) + timedelta(hours=7)
    raw = os.environ.get("TARGET_DATE", "").strip()

    if raw:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            y, m, d = map(int, raw.split("-"))
            return f"{y:04d}-{m:02d}-{d:02d}", f"{d}{MONTHS[m - 1]}"

        m_short = re.match(
            r"^(0?\d{1,2})(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)(?![a-z])",
            raw,
            re.IGNORECASE,
        )
        if m_short:
            d = int(m_short.group(1))
            mon = m_short.group(2).lower()
            m_idx = MONTHS.index(mon) + 1
            return f"{now_vn.year:04d}-{m_idx:02d}-{d:02d}", f"{d}{mon}"

        raise ValueError(f"Định dạng TARGET_DATE không hợp lệ: '{raw}' (hãy dùng YYYY-MM-DD hoặc 23dec)")

    return now_vn.strftime("%Y-%m-%d"), f"{now_vn.day}{MONTHS[now_vn.month - 1]}"


def find_date_folder_and_images(base_dir: Path, date_key: str) -> tuple[Path, list[Path], str]:
    """
    Tìm thư mục bắt đầu bằng date_key (vd: 23dec / 23DEC / 05jan...) không phân biệt hoa thường,
    bỏ qua mọi ký tự/chữ phía sau. Lấy tất cả ảnh bên trong theo đúng thứ tự slide.
    """
    m = re.match(r"^(\d{1,2})([a-z]{3})$", date_key.lower())
    if not m:
        raise ValueError(f"date_key không hợp lệ: {date_key}")
    day_num = int(m.group(1))
    mon = m.group(2)

    folder_re = re.compile(rf"^0?{day_num}{mon}(?![a-z])(.*)$", re.IGNORECASE)

    search_roots = [base_dir]
    # Cho phép tìm ở thư mục cha khi chạy dry-run local nếu media/ chưa sync
    if base_dir == MEDIA_DIR and ROOT_DIR.parent.exists():
        search_roots.append(ROOT_DIR.parent)

    for root in search_roots:
        if not root.exists():
            continue
        matched_dirs: list[tuple[Path, str]] = []
        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir():
                continue
            fm = folder_re.match(entry.name.strip())
            if fm:
                topic = fm.group(1).strip(" -_:\t")
                matched_dirs.append((entry, topic))

        if matched_dirs:
            # Ưu tiên thư mục tên gọn đúng chuẩn date_key (vd '23dec') nếu có nhiều bản
            matched_dirs.sort(key=lambda item: (item[0].name.lower() != date_key.lower(), item[0].name.lower()))
            chosen_dir, topic = matched_dirs[0]

            # Nếu có meta.json từ sync_media.py thì lấy topic gốc để hiển thị log dễ nhìn
            meta_file = chosen_dir / "meta.json"
            if not topic and meta_file.exists():
                try:
                    topic = json.loads(meta_file.read_text(encoding="utf-8")).get("topic", "")
                except Exception:
                    pass

            ready_imgs = sorted(
                [p for p in chosen_dir.iterdir() if p.is_file() and p.suffix.lower() in TIKTOK_PHOTO_EXTS],
                key=slide_sort_key,
            )
            if ready_imgs:
                return chosen_dir, ready_imgs[:MAX_TIKTOK_PHOTOS], topic

            any_imgs = sorted(
                [p for p in chosen_dir.iterdir() if p.is_file() and p.suffix.lower() in ALL_IMAGE_EXTS],
                key=slide_sort_key,
            )
            if any_imgs:
                return chosen_dir, any_imgs[:MAX_TIKTOK_PHOTOS], topic

    raise FileNotFoundError(
        f"Không tìm thấy thư mục ảnh cho ngày '{date_key.upper()}' trong '{base_dir}'. "
        f"Hãy đặt thư mục dạng '{date_key} ...' rồi chạy sync_and_push.bat."
    )


def build_image_base_url() -> str:
    custom = os.environ.get("IMAGE_BASE_URL", "").strip().rstrip("/")
    if custom:
        return custom

    repo_full = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if repo_full and "/" in repo_full:
        owner, repo = repo_full.split("/", 1)
        return f"https://{owner.lower()}.github.io/{repo}"

    return "https://<github-username>.github.io/tiktok-auto-poster"


def build_public_image_urls(folder: Path, images: list[Path]) -> list[str]:
    base_url = build_image_base_url()
    try:
        rel_folder = folder.resolve().relative_to(ROOT_DIR.resolve()).as_posix()
    except ValueError:
        rel_folder = f"media/{folder.name}"

    encoded_folder = "/".join(urllib.parse.quote(part, safe="") for part in rel_folder.split("/"))
    urls = []
    for img in images:
        encoded_file = urllib.parse.quote(img.name, safe="")
        urls.append(f"{base_url}/{encoded_folder}/{encoded_file}")
    return urls


def wait_for_urls_ready(urls: list[str], timeout_sec: int = 90) -> None:
    """Đảm bảo GitHub Pages đã publish ảnh (HTTP 200) trước khi bảo TikTok vào tải."""
    deadline = time.time() + timeout_sec
    for url in urls:
        while True:
            try:
                req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "tiktok-auto-poster/1.0"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    if 200 <= resp.status < 300:
                        break
            except Exception as exc:
                if time.time() >= deadline:
                    raise RuntimeError(
                        f"URL ảnh chưa truy cập công khai được ({url}): {exc}. "
                        f"Hãy kiểm tra đã bật GitHub Pages (Settings -> Pages -> Deploy from branch main / root) chưa."
                    ) from exc
                print(f"  [WAIT] Đang chờ GitHub Pages cập nhật ảnh: {url} ...")
                time.sleep(5)


# ==================== QUẢN LÝ & MÃ HÓA REFRESH TOKEN (AES-256-GCM) ====================

def _derive_aes_key(client_secret: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", client_secret.encode("utf-8"), salt, 600_000, dklen=32)


def _seed_fingerprint(seed_refresh_token: str) -> str:
    return hashlib.sha256(seed_refresh_token.encode("utf-8")).hexdigest()[:16]


def load_latest_refresh_token(client_secret: str, env_refresh_token: str) -> str:
    """
    Ưu tiên đọc refresh_token mới nhất đã xoay vòng từ token_vault.json (giải mã bằng TIKTOK_CLIENT_SECRET).
    Nếu người dùng vừa cập nhật lại Secret TIKTOK_REFRESH_TOKEN mới trên GitHub (khác seed_fp),
    tự động ưu tiên dùng token mới từ GitHub Secret.
    """
    env_fp = _seed_fingerprint(env_refresh_token) if env_refresh_token else ""
    if TOKEN_VAULT.exists() and client_secret:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM

            vault = json.loads(TOKEN_VAULT.read_text(encoding="utf-8"))
            if not env_fp or vault.get("seed_fp") == env_fp:
                salt = base64.b64decode(vault["salt"])
                nonce = base64.b64decode(vault["nonce"])
                ct = base64.b64decode(vault["ciphertext"])
                key = _derive_aes_key(client_secret, salt)
                plaintext = AESGCM(key).decrypt(nonce, ct, b"tiktok-auto-poster-v1")
                data = json.loads(plaintext.decode("utf-8"))
                saved_rt = data.get("refresh_token", "").strip()
                if saved_rt:
                    return saved_rt
        except Exception as exc:
            print(f"[WARN] Không đọc được token_vault.json ({exc}), dùng TIKTOK_REFRESH_TOKEN từ Secret.")

    return env_refresh_token


def save_rotated_refresh_token(client_secret: str, seed_refresh_token: str, new_refresh_token: str) -> None:
    if not client_secret or not new_refresh_token:
        return
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        salt = os.urandom(16)
        nonce = os.urandom(12)
        key = _derive_aes_key(client_secret, salt)
        payload = json.dumps(
            {
                "refresh_token": new_refresh_token,
                "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            }
        ).encode("utf-8")
        ct = AESGCM(key).encrypt(nonce, payload, b"tiktok-auto-poster-v1")
        vault = {
            "version": 1,
            "seed_fp": _seed_fingerprint(seed_refresh_token or new_refresh_token),
            "salt": base64.b64encode(salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ct).decode("ascii"),
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        TOKEN_VAULT.write_text(json.dumps(vault, indent=2) + "\n", encoding="utf-8")
    except ImportError:
        print("[WARN] Chưa cài thư viện 'cryptography' nên không lưu được token_vault.json.")


def get_valid_access_token() -> str:
    """Lấy access_token hợp lệ bằng mã ủy quyền lần đầu (TIKTOK_AUTH_CODE), hoặc refresh từ token_vault / TIKTOK_REFRESH_TOKEN."""
    client_key = os.environ.get("TIKTOK_CLIENT_KEY", "").strip()
    client_secret = os.environ.get("TIKTOK_CLIENT_SECRET", "").strip()
    seed_refresh = os.environ.get("TIKTOK_REFRESH_TOKEN", "").strip()
    direct_access = os.environ.get("TIKTOK_ACCESS_TOKEN", "").strip()
    auth_code = os.environ.get("TIKTOK_AUTH_CODE", "").strip()

    if auth_code and client_key and client_secret:
        if auth_code.startswith("http://") or auth_code.startswith("https://"):
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(auth_code).query)
            auth_code = (qs.get("code") or [auth_code])[0]
        auth_code = urllib.parse.unquote(auth_code.strip())
        redirect_uri = (
            os.environ.get("TIKTOK_REDIRECT_URI", "").strip()
            or f"{build_image_base_url()}/callback.html"
        )
        form = urllib.parse.urlencode(
            {
                "client_key": client_key,
                "client_secret": client_secret,
                "code": auth_code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            TIKTOK_OAUTH_URL,
            data=form,
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cache-Control": "no-cache",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                token_data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"TikTok OAuth code exchange lỗi HTTP {e.code}: {body}") from e

        access_token = token_data.get("access_token", "").strip()
        new_refresh = token_data.get("refresh_token", "").strip()
        if not access_token:
            raise RuntimeError(f"Đổi mã OAuth không nhận được access_token: {token_data}")
        if new_refresh:
            save_rotated_refresh_token(client_secret, seed_refresh, new_refresh)
            print("[OAUTH] Đã đổi mã ủy quyền lần đầu & mã hóa Refresh Token (365 ngày) vào token_vault.json!")
        return access_token

    if client_key and client_secret and (seed_refresh or TOKEN_VAULT.exists()):
        refresh_token = load_latest_refresh_token(client_secret, seed_refresh)
        if not refresh_token:
            raise EnvironmentError("Thiếu TIKTOK_REFRESH_TOKEN.")

        form = urllib.parse.urlencode(
            {
                "client_key": client_key,
                "client_secret": client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            TIKTOK_OAUTH_URL,
            data=form,
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cache-Control": "no-cache",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                token_data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"TikTok OAuth refresh lỗi HTTP {e.code}: {body}") from e

        if "error" in token_data and not token_data.get("access_token"):
            raise RuntimeError(f"TikTok OAuth từ chối gia hạn token: {token_data}")

        access_token = token_data.get("access_token", "").strip()
        new_refresh = token_data.get("refresh_token", "").strip()
        if not access_token:
            raise RuntimeError(f"Phản hồi OAuth không có access_token: {token_data}")

        if new_refresh:
            save_rotated_refresh_token(client_secret, seed_refresh, new_refresh)
        return access_token

    if direct_access:
        return direct_access

    raise EnvironmentError(
        "Thiếu cấu hình đăng nhập TikTok API! Hãy thêm 3 GitHub Secrets: "
        "TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, TIKTOK_REFRESH_TOKEN."
    )


# ==================== GỌI TIKTOK CONTENT POSTING API (INBOX DRAFT) ====================

def tiktok_json_post(url: str, access_token: str, payload: dict) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"TikTok API HTTP {e.code}: {err_body}") from e


def upload_photos_to_tiktok_inbox(access_token: str, photo_urls: list[str], draft_title: str = "") -> tuple[str, str]:
    """
    Đẩy danh sách ảnh lên Hộp thư nháp TikTok (post_mode = MEDIA_UPLOAD, media_type = PHOTO).
    Trả về (publish_id, final_status).
    """
    post_info: dict = {}
    if draft_title:
        post_info["title"] = draft_title[:90]

    payload = {
        "post_mode": "MEDIA_UPLOAD",
        "media_type": "PHOTO",
        "post_info": post_info,
        "source_info": {
            "source": "PULL_FROM_URL",
            "photo_cover_index": 0,
            "photo_images": photo_urls,
        },
    }

    try:
        resp = tiktok_json_post(TIKTOK_CONTENT_INIT_URL, access_token, payload)
    except RuntimeError as first_err:
        # Dự phòng nếu schema API yêu cầu post_info rỗng hoàn toàn khi dùng MEDIA_UPLOAD
        if post_info and "invalid_param" in str(first_err):
            payload["post_info"] = {}
            resp = tiktok_json_post(TIKTOK_CONTENT_INIT_URL, access_token, payload)
        else:
            raise

    err_obj = resp.get("error", {})
    if err_obj.get("code") and err_obj.get("code") != "ok":
        raise RuntimeError(f"TikTok init thất bại: {resp}")

    publish_id = (resp.get("data") or {}).get("publish_id", "")
    if not publish_id:
        raise RuntimeError(f"Không nhận được publish_id từ TikTok: {resp}")

    # Theo dõi trạng thái tải ảnh của TikTok (tối đa ~45s)
    final_status = "PROCESSING_DOWNLOAD"
    for _ in range(9):
        time.sleep(5)
        st_resp = tiktok_json_post(TIKTOK_STATUS_FETCH_URL, access_token, {"publish_id": publish_id})
        st_data = st_resp.get("data") or {}
        final_status = st_data.get("status", final_status)
        print(f"  [STATUS] publish_id={publish_id} -> {final_status}")
        if final_status in {"SEND_TO_USER_INBOX", "PUBLISH_COMPLETE"}:
            return publish_id, final_status
        if final_status == "FAILED":
            fail_reason = st_data.get("fail_reason", "unknown")
            raise RuntimeError(
                f"TikTok tải/xử lý ảnh thất bại (fail_reason={fail_reason}): {st_resp}"
            )

    return publish_id, final_status


def load_posted_log() -> dict:
    if POSTED_LOG.exists():
        return json.loads(POSTED_LOG.read_text(encoding="utf-8"))
    return {"posted": {}}


def save_posted_log(log: dict) -> None:
    POSTED_LOG.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    iso_date, date_key = resolve_target_date()
    dry_run = os.environ.get("DRY_RUN", "false").strip().lower() in {"1", "true", "yes"}
    force_repost = os.environ.get("FORCE_REPOST", "false").strip().lower() in {"1", "true", "yes"}
    use_topic_as_title = os.environ.get("USE_FOLDER_TOPIC_AS_TITLE", "true").strip().lower() in {"1", "true", "yes"}

    print(f"=== TikTok Auto-Poster (Inbox Draft) | Ngày VN: {iso_date} ({date_key.upper()}) | dry_run={dry_run} ===")

    log = load_posted_log()
    if not dry_run and not force_repost and iso_date in log.get("posted", {}):
        print(f"[SKIP] Ngày {iso_date} ({date_key}) đã gửi qua TikTok trước đó: {log['posted'][iso_date]}")
        return 0

    folder, images, topic = find_date_folder_and_images(MEDIA_DIR, date_key)
    photo_urls = build_public_image_urls(folder, images)
    draft_title = topic if use_topic_as_title else ""

    print(f"Thư mục khớp  : {folder.name}")
    if topic:
        print(f"Chủ đề (phụ)  : {topic}")
    print(f"Số lượng ảnh  : {len(images)} ảnh")
    for idx, (img_p, url) in enumerate(zip(images, photo_urls), start=1):
        print(f"  [{idx:02d}] {img_p.name} -> {url}")

    png_files = [p.name for p in images if p.suffix.lower() == ".png"]
    if png_files and not dry_run:
        raise ValueError(
            f"Phát hiện file .png chưa chuyển sang .jpg ({png_files}). "
            f"TikTok Photo API chỉ nhận JPG/WEBP — hãy chạy scripts/sync_media.py trước."
        )

    if dry_run:
        if png_files:
            print("[LƯU Ý] Đang đọc ảnh .png gốc; khi chạy sync_media.py hoặc trên GitHub Actions sẽ tự chuyển sang .jpg.")
        print("[DRY RUN] Khớp đúng thư mục ngày & thứ tự toàn bộ ảnh thành công! Không gọi TikTok API.")
        return 0

    wait_for_urls_ready(photo_urls)
    access_token = get_valid_access_token()
    publish_id, final_status = upload_photos_to_tiktok_inbox(access_token, photo_urls, draft_title=draft_title)

    print(f"[OK] Đã đẩy {len(photo_urls)} ảnh vào Hộp thư nháp TikTok! publish_id={publish_id} ({final_status})")
    print("-> Hãy mở app TikTok trên điện thoại -> Hộp thư (Inbox) -> bấm vào thông báo nháp để chọn nhạc & Đăng!")

    log.setdefault("posted", {})[iso_date] = {
        "date_key": date_key,
        "folder": folder.name,
        "topic": topic,
        "image_count": len(photo_urls),
        "images": [p.name for p in images],
        "tiktok_publish_id": publish_id,
        "status": final_status,
        "sent_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    save_posted_log(log)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)
