# skill-lookup

설치한 Codex 스킬을 이름과 설명으로 찾고 필요한 문서만 골라 읽는 CLI다. 코드에서 찾은 파일과 호출 위치도 로컬 SQLite에 저장해 다음 대화에서 다시 꺼낼 수 있다.

## 설치

```sh
uv tool install git+ssh://git@github.com/TomoriLab/skill-lookup.git
```

이미 복제한 저장소에서는 `uv tool install .`로 설치할 수 있다.

Windows PowerShell에서는 Git과 uv가 설치된 상태에서 다음 명령을 실행한다.

```powershell
uv tool install git+https://github.com/TomoriLab/skill-lookup.git
uv tool update-shell
```

새 PowerShell 창에서 `skill-lookup --help`로 설치를 확인한다. Markdown 경로에 공백이 있으면 `skill-lookup --search SQLite "C:\My Skills\guide.md"`처럼 따옴표로 감싼다.

## 스킬 찾기

```sh
skill-lookup --find "linux kernel"
skill-lookup --compact --find "linker" --limit 3
skill-lookup --find "build" .agents/skills
```

`--find`는 `$CODEX_HOME/skills`(기본값 `~/.codex/skills`)와 `~/.agents/skills`의 하위 디렉터리를 검색한다. 디렉터리를 지정하면 해당 경로만 검색한다.

이름과 설명에서 검색어가 모두 들어간 스킬을 찾는다. 이름이 정확히 일치하는 스킬부터 기본 5개까지 보여 준다. 각 줄에는 이름, `SKILL.md` 절대 경로, 설명 일부가 탭으로 구분되어 나온다. 본문은 검색하지 않는다. `--status`를 붙이면 확인한 스킬 수와 캐시 적중 건수를 볼 수 있다.

`--compact`를 붙이면 다음 명령에 바로 쓸 수 있는 경로와 검색어 주변의 짧은 설명만 출력한다. 같은 이름의 스킬이 여럿이면 파일을 구분할 수 있는 경로를 쓴다.

## 스킬 읽기

스킬 이름과 Markdown 경로를 함께 넘기면 지정한 순서대로 읽고 같은 파일은 한 번만 출력한다. 스킬은 `~/.codex/skills`에서 먼저 찾고 `~/.agents/skills`에서 다시 찾는다. `CODEX_HOME`을 지정한 환경에서는 첫 경로가 `$CODEX_HOME/skills`다.

```sh
skill-lookup ko-writing clang dynamic-linking
skill-lookup clang clang/references/flags.md
```

`ko-writing`은 설치된 `effective-writing`과 그 기본 글쓰기 가이드, `ai-slop-thresher`를 묶어 읽는 별칭이다.

스킬 파일이 바뀌면 다음 조회에서 캐시가 갱신된다. `skill-lookup --status clang`으로 캐시 사용 여부를 확인할 수 있다.

절 제목을 알면 `--section`으로 그 절과 하위 절을 읽는다. 제목을 모르면 `--search`로 해당 스킬 안에서 검색한다. FTS5 검색은 일치하는 문서 경로와 제목, 발췌문을 최대 세 개 보여준다.

```sh
skill-lookup --section 'Workflow' clang
skill-lookup --search 'RUNPATH' dynamic-linking
skill-lookup --compact --search 'RUNPATH' dynamic-linking
```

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

여러 파일이나 스킬을 참조했다면 `--file`과 `--skill`을 반복해 등록한다. 등록한 입력이 바뀌면 `recall`은 아무것도 출력하지 않고 종료 코드 1을 반환한다.

## Codex에서 필요할 때만 스킬 찾기

스킬이 많아 `Exceeded skills context budget` 경고가 뜨면 `skill-lookup --version`으로 0.2.1 이상인지 확인한다. 위 검색 예시를 실행한 뒤 `~/.codex/AGENTS.md`에 다음 지침을 추가한다.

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

[BSD 3-Clause 라이선스](LICENSE)
