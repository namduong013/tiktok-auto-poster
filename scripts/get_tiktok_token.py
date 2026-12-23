#!/usr/bin/env python3
"""
Công cụ chạy 1 lần trên máy tính để đăng nhập tài khoản TikTok và lấy TIKTOK_REFRESH_TOKEN
(cài vào GitHub Secrets để GitHub Actions tự động đẩy ảnh hàng ngày suốt 365 ngày).

Cách dùng:
    python scripts/get_tiktok_token.py
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

TIKTOK_AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TIKTOK_TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"


def generate_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def extract_code(raw_input: str) -> str:
    text = raw_input.strip()
    if text.startswith("http://") or text.startswith("https://"):
        parsed = urllib.parse.urlparse(text)
        qs = urllib.parse.parse_qs(parsed.query)
        if "code" in qs and qs["code"]:
            return qs["code"][0]
    return urllib.parse.unquote(text)


def main() -> None:
    print("=== LẤY TIKTOK_REFRESH_TOKEN CHO GITHUB ACTIONS ===\n")
    client_key = input("1. Nhập TikTok Client Key    : ").strip()
    client_secret = input("2. Nhập TikTok Client Secret : ").strip()
    default_redirect = "https://namduong013.github.io/tiktok-auto-poster/callback.html"
    redirect_uri = input(f"3. Redirect URI [{default_redirect}]: ").strip() or default_redirect

    verifier, challenge = generate_pkce()
    state = secrets.token_hex(8)

    params = {
        "client_key": client_key,
        "scope": "user.info.basic,video.upload",
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth_url = f"{TIKTOK_AUTH_URL}?{urllib.parse.urlencode(params)}"

    print("\nĐang mở trình duyệt để bạn bấm 'Continue / Authorize' cho tài khoản TikTok...")
    print(f"Nếu trình duyệt không tự mở, hãy copy link sau dán vào trình duyệt:\n\n{auth_url}\n")
    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    raw_code = input(
        "4. Sau khi bấm Authorize, trang callback sẽ hiện mã 'Authorization Code'.\n"
        "   Hãy dán mã Code (hoặc dán nguyên đường link URL trên thanh địa chỉ) vào đây:\n> "
    )
    code = extract_code(raw_code)

    form = urllib.parse.urlencode(
        {
            "client_key": client_key,
            "client_secret": client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        TIKTOK_TOKEN_URL,
        data=form,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Cache-Control": "no-cache",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print(f"\n[LỖI HTTP {e.code}] {e.read().decode('utf-8', errors='replace')}")
        return

    if not data.get("refresh_token"):
        print(f"\n[LỖI] Không lấy được refresh_token. Phản hồi từ TikTok:\n{json.dumps(data, indent=2)}")
        return

    print("\n" + "=" * 68)
    print("THÀNH CÔNG! Hãy vào GitHub Repo -> Settings -> Secrets -> Actions")
    print("và thêm đúng 3 Repository Secrets sau:")
    print("=" * 68)
    print(f"TIKTOK_CLIENT_KEY     = {client_key}")
    print(f"TIKTOK_CLIENT_SECRET  = {client_secret}")
    print(f"TIKTOK_REFRESH_TOKEN  = {data['refresh_token']}")
    print("=" * 68)
    print(f"(open_id: {data.get('open_id')} | refresh_token có hạn ~{int(data.get('refresh_expires_in', 0)) // 86400} ngày)")


if __name__ == "__main__":
    main()
