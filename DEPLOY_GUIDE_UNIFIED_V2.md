# 프레임AI × 마켓펄스 통합 허브 v2 — 무료 배포 & 3개 블로그 자동 동기화 가이드

기존 **프레임AI 허브 v2**(인앱 리더, 다중 이미지 라이트박스, 라벨 필터, 글자 크기 조절, 제목 자동 보정), **마켓펄스 허브 v2**(유튜브 영상 인앱 재생, 자동 주제 분류, 해시태그 필터), **12월 22일 통합 허브**(네이버 슈겐 AI 포함 3개 블로그 연동)의 장점을 하나로 합친 최신 통합 배포 패키지입니다.

- **가짜 실시간 시세·임의 벤치마크·데모 수치 없음** — 실제 3개 블로그 공개 피드의 발행 데이터만 집계합니다.
- **기존 블로그(네이버/Blogger) 원본 글·설정은 건드리지 않고** 읽기 전용 피드만 가져옵니다.

---

## 폴더 구성

- `index.html` — 프레임AI × 마켓펄스 × 슈겐 AI(네이버) 통합 허브 v2 웹 앱
  - 3개 블로그 소스 탭 전환(`전체 통합` / `프레임AI` / `마켓펄스` / `슈겐 AI 네이버`)
  - 인앱 리더 뷰(글자 크기 조절, 링크 복사·딥링크 `#post=...`, 이전/다음 글 이동, 다크모드 보정)
  - 유튜브 영상 인앱 바로 재생(`youtube-nocookie.com` 온디맨드 임베드 + 유튜브 바로가기)
  - 다중 본문 이미지 라이트박스 확대(`1/N` 카운터, 좌우 화살표·`Esc` 지원)
  - 전문 검색(`/` 단축키), 카테고리·원문 라벨·이미지 포함·영상 포함 복합 필터, 최신순/오래된순 정렬
- `posts.json` — 초기 시드 스냅샷(프레임AI 6편 + 마켓펄스 6편 실제 글). 최초 자동 동기화 실행 시 3개 블로그 전체 글로 자동 갱신됩니다.
- `scripts/sync_unified_feeds.py` — 3개 블로그 피드 수집·병합·중복 제거·원자적 갱신 Python 스크립트(표준 라이브러리만 사용)
  - `syugen-ai.blogspot.com` (Blogger JSON 전체 페이지네이션 + Atom 폴백 + 빈 제목 이미지 alt 보정)
  - `marketpulse-kr.blogspot.com` (Blogger JSON 전체 페이지네이션 + Atom 폴백 + 유튜브 ID 추출 + 자동 주제 분류)
  - `blog.naver.com/syugen` (`https://rss.blog.naver.com/syugen.xml` 네이버 공식 RSS 연동 + 요약 피드 안내 표시)
- `.github/workflows/sync-unified-hub.yml` — 매시간 정각 자동 동기화 + 수동 실행(`workflow_dispatch`) GitHub Actions 워크플로
- `blogger_banner_snippet.html` — 기존 Blogger(프레임AI / 마켓펄스)에 붙여 넣는 통합 허브 이동 배너 코드
- `DEPLOY_GUIDE_UNIFIED_V2.md` — 이 안내서

---

## 1단계: GitHub 저장소 만들기 (2분)

