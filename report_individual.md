# Report C-M1 — MaiTuanAnh-2A202603574

Frozen at `2026-12-04T11:11:53+07:00` · benchmark `tau2-bench-retail` @ `7c1e4b9a2f05` · harness `dac13471cfe4` (git, dirty=False)

## 0. Pre-flight
- Benchmark pin verified: **True** (tree `f41886b8be0205b2…`)
- Harness matches instructor release `3f9d2c61b8a0`: **True**
- Dependencies match requirements.lock: **True** (Python 3.12.4)
- Slice checksums: retail_dev_task_ids.json=True, bfcl_fallback_task_ids.json=True, reference_score.json=True
- Pilot (3 tasks, n=1, cap $2): problems = none
- Fallback to BFCL multi-turn: **False** — Stay on tau2-bench-retail: longest simulator failure streak 12.0 min <= 15.0 min and spend $0.00 <= $15.00.

## 1. Audit of the 60-trajectory calibration slice (Gate 1)
| audit_label | count | share |
|---|---|---|
| Valid | 38 | 0.6333 |
| Ambiguous-Instruction | 6 | 0.1 |
| Checker-Bug | 7 | 0.1167 |
| Simulator-Drift | 5 | 0.0833 |
| Env-Flake | 4 | 0.0667 |

Double audit (6 trajectories = 10 %): Cohen's κ = **0.3571**

| trajectory_id | primary_label | peer_label | final_label | rule |
|---|---|---|---|---|
| traj_010 | Valid | Ambiguous-Instruction | Ambiguous-Instruction | ambiguity-wins |
| traj_024 | Simulator-Drift | Simulator-Drift | Simulator-Drift | agree |
| traj_029 | Env-Flake | Simulator-Drift | Env-Flake | evidence-wins |
| traj_035 | Valid | Valid | Valid | agree |
| traj_040 | Ambiguous-Instruction | Ambiguous-Instruction | Ambiguous-Instruction | agree |
| traj_058 | Checker-Bug | Valid | Checker-Bug | evidence-wins |

Exclusion log (task level):

| id | reason | trajectories |
|---|---|---|
| retail_000 | Ambiguous-Instruction | traj_008 traj_040 traj_049 |
| retail_006 | Checker-Bug | traj_027 traj_032 |
| retail_007 | Ambiguous-Instruction | traj_010 |
| retail_011 | Ambiguous-Instruction | traj_033 traj_048 |
| retail_031 | Checker-Bug | traj_038 traj_046 traj_056 |

> TEAM NOTE: explain one Checker-Bug and one Simulator-Drift case in your own words (quote the trajectory).

- **Checker-Bug (`traj_027`, task `retail_006`, `raw_status=fail`):** Khi kiểm tra đáp án chuẩn (golden answer) của `retail_006`, intent của người dùng yêu cầu thao tác trực tiếp trên đơn `#W3100642`, nhưng `golden_actions` lại không có write action nào tác động lên `#W3100642` (`no golden action on #W3100642 requested by the user`). Vì golden answer sai so với yêu cầu task, hệ thống gắn nhãn `Checker-Bug` với action `Exclude` để loại `retail_006` khỏi tập sạch. (Ngoài ra ở các ca như `traj_018` thuộc `retail_024`, checker cũ v0.2.4 chấm `reward=1` dù strict end-state hash thực tế `fail`, nên action là `Patch Checker`.)
- **Simulator-Drift (`traj_005`, task `retail_016`, `raw_status=fail`):** User simulator đóng vai `Mei Chen` (zip `44773`) nhưng lại cung cấp mã đơn `#W2144641` không thuộc về tài khoản `mei_chen_2439` (*"The order number is #W2144641"*), khiến `get_order_details` trả về `"Error: order #W2144641 not found"` và agent phải chuyển cho nhân viên hỗ trợ (`transfer_to_human_agents`). Đây là lỗi simulator bịa/nhầm thông tin đơn hàng không có trong DB, nên được gắn nhãn `Simulator-Drift` (`Flag`).

## 2. OFAT gap attribution (Gate 2)
| run | harness | simulator | model | trials | passes | pass_1 | delta_passes | delta_pass_1 | attribution |
|---|---|---|---|---|---|---|---|---|---|
| Run 0 (Local) | team | local | team | 100 | 43 | 0.43 |  |  |  |
| Run 1 | ref | local | team | 100 | 67 | 0.67 | 24 | 0.24 | Δ_Harness |
| Run 2 | ref | ref | team | 100 | 74 | 0.74 | 7 | 0.07 | Δ_Simulator |
| Run 3 (Ref) | ref | ref | ref | 100 | 90 | 0.9 | 16 | 0.16 | Δ_Model |
| Gap (Run 3 - Run 0) |  |  |  | 100 |  |  | 47 | 0.47 |  |
| Reference (GV) |  |  |  | 100 | 90 | 0.9 |  |  |  |
| Replication residual (Ref - Run 3) |  |  |  | 100 |  |  | 0 | 0.0 |  |

![waterfall](reports/waterfall_gap.png)

