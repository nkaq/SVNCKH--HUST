# BẢN ĐẶC TẢ VÀ ĐỀ XUẤT 50 FEATURES (PROPOSED FEATURE SPECIFICATION F01–F50)
**Dự án**: Nghiên cứu Khoa học - Adaptive Multimodal TinyML cho chẩn đoán lỗi động cơ điện
**Phân hệ**: IT2 (Machine Learning & Data Processing Pipeline)
**Phiên bản**: V0.2-PROPOSED
**Trạng thái**: PC_REFERENCE_DRAFT / AWAITING_MS2_EE2_ME1_REVIEW
**Ngày cập nhật**: 2026-11-23
**Ghi chú quản trị (Governance)**:
Theo Week 04, **D05** bao gồm fs/ODR, filter, window, dung sai đồng bộ thời gian và quantization. **D08** bao gồm tập con feature chạy trên edge và quy trình kiểm chứng 50 feature/mô hình. **D09** bao gồm chuyển đổi contract, Project Update và ACK.

`sync_tolerance_us` đang **PENDING** theo D05 và hợp đồng timebase chung. `ttl_sec` đang **PENDING** theo hợp đồng chung, chưa được gán Decision ID chính thức. Các dải phổ `bands_config`, `spectral_search_band_hz` và `current_search_band_hz` đang chờ MS2 + IT2 + EE2/ME1 review. `min_coverage` vẫn đang **PENDING**. G05/G06/G07 cần review và bằng chứng từ dữ liệu thực.

---

## 1. NGUYÊN TẮC HỆ THỐNG & ĐƠN VỊ CHUẨN

1. **Đơn vị đo chuẩn (Standard SI Units)**:
   - **Gia tốc rung động (ADXL345)**: Đơn vị chuẩn là $\text{m/s}^2$ ($1\text{ g} = 9.80665\text{ m/s}^2$).
   - **Dòng điện (ACS724)**: Đơn vị Ampe ($\text{A}$).
   - **Tốc độ vòng quay (Hall/Encoder)**: Vòng/phút ($\text{RPM}$).
   - **Nhiệt độ (PT100, DHT22)**: Độ C ($^\circ\text{C}$).
   - **Độ ẩm (DHT22)**: Phần trăm (%RH).
   - **Tốc độ biến thiên nhiệt / độ ẩm**: Độ dốc chuẩn theo phút: $^\circ\text{C}/\text{min}$ và $\%RH/\text{min}$.
2. **Giả định Timebase (dẫn xuất từ ngữ nghĩa EE2; schema gói tin EE2 → IT2: PENDING cross-team agreement)**:
   - `sample_index`: Số nguyên không dấu 32-bit (`uint32_t`, tràn tại $2^{32} = 4,294,967,296$).
   - `timestamp_us`: Thời gian đơn điệu micro-giây (`uint64_t`).
   - Parser PC hiện tại là *reference window-level parser* (mảng đã quy đổi m/s², A), **không** phải adapter trực tiếp cho `SamplePacket` thô của EE2 (`sample_index, timestamp_us, x_raw, y_raw, z_raw, status_flags`). Không claim tương thích EE2 PR #24/#25 cho tới khi có adapter + thỏa thuận schema.
3. **Quy tắc Nghiêm ngặt về Dữ liệu và Tham số cấu hình (No Fabricated Defaults)**:
   - Thiếu metadata (`recording_id`, `session_id`) $\rightarrow$ Báo lỗi `QC_FAILED_MISSING_METADATA`.
   - Lệch độ dài giữa `sample_indices`, `timestamps_us` và các kênh tín hiệu $\rightarrow$ Báo lỗi `QC_FAILED_LENGTH_MISMATCH`.
   - Thiếu cấu hình đo lường (`pulses_per_revolution`, `ttl_sec`, `bands_config`, `sync_tolerance_us`, `harmonic_tol_hz`, `spectral_search_band_hz`, `current_search_band_hz`) $\rightarrow$ Trả về `NOT_COMPUTABLE` kèm lý do. Tuyệt đối không tự gán giá trị mặc định.
   - "Không có bin FFT trong dải" $\neq$ "năng lượng bằng 0": dải vượt Nyquist, dải không chứa bin nào hoặc dải cấu hình sai $\rightarrow$ `NOT_COMPUTABLE`, không bao giờ trả `0.0 VALID`.
