# Q3-A — đề xuất AI để tác giả audit, 05/12/2026

Người dùng yêu cầu trợ giúp từ `self_consistent` đến cuối phiếu, rồi tự audit.
Đã chuẩn bị đủ 34 đề xuất cho `self_consistent`, `unclear` và `evidence` trong
artifact riêng. Chưa có xác nhận từng item, nhãn người đọc hoàn chỉnh, quyết
định pass/fail hoặc quyền mở train mới từ công việc này.

## Phạm vi và provenance

- Chỉ đọc packet đã ẩn model ID và CSV tác giả; không mở `PRIVATE-key.jsonl`,
  nhóm theo backbone, chọn mẫu lại, sinh văn bản mới hoặc đọc test.
- Bản nháp giữ nguyên các điểm tác giả đã lưu ở B–F. Nhận xét tác giả cũ được
  giữ riêng; AI không thay điểm fluency/format/follows_prefix/new_event.
- Các đề xuất G/H/I ghi rõ AI, có trích đoạn kiểm được với nguyên văn và lý
  do để người đọc đối chiếu. Mọi dòng đều `pending_human_review`; không có
  thời gian đọc do AI điền hộ. Bản nháp có cột bổ sung nên không được coi là
  đầu vào hợp lệ cho scorer phiếu người đọc cũ.
- Đổi đại từ không rõ hồi chỉ là ca cần audit. Một đề xuất mâu thuẫn theo
  cách đọc cùng nhân vật không phải bằng chứng chắc chắn rằng cách đọc ấy
  đúng. Không tự thêm nhân vật để cứu câu; không tự cấm yếu tố kỳ ảo trong
  truyện. `unclear=1` giữ trường hợp khó hiểu không đạt sàng lọc, dù chưa chỉ
  ra được cặp khẳng định đối lập rõ ở `self_consistent`.
- Sau khi tác giả thực sự đọc và chốt, provenance vẫn là **AI-assisted author
  review**, có nguy cơ anchoring; không gọi là đánh giá độc lập, không hỗ trợ
  độ đồng thuận hai người hoặc thay đánh giá người đọc chính của nghiên cứu.

## Trạng thái đầu vào đã kiểm

CSV tác giả có 34 dòng nhập một phần. Có 12 giá trị `follows_prefix` ngoài
miền 0/1; được giữ và đánh dấu, không tự quy các điểm 2/3/5 thành 1. Các điểm
fluency đã lưu cũng được giữ; bản audit nhắc lại điểm 5 nghĩa là không có lỗi
diễn đạt đáng kể. Không suy ra các giá trị này đã phản ánh đúng rubric.

CSV không decode được bằng UTF-8. Bản raw được giữ nguyên; dùng ánh xạ
cp1252 có kiểm byte roundtrip để lấy snapshot. Không tuyên bố khôi phục được
tiếng Việt đã mất thành dấu hỏi. Bản nháp được xuất UTF-8 BOM, đọc lại qua
CSV parser và đối chiếu từng dòng. Văn bản mẫu không được sửa lỗi mã hóa.

Packet gốc SHA256:
`030f580e9f250392f204b3d1c6875200ba062d0774c8b7fae1ee4e8cf54c04a3`.
Snapshot CSV tác giả SHA256:
`70e7b828108e7005884bdcf350882caa5066651566a35b3c57997793841c1ded`.
Receipt audit riêng SHA256:
`64118f0e96fc194acf7cf5e99a951964684ce7866319602a492abbd31ef312ea`.
Prompt, output, các điểm cụ thể, CSV và nhận xét chi tiết ở thư mục ignored
`artifacts/q3a-foundation-20261126/ai-author-audit-20261205-v1/`, không đưa lên Git.

## Phần người đọc cần hoàn tất

1. Đọc lại đầy đủ prompt và continuation của từng item, kiểm các đề xuất và
   chốt `accepted`/`edited` riêng từng dòng; để pending khi chưa xác định.
2. Sửa `follows_prefix` về 0/1 theo đánh giá thật và kiểm các điểm đã nhập
   có đúng nghĩa rubric. Không dùng chuyển đổi tự động từ thang 1–5.
3. Đo thời gian audit thực từng item ở `human_audit_seconds`. Thời gian trước
   đây chưa đo thì để thiếu. Nếu đọc lại toàn item và kiểm mọi tiêu chí trong
   một lượt mới, ghi thời gian của lượt review đó và báo đúng giai đoạn; không
   gọi nó là tổng thời gian kể cả lượt chấm cũ. Không dựng số để qua validator.
4. Lưu bản UTF-8 cùng provenance và sửa đổi. Kiểm dữ liệu, sự đầy đủ, ý nghĩa
   thời gian và amendment AI-assisted trước khi nhập final CSV/tổng hợp rule.
   Một câu đồng ý chung không thay việc đọc thật từng mẫu.

Rule SHA256 `590471e3dc722b083e95473c6b3648b18aab7abf0c5746ad1e5d6358d4da7910`
không đổi. Không hạ ngưỡng hoặc coi đề xuất AI là xác nhận của người đọc để
mở train. Đây là bổ sung provenance cho vòng feasibility của tác giả; các
gate dữ liệu, tài nguyên, test, người đọc độc lập và manuscript vẫn còn.
Không chạy optimizer, fit tokenizer, cấp runtime, mua CU hoặc compile LaTeX.
Colab CLI đã được cân nhắc: công việc chỉ dùng artifact local, không cần VM;
host Windows không có môi trường CLI Linux/macOS tương thích.

## V2 — bổ sung follows_prefix theo yêu cầu cùng ngày

Người dùng yêu cầu đề xuất lại đúng 12 giá trị ngoài miền, rồi mở audit. Bản
V2 đã đề xuất 0/1 theo từng prompt/continuation, có đoạn trích kiểm khớp nguồn
và lý do cho từng lựa chọn; không dùng ánh xạ số học từ thang điểm cũ. Liên
kết yếu được chỉ rõ để tác giả chốt. Chỉ các ô `follows_prefix` ấy thay đổi
trong bản nháp; 22 ô cùng cột còn lại và mọi trường cũ khác giữ nguyên.

V1 và CSV tác giả không bị sửa. CSV V2 giữ giá trị nguồn ở cột P, lý do AI ở
Q và cờ đề xuất ở R. Mọi item vẫn pending; không điền thời gian hay xác nhận
của người đọc. Bản Markdown V2 có bảng 12 lựa chọn và đầy đủ 34 mẫu. Đã mở
trực tiếp bằng Notepad và kiểm tiêu đề cửa sổ đúng tệp; lệnh mở panel Codex
trước đó trả queued, không dùng nó làm bằng chứng đã hiển thị.

Thư mục private: `artifacts/q3a-foundation-20261126/ai-author-audit-20261205-v2/`.
Audit SHA256 `86383ef96c125362e04b0e9198f27b19a2c974b846198c2cc3d1adae0dc76ca0`;
CSV `303bcaf2a3c456fe12d12b6364ae1bc13342a1716aa32432804bec1ed372802e`;
receipt `0d13a3a4c77342dbd28bf6d9ed3f2845046ba3eb375d076a00adbb415b566232`.
Đã đọc lại hashes, kiểm đúng 12 ô đổi, các trích đoạn và giữ rule/source.
Đây vẫn là đề xuất AI chờ audit từng item, chưa phải kết quả người đọc hoặc
quyết định feasibility. Không chạy scorer, train, test hoặc LaTeX.
