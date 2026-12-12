import ctypes
import json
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

GITHUB_RAW_URL = "https://raw.githubusercontent.com/sthellnow/boldle/main/data/characters.json"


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


LOCAL_DB_PATH = os.path.join(get_app_dir(), "characters.json")
ATTR_COLS = ["종족", "성격", "역할", "공격 방식", "배치열"]

# characters.json 의 attributes 키 -> 내부 컬럼명, 값 -> 한글 표기
ATTR_KEY_MAP = {
    "race": "종족",
    "personality": "성격",
    "role": "역할",
    "attackType": "공격 방식",
    "position": "배치열",
}
VALUE_LABELS = {
    "race": {
        "sprite": "요정", "werebeast": "수인", "elf": "엘프", "elemental": "정령",
        "phantom": "유령", "dragon": "용족", "witch": "마녀", "mystic": "미스틱",
    },
    "personality": {
        "composed": "냉정", "vivacious": "활발", "innocent": "순수",
        "mad": "광기", "depressed": "우울", "resonance": "공명",
    },
    "role": {"dealer": "딜러", "supporter": "서포터", "tank": "탱커"},
    "attackType": {"physical": "물리", "magic": "마법"},
    "position": {"front": "전열", "middle": "중열", "back": "후열", "all": "전체열"},
}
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
        bundled_db = get_resource_path("characters.json")
        if os.path.exists(bundled_db):
            shutil.copy2(bundled_db, LOCAL_DB_PATH)


def parse_characters(raw_text: str) -> list[dict]:
    """characters.json 텍스트를 검증하고 캐릭터 리스트로 반환합니다."""
    data = json.loads(raw_text.lstrip("﻿"))
    if not isinstance(data, list) or not data:
        raise ValueError("characters.json 구조가 올바르지 않습니다.")
    for ch in data:
        if not ch.get("name") or any(k not in ch.get("attributes", {}) for k in ATTR_KEY_MAP):
            raise ValueError(f"characters.json 스키마 변경 감지: {ch.get('id', ch)}")
    return data


def merge_local_aliases(remote: list[dict], local) -> list[dict]:
    """원격 데이터를 기준으로 하되, 로컬 characters.json 에 직접 추가한 별칭(aliases)은 유지합니다.

    원격 별칭 + 로컬에만 있는 별칭의 합집합을 사용하며, 사도 매칭은 id(없으면 이름)로 합니다.
    """
    local_aliases: dict[str, list] = {}
    if isinstance(local, list):
        for ch in local:
            if isinstance(ch, dict):
                key = ch.get("id") or ch.get("name")
                if key and isinstance(ch.get("aliases"), list):
                    local_aliases[key] = ch["aliases"]

    merged = []
    for ch in remote:
        new = dict(ch)
        aliases = list(ch.get("aliases", []))
        for al in local_aliases.get(ch.get("id") or ch.get("name"), []):
            if isinstance(al, str) and al.strip() and al not in aliases:
                aliases.append(al)
        new["aliases"] = aliases
        merged.append(new)
    return merged


def character_to_row(ch: dict) -> dict:
    row = {"이름": ch["name"].strip()}
    for key, col in ATTR_KEY_MAP.items():
        val = ch["attributes"][key]
        row[col] = VALUE_LABELS[key].get(val, val)
    return row


def get_matching_names(query: str, sorted_names: list[str], aliases: dict[str, list[str]] | None = None) -> list[str]:
    """입력 문자열과 일치하는 사도 목록을 반환합니다.

    우선순위: 이름 앞글자 일치 -> 별칭 앞글자 일치 -> 이름 부분 일치 -> 별칭 부분 일치.
    별칭으로 찾은 경우에도 항상 사도의 원래 이름을 반환합니다.
    """
    q = query.strip()
    if not q:
        return []
    q_no_space = q.replace(" ", "")
    aliases = aliases or {}

    def starts(text: str) -> bool:
        return text.startswith(q) or text.replace(" ", "").startswith(q_no_space)

    def contains(text: str) -> bool:
        return q in text or q_no_space in text.replace(" ", "")

    tiers = ([], [], [], [])
    for name in sorted_names:
        alias_list = aliases.get(name, [])
        if starts(name):
            tiers[0].append(name)
        elif any(starts(al) for al in alias_list):
            tiers[1].append(name)
        elif contains(name):
            tiers[2].append(name)
        elif any(contains(al) for al in alias_list):
            tiers[3].append(name)

    return [n for tier in tiers for n in tier]


