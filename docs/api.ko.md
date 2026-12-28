# Python API 레퍼런스

`skill-lookup`은 검색·문서 읽기·메모리 회상을 위한 비동기 클라이언트(`AsyncSkillLookup`)와 설치·공급망 감사·락파일 검증·온디맨드 로딩/언로딩·에이전트 프로파일 관리를 위한 동기 서비스(`SkillManager`)를 제공합니다.

## 1. 비동기 조회 API (`skill_lookup.api.AsyncSkillLookup`)

asyncio 이벤트 루프마다 `AsyncSkillLookup` 인스턴스를 하나 생성해 사용합니다.

```python
import asyncio
import sys

from skill_lookup.api import AsyncSkillLookup


async def main(queries: list[str]) -> None:
    lookup = AsyncSkillLookup(max_concurrency=4)
    reports = await lookup.find_many(queries, limit=3, fuzzy=True)
    paths = [skill.location for report in reports for skill in report.skills]
    if paths:
        toc = await lookup.read(paths[0], toc=True)
        print(toc[0].text)
        preview = await lookup.read(paths[0], max_tokens=400)
        print(preview[0].text)


asyncio.run(main(sys.argv[1:]))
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
from skill_lookup.application.manager import SkillManager
from skill_lookup.infrastructure import skill_store


def install_and_check(source: str, skill_path: str) -> None:
    manager = SkillManager(skill_store())
    locked, report = manager.install(source, skill_path=skill_path, pin=True)
    print(locked.name, locked.commit[:12], locked.tree_sha256[:12])
    print(manager.verify([locked.name]))
    print(manager.audit([locked.name]))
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
