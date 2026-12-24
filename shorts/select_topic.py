"""주제 선별 — 변동성 대비 희귀도(z), 최근 등장 빈도, 연속 제한, 이상치 규칙.

왜 z로 비교하나:
원래는 |전일 대비 %|로만 순위를 매겼다. 그러면 변동성이 큰 유가가 구조적으로
매일 이긴다(실측: 14일 중 9일 64%가 유가, 환율은 0회). 코스피 2% 움직임과
유가 2% 움직임은 같은 사건이 아니므로, 각 지표 자신의 일간 변동 표준편차로
나눠 "그 지표 기준으로 얼마나 드문 날인가"를 비교한다.
"""
import json
import os
import statistics
from datetime import date, datetime, timedelta, timezone
from .config import STATE_PATH

RECENT_WINDOW = 7          # 최근 몇 편을 보고 편중을 판단할지
REPEAT_PENALTY = 0.5       # 최근 창에서 1회 등장할 때마다 점수를 나누는 정도

KST = timezone(timedelta(hours=9))


# 하루의 경계(KST 시). 이 시각 이전에 시작한 실행은 전날 몫으로 친다.
# 예약은 월~토 18:17 KST인데 GitHub 스케줄러가 2~22시간(중앙값 약 10시간, 11/27~12/23)
# 늦게 띄운다. 자정 넘어 뜬 실행을 그날 날짜로 찍으니, 전날 몫이 다음 날짜를 차지해
# 진짜 그날 실행이 하루 상한에 걸려 영상 없이 끝났다(12/19 토: 00:44에 금요일 몫이
# 12/19로 기록 → 23:58 토요일 몫 "상한 도달, 종료"). 17시로 잡으면 18시대 정시 호출
# (Apps Script)과 다음 날 오후까지 밀린 예약 실행이 모두 같은 날 몫으로 묶인다.
DAY_ROLLOVER_HOUR_KST = 17


def today_kst(now: datetime | None = None) -> str:
    """이 실행이 맡은 '예약일'(KST). 실행 시각이 아니라 어느 날의 몫인지로 센다.

    - 17:00 KST 이후 시작 → 그날
    - 17:00 KST 이전 시작 → 전날 (밤새·다음 날 오전으로 밀린 예약 실행)
    SLOT_DATE 환경변수(YYYY-MM-DD)가 있으면 그 값을 쓴다(수동 재실행용).
    """
    override = os.getenv("SLOT_DATE", "").strip()
    if override:
        return date.fromisoformat(override).isoformat()
    now = (now or datetime.now(KST)).astimezone(KST)
    if now.hour < DAY_ROLLOVER_HOUR_KST:
        now -= timedelta(days=1)
    return now.date().isoformat()


def _produced(h: dict) -> bool:
    """이 기록이 실제로 영상을 만들었나. 건너뛴 날은 topic_id가 None이다.

    업로드 여부로 판단하면 안 된다. 검수 대기 중(upload_enabled=false)에는
    uploaded가 항상 False라서 하루 상한도, 편중 감점도 통째로 꺼진다.
    """
    return h.get("topic_id") is not None


def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"history": [], "weights": {}}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def uploads_today(state: dict) -> int:
    """오늘(KST) 이미 영상을 만든 횟수. 업로드 여부와 무관하다."""
    today = today_kst()
    return sum(1 for h in state["history"] if h["date"] == today and _produced(h))


def _streak(state: dict, topic_id: str) -> int:
    n = 0
    for h in reversed(state["history"]):
        if h["topic_id"] == topic_id:
            n += 1
        else:
            break
    return n


def _recent_count(state: dict, topic_id: str) -> int:
    """최근 만든 RECENT_WINDOW편 중 이 주제가 몇 번 나왔나."""
    recent = [h["topic_id"] for h in state["history"] if _produced(h)][-RECENT_WINDOW:]
    return recent.count(topic_id)


