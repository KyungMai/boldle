import os
import pandas as pd

# 1. 깃허브 Raw CSV 주소
GITHUB_RAW_URL = "https://raw.githubusercontent.com/mediate1082/Trickal-Revive-Skill-Guide-Beta-0.8/main/data/DB.csv"
LOCAL_DB_PATH = "boldle_db.csv"

# 2. 가져올 컬럼 설정 (깃허브_컬럼명: 내_DB_컬럼명)
COLUMN_MAP = {
    "name": "이름",
    "personality": "성격",
    "role": "역할",
    "atk_type": "공격 방식",
    "line": "배치열",
}

# 최종 저장될 컬럼 순서
FINAL_COLUMNS = ["이름", "종족", "성격", "역할", "공격 방식", "배치열"]

# 3. 선택 편의를 위한 8개 종족 리스트
RACES = ["요정", "수인", "엘프", "정령", "유령", "용족", "마녀", "미스틱"]


def sync_boldle_db():
    print("깃허브에서 최신 사도 데이터를 불러오는 중...")
    remote_df = pd.read_csv(GITHUB_RAW_URL)

    missing_cols = [c for c in COLUMN_MAP.keys() if c not in remote_df.columns]
    if missing_cols:
        print(f"⚠️ 설정한 컬럼을 찾을 수 없습니다: {missing_cols}")
        print(f"👉 깃허브 CSV의 실제 컬럼 목록: {list(remote_df.columns)}")
        return

    new_df = remote_df[list(COLUMN_MAP.keys())].rename(columns=COLUMN_MAP)

    # 기존 로컬 DB가 있으면 '종족' 정보 병합
    if os.path.exists(LOCAL_DB_PATH):
        local_df = pd.read_csv(LOCAL_DB_PATH)
        merged_df = pd.merge(
            new_df,
            local_df[["이름", "종족"]],
            on="이름",
            how="left"
        )
    else:
        merged_df = new_df.copy()
        merged_df["종족"] = pd.NA

    missing_race_idx = merged_df[merged_df["종족"].isna()].index
    total_missing = len(missing_race_idx)

    if total_missing == 0:
        print("✅ 모든 사도의 종족 데이터가 최신 상태입니다.")
    else:
        print(f"\n🆕 종족 입력이 필요한 사도가 {total_missing}명 있습니다.")
        race_guide = " / ".join([f"{i+1}:{r}" for i, r in enumerate(RACES)])
        print(f"[종족 번호] {race_guide}")
        print("(건너뛰기: Enter / 중간 저장 후 종료: Ctrl+C)\n")

        try:
            for step, idx in enumerate(missing_race_idx, start=1):
                row = merged_df.loc[idx]
                prompt = f"[{step}/{total_missing}] ▶ {row['이름']} ({row['성격']}, {row['역할']}, {row['배치열']}) 종족 번호: "
                choice = input(prompt).strip()

                if choice.isdigit() and 1 <= int(choice) <= len(RACES):
                    merged_df.at[idx, "종족"] = RACES[int(choice) - 1]
                elif choice in RACES:
                    merged_df.at[idx, "종족"] = choice
                else:
                    print("   -> 건너뛰었습니다. 다음에 다시 물어봅니다.")
        except KeyboardInterrupt:
            print("\n\n⏸️ 입력을 중단했습니다. 지금까지 입력한 내용을 저장합니다...")

    # 최종 컬럼 순서대로 정렬 후 저장 (중단 여부와 관계없이 항상 실행)
    merged_df = merged_df[FINAL_COLUMNS]
    merged_df.to_csv(LOCAL_DB_PATH, index=False, encoding="utf-8-sig")

    remaining = merged_df["종족"].isna().sum()
    print(f"💾 '{LOCAL_DB_PATH}' 저장 완료! (총 {len(merged_df)}명 중 미입력 {remaining}명 남음)")


if __name__ == "__main__":
    sync_boldle_db()