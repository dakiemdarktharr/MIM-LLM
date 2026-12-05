# Q3-A — kết quả phục hồi nền sinh văn bản, 06/12/2026

Đã hoàn tất bốn run nhỏ có đối chứng trên Colab Pro+, đúng tổng **8 triệu
target token**, và đánh giá CPU FP64. LM replay bảo tồn khả năng dự đoán văn
bản chung tốt hơn SFT-only trong hai cặp seed 0 này. Chất lượng viết tiếp và
tính nhất quán **chưa được xác nhận**: 68 mẫu mới đang chờ chấm. Không mở
matrix chính hoặc ghi một mốc đã nộp/được nhận/xuất bản.

Các mô hình dưới đây là baseline foundation, chưa phải mô hình MIM hoặc
chatbot. Nguồn có cấu trúc: [kết quả máy](../configs/q3a/recovery_outcome_20261206.json),
[protocol chốt trước train](Q3_A_RECOVERY_PROTOCOL_20261205.vi.md) và
[audit thất bại cũ](Q3_A_AUTHOR_AUDIT_OUTCOME_20261205.vi.md).

**Chẩn đoán và phần đã sửa.** Audit 256 train rows không tìm thấy lỗi dịch
nhãn, mask prefix, EOS hoặc giới hạn target trong phạm vi mẫu; ba probe
Unicode roundtrip đạt. Đây không phải chứng minh toàn corpus không lỗi.
Phát hiện chuỗi mojibake, tức văn bản từng bị giải mã sai rồi mã hóa lại.
Đã áp dụng 14 ánh xạ hữu hạn cho dấu ngoặc/dấu gạch xác định được, giữ bản
gốc và không đoán mảnh cụt `â€`. Có 90.905 replacement operations trên các
representation LM/SFT; không phải 90.905 lỗi độc lập. 19.519 LM documents
và 10.010 đoạn prompt/response SFT đổi. Vẫn còn mảnh nghi vấn trong 14.468
LM texts và 3.567 đoạn SFT. Validation giữ nguyên byte; không mở test và
không fit tokenizer. Manifest V2 sửa provenance sau formatting, payload
bằng V1; cả hai bản được giữ.

Suy giảm perplexity sau SFT ở trajectory cũ làm lịch học trở thành một
nguyên nhân nghi ngờ hợp lý. Thử nghiệm mới phân bổ lại targets cho general
LM để kiểm tra giả thuyết phục hồi ấy. Kết quả ủng hộ lịch replay ở cùng
tổng targets, nhưng replay đồng thời giảm liều SFT: không tách được hiệu
ứng replay khỏi việc dùng ít SFT hơn. Cả hai nhánh đều dùng train pool đã
sửa, nên chưa đo riêng lợi ích preprocessing. Cũng không được coi đây là
ablation chỉ đổi một yếu tố so với SFT20M cũ.

Mỗi cặp cùng bắt đầu từ đúng checkpoint LM80M đã lưu, fresh AdamW, seed 0,
tokenizer GPT-Neo 50.257 tokens và policy giải mã cố định. Plan
`a29c56edaf6ac8da04a38cfa662516c07ea47e41cffcc11297537d29ea5c93e2`
được push trong commit `7f68cb917c3657a9deb36fdf71c301b75dc3aa20`
trước optimizer. Không chọn parent hoặc checkpoint theo output đẹp.

Target token là token đích thực sự được tính vào cross-entropy; input
tokens còn bao gồm prompt bị mask khỏi loss. SFT ở đây học viết tiếp theo
yêu cầu, chỉ chấm loss trên response. LM replay xen kẽ việc học dự đoán
token trên truyện thông thường để hạn chế quên phân phối ngôn ngữ chung.

| Backbone | Tham số thực | Nhánh | General-LM PPL | SFT-response PPL |
|---|---:|---|---:|---:|
| Transformer | 3.681.984 | SFT-only | 42,24868 | 8,00664 |
| Transformer | 3.681.984 | LM replay | 11,16230 | 8,03146 |
| minGRU factorized | 3.682.887 | SFT-only | 53,49406 | 9,32537 |
| minGRU factorized | 3.682.887 | LM replay | 13,57580 | 9,41923 |

