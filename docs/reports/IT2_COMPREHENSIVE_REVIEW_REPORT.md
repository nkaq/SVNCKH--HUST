# IT2 Week04 — Báo cáo kiểm toán correctness và robustness

## Phạm vi và trạng thái

Đợt review ban đầu đã kiểm tra parser/QC, các module feature F01–F50, pipeline validity mask, healthy baseline, demo, README và Feature Registry. Với final robustness patch, đã đọc `AGENTS.md` và `ml/AGENTS.md` từ repository chính thức `nkaq/SVNCKH--HUST` tại revision `44400259db1a9e0ac75fc4e2a9a46f87cd45a615`; truy vấn không tìm thấy `ml/features/AGENTS.md`, `ml/preprocessing/AGENTS.md`, `ml/baselines/AGENTS.md` hoặc `tests/AGENTS.md`. Không có AGENTS file cục bộ hoặc `week4-bonus.md` trong workspace. Không thay đổi feature definition, đơn vị, schema version hay shared contract đã thống nhất.

Các phép đo dưới đây chỉ dùng unit tests và synthetic data. Không có bằng chứng đo phần cứng, parity PC–ESP32/EE2, G05–G09, latency, RAM hoặc Flash.

## Lỗi đã xử lý và bằng chứng

| Bug ID | Nguyên nhân / tái hiện | Sửa đổi | Bằng chứng |
|---|---|---|---|
| QC-01 | Scalar, dict, string container, nested array, bool và phần tử sai kiểu có thể đi tới `len()`/chuyển đổi số trước khi được xác thực. Metadata rỗng/sai kiểu cũng chưa được kiểm nhất quán. | Thêm kiểm tra container/shape/element; validation recording/session metadata; kiểm metadata trước shortcut single-sample. Parser trả failure có `is_valid`, `overall_status`, `error`; kiểm clipping config tường minh. | `test_qc_and_split.py`: malformed input/config/metadata; parser regression. |
| QC-02 | Đầu vào uint32/uint64 ngoài miền, rollover hoặc legacy milliseconds lỗi có thể gây kết quả sai/exception; timestamp legacy chuỗi số và bool có thể bị ép thành số. | Kiểm uint trước phép tính/length comparison; bảo toàn integer chính xác; giữ rollover uint32; legacy ms kiểm type, finite, âm và uint64 sau làm tròn; empty-window vẫn trả `QC_FAILED_TIMEBASE`, coverage `0.0`, contiguous `False`. | `test_qc_and_split.py`: biên uint, rollover, legacy NaN/Inf/chuỗi/bool/âm/quá miền, empty và single-sample hợp lệ. |
| QC-03 | `check_signal_qc` tính độ lệch chuẩn trực tiếp trên giá trị cực lớn và có thể overflow; cấu hình QC sai kiểu chưa được từ chối tường minh. | Tính flatline bằng tín hiệu chuẩn hóa; xác thực clipping/stale/min-sample config. | Regression với `±1e308`; QC tests. |
| DSP-01 | RMS, peak, vector metrics, skewness/kurtosis dòng và kurtosis rung bình phương/lũy thừa trực tiếp giá trị đầu vào, gây overflow trung gian. | Chuẩn hóa theo scale trước thống kê; tính skewness/kurtosis trên tín hiệu chuẩn hóa; kiểm tra rescale và finite output. | Extreme finite regression; invariant pipeline; `test_synthetic_math.py`. |
| DSP-02 | Spectral config `fs` bool/vector không được kiểm nhất quán; PSD/energy và harmonic intermediate có thể thành Inf. | Chỉ nhận finite positive scalar; chuẩn hóa trục trước FFT/periodogram; kiểm frequency grid, PSD, amplitude và band energy. Quy tắc PSD một phía và hệ số DC/Nyquist giữ nguyên. | Fs bool/vector, extreme PSD, parity DC/Nyquist và harmonic tests. |
| DSP-03 | RPM weighted mean/variance cộng và bình phương trực tiếp các đại lượng rất lớn/nhỏ. | Chuẩn hóa trọng số thời gian và RPM trước mean/std; median và CV tính ổn định; timestamps/config kiểm kiểu và finite. | Cập nhật regression extreme interval để xác nhận giá trị finite chính xác (`F35≈4e201`, `F37≈√2·1e201`, `F40≈√2/4`), không chỉ kiểm status. |
| THM-01 | `polyfit` trên timestamp tuyệt đối phụ thuộc lớn vào time origin; đầu vào và slope có thể không hữu hạn. | Trừ timestamp origin đầu tiên, chuẩn hóa trục thời gian cho hồi quy; kiểm đầu ra finite và input typed vector. | Timestamp origin `0` so với `1e12` cho slope tương đương trong tolerance. |
| FUS-01 | F49 chấp nhận nhiệt độ nằm ngoài miền của feature nguồn; F50 variance/Welch dễ overflow với tín hiệu finite lớn. | F49 dùng miền motor `[-20,180] °C`, ambient `[-40,80] °C`; F50 chuẩn hóa trước coherence và kiểm sampling grid/config/result. Causal join, TTL, Welch segments và Nyquist semantics được giữ. | F49 invalid-temperature; F50 extreme-scale coherence; test hiện có về causal/TTL/grid. |
| MASK-01 | Pipeline chỉ căn cứ status nên có thể để `VALID` cùng giá trị không finite hoặc mask không khớp. | Chuẩn hóa đầy đủ đúng 50 feature/status; `VALID` chỉ khi scalar hữu hạn; còn lại `value=None`, status non-VALID, mask `0`. | `test_adversarial_robustness.py` kiểm toàn bộ F01–F50 với extreme finite input. |
| BASE-01 | Z-score overflow bị bỏ qua rồi trả kết luận giống như không có feature chấm được; baseline không giới hạn whitelist. | Tính mean/std scale-normalized; z-score không hữu hạn trả `NUMERICAL_FAILURE`; chỉ fit/score F01–F50. | Test z-score cực lớn và whitelist. |
| DEMO-01 | Demo chỉ QC rung X và dòng điện, không kiểm các kênh rung còn lại hay dữ liệu nhiệt/DHT. | Demo QC cả ba trục, dòng, timebase, miền nhiệt và timestamp/value DHT trước extraction. | Demo synthetic chạy thành công, cả 50 feature `VALID`. |
| C01 | Python list trộn `bool` với số bị `np.asarray` ép bool thành số trước validation, khiến QC/parser/feature có thể chấp nhận. | Kiểm tra kiểu phần tử gốc trước coercion trong finite-vector, QC và parser; áp dụng qua vibration/current/RPM/thermal/fusion. | Mixed `[True, 1.0]` regression qua các miền; malformed parser/QC tests. |
| C02 | Centering sau khi chia cho max amplitude làm mất biến thiên nhỏ quanh DC lớn; ví dụ `[1e16, 1e16+2]` trả RMS sai. | Center theo sample origin trước scale normalization, fallback ổn định khi hiệu hai cực trị overflow; áp dụng current ripple và F50. | Exact RMS `1.0`; deterministic DC-offset invariance cho vibration dynamic metrics, current ripple/F29/spectral/harmonic và F50; extreme finite tests còn PASS. |
| C03 | Crest factor gọi `np.isfinite` trực tiếp trên đầu vào nên có thể ném exception; bool và peak âm có thể được chấp nhận. | Dùng `finite_scalar`, từ chối non-scalar/non-finite/bool và peak âm; ngưỡng RMS `<=1e-6` giữ nguyên. | Regression cho string, vector, bool, NaN, Inf, peak âm, valid ratio và RMS threshold. |
| C04 | `fit()` lặp trực tiếp training input; `None`, scalar, row sai kiểu hoặc features sai cấu trúc có thể gây lỗi không rõ hoặc âm thầm tạo baseline rỗng. | Validate iterable không rỗng, từng row dict có `rpm`/`features`, `features` phải là dict; raise `ValueError` rõ ràng và không thay model cũ nếu validation thất bại. Không tạo baseline nếu không có distribution usable. | Regression cho None, scalar, empty input, non-dict row, thiếu keys, features sai kiểu; kiểm tra model cũ không đổi. |