4. **F49 Definition**:
   - Nhiệt độ và timestamp của cả hai luồng phải hữu hạn. Timestamp từng luồng phải tăng nghiêm ngặt. Chọn sự kiện ambient gần nhất tại hoặc trước mỗi timestamp motor và giữ cặp trong TTL dương hữu hạn.
   - $\text{F49} = \text{Median}\Big(\big\{ T_{\text{motor}}(t_i) - T_{\text{ambient\_causal}}(t_i) \mid \forall i \text{ hợp lệ} \big\}\Big)$.
5. **F50 Coherence & Synchronization**:
   - Bắt buộc cùng sampling grid (so sánh `fs_vib` và `fs_cur` với dung sai tương đối `1e-9`). Khác nhau $\rightarrow$ `NOT_COMPUTABLE (SAMPLING_RATE_MISMATCH)`. Chưa có contract alignment/resampling được duyệt (**PENDING**).
   - **Assumption ghép cặp theo chỉ số**: mẫu rung thứ $i$ ↔ mẫu dòng thứ $i$; yêu cầu cùng độ dài (khác độ dài $\rightarrow$ `NOT_COMPUTABLE (LENGTH_MISMATCH)`, không cắt âm thầm).
   - Bắt buộc kiểm tra đồng bộ thời gian thực: $\max(|t_{\text{vib}, i} - t_{\text{cur}, i}|) \le \text{sync\_tolerance\_us}$. Nếu lệch $\rightarrow$ `NOT_COMPUTABLE (SYNC_FAILED)`.
   - Timestamp từng luồng phải tăng nghiêm ngặt. Kiểm tra cả khoảng cách giữa hai mẫu liền kề và sai lệch tích lũy so với lưới tính từ timestamp đầu tiên. Dung sai đề xuất cho bản PC là giá trị nhỏ hơn giữa `sync_tolerance_us` (quy đổi sang giây) và một phần tư chu kỳ mẫu.
   - Phải có đủ dữ liệu để tạo ít nhất 3 segments trong phương pháp Welch ($N \ge 256$, $\text{nperseg} \le N/2$).

---

## 2. BẢNG MAPPING ĐỀ XUẤT 50 FEATURES (F01 – F50)

Các feature vector F04/F08/F12 và phổ F16–F24 yêu cầu ba trục cùng độ dài. Feature miền thời gian theo từng trục được đánh giá độc lập.

### NHÓM 1: RUNG ĐỘNG MIỀN THỜI GIAN (F01 – F15) — ADXL345 (Đơn vị: $\text{m/s}^2$)
*Tất cả tín hiệu gia tốc được khử DC/trọng trường: $x_{\text{dyn}} = x - \bar{x}$*

