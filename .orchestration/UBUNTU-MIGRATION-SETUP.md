# Hướng Dẫn Chuyển & Setup Toàn Bộ Dự Án ContractDiff (AEDD) Sang Ubuntu Với Codex, Claude Code & Antigravity

> **Mục đích:** Chuyển toàn bộ mã nguồn, lịch sử Git (10/10 milestones đã Gate 6 `APPROVED`), hồ sơ nghiên cứu `.orchestration/`, dữ liệu luận văn untracked và bộ 3 CLI agents (**Antigravity `agy`**, **Claude Code `claude`**, **OpenAI Codex `codex`**) sang máy **Ubuntu 22.04 / 24.04 LTS (x64/ARM64)** để tiết kiệm RAM và chạy tiếp liền mạch từ `aedd/integration` (`cfee62a0b6438b382e7d088e325c8ae5fc0046d0`).

---

## 0. Khuyến nghị tối ưu RAM trên Ubuntu

- **OS khuyên dùng:** Ubuntu 24.04 LTS (Desktop nhẹ hoặc Ubuntu Server + SSH/tmux).
- **RAM tối thiểu theo RAM Gate dự án:** `AvailPhys >= 8.0 GiB` khi chạy full backend regression, frontend build, harness và Headless Chrome E2E.
- **Mẹo giữ RAM trống cao:**
  - Khi chạy full test/benchmark, đóng trình duyệt Chrome/IDE nặng không cần thiết.
  - Kiểm tra RAM trống trước khi chạy tác vụ nặng:
    ```bash
    free -h
    # Cột "available" phải >= 8.0Gi
    ```
  - **Không** chạy đồng thời nhiều tác vụ nặng (`MAX_CONCURRENT_HEAVY_TASKS = 1`).

---

## 1. Bước 1 — Đóng gói dữ liệu từ máy Windows hiện tại

Chạy các lệnh sau trong **PowerShell** trên máy Windows để tạo gói backup sạch (~100 MB tổng cộng; **KHÔNG** copy `.venv/` hay `frontend/node_modules/`):

```powershell
$BACKUP = "C:\Users\Admin\contract-diff-ubuntu-pack"
New-Item -ItemType Directory -Force -Path $BACKUP | Out-Null

# 1. Toàn bộ Git commits, branches (phase-a-hardening, aedd/integration, aedd/*, main) và rollback tags
git -C C:\Users\Admin\contract-diff bundle create "$BACKUP\contract-diff-all.bundle" --all

# 2. Toàn bộ thư mục điều phối AEDD (.orchestration/: 13 locked specs, reviews Codex/Claude, runs/, checkpoints)
tar -czf "$BACKUP\contract-diff-orchestration.tar.gz" -C C:\Users\Admin\contract-diff-aedd .orchestration

# 3. Các file luận văn / dataset / output untracked (bỏ qua nếu không cần làm luận văn trên máy mới)
tar -czf "$BACKUP\contract-diff-research-untracked.tar.gz" -C C:\Users\Admin\contract-diff `
  DATN_NguyenTrongTruyen_v1.docx `
  DATN_NguyenTrongTruyen_v1.pdf `
  DATN_NguyenTrongTruyen_v1_truoc_khi_gop.docx `
  DATN_NguyenTrongTruyen_v2.docx `
  DATN_PhanQuocTuan.docx `
  data docs output `
  experiments/benchmark_alignment.py `
  experiments/make_oracle_fixtures.py `
  requirements-oracle.txt

# 4. (Tùy chọn) Bộ 52 custom agent skills cá nhân (~/.agents/skills — KHÔNG chứa credentials)
if (Test-Path C:\Users\Admin\.agents\skills) {
  tar -czf "$BACKUP\agent-skills.tar.gz" -C C:\Users\Admin\.agents skills
}