def load_aliases(characters: list[dict]) -> dict[str, list[str]]:
    """characters.json 의 aliases 와 사용자 별칭 파일(my_aliases.json)을 합쳐 {이름: [별칭...]} 으로 만듭니다.

    my_aliases.json 은 원격 업데이트로 덮어써지지 않으며 형식은 {"사도 이름": ["별칭1", "별칭2"]} 입니다.
    """
    result: dict[str, list[str]] = {}
    for ch in characters:
        als = [a.strip() for a in ch.get("aliases", []) if isinstance(a, str) and a.strip()]
        result[ch["name"].strip()] = als

    user_path = os.path.join(get_app_dir(), "my_aliases.json")
    if os.path.exists(user_path):
        try:
            with open(user_path, "r", encoding="utf-8-sig") as f:
                user = json.load(f)
            for name, als in user.items():
                if name in result and isinstance(als, list):
                    for a in als:
                        if isinstance(a, str) and a.strip() and a.strip() not in result[name]:
                            result[name].append(a.strip())
        except Exception:
            pass  # 잘못된 별칭 파일은 무시하고 기본 검색만 사용
    return result


def load_data(path: str):
    with open(path, "r", encoding="utf-8-sig") as f:
        characters = parse_characters(f.read())
    rows = [character_to_row(ch) for ch in characters]
    alias_map = load_aliases(characters)
    for r in rows:
        r["별칭"] = alias_map.get(r["이름"], [])

    names = [r["이름"] for r in rows]
    attrs = np.array([[r.get(col, "") for col in ATTR_COLS] for r in rows], dtype=object)
    n = len(names)

    fb_matrix = np.zeros((n, n), dtype=np.int32)
    for k in range(5):
        eq = (attrs[:, k : k + 1] == attrs[:, k : k + 1].T).astype(np.int32)
        fb_matrix |= eq << k

    return rows, names, fb_matrix


def make_score_key(exp: float, is_cand: bool, wc: int):
    """값이 클수록 좋은 수: 예상 추측 횟수가 적을수록, 같다면 후보일수록, 최악 잔여가 적을수록."""
    return (-round(exp, 9), is_cand, -wc)


class GuessEvaluator:
    """남은 후보 집합에 대해 '정답까지 예상 추측 횟수'를 두 수 이상 앞서 계산합니다.

    f(S) = min_g E(g, S),  E(g, S) = 1 + sum_o |S_o| / |S| * f(S_o)
    (S_o: g 이후 같은 피드백 o 를 받는 남은 후보들, g 자신은 제외)
    깊이가 0이 되는 지점은 휴리스틱 h(n)으로 근사합니다.
    """

    BEAM = 10

    def __init__(self, fb_matrix: np.ndarray):
        self.fb = fb_matrix
        self.total_n = fb_matrix.shape[0]
        self.row_base = (np.arange(self.total_n, dtype=np.int64) * 32)[:, None]
        self.memo = {}

    @staticmethod
    def leaf(n: np.ndarray):
        """n명이 남았을 때 예상 추측 횟수 근사 (n=0 -> 0, n=1 -> 1)."""
        n = np.asarray(n, dtype=np.float64)
        safe = np.maximum(n, 1.0)
        val = 1.0 + (safe - 1.0) / safe * (1.0 + np.log2(safe) / np.log2(8.0))
        return np.where(n <= 0, 0.0, val)

    def _counts(self, S: np.ndarray):
        sub = self.fb[:, S]
        idx = (self.row_base + sub).ravel()
        counts = np.bincount(idx, minlength=self.total_n * 32).reshape(self.total_n, 32)
        in_s = np.zeros(self.total_n, dtype=bool)
        in_s[S] = True
        rem = counts.copy()
        rem[in_s, 31] -= 1
        return rem, in_s

    def one_ply(self, S: np.ndarray):
        """모든 추측 g 에 대해 깊이 1 예상 횟수(남은 후보는 휴리스틱)를 벡터 계산합니다."""
        n = len(S)
        rem, in_s = self._counts(S)
        e1 = 1.0 + (rem * self.leaf(rem)).sum(axis=1) / n
        stuck = (~in_s) & (rem.max(axis=1) == n)  # 후보를 전혀 못 쪼개는 정보용 사도
        e1 = np.where(stuck, 1.0 + self.leaf(n), e1)
        return e1, rem, in_s

    def value_of_guess(self, g: int, S: np.ndarray, depth: int, in_s_g: bool):
        """추측 g 를 한 뒤 depth-1 수 앞까지 최선으로 진행했을 때의 예상 횟수."""
        n = len(S)
        fbs = self.fb[g, S]
        total = 1.0
        for o in np.unique(fbs):
            members = S[fbs == o]
            if o == 31 and in_s_g:
                members = members[members != g]
            k = len(members)
            if k == 0:
                continue
            if k == n:  # 진전 없는 수
                total += self.leaf(n)
                continue
            total += k / n * self.f(members, depth - 1)
        return float(total)

    def f(self, S: np.ndarray, depth: int) -> float:
        n = len(S)
        if n == 1:
            return 1.0
        if np.all(self.fb[S[0], S] == 31):  # 속성이 전부 같은 사도들: 하나씩 찍는 수밖에 없음
            return (n + 1) / 2.0
        if depth <= 0:
            return float(self.leaf(n))
        key = (S.tobytes(), depth)
        hit = self.memo.get(key)
        if hit is not None:
            return hit
        e1, _, in_s = self.one_ply(S)
        if depth == 1:
            val = float(e1.min())
        else:
            order = np.argsort(e1, kind="stable")[: self.BEAM]
            val = min(self.value_of_guess(int(g), S, depth, bool(in_s[g])) for g in order)
            val = min(val, float(e1.min()))
        self.memo[key] = val
        return val