| ID | Tên Feature Đề Xuất | Sensor | Input Unit | Output Unit | Công thức toán học | Điều kiện NOT_COMPUTABLE | PC Status |
|:---|:---|:---|:---|:---|:---|:---|:---|
| **F01** | RMS Acceleration X | ADXL345 (X) | $\text{m/s}^2$ | $\text{m/s}^2$ | $\sqrt{\frac{1}{N}\sum (x_i - \bar{x})^2}$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F02** | RMS Acceleration Y | ADXL345 (Y) | $\text{m/s}^2$ | $\text{m/s}^2$ | $\sqrt{\frac{1}{N}\sum (y_i - \bar{y})^2}$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F03** | RMS Acceleration Z | ADXL345 (Z) | $\text{m/s}^2$ | $\text{m/s}^2$ | $\sqrt{\frac{1}{N}\sum (z_i - \bar{z})^2}$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F04** | Dynamic Vector RMS | ADXL345 (XYZ) | $\text{m/s}^2$ | $\text{m/s}^2$ | $\sqrt{\text{RMS}_X^2 + \text{RMS}_Y^2 + \text{RMS}_Z^2}$ | Một trong 3 trục lỗi | IMPLEMENTED |
| **F05** | Peak Acceleration X | ADXL345 (X) | $\text{m/s}^2$ | $\text{m/s}^2$ | $\max(\|x_i - \bar{x}\|)$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F06** | Peak Acceleration Y | ADXL345 (Y) | $\text{m/s}^2$ | $\text{m/s}^2$ | $\max(\|y_i - \bar{y}\|)$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F07** | Peak Acceleration Z | ADXL345 (Z) | $\text{m/s}^2$ | $\text{m/s}^2$ | $\max(\|z_i - \bar{z}\|)$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F08** | Vector Peak | ADXL345 (XYZ) | $\text{m/s}^2$ | $\text{m/s}^2$ | $\max(\sqrt{(x_i - \bar{x})^2 + (y_i - \bar{y})^2 + (z_i - \bar{z})^2})$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F09** | Crest Factor X | ADXL345 (X) | $\text{m/s}^2$ | Vô thứ nguyên | $\text{Peak}_X / \text{RMS}_X$ | $\text{RMS}_X \le 10^{-6}$ | IMPLEMENTED |
| **F10** | Crest Factor Y | ADXL345 (Y) | $\text{m/s}^2$ | Vô thứ nguyên | $\text{Peak}_Y / \text{RMS}_Y$ | $\text{RMS}_Y \le 10^{-6}$ | IMPLEMENTED |
| **F11** | Crest Factor Z | ADXL345 (Z) | $\text{m/s}^2$ | Vô thứ nguyên | $\text{Peak}_Z / \text{RMS}_Z$ | $\text{RMS}_Z \le 10^{-6}$ | IMPLEMENTED |
| **F12** | Vector Peak-to-Peak | ADXL345 (XYZ) | $\text{m/s}^2$ | $\text{m/s}^2$ | $\max(v_i) - \min(v_i)$ với $v_i = \sqrt{x_i^2+y_i^2+z_i^2}$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F13** | Pearson Kurtosis X | ADXL345 (X) | $\text{m/s}^2$ | Vô thứ nguyên | $\frac{1}{N}\sum (x_i - \bar{x})^4 / \sigma_X^4$ | $\sigma_X \le 10^{-6}$ | IMPLEMENTED |
| **F14** | Pearson Kurtosis Y | ADXL345 (Y) | $\text{m/s}^2$ | Vô thứ nguyên | $\frac{1}{N}\sum (y_i - \bar{y})^4 / \sigma_Y^4$ | $\sigma_Y \le 10^{-6}$ | IMPLEMENTED |
| **F15** | Pearson Kurtosis Z | ADXL345 (Z) | $\text{m/s}^2$ | Vô thứ nguyên | $\frac{1}{N}\sum (z_i - \bar{z})^4 / \sigma_Z^4$ | $\sigma_Z \le 10^{-6}$ | IMPLEMENTED |

---

### NHÓM 2: RUNG ĐỘNG MIỀN TẦN SỐ (F16 – F24) — PSD & FFT BÙ COHERENT GAIN