General-LM validation dùng cùng 300 truyện/61.573 targets. SFT validation
dùng 156 nguồn/12.192 response targets. NLL là trung bình âm log xác suất
token đúng; perplexity `PPL = exp(NLL)`, nhỏ hơn nghĩa là dự đoán token
đúng ít bất ngờ hơn. PPL không chấm một đoạn tự sinh có logic hay có làm
đúng yêu cầu hay không. PPL của hai loại objective cũng không cùng mẫu số.

Mốc LM80M trước SFT từng đo khoảng9,41 (Transformer) và11,57 (minGRU)
trên cùng general validation; replay mới vẫn làm PPL tăng so với mốc ấy.
Vì vậy chỉ kết luận giảm suy giảm so với nhánh SFT-only cùng budget,
không nói phục hồi hoàn toàn năng lực của parent.

Phân tích phụ mô tả, bootstrap ghép cặp **theo toàn truyện nguồn**, 2.000
lần: tỉ số PPL replay/SFT-only là 0,2642, khoảng percentile95% [0,2383;
0,2919] với Transformer; minGRU là 0,2538 [0,2202; 0,2876]. Khoảng của
tỉ số SFT PPL lần lượt [0,9904; 1,0167] và [0,9946; 1,0253]; không suy
ra tương đương thống kê từ việc khoảng chứa 1. Các khoảng điều kiện trên
hai checkpoint cố định, không bao gồm biến thiên giữa seed và không phải
kết quả test chính hoặc chỉ số chính đăng ký trước.

| Mỗi backbone | SFT targets | LM targets | Input tokens | Updates | Transformer optimizer giây | minGRU optimizer giây |
|---|---:|---:|---:|---:|---:|---:|
| SFT-only | 2.000.000 | 0 | 3.328.197 | 12.703 | 393,87 | 159,50 |
| LM replay | 1.000.000 | 1.000.000 | 2.660.375 | 7.470 | 239,45 | 103,01 |

Khớp tổng targets không khớp SFT exposure, nguồn thực đã đọc, updates,
input tokens, FLOPs hay GPU time. FLOPs **chưa đo**. Tổng optimizer time
895,84 giây (0,24884 GPU-giờ); hai driver gồm export 1.075,71 giây. Đây
không phải toàn thời gian GPU được cấp, vì còn setup và đọc lại cloud.
T4 không được cấp; L4 có sẵn, remote Torch2.14.1+cu130/Python3.13.16.
CPU evaluation dùng Torch2.10.0+cu128 nhưng chạy device CPU. Native Colab
CLI không hỗ trợ Windows này/no WSL; đã dùng connector và browser.

Đã flush/unassign và thấy 0 active sessions, rate0. UI balance562,14→561,01,
giảm **1,13 CU quan sát được**, chưa phải hóa đơn quy thuộc chính xác. Không
mua CU/subscription khác. Trong trần đã chốt 3 drivers/3.600s/6CU; thực tế
dùng hai drivers. Peak allocated CUDA từng chunk và môi trường được lưu;
không đồng nhất allocated bytes với bộ nhớ cache/reserved thấy trên UI.

**Kiểm tra suy luận.** Cả bốn checkpoint đạt full/cache/token-step,
causality và reset ở batch3×641 và batch1×1024 tokens. Sai khác tuyệt đối
lớn nhất 5,70e-13 so với trần1e-10; argmax disagreements0 và decode-policy
L1 lớn nhất2,46e-13 so với trần1e-4. Giữ CPU FP64, MHA fastpath off,
stable token-ID top-k, T0,8/top40/seed17/max128/EOS. Trọng số FP32 gốc
không đổi trong đánh giá. Các failure FP32 lịch sử vẫn là failure.

Lượt CPU evaluation-v1 bị ngắt ở ranh giới turn, sau hai Transformer
checkpoint/34 samples; đã giữ bản dở. Evaluation-v2 chạy lại cùng source,
recipe và weights, exit0; 34 samples đầu **bằng hệt v1**. Không train lại,
không sinh nhiều lần để chọn output, không thay sample sau khi xem.

