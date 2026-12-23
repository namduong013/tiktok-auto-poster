# TikTok Auto-Poster (OnVisa Marketing — Inbox Draft / Cách A)

Repo tự động chọn **đúng thư mục ngày** theo giờ Việt Nam (`UTC+7`) — ví dụ hôm nay ngày 23/12 sẽ tìm thư mục bắt đầu bằng `23dec` hoặc `23DEC` (tự động bỏ qua phần chữ chủ đề phía sau) — lấy **toàn bộ hình ảnh trong thư mục ngày đó theo đúng thứ tự slide `1 → N`** và đẩy sang **Hộp thư nháp TikTok (Inbox Draft)** lúc **07:30 sáng hàng ngày** bằng **GitHub Actions**.

Sau khi GitHub Actions đẩy xong, điện thoại của bạn nhận thông báo trong **App TikTok → Hộp thư (Inbox)** → bạn chỉ cần bấm vào bản nháp, chọn nhạc trending và bấm **Đăng** (3–5 giây).

---

## Cấu trúc thư mục

```text
tiktok-auto-poster/
├── .github/workflows/post-tiktok.yml   # Lịch chạy tự động 07:30 VN hàng ngày (+ 07:52 chạy bù)
├── scripts/
│   ├── post_to_tiktok.py               # Khớp thư mục ngày, gia hạn OAuth & đẩy toàn bộ ảnh sang TikTok
│   ├── sync_media.py                   # Đồng bộ thư mục ngày (23dec...) & chuyển PNG -> JPG chuẩn TikTok
│   └── get_tiktok_token.py             # Chạy 1 lần trên máy để lấy TIKTOK_REFRESH_TOKEN
├── media/                              # Chứa các thư mục ngày đã chuẩn hóa JPG gọn nhẹ (14dec .. 29dec...)
├── sync_and_push.bat                   # Nhấp đúp khi thêm thư mục ngày mới để tự đồng bộ & git push
├── index.html / terms.html / privacy.html / callback.html  # Trang tĩnh phục vụ xác minh URL & OAuth TikTok
├── .nojekyll                           # Giúp GitHub Pages phục vụ thẳng file ảnh & file .txt xác minh
└── posted_log.json                     # Lưu lịch sử ngày đã gửi để chống gửi trùng
```

## Điểm kỹ thuật quan trọng đã được xử lý tự động

1. **Khớp thư mục ngày thông minh (`23dec`, `23DEC`, `05jan`, `5jan`...)**: Không phân biệt chữ hoa/thường và bỏ qua hoàn toàn phần chữ phía sau tên ngày.
2. **Tự động chuyển `.png` sang `.jpg` đúng thứ tự slide `1 → 5`**:
   - TikTok Photo API (`PHOTO` + `PULL_FROM_URL`) **chỉ nhận ảnh `.jpg` / `.webp` và từ chối `.png`**.
   - `sync_media.py` tự sắp xếp đúng thứ tự (`STT17_Anh_1..5`, `1..5`, `...1..5`), chuyển sang `.jpg` sắc nét và giảm dung lượng ~15 lần (từ ~280 MB xuống gọn nhẹ) để repo GitHub luôn mượt.
   - Kể cả khi bạn upload trực tiếp thư mục `.png` lên thẳng `media/` trên giao diện web GitHub, workflow vẫn tự chuẩn hóa sang `.jpg` trước khi gửi qua TikTok.
3. **Tự xoay vòng & mã hóa Refresh Token 365 ngày (`token_vault.json`)**:
   - Access Token của TikTok hết hạn sau 24 giờ và mỗi lần làm mới TikTok sẽ cấp Refresh Token mới.
   - Script tự gia hạn mỗi ngày và mã hóa Refresh Token mới bằng **AES-256-GCM** (khóa dẫn xuất từ `TIKTOK_CLIENT_SECRET`) vào `token_vault.json` — hoàn toàn an toàn ngay cả trên repo Public.

---

## Hướng dẫn cài đặt lần đầu (chỉ làm 1 lần ~5 phút)

### Bước 1: Tạo repo trên GitHub và đẩy code lên

1. Tạo một repo **Public** mới trên GitHub tên là `tiktok-auto-poster` (để dùng GitHub Pages miễn phí cho TikTok tải ảnh).
2. Mở PowerShell chạy:
   ```powershell
   cd "g:\My Drive\OnVisa Marketing\tiktok-auto-poster"
   git remote add origin https://github.com/namduong013/tiktok-auto-poster.git
   git push -u origin main
   ```
3. Bật **GitHub Pages**:
   - Vào repo trên GitHub → **Settings** → **Pages**.
   - Mục **Build and deployment → Source**: chọn **Deploy from a branch**.
   - Chọn nhánh **`main`** và thư mục **`/ (root)`** → bấm **Save**.
   - Chờ ~1 phút để link `https://namduong013.github.io/tiktok-auto-poster/` hoạt động.

---

