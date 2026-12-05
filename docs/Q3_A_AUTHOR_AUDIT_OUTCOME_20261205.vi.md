# Q3-A — kết quả audit tác giả và quyết định trước train, 05/12/2026

**Chưa mở rộng train:** các điểm đã được tác giả xác nhận không đạt điều kiện
nội dung của vòng sàng lọc khả năng viết đã chốt trước khi sinh mẫu.

Người dùng trả lời: “Đã đọc đủ 34 mẫu, giữ nguyên mọi điểm đề xuất”. Đã lưu
xác nhận này cùng phiên bản phiếu đã duyệt, giữ các bản nháp/CSV nguồn. Đây là
**AI-assisted author review**: tác giả đọc và chốt đề xuất có sẵn của AI, không
phải một người đọc độc lập hoặc đánh giá không có gợi ý. Không suy ra độ đồng
thuận hai người hoặc chất lượng của toàn bộ corpus từ panel này.

## Các điểm nội dung đã được xác nhận

| Baseline seed 0 | Tham số thực | Đạt đồng thời / 16 đoạn có điều kiện | Ngưỡng cũ | Mẫu vô điều kiện | Có điều kiện `unclear=1` |
|---|---:|---:|---:|---|---:|
| Transformer | 3.681.984 | 7/16 | ≥12/16 | Đạt tiêu chí nội dung | 9/16 |
| minGRU factorized | 3.682.887 | 6/16 | ≥12/16 | Không đạt tiêu chí nội dung | 10/16 |

Một mẫu đạt đồng thời khi format 3–5 câu, fluency ≥3, follows_prefix,
new_event và self_consistent đều bằng 1, unclear bằng 0. Hai backbone đều
phải đạt ≥12/16 và mẫu vô điều kiện phải đạt; nhóm output có điều kiện trùng
sau chuẩn hóa không quá 4. Nhóm trùng lớn nhất hiện bằng 1 ở cả hai model.
Không lặp nguyên văn chưa chứng minh viết tốt: tổng chỉ 13/32 đoạn có điều
kiện đạt đồng thời, và 20/34 mẫu được xác nhận còn mơ hồ.

Không đổi điểm fluency do tác giả đã lưu. Có 16 mẫu vừa fluency=5 vừa unclear=1;
đây là dấu hiệu cần kiểm độ rõ của rubric/cách dùng thang trước đánh giá chính,
không phải lý do để tự sửa điểm hoặc tạo đồng thuận giả. Những phán đoán hồi
chỉ/chi tiết kỳ ảo vẫn có tính chủ quan và chịu anchoring từ đề xuất AI.

## Thiếu thời gian được báo đúng, không điền hộ

Không có thời gian thực từng item ở cả hai cột elapsed_seconds và
human_audit_seconds. Xác nhận đọc đủ 34 mẫu không cho biết các thời gian đó.
Đã để trống, không dùng thời gian máy chạy hoặc một hằng số thay thế.

Scorer nguyên bản đòi đầy đủ các trường, kể cả elapsed_seconds, nên kết quả
kỹ thuật chính thức vẫn **pending, 0 bản ghi đầy đủ theo contract đó**. Điều
này không có nghĩa tác giả chưa đọc hoặc chưa xác nhận 34 bộ điểm nội dung.
Một báo cáo riêng tổng hợp đúng các **tiêu chí nội dung**, ghi rõ thiếu timing:
chúng không đạt ngay cả trước khi giải quyết metadata thời gian. Không tạo
receipt pass giả, không hạ ngưỡng và không gọi báo cáo riêng là kết quả chính.

Rule SHA256 giữ nguyên:
`590471e3dc722b083e95473c6b3648b18aab7abf0c5746ad1e5d6358d4da7910`.
CSV V2 được xác nhận có SHA256:
`303bcaf2a3c456fe12d12b6364ae1bc13342a1716aa32432804bec1ed372802e`.
Báo cáo nội dung private có SHA256:
`a31ad5a5a027c5fb925b1fefa1766176a9cfcd120113bbe18b82ae6b3558feef`.
Các tệp nằm trong
`artifacts/q3a-foundation-20261126/author-confirmed-audit-20261205-v1/`.
Private model key chỉ được đọc để đối chiếu/nhóm kết quả sau xác nhận đọc đủ.

