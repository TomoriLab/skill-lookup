# skill-lookup

[English](README.md) · [PyPI](https://pypi.org/project/skill-lookup/)

설치한 Codex 스킬을 이름과 설명으로 찾고 필요한 문서만 골라 읽는 CLI다. 코드에서 찾은 파일과 호출 위치도 로컬 SQLite에 저장해 다음 대화에서 다시 꺼낼 수 있다.

## 설치

0.2.3부터 Python 3.15 이상이 필요하다. 일반 CPython과 [프리스레딩 빌드](https://docs.python.org/3.15/howto/free-threading-python.html)를 모두 지원한다. [uv](https://docs.astral.sh/uv/)로 [PyPI 패키지](https://pypi.org/project/skill-lookup/)를 설치한다.

```sh
uv tool install --python 3.15 skill-lookup
skill-lookup --help
```

가상환경에서 pip를 쓴다면 `python -m pip install skill-lookup`으로 설치한다.

**0.2.3**에서 `--find`와 `--search`에 `--json` 출력을, 내장 `pi`·`choco-pi` 에이전트 프로파일을, 조회 옵션과 관리 명령을 함께 보여 주는 통합 `skill-lookup -h`를 추가했다. 이전 버전에서는 `--find`, `--compact`, `--limit`, `--version`과 비동기 API를 추가했다.

```sh
uv tool install --python 3.15 --force git+https://github.com/TomoriLab/skill-lookup.git@main
skill-lookup --version
```

이미 복제한 저장소에서는 `uv tool install .`로 설치한다. SSH를 쓸 때는 `uv tool install git+ssh://git@github.com/TomoriLab/skill-lookup.git`을 실행한다.

PowerShell에서 명령을 찾지 못하면 `uv tool update-shell`을 실행하고 새 창을 연다. Markdown 경로에 공백이 있으면 `skill-lookup --search SQLite "C:\My Skills\guide.md"`처럼 따옴표로 감싼다.

## 스킬 찾기

```sh
skill-lookup --find "linux kernel"
skill-lookup --compact --find "linker" --limit 3
skill-lookup --compact --find "clang" --find "dynamic linking" --limit 2
skill-lookup --find "build" .agents/skills
```

`--find`는 `$CODEX_HOME/skills`(기본값 `~/.codex/skills`), `SKILL_LOOKUP_DIRS`(환경 변수, 경로 구분자로 여러 개 지정 가능), `~/.agents/skills`, `$XDG_DATA_HOME/skill-lookup/skills`(기본값 `~/.local/share/skill-lookup/skills`)의 하위 디렉터리를 순서대로 검색한다. 디렉터리를 직접 지정하면 해당 경로만 검색한다.

에이전트가 `~/.agents/skills` 같은 자동 탐색 디렉터리의 스킬을 매 대화마다 프롬프트에 주입해 토큰을 과도하게 소비하는 경우, 스킬을 `~/.local/share/skill-lookup/skills`로 옮겨 두면 자동 주입을 막으면서 `skill-lookup`으로 필요할 때만 검색해 읽을 수 있다.

이름과 설명에서 검색어가 모두 들어간 스킬을 찾는다. 이름이 정확히 일치하는 스킬부터 기본 5개까지 보여 준다. 각 줄에는 이름, `SKILL.md` 절대 경로, 설명 일부가 탭으로 구분되어 나온다. 본문은 검색하지 않는다. `--status`를 붙이면 확인한 스킬 수와 캐시 적중 건수를 볼 수 있다.

`--compact`를 붙이면 다음 명령에 바로 쓸 수 있는 경로와 검색어 주변의 짧은 설명만 출력한다. 같은 이름의 스킬이 여럿이면 파일을 구분할 수 있는 경로를 쓴다.

`--find`를 여러 번 지정하면 스킬 목록을 한 번만 훑고 각 검색어에 `--limit`을 적용한다. 검색어를 입력한 순서대로 결과를 보여 주며 같은 파일은 한 번만 출력한다.

`--find`나 `--search`에 `--json`을 붙이면 탭 구분 행 대신 기계 판독용 JSON을 출력한다. `--find`는 검색어마다 `query`와 `skills`(`name`, `path`, 전체 `description` 포함)를 담은 객체를 내며, 여러 검색어에 걸친 중복 제거도 유지한다. `--search`는 `terms`와 `passages`(`path`, `heading`, 전체 `text` 포함)를 출력한다. `--json`은 `--compact`와 함께 쓸 수 없다.

## 스킬 읽기

스킬 이름과 Markdown 경로를 함께 넘기면 지정한 순서대로 읽고 같은 파일은 한 번만 출력한다. 스킬은 `~/.codex/skills`에서 먼저 찾고 `~/.agents/skills`에서 다시 찾는다. `CODEX_HOME`을 지정한 환경에서는 첫 경로가 `$CODEX_HOME/skills`다.

```sh
skill-lookup ko-writing clang dynamic-linking
skill-lookup clang clang/references/flags.md
```

스킬 파일이 바뀌면 다음 조회에서 캐시가 갱신된다. `skill-lookup --status clang`으로 캐시 사용 여부를 확인할 수 있다.

절 제목을 알면 `--section`으로 그 절과 하위 절을 읽는다(여러 번 지정 가능). 먼저 `--toc`로 제목과 대략적인 토큰 수를 확인하고, 필요하면 `--max-tokens`로 출력 예산을 제한한다. 제목을 모르면 `--search`로 해당 스킬 안에서 검색한다.

```sh
skill-lookup --toc clang
skill-lookup --section 'Workflow' --section 'Triggers' clang
skill-lookup --max-tokens 400 clang
skill-lookup --search 'RUNPATH' dynamic-linking
skill-lookup --compact --search 'RUNPATH' dynamic-linking
```

### 한국어 글쓰기

현재 저장소의 CLI에서 [ko-writing-core](https://github.com/TomoriLab/skills/tree/main/skills/ko-writing-core)를 설치하면 일반 답변에는 짧은 지침만 읽는다. PyPI에 배포된 0.2.3은 기존 번들을 읽는다. 설치 후 `skill-lookup --toc ko-writing`으로 어떤 지침을 읽는지 확인한다.

```sh
skill-lookup install https://github.com/TomoriLab/skills.git --path skills/ko-writing-core --pin
skill-lookup verify ko-writing-core
skill-lookup ko-writing
skill-lookup --section "Citation integrity" effective-writing/references/base-writing.md
skill-lookup ko-writing-full
```

특정 규칙이 필요하면 해당 절만 조회한다. 문서 작성이나 윤문에는 핵심 지침이 안내하는 자료를 추가로 읽는다. 핵심 스킬을 설치하지 않으면 `ko-writing`은 기존처럼 전체 번들을 읽는다.

`ko-writing-full`은 핵심 스킬 설치 여부와 관계없이 기존 번들을 읽는다. `effective-writing`과 기본 가이드, `ai-slop-thresher`가 필요하며 [humanize-korean](https://github.com/epoko77-ai/im-not-ai)이 설치돼 있으면 함께 읽는다. 각 스킬은 별도로 설치한다. `ko-writing`으로 검색하거나 결과를 저장할 때는 설치된 상세 가이드도 포함한다. 구성 파일을 추가·수정·삭제하면 이 번들에 의존하는 저장 결과는 무효화된다.

## 스킬 관리 및 공급망 방어

```sh
skill-lookup migrate --dry-run
skill-lookup search https://github.com/TomoriLab/example.git "clang" --compact
skill-lookup install https://github.com/TomoriLab/example.git --path skills/clang --pin
skill-lookup load clang --target gemini
skill-lookup unload --all
skill-lookup verify --compact
skill-lookup audit --compact
skill-lookup list --json
skill-lookup update
```

`install`과 `update`는 Git 훅·서브모듈·심볼릭 링크를 끈 상태로 체크아웃하고, 정확한 커밋 SHA와 SHA-256 트리 해시를 `skills.lock.json`에 기록한다. 설치 전 정적 감사로 Trojan Source·유니코드 태그(`U+E0000`–`U+E007F`)·파이프 실행·자격 증명 접근·업데이트 시 권한 상승(러그풀)을 차단하며, 실행 스크립트가 포함된 스킬은 `--allow-scripts`를 명시해야 한다.

### 공용 파일과 디렉터리 포함하기

```sh
skill-lookup install ./collection --path skills/demo \
  --include shared/guides=references \
  --include templates/report.md=templates/report.md
skill-lookup update demo
skill-lookup verify demo
```

스킬 폴더 밖의 자료는 `--include SOURCE=DEST`로 지정한다. 여러 번 지정할 수 있다. `SOURCE`는 저장소나 로컬 원본의 루트를 기준으로 하고 `DEST`는 설치할 스킬 폴더를 기준으로 한다. 두 경로 모두 슬래시로 구분한 상대 경로를 쓴다. 설치용 복사본에서 일반 파일을 교체할 수 있다. 기존 디렉터리나 루트의 `SKILL.md`를 덮어쓰거나 대상 경로가 서로 겹치면 설치를 중단한다. 링크를 따라가거나 상위 경로와 Git 메타데이터를 지정할 수 없다.

CLI는 자료를 모두 모은 뒤 보안 검사와 해시 계산을 수행한다. 스크립트를 포함하려면 `--allow-scripts`가 필요하다. 업데이트와 버전 고정에는 잠금 파일에 기록한 경로를 재사용한다. 구성을 바꾸려면 원하는 경로를 모두 지정해 다시 설치한다. `--include`를 생략하면 선택한 스킬 폴더만 설치한다.

## 에이전트 프로파일 및 메타 스킬 부트스트랩

```sh
skill-lookup profile list
skill-lookup profile add cursor "~/.cursor/skills"
skill-lookup bootstrap install --target all
skill-lookup bootstrap status --target all
```

에이전트별 스킬 디렉터리는 하드코딩 대신 프로파일 설정(`~/.local/share/skill-lookup/profiles.json`, 예제: [examples/profiles.json](examples/profiles.json))에서 동적으로 해석한다. 내장 프로파일에는 `agents`, `gemini`, `claude`, `codex`뿐 아니라 `pi`(`$PI_CODING_AGENT_DIR/skills`, 기본값 `~/.pi/agent/skills`)와 `choco-pi`(`$CHOCO_PI_HOME/agent/skills`, 기본값 `~/.choco-pi/agent/skills`)가 포함되어, `load`, `unload`, `active`, `bootstrap`에 `--target pi`나 `--target choco-pi`를 쓸 수 있다. `bootstrap` 명령으로 각 에이전트에 유일한 영어 `skill-lookup/SKILL.md` 메타 스킬을 설치·업데이트·점검할 수 있다.

전체 Python API 문서는 [docs/api.ko.md](docs/api.ko.md) ([English](docs/api.md))에서 확인할 수 있다.

## 코드 위치 저장하기

다음은 Swift Wayland 저장소에서 `ImportedProtocolProbe`를 어디서 실행하는지 확인하고 그 위치를 기억해 두는 예다. 저장과 조회는 같은 저장소 루트에서 실행한다.

```sh
rg -n 'check_output.*ImportedProtocolProbe' Scripts/verify-imported-protocols.py
skill-lookup remember probe-launch \
  --file Scripts/verify-imported-protocols.py --skill dynamic-linking \
  --result 'verify-imported-protocols.py에서 debug와 release 실행 파일을 각각 호출한다.' \
  --evidence 'check_output에 ImportedProtocolProbe 경로를 넘기는 두 곳'
```

다음 대화에서는 키로 결과와 근거를 다시 꺼낸다. 키가 기억나지 않으면 검색어로 후보 키를 찾을 수 있다.

```sh
skill-lookup recall probe-launch
skill-lookup recall --search 'ImportedProtocolProbe'
```

키로 조회하면 결과와 근거가 함께 나온다. 검색하면 현재 입력과 일치하는 키를 최대 3개 보여 준다. 여러 파일이나 스킬을 참조했다면 `--file`과 `--skill`을 반복해 등록한다. 도구 버전 같은 조건을 `--context`로 저장했다면 조회할 때도 같은 값을 지정한다. 등록한 입력이 바뀌거나 사라지면 `recall`은 아무것도 출력하지 않고 종료 코드 1을 반환한다. 등록하지 않은 입력의 변경은 감지하지 못한다.

## Codex에서 필요할 때만 스킬 찾기

스킬이 많아 `Exceeded skills context budget` 경고가 뜨면 `skill-lookup --version`으로 0.2.3 이상인지 확인한다. 위 검색 예시를 실행한 뒤 `~/.codex/AGENTS.md`에 다음 지침을 추가한다.

```markdown
스킬 이름을 모르면 `skill-lookup --compact --find "검색어"`로 후보를 찾는다. 첫 열의 경로로 필요한 문서만 읽는다.
한국어 작업에 필요한 글쓰기 스킬과 기술 스킬은 `skill-lookup ko-writing clang dynamic-linking`처럼 한 번에 읽는다.
내용이 더 필요하면 제목을 아는 절은 `--section`으로 읽고, 제목을 모를 때만 `--compact --search`로 찾는다.
`recall`은 파일과 호출 위치를 찾는 데만 쓴다. 오류는 원본의 기존 진입점에서 재현하고 수정본에서 같은 테스트를 실행한다. 컴파일 오류는 실제 컴파일러로, 로딩 오류는 실제 바이너리를 실행해 확인한다.
```

그다음 `~/.codex/config.toml`에서 [스킬 목록 자동 삽입](https://developers.openai.com/codex/config-reference/#configtoml)을 끈다. 기존 `[skills]` 섹션이 있으면 그 안에 설정을 추가한다. `CODEX_HOME`을 지정했다면 두 파일 모두 해당 디렉터리에서 수정한다.

```toml
[skills]
include_instructions = false
```

새 Codex 세션에서는 모델이 처음부터 스킬 목록을 볼 수 없다. 프로젝트나 플러그인 스킬은 `--find`에 해당 디렉터리를 지정해 찾는다.

## 비동기 Python API

CLI는 별도 옵션 없이 모든 작업을 비동기로 처리한다. Python에서 쓸 때는 애플리케이션의 가상환경에 패키지를 설치하고 이벤트 루프마다 클라이언트를 하나씩 만든다. `find_many`는 여러 검색어를 받아 스킬 목록을 한 번만 훑는다. `read`는 중복 파일을 제외하고 기본값으로 최대 4개를 동시에 읽는다. 결과는 입력 순서대로 돌려준다.

```python
import asyncio

from skill_lookup.api import AsyncSkillLookup


async def main() -> None:
    lookup = AsyncSkillLookup(max_concurrency=4)
    reports = await lookup.find_many(["clang", "dynamic linking"], limit=1)
    paths = [skill.location for report in reports for skill in report.skills]
    if paths:
        for document in await lookup.read(*paths):
            print(document.text, end="")


asyncio.run(main())
```

클라이언트는 `find`, `search`, `remember`, `recall`, `search_memories`도 지원한다. 작업 스레드는 각자 SQLite 연결을 열고 닫는다.

## 개발

`cli.py`의 [Typer](https://typer.tiangolo.com/) 명령은 `api.py`의 비동기 클라이언트를 호출한다. `domain/`에는 검색 순위, Markdown 해석, 입력 검증 규칙이 있다. `application/`에는 작업별 처리 순서와 저장소 인터페이스가 있다. `infrastructure/`는 파일과 SQLite로 이 인터페이스를 구현한다. 출력 형식은 `presentation.py`에서 정한다.

바꿀 동작을 테스트로 먼저 작성하고 실패를 확인한다. 규칙은 독립적으로 테스트하고 설치한 CLI에서도 같은 동작을 확인한다. 코드와 형식은 [Ruff](https://docs.astral.sh/ruff/)로 검사하고 타입은 [ty](https://docs.astral.sh/ty/)로 검사한다.

```sh
uv sync --locked --python 3.15
uv run --locked python -m unittest discover -s tests
uv run --isolated --locked --python 3.15t python -m unittest discover -s tests
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check --error-on-warning
```

[BSD 3-Clause 라이선스](LICENSE)
