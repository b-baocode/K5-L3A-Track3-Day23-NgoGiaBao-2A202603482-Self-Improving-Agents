# Báo cáo quyết định

## Điều kiện đo

| Mục | Ghi nhận |
|---|---|
| Mode và model thực dùng | `mock` cho mọi lượt (dev, propose, val theo cặp, smoke), model ghi trong trace là `qwen/qwen3-coder-30b-a3b-instruct`, seed 2311, 0 USD, không gọi mạng. Chạy bằng Python 3.12.16 trong WSL2 Ubuntu, vì trên Windows tool sinh lại tác vụ ghi CRLF nên preflight báo sai checksum dữ liệu (`task_hashes_ok: false`) dù tệp trong repo đúng LF. |
| Lý do chọn ngưỡng trước val | Chốt ở CP2, trước khi có ứng viên và trước mọi lượt val. `min_net_gain` = 4: trên 40 cặp, b − c ≥ 4 tương ứng +10 pp, đủ lớn để không chấp nhận dao động vài bài. `max_broken` = 2: cho phép tối đa 2 bài bị làm hỏng, vì mức tăng ròng có thể che việc làm hỏng bài khác. `max_protected_broken` = 0 và `max_critical` = 0 (cố định): không đánh đổi bài quan trọng hay lỗi chạy. `max_token_increase_pct` = 20: ứng viên chỉ nối 1–3 câu vào prompt, nên tăng hơn 20 % là dấu hiệu nhồi context. `require_significance` = false (alpha 0,10 vẫn báo): với 40 cặp, McNemar có lực thấp, nên p và CI 90 % được báo để đọc độ chắc chắn, còn quyết định dựa trên tăng ròng và số bài hỏng. |
| Có dùng ứng viên mẫu hoặc sửa tay không | Không. Ứng viên do `python run.py propose` sinh từ `submission/idea.json` (`used_example: false`, `edited_by_human: false`). Lesson tự viết từ `tasks/dev/*/issue.md` và source dev, không lấy câu từ `candidates/example_v1/` hay tệp bị cấm. |

## Bảng từ bằng chứng

Chạy `python run.py report-tables` để sinh bảng sau. Không sửa tay.

<!-- tables:auto -->
| Chỉ số | Kết quả |
|---|---|
| Ứng viên | v1 |
| Tệp thay đổi | system_prompt.md |
| SHA-256 cấu hình v0 | 964ede15b100d6215f1234a16d2165c93deacaf6119de153417ed8f2e63e973c |
| SHA-256 cấu hình ứng viên | e8249ade01ac9bc6323337244421b69c2043242b983c84b92e645a7c0b7074f7 |
| Cụm dev | chunk:edge_empty (3), dedupe:edge_order (3), moving_average:edge_window (3) |
| Dự đoán Δpass | 20 pp |
| Dự đoán Δtoken | 15 % |
| Cùng đạt / cải thiện b / hồi quy c / cùng trượt | 17 / 12 / 3 / 8 |
| Hồi quy protected | 0 |
| Δpass | 22,50 pp |
| McNemar exact p | 0,0352 |
| Khoảng tin cậy 90 % | 7,50 đến 37,50 pp |
| Δtoken | 16,91 % |
| Quyết định | REJECT |
| Rollback | v0, smoke 3/3 |
<!-- /tables:auto -->

## Lập luận

