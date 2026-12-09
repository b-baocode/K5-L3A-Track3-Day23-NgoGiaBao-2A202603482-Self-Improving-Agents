# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | _(điền)_ |
| Lý do chọn ngưỡng trước val | Chốt ở CP2, trước khi có ứng viên và trước mọi lượt val. `min_net_gain` = 4: trên 40 cặp, b − c ≥ 4 tương ứng +10 pp, đủ lớn để không chấp nhận dao động vài bài. `max_broken` = 2: cho phép tối đa 2 bài bị làm hỏng, vì mức tăng ròng có thể che việc làm hỏng bài khác. `max_protected_broken` = 0 và `max_critical` = 0 (cố định): không đánh đổi bài quan trọng hay lỗi chạy. `max_token_increase_pct` = 20: ứng viên chỉ nối 1–3 câu vào prompt, nên tăng hơn 20 % là dấu hiệu nhồi context. `require_significance` = false (alpha 0,10 vẫn báo): với 40 cặp, McNemar có lực thấp, nên p và CI 90 % được báo để đọc độ chắc chắn, còn quyết định dựa trên tăng ròng và số bài hỏng. |
| Có dùng ứng viên mẫu hoặc sửa tay không | _(điền)_ |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Cấu hình khóa, ứng viên và cụm dev | _(điền)_ |
| Dự đoán, bảng ghép cặp và thống kê | _(điền)_ |
| Token, quyết định và rollback | _(điền)_ |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | _(điền)_ |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | _(điền)_ |
| Δpass và Δtoken: dự đoán so với đo thật | _(điền)_ |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | _(điền)_ |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | _(điền)_ |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | _(điền)_ |
| Bước tiếp theo và cách kiểm chứng | _(điền)_ |