### Bước 2: Tạo App trên TikTok Developer Portal (chế độ Sandbox — chạy ngay không cần chờ duyệt!)

1. Đăng nhập [https://developers.tiktok.com/](https://developers.tiktok.com/) → **Manage apps** → **Connect an app**.
2. Để dùng ngay cho kênh TikTok của bạn mà **không cần chờ TikTok xét duyệt App Audit**, hãy gạt sang chế độ **Sandbox** (hoặc tạo Sandbox trong app):
   - **Terms of Service URL**: `https://namduong013.github.io/tiktok-auto-poster/terms.html`
   - **Privacy Policy URL**: `https://namduong013.github.io/tiktok-auto-poster/privacy.html`
   - **Platforms**: bật **Web** → điền `https://namduong013.github.io/tiktok-auto-poster/`
3. Trong mục **Sandbox Settings → Target Users**: bấm **Add Target User** và đăng nhập tài khoản TikTok mà bạn muốn nhận bản nháp hàng ngày.
4. Thêm 2 Products vào App:
   - **Login Kit**: ở mục **Redirect URI**, điền:
     `https://namduong013.github.io/tiktok-auto-poster/callback.html`
   - **Content Posting API**: bật quyền `video.upload`.
5. **Xác minh URL Prefix (bắt buộc để TikTok tải ảnh qua `PULL_FROM_URL`)**:
   - Vào mục **URL properties** (hoặc nút **Verify** cạnh URL) → chọn **URL prefix**.
   - Nhập: `https://namduong013.github.io/tiktok-auto-poster/`
   - Tải file chữ ký `.txt` mà TikTok cung cấp, bỏ thẳng vào thư mục gốc `g:\My Drive\OnVisa Marketing\tiktok-auto-poster\`, rồi đẩy lên GitHub:
     ```powershell
     cd "g:\My Drive\OnVisa Marketing\tiktok-auto-poster"
     git add *.txt
     git commit -m "chore: add TikTok URL verification file"
     git push
     ```
   - Chờ ~30 giây rồi quay lại trang TikTok bấm **Verify** → báo xanh **Verified** là xong!

---

### Bước 3: Lấy `TIKTOK_REFRESH_TOKEN` và thêm vào GitHub Secrets

1. Chạy lệnh sau trên máy tính:
   ```powershell
   cd "g:\My Drive\OnVisa Marketing\tiktok-auto-poster"
   python scripts/get_tiktok_token.py
   ```
2. Nhập `Client Key` và `Client Secret` (lấy trong trang App của TikTok) → trình duyệt sẽ mở trang ủy quyền TikTok → bấm **Continue / Authorize** → bấm nút **Copy mã Code** trên trang `callback.html` và dán lại vào cửa sổ lệnh.
3. Mở GitHub Repo → **Settings → Secrets and variables → Actions → New repository secret**, thêm đúng 3 Secrets mà công cụ vừa in ra:
   - `TIKTOK_CLIENT_KEY`
   - `TIKTOK_CLIENT_SECRET`
   - `TIKTOK_REFRESH_TOKEN`

---

### Bước 4: Test thử ngay trên GitHub Actions

- Vào tab **Actions** → chọn **Daily Send Photos to TikTok Draft (07:30 VN)** → bấm **Run workflow**:
  - Test không gửi thật: điền `date = 23dec`, `dry_run = true`.
  - Test đẩy thật về điện thoại ngay lập tức: điền `date = 23dec`, `dry_run = false`.
- Mở app **TikTok** trên điện thoại → vào tab **Hộp thư (Inbox)** → mở thông báo bản nháp mới chứa đủ 5 tấm hình của ngày `23dec`, chọn nhạc và bấm **Đăng**!

---

## Cách thêm các ngày mới về sau (vd: `30dec`, `31dec`, `01jan`...)

- **Cách 1 (Nhanh nhất trên máy tính)**: Bạn cứ tạo thư mục `30dec ...`, `31dec ...` ở ngoài `g:\My Drive\OnVisa Marketing` như hiện tại, sau đó nhấp đúp file **`sync_and_push.bat`** trong `tiktok-auto-poster`. Script sẽ tự chuyển sang `.jpg` và đẩy lên GitHub.
- **Cách 2 (Upload trực tiếp trên web GitHub)**: Bạn có thể kéo thả nguyên thư mục `30dec ...` (kể cả ảnh `.png`) vào trong thư mục `media/` trên web GitHub. Đến giờ chạy, GitHub Actions sẽ tự chuẩn hóa sang `.jpg` rồi đẩy qua TikTok.

## Đổi giờ đẩy nháp hàng ngày

Mở `.github/workflows/post-tiktok.yml` và chỉnh dòng `cron` (giờ UTC = giờ Việt Nam trừ đi 7 tiếng):
- Hiện tại: `'30 0 * * *'` = **07:30 sáng giờ Việt Nam** (kèm mốc dự phòng `'52 0 * * *'` = 07:52 sáng, tự bỏ qua nếu 07:30 đã gửi thành công).
