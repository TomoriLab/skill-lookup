# Python API 레퍼런스

`skill-lookup`은 검색·문서 읽기·메모리 회상을 위한 비동기 클라이언트(`AsyncSkillLookup`)와 설치·공급망 감사·락파일 검증·온디맨드 로딩/언로딩·에이전트 프로파일 관리를 위한 동기 서비스(`SkillManager`)를 제공합니다.

## 1. 비동기 조회 API (`skill_lookup.api.AsyncSkillLookup`)

asyncio 이벤트 루프마다 `AsyncSkillLookup` 인스턴스를 하나 생성해 사용합니다.

```python
import asyncio
from skill_lookup.api import AsyncSkillLookup


async def main() -> None:
    lookup = AsyncSkillLookup(max_concurrency=4)

    # 다중 쿼리 검색 및 BM25F 부분 일치(--fuzzy) 폴백
    reports = await lookup.find_many(["clang", "dynamic linking"], limit=3, fuzzy=True)
    paths = [skill.location for report in reports for skill in report.skills]

    # 점진적 공개: 토큰 힌트 포함 목차(--toc) 확인 후 필요한 절만 일괄 읽기
    if paths:
        toc = await lookup.read(paths[0], toc=True)
        print(toc[0].text)

        sections = await lookup.read(paths[0], section=("Workflow", "Triggers"), max_tokens=400)
        print(sections[0].text)


asyncio.run(main())
```

### 주요 메서드

- `find(query, *, roots=(), limit=5, fuzzy=False) -> DiscoveryReport`
- `find_many(queries, *, roots=(), limit=5, fuzzy=False) -> list[DiscoveryReport]`
- `read(*names, section=None, toc=False, max_tokens=None) -> list[Reading]`
- `search(query, *names) -> SearchResult`
- `remember(key, dependencies, result, evidence, *, repo=Path(".")) -> None`
- `recall(key, dependencies=None, *, repo=Path(".")) -> Memory | None`
- `search_memories(query, dependencies=None, *, repo=Path(".")) -> list[str]`

## 2. 스킬 관리 및 공급망 보안 API (`skill_lookup.application.manager.SkillManager`)

```python
from pathlib import Path
from skill_lookup.application.manager import SecurityBlockError, SkillManager

store = Path.home() / ".local" / "share" / "skill-lookup" / "skills"
manager = SkillManager(store)

# 에이전트 프로파일 동적 등록(경로 하드코딩 제거)
manager.add_profile("cursor", "~/.cursor/skills")

# 공급망 감사·커밋 SHA 고정·SHA-256 락파일 기록과 함께 설치
try:
    locked, report = manager.install(
        "https://github.com/TomoriLab/example.git",
        skill_path="skills/clang",
        includes=("shared/guides=references",),
        pin=True,
        verify_signature=False,
    )
    print(locked.name, locked.commit[:12], locked.tree_sha256[:12])
except SecurityBlockError as error:
    print("차단됨:", error)

# 필요할 때만 로딩하고 작업 후 언로딩
manager.load_skills(["clang"], target="gemini")
manager.unload_skills(["clang"], target="all")

# 무결성 검증 및 독립 보안 감사
verify_results = manager.verify()
audit_results = manager.audit(["clang"])
```

### 주요 메서드

- `install(source, *, skill_path=None, includes=(), name=None, ref=None, pin=False, allow_scripts=False, trust=False, force=False, verify_signature=False) -> tuple[LockedSkill, AuditReport]`
- `update(names=(), *, force=False, allow_scripts=False, trust=False) -> list[tuple[str, str]]`
- `pin(name, *, ref=None, unpin=False) -> LockedSkill`
- `remove(name) -> None`
- `list_skills() -> list[LockedSkill]`
- `verify(names=()) -> list[VerificationResult]`
- `audit(targets=()) -> list[tuple[str, AuditReport]]`
- `search_source(source, query="", *, ref=None, trust=False) -> list[RemoteSkill]`
- `migrate(*, home=None, agents_dir=None, clean_symlinks=True, dry_run=False) -> MigrationReport`
- `load_skills(names, *, target="agents", home=None, verify=True) -> list[str]`
- `unload_skills(names=(), *, unload_all=False, target="all", home=None) -> list[str]`
- `active_skills(*, target="all", home=None) -> list[tuple[str, str]]`
- `bootstrap_install(version, *, target="all", home=None) -> list[tuple[str, str]]`
- `bootstrap_status(version, *, target="all", home=None) -> list[BootstrapStatus]`
- `bootstrap_remove(*, target="all", home=None) -> list[tuple[str, str]]`
- `list_profiles(*, home=None) -> list[tuple[AgentProfile, Path]]`
- `add_profile(name, skills_dir, *, enabled=True) -> AgentProfile`
- `remove_profile(name) -> None`

## 3. 도메인 프리미티브

- `skill_lookup.domain.security.hash_and_audit_skill(root: Path) -> tuple[str, frozendict[str, str], AuditReport]`
- `skill_lookup.domain.lockfile.LockedSkill`, `Lockfile`, `hash_skill_tree`
- `skill_lookup.domain.profiles.AgentProfile`, `ProfileRegistry`, `expand_profile_path`
- `skill_lookup.domain.metaskill.render_meta_skill(version: str) -> str`
