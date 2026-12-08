# HƯỚNG DẪN CÀI ĐẶT, TỐI ƯU MAX SETTING & FIX LỖI — 2T RAINSOUND STUDIO v3.2

Tài liệu này hướng dẫn đầy đủ từ **A đến Z** cách chuẩn bị môi trường bắt buộc, cài đặt ứng dụng **2T Rainsound Studio** (bản mã nguồn & bản `.exe` di động), kích hoạt **Max Setting (`Turbo` 120Hz + Đa GPU + MSAA 2x + NVDEC/NVENC)** và xử lý mọi lỗi khởi động hoặc lỗi vận hành có thể gặp trên Windows 10/11 Desktop.

---

## MỤC LỤC

1. [Danh sách phần mềm BẮT BUỘC & KHUYẾN NGHỊ cài sẵn](#1-danh-sách-phần-mềm-bắt-buộc--khuyến-nghị-cài-sẵn)
2. [Hướng dẫn cài đặt từng bước (Mã nguồn & Bản EXE di động)](#2-hướng-dẫn-cài-đặt-từng-bước)
3. [Hướng dẫn thiết lập MAX SETTING (Mượt tối đa 120Hz + Đa GPU + MSAA 2x)](#3-hướng-dẫn-thiết-lập-max-setting)
4. [Cẩm nang FIX LỖI khởi động & lỗi vận hành (A → Z)](#4-cẩm-nang-fix-lỗi-khởi-động--lỗi-vận-hành)
5. [Lệnh tự kiểm tra sức khỏe hệ thống trong 5 giây (Quick Health Check)](#5-lệnh-tự-kiểm-tra-sức-khỏe-hệ-thống-trong-5-giây)
6. [Bảng phím tắt cứu hộ & tăng tốc thao tác](#6-bảng-phím-tắt-cứu-hộ--tăng-tốc-thao-tác)

---

## 1. Danh sách phần mềm BẮT BUỘC & KHUYẾN NGHỊ cài sẵn

Để **2T Rainsound** chạy ổn định, không văng lỗi và đạt hiệu suất tối đa (render nhanh bằng phần cứng + giao diện Kính Lỏng macOS Tahoe mượt 60–120Hz), máy tính Windows cần có các thành phần sau:

| Thành phần | Mức độ | Phiên bản chuẩn | Cách cài nhanh / Lưu ý quan trọng |
| :--- | :---: | :--- | :--- |
| **Hệ điều hành** | **Bắt buộc** | Windows 10 (20H1+) hoặc Windows 11 **64-bit** | Không hỗ trợ Windows 32-bit hoặc Windows 7/8. |
| **Microsoft Visual C++ Redistributable (x64)** | **Bắt buộc** | 2015–2022 (64-bit) | Cần thiết cho `PySide6` (Qt6), `numpy`, `scipy`, `soundfile`. Chạy PowerShell: `winget install Microsoft.VCRedist.2015+.x64` |
| **FFmpeg & FFprobe (Full Build)** | **Bắt buộc** | Bản có `libx265`, `hevc_nvenc`, `hevc_qsv`, `cuda`, `d3d11va` | **Cách 1 (khuyên dùng):** `winget install Gyan.FFmpeg` rồi **mở lại cửa sổ Terminal/máy**. <br>**Cách 2 (di động):** Chép `ffmpeg.exe` và `ffprobe.exe` vào thư mục `bin\` ngay trong thư mục ứng dụng. |
| **Python (64-bit)** | **Bắt buộc** *(bản mã nguồn)* | **Python 3.10 – 3.14 (64-bit)** | Tải tại `https://www.python.org/downloads/`. **QUAN TRỌNG:** Bắt buộc tích chọn **"Add python.exe to PATH"** ở màn hình đầu tiên khi cài! *(Không cần cài Python nếu dùng bản đóng gói `2T_Rainsound.exe`).* |
| **Driver Card Đồ Họa (GPU)** | **Bắt buộc cho Max Setting** | NVIDIA >= 530+ / Intel Arc & UHD mới nhất / AMD Adrenalin mới nhất | Bắt buộc cập nhật để bật **MSAA 2x OpenGL 3D**, **NVDEC (giải mã video CUDA)**, **NVENC (`hevc_nvenc`)** và **Đa GPU (`multi_gpu`)**. |
| **Thư viện Python nội bộ** | **Tự động** | Theo `requirements.txt` | `install.bat` sẽ tự tạo `.venv` và cài: `PySide6`, `QtAwesome`, `numpy`, `scipy`, `soundfile`, `pillow`, `pyinstaller`. |
| **RAM & Ổ cứng khuyến nghị** | Khuyến nghị | RAM >= 8GB (Max Setting: 16GB+), SSD còn trống >= 20GB | Xuất video 4K / 8–10 giờ cần ổ SSD có tốc độ ghi tốt để đóng gói MP4 nhanh. |

### Lệnh cài nhanh toàn bộ phần mềm nền bằng `winget` (Windows 10/11)

Mở **PowerShell** (hoặc **Windows Terminal**) và chạy từng lệnh sau:

```powershell
# 1. Cài Microsoft Visual C++ Redistributable 2015-2022 (x64)
winget install --id Microsoft.VCRedist.2015+.x64 -e

# 2. Cài FFmpeg + FFprobe bản đầy đủ (có NVENC, QSV, AMF, CUDA, libx265)
winget install --id Gyan.FFmpeg -e

# 3. Cài Python 3.12 (64-bit) nếu máy chưa có Python (chỉ cần khi chạy bản mã nguồn)
winget install --id Python.Python.3.12 -e
```

> **Lưu ý sau khi chạy `winget`:** Hãy **đóng toàn bộ cửa sổ PowerShell / CMD** và mở lại (hoặc khởi động lại máy 1 lần) để Windows cập nhật biến môi trường `PATH`.

---

## 2. Hướng dẫn cài đặt từng bước

### Cách A: Cài đặt 1-Click từ bản mã nguồn (Tự động cài thiếu mọi thứ)

1. Giải nén / sao chép thư mục `auto_rain_asmr` vào ổ đĩa gọn gàng (khuyên dùng đường dẫn ngắn như `D:\2T_Rainsound\`, tránh thư mục hệ thống `C:\Program Files\` vì hạn chế quyền ghi).
2. Nhấp đúp chạy **`install.bat`** *(hoặc nhấp đúp thẳng **`run.bat`** — nếu chưa có `.venv`, `run.bat` sẽ tự gọi `install.bat` rồi mở app luôn!)*:
   - Script 6 bước tự động 100%:
     1. Tự kiểm tra & cài **Visual C++ Redistributable 2015–2022 (x64)** nếu máy mới chưa có.
     2. Tự dò **Python 3.10+** (kể cả khi quên tích PATH) hoặc tự cài **Python 3.12 64-bit** qua `winget`.
     3. Tự dò **FFmpeg + FFprobe** (`bin\` / `PATH`) hoặc tự cài **Gyan.FFmpeg Full Build** qua `winget`.
     4. Tạo môi trường ảo độc lập `.venv` và cài nhanh thư viện (hỗ trợ cả `uv` siêu tốc, `--prefer-binary` và thư mục `wheels\` offline nếu có).
     5. Khởi tạo Icon mưa, mũi tên UI, Font, âm thanh mẫu & tự đăng ký **GPU rời High Performance** trên Windows Graphics Settings.
     6. Tự kiểm tra toàn vẹn hệ thống + quét sẵn phần cứng Đa GPU.
3. Nhấp đúp **`run.bat`** để mở **2T Rainsound Studio**.

---

### Cách B: Bản Portable All-in-One EXE — Chạy ngay trên máy Desktop khác (NHANH NHẤT, KHÔNG CẦN CÀI PYTHON HAY FFMPEG!)

1. Trên máy gốc, nhấp đúp **`build_exe.bat`**:
   - Tự động đóng gói `2T_Rainsound.exe` kèm toàn bộ `PySide6 OpenGL`, `QtAwesome`, `libsndfile`, `assets/`, `config/` sạch (không dính cache máy cũ), **tự nhúng sẵn `bin\ffmpeg.exe` + `bin\ffprobe.exe`**, tạo sẵn `Cai_Dat_Nhanh_Tren_May_Moi.bat`, `Chay_Che_Do_An_Toan.bat`, file hướng dẫn này và đóng gói thành **`dist\2T_Rainsound_Portable_Win64.zip`**.
2. Chép **`dist\2T_Rainsound_Portable_Win64.zip`** (hoặc thư mục `dist\2T_Rainsound\`) sang bất kỳ máy Windows 10/11 Desktop nào khác → giải nén.
3. Nhấp đúp **`Cai_Dat_Nhanh_Tren_May_Moi.bat`**:
   - Tự kiểm tra/cài VC++ x64 (nếu thiếu), tự đăng ký **GPU rời High Performance**, tự tạo biểu tượng **`2T Rainsound Studio`** ngoài màn hình Desktop, và mở ứng dụng chạy **Max Setting Đa GPU** ngay lập tức! *(Hoặc mở trực tiếp `2T_Rainsound.exe` chạy ngay không cần cài đặt gì).*

---

## 3. Hướng dẫn thiết lập MAX SETTING

Để tận dụng **100% sức mạnh phần cứng** (màn hình 120Hz, card rời NVIDIA GeForce GPU 1 xử lý 3D MSAA 2x + NVDEC giải mã + render Đa GPU song song):

### Bước 1: Bật tần số quét tối đa của màn hình trên Windows
1. Mở **Windows Settings** → **System** → **Display** → **Advanced display** *(Cài đặt hiển thị nâng cao)*.
2. Ở mục **Choose a refresh rate**, chọn tần số cao nhất màn hình hỗ trợ (**120 Hz** / **144 Hz** / **60 Hz**).

### Bước 2: Gán ứng dụng chạy trên GPU rời NVIDIA GeForce (High Performance)
Giúp khung xem trước 16:9 bật **OpenGL 3D MSAA 2x** sắc nét và hiệu ứng **Kính Lỏng macOS Tahoe** luôn đạt 120 FPS mượt tuyệt đối:
1. Mở **Windows Settings** → **System** → **Display** → **Graphics** *(Đồ họa)*.
2. Nhấn **Browse** *(Duyệt)* và trỏ đến:
   - Bản mã nguồn: `<thư_mục_app>\.venv\Scripts\python.exe` (và `pythonw.exe` nếu có).
   - Bản EXE: `<thư_mục_app>\2T_Rainsound.exe`.
3. Nhấn vào mục vừa thêm → chọn **Options** → tích **High performance (NVIDIA GeForce ...)** → **Save**.

### Bước 3: Bật cấu hình đồ họa `Turbo` và Bộ mã hóa `Đa GPU` trong ứng dụng
1. Mở **2T Rainsound Studio**.
2. Nhấn nút **Bố cục ô** trên thanh trên cùng (hoặc nhấn phím tắt **`Ctrl + L`**):
   - Chọn **Cấu hình Đồ họa**: **`Turbo`** (tự mở khóa Auto 120Hz, hoạt ảnh `1.00x`, nền Kính Lỏng `320×180`, khúc xạ quang học theo chuột, MSAA 2x).
   - Tần số quét giao diện: **`Tự động (Theo màn hình)`** hoặc **`120 Hz`**.
   - Tỷ lệ hoạt ảnh cửa sổ: **`1.00x`** (hoặc `0.75x` nếu thích mở/đóng nhanh gọn hơn).
3. Ở mục **Bộ mã hóa Video (Encoder)** trên thanh cài đặt:
   - Mặc định ứng dụng tự chọn **`Đa GPU (Tối đa / X luồng)`** để khai thác **100% toàn bộ các GPU hiện có trên máy đích**:
     - **Workstation 2+ card NVIDIA:** tự động gán riêng `-gpu 0`, `-gpu 1`… chạy song song tới 4 luồng NVENC + GPU phụ.
     - **NVIDIA (>= 6GB VRAM) + Intel QuickSync / AMD:** chạy song song **3 luồng GPU** (2 phiên NVENC + 1 phiên Intel QSV/AMD AMF).
     - **1 card NVIDIA rời / AMD Radeon / Intel QuickSync:** tự mở **2–3 luồng mã hóa phần cứng song song** tương ứng VRAM & số nhân CPU.
     - **Chỉ có CPU (`libx265`):** tự chạy song song 2 luồng khi máy có >= 8 luồng CPU.
     - **Tự động dự phòng khi lỗi GPU:** nếu 1 phiên GPU bị bận/giới hạn driver, hệ thống tự chuyển sang bộ mã hóa khỏe mạnh kế tiếp để lô xuất không bị gián đoạn.
   - Khi chuyển thư mục app sang máy Desktop khác, ứng dụng **tự nhận diện dấu vân tay thiết bị (`machine_fingerprint`)**, tự làm mới cache GPU, tự chọn lại Cấu hình Đồ họa (`Cơ bản` / `Mượt` / `Turbo`), tần số quét màn hình (`30–120Hz`) và chế độ Đa GPU tối ưu nhất cho máy mới!
4. Nhấn **`F5`** nếu vừa đổi driver hoặc gắn thêm màn hình/GPU để ứng dụng quét lại phần cứng tức thì. *(Kéo cửa sổ sang màn hình khác như 60Hz ↔ 120/144Hz cũng sẽ tự đồng bộ lại tần số quét ngay lập tức).*

### Bảng chọn nhanh 3 chế độ Đồ họa theo cấu hình máy

| Chế độ | Phù hợp với thiết bị | Tần số UI | Hoạt ảnh | Kính Lỏng & Khúc xạ | Mức tải GPU nhàn rỗi |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **`Cơ bản`** | PC văn phòng cũ, laptop không card rời, máy yếu / chạy qua Remote Desktop | 30 Hz | 0.50x | Tắt sóng nền & khúc xạ | ~0% (siêu nhẹ) |
| **`Mượt`** | Laptop mỏng nhẹ, máy có Intel UHD/Iris Xe hoặc card rời tầm trung | 60 Hz | 0.75x | Sóng nền `240×135` + Khúc xạ mượt | Rất thấp |
| **`Turbo`** *(Max Setting)* | Desktop / Laptop gaming có card rời **NVIDIA GeForce / AMD / màn 120Hz+** | Tự động tới 120 Hz | 1.00x | Sóng nền `320×180` + Khúc xạ + **MSAA 2x** + **Đa GPU** | Tối ưu cho GPU rời |

---

## 4. Cẩm nang FIX LỖI khởi động & lỗi vận hành

### Lỗi 1: `[LOI] Khong tim thay Python 3.10+ tren he thong!` hoặc `python is not recognized`
- **Nguyên nhân:** Máy chưa cài Python, cài bản cũ hơn 3.10, hoặc quên tích **"Add python.exe to PATH"** khi cài.
- **Cách sửa:**
  1. Gỡ bản Python cũ (nếu < 3.10) trong *Apps & Features*.
  2. Tải **Python 3.12 (64-bit)** từ `python.org` (hoặc chạy `winget install Python.Python.3.12`).
  3. Khi cài bằng bộ cài `.exe` từ `python.org`, **BẮT BUỘC tích dấu ✔ vào ô `Add python.exe to PATH`** ở góc dưới cửa sổ cài đặt.
  4. Mở cửa sổ CMD/PowerShell mới, gõ `python --version` thấy `Python 3.1x.x` là thành công, rồi chạy lại **`install.bat`**.

---

### Lỗi 2: Chạy `install.bat` báo `[LOI] Cai dat thu vien that bai` (lỗi `pip`)
- **Nguyên nhân:** Mất mạng/chặn proxy, dùng nhầm Python 32-bit, hoặc thư mục `.venv` bị cài dở dang bị lỗi.
- **Cách sửa:**
  1. Kiểm tra Python phải là bản **64-bit**: chạy `python -c "import struct; print(struct.calcsize('P')*8, 'bit')"` → phải ra **`64 bit`**.
  2. Xóa hoàn toàn thư mục **`.venv`** (nếu đang tồn tại bị hỏng).
  3. Tạm tắt VPN / Proxy (nếu có) và chạy lại **`install.bat`**.
  4. Nếu mạng công ty chặn SSL, có thể chạy thủ công trong thư mục app:
     ```powershell
     .venv\Scripts\python.exe -m pip install --prefer-binary --trusted-host pypi.org --trusted-host files.pythonhosted.org -r requirements.txt
     ```

---

### Lỗi 3: Văng app báo thiếu DLL (`VCRUNTIME140.dll`, `MSVCP140.dll`, `DLL load failed while importing QtWidgets` hoặc `Could not load the Qt platform plugin "windows"`)
- **Nguyên nhân:** Máy Windows mới cài lại chưa có **Microsoft Visual C++ Redistributable 2015–2022 (x64)**, hoặc thư mục chứa app có ký tự đặc biệt quá dài / file bị trình diệt virus cách ly.
- **Cách sửa:**
  1. Cài đặt **Visual C++ Redistributable 2015–2022 (x64)**:
     ```powershell
     winget install --id Microsoft.VCRedist.2015+.x64 -e
     ```
     *(Hoặc tải trực tiếp từ trang chủ Microsoft: tìm `vc_redist.x64.exe`).*
  2. Khởi động lại máy tính.
  3. Nếu vẫn lỗi `Qt platform plugin`: xóa thư mục `.venv` và chạy lại `install.bat` (với bản EXE, hãy giải nén lại file gốc vào thư mục không bị Antivirus khóa, ví dụ `D:\2T_Rainsound\`).

---

### Lỗi 4: Mở app bị **màn hình đen, màn hình trắng, nhấp nháy hoặc tự tắt ngay lập tức** (Crash OpenGL / Driver GPU)
- **Nguyên nhân:** Driver card đồ họa quá cũ, xung đột OpenGL 3D MSAA 2x, hoặc đang điều khiển máy từ xa qua Remote Desktop (RDP) không có tăng tốc OpenGL.
- **Cách sửa tức thì (Chế độ An Toàn — Safe Mode):**
  - **Bản mã nguồn:** Mở CMD/PowerShell tại thư mục app và chạy:
    ```bat
    run.bat --safe
    ```
  - **Bản EXE:** Nhấp đúp vào file **`Chay_Che_Do_An_Toan.bat`** ngay cạnh `2T_Rainsound.exe`.
  - *Tác dụng:* Tự động chuyển Qt sang `QT_OPENGL=software` và đưa giao diện về chế độ **`Cơ bản`** để app mở lên ổn định 100%.
- **Cách sửa triệt để để chạy lại chế độ bình thường / Turbo:**
  1. Cập nhật Driver mới nhất từ trang chủ **NVIDIA / Intel / AMD** (chọn *Clean Installation* nếu cần).
  2. Khởi động lại Windows rồi chạy lại `run.bat` / `2T_Rainsound.exe` bình thường.

---

### Lỗi 5: Ứng dụng báo **`THIẾU FFMPEG`** hoặc không thể xem trước / xuất video
- **Nguyên nhân:** Chưa cài `ffmpeg`/`ffprobe`, hoặc đã cài nhưng chưa khởi động lại terminal/Windows, hoặc chỉ có `ffmpeg.exe` mà thiếu `ffprobe.exe`.
- **Cách sửa (chọn 1 trong 2 cách):**
  - **Cách 1 (Toàn hệ thống):** Chạy PowerShell:
    ```powershell
    winget install --id Gyan.FFmpeg -e
    ```
    Sau đó **đóng app và mở lại** (nếu vẫn không nhận, đăng xuất/khởi động lại Windows để nạp lại `PATH`).
  - **Cách 2 (Không cần chỉnh PATH — Portable):** Tải gói `ffmpeg-release-essentials.zip` (từ `gyan.dev/ffmpeg/builds/`), giải nén lấy 2 file **`ffmpeg.exe`** và **`ffprobe.exe`**, chép thẳng vào thư mục **`bin\`** bên trong thư mục **2T Rainsound** (`auto_rain_asmr\bin\ffmpeg.exe` hoặc `dist\2T_Rainsound\bin\ffmpeg.exe`). Mở lại app sẽ nhận ngay lập tức!

---

### Lỗi 6: Có card rời NVIDIA / Intel nhưng app không hiện `hevc_nvenc` / `hevc_qsv` / `Đa GPU` (hoặc copy app sang máy mới bị sai cấu hình GPU)
- **Nguyên nhân:** Driver GPU cũ chưa hỗ trợ NVENC/CUDA mới, bản FFmpeg thiếu codec phần cứng, hoặc file cache `config\gpu_cache.json` từ máy cũ chưa được quét lại.
- **Cách sửa:**
  1. Trong ứng dụng, nhấn phím **`F5`** để ép quét lại toàn bộ phần cứng GPU & bộ mã hóa.
  2. Nếu vẫn chưa nhận: đóng app → xóa file **`config\gpu_cache.json`** → mở lại app (app sẽ tự quét mới sạch sẽ).
  3. Kiểm tra FFmpeg có hỗ trợ NVENC không bằng lệnh:
     ```powershell
     ffmpeg -hide_banner -encoders | Select-String "hevc_"
     ```
     Nếu thấy `hevc_nvenc` / `hevc_qsv` / `hevc_amf` là FFmpeg chuẩn; nếu không thấy, hãy thay bằng bản **Gyan.FFmpeg**.
  4. Cập nhật **NVIDIA Game Ready / Studio Driver** bản mới nhất (yêu cầu Driver >= 530+ cho NVENC SDK hiện đại).

---

### Lỗi 7: Khởi động văng lỗi hoặc giao diện bị lệch / bị ẩn mất khung cửa sổ
- **Nguyên nhân:** File lưu bố cục hoặc cấu hình lần trước bị hỏng khi mất điện đột ngột, hoặc bạn vừa tháo bớt màn hình phụ khiến cửa sổ nổi nằm ngoài vùng hiển thị.
- **Cách sửa:**
  - Nếu app vẫn mở được: nhấn **`Ctrl + 0`** để khôi phục ngay toàn bộ tỷ lệ bố cục về chuẩn mặc định.
  - Nếu app không mở được: đóng app, vào thư mục **`config\`** và xóa các file tạm sau (app sẽ tự tạo lại bản sạch khi mở):
    - `config\ui_layout.json` *(lưu vị trí, tỷ lệ ô, cấu hình đồ họa)*
    - `config\gpu_cache.json` *(lưu cache dò phần cứng GPU)*
    - *(Chỉ xóa nếu nghi file danh sách batch bị lỗi)*: đổi tên `config\last_batch.json` thành `last_batch.bak.json` trước khi mở lại.

---

### Lỗi 8: Giao diện hơi giật/lag hoặc quạt GPU quay mạnh trên laptop/máy văn phòng
- **Nguyên nhân:** Đang để chế độ **`Turbo` (120Hz + Kính Lỏng 320×180 + Khúc xạ)** trên máy chỉ có card tích hợp yếu.
- **Cách sửa:**
  1. Nhấn **`Ctrl + L`** (hoặc nút **Bố cục ô**).
  2. Đổi **Cấu hình Đồ họa** sang **`Mượt`** (60Hz) hoặc **`Cơ bản`** (30Hz, tắt sóng nền & khúc xạ).
  3. Có thể kéo **Tỷ lệ hoạt ảnh cửa sổ** về **`0.50x`** để thao tác mở/đóng tức thì.

---

### Lỗi 9: Thiếu Icon mưa, mũi tên ô chọn, Font chữ hoặc âm thanh mẫu
- **Nguyên nhân:** Thư mục `assets\` bị xóa nhầm hoặc chưa khởi tạo đủ.
- **Cách sửa:** Chạy lệnh tái tạo toàn bộ tài nguyên gốc trong thư mục dự án:
  ```powershell
  .venv\Scripts\python.exe setup_assets.py
  ```
  Sau đó mở lại app (hoặc nhấn `F5`).

---

### Lỗi 10: Windows Defender chặn file EXE / Không ghi được video ra ổ đĩa / Không nghe thấy tiếng khi xem thử
- **Windows SmartScreen ("Windows protected your PC"):** Khi chạy `2T_Rainsound.exe` trên máy mới, nhấn **More info** → **Run anyway** (do file EXE tự đóng gói chưa ký chứng chỉ số thương mại).
- **Lỗi Permission Denied khi xuất video:** Không chọn thư mục đầu ra trong `C:\Windows\`, `C:\Program Files\` hoặc thư mục đang bị khóa bởi *Controlled Folder Access* của Windows Defender. Hãy chọn thư mục xuất ở `D:\Output_2T\` hoặc `Desktop\Output\`.
- **Không nghe thấy tiếng khi nhấn nút Phát / Nghe thử Audio:** Kiểm tra Windows Volume Mixer chưa mute ứng dụng, kiểm tra thiết bị loa mặc định của Windows đang bật, và thử chạy lại `.venv\Scripts\python.exe setup_assets.py` để bảo đảm có đủ file `.wav` mẫu.

---

## 5. Lệnh tự kiểm tra sức khỏe hệ thống trong 5 giây

Mở **PowerShell** ngay trong thư mục gốc `auto_rain_asmr`, sao chép và dán toàn bộ đoạn lệnh dưới đây để kiểm tra đồng loạt **Python, FFmpeg, GPU/NVENC/QSV và các thư viện lõi**:

```powershell
Write-Host "=== 2T RAINSOUND - QUICK HEALTH CHECK ===" -ForegroundColor Cyan

# 1. Kiem tra Python .venv
if (Test-Path ".\.venv\Scripts\python.exe") {
    .\.venv\Scripts\python.exe -c "import sys, platform; print('[OK] Python:', sys.version.split()[0], platform.architecture()[0])"
    .\.venv\Scripts\python.exe -c "import PySide6, qtawesome, numpy, scipy, soundfile, PIL; print('[OK] Core Python libs: PySide6', PySide6.__version__)"
} else {
    Write-Host "[THIEU] Chua co .venv -> Hay chay install.bat truoc!" -ForegroundColor Red
}

# 2. Kiem tra FFmpeg & FFprobe (uu tien bin\ neu co)
if (Test-Path ".\bin\ffmpeg.exe") { $env:PATH = "$((Resolve-Path .\bin).Path);$env:PATH" }
$ff = Get-Command ffmpeg -ErrorAction SilentlyContinue
$fp = Get-Command ffprobe -ErrorAction SilentlyContinue
if ($ff -and $fp) {
    Write-Host "[OK] FFmpeg:" $ff.Source -ForegroundColor Green
    $encs = (ffmpeg -hide_banner -encoders 2>$null | Select-String "hevc_(nvenc|qsv|amf)|libx265")
    Write-Host "[OK] HEVC Encoders phat hien:" -ForegroundColor Green
    $encs | ForEach-Object { Write-Host "    " $_.Line.Trim() }
} else {
    Write-Host "[THIEU] Khong tim thay ffmpeg/ffprobe -> Chay: winget install Gyan.FFmpeg" -ForegroundColor Red
}

# 3. Kiem tra GPU tren may
Write-Host "[INFO] Danh sach GPU:" -ForegroundColor Yellow
Get-CimInstance Win32_VideoController | ForEach-Object { Write-Host "    -" $_.Name "(Driver:" $_.DriverVersion ")" }

# 4. Kiem tra bo nhan dien phan cung cua 2T Rainsound
if (Test-Path ".\.venv\Scripts\python.exe") {
    .\.venv\Scripts\python.exe -c "from pathlib import Path; from engines.render.gpu_accelerator import probe_hardware_profile, format_gpu_header_badge, resolve_multi_gpu_workers; p = probe_hardware_profile(Path('.'), force_refresh=True); enc = p['encoder_info']; gpu = p['gpu_info']; dec = gpu.get('hw_decode', {}); workers = resolve_multi_gpu_workers(enc, gpu); print('[OK] Badge:', format_gpu_header_badge(p)[0], '| Slots:', len(workers), [w['label'] for w in workers], '| NVDEC(cuda):', dec.get('cuda'), '| D3D11VA:', dec.get('d3d11va'))"
}
```

---

## 6. Bảng phím tắt cứu hộ & tăng tốc thao tác

Bạn có thể nhấn **`F1`** bất cứ lúc nào trong ứng dụng để mở bảng tra cứu phím tắt đầy đủ:

| Phím tắt | Chức năng |
| :--- | :--- |
| **`F1`** | Mở bảng tra cứu toàn bộ Phím tắt & Thao tác nhanh |
| **`F5`** | Làm mới hàng chờ, nạp lại Kho Âm Thanh & **quét lại phần cứng GPU** |
| **`Ctrl + 0`** | **Khôi phục bố cục mặc định** (cứu hộ nhanh khi kéo lệch ô cửa sổ) |
| **`Ctrl + L`** | Mở bảng **Bố cục ô & Cấu hình Đồ họa (`Cơ bản` / `Mượt` / `Turbo`, 30–120Hz, 0.5x–1.0x)** |
| **`Ctrl + Lăn chuột`** | Zoom In / Zoom Out trực tiếp từng ô cửa sổ đang trỏ chuột |
| **`Ctrl + 1` / `Ctrl + 2`** | Bật / Ẩn cửa sổ nổi Kính Lỏng: Kho Âm Thanh / Kho Icon |
| **`Ctrl + J`** | Bật / Ẩn khung Nhật ký hệ thống & Tiến trình xuất (Log) |
| **`Ctrl + K`** | Kiểm tra hợp lệ toàn bộ lô trước khi render |
| **`Ctrl + Enter` / `F9`** | Bắt đầu xuất hàng loạt (Batch Render) |
| **`Ctrl + Shift + T` / `F6`** | Xuất thử nhanh 15 giây cho video đang chọn |
| **`Ctrl + T`** | Chụp ảnh Thumbnail độ phân giải gốc (1080p / 4K) |
| **`Ctrl + S`** | Lưu nhanh toàn bộ danh sách lô & bố cục |
| **`Space`** | Phát / Tạm dừng mô phỏng 16:9 & âm thanh |
