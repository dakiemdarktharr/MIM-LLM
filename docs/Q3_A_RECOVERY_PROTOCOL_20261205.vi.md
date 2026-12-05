# Q3-A — recovery có đối chứng, 05/12/2026

Người dùng đã yêu cầu chẩn đoán, sửa nền và chạy thử nghiệm nhỏ trên Colab
Pro+, giữ ngưỡng và lưu metric/checkpoint vào Drive. Chỉ mở thử nghiệm dưới
đây; không mở 24 run chính, seed khác, B/C/Q1, test, tokenizer fitting, mua CU
hoặc build LaTeX. Đây là engineering feasibility, không phải đóng góp mới.

## Chẩn đoán và dữ liệu

Giữ failure c18: Transformer 7/16, minGRU 6/16 qua audit tác giả có AI hỗ trợ.
General validation PPL tăng sau SFT (9,40945→83,43866; 11,56888→125,21978),
một seed, chưa có matched continued-LM control nên chưa xác định nguyên nhân.
Audit cố định 128 train-LM +128 train-SFT không thấy lỗi shift/mask/EOS/budget;
ba probe tokenizer Unicode roundtrip đúng. Có mẫu mojibake trong 8/128 và
5/128 targets. Không coi kiểm 256 rows là chứng minh toàn corpus đúng.

Train mới dùng map hữu hạn các chuỗi quote/dash mã hóa sai xác định được;
không đoán prefix cụt. Giữ bản gốc; validation byte-identical, test không mở,
tokenizer/vocab không fit. Vẫn 300.000 LM sources và 271.170 SFT rows:
135.905 unconditional, 135.265 conditional. Có 90.905 replacement operations
trên representation LM/SFT, không phải số lỗi độc lập. 19.519 LM documents và
10.010 đoạn prompt/response SFT đổi; còn 14.468 LM texts và 3.567 đoạn SFT có
prefix chưa sửa. Không gọi preprocessing là làm sạch hoàn toàn. V2 sau style
fix có đúng payload byte như V1, manifest/source hash mới; giữ cả hai.

Data ID: `894d635d93b1460d072cbff0cb83ed943e0b45652ab6807c150e102c4c83850c`.
Attribution và license nguồn TinyStories giữ như DATA_NOTICES; không đưa raw
stories hoặc weights lên GitHub.

## Thiết kế chốt trước optimizer

Plan: `a29c56edaf6ac8da04a38cfa662516c07ea47e41cffcc11297537d29ea5c93e2`.

| Nhánh mỗi backbone | Tổng targets | SFT | LM replay |
|---|---:|---:|---:|
| sft_only | 2.000.000 | 2.000.000 | 0 |
| lm_replay | 2.000.000 | 1.000.000 | 1.000.000 |

Hai backbone: Transformer **3.681.984** params và minGRU factorized
**3.682.887** params; seed 0, cùng LM80M checkpoint đã lưu trong mỗi cặp.
Không chọn checkpoint theo output đẹp. Bốn exact IDs trong recovery_plan và
training_permission; đều là baseline, chưa phải MIM/chat. Fresh AdamW mỗi
nhánh, batch4, norm clip1, matrix decay0,1/bias-norm0; LR warmup100k targets
lên0,0003/cosine xuống0,00003 tại2M. Replay cân theo targets từng task,
giữ thứ tự nguồn SFT theo seed và cap chính xác batch cuối.

Cả hai nhánh dùng cùng cleaned train pool. Khớp tổng targets không khớp số
SFT targets, input tokens, updates, FLOPs hay thời gian: ghi và báo sai lệch.
So sánh này kiểm lịch học, không cô lập preprocessing; khác với SFT20M cũ
cả ở budget nên không là ablation chỉ đổi một yếu tố của trajectory cũ.

## Tài nguyên và persistence

Tối đa **3 lượt ×1.100s**, lượt đầu **900s** để có chỗ setup/sync trong soft
window20phút. Whole-session cap **3.600s** từ mốc cấp máy ghi trong receipt.
Observed balance-drop cap **6CU**; rate≤6CU/h, balance≥20, T4/L4 Pro+ đúng
tài khoản, ưu tiênT4. Đây là trần, chưa phải đo CU/giờ GPU thật. Đọc UI trước
mỗi lượt, không suy hóa đơn từ giây chạy. Không đủ thì incomplete, không tăng
cap hoặc mua thêm. Giữ mount giữa bước hợp lệ, trả máy khi GPU xong/cap/lỗi.

Đối chiếu init tensors với parent, lưu/hash Drive checkpoint0-update trước
optimizer. Checkpoint250updates, validation hai objective2000updates/final,
sync/hash Drive sau chunk≤120s và giữ previous. Ledger reserve trước update,
lỗi vẫn dùng slot. Ghi CE/task/targets/input tokens/gradient/LR/cursor/epoch/
time/VRAM/environment, checkpoint và code/data hashes. Export ZIP/manifest/
parts100MiB và đọc lại cloud độc lập. Không giữ GPU idle vô hạn để né xác thực.

## Đánh giá giữ nguyên ngưỡng

Recipe: `f9d58e4dbd5d3dbf53d99b90cc5a91259ae5845d06e6c5f1cbdec58ecba76d0e`.
Chọn trước optimizer16 conditional validation nguồn theo ID, loại16nguồn cũ,
cộng unconditional đúng3câu; không chọn lại sau xem output. Đây là development,
không phải test mới. Mỗi run17output, tổng68; CPU FP64 canonical,
T0,8/top40/seed17/max128/EOS. Giữ full/cache/step/causality/reset checks,
absolute logits≤1e-10, argmax0, decode-policyL1≤1e-4 trước sinh thật.

Giữ **12/16 conditional joint passes**, unconditional phải đạt, nhóm trùng
lớn nhất≤4. Format3–5, fluency≥3, follows_prefix/new_event/consistency=1,
unclear=0. Rule gốc không đổi. Packet mới ẩn run/arm, nhãn người và timing
phải thật; không biến một tác giả có gợi ý AI thành hai người độc lập.
Train xong không tự mở matrix chính. General validation NLL/PPL trên cùng
300nguồn/EOS; lưu per-source và source bootstrap conditional trên checkpoint.
SFT PPL riêng, không thay general PPL; một seed chưa có across-seed uncertainty.

Nếu không phục hồi được khả năng viết thì giữ kết quả âm và dừng/đổi/gộp câu
hỏi, không chạy lặp cấu hình/seed đến khi thuận chiều. Không hứa đạt Q3/Q1.

## Engineering trước chạy thật

Bốn synthetic tests đạt: init, exact quotas, bitwise optimizer/resume và
reject plan không cấp. Bốn boundary/mask/dense-gradient tests cũ đạt. Lần
gọi test đầu bị policy chặn vì chưa ghi exact IDs, không có optimizer update;
sau khi ghi IDs theo quyền mới mới chạy. Không nới guard. Ruff đạt. Source
foundation c18, test và công việc Q2/ReadTrace/PathSynergy không bị sửa.
Colab CLI đã được cân nhắc: native Windows không hỗ trợ và không có WSL;
dùng connector/browser đã cấp, không cài WSL hoặc tạo quyền truy cập khác.