| Mục | Phân tích |
|---|---|
| Mỗi câu thêm vào dựa trên bằng chứng dev nào (task_id, bạn thấy gì) | Lesson có 3 câu nối vào cuối prompt v0, mỗi câu ứng với một cụm dev 3 tác vụ (mỗi tác vụ qua test `visible` nhưng trượt event `evaluator`). (1) Chunk: `dev-chunk-50ce085b3a`, `dev-chunk-5a0b7d48d0`, `dev-chunk-f227677edf` trượt tag `edge_empty`; source dùng `range(0, len(items)-size+1, size)` nên bỏ lô cuối, issue yêu cầu "keep the final partial batch. Reject empty input and nonpositive size". (2) Dedupe: `dev-dedupe-0ca8583033`, `dev-dedupe-8b4a15e2ea`, `dev-dedupe-d3da4beb4a` trượt `edge_order`; source dùng `sorted(set(items))`, issue yêu cầu "keep the first occurrence of each item in encounter order. Accept lists as items". (3) Moving average: `dev-moving-average-67f4d2b7bd`, `dev-moving-average-e03ee8f35c`, `dev-moving-average-fb26dc304b` trượt `edge_window`; source dùng `range(len(items)-window)` (thiếu cửa sổ cuối), issue yêu cầu từ chối window không dương hoặc dài hơn input. `target_cluster` ghi là `chunk:edge_empty`, nhưng ứng viên thực chất nhắm cả ba cụm trong một tệp. |
| Quyết định là gì, mỗi lý do ứng với ngưỡng nào | **REJECT**, gate thoát mã 1, chạy lại cho cùng JSON. Chỉ một ngưỡng bị vi phạm: c = 3 > `max_broken` = 2. Các ngưỡng còn lại đều đạt: b − c = 9 ≥ `min_net_gain` = 4, c_protected = 0 ≤ 0, critical = 0 ≤ 0, Δtoken 16,91 % ≤ 20 %. Significance tắt nên p = 0,0352 chỉ được báo, không quyết định. Không release, `ACTIVE` giữ v0; rollback drill vẫn chạy đạt. |
| Δpass và Δtoken: dự đoán so với đo thật | Δpass dự đoán +20 pp, đo +22,50 pp (v0 20/40, v1 29/40), lệch +2,5 pp, nằm trong CI 90 % [7,5; 37,5]. Nhưng thành phần khác dự đoán: phần tăng đúng kỳ vọng ở chunk (+4) và dedupe (+4), còn moving_average 0/5 (kỳ vọng tăng). Phần bù đến từ 4 bài b ngoài nhóm nhắm tới, cùng với 3 bài c. Δtoken dự đoán +15 %, đo +16,91 % (466,55 lên 545,43 token mỗi tác vụ), lệch +1,9 điểm, do 3 câu dài hơn ước tính ban đầu. |
| Bài nào đổi đạt/trượt, thuộc nhóm lỗi nào. Nêu ít nhất một bài bị làm hỏng (c), nếu không có ghi c = 0 | **b = 12:** chunk `edge_empty` 4/5 (gồm protected `val-chunk-89d0ae5397`), dedupe `edge_order` 4/5 (gồm protected `val-dedupe-461eceb584`), và 4 bài ngoài nhóm nhắm tới: `val-normalize-name-9e8f1ddaab` (`edge_unicode`), `val-paginate-2f5a39369a` (`edge_bounds`), `val-parse-ts-8ddd7cdd5c` (`edge_tz`), `val-round-money-a9c0827bec` (`edge_rounding`). **c = 3, đều ngoài nhóm nhắm tới, không bài nào protected:** `val-merge-config-49cb7a0c98` và `val-merge-config-70676c0963` từ đạt thành trượt `edge_none` (giữ None tường minh khi gộp cấu hình), `val-round-money-5f2bccfabe` từ đạt thành trượt `edge_rounding`. Moving average 5/5 vẫn trượt `edge_window` ở cả hai bản, nên câu thứ ba không có tác dụng. Đọc: thêm chỉ dẫn biên cho ba họ làm agent kém chú ý hơn tới các quy tắc sẵn có trong prompt (None khi gộp settings, ROUND_HALF_UP), nên một số bài họ khác đổi theo cả hai chiều. |
| Val còn hạn chế gì (ít mẫu, thiên lệch khi chọn ứng viên) | 40 cặp, mỗi họ chỉ 5 bài, nên một flip là 2,5 pp và CI 90 % rộng 30 pp. Quyết định nằm sát ngưỡng: chỉ cần một bài c ít hơn là đổi thành ACCEPT, nên kết luận dễ lật giữa hai lần đo (BENCHMARK cho thấy ở mode live b dao động 2–4 với cùng ứng viên). 7 trong 15 flip thuộc họ mà lesson không nhắc, tức là có biến động không do thay đổi gây ra theo cách dễ giải thích. Lượt này chỉ có một ứng viên, chưa chọn theo điểm val; nếu thử thêm ứng viên trên cùng val rồi giữ bản cao nhất thì val không còn là bằng chứng độc lập. Mode mock là phép đo tất định trên dữ liệu tự sinh, không đại diện cho model thật. |
| Held-out so với val, chưa có thì ghi CHƯA ĐO | CHƯA ĐO. Giảng viên đo held-out sau freeze (`results/FREEZE.json`) trên v0 và ứng viên đã khóa. |
| Bước tiếp theo và cách kiểm chứng | Vì REJECT, giữ v0. Vòng sau, trên workspace mới và trước khi xem val: (1) thu hẹp ứng viên vào chunk và dedupe (hai câu đã có tác dụng), bỏ câu moving average không hiệu quả, để giảm token và giảm nhiễu lên các họ khác; (2) thêm trace dev cho merge_config và round_money để kiểm xem câu mới có làm mất quy tắc None hay ROUND_HALF_UP không, trước khi khóa; (3) khóa PREREG mới trước ứng viên, chạy val theo cặp và gate lại. Kiểm chứng: c ≤ 2 và c_protected = 0 trên val, sau đó so với held-out để xem phần tăng ở chunk và dedupe có giữ được không. |