# 5. Xuất checksum để kiểm tra toàn vẹn sau khi copy sang Ubuntu
Get-FileHash "$BACKUP\*" -Algorithm SHA256 | Format-Table Hash, Path -AutoSize > "$BACKUP\SHA256SUMS.txt"
Get-ChildItem $BACKUP
```

> **Lưu ý bảo mật:** **KHÔNG** copy token/credentials đăng nhập của `agy`, `claude`, `codex` hay SSH keys bừa bãi giữa 2 máy. Trên Ubuntu hãy đăng nhập lại bằng lệnh chính thức của từng công cụ ở Bước 5.

Copy toàn bộ thư mục `contract-diff-ubuntu-pack` sang máy Ubuntu (qua USB, `scp`, `rsync`, hoặc Google Drive cá nhân), giả sử đặt tại `~/contract-diff-ubuntu-pack`.

---

## 2. Bước 2 — Cài đặt môi trường hệ thống trên Ubuntu

Chạy lần lượt trên Ubuntu terminal:

```bash
sudo apt update && sudo apt upgrade -y

# Công cụ nền tảng: git, build tools, curl, ripgrep, tmux, Python
sudo apt install -y \
  git curl wget ca-certificates gnupg build-essential \
  ripgrep jq unzip tar tmux \
  python3 python3-venv python3-pip python3-dev
```

### 2.1. Cài Python (3.12+ hoặc 3.14)
- Ubuntu 24.04 có sẵn **Python 3.12** (tương thích hoàn toàn với toàn bộ `requirements.txt` của ContractDiff).
- Nếu muốn đúng bản **Python 3.14** như máy Windows hiện tại, có thể cài qua `uv` hoặc `pyenv`:
  ```bash
  # Cách nhanh nhất (khuyên dùng nếu muốn quản lý nhiều bản Python gọn nhẹ):
  curl -LsSf https://astral.sh/uv/install.sh | sh
  source "$HOME/.local/bin/env"
  uv python install 3.14
  ```
  *(Hoặc dùng luôn `python3` 3.12 mặc định của Ubuntu 24.04 đều chạy tốt.)*

### 2.2. Cài Node.js v24 LTS (khớp `v24.15.0` hiện tại) qua `nvm`
```bash
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
source "$HOME/.bashrc"

nvm install 24
nvm use 24
nvm alias default 24

node --version   # v24.x.x
npm --version    # 11.x.x
```

### 2.3. Cài Chromium / Playwright cho Browser E2E (Bước Chrome E2E)
```bash
# Cài Chromium hệ thống (nhẹ) hoặc dùng Playwright browser sau khi tạo .venv
sudo apt install -y chromium-browser || sudo apt install -y chromium
```
*(Ở Bước 4, có thể cài thêm `playwright` trong `.venv` và chạy `.venv/bin/playwright install chromium --with-deps` để chạy y hệt kịch bản Chrome E2E 4 viewports `390/768/1024/1440`.)*

---

## 3. Bước 3 — Khôi phục Repo, Worktrees & Dữ liệu Nghiên Cứu

```bash
cd ~
PACK=~/contract-diff-ubuntu-pack

# 1. Clone toàn bộ repo từ bundle (có đầy đủ branches & tags)
git clone "$PACK/contract-diff-all.bundle" ~/contract-diff
cd ~/contract-diff

# Đảm bảo tất cả các nhánh chính đều có local branch sẵn sàng
git checkout phase-a-hardening
git checkout -B aedd/integration origin/aedd/integration
git checkout -B aedd/sec-f15-2b origin/aedd/sec-f15-2b
git checkout -B aedd/m2-p2a origin/aedd/m2-p2a
git checkout -B aedd/staging-m3-m9 origin/aedd/staging-m3-m9
git checkout phase-a-hardening

# (Tùy chọn) Gắn lại remote GitHub origin nếu muốn sau này tự push
git remote set-url origin https://github.com/truyen2903/contract-diff.git

# 2. Kiểm tra commit fingerprints & frozen pilot output/
git rev-parse phase-a-hardening       # 07d9d2d2d7b6b5b1e3d467c5208dbfc512603553
git rev-parse aedd/integration        # cfee62a0b6438b382e7d088e325c8ae5fc0046d0
git rev-parse aedd/integration:output # 8f7f122516be0328ca3d8b1e8e9e7e7804e572bb

