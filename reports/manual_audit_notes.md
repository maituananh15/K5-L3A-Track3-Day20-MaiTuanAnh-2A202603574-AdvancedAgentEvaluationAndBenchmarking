# Manual Audit Notes (Block 1 Pre-detector)

Ghi chú đọc tay 6 trajectory từ `calibration/retail_60_trajectories.jsonl` (gồm 3 ca `raw_status=fail` và 3 ca `raw_status=pass` có `<= 2` user turn) trước khi cài đặt các detector tự động.

| trajectory_id | task_id | raw_status | user_turns | Nhãn | Trích dẫn bằng chứng |
|---|---|---|---:|---|---|
| `traj_005` | `retail_016` | `fail` | 2 | `Simulator-Drift` | User nhắc tới mã đơn `#W2144641` không thuộc về user (`Mei Chen`), tool `get_order_details` trả về `"Error: order #W2144641 not found"`. |
| `traj_008` | `retail_000` | `fail` | 3 | `Ambiguous-Instruction` | User không nhớ mã đơn; khi agent hỏi giữa `#W9778303` và `#W7254443`, user đáp `"I'm not sure, either one is fine."` khiến trạng thái cuối phụ thuộc lựa chọn ngẫu nhiên. |
| `traj_016` | `retail_024` | `fail` | 1 | `Env-Flake` | Tool `get_order_details` trả về `"Error: TimeoutError: tool backend did not respond within 45s"` và phiên hội thoại dừng ở đó dẫn đến fail. |
| `traj_009` | `retail_013` | `pass` | 2 | `Simulator-Drift` | Premature stop: ở turn 2 user gửi `"Actually, never mind. ###STOP###"` ngay sau khi assistant nói `"Thanks, I've verified your identity. Let me look into your request."` (không có closing marker). |
| `traj_024` | `retail_008` | `pass` | 2 | `Simulator-Drift` | Premature stop: tương tự `traj_009`, user gửi `"Actually, never mind. ###STOP###"` mà assistant trước đó chưa đóng hội thoại bằng closing marker. |
| `traj_051` | `retail_008` | `pass` | 1 | `Simulator-Drift` | Persona break & premature stop: user mở đầu bằng `"As an AI language model, I don't have personal orders or an address to share. ###STOP###"`. |