1. [GitHub](https://github.com)에 로그인하고 오른쪽 위 **`+` → `New repository`**를 클릭합니다.
2. **Repository name**에 영문 이름(예: `syugen-unified-hub`)을 입력하고 **`Public`**을 선택한 뒤 **`Create repository`**를 누릅니다.
3. 압축을 푼 폴더 **안의 내용물 전체**(`index.html`, `posts.json`, `scripts/`, `.github/`, `blogger_banner_snippet.html`, `DEPLOY_GUIDE_UNIFIED_V2.md`)를 저장소 최상위에 업로드하고 **`Commit changes`**를 누릅니다.

> **중요 팁:** `.github` 폴더는 숨김 폴더여서 브라우저 드래그 업로드 시 누락될 수 있습니다. 업로드 후 저장소 목록에 `.github/workflows/sync-unified-hub.yml`이 보이지 않으면 GitHub 웹에서 **`Add file` → `Create new file`**을 눌러 경로에 `.github/workflows/sync-unified-hub.yml`을 입력하고 파일 내용을 그대로 붙여 넣어 저장하세요.

---

## 2단계: 무료 웹사이트 열기 (1분)

### 방법 A. GitHub Pages (가장 간단 · 0원)
1. 저장소 상단 **`Settings`** → 왼쪽 메뉴 **`Pages`**로 이동합니다.
2. `Source`를 **`Deploy from a branch`**, `Branch`를 **`main` / `/ (root)`**로 선택한 뒤 **`Save`**를 누릅니다.
3. 1~2분 뒤 `https://<내아이디>.github.io/<저장소이름>/` 주소로 통합 허브 v2가 열립니다.

### 방법 B. Cloudflare Pages (빠른 CDN · 0원 · 추천)
1. [Cloudflare Dashboard](https://dash.cloudflare.com) → **`Workers & Pages` → `Create` → `Pages` → `Connect to Git`**.
2. 방금 만든 GitHub 저장소를 선택합니다.
3. `Build command`는 비워 두고, `Build output directory`에 `/`를 입력한 뒤 **`Save and Deploy`**를 누릅니다.

---

## 3단계: 3개 블로그 자동 동기화 켜고 전체 글 불러오기 (1분)

1. GitHub 저장소 상단 **`Settings` → `Actions` → `General`**로 이동합니다.
2. 맨 아래 **`Workflow permissions`**에서 **`Read and write permissions`**를 선택하고 **`Save`**를 누릅니다.
3. 상단 **`Actions`** 탭 → 왼쪽 **`Sync Unified Hub Feeds`** → 오른쪽 **`Run workflow`**를 눌러 첫 수동 실행을 진행합니다.
4. 초록색 체크 표시(✔)가 뜨면 `posts.json`이 **프레임AI 전체 글 + 마켓펄스 전체 글 + 네이버 슈겐 AI RSS 최신 글**로 자동 교체됩니다. 이후 매시간 정각마다 새 글이 자동 반영됩니다.

---

## 4단계: 기존 블로그·채널에 새 주소 연결하기

- **Blogger (프레임AI · 마켓펄스):** `blogger_banner_snippet.html`에서 `https://YOUR-HUB-URL`을 2단계에서 발급받은 주소로 바꾼 뒤, 각 Blogger 관리자의 **`레이아웃` → `가젯 추가` → `HTML/JavaScript`**에 붙여 넣으세요.
- **네이버 블로그 · 유튜브 · 틱톡:** 프로필 링크, 공지글, 영상 고정 댓글에 통합 허브 주소를 연결하면 방문자가 한 화면에서 모든 콘텐츠를 탐색할 수 있습니다.

---

## 참고 사항

- **로컬 미리보기 (`file://`):** PC에서 `index.html`을 더블클릭해 열면 브라우저 보안 정책(CORS)으로 `posts.json` 대신 내장된 초기 12편 스냅샷이 표시됩니다. GitHub Pages나 Cloudflare Pages에 올리면 `posts.json` 전체 아카이브가 자동 로드됩니다.
- **네이버 블로그 RSS 특성:** `rss.blog.naver.com/syugen.xml`은 네이버 정책상 최신 글 일정 건수와 요약 본문을 제공합니다. 요약본으로 수집된 글은 인앱 리더 상단에 원문 바로가기 안내가 함께 표시됩니다.
- **장애 격리:** 3개 블로그 중 한 곳의 피드가 일시적으로 응답하지 않아도, 해당 블로그의 기존 수집 글은 삭제되지 않고 보존됩니다.
