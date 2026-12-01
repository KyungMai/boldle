import csv
import ctypes
import io
import math
import os
import shutil
import sys
import threading
import traceback
import urllib.request
from collections import Counter
import tkinter as tk
from tkinter import ttk
import numpy as np

GITHUB_RAW_URL = "https://raw.githubusercontent.com/mediate1082/Trickal-Revive-Skill-Guide-Beta-0.8/main/data/DB.csv"


def get_app_dir() -> str:
    """실행 파일(.exe 또는 .py)이 위치한 실제 폴더 경로를 반환합니다."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_resource_path(filename: str) -> str:
    """PyInstaller 번들(_MEIPASS) 또는 실행 폴더에서 리소스 파일 경로를 찾습니다."""
    if getattr(sys, "frozen", False):
        bundled = os.path.join(getattr(sys, "_MEIPASS", ""), filename)
        if os.path.exists(bundled):
            return bundled
    return os.path.join(get_app_dir(), filename)


LOCAL_DB_PATH = os.path.join(get_app_dir(), "boldle_db.csv")

COLUMN_MAP = {
    "name": "이름",
    "personality": "성격",
    "role": "역할",
    "atk_type": "공격 방식",
    "line": "배치열",
}
FINAL_COLUMNS = ["이름", "종족", "성격", "역할", "공격 방식", "배치열"]
ATTR_COLS = ["종족", "성격", "역할", "공격 방식", "배치열"]
RACES = ["요정", "수인", "엘프", "정령", "유령", "용족", "마녀", "미스틱"]
COMMANDS = {"hint", "list", "reset", "mode", "exit", "quit", "win", "정답", "back", "취소"}

# 다크 모드 컬러 팔레트
BG_MAIN = "#1e1e2e"
BG_PANEL = "#181825"
BG_ELEVATED = "#2a2a3c"
BG_HOVER = "#36364f"
BORDER_COLOR = "#313244"
FG_TEXT = "#cdd6f4"
FG_MUTED = "#9399b2"
ACCENT_BLUE = "#89b4fa"
ACCENT_GREEN = "#a6e3a1"
ACCENT_WARN = "#f9e2af"
ACCENT_ERROR = "#f38ba8"
ACCENT_TEAL = "#94e2d5"


def ensure_initial_db():
    """exe 첫 실행 시 내부에 동봉된 초기 DB를 실행 폴더로 복사합니다."""
    if not os.path.exists(LOCAL_DB_PATH) and getattr(sys, "frozen", False):
        bundled_db = get_resource_path("boldle_db.csv")
        if os.path.exists(bundled_db):
            shutil.copy2(bundled_db, LOCAL_DB_PATH)


def read_csv_rows(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv_rows(path: str, rows: list[dict]):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FINAL_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def is_missing_race(val) -> bool:
    if val is None:
        return True
    cleaned = str(val).strip()
    return cleaned in ("", "NA", "nan", "None", "미입력")


def get_matching_names(query: str, sorted_names: list[str]) -> list[str]:
    """입력 문자열과 일치하는 사도 목록을 반환합니다 (앞글자 일치 우선 -> 부분 일치 순)."""
    q = query.strip()
    if not q:
        return []
    q_no_space = q.replace(" ", "")

    starts_with = []
    contains = []

    for name in sorted_names:
        name_no_space = name.replace(" ", "")
        if name.startswith(q) or name_no_space.startswith(q_no_space):
            starts_with.append(name)
        elif q in name or q_no_space in name_no_space:
            contains.append(name)

    return starts_with + contains


def load_data(path: str):
    rows = read_csv_rows(path)
    for r in rows:
        if is_missing_race(r.get("종족")):
            r["종족"] = "미입력"

    names = [r["이름"] for r in rows]
    attrs = np.array([[r.get(col, "") for col in ATTR_COLS] for r in rows], dtype=object)
    n = len(names)

    fb_matrix = np.zeros((n, n), dtype=np.int32)
    for k in range(5):
        eq = (attrs[:, k : k + 1] == attrs[:, k : k + 1].T).astype(np.int32)
        fb_matrix |= eq << k

    return rows, names, fb_matrix


def make_score_key(ent: float, is_cand: bool, wc: int):
    return (round(ent, 9), is_cand, -wc)


def rank_guesses(candidates: list[int], fb_matrix: np.ndarray, total_n: int):
    m = len(candidates)
    cand_set = set(candidates)

    if m == 1:
        only_idx = candidates[0]
        scored = []
        for g in range(total_n):
            if g == only_idx:
                scored.append((g, 0.0, 0, True))
            else:
                scored.append((g, 0.0, 1, False))
        scored.sort(key=lambda x: make_score_key(x[1], x[3], x[2]), reverse=True)
        return scored

    scored = []
    for g in range(total_n):
        fbs = fb_matrix[g, candidates]
        counts = Counter(fbs)

        entropy = 0.0
        worst_case = 0

        for fb, cnt in counts.items():
            if fb == 31 and g in cand_set:
                p_hit = 1.0 / m
                entropy -= p_hit * math.log2(p_hit)
                rem = cnt - 1
                if rem > 0:
                    p_rem = rem / m
                    entropy -= p_rem * math.log2(p_rem)
                    worst_case = max(worst_case, rem)
            else:
                p = cnt / m
                entropy -= p * math.log2(p)
                worst_case = max(worst_case, cnt)

        is_cand = g in cand_set
        scored.append((g, entropy, worst_case, is_cand))

    scored.sort(key=lambda x: make_score_key(x[1], x[3], x[2]), reverse=True)
    return scored


def parse_feedback(raw: str):
    cleaned = raw.strip().replace(" ", "")
    if len(cleaned) != 5 or any(ch not in ("0", "1") for ch in cleaned):
        return None, None
    mask = 0
    for k, ch in enumerate(cleaned):
        if ch == "1":
            mask |= 1 << k
    return mask, cleaned


class RaceInputDialog(tk.Toplevel):
    """신규 사도 발견 시 종족을 클릭 또는 숫자키로 간편 입력받는 팝업 창"""

    def __init__(self, parent, row: dict, step: int, total: int):
        super().__init__(parent)
        self.title("신규 사도 종족 등록")
        self.configure(bg=BG_MAIN)
        self.resizable(False, False)
        self.result = ""

        self.transient(parent)
        self.grab_set()

        frame = tk.Frame(self, bg=BG_MAIN, padx=22, pady=18)
        frame.pack(fill="both", expand=True)

        tk.Label(
            frame,
            text=f"🆕 신규 사도 발견 ({step} / {total})",
            font=("Malgun Gothic", 11, "bold"),
            bg=BG_MAIN,
            fg=ACCENT_WARN,
        ).pack(anchor="w")

        info = f"{row['이름']}  ({row['성격']} / {row['역할']} / {row['공격 방식']} / {row['배치열']})"
        tk.Label(
            frame,
            text=info,
            font=("Malgun Gothic", 12, "bold"),
            bg=BG_MAIN,
            fg=FG_TEXT,
            pady=8,
        ).pack(anchor="w")

        tk.Label(
            frame,
            text="종족 버튼을 클릭하거나 숫자키(1~8)를 누르세요 (건너뛰기: Enter)",
            font=("Malgun Gothic", 9),
            bg=BG_MAIN,
            fg=FG_MUTED,
        ).pack(anchor="w", pady=(0, 10))

        btn_grid = tk.Frame(frame, bg=BG_MAIN)
        btn_grid.pack(fill="x", pady=4)

        for idx, race in enumerate(RACES):
            r, c = divmod(idx, 4)
            btn = tk.Button(
                btn_grid,
                text=f"{idx + 1}. {race}",
                width=10,
                font=("Malgun Gothic", 10, "bold"),
                bg=BG_ELEVATED,
                fg=FG_TEXT,
                activebackground=ACCENT_BLUE,
                activeforeground=BG_PANEL,
                relief="flat",
                cursor="hand2",
                pady=6,
                command=lambda val=race: self._select(val),
            )
            btn.grid(row=r, column=c, padx=4, pady=4)

        tk.Button(
            frame,
            text="건너뛰기 (미입력 처리)",
            font=("Malgun Gothic", 9),
            bg=BG_PANEL,
            fg=FG_MUTED,
            activebackground=BG_HOVER,
            activeforeground=FG_TEXT,
            relief="flat",
            cursor="hand2",
            pady=5,
            command=lambda: self._select(""),
        ).pack(fill="x", pady=(10, 0))

        self.bind("<Key>", self._on_key)
        self.protocol("WM_DELETE_WINDOW", lambda: self._select(""))

        self.update_idletasks()
        px = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        py = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(0, px)}+{max(0, py)}")

    def _select(self, race: str):
        self.result = race
        self.destroy()

    def _on_key(self, event):
        if event.char.isdigit() and 1 <= int(event.char) <= len(RACES):
            self._select(RACES[int(event.char) - 1])
        elif event.keysym in ("Return", "Escape"):
            self._select("")


class BoldleApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("트릭컬 볼들(Boldle) 솔버 & 연습 코치")
        win_w, win_h = 820, 600
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        pos_x = max(0, (screen_w - win_w) // 2)
        pos_y = max(20, (screen_h - win_h) // 2 - 25)
        self.root.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        self.root.minsize(640, 440)
        self.root.configure(bg=BG_MAIN)

        # 작업 표시줄 및 제목 표시줄 아이콘 적용
        ico_path = get_resource_path("icon.ico")
        if os.path.exists(ico_path):
            try:
                self.root.iconbitmap(default=ico_path)
            except Exception:
                pass

        # 게임 상태 변수
        self.rows = []
        self.names = []
        self.sorted_names = []
        self.exact_name_set = set()
        self.fb_matrix = None
        self.total_n = 0

        self.mode = "practice"  # "practice" | "solver"
        self.state = "LOADING"  # "LOADING" | "SELECT_APOSTLE" | "INPUT_FEEDBACK" | "GAME_OVER"
        self.candidates = []
        self.ranked = []
        self.turn = 1
        self.turn_history = []
        self.current_guess_idx = None

        # 자동완성 팝업 위젯
        self.popup = None
        self.listbox = None

        self._build_ui()
        self._bind_events()

        # 백그라운드에서 DB 동기화 시작
        threading.Thread(target=self._sync_db_worker, daemon=True).start()

    def _build_ui(self):
        # 1. 상단 헤더 바
        header = tk.Frame(self.root, bg=BG_PANEL, padx=16, pady=10, highlightthickness=1, highlightbackground=BORDER_COLOR)
        header.pack(side="top", fill="x")

        title_box = tk.Frame(header, bg=BG_PANEL)
        title_box.pack(side="left")

        tk.Label(
            title_box,
            text="🎯 트릭컬 볼들(Boldle) 솔버",
            font=("Malgun Gothic", 13, "bold"),
            bg=BG_PANEL,
            fg=ACCENT_BLUE,
        ).pack(side="left")

        self.status_badge = tk.Label(
            title_box,
            text="DB 확인 중...",
            font=("Malgun Gothic", 9, "bold"),
            bg=BG_ELEVATED,
            fg=FG_MUTED,
            padx=8,
            pady=2,
        )
        self.status_badge.pack(side="left", padx=(10, 0))

        # 모드 전환 버튼 영역
        mode_box = tk.Frame(header, bg=BG_PANEL)
        mode_box.pack(side="right")

        self.btn_mode_practice = tk.Button(
            mode_box,
            text="연습 모드",
            font=("Malgun Gothic", 9, "bold"),
            relief="flat",
            cursor="hand2",
            padx=10,
            pady=4,
            command=lambda: self.set_mode("practice"),
        )
        self.btn_mode_practice.pack(side="left", padx=2)

        self.btn_mode_solver = tk.Button(
            mode_box,
            text="빠른 정답 모드",
            font=("Malgun Gothic", 9, "bold"),
            relief="flat",
            cursor="hand2",
            padx=10,
            pady=4,
            command=lambda: self.set_mode("solver"),
        )
        self.btn_mode_solver.pack(side="left", padx=2)
        self._update_mode_buttons()

# 2. 최하단 빠른 액션 버튼 바 (맨 아래 고정)
        action_bar = tk.Frame(self.root, bg=BG_MAIN)
        action_bar.pack(side="bottom", fill="x", padx=14, pady=(2, 12))

        self.btn_win = tk.Button(
            action_bar,
            text="🎉 정답 적중 (WIN)",
            font=("Malgun Gothic", 9, "bold"),
            bg=ACCENT_GREEN,
            fg=BG_PANEL,
            activebackground="#8bd5ca",
            activeforeground=BG_PANEL,
            relief="flat",
            cursor="hand2",
            padx=10,
            pady=4,
            command=self._on_click_win,
        )
        self.btn_win.pack(side="left", padx=(0, 6))

        self.btn_back = tk.Button(
            action_bar,
            text="↩ 사도 다시 선택",
            font=("Malgun Gothic", 9),
            bg=BG_ELEVATED,
            fg=FG_TEXT,
            activebackground=BG_HOVER,
            activeforeground=FG_TEXT,
            relief="flat",
            cursor="hand2",
            padx=9,
            pady=4,
            command=self._on_click_back,
        )

        self.btn_list = tk.Button(
            action_bar,
            text="📋 남은 후보 (list)",
            font=("Malgun Gothic", 9),
            bg=BG_ELEVATED,
            fg=FG_TEXT,
            activebackground=BG_HOVER,
            activeforeground=FG_TEXT,
            relief="flat",
            cursor="hand2",
            padx=9,
            pady=4,
            command=lambda: self._execute_command("list"),
        )
        self.btn_list.pack(side="left", padx=(0, 6))

        self.btn_hint = tk.Button(
            action_bar,
            text="💡 1순위 힌트 (hint)",
            font=("Malgun Gothic", 9),
            bg=BG_ELEVATED,
            fg=FG_TEXT,
            activebackground=BG_HOVER,
            activeforeground=FG_TEXT,
            relief="flat",
            cursor="hand2",
            padx=9,
            pady=4,
            command=lambda: self._execute_command("hint"),
        )
        self.btn_hint.pack(side="left", padx=(0, 6))

        self.btn_reset = tk.Button(
            action_bar,
            text="🔄 새 게임 (reset)",
            font=("Malgun Gothic", 9),
            bg=BG_ELEVATED,
            fg=ACCENT_WARN,
            activebackground=BG_HOVER,
            activeforeground=ACCENT_WARN,
            relief="flat",
            cursor="hand2",
            padx=9,
            pady=4,
            command=lambda: self._execute_command("reset"),
        )
        self.btn_reset.pack(side="right")

        # 3. 입력 바 (로그창 바로 아래 위치하도록 버튼 바 위에 배치)
        input_bar = tk.Frame(self.root, bg=BG_PANEL, padx=14, pady=10, highlightthickness=1, highlightbackground=BORDER_COLOR)
        input_bar.pack(side="bottom", fill="x", padx=14, pady=(6, 4))

        self.prompt_label = tk.Label(
            input_bar,
            text="▶ 준비 중...",
            font=("Malgun Gothic", 10, "bold"),
            bg=BG_PANEL,
            fg=ACCENT_BLUE,
        )
        self.prompt_label.pack(side="left", padx=(0, 8))

        self.entry_var = tk.StringVar()
        self.entry = tk.Entry(
            input_bar,
            textvariable=self.entry_var,
            font=("Malgun Gothic", 11),
            bg=BG_ELEVATED,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER_COLOR,
            highlightcolor=ACCENT_BLUE,
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))

        self.btn_submit = tk.Button(
            input_bar,
            text="입력",
            font=("Malgun Gothic", 10, "bold"),
            bg=ACCENT_BLUE,
            fg=BG_PANEL,
            activebackground="#74c7ec",
            activeforeground=BG_PANEL,
            relief="flat",
            cursor="hand2",
            padx=16,
            pady=4,
            command=self._on_submit,
        )
        self.btn_submit.pack(side="right")

        # 4. 중앙 메인 로그 출력 영역 (남은 공간만 유동적으로 채움)
        log_container = tk.Frame(self.root, bg=BG_MAIN)
        log_container.pack(side="top", fill="both", expand=True, padx=14, pady=(12, 6))

        self.text_area = tk.Text(
            log_container,
            height=14,
            wrap="word",
            font=("Malgun Gothic", 10),
            bg=BG_PANEL,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            selectbackground=ACCENT_BLUE,
            selectforeground=BG_PANEL,
            relief="flat",
            padx=14,
            pady=12,
            spacing1=2,
            spacing3=3,
            state="disabled",
            highlightthickness=1,
            highlightbackground=BORDER_COLOR,
        )
        scrollbar = ttk.Scrollbar(log_container, orient="vertical", command=self.text_area.yview)
        self.text_area.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        self.text_area.pack(side="left", fill="both", expand=True)

        # 텍스트 컬러 태그 정의
        self.text_area.tag_configure("header", foreground=ACCENT_BLUE, font=("Malgun Gothic", 10, "bold"))
        self.text_area.tag_configure("success", foreground=ACCENT_GREEN, font=("Malgun Gothic", 10, "bold"))
        self.text_area.tag_configure("warn", foreground=ACCENT_WARN, font=("Malgun Gothic", 10, "bold"))
        self.text_area.tag_configure("error", foreground=ACCENT_ERROR, font=("Malgun Gothic", 10, "bold"))
        self.text_area.tag_configure("muted", foreground=FG_MUTED, font=("Malgun Gothic", 9))
        self.text_area.tag_configure("bold", foreground="#ffffff", font=("Malgun Gothic", 10, "bold"))
        self.text_area.tag_configure("teal", foreground=ACCENT_TEAL, font=("Malgun Gothic", 10))

        self._update_action_buttons()
    def _bind_events(self):
        self.entry.bind("<Return>", self._on_return_key)
        self.entry.bind("<Tab>", self._on_tab_key)
        self.entry.bind("<Up>", self._on_up_key)
        self.entry.bind("<Down>", self._on_down_key)
        self.entry.bind("<Escape>", lambda e: self._hide_popup())
        self.entry.bind("<KeyRelease>", self._on_key_release)
        self.root.bind("<Configure>", lambda e: self._hide_popup())
        self.root.bind("<FocusOut>", self._on_focus_out)

    def _on_focus_out(self, event):
        if self.popup and event.widget == self.root:
            self._hide_popup()

    def _update_mode_buttons(self):
        if self.mode == "practice":
            self.btn_mode_practice.configure(bg=ACCENT_BLUE, fg=BG_PANEL)
            self.btn_mode_solver.configure(bg=BG_ELEVATED, fg=FG_MUTED)
        else:
            self.btn_mode_practice.configure(bg=BG_ELEVATED, fg=FG_MUTED)
            self.btn_mode_solver.configure(bg=ACCENT_BLUE, fg=BG_PANEL)

    def _update_action_buttons(self):
        if self.state == "INPUT_FEEDBACK":
            self.btn_win.configure(state="normal")
            self.btn_back.pack(side="left", padx=(0, 6))
        else:
            self.btn_win.configure(state="disabled")
            self.btn_back.pack_forget()

    def log(self, text: str = "", tag: str | None = None, end: str = "\n"):
        self.text_area.configure(state="normal")
        if tag:
            self.text_area.insert("end", text + end, tag)
        else:
            self.text_area.insert("end", text + end)
        self.text_area.see("end")
        self.text_area.configure(state="disabled")

    def clear_log(self):
        self.text_area.configure(state="normal")
        self.text_area.delete("1.0", "end")
        self.text_area.configure(state="disabled")

    # ---------------- DB 동기화 (백그라운드 스레드) ----------------
    def _sync_db_worker(self):
        self.root.after(0, lambda: self.log("🔄 깃허브에서 최신 사도 DB 확인 중...", "muted"))
        ensure_initial_db()
        has_local = os.path.exists(LOCAL_DB_PATH)

        try:
            with urllib.request.urlopen(GITHUB_RAW_URL, timeout=5) as response:
                raw_text = response.read().decode("utf-8-sig")

            remote_reader = csv.DictReader(io.StringIO(raw_text))
            remote_fields = remote_reader.fieldnames or []
            missing_cols = [c for c in COLUMN_MAP.keys() if c not in remote_fields]
            if missing_cols:
                raise ValueError(f"원격 CSV 컬럼 구조 변경 감지: {missing_cols}")

            race_by_name = {}
            if has_local:
                for r in read_csv_rows(LOCAL_DB_PATH):
                    name = (r.get("이름") or "").strip()
                    race = (r.get("종족") or "").strip()
                    if name and not is_missing_race(race):
                        race_by_name[name] = race

            merged_rows = []
            for r in remote_reader:
                mapped = {local_col: (r.get(remote_col) or "").strip() for remote_col, local_col in COLUMN_MAP.items()}
                name = mapped["이름"]
                if not name:
                    continue
                mapped["종족"] = race_by_name.get(name, "")
                merged_rows.append(mapped)

            missing_indices = [i for i, row in enumerate(merged_rows) if is_missing_race(row["종족"])]
            total_missing = len(missing_indices)

            if total_missing > 0:
                self.root.after(0, lambda: self.log(f"🆕 신규 사도 {total_missing}명의 종족 등록이 필요합니다.", "warn"))
                for step, idx in enumerate(missing_indices, start=1):
                    row = merged_rows[idx]
                    done_event = threading.Event()
                    holder = {"race": ""}

                    def ask_race(r=row, s=step, t=total_missing, ev=done_event, h=holder):
                        dlg = RaceInputDialog(self.root, r, s, t)
                        self.root.wait_window(dlg)
                        h["race"] = dlg.result
                        ev.set()

                    self.root.after(0, ask_race)
                    done_event.wait()
                    merged_rows[idx]["종족"] = holder["race"]

            write_csv_rows(LOCAL_DB_PATH, merged_rows)
            self.root.after(0, lambda cnt=len(merged_rows): self._on_db_ready(f"✅ DB 최신 상태 확인 완료 (총 {cnt}명)"))

        except Exception as e:
            if has_local:
                err_name = type(e).__name__
                self.root.after(
                    0,
                    lambda: self._on_db_ready(f"⚠️ 오프라인/연결 실패 ({err_name}) -> 로컬 DB로 실행합니다."),
                )
            else:
                self.root.after(
                    0,
                    lambda: self.log("❌ 인터넷 연결에 실패했고 로컬 DB 파일도 없어 실행할 수 없습니다.", "error"),
                )

    def _on_db_ready(self, status_msg: str):
        self.rows, self.names, self.fb_matrix = load_data(LOCAL_DB_PATH)
        self.total_n = len(self.names)
        self.sorted_names = sorted(self.names)
        self.exact_name_set = set(self.names)

        self.status_badge.configure(text=f"사도 DB: {self.total_n}명", fg=ACCENT_GREEN)
        self.log(status_msg, "success" if status_msg.startswith("✅") else "warn")
        self.log("• 사도 이름 일부 입력 -> Enter 1회: 자동완성 확정 / Enter 2회: 제출 (↑↓ 방향키 이동 가능)", "muted")
        self.log("• 결과 입력: [종족 성격 역할 공격방식 배치열] 일치=1, 불일치=0 (정답 적중 시 win 입력 또는 상단 버튼 클릭)\n", "muted")

        self.start_new_game()

    # ---------------- 게임 진행 로직 ----------------
    def set_mode(self, new_mode: str):
        if self.mode == new_mode:
            return
        self.mode = new_mode
        self._update_mode_buttons()
        label = "연습 모드 (종료 후 일괄 복기)" if self.mode == "practice" else "빠른 정답 모드"
        self.log(f"\n🔁 [{label}]로 전환했습니다.\n", "warn")
        if self.state in ("SELECT_APOSTLE", "INPUT_FEEDBACK"):
            self._hide_popup()
            self.state = "SELECT_APOSTLE"
            self.current_guess_idx = None
            self._update_action_buttons()
            self._begin_turn()

    def start_new_game(self):
        self._hide_popup()
        self.candidates = list(range(self.total_n))
        self.turn = 1
        self.turn_history.clear()
        self.current_guess_idx = None
        self.state = "SELECT_APOSTLE"
        self._update_action_buttons()
        self._begin_turn()

    def _begin_turn(self):
        if not self.candidates:
            self.log("⚠️ 조건과 일치하는 후보가 0명입니다. 이전 턴 결과(0/1) 입력 실수나 DB 종족값을 확인해 주세요.", "error")
            if self.turn_history:
                self._print_practice_summary()
            self.state = "GAME_OVER"
            self._update_action_buttons()
            self.prompt_label.configure(text="▶ 새 게임 (Enter 또는 reset):", fg=ACCENT_WARN)
            self.entry_var.set("")
            self.entry.focus_set()
            return

        self.ranked = rank_guesses(self.candidates, self.fb_matrix, self.total_n)

        if self.mode == "practice":
            self.log(f"================ [Turn {self.turn}] ================", "header")
            self.prompt_label.configure(text="▶ 내가 선택한 사도:", fg=ACCENT_BLUE)
        else:
            self.log(
                f"================ [Turn {self.turn} - 빠른 정답 모드] 남은 후보: {len(self.candidates)}명 ================",
                "header",
            )
            if len(self.candidates) <= 15:
                cand_names = [self.names[i] for i in self.candidates]
                self.log(f"📋 남은 후보 목록: {', '.join(cand_names)}", "teal")

            self.log("💡 추천 사도 TOP 5:", "bold")
            for rank, (idx, ent, wc, is_cand) in enumerate(self.ranked[:5], start=1):
                row = self.rows[idx]
                tag = "후보" if is_cand else "정보용"
                attrs = f"{row['종족']}/{row['성격']}/{row['역할']}/{row['공격 방식']}/{row['배치열']}"
                self.log(f"  {rank}. {self.names[idx]} [{tag}] ({attrs}) -> 엔트로피: {ent:.3f} bit | 최악 잔여: {wc}명")
            self.log("")
            self.prompt_label.configure(text="▶ 게임에 입력한 사도:", fg=ACCENT_BLUE)

        self.entry_var.set("")
        self.entry.focus_set()

    # ---------------- 자동완성 팝업 ----------------
    def _show_popup(self, matches: list[str]):
        if not matches:
            self._hide_popup()
            return

        if self.popup is None or not self.popup.winfo_exists():
            self.popup = tk.Toplevel(self.root)
            self.popup.wm_overrideredirect(True)
            self.popup.configure(bg=BORDER_COLOR, padx=1, pady=1)

            self.listbox = tk.Listbox(
                self.popup,
                font=("Malgun Gothic", 10),
                bg=BG_ELEVATED,
                fg=FG_TEXT,
                selectbackground=ACCENT_BLUE,
                selectforeground=BG_PANEL,
                activestyle="none",
                relief="flat",
                borderwidth=0,
                highlightthickness=0,
            )
            self.listbox.pack(fill="both", expand=True)
            self.listbox.bind("<ButtonRelease-1>", self._on_listbox_click)
            self.listbox.bind("<Double-Button-1>", self._on_listbox_double_click)

        self.listbox.delete(0, "end")
        shown = matches[:8]
        for name in shown:
            self.listbox.insert("end", f"  {name}")
        self.listbox.selection_set(0)
        self.listbox.configure(height=len(shown))

        self.entry.update_idletasks()
        x = self.entry.winfo_rootx()
        width = self.entry.winfo_width()
        row_height = 24
        popup_height = len(shown) * row_height + 4
        y = self.entry.winfo_rooty() - popup_height - 4
        if y < 0:
            y = self.entry.winfo_rooty() + self.entry.winfo_height() + 4

        self.popup.geometry(f"{width}x{popup_height}+{x}+{y}")
        self.popup.deiconify()

    def _hide_popup(self):
        if self.popup is not None and self.popup.winfo_exists():
            self.popup.withdraw()

    def _get_selected_popup_name(self) -> str | None:
        if self.popup is None or not self.popup.winfo_exists() or not self.popup.winfo_viewable():
            return None
        sel = self.listbox.curselection()
        if not sel:
            return None
        return self.listbox.get(sel[0]).strip()

    def _on_listbox_click(self, _event):
        chosen = self._get_selected_popup_name()
        if chosen:
            self.entry_var.set(chosen)
            self.entry.icursor("end")
            self._hide_popup()
            self.entry.focus_set()

    def _on_listbox_double_click(self, _event):
        chosen = self._get_selected_popup_name()
        if chosen:
            self.entry_var.set(chosen)
            self._hide_popup()
            self._on_submit()

    # ---------------- 키보드 & 입력 처리 ----------------
    def _on_key_release(self, event):
        if event.keysym in ("Up", "Down", "Return", "Tab", "Escape", "Left", "Right"):
            return
        if self.state != "SELECT_APOSTLE":
            self._hide_popup()
            return

        raw = self.entry_var.get().strip()
        if not raw or raw.lower() in COMMANDS or raw in self.exact_name_set:
            self._hide_popup()
            return

        matches = get_matching_names(raw, self.sorted_names)
        self._show_popup(matches)

    def _on_up_key(self, _event):
        if self.popup and self.popup.winfo_exists() and self.popup.winfo_viewable():
            size = self.listbox.size()
            if size > 0:
                sel = self.listbox.curselection()
                idx = (sel[0] - 1) % size if sel else size - 1
                self.listbox.selection_clear(0, "end")
                self.listbox.selection_set(idx)
                self.listbox.see(idx)
            return "break"

    def _on_down_key(self, _event):
        if self.popup and self.popup.winfo_exists() and self.popup.winfo_viewable():
            size = self.listbox.size()
            if size > 0:
                sel = self.listbox.curselection()
                idx = (sel[0] + 1) % size if sel else 0
                self.listbox.selection_clear(0, "end")
                self.listbox.selection_set(idx)
                self.listbox.see(idx)
            return "break"

    def _on_tab_key(self, _event):
        if self.state == "SELECT_APOSTLE":
            chosen = self._get_selected_popup_name()
            if not chosen:
                matches = get_matching_names(self.entry_var.get(), self.sorted_names)
                if matches:
                    chosen = matches[0]
            if chosen:
                self.entry_var.set(chosen)
                self.entry.icursor("end")
                self._hide_popup()
        return "break"

    def _on_return_key(self, _event):
        if self.state == "SELECT_APOSTLE":
            chosen = self._get_selected_popup_name()
            if chosen:
                self.entry_var.set(chosen)
                self.entry.icursor("end")
                self._hide_popup()
                return "break"

            raw = self.entry_var.get().strip()
            if raw and raw not in self.exact_name_set and raw.lower() not in COMMANDS:
                matches = get_matching_names(raw, self.sorted_names)
                if matches:
                    self.entry_var.set(matches[0])
                    self.entry.icursor("end")
                    self._hide_popup()
                    return "break"

        self._on_submit()
        return "break"

    def _execute_command(self, cmd: str) -> bool:
        if cmd in ("exit", "quit"):
            self.root.destroy()
            return True
        if cmd == "reset":
            self.log("\n🔄 게임을 초기화했습니다.\n", "warn")
            self.start_new_game()
            return True
        if cmd == "mode":
            self.set_mode("solver" if self.mode == "practice" else "practice")
            return True
        if cmd == "list":
            if not self.candidates:
                self.log("   📋 현재 남은 후보가 0명입니다.\n", "muted")
            else:
                cand_names = [self.names[i] for i in self.candidates]
                self.log(f"   📋 현재 남은 후보 ({len(cand_names)}명): {', '.join(cand_names)}\n", "teal")
            return True
        if cmd == "hint":
            if self.ranked:
                best_idx, best_ent, _, is_cand = self.ranked[0]
                tag = "후보" if is_cand else "정보용"
                self.log(f"   💡 힌트 1순위: {self.names[best_idx]} [{tag}] (엔트로피: {best_ent:.3f} bit)\n", "warn")
            return True
        return False

    def _on_click_win(self):
        if self.state == "INPUT_FEEDBACK":
            self.entry_var.set("win")
            self._on_submit()

    def _on_click_back(self):
        if self.state == "INPUT_FEEDBACK":
            self.log("   ↩ 사도 선택을 취소했습니다. 다시 선택해 주세요.\n", "muted")
            self.state = "SELECT_APOSTLE"
            self.current_guess_idx = None
            self._update_action_buttons()
            self.prompt_label.configure(
                text="▶ 내가 선택한 사도:" if self.mode == "practice" else "▶ 게임에 입력한 사도:",
                fg=ACCENT_BLUE,
            )
            self.entry_var.set("")
            self.entry.focus_set()

    def _on_submit(self):
        self._hide_popup()
        raw = self.entry_var.get().strip()
        self.entry_var.set("")

        if self.state == "LOADING":
            return

        if self.state == "GAME_OVER":
            if raw.lower() in ("exit", "quit"):
                self.root.destroy()
            else:
                self.log("\n🔄 새 게임을 시작합니다.\n", "warn")
                self.start_new_game()
            return

        cmd = raw.lower()
        if cmd in ("exit", "quit", "reset", "mode", "list", "hint"):
            self._execute_command(cmd)
            return

        if self.state == "SELECT_APOSTLE":
            if not raw:
                return

            if raw in self.names:
                g_idx = self.names.index(raw)
            else:
                matches = [n for n in self.names if raw in n]
                if len(matches) == 1:
                    g_idx = self.names.index(matches[0])
                elif len(matches) > 1:
                    self.log(f"   ⚠️ 여러 사도가 검색됩니다: {', '.join(matches[:10])}", "warn")
                    return
                else:
                    self.log("   ⚠️ DB에서 찾을 수 없는 이름입니다. 다시 입력해 주세요.", "error")
                    return

            self.current_guess_idx = g_idx
            row = self.rows[g_idx]
            attrs = f"{row['종족']}/{row['성격']}/{row['역할']}/{row['공격 방식']}/{row['배치열']}"
            self.log(f"▶ 선택 사도: {self.names[g_idx]} ({attrs})", "bold")

            self.state = "INPUT_FEEDBACK"
            self._update_action_buttons()
            self.prompt_label.configure(text="▶ 결과 (0/1 5자리 또는 win):", fg=ACCENT_GREEN)
            self.entry.focus_set()
            return

        if self.state == "INPUT_FEEDBACK":
            if cmd in ("back", "취소"):
                self._on_click_back()
                return

            g_idx = self.current_guess_idx
            if cmd in ("win", "정답"):
                self.turn_history.append({
                    "turn": self.turn,
                    "user_idx": g_idx,
                    "ranked": self.ranked,
                    "cand_count": len(self.candidates),
                    "fb_str": "WIN (정답)",
                })
                self.log(f"\n🎉 축하합니다! {self.turn}턴 만에 정답 '{self.names[g_idx]}'을(를) 맞혔습니다!", "success")
                if self.mode == "practice":
                    self._print_practice_summary()

                self.state = "GAME_OVER"
                self._update_action_buttons()
                self.prompt_label.configure(text="▶ 새 게임 (Enter 또는 reset):", fg=ACCENT_WARN)
                self.entry.focus_set()
                return

            fb_mask, cleaned_fb = parse_feedback(raw)
            if fb_mask is None:
                self.log("   ⚠️ 0과 1로 이루어진 5자리 숫자(예: 10010) 또는 정답 적중 시 'win'을 입력해 주세요.", "error")
                return

            self.turn_history.append({
                "turn": self.turn,
                "user_idx": g_idx,
                "ranked": self.ranked,
                "cand_count": len(self.candidates),
                "fb_str": cleaned_fb,
            })

            prev_cnt = len(self.candidates)
            self.candidates = [c for c in self.candidates if c != g_idx and self.fb_matrix[g_idx, c] == fb_mask]

            if self.mode == "practice":
                self.log(f"▶ 판정 결과: {cleaned_fb}\n", "muted")
            else:
                self.log(f"▶ 판정 결과: {cleaned_fb}  -> 후보가 {prev_cnt}명에서 {len(self.candidates)}명으로 좁혀졌습니다.\n", "teal")

            self.turn += 1
            self.state = "SELECT_APOSTLE"
            self.current_guess_idx = None
            self._update_action_buttons()
            self._begin_turn()

    def _print_practice_summary(self):
        if not self.turn_history:
            return

        ent_losses = []
        optimal_hits = 0

        self.log("\n" + "=" * 62, "header")
        self.log("📋 [게임 종료 복기 리포트 — 턴별 최적 선택 분석]", "header")
        self.log("=" * 62, "header")

        for record in self.turn_history:
            t = record["turn"]
            user_idx = record["user_idx"]
            ranked = record["ranked"]
            cand_count = record["cand_count"]
            fb_str = record["fb_str"]

            best_idx, best_ent, best_wc, best_is_cand = ranked[0]
            best_key = make_score_key(best_ent, best_is_cand, best_wc)

            user_entry = next(item for item in ranked if item[0] == user_idx)
            _, user_ent, user_wc, user_is_cand = user_entry
            user_key = make_score_key(user_ent, user_is_cand, user_wc)

            all_rank = 1 + sum(1 for item in ranked if make_score_key(item[1], item[3], item[2]) > user_key)

            valid_cand_ranked = [item for item in ranked if item[3]]
            if user_is_cand:
                cand_rank = 1 + sum(
                    1 for item in valid_cand_ranked if make_score_key(item[1], item[3], item[2]) > user_key
                )
            else:
                cand_rank = None

            ent_diff = best_ent - user_ent
            ent_losses.append(ent_diff)
            if user_key == best_key:
                optimal_hits += 1

            self.log(f"\n▶ [Turn {t}] (당시 남은 후보: {cand_count}명 | 결과: {fb_str})", "bold")
            u_row = self.rows[user_idx]
            u_tag = "유효 후보" if user_is_cand else "정보용"
            u_attrs = f"{u_row['종족']}/{u_row['성격']}/{u_row['역할']}/{u_row['공격 방식']}/{u_row['배치열']}"
            self.log(f"  • 내 선택      : {self.names[user_idx]} [{u_tag}] ({u_attrs})")
            self.log(f"  • 전체 순위    : {all_rank}위 / {self.total_n}명 (엔트로피: {user_ent:.3f} bit)")
            if cand_rank is not None:
                self.log(f"  • 유효 후보 내 : {cand_rank}위 / {cand_count}명")
            else:
                self.log("  • 유효 후보 내 : 해당 없음 (이전 단서로 이미 제외된 사도)", "muted")

            if cand_count == 1:
                if user_idx == best_idx:
                    self.log("  • 코멘트       : 🌟 완벽합니다! 마지막 정답 후보를 정확히 짚어냈습니다.", "success")
                else:
                    self.log("  • 코멘트       : ⚠️ 이미 조건을 만족하는 정답 후보가 1명으로 확정된 상태였습니다.", "warn")
            elif user_key == best_key:
                self.log("  • 코멘트       : 🌟 완벽한 선택! 수학적으로 가장 이상적인 최적의 수였습니다.", "success")
            elif ent_diff <= 0.10:
                self.log(f"  • 코멘트       : 👍 훌륭한 선택! 최적의 수와 정보량 차이가 거의 없습니다 (-{ent_diff:.3f} bit).", "teal")
            elif not user_is_cand and best_is_cand:
                self.log(f"  • 코멘트       : 💡 정보를 쪼개기보다 실제 정답 후보를 찔러볼 타이밍이었습니다 (-{ent_diff:.3f} bit).", "warn")
            else:
                self.log(f"  • 코멘트       : 🤔 최적의 수보다 평균 {ent_diff:.3f} bit만큼 정보를 덜 얻었습니다.", "muted")

            self.log("  • 당시 최적 TOP 3:", "bold")
            for i, (idx, ent, _, is_cand) in enumerate(ranked[:3], start=1):
                row = self.rows[idx]
                tag = "후보" if is_cand else "정보용"
                attrs = f"{row['종족']}/{row['성격']}/{row['역할']}/{row['공격 방식']}/{row['배치열']}"
                mark = " ◀ 내 선택" if idx == user_idx else ""
                self.log(f"      {i}. {self.names[idx]} [{tag}] ({attrs}) -> {ent:.3f} bit{mark}", "success" if mark else None)

        avg_loss = sum(ent_losses) / len(ent_losses)
        self.log("\n" + "-" * 62, "muted")
        self.log(
            f"📈 [종합 성적] 총 {len(self.turn_history)}턴 | 최적 수 적중: {optimal_hits}/{len(self.turn_history)}회 | 평균 엔트로피 손실: {avg_loss:.3f} bit/턴",
            "warn",
        )
        self.log("=" * 62 + "\n", "header")


def main():
    if os.name == "nt":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("trickcal.boldle.solver")
        except Exception:
            pass

    root = tk.Tk()
    BoldleApp(root)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()