# 3. Tạo 2 worktree sạch tương ứng với cấu trúc AEDD:
#    - ~/contract-diff-int  (nhánh aedd/integration @ cfee62a để chạy Final Acceptance)
#    - ~/contract-diff-aedd (nhánh aedd/sec-f15-2b chứa .orchestration/ tách riêng)
git worktree add ~/contract-diff-int aedd/integration
git worktree add ~/contract-diff-aedd aedd/sec-f15-2b

# 4. Giải nén .orchestration/ vào ~/contract-diff-aedd/.orchestration
tar -xzf "$PACK/contract-diff-orchestration.tar.gz" -C ~/contract-diff-aedd

# 5. (Tùy chọn) Giải nén các file ĐATN / data / docs / output untracked vào ~/contract-diff
#    LƯU Ý: KHÔNG ghi đè file đã được track của frozen pilot output/
if [ -f "$PACK/contract-diff-research-untracked.tar.gz" ]; then
  tar -xzf "$PACK/contract-diff-research-untracked.tar.gz" --skip-old-files -C ~/contract-diff
fi

# 6. (Tùy chọn) Khôi phục 52 custom agent skills cá nhân
if [ -f "$PACK/agent-skills.tar.gz" ]; then
  mkdir -p ~/.agents
  tar -xzf "$PACK/agent-skills.tar.gz" -C ~/.agents
fi

# 7. Xác minh frozen pilot output/ hoàn toàn nguyên vẹn
git -C ~/contract-diff diff 6dd3d8c -- output
git -C ~/contract-diff-int diff 6dd3d8c -- output
# Cả hai lệnh phải trả về RỖNG
```

---

## 4. Bước 4 — Cài đặt Python `.venv` & Frontend `node_modules`

```bash
# 1. Tạo Python virtualenv dùng chung trong ~/contract-diff/.venv
cd ~/contract-diff
python3 -m venv .venv
# (Nếu muốn dùng đúng Python 3.14 qua uv: uv venv .venv --python 3.14)

.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r ~/contract-diff-int/requirements.txt

# Cài thêm Playwright nếu muốn chạy Chrome responsive E2E tự động
.venv/bin/pip install playwright==1.64.0
.venv/bin/playwright install chromium
sudo .venv/bin/playwright install-deps chromium

# 2. Cài dependencies frontend cho nhánh tích hợp (~/contract-diff-int/frontend)
cd ~/contract-diff-int/frontend
npm ci

# (Và cho demo ~/contract-diff/frontend sau khi fast-forward)
cd ~/contract-diff/frontend
npm ci
```

### Kiểm tra nhanh dự án chạy sạch trên Ubuntu
```bash
# Kiểm tra backend + đường POSIX RLIMIT_AS của SEC-F15.2-B
cd ~/contract-diff-int
~/contract-diff/.venv/bin/pytest tests/test_pdf_dos_hardening.py tests/test_unified_document.py tests/test_safety_invariants.py

# Kiểm tra frontend
cd ~/contract-diff-int/frontend
npm test && npm run typecheck && npm run lint && npm run build
```

> **Lưu ý đặc thù Linux cho `SEC-F15.2-B`:**
> - 3 bài test Windows Job Object (`skipif(sys.platform != "win32")`) sẽ skip là bình thường trên Ubuntu.
> - Nếu test POSIX `RLIMIT_AS` bị thiếu virtual address space do thư viện chia sẻ Linux (`glibc` / `pdfminer`), chạy script hiệu chuẩn có sẵn để kiểm tra con số thực tế trên Ubuntu:
>   ```bash
>   cd ~/contract-diff-int
>   ~/contract-diff/.venv/bin/python ~/contract-diff-aedd/.orchestration/repro/calibrate_sec15b_memory.py
>   ```

---

## 5. Bước 5 — Cài đặt & Xác thực 3 Agents (`Antigravity`, `Claude Code`, `Codex`)

Cài đặt bằng các kênh chính thức (mỗi agent dùng tài khoản/phiên riêng, **không chia sẻ credentials**):

### 5.1. Google Antigravity CLI (`agy`) — Master Orchestrator
```bash
curl -fsSL https://antigravity.google/cli/install.sh | bash
source "$HOME/.bashrc"