def pick_depth(m: int) -> int:
    """후보 수에 따라 몇 수 앞까지 볼지 결정합니다 (후보가 적을수록 깊게)."""
    if m <= 12:
        return 5
    if m <= 40:
        return 3
    return 2


def rank_guesses(candidates: list[int], fb_matrix: np.ndarray, total_n: int):
    ev = GuessEvaluator(fb_matrix)
    S = np.array(sorted(candidates), dtype=np.int64)
    depth = pick_depth(len(S))
    e1, rem, in_s = ev.one_ply(S)
    worst = rem.max(axis=1)

    scored = []
    for g in range(total_n):
        is_cand = bool(in_s[g])
        exp = float(e1[g]) if depth <= 1 else ev.value_of_guess(g, S, depth, is_cand)
        scored.append((g, exp, int(worst[g]), is_cand))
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
        self.alias_map = {}  # 사도 이름 -> 별칭 목록
        self.alias_to_name = {}  # 별칭 -> 사도 이름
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
            remote = parse_characters(raw_text)

            local = None
            if has_local:
                try:
                    with open(LOCAL_DB_PATH, "r", encoding="utf-8-sig") as f:
                        local = json.loads(f.read())
                except Exception:
                    local = None  # 손상된 로컬 파일은 최신본으로 덮어씀

            # 로컬에 직접 추가한 별칭은 유지하고, 그 외 내용만 원격 기준으로 맞춘다.
            merged = merge_local_aliases(remote, local)
            if local == merged:
                msg = f"✅ DB 최신 상태입니다 (총 {len(remote)}명)"
            else:
                with open(LOCAL_DB_PATH, "w", encoding="utf-8") as f:
                    json.dump(merged, f, ensure_ascii=False, indent=2)
                msg = f"✅ DB를 최신으로 업데이트했습니다 (총 {len(remote)}명)"
            self.root.after(0, lambda m=msg: self._on_db_ready(m))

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
        self.alias_map = {r["이름"]: r.get("별칭", []) for r in self.rows}
        name_set = set(self.names)
        self.alias_to_name = {}
        for name, als in self.alias_map.items():
            for al in als:
                if al not in name_set:
                    self.alias_to_name.setdefault(al, name)
        self.exact_name_set = name_set | set(self.alias_to_name)

        self.status_badge.configure(text=f"사도 DB: {self.total_n}명", fg=ACCENT_GREEN)
        self.log(status_msg, "success" if status_msg.startswith("✅") else "warn")
        self.log("• 사도 이름 일부 입력 -> Enter 1회: 자동완성 확정 / Enter 2회: 제출 (↑↓ 방향키 이동 가능)", "muted")
        self.log("• 결과 입력: [종족 성격 역할 공격방식 배치열] 일치=1, 불일치=0 (정답 적중 시 '정답' 입력 또는 상단 버튼 클릭)\n", "muted")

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
            self.log("⚠️ 조건과 일치하는 후보가 0명입니다. 이전 턴 결과(0/1) 입력 실수를 확인해 주세요.", "error")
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
                self.log(f"  {rank}. {self.names[idx]} [{tag}] ({attrs}) -> 예상 {ent:.2f}회 | 최악 잔여: {wc}명")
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

        matches = get_matching_names(raw, self.sorted_names, self.alias_map)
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
                matches = get_matching_names(self.entry_var.get(), self.sorted_names, self.alias_map)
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
                matches = get_matching_names(raw, self.sorted_names, self.alias_map)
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
                self.log(f"   💡 힌트 1순위: {self.names[best_idx]} [{tag}] (예상 {best_ent:.2f}회)\n", "warn")
            return True
        return False

    def _on_click_win(self):
        if self.state == "INPUT_FEEDBACK":
            self.entry_var.set("정답")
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

            raw = self.alias_to_name.get(raw, raw)
            if raw in self.names:
                g_idx = self.names.index(raw)
            else:
                matches = get_matching_names(raw, self.sorted_names, self.alias_map)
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
            self.prompt_label.configure(text="▶ 결과 (0/1 5자리 또는 정답):", fg=ACCENT_GREEN)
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
                self.log("   ⚠️ 0과 1로 이루어진 5자리 숫자(예: 10010) 또는 정답 적중 시 '정답'을 입력해 주세요.", "error")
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

            ent_diff = user_ent - best_ent
            ent_losses.append(ent_diff)
            if user_key == best_key:
                optimal_hits += 1

            self.log(f"\n▶ [Turn {t}] (당시 남은 후보: {cand_count}명 | 결과: {fb_str})", "bold")
            u_row = self.rows[user_idx]
            u_tag = "유효 후보" if user_is_cand else "정보용"
            u_attrs = f"{u_row['종족']}/{u_row['성격']}/{u_row['역할']}/{u_row['공격 방식']}/{u_row['배치열']}"
            self.log(f"  • 내 선택      : {self.names[user_idx]} [{u_tag}] ({u_attrs})")
            self.log(f"  • 전체 순위    : {all_rank}위 / {self.total_n}명 (예상 {user_ent:.2f}회)")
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
            elif ent_diff < 1e-9 and not user_is_cand and best_is_cand:
                self.log(f"  • 코멘트       : 💡 예상 횟수가 같다면 후보가 최적입니다 (최적: {self.names[best_idx]}).", "warn")
            elif ent_diff <= 0.05:
                self.log(f"  • 코멘트       : 👍 훌륭한 선택! 최적의 수와 차이가 거의 없습니다 (+{ent_diff:.2f}회).", "teal")
            elif not user_is_cand and best_is_cand:
                self.log(f"  • 코멘트       : 💡 정보를 쪼개기보다 실제 정답 후보를 찔러볼 타이밍이었습니다 (+{ent_diff:.2f}회).", "warn")
            else:
                self.log(f"  • 코멘트       : 🤔 최적의 수보다 예상 {ent_diff:.2f}회 더 걸립니다.", "muted")

            self.log("  • 당시 최적 TOP 3:", "bold")
            for i, (idx, ent, _, is_cand) in enumerate(ranked[:3], start=1):
                row = self.rows[idx]
                tag = "후보" if is_cand else "정보용"
                attrs = f"{row['종족']}/{row['성격']}/{row['역할']}/{row['공격 방식']}/{row['배치열']}"
                mark = " ◀ 내 선택" if idx == user_idx else ""
                self.log(f"      {i}. {self.names[idx]} [{tag}] ({attrs}) -> 예상 {ent:.2f}회{mark}", "success" if mark else None)

        avg_loss = sum(ent_losses) / len(ent_losses)
        self.log("\n" + "-" * 62, "muted")
        self.log(
            f"📈 [종합 성적] 총 {len(self.turn_history)}턴 | 최적 수 적중: {optimal_hits}/{len(self.turn_history)}회 | 평균 예상 손실: {avg_loss:.2f}회/턴",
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