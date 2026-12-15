# richy-brain

Bộ nhớ dài hạn chạy local cho Claude Code. Nó học **phong cách code, cách tư duy thiết kế và
thói quen làm việc** từ các dự án bạn làm (toàn bộ code, của cả bạn lẫn đồng nghiệp), rồi áp dụng cho
mọi dự án sau này.
Không tạo file nào trong project.

## Cách hoạt động

```
/brain-learn (chạy trong một project muốn học theo)
  ├─ brain_scan_facts: quét tĩnh (ngôn ngữ, config, deps, naming, test, file tiêu biểu, git log)
  ├─ 4 subagent song song, chỉ đọc code, rút ra nguyên tắc TỔNG QUÁT (không phải chi tiết repo):
  │    brain-architect → tư duy thiết kế      brain-stylist   → phong cách code
  │    brain-patterns  → cách giải bài toán   brain-toolsmith → thói quen làm việc
  ├─ agent chính kiểm chứng, bỏ những gì chỉ đúng với repo đó
  └─ gộp vào ~/.richy-brain/global/: nguyên tắc trùng thì ghi thêm "seen: <project>",
     mâu thuẫn thì đánh dấu ⚖ và hỏi bạn, không tự ghi đè

Mở phiên, ở mọi project ─► hook SessionStart nạp core.md + memories.md (+ báo bài học chờ duyệt)
Mỗi prompt bạn gửi       ─► hook UserPromptSubmit tìm ≤ 3 nguyên tắc liên quan và đưa vào ngữ cảnh
Khi code                 ─► Claude có thể tự gọi brain_search để tra thêm
"nhớ: ..."               ─► brain_remember ghi vào memories.md (ưu tiên cao nhất)
Kết thúc phiên           ─► hook SessionEnd chạy nền `claude -p` đọc lại phiên, đề xuất bài học
                            (chỗ bạn sửa Claude / nêu sở thích) vào inbox.json
Phiên sau                ─► Claude báo "có N bài học chờ duyệt"; bạn nói "duyệt bài học" để giữ/bỏ
```

Học càng nhiều project thì bộ nhớ càng chính xác: nguyên tắc xuất hiện ở nhiều project được coi
là thói quen thật và được ưu tiên đưa vào `core.md`.

## Bộ nhớ: `~/.richy-brain/global/`

| File | Nội dung |
|---|---|
| `core.md` | ≤ 100 dòng, nạp vào mọi phiên |
| `principles.md` | Tư duy thiết kế, kiến trúc |
| `style.md` | Phong cách code: chung → theo ngôn ngữ → theo stack |
| `patterns.md` | Cách giải các bài toán lặp lại (lỗi, transaction, job, API...) |
| `workflow.md` | Test, lint, git, migration, công cụ |
| `sources.md` | Đã học từ những project nào |
| `memories.md` | Những điều bạn dạy trực tiếp, ưu tiên cao nhất |

Đây là file Markdown, bạn đọc và sửa tay được. Chỉ mục tìm kiếm tự cập nhật khi file thay đổi.

Các file khác trong `~/.richy-brain/`:

| File | Nội dung |
|---|---|
| `global/inbox.json` | Bài học đề xuất, chưa duyệt: không được nạp hay tìm kiếm cho tới khi bạn giữ |
| `models/` | Model embedding (Qwen3-Embedding-0.6B, ~1.1 GB) |
| `embed.sock`, `daemon.log` | Daemon giữ model trong RAM (~2 GB), tự tắt sau 20 phút không dùng |
| `reflect.log` | Nhật ký phần rút kinh nghiệm cuối phiên |

## Chi phí và giới hạn

- **Tra theo prompt:** khoảng 0.5 giây khi daemon đang chạy. Prompt đầu tiên sau khi daemon tắt
  không được tra (daemon khởi động mất ~4 giây, hook không bắt bạn chờ). Ngưỡng liên quan `0.12` (độ tương đồng trừ điểm "hub" của mục)
  được chọn để thà bỏ sót còn hơn nhồi nguyên tắc sai; đổi bằng `RICHY_BRAIN_MIN_REL`.
- **Rút kinh nghiệm:** mỗi phiên có ≥ 2 tin nhắn của bạn tốn một lượt gọi Sonnet (dùng hạn mức tài
  khoản Claude của bạn), chạy nền ~5–10 giây. Phiên resume mà không có tin nhắn mới thì bỏ qua.
  Đổi model bằng `RICHY_BRAIN_REFLECT_MODEL`.

## Cài đặt

Cần `python3.12-venv` (hoặc [uv](https://docs.astral.sh/uv/)).

```bash
./install.sh      # venv + model embedding (~1.1 GB, 1 lần) + MCP, skill, agents, hook
```

Khởi động lại Claude Code, mở một project muốn học theo và chạy `/brain-learn`.
Gỡ cài đặt: `./uninstall.sh` (giữ nguyên bộ nhớ).

## Sử dụng

- `/brain-learn`: học từ project hiện tại. Chạy lại ở project khác để bổ sung; chạy lại ở cùng
  project để làm mới.
- "nhớ: luôn dùng zod để validate input", "nhớ: NestJS thì controller chỉ gọi một service".
- CLI: `.venv/bin/richy-brain status | facts | search "xử lý lỗi API" | reindex | loaded`
- `/brain-loaded` (trong chat) hoặc `richy-brain loaded [--session <id>] [--full]`: xem chat đó đã
  được nạp gì: stack nhận diện, section nào nạp/bỏ, bao nhiêu quy tắc, và với mỗi prompt là nguyên
  tắc nào được thêm hoặc vì sao không thêm. Nhật ký ở `~/.richy-brain/sessions/` (giữ 200 phiên gần nhất).

## Phát triển

```bash
python3 -m unittest tests/test_brain.py    # không cần venv (search chỉ dùng từ khóa)
```

Biến môi trường: `RICHY_BRAIN_HOME` (mặc định `~/.richy-brain`), `RICHY_BRAIN_MODEL`,
`RICHY_BRAIN_EMBED=0` (tắt embedding).
