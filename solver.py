import csv
import io
import math
import os
import shutil
import sys
import traceback
import urllib.request
from collections import Counter
import numpy as np

# Windows에서 --noconsole로 빌드된 경우 직접 콘솔 창을 생성해 exe 아이콘을 작업 표시줄에 그대로 유지
if os.name == "nt" and getattr(sys, "frozen", False):
    import ctypes

    if ctypes.windll.kernel32.GetConsoleWindow() == 0:
        ctypes.windll.kernel32.AllocConsole()
        sys.stdin = open("CONIN$", "r", encoding="utf-8")
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)

        try:
            STD_OUTPUT_HANDLE = -11
            ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
            h_out = ctypes.windll.kernel32.GetStdHandle(STD_OUTPUT_HANDLE)
            console_mode = ctypes.c_ulong()
            if ctypes.windll.kernel32.GetConsoleMode(h_out, ctypes.byref(console_mode)):
                ctypes.windll.kernel32.SetConsoleMode(
                    h_out, console_mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING
                )
        except Exception:
            pass
        
print("🚀 볼들(Boldle) 솔버를 시작합니다...", flush=True)

try:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.completion import Completer, Completion
    from prompt_toolkit.document import Document
    from prompt_toolkit.key_binding import KeyBindings

    HAS_PROMPT_TOOLKIT = True
except Exception:
    HAS_PROMPT_TOOLKIT = False

GITHUB_RAW_URL = "https://raw.githubusercontent.com/mediate1082/Trickal-Revive-Skill-Guide-Beta-0.8/main/data/DB.csv"