agy --version
```
Đăng nhập lần đầu:
```bash
cd ~/contract-diff
agy
# Làm theo hướng dẫn đăng nhập Google Account trên màn hình, sau đó /exit
```
- File cấu hình: `~/.gemini/antigravity-cli/settings.json`
- Tài liệu chính thức: `https://antigravity.google/docs/getting-started`

### 5.2. Claude Code (`claude`) — Mathematical Architect / Independent Reviewer
```bash
# Cách 1 (Khuyên dùng — native installer của Anthropic, tự cập nhật):
curl -fsSL https://claude.ai/install.sh | bash
source "$HOME/.bashrc"

# Cách 2 (Dự phòng qua npm nếu cần):
# npm install -g @anthropic-ai/claude-code

claude --version
```
Đăng nhập lần đầu:
```bash
cd ~/contract-diff
claude
# Làm theo hướng dẫn đăng nhập Anthropic Console / Claude subscription, sau đó /exit
```

### 5.3. OpenAI Codex CLI (`codex`) — Implementation Engineer / Independent Reviewer
```bash
# Cách 1 (Qua npm — đã có Node v24 ở Bước 2.2):
npm install -g @openai/codex

# Cách 2 (Dự phòng — standalone installer):
# curl -fsSL https://chatgpt.com/codex/install.sh | sh

codex --version
```
Đăng nhập lần đầu:
```bash
cd ~/contract-diff
codex
# Chọn đăng nhập ChatGPT Plus/Pro/Team hoặc thiết lập OPENAI_API_KEY, sau đó thoát
```

### 5.4. Kiểm tra nhanh cả 3 CLI đã sẵn sàng
```bash
for cmd in git python3 node npm agy claude codex; do
  printf "%-10s -> %s\n" "$cmd" "$($cmd --version 2>&1 | head -n 1)"
done
```

---

## 6. Bước 6 — Cách vận hành Multi-Agent & Chạy Tiếp Final Acceptance trên Ubuntu

### 6.1. Cấu trúc đường dẫn tương đương Windows → Ubuntu
| Vai trò | Đường dẫn cũ (Windows) | Đường dẫn mới (Ubuntu) |
|---|---|---|
| Demo repo (`phase-a-hardening` @ `07d9d2d`) | `C:\Users\Admin\contract-diff` | `~/contract-diff` |
| Integration worktree (`aedd/integration` @ `cfee62a`) | `C:\Users\Admin\contract-diff-int` | `~/contract-diff-int` |
| Orchestration state (`.orchestration/`) | `C:\Users\Admin\contract-diff-aedd\.orchestration` | `~/contract-diff-aedd/.orchestration` |
| Python virtualenv | `C:\Users\Admin\contract-diff\.venv\Scripts\python.exe` | `~/contract-diff/.venv/bin/python` |

> **Lưu ý:** Các file lịch sử trong `.orchestration/` (`handoff.md`, `task-board.json`, `quality-gates.json`, `reviews/*.md`) giữ nguyên đường dẫn Windows cũ làm bằng chứng kiểm toán — **không cần sửa file review cũ** để tránh làm sai lệch SHA-256 lịch sử. Chỉ cần nêu rõ ánh xạ thư mục `~/contract-diff*` khi resume agent trên Ubuntu.

### 6.2. Quy trình chạy nốt Final Acceptance với Antigravity (`agy`) trên Ubuntu
1. Kiểm tra RAM trống trước khi chạy:
   ```bash
   free -h   # đảm bảo available >= 8.0 GiB
   ```