### Chính sách healthy baseline cần quyết định

- Baseline hiện tiếp tục xem feature thiếu `<FID>_STATUS` như `VALID` để tương thích các caller và tests hiện tại; đây là chính sách legacy, không được xem là xác nhận shared contract.
- Đề xuất sau khi được nhóm liên quan duyệt: status phải hiện diện và bằng `VALID` mới được fit/score; status thiếu phải được bỏ qua hoặc báo lỗi rõ.
- Không đặt minimum feature coverage/threshold mới. Khi không có feature chấm được, giữ trạng thái `NO_SCORABLE_FEATURES`/chưa kết luận; đây không phải kết luận “healthy”.
- Fit chỉ trên healthy training data; không sử dụng validation/test để fit.

## Các hạng mục kiến trúc vẫn PENDING

Không tự chuyển hạng mục nào thành ACTIVE hoặc tự đặt contract/threshold mới.

| Hạng mục | Trạng thái | Đề xuất / phụ thuộc |
|---|---|---|
| Schema version validation | PENDING | MS2/EE2/IT2 thống nhất schema/version và compatibility policy trước khi parser từ chối version. |
| Sampling cadence validation | PENDING | D05/EE2 chốt fs/ODR, jitter và cadence; QC hiện bảo toàn monotonicity/gap/reset nhưng không suy diễn cadence chuẩn. |
| Parser-to-feature adapter | PENDING | EE2/IT2 chốt SamplePacket, units và metadata; parser hiện vẫn là reference window-level. |
| `QC_WARNING_GAP` và eligibility feature phổ | PENDING | MS2/IT2/EE2 quyết định xử lý gap hoặc loại F16–F24/F33/F34/F50; pipeline hiện không tự nhận QC window. |
| Flatline policy cho tín hiệu vật lý ổn định | PENDING | EE2/ME1/IT2 duyệt sensor-specific threshold/duration; không kết luận mọi flatline là lỗi vật lý. |
| Feature coverage khi anomaly scoring | PENDING | MS2/IT2 chọn cách báo mức thiếu; chưa đặt minimum coverage hoặc threshold. |
| Provenance ID canonicalization | PENDING | Các nhóm thống nhất case, whitespace, namespace và uniqueness của recording/session/setup/motor IDs. |
| Feature version và metadata | PENDING | Chốt cách version hóa feature, trạng thái/config provenance và tương thích model trước khi đổi schema output. |
| QC trong demo | Đã tăng cường cục bộ; contract PENDING | Demo kiểm các kênh synthetic hiện có; về sau nên dùng adapter/QC contract được duyệt thay cho validation demo riêng. |

