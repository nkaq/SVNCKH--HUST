# BỘ MÃ NGUỒN IT2 WEEK 04 - DỰ ÁN SVNCKH HUST
**Chức năng**: Pipeline trích xuất 50 Features, Lớp lọc chất lượng QC, Chống rò rỉ dữ liệu (Leakage-Safe) & Healthy Baseline.
**Trạng thái**: V0.2-PROPOSED (PC_REFERENCE_DRAFT / AWAITING_CROSS_TEAM_REVIEW)

> Workspace ở trạng thái **PROPOSED**, chờ review liên nhóm. `sync_tolerance_us` đang **PENDING** theo D05 và hợp đồng timebase chung. `ttl_sec` đang **PENDING** theo hợp đồng chung, chưa được gán Decision ID chính thức. `bands_config`, `spectral_search_band_hz` và `current_search_band_hz` đang chờ MS2 + IT2 + EE2/ME1 review.
> `min_coverage`, `pulses_per_revolution` và `harmonic_tol_hz` cũng đang **PENDING**. Các tham số này cần được cấu hình tường minh. G05/G06/G07 cần review và bằng chứng từ dữ liệu thực.

---

## 1. Cấu trúc nộp review trong repository

```text
Repository root/
├── docs/reports/IT2_FEATURE_REGISTRY_F01_F50.md
└── ml/
    ├── features/
    ├── preprocessing/
    ├── baselines/
    ├── tests/
    ├── scripts/
    ├── requirements-it2-week04.txt
    └── IT2_WEEK04_README.md
```
Dữ liệu demo được tạo trong `tmp/it2_week04/` (đã được root `.gitignore` bỏ qua). Các lệnh dưới đây chạy tại root repository.


---

## 2. Quy tắc QC timebase (tóm tắt, chi tiết ở registry mục 3)

| Sự kiện trong window | `is_valid` | `status` |
|:---|:---:|:---|
| Liên tục | True | `VALID` |
| Timestamp/sample_index trùng, timestamp đi lùi, reboot/reset, đổi session | False | `QC_FAILED_TIMEBASE` |
| Mất mẫu, chưa có `min_coverage` | False | `QC_FAILED_GAP` |
| Mất mẫu, coverage ≥ `min_coverage` | True | `QC_WARNING_GAP` (không bao giờ `VALID`) |
| Mất mẫu, coverage < `min_coverage` | False | `QC_FAILED_COVERAGE` |

Pipeline trích feature không tự kiểm QC: window `is_valid=False` không được đưa vào `extract_all_50_features()`.

---

## 3. Cách chạy kiểm thử tự động (Pytest)

Mở Terminal tại root repository trong VS Code và gõ:
```powershell
python -m pip install -r ml/requirements-it2-week04.txt
python -m pytest ml/tests/ -v
```
Kết quả pytest trên dữ liệu synthetic xác nhận hành vi của bản tham chiếu PC. G05/G06/G07 cần review liên nhóm và dữ liệu thực từ EE2.

Sinh lại dữ liệu mô phỏng và chạy demo:
```powershell
python ml/scripts/generate_synthetic_dataset.py
python ml/scripts/demo_extract_features.py
```

Git bỏ qua CSV do script tạo, cache Python và cache pytest.

## 4. Cấu hình và phạm vi đánh giá

- F33 chọn tần số có PSD dòng AC một phía lớn nhất trong `config["current_search_band_hz"] = (f_lo, f_hi)`. Dải đóng, loại DC và giới hạn ở Nyquist. Cận trên `None` chọn Nyquist. Dải cho hệ đo thực tế đang chờ review.
- Split mặc định gom theo `recording_id`. Ví dụ, `leakage_safe_split(manifest, group_by=("motor_id", "setup_id", "session_id"))` còn giữ mọi bản ghi chia sẻ bất kỳ ID đã chọn trong cùng một tập. Manifest cần ID chuỗi hoặc số nguyên có phạm vi toàn cục trong từng trường. Tỷ lệ áp dụng theo số nhóm liên kết, nên số window có thể lệch tỷ lệ và tập nhỏ có thể rỗng. Chia tập trước khi tạo sliding windows.
- Healthy baseline là prototype theo RPM. Gọi `HealthyBaselineModel(rpm_bin_width=...)` và `score_anomaly(..., threshold_z=...)` với tham số tường minh. Fit trên mẫu khỏe thuộc tập train. Mỗi feature trong từng RPM bin cần ít nhất hai quan sát hợp lệ và độ lệch chuẩn dương. Kết quả `NO_SCORABLE_FEATURES` biểu thị thiếu feature có thể chấm điểm.

## 5. Handoff và giới hạn

Bản cập nhật giữ thuật toán và test từ ZIP mới, đồng thời giữ cấu trúc repository và nơi lưu CSV demo. `pyproject.toml` của workspace độc lập không được đưa vào root repository; chạy pytest bằng path tường minh. Các Decision ID được đối chiếu với Week04; không xem các tham số demo là đã phê duyệt. F33 dùng PSD một phía; Feature Contract vẫn cần MS2 xác nhận.
