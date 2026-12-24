/**
 * 오늘의 숫자 — 매일(월~토) 18시대 KST에 daily-short 워크플로를 직접 실행한다.
 *
 * 왜: GitHub Actions의 schedule(cron)은 실측 2~22시간 늦게 뜨고(중앙값 약 10시간,
 * 2026-11-27~12-23), 하루(12/02)는 아예 뜨지 않았다. workflow_dispatch는 호출 즉시 뜬다.
 *
 * 설치
 * 1) script.google.com → 새 프로젝트 → 이 파일 내용을 Code.gs에 붙여넣기
 * 2) 프로젝트 설정(톱니) → 시간대 "(GMT+09:00) 서울"
 * 3) 프로젝트 설정 → 스크립트 속성 → 속성 GH_TOKEN, 값 = GitHub 토큰
 *    (Fine-grained token, 저장소 shorts-autopilot 하나만, 권한 Actions: Read and write)
 * 4) 편집기에서 함수 testDispatch 실행 → 권한 허용 → 실행 로그에 "OK 204" 확인
 *    (실제로 영상 1편이 만들어진다. 이미 오늘 몫이 있으면 상한에 걸려 그냥 끝난다)
 * 5) 함수 installTrigger 한 번 실행 → 왼쪽 트리거(시계) 메뉴에 1개 생긴 것 확인
 *
 * 실패하면 Apps Script가 트리거 실패 메일을 보낸다(기본: 하루 한 번 요약).
 */
const OWNER = 'ywk8910';
const REPO = 'shorts-autopilot';
const WORKFLOW = 'daily_short.yml';
const BRANCH = 'main';

function dispatchDailyShort() {
  // 1=월 … 7=일. 일요일은 새 데이터가 없어 돌지 않는다(워크플로 cron과 같은 규칙).
  const dow = Number(Utilities.formatDate(new Date(), 'Asia/Seoul', 'u'));
  if (dow === 7) {
    console.log('일요일 — 건너뜀');
    return;
  }
  callDispatch_();
}

function testDispatch() {
  callDispatch_();
}

function callDispatch_() {
  const token = PropertiesService.getScriptProperties().getProperty('GH_TOKEN');
  if (!token) throw new Error('스크립트 속성 GH_TOKEN이 없습니다');
  const url = 'https://api.github.com/repos/' + OWNER + '/' + REPO +
              '/actions/workflows/' + WORKFLOW + '/dispatches';
  const res = UrlFetchApp.fetch(url, {
    method: 'post',
    contentType: 'application/json',
    headers: {
      Authorization: 'Bearer ' + token,
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
    },
    payload: JSON.stringify({ ref: BRANCH }),
    muteHttpExceptions: true,
  });
  const code = res.getResponseCode();
  if (code !== 204) {
    // 401: 토큰 만료·오타, 403/404: 토큰 권한(저장소·Actions 쓰기) 확인
    throw new Error('dispatch 실패 HTTP ' + code + ': ' + res.getContentText().slice(0, 300));
  }
  console.log('OK ' + code);
}

/** 한 번만 실행. 이미 있는 같은 트리거는 지우고 새로 만든다. */
function installTrigger() {
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'dispatchDailyShort')
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('dispatchDailyShort')
    .timeBased()
    .everyDays(1)
    .atHour(18)
    .nearMinute(17)
    .inTimezone('Asia/Seoul')
    .create();
  console.log('트리거 설치: 매일 18시대 KST');
}