On the 50-task retail dev slice (100 trials), Run 0 (Local) scored pass^1=0.4300 (43/100) versus Run 3 (Ref) pass^1=0.9000 (90/100), a total gap of +47.00 percentage points (+47 passes). OFAT attribution decomposes this gap into Δ_Harness=+24 passes (+24.00 pp, 51.1% of gap), Δ_Simulator=+7 passes (+7.00 pp, 14.9% of gap), Δ_Model=+16 passes (+16.00 pp, 34.0% of gap). Because Harness accounts for the largest shift (+24 passes), fixing Harness is priority #1. Run 3 matches the GV reference (0.9000) with a replication residual of +0 passes (+0.00 pp).

## 3. Dev baseline (Gate 3)
Metadata: domain/SHA = `tau2-bench-retail`/`7c1e4b9a2f05`, N = 45, k = 4, n = 4, simulator = `usersim-ref-2026-08-20`, config = {'harness': 'team', 'simulator': 'ref', 'model': 'team'}

| metric | value | 95% CI |
|---|---|---|
| pass^1 | 0.4722 | Wilson [0.4006, 0.545] |
| pass^4 | 0.3333 | bootstrap [0.2, 0.4667] |

pass^j curve: j=1: 0.472, j=2: 0.415, j=3: 0.372, j=4: 0.333

| unit economics | value |
|---|---|
| attempts (incl. retries) / trials / solved | 190 / 180 / 85 |
| target-agent cost, all attempts (USD) | 1.3636 |
| **cost per solved task (USD)** | 0.0160 |
| **latency per solved task (s)** | 25.89 |
| P50 / P95 latency of solved trials (s) | 12.62 / 19.39 |
| eval overhead — user simulator (USD) | 1.0714 |

### 5-bucket failure breakdown
| rank | bucket | count | share | leverage | priority_score |
|---|---|---|---|---|---|
| 1 | Harness / Infra Error | 70 | 0.7368 | 0.9 | 0.6631 |
| 2 | Tool Schema / Arg Error | 9 | 0.0947 | 0.7 | 0.0663 |
| 3 | Policy / Reasoning Violation | 7 | 0.0737 | 0.6 | 0.0442 |
| 4 | Context / State Tracking Loss | 8 | 0.0842 | 0.4 | 0.0337 |
| 5 | Simulator / Ambiguity Breakdown | 1 | 0.0105 | 0.2 | 0.0021 |
| 6 | Other | 0 | 0.0 | 0.0 | 0.0 |

'Other' share = 0.0% (gate: ≤ 15 %). Top-2 for sprint N21: **Harness / Infra Error**, **Tool Schema / Arg Error**.

> TEAM NOTE: for each of the top-2 buckets, describe the concrete fix you will ship in N21 and the metric you expect to move.

1. **Harness / Infra Error (rank 1, 70/95 failures = 73.68%, priority_score = 0.6631):**
   - *Nguyên nhân gốc & sửa cụ thể trong N21:* Phần lớn lỗi đến từ việc harness cắt ngắn tool output (`tool_output_max_chars=545` gây `"[truncated by harness]"` làm agent mất dữ liệu đơn hàng/sản phẩm) và một phần từ `max_turns` / `429` khi gọi lại nhiều lần. Trong N21, bỏ hoặc nâng ngưỡng cắt tool output (tương tự `ref` harness), bật `parallel_reads=True` và `refetch_per_intent=False` để giảm số lượt gọi thừa, đồng thời giữ retry/backoff cho lỗi `429`.
   - *Metric kỳ vọng cải thiện:* Giảm mạnh số ca `Harness / Infra Error`, tăng `pass^1` (từ `0.4722`) và `pass^4` (từ `0.3333`), đồng thời giảm `latency_per_solved_task_sec` (`25.89s`) và `cost_per_solved_task_usd` (`$0.0160`).
2. **Tool Schema / Arg Error (rank 2, 9/95 failures = 9.47%, priority_score = 0.0663):**
   - *Nguyên nhân gốc & sửa cụ thể trong N21:* Agent truyền sai kiểu hoặc thiếu tham số khi gọi write tool (nhất là `address` dict, `item_ids` / `new_item_ids`) và không tự sửa sau khi nhận thông báo lỗi `"Error: ..."`. Trong N21, bổ sung ví dụ schema JSON chuẩn và hướng dẫn đọc kỹ thông báo lỗi để self-correct trong `system_prompt_team.md`, kết hợp kiểm tra schema nhẹ trước khi thực thi tool.
   - *Metric kỳ vọng cải thiện:* Giảm tỷ lệ lỗi `Tool Schema / Arg Error` không hồi phục, kéo `pass^1` và `pass^4` đi lên và giảm số turn/retry lãng phí.

## 4. Frozen manifest (Gate 4)
- target model `acme-agent-8b-2026-10-01`, simulator `usersim-ref-2026-08-20`
- system prompt sha256 `d86a2784c728a8b6…`
- protocol k=4, n=4, hard budget cap N21–N23 = **$27.40**