## Quyết định và việc tiếp theo

Giữ hai baseline c18 đã train xong 80M LM + 20M SFT targets mỗi model và mọi
kết quả âm. Không mở 24 post runs, không train thêm parent seeds, đổi checkpoint,
decode seed hoặc ngưỡng để lấy pass. Hai model này chưa phải MIM hoặc model chat.
Test chính vẫn khóa; chưa có kết quả logic chính, effect A1−A2 hoặc manuscript
hoàn chỉnh có kết quả. Không compile LaTeX.

Chẩn đoán validation đã có cho thấy PPL văn bản truyện tăng từ 9,40945 lên
83,43866 với Transformer và 11,56888 lên 125,21978 với minGRU sau giai đoạn SFT,
trên cùng 300 truyện/61.573 targets. Giữ kết quả này cùng audit viết; PPL không
thay đánh giá viết. Chỉ một seed và không có đối chứng tiếp tục LM khớp ngân sách
nên chưa xác định nguyên nhân hay chứng minh causal catastrophic forgetting.

Trước một thử nghiệm sửa nền mới, cần chốt riêng:

1. Một câu hỏi kỹ thuật về giữ năng lực ngôn ngữ khi học format tiếp truyện;
   đối chiếu target/mask/reset/tokenizer và các receipt optimizer/resume hiện có.
   Không chạy lại các kiểm tra đã đạt nếu chưa có thay đổi hay nghi vấn mới.
2. Nếu thử replay general LM xen với SFT, dùng một cặp đối chứng mạnh từ cùng
   checkpoint 80M đã lưu, giữ tokenizer/corpus/width/decoding, giới hạn token và
   số cấu hình trước cập nhật. Báo riêng lượng LM/SFT targets và FLOPs/thời gian;
   khớp tổng target không đồng nghĩa khớp lượng instruction hoặc chi phí.
3. Chọn panel phát triển theo quy tắc cố định trước train; panel 34 mẫu hiện
   tại là dữ liệu phát triển đã xem, không trở thành test mới. Giữ rule cũ làm
   mốc lịch sử và đăng ký rõ mọi thiết kế đánh giá mới, không đổi để làm đẹp điểm.
4. Chốt plan/run IDs, lịch train, ngân sách CU/time và điều kiện dừng sau khi
   đo được máy/runtime thật. Các giới hạn của foundation c18 đã dùng không tự
   cấp quyền cho một replacement nữa. Không có kế hoạch train mới được mở trong
   báo cáo này; nếu bằng chứng/nguồn lực không đủ thì dừng hoặc gộp nghiên cứu.

Đây là hướng thiết kế cần kiểm chứng, chưa phải cách sửa đã có hiệu quả hay một
đóng góp phương pháp mới. Không tự chạy calibration tới khi được kết quả thuận
chiều, không mua thêm CU và không chuyển chi phí sang B/C/Q1. Việc kiểm phiếu
và lưu báo cáo dùng CPU/tệp sẵn có, không cấp runtime Colab. CLI đã được cân
nhắc; Windows host hiện không hỗ trợ CLI native Linux/macOS và không cài WSL.

## Lưu trữ đã xác minh

Gói private 75.150 byte, 26 payload và một manifest đã được tải lên đúng thư
mục Drive dự án bằng kết nối đang có. Tải raw lại độc lập, kiểm SHA256 toàn
ZIP và từng payload đều khớp:
`676cc7fe50bce6d2db3f17d671f5a3647426a412af42fca8f5ac6e1c8fc556f8`.
Gói chứa phiếu, xác nhận tác giả, nguồn chấm và mẫu gốc cần đối chiếu; không
có weights hoặc test. Không yêu cầu cấp quyền lại, thay sharing hay nối GPU.
URL/ID private ở receipt local và Obsidian, không đưa vào GitHub. Tài liệu
public chỉ chứa phương pháp, kết quả tổng hợp và hashes. Các checkpoint và
metrics train đã lưu từ trước vẫn được giữ nguyên.