**Phiếu người đọc.** Panel mới chọn trước train:16 conditional nguồn mới,
không trùng16 nguồn cũ, cùng một prompt unconditional;17 output/run,
tổng68, thứ tự ẩn model đã xáo trộn. Không output trống hoặc chạm cap128;
nhóm trùng chuẩn hóa lớn nhất1 mỗi run. Có **1/17** output minGRU/replay
chứa literal fragment `â€`; ba run kia0/17. Đây là kiểm tra chuỗi literal,
không phải nhãn độ trôi chảy. Mảnh lỗi còn lại phù hợp với giới hạn repair
và parent đã học dữ liệu cũ; chưa tách được nguyên nhân cụ thể của mẫu ấy.

Kiểm tra định tính **bởi trợ lý**, theo quy tắc first conditional +
unconditional mỗi run (8 output, không chọn ví dụ đẹp), vẫn thấy tên nhân
vật chuyển không giải thích, cụm từ khó hiểu và bỏ prefix. Một output
unconditional minGRU/replay gồm hai câu dù yêu cầu đúng ba. Đây là quan sát
engineering trên8mẫu, không phải nhãn người, điểm rubric hay ước lượng tỉ
lệ thất bại của68mẫu. Nó bác bỏ cách diễn giải rằng PPL tốt hơn đã đủ sửa
việc viết theo đầu vào. Giữ cả quan sát âm; không tự mở thêm train.

Giữ cùng rubric: ít nhất12/16 conditional joint passes mỗi run,
unconditional cũng phải đạt, nhóm output trùng≤4; format3–5,
fluency≥3, follows_prefix/new_event/self_consistent=1, unclear=0. Với
unconditional phải đáp ứng yêu cầu đúng3câu. Hiện **0/68 nhãn mới**, screen
pending. 34 nhãn tác giả có hỗ trợ AI từ lần trước không được chuyển sang
panel này. Một người chấm không tạo ra đánh giá độc lập hoặc inter-rater.

[`score_q3a_recovery.py`](../scripts/score_q3a_recovery.py) ràng buộc đủ68
đoạn, source, checkpoint, bản Markdown hiển thị và rule gốc SHA
`590471e3dc722b083e95473c6b3648b18aab7abf0c5746ad1e5d6358d4da7910`.
Phiếu trống cho pending; kiểm trên bản sao từ chối thay đoạn hiển thị,
giảm ngưỡng và giá trị binary2. Không sửa nhãn thật, tạo nhãn người hoặc
tự mở quyền train. Việc mở rộng cần xét riêng tính hợp lệ khoa học, protocol
và ngân sách sau khi có nhãn thật; conjunction của bốn screen không thay
cho quyết định thiết kế nghiên cứu.

**Persistence và bước tiếp theo.** Drive giữ full initial/latest/previous/
final checkpoints, optimizer/RNG/cursors và metric từng update, validation,
environment, resource ledger, source/data bundles. ZIP cuối351.131.821bytes,
SHA `64c26d2397cb547f9830dc4bfda9ae70bc0d705b3bc2f4dec35f306024f74d79`,
được tải lại độc lập qua4parts;26payloads khớp. Model tensors initial khớp
parent, final khớp latest, quotas/metric counts và tính hữu hạn đều đạt.
Raw stories, weights, outputs và labels giữ private; Git lưu code và aggregate.

Tiếp theo là chấm68mẫu với thời gian đọc thật và evidence, rồi áp dụng rule
không đổi; không diễn giải PPL thấp thành writing pass. Nếu vẫn không đạt,
giữ kết quả âm và sửa/dừng/gộp câu hỏi theo protocol, không tự tăng grid,
seed hay budget. Test chính, B/C/Q1 training và build LaTeX vẫn chưa mở.
Pilot này chưa chứng minh lợi ích MIM, chat hoàn chỉnh hoặc khả năng được
nhận Q3; các mốc bản thảo có kết quả chính/đã nộp/được nhận/xuất bản vẫn
chưa được xác lập.