def _already_told(state: dict, topic: dict) -> bool:
    """이 주제를 이 날짜의 데이터로 이미 영상을 만들었나.

    주말·휴장일엔 새 종가가 없어 마지막 데이터가 그대로다. 그런데도 돌면 같은 숫자로
    같은 영상을 또 만든다(실측: 11/14 토·11/15 일, 제목까지 똑같은 영상 두 편).
    데이터 날짜를 기록해 두고, 이미 다룬 (주제, 날짜)는 후보에서 뺀다.
    예전 기록엔 data_date가 없으니 막지 않는다.
    """
    d = topic["series"][-1][0]
    return any(h.get("topic_id") == topic["id"] and h.get("data_date") == d
               for h in state["history"])


def zscore(topic: dict) -> float:
    """오늘 변동률 ÷ 이 지표의 일간 변동 표준편차. 표본이 부족하면 1.0으로 중립 처리."""
    s = topic.get("long") or topic["series"]
    if len(s) < 31:
        return 1.0
    ch = [(s[i][1] / s[i - 1][1] - 1) * 100 for i in range(1, len(s))]
    sd = statistics.pstdev(ch)
    if sd <= 0:
        return 0.0
    return abs(topic["change_pct"]) / sd


def select(topics: list[dict], state: dict, safety: dict) -> tuple[dict | None, str]:
    """(선택된 주제, 사유). 선택 불가 시 (None, 사유).

    min_z는 '건너뛰는 선'이 아니라 '우선하는 선'이다.

    처음에는 z < min_z면 그날을 통째로 건너뛰게 했는데, 지표들이 서로 붙어 움직여서
    (환율끼리, 지수끼리) 사실상 독립된 그룹이 둘뿐이라 6일 중 4일이 건너뛰기로 끝났다.
    매일 올리는 채널에서 절반을 쉬는 건 기준이 엄한 게 아니라 설계가 틀린 것이다.
    그래서 드문 날(z≥min_z)을 우선 고르되, 그런 날이 없으면 그중 가장 나은 주제로
    한 편을 만든다. 진짜로 아무것도 안 움직인 날(min_abs 미만)만 건너뛴다.
    """
    min_z = safety.get("min_z_to_post", 1.0)
    min_abs = safety.get("min_change_pct_to_post", 0.2)

    cands, log, stale = [], [], []
    for t in topics:
        chg = abs(t["change_pct"])
        if chg >= safety["anomaly_change_pct"]:
            return None, f"이상치 감지: {t['id']} {t['change_pct']:+.1f}% — 데이터 확인 필요"

        if chg < min_abs:                       # 움직임 자체가 없는 날은 할 말이 없다
            continue
        if _already_told(state, t):             # 새 데이터가 없다 (주말·휴장일)
            stale.append(t["id"])
            continue
        if _streak(state, t["id"]) >= safety["same_topic_max_streak"]:
            continue

        z = zscore(t)
        w = state["weights"].get(t["id"], 1.0)
        rep = _recent_count(state, t["id"])
        score = z * w / (1 + REPEAT_PENALTY * rep)   # 최근에 자주 나온 주제는 감점
        tier = 1 if z >= min_z else 0                # 드문 날을 먼저 본다
        cands.append((tier, score, t))
        log.append(f"{t['id']}:z{z:.1f}" + ("" if tier else "(평범)")
                   + (f"/최근{rep}회" if rep else ""))

    if stale:
        print("[select] 이미 다룬 데이터라 제외: " + ", ".join(stale))
    if not cands:
        why = f"움직임이 |{min_abs}%| 이상인 지표가 없음"
        if stale:
            why = f"새 데이터 없음({len(stale)}개 지표는 이미 다룬 날짜) — " + why
        return None, why + " (오늘은 건너뜀)"

    cands.sort(key=lambda x: (-x[0], -x[1]))
    print("[select] " + ", ".join(log))
    tier, score, best = cands[0]
    kind = f"드문 날 z≥{min_z}" if tier else "평범한 날 중 최선"
    return best, f"{kind}, score={score:.2f} (z={zscore(best):.1f})"