## Validation thực tế

- Final baseline trước patch: `D:\python\python.exe -m pytest -q` — **159 passed**.
- Final robustness patch: `D:\python\python.exe -m pytest -q` — **179 passed** (159 tests nền được giữ, thêm regression C01–C04).
- `D:\python\python.exe -m compileall -q ml tests scripts` — **PASS** sau patch.
- `D:\python\python.exe scripts\generate_synthetic_dataset.py` — **PASS** với `PYTHONIOENCODING=utf-8`; lần chạy đầu chỉ thất bại do Windows console `cp1252` không in được ký tự tiếng Việt, trước khi sinh dữ liệu.
- `D:\python\python.exe scripts\demo_extract_features.py` — **PASS** trên synthetic healthy run; QC các kênh/timebase/thermal/DHT đều `VALID`, extraction trả 50/50 feature `VALID`.
- `git status`, `git diff --check` và kiểm tra Git root — **không khả dụng**: workspace này không có `.git`. Vì vậy không thể cung cấp unified diff dựa trên baseline Git hoặc xác nhận thay đổi từ commit `6603a1f`.
- `AGENTS.md`/scoped AGENTS — root và `ml/` được đọc từ repository chính thức; các scoped paths nêu trên không tồn tại. `week4-bonus.md` không có trong workspace.

## Rủi ro còn mở

1. Chưa có dữ liệu cảm biến vật lý hoặc xác nhận firmware; synthetic PASS chỉ chứng minh hành vi code với dữ liệu mô phỏng.
2. Các policy kiến trúc trong bảng PENDING có thể ảnh hưởng eligibility, giao diện parser và baseline; không nên đưa vào production trước khi có phê duyệt.
3. Baseline chấp nhận thiếu status vì tương thích ngược; cần quyết định fail-closed.
4. Một số giá trị toán học vượt miền float64 không thể biểu diễn; module trả `NOT_COMPUTABLE` thay vì phát sinh output `VALID` không hữu hạn.
5. Không thể đánh giá whitespace diff/commit history do thiếu Git metadata.