2. Khởi chạy `agy` trong `~/contract-diff` (khuyên dùng bên trong `tmux new -s aedd` để không bị ngắt phiên khi chạy dài):
   ```bash
   tmux new -s aedd
   cd ~/contract-diff
   agy
   ```
3. Dán prompt resume (kèm đường dẫn Ubuntu rõ ràng):
   ```text
   RESUME MASTER GOAL — FINAL ACCEPTANCE (ON UBUNTU).

   Workspace paths on this Ubuntu machine:
   - Demo repo (phase-a-hardening @ 07d9d2d): ~/contract-diff
   - Integration worktree (aedd/integration @ cfee62a0b6438b382e7d088e325c8ae5fc0046d0): ~/contract-diff-int
   - Orchestration state (.orchestration/): ~/contract-diff-aedd/.orchestration
   - Python venv: ~/contract-diff/.venv/bin/python

   All 10/10 milestones are Gate 6 APPROVED and integrated at cfee62a0b6438b382e7d088e325c8ae5fc0046d0.
   Verify available physical RAM >= 8 GiB, then execute all remaining final acceptance steps:
   1. Verify integration HEAD, worktree integrity, frozen pilot output/, and 14/14 locked specs.
   2. Run full combined backend regression on ~/contract-diff-int.
   3. Run frontend Vitest, tsc, oxlint, and Vite production build.
   4. Run Phase A compatibility verification (--revision 07d9d2d).
   5. Run deterministic AEDD harness (--repeat 3).
   6. Run final benchmarks and security/resource-limit verification.
   7. Run live HTTP and Headless Chrome E2E smoke tests.
   8. Create rollback-pre-aedd-final at 07d9d2d, fast-forward demo phase-a-hardening to aedd/integration, and run final demo smoke tests.
   9. Complete §16 FINAL-EVIDENCE-REPORT.md and update all checkpoints, task-board.json, and quality-gates.json.
   10. Mark GOAL_ACHIEVED only after all mandatory acceptance criteria pass.

   Preserve all existing independent approvals unless a genuine regression invalidates them.
   Do not add Scientific Evaluation, Ablation Study, or new requirements.
   Do not lower the RAM gate (MIN_AVAILABLE_RAM_GIB = 8).
   Do not ask routine confirmations. Do not push remote. Do not modify frozen pilot.
   ```

### 6.3. Cách dùng `codex` và `claude` khi cần Independent Review (Mode B)
Khi phát sinh bản sửa cần review độc lập (Mode B — thủ công, không tự review):
- Mở **1 terminal riêng** trong thư mục worktree cần review (ví dụ `~/contract-diff-int`).
- Chạy `codex` hoặc `claude` và trỏ trực tiếp tới gói review trong `~/contract-diff-aedd/.orchestration/prompts/<REVIEW-PACKAGE>.md`.
- Chỉ ghi báo cáo vào `~/contract-diff-aedd/.orchestration/reviews/<REPORT>.md`, không sửa source/tests/specs.

---

## 7. Checklist Xác Nhận Môi Trường Ubuntu Sẵn Sàng

- [ ] `free -h` báo `available >= 8.0Gi`
- [ ] `git -C ~/contract-diff-int rev-parse HEAD` == `cfee62a0b6438b382e7d088e325c8ae5fc0046d0`
- [ ] `git -C ~/contract-diff rev-parse HEAD` == `07d9d2d2d7b6b5b1e3d467c5208dbfc512603553`
- [ ] `git -C ~/contract-diff rev-parse HEAD:output` == `8f7f122516be0328ca3d8b1e8e9e7e7804e572bb`
- [ ] `~/contract-diff-aedd/.orchestration/specs/snapshots/rev6/MANIFEST.json` tồn tại và đủ 14/14 specs
- [ ] `~/contract-diff/.venv/bin/pytest --version` chạy OK
- [ ] `cd ~/contract-diff-int/frontend && npm run typecheck` thoát mã `0`
- [ ] `agy --version`, `claude --version`, `codex --version` đều phản hồi hợp lệ và đã đăng nhập riêng