def get_app_dir() -> str:
    """실행 파일(.exe 또는 .py)이 위치한 실제 폴더 경로를 반환합니다."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

def set_console_icon():
    """Windows 실행 시 콘솔 창 및 작업 표시줄 아이콘을 변경합니다."""
    if os.name != "nt":
        return

    base_dir = getattr(sys, "_MEIPASS", get_app_dir()) if getattr(sys, "frozen", False) else get_app_dir()
    ico_path = os.path.join(base_dir, "icon.ico")
    if not os.path.exists(ico_path):
        return

    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        user32 = ctypes.windll.user32

        kernel32.GetConsoleWindow.restype = wintypes.HWND
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.SendMessageW.restype = wintypes.LPARAM

        hwnd = kernel32.GetConsoleWindow()
        if hwnd:
            # IMAGE_ICON = 1, LR_LOADFROMFILE = 0x0010
            hicon_small = user32.LoadImageW(None, ico_path, 1, 16, 16, 0x0010)
            hicon_big = user32.LoadImageW(None, ico_path, 1, 48, 48, 0x0010)
            if hicon_small:
                user32.SendMessageW(hwnd, 0x0080, 0, hicon_small)  # WM_SETICON, ICON_SMALL
            if hicon_big:
                user32.SendMessageW(hwnd, 0x0080, 1, hicon_big)    # WM_SETICON, ICON_BIG
    except Exception:
        pass
                       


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
COMMANDS = {"hint", "list", "reset", "mode", "exit", "quit"}


def ensure_initial_db():
    """exe 첫 실행 시 내부에 동봉된 초기 DB를 실행 폴더로 복사합니다."""
    if not os.path.exists(LOCAL_DB_PATH) and getattr(sys, "frozen", False):
        bundled_db = os.path.join(getattr(sys, "_MEIPASS", ""), "boldle_db.csv")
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
    """입력 문자열과 일치하는 사도 목록을 반환합니다 (앞글자 일치 우선 → 부분 일치 순)."""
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


class ApostleCompleter(Completer):
    """사도 이름의 일부만 입력해도 자동완성 드롭다운을 띄워주는 클래스"""

    def __init__(self, sorted_names: list[str]):
        self.sorted_names = sorted_names

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        if not text.strip():
            return

        for name in get_matching_names(text, self.sorted_names):
            yield Completion(name, start_position=-len(text))


def create_prompt_session(names: list[str]):
    """엔터 1회 = 첫 번째(또는 선택된) 후보 확정, 엔터 2회 = 최종 제출 세션"""
    if not HAS_PROMPT_TOOLKIT:
        return None

    try:
        sorted_names = sorted(names)
        exact_name_set = set(names)
        kb = KeyBindings()

        def confirm_selection(event, submit_if_ready: bool):
            buf = event.current_buffer
            state = buf.complete_state

            if state and state.completions:
                chosen = state.current_completion or state.completions[0]
                buf.cancel_completion()
                buf.document = Document(chosen.text, cursor_position=len(chosen.text))
                return

            raw_text = buf.text.strip()
            if not raw_text:
                return

            if raw_text in exact_name_set or raw_text.lower() in COMMANDS:
                if submit_if_ready:
                    buf.validate_and_handle()
                return

            matches = get_matching_names(raw_text, sorted_names)
            if matches:
                chosen_name = matches[0]
                buf.cancel_completion()
                buf.document = Document(chosen_name, cursor_position=len(chosen_name))
                return

            if submit_if_ready:
                buf.validate_and_handle()

        @kb.add("enter", eager=True)
        def _(event):
            confirm_selection(event, submit_if_ready=True)

        @kb.add("tab", eager=True)
        def _(event):
            confirm_selection(event, submit_if_ready=False)

        return PromptSession(
            completer=ApostleCompleter(sorted_names),
            complete_while_typing=True,
            key_bindings=kb,
            reserve_space_for_menu=6,
        )
    except Exception:
        return None


def sync_db_on_startup() -> bool:
    """실행 시 깃허브에서 최신 DB를 확인합니다. 오프라인/실패 시 로컬 DB로 폴백합니다."""
    ensure_initial_db()
    print("🔄 깃허브에서 최신 사도 DB 확인 중...", flush=True)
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

        if total_missing == 0:
            write_csv_rows(LOCAL_DB_PATH, merged_rows)
            print(f"✅ DB 최신 상태 확인 완료 (총 {len(merged_rows)}명)\n")
            return True

        print(f"🆕 신규(또는 종족 미입력) 사도가 {total_missing}명 발견되었습니다!")
        race_guide = " / ".join([f"{i+1}:{r}" for i, r in enumerate(RACES)])
        print(f"[종족 번호] {race_guide}")
        print("(건너뛰기: Enter / 중간 저장 후 종료: Ctrl+C)\n")

        try:
            for step, idx in enumerate(missing_indices, start=1):
                row = merged_rows[idx]
                prompt = f"[{step}/{total_missing}] ▶ {row['이름']} ({row['성격']}, {row['역할']}, {row['배치열']}) 종족 번호: "
                choice = input(prompt).strip()

                if choice.isdigit() and 1 <= int(choice) <= len(RACES):
                    merged_rows[idx]["종족"] = RACES[int(choice) - 1]
                elif choice in RACES:
                    merged_rows[idx]["종족"] = choice
                else:
                    print("   -> 건너뛰었습니다. (솔버에서는 '미입력'으로 임시 처리됩니다)")
        except KeyboardInterrupt:
            print("\n\n⏸️ 종족 입력을 중단했습니다. 지금까지 입력한 내용을 저장하고 종료합니다...")
            write_csv_rows(LOCAL_DB_PATH, merged_rows)
            return False

        write_csv_rows(LOCAL_DB_PATH, merged_rows)
        print(f"💾 DB 업데이트 완료! (총 {len(merged_rows)}명)\n")
        return True

    except Exception as e:
        if has_local:
            print(f"⚠️ DB 최신화 확인 실패 ({type(e).__name__}) -> 기존 로컬 'boldle_db.csv'로 계속 진행합니다.\n")
            return True
        else:
            print(f"❌ 인터넷 연결에 실패했고 로컬 '{LOCAL_DB_PATH}' 파일도 없어 실행할 수 없습니다.")
            return False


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


def print_practice_summary(turn_history: list[dict], rows: list[dict], names: list[str]):
    """게임 종료 후 기록된 모든 턴의 선택과 당시 최적의 선택지를 한 번에 복기합니다."""
    if not turn_history:
        return

    total_n = len(names)
    ent_losses = []
    optimal_hits = 0

    print("\n" + "=" * 62)
    print("📋 [게임 종료 복기 리포트 — 턴별 최적 선택 분석]")
    print("=" * 62)

    for record in turn_history:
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

        print(f"\n▶ [Turn {t}] (당시 남은 후보: {cand_count}명 | 결과: {fb_str})")
        u_row = rows[user_idx]
        u_tag = "유효 후보" if user_is_cand else "정보용"
        u_attrs = f"{u_row['종족']}/{u_row['성격']}/{u_row['역할']}/{u_row['공격 방식']}/{u_row['배치열']}"
        print(f"  • 내 선택      : {names[user_idx]} [{u_tag}] ({u_attrs})")
        print(f"  • 전체 순위    : {all_rank}위 / {total_n}명 (엔트로피: {user_ent:.3f} bit)")
        if cand_rank is not None:
            print(f"  • 유효 후보 내 : {cand_rank}위 / {cand_count}명")
        else:
            print("  • 유효 후보 내 : 해당 없음 (이전 단서로 이미 제외된 사도)")

        if cand_count == 1:
            if user_idx == best_idx:
                print("  • 코멘트       : 🌟 완벽합니다! 마지막 정답 후보를 정확히 짚어냈습니다.")
            else:
                print("  • 코멘트       : ⚠️ 이미 조건을 만족하는 정답 후보가 1명으로 확정된 상태였습니다.")
        elif user_key == best_key:
            print("  • 코멘트       : 🌟 완벽한 선택! 수학적으로 가장 이상적인 최적의 수였습니다.")
        elif ent_diff <= 0.10:
            print(f"  • 코멘트       : 👍 훌륭한 선택! 최적의 수와 정보량 차이가 거의 없습니다 (-{ent_diff:.3f} bit).")
        elif not user_is_cand and best_is_cand:
            print(f"  • 코멘트       : 💡 정보를 쪼개기보다 실제 정답 후보를 찔러볼 타이밍이었습니다 (-{ent_diff:.3f} bit).")
        else:
            print(f"  • 코멘트       : 🤔 최적의 수보다 평균 {ent_diff:.3f} bit만큼 정보를 덜 얻었습니다.")

        print("  • 당시 최적 TOP 3:")
        for i, (idx, ent, _, is_cand) in enumerate(ranked[:3], start=1):
            row = rows[idx]
            tag = "후보" if is_cand else "정보용"
            attrs = f"{row['종족']}/{row['성격']}/{row['역할']}/{row['공격 방식']}/{row['배치열']}"
            mark = " ◀ 내 선택" if idx == user_idx else ""
            print(f"      {i}. {names[idx]} [{tag}] ({attrs}) -> {ent:.3f} bit{mark}")

    avg_loss = sum(ent_losses) / len(ent_losses)
    print("\n" + "-" * 62)
    print(f"📈 [종합 성적] 총 {len(turn_history)}턴 | 최적 수 적중: {optimal_hits}/{len(turn_history)}회 | 평균 엔트로피 손실: {avg_loss:.3f} bit/턴")
    print("=" * 62)


def parse_feedback(raw: str):
    cleaned = raw.strip().replace(" ", "")
    if len(cleaned) != 5 or any(ch not in ("0", "1") for ch in cleaned):
        return None, None
    mask = 0
    for k, ch in enumerate(cleaned):
        if ch == "1":
            mask |= 1 << k
    return mask, cleaned


def select_mode() -> str:
    print("모드를 선택해 주세요:")
    print("  1. 연습 모드 (게임 중 후보 수·분석 비공개 → 게임 종료 후 전체 턴 일괄 복기)")
    print("  2. 빠른 정답 모드 (매 턴 최적의 추천 사도 TOP 5 즉시 안내)")
    while True:
        try:
            choice = input("▶ 모드 선택 (1 또는 2, 기본값 1): ").strip()
        except KeyboardInterrupt:
            return "exit"

        if choice in ("", "1"):
            print("👉 [연습 모드]로 시작합니다.\n")
            return "practice"
        if choice == "2":
            print("👉 [빠른 정답 모드]로 시작합니다.\n")
            return "solver"
        if choice.lower() in ("exit", "quit"):
            return "exit"
        print("   ⚠️ 1 또는 2를 입력해 주세요.")


def run_game():
    if not sync_db_on_startup():
        return

    rows, names, fb_matrix = load_data(LOCAL_DB_PATH)
    total_n = len(names)

    mode = select_mode()
    if mode == "exit":
        return

    candidates = list(range(total_n))
    turn = 1
    turn_history = []

    session = create_prompt_session(names)
    if not HAS_PROMPT_TOOLKIT:
        print("💡 안내: 기본 입력 모드로 동작합니다.\n")

    print(f"=== 트릭컬 볼들(Boldle) 도우미 (총 {total_n}명) ===")
    print("• 사도 이름 일부 입력 → Enter 1회: 자동완성 확정 / Enter 2회: 제출 (↑↓ 방향키 이동 가능)")
    print("• 결과 입력: [종족 성격 역할 공격방식 배치열] 일치=1, 불일치=0 (정답 적중 시 win 입력)")
    print("• 명령어: mode(모드 전환) / reset(초기화) / exit(종료)\n")

    while True:
        if not candidates:
            print("⚠️ 조건과 일치하는 후보가 0명입니다. 이전 턴 결과(0/1) 입력 실수나 DB 종족값을 확인해 주세요.")
            if turn_history:
                print_practice_summary(turn_history, rows, names)
            cmd = input("\n초기화하려면 'reset', 종료하려면 'exit' 입력: ").strip().lower()
            if cmd == "reset":
                candidates = list(range(total_n))
                turn = 1
                turn_history.clear()
                print("\n🔄 게임을 초기화했습니다.\n")
                continue
            return

        ranked = rank_guesses(candidates, fb_matrix, total_n)

        if mode == "practice":
            print(f"================ [Turn {turn}] ================")
        else:
            print(f"================ [Turn {turn} - 빠른 정답 모드] 남은 후보: {len(candidates)}명 ================")
            if len(candidates) <= 15:
                cand_names = [names[i] for i in candidates]
                print(f"📋 남은 후보 목록: {', '.join(cand_names)}")

            print("💡 추천 사도 TOP 5:")
            for rank, (idx, ent, wc, is_cand) in enumerate(ranked[:5], start=1):
                row = rows[idx]
                tag = "후보" if is_cand else "정보용"
                attrs = f"{row['종족']}/{row['성격']}/{row['역할']}/{row['공격 방식']}/{row['배치열']}"
                print(f"  {rank}. {names[idx]} [{tag}] ({attrs}) -> 엔트로피: {ent:.3f} bit | 최악 잔여: {wc}명")
            print()

        prompt_label = "▶ 내가 선택한 사도 이름: " if mode == "practice" else "▶ 게임에 입력한 사도 이름: "
        need_turn_restart = False

        while True:
            try:
                if session is not None:
                    guess_name = session.prompt(prompt_label).strip()
                else:
                    guess_name = input(prompt_label).strip()
            except KeyboardInterrupt:
                print("\n프로그램을 종료합니다.")
                return

            cmd = guess_name.lower()

            if cmd in ("exit", "quit"):
                return
            if cmd == "reset":
                candidates = list(range(total_n))
                turn = 1
                turn_history.clear()
                print("\n🔄 게임을 초기화했습니다.\n")
                need_turn_restart = True
                break
            if cmd == "mode":
                mode = "solver" if mode == "practice" else "practice"
                mode_label = "연습 모드 (종료 후 일괄 복기)" if mode == "practice" else "빠른 정답 모드"
                print(f"\n🔁 [{mode_label}]로 전환했습니다.\n")
                need_turn_restart = True
                break
            if cmd == "list":
                cand_names = [names[i] for i in candidates]
                print(f"   📋 현재 남은 후보 ({len(cand_names)}명): {', '.join(cand_names)}\n")
                continue
            if cmd == "hint":
                best_idx, best_ent, best_wc, is_cand = ranked[0]
                tag = "후보" if is_cand else "정보용"
                print(f"   💡 힌트 1순위: {names[best_idx]} [{tag}] (엔트로피: {best_ent:.3f} bit)\n")
                continue

            if guess_name in names:
                g_idx = names.index(guess_name)
                break

            matches = [n for n in names if guess_name in n]
            if len(matches) == 1:
                g_idx = names.index(matches[0])
                print(f"   -> '{matches[0]}'(으)로 인식했습니다.")
                break
            elif len(matches) > 1:
                print(f"   ⚠️ 여러 사도가 검색됩니다: {', '.join(matches[:10])}")
            else:
                print("   ⚠️ DB에서 찾을 수 없는 이름입니다. 다시 입력해 주세요.")

        if need_turn_restart:
            continue

        while True:
            try:
                fb_input = input("▶ 게임 결과 입력 (5자리 0/1, 정답 적중 시 win): ").strip()
            except KeyboardInterrupt:
                print("\n프로그램을 종료합니다.")
                return

            if fb_input.lower() in ("win", "정답"):
                turn_history.append({
                    "turn": turn,
                    "user_idx": g_idx,
                    "ranked": ranked,
                    "cand_count": len(candidates),
                    "fb_str": "WIN (정답)",
                })
                print(f"\n🎉 축하합니다! {turn}턴 만에 정답 '{names[g_idx]}'을(를) 맞혔습니다!")
                if mode == "practice":
                    print_practice_summary(turn_history, rows, names)
                return

            fb_mask, cleaned_fb = parse_feedback(fb_input)
            if fb_mask is not None:
                break
            print("   ⚠️ 0과 1로 이루어진 5자리 숫자(예: 10010) 또는 정답 시 'win'을 입력해 주세요.")

        turn_history.append({
            "turn": turn,
            "user_idx": g_idx,
            "ranked": ranked,
            "cand_count": len(candidates),
            "fb_str": cleaned_fb,
        })

        prev_cnt = len(candidates)
        candidates = [c for c in candidates if c != g_idx and fb_matrix[g_idx, c] == fb_mask]

        if mode == "practice":
            print()
        else:
            print(f"   -> 후보가 {prev_cnt}명에서 {len(candidates)}명으로 좁혀졌습니다.\n")

        turn += 1


if __name__ == "__main__":
    set_console_icon()
    try:
        run_game()
    except Exception:
        print("\n❌ 실행 중 예기치 않은 오류가 발생했습니다:")
        traceback.print_exc()
    finally:
        if getattr(sys, "frozen", False):
            input("\n종료하려면 Enter 키를 누르세요...")