| ID | Tên Feature Đề Xuất | Sensor | Input Unit | Output Unit | Công thức toán học | Điều kiện NOT_COMPUTABLE | PC Status |
|:---|:---|:---|:---|:---|:---|:---|:---|
| **F16** | Dominant Vibration Frequency | ADXL345 | $\text{m/s}^2$ | Hz | $\arg\max_{f \in [f_{lo}, f_{hi}],\, f > 0} P_{\text{sum}}(f)$ trên tổng PSD, $[f_{lo}, f_{hi}]$ = `spectral_search_band_hz` | Thiếu $f_s$, Len < 128, **thiếu `spectral_search_band_hz` (MISSING_SPECTRAL_SEARCH_BAND)**, dải không có bin (UNRESOLVED_BAND) | IMPLEMENTED (config PENDING) |
| **F17** | Dominant Peak Amplitude | ADXL345 | $\text{m/s}^2$ | $\text{m/s}^2$ | $A_k = c_k \cdot \|X_k\| / \sum w$ tại $f_k = f_{\text{dom}}$ = F16 (bù Coherent Gain) | Như F16 | IMPLEMENTED (config PENDING) |
| **F18** | Spectral Centroid | ADXL345 | $\text{m/s}^2$ | Hz | $\frac{\sum f_k P_k}{\sum P_k}$ | Tổng mật độ phổ $\le 0$ | IMPLEMENTED |
| **F19** | Normalized Spectral Entropy | ADXL345 | $\text{m/s}^2$ | Vô thứ nguyên | $-\sum p_k \ln(p_k) / \ln(K)$ với $p_k = P_k / \sum P$ | Tổng phổ $\le 0$ | IMPLEMENTED |
| **F20** | Low-band Energy (PSD × Δf) | ADXL345 | $\text{m/s}^2$ | $(\text{m/s}^2)^2$ | $\sum_{f \in \text{band}_{\text{low}}} P(f) \Delta f$ (PSD một phía chỉ nhân đôi bin AC có bin đối xứng; $P$ có đơn vị $(\text{m/s}^2)^2/\text{Hz}$, nhân $\Delta f$ [Hz] $\Rightarrow (\text{m/s}^2)^2$) | Thiếu $f_s$, thiếu config band, **band sai cấu hình / vượt Nyquist / không có bin FFT** (không trả 0.0) | IMPLEMENTED |
| **F21** | Mid-band Energy (PSD × Δf) | ADXL345 | $\text{m/s}^2$ | $(\text{m/s}^2)^2$ | $\sum_{f \in \text{band}_{\text{mid}}} P(f) \Delta f$ (PSD một phía chỉ nhân đôi bin AC có bin đối xứng; $P$ có đơn vị $(\text{m/s}^2)^2/\text{Hz}$, nhân $\Delta f$ [Hz] $\Rightarrow (\text{m/s}^2)^2$) | Thiếu $f_s$, thiếu config band, **band sai cấu hình / vượt Nyquist / không có bin FFT** (không trả 0.0) | IMPLEMENTED |
| **F22** | High-band Energy (PSD × Δf) | ADXL345 | $\text{m/s}^2$ | $(\text{m/s}^2)^2$ | $\sum_{f \in \text{band}_{\text{high}}} P(f) \Delta f$ (PSD một phía chỉ nhân đôi bin AC có bin đối xứng; $P$ có đơn vị $(\text{m/s}^2)^2/\text{Hz}$, nhân $\Delta f$ [Hz] $\Rightarrow (\text{m/s}^2)^2$) | Thiếu $f_s$, thiếu config band, **band sai cấu hình / vượt Nyquist / không có bin FFT** (không trả 0.0) | IMPLEMENTED |
| **F23** | 1X Rotational Harmonic Amp | ADXL345 | $\text{m/s}^2$ | $\text{m/s}^2$ | $\max_{f_k \in [f_r \pm \delta]} A_k$ với $f_r = \text{RPM}/60$ | RPM và $\delta$ phải hữu hạn, dương; target 1X vượt Nyquist hoặc dải dung sai không có bin | IMPLEMENTED |
| **F24** | 2X Rotational Harmonic Amp | ADXL345 | $\text{m/s}^2$ | $\text{m/s}^2$ | $\max_{f_k \in [2f_r \pm \delta]} A_k$ | RPM và $\delta$ phải hữu hạn, dương; target 2X vượt Nyquist hoặc dải dung sai không có bin | IMPLEMENTED |

Với F17, F23, F24 và F34, $A_k = c_k \|X_k\| / \sum w$ là biên độ một phía đã bù coherent gain; $c_k=1$ tại DC và tại Nyquist khi $N$ chẵn, còn lại $c_k=2$. Vì vậy, khi $N$ lẻ không có bin Nyquist và mọi bin AC đều được nhân đôi. PSD một phía giữ nguyên cách chuẩn hóa công suất: chỉ nhân đôi các bin AC có bin tần số âm đối xứng (không nhân đôi DC hoặc Nyquist chẵn).

---

### NHÓM 3: DÒNG ĐIỆN ĐỘNG CƠ (F25 – F34) — ACS724 (Đơn vị: $\text{A}$)

| ID | Tên Feature Đề Xuất | Sensor | Input Unit | Output Unit | Công thức toán học | Điều kiện NOT_COMPUTABLE | PC Status |
|:---|:---|:---|:---|:---|:---|:---|:---|
| **F25** | Mean Current | ACS724 | A | A | $\bar{I} = \frac{1}{N}\sum I_i$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F26** | Total RMS Current | ACS724 | A | A | $\sqrt{\frac{1}{N}\sum I_i^2}$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F27** | Ripple RMS Current | ACS724 | A | A | $\sqrt{\frac{1}{N}\sum (I_i - \bar{I})^2}$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F28** | Absolute Peak Current | ACS724 | A | A | $\max(\|I_i\|)$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F29** | Current Peak-to-Peak | ACS724 | A | A | $\max(I) - \min(I)$ | Len < 64, chứa NaN/Inf | IMPLEMENTED |
| **F30** | Current Crest Factor | ACS724 | A | Vô thứ nguyên | $I_{\text{peak}} / I_{\text{total\_rms}}$ | $I_{\text{total\_rms}} \le 10^{-4}$ | IMPLEMENTED |
| **F31** | Ripple Skewness | ACS724 | A | Vô thứ nguyên | $\frac{1}{N}\sum (I_i - \bar{I})^3 / \sigma_{\text{rip}}^3$ | $\sigma_{\text{rip}} \le 10^{-4}$ | IMPLEMENTED |
| **F32** | Ripple Kurtosis | ACS724 | A | Vô thứ nguyên | $\frac{1}{N}\sum (I_i - \bar{I})^4 / \sigma_{\text{rip}}^4$ | $\sigma_{\text{rip}} \le 10^{-4}$ | IMPLEMENTED |
| **F33** | Dominant Ripple Frequency | ACS724 | A | Hz | $\arg\max_{f \in [f_{lo}, f_{hi}],\, f > 0} \mathrm{PSD}_{i_{ac}}(f)$, PSD một phía (A²/Hz) từ RFFT với cửa sổ Hann và dải `current_search_band_hz` | Thiếu $f_s$, Len < 128, thiếu cấu hình, dải sai/vượt Nyquist/không chứa bin AC hoặc phổ trong dải bằng 0 | IMPLEMENTED (config PENDING) |
| **F34** | Ripple 1X Rotational Amp | ACS724 | A | A | $\max_{f_k \in [f_r \pm \delta]} A_k$ trên FFT ripple đã khử DC, với $f_r = \text{RPM}/60$ | RPM, $f_s$ và $\delta$ phải hữu hạn, dương; target 1X vượt Nyquist hoặc dải dung sai không có bin | IMPLEMENTED |

---

### NHÓM 4: TỐC ĐỘ VÒNG QUAY (F35 – F40) — HALL / ENCODER

| ID | Tên Feature Đề Xuất | Sensor | Input Unit | Output Unit | Công thức toán học | Điều kiện NOT_COMPUTABLE | PC Status |
|:---|:---|:---|:---|:---|:---|:---|:---|
| **F35** | Time-weighted Mean RPM | Hall | Pulses | RPM | $\frac{\sum \text{RPM}_i \cdot \Delta t_i}{\sum \Delta t_i}$ | `pulses_per_rev` không phải số nguyên dương hữu hạn; timestamp không một chiều/không chuyển được sang số/không hữu hạn/không tăng nghiêm ngặt; hoặc số xung < 2 | IMPLEMENTED |
| **F36** | Time-weighted Median RPM | Hall | Pulses | RPM | Median có trọng số $\Delta t_i$: giá trị $\text{RPM}_i$ nhỏ nhất sao cho $\sum \Delta t_j [\text{RPM}_j \le \text{RPM}_i] \ge 50\%\sum \Delta t$ (đúng 50% $\Rightarrow$ trung bình với giá trị kế tiếp). **Không** phải median theo số xung | Như F35 | IMPLEMENTED |
| **F37** | Population Std of RPM | Hall | Pulses | RPM | $\sqrt{\frac{\sum (\text{RPM}_i - \bar{\text{RPM}})^2 \cdot \Delta t_i}{\sum \Delta t_i}}$ | Như F35; số xung < 3 (Bắt buộc theo Registry) | IMPLEMENTED |
| **F38** | Min RPM | Hall | Pulses | RPM | $\min(\text{RPM}_i)$ | Như F35 | IMPLEMENTED |
| **F39** | Max RPM | Hall | Pulses | RPM | $\max(\text{RPM}_i)$ | Như F35 | IMPLEMENTED |
| **F40** | Coefficient of Variation | Hall | Vô thứ nguyên | Vô thứ nguyên | $\text{Std}_{\text{RPM}} / \text{Mean}_{\text{RPM}}$ | Như F35; $\text{Mean} \le 10^{-3}$ hoặc số xung < 3 | IMPLEMENTED |

---

### NHÓM 5: NHIỆT ĐỘ ĐỘNG CƠ (F41 – F44) — PT100 + MAX31865

| ID | Tên Feature Đề Xuất | Sensor | Input Unit | Output Unit | Công thức toán học | Điều kiện NOT_COMPUTABLE | PC Status |
|:---|:---|:---|:---|:---|:---|:---|:---|
| **F41** | Median Motor Temp | PT100 | $^\circ\text{C}$ | $^\circ\text{C}$ | $\text{Median}(T_m)$ | Rỗng, chứa NaN/Inf | IMPLEMENTED |
| **F42** | Max Motor Temp | PT100 | $^\circ\text{C}$ | $^\circ\text{C}$ | $\max(T_m)$ | Rỗng, chứa NaN/Inf | IMPLEMENTED |
| **F43** | Heating Slope ($dT/dt$) | PT100 | $^\circ\text{C}, s$| $^\circ\text{C}/\text{min}$ | Hồi quy tuyến tính độ dốc nhiệt $\times 60.0$ | Thiếu timestamps, mẫu < 2 | IMPLEMENTED |
| **F44** | Motor Temp Std | PT100 | $^\circ\text{C}$ | $^\circ\text{C}$ | $\text{Std}(T_m)$ | Số mẫu $\le 1$, chứa NaN/Inf | IMPLEMENTED |

---

### NHÓM 6: MÔI TRƯỜNG XUNG QUANH (F45 – F48) — DHT22

| ID | Tên Feature Đề Xuất | Sensor | Input Unit | Output Unit | Công thức toán học | Điều kiện NOT_COMPUTABLE | PC Status |
|:---|:---|:---|:---|:---|:---|:---|:---|
| **F45** | Median Ambient Temp | DHT22 | $^\circ\text{C}$ | $^\circ\text{C}$ | $\text{Median}(T_a)$ | Rỗng, chứa NaN/Inf | IMPLEMENTED |
| **F46** | Median Ambient Humidity | DHT22 | %RH | %RH | $\text{Median}(\text{RH})$ | Rỗng, chứa NaN/Inf, ngoài $[0, 100]$ | IMPLEMENTED |
| **F47** | Ambient Temp Slope | DHT22 | $^\circ\text{C}, s$| $^\circ\text{C}/\text{min}$ | Hồi quy độ dốc nhiệt độ môi trường $\times 60.0$ | Thiếu timestamps, mẫu < 2 | IMPLEMENTED |
| **F48** | Ambient Humidity Slope | DHT22 | %RH, s | $\%RH/\text{min}$ | Hồi quy độ dốc độ ẩm môi trường $\times 60.0$ | Thiếu timestamps, mẫu < 2 | IMPLEMENTED |

---

### NHÓM 7: MULTIMODAL & SENSOR FUSION (F49 – F50)

| ID | Tên Feature Đề Xuất | Sensor | Input Unit | Output Unit | Công thức toán học | Điều kiện NOT_COMPUTABLE | PC Status |
|:---|:---|:---|:---|:---|:---|:---|:---|
| **F49** | Causal Thermal Delta | PT100 + DHT22 | $^\circ\text{C}$ | $^\circ\text{C}$ | $\text{Median}\big(\{T_m(t_i) - T_{a,\text{causal}}(t_i)\}\big)$ | Thiếu config `ttl_sec`, NaN/Inf, timestamp trùng/đi lùi, thiếu cặp causal trong TTL | IMPLEMENTED |
| **F50** | Vibration-Current Coherence @ 1X | ADXL345 (trục X — PENDING xác nhận trục/vector) + ACS724 | Vô thứ nguyên | $[0, 1]$ | Welch Magnitude-Squared Coherence tại $f_{1\times}$; ghép cặp theo chỉ số, cùng $f_s$ | Thiếu RPM, thiếu $f_{s,vib}$/$f_{s,cur}$, `SAMPLING_RATE_MISMATCH`, `LENGTH_MISMATCH`, `INVALID_TIMEBASE`, `SYNC_FAILED`, NaN/Inf, 1X ngoài Nyquist hoặc thiếu bin AC, segments < 3 | IMPLEMENTED (alignment policy PENDING) |

---

## 3. QUY TẮC QC TIMEBASE CẤP WINDOW (V0.2-PROPOSED)

Triển khai: `ml/preprocessing/qc.py::evaluate_timebase_qc()` (và `TelemetryParser.parse_acquisition_frame()`).

| Sự kiện | `is_valid` | `status` | Ghi chú |
|:---|:---:|:---|:---|
| Liên tục, không sự kiện | True | `VALID` | |
| Timestamp trùng (`dt = 0`) hoặc `sample_index` trùng | **False** | `QC_FAILED_TIMEBASE` | Timebase không còn đơn điệu nghiêm ngặt |
| Timestamp đi lùi / reboot / reset | **False** | `QC_FAILED_TIMEBASE` | |
| Đổi session trong window | **False** | `QC_FAILED_TIMEBASE` (`session_changed=True`) | Không chạy feature xuyên ranh giới session/reboot |
| `session_id` dạng mảng sai độ dài | **False** | `QC_FAILED_LENGTH_MISMATCH` | |
| Mất mẫu, **chưa có** `min_coverage` | **False** | `QC_FAILED_GAP` | Mặc định an toàn |
| Mất mẫu, `coverage ≥ min_coverage` | True | `QC_WARNING_GAP` | **Không bao giờ** trả `VALID`; `contiguous=False` |
| Mất mẫu, `coverage < min_coverage` | **False** | `QC_FAILED_COVERAGE` | |

- `coverage = N_nhận / (N_nhận + missing_samples)`. `min_coverage ∈ (0, 1]`, **PENDING** (không có default).
- Các feature phổ (F16–F24, F33, F34, F50) giả định lấy mẫu liên tục. Window `QC_WARNING_GAP` chỉ nên dùng cho chúng khi đã có chính sách xử lý gap được duyệt (**PENDING**).
- Pipeline trích feature **không** tự kiểm QC; window `is_valid=False` không được đưa vào pipeline. Adapter parser → pipeline: **PENDING**.

---

## 4. HẠNG MỤC MỞ (OPEN / PENDING)

| # | Hạng mục | Chủ trì | Trạng thái |
|:--|:---|:---|:---|
| 1 | `spectral_search_band_hz` cho F16/F17 | MS2 / ME1 | PENDING — hiện thiếu $\Rightarrow$ NOT_COMPUTABLE |
| 2 | F18/F19 hiện tính trên toàn phổ $(0, f_N]$; chưa xác nhận có dùng cùng passband như F16 | MS2 | OPEN |
| 3 | Chính sách `min_coverage` và xử lý gap cho feature phổ | MS2 / IT2 / EE2 | PENDING |
| 4 | Alignment/resampling khi `fs_vib ≠ fs_cur`; trục/vector rung dùng cho F50 | MS2 / IT2 | PENDING |
| 5 | Schema/adapter `SamplePacket` EE2 → IT2 (production) | EE2 / IT2 | PENDING |
| 6 | `sync_tolerance_us` theo D05 và hợp đồng timebase chung | MS2 + IT2 + EE2/ME1 | PENDING |
| 7 | `current_search_band_hz` cho F33, dải đóng trong [0, Nyquist], cận trên `None` biểu thị Nyquist | MS2 / EE2 / ME1 | PENDING — cấu hình demo dùng dữ liệu mô phỏng |
| 8 | `ttl_sec` theo hợp đồng chung, chưa có Decision ID chính thức | MS2 + IT2 + EE2/ME1 | PENDING |
| 9 | `bands_config` cho các dải PSD F20–F22 | MS2 + IT2 + EE2/ME1 | PENDING |
