"""mimir.skills_catalog - Manage, audit, and deploy skill catalog sets across agent environments.

Provides sovereign catalog set discovery, multi-target status tracking, dry-run
diff previewing, atomic symlink deployment, and rip-it-apart family synchronization
across Claude, Antigravity (agy), Codex, and Gemini runtimes.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .edits import Store

DEFAULT_TARGETS = {
    "claude": ".claude/skills",
    "agy": ".agents/skills",
    "codex": ".codex/skills",
    "gemini": ".gemini/skills",
}


def find_vault_path(custom: Path | str | None = None, home: Path | None = None) -> Path | None:
    """Locate the decoupled skill catalog vault directory."""
    if custom:
        p = Path(custom).expanduser().resolve()
        if p.is_dir():
            return p

    env = os.environ.get("MIMIR_SKILLS_VAULT")
    if env:
        p = Path(env).expanduser().resolve()
        if p.is_dir():
            return p

    h = Path(home).expanduser().resolve() if home else Path.home().resolve()

    cfg_file = h / ".config/mimir/config.toml"
    if cfg_file.is_file():
        try:
            with open(cfg_file, "rb") as f:
                cfg = tomllib.load(f)
            v = cfg.get("skills", {}).get("vault")
            if v:
                p = Path(v).expanduser().resolve()
                if p.is_dir():
                    return p
        except Exception:
            pass

    # Standard candidate directories (Aether/agentic is canonical per suite topology)
    candidates = [
        h / "Projects/Aether/agentic",
        h / ".agentic/catalog",
        h / ".ai-armory/library",
        h / "Projects/AI_Agentic",
    ]
    for c in candidates:
        if c.is_dir() and ((c / "catalog").is_dir() or (c / "rip-it-apart-family").is_dir()):
            return c

    return None


def parse_skill_meta(skill_dir: Path) -> dict:
    """Parse name and description from SKILL.md frontmatter."""
    skill_file = skill_dir / "SKILL.md"
    name = skill_dir.name
    desc = ""
    if skill_file.is_file():
        try:
            lines = skill_file.read_text(encoding="utf-8", errors="replace").splitlines()
            if lines and lines[0].strip() == "---":
                for line in lines[1:]:
                    if line.strip() == "---":
                        break
                    if line.startswith("name:"):
                        name = line.split(":", 1)[1].strip().strip('"\'')
                    elif line.startswith("description:"):
                        desc = line.split(":", 1)[1].strip().strip('"\'')
        except Exception:
            pass
    return {
        "name": name,
        "dir_name": skill_dir.name,
        "description": desc,
        "path": str(skill_dir),
    }


class CatalogError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


class CatalogManager:
    def __init__(self, home: Path | None = None, vault_path: Path | str | None = None):
        self.home = Path(home).expanduser().resolve() if home else Path.home().resolve()
        self.vault_path = find_vault_path(vault_path, self.home)

    def targets(self) -> dict[str, Path]:
        """Resolve destination directory paths for each agent runtime."""
        return {k: self.home / v for k, v in DEFAULT_TARGETS.items()}

    def get_sets(self) -> dict[str, dict]:
        """Discover all topic skill sets in catalog/."""
        sets = {}
        if not self.vault_path:
            return sets
        cat_dir = self.vault_path / "catalog"
        if not cat_dir.is_dir():
            return sets

        for topic_dir in sorted(cat_dir.iterdir()):
            if not topic_dir.is_dir():
                continue
            skills_dir = topic_dir / "skills"
            if not skills_dir.is_dir():
                continue
            skill_list = []
            for sdir in sorted(skills_dir.iterdir()):
                if sdir.is_dir() and (sdir / "SKILL.md").is_file():
                    skill_list.append(parse_skill_meta(sdir))
            if skill_list:
                sets[topic_dir.name] = {
                    "name": topic_dir.name,
                    "path": str(topic_dir),
                    "skills": skill_list,
                }
        return sets

    def get_set(self, topic: str) -> dict:
        """Get details for a single topic set."""
        sets = self.get_sets()
        if topic not in sets:
            raise CatalogError(f"Topic skill set '{topic}' not found in vault.", 404)
        return sets[topic]

    def get_rip_skills(self) -> dict[str, Path]:
        """Discover all skills in the rip-it-apart family."""
        skills = {}
        if not self.vault_path:
            return skills
        rip_root = self.vault_path / "rip-it-apart-family"
        if not rip_root.is_dir():
            return skills

        for sm in rip_root.glob("**/SKILL.md"):
            sdir = sm.parent
            skills[sdir.name] = sdir
        return skills

    def status(self) -> dict:
        """Compute live availability and deployment matrix across agent targets."""
        targets = self.targets()
        rip_skills = set(self.get_rip_skills().keys())
        total_rip = len(rip_skills)

        target_stats = {}
        for name, p in targets.items():
            if not p.is_dir():
                target_stats[name] = {"path": str(p), "exists": False, "total_skills": 0, "rip_count": 0, "rip_pct": 0.0}
                continue
            installed = {item.name for item in p.iterdir() if item.is_dir() or item.is_symlink()}
            rip_count = len(installed & rip_skills)
            pct = round((rip_count / total_rip) * 100, 1) if total_rip else 0.0
            target_stats[name] = {
                "path": str(p),
                "exists": True,
                "total_skills": len(installed),
                "rip_count": rip_count,
                "rip_pct": pct,
            }

        sets = self.get_sets()
        set_stats = {}
        total_catalog_skills = 0
        for topic, data in sets.items():
            skills = data["skills"]
            total_catalog_skills += len(skills)
            active_targets = []
            target_counts = {}
            for t_name, t_path in targets.items():
                if not t_path.is_dir():
                    target_counts[t_name] = 0
                    continue
                cnt = sum(1 for s in skills if (t_path / s["dir_name"]).exists() or (t_path / s["name"]).exists())
                target_counts[t_name] = cnt
                if cnt == len(skills):
                    active_targets.append(t_name)

            if len(active_targets) == len(targets):
                set_status = "active"
            elif any(cnt > 0 for cnt in target_counts.values()):
                set_status = "partial"
            else:
                set_status = "inactive"

            set_stats[topic] = {
                "name": topic,
                "total_skills": len(skills),
                "counts": target_counts,
                "active_targets": active_targets,
                "status": set_status,
            }

        return {
            "vault": str(self.vault_path) if self.vault_path else None,
            "targets": target_stats,
            "total_sets": len(sets),
            "total_catalog_skills": total_catalog_skills,
            "total_rip_skills": total_rip,
            "sets": set_stats,
        }

    # ---------------------------------------------------------------- enable set
    def preview_enable_set(self, topic: str, target_names: list[str] | None = None) -> dict:
        """Dry-run preview of enabling a topic skill set across targets."""
        topic_data = self.get_set(topic)
        skills = topic_data["skills"]
        all_targets = self.targets()
        sel_targets = [t for t in (target_names or ["agy", "codex"]) if t in all_targets]

        to_create = []
        already_exists = []
        conflicts = []

        for t_name in sel_targets:
            t_path = all_targets[t_name]
            for s in skills:
                src = Path(s["path"])
                dest = t_path / s["dir_name"]
                if dest.is_symlink():
                    try:
                        if dest.resolve() == src.resolve():
                            already_exists.append({"target": t_name, "name": s["dir_name"], "path": str(dest)})
                            continue
                    except Exception:
                        pass
                    conflicts.append({"target": t_name, "name": s["dir_name"], "path": str(dest), "reason": "Symlink points elsewhere"})
                elif dest.exists():
                    conflicts.append({"target": t_name, "name": s["dir_name"], "path": str(dest), "reason": "Existing file or non-symlink directory"})
                else:
                    to_create.append({"target": t_name, "name": s["dir_name"], "link_path": str(dest), "source_path": str(src)})

        diff_lines = ["--- /dev/null", f"+++ {topic} (symlinks to create)"]
        for c in to_create:
            diff_lines.append(f"+ [{c['target']}] {c['name']} -> {c['link_path']}")
        diff = "\n".join(diff_lines) if to_create else ""

        return {
            "topic": topic,
            "changed": len(to_create) > 0,
            "to_create": to_create,
            "already_exists": already_exists,
            "conflicts": conflicts,
            "diff": diff,
            "summary": f"Enable {topic}: {len(to_create)} symlinks to create, {len(already_exists)} already active, {len(conflicts)} conflicts.",
        }

    def apply_enable_set(self, topic: str, target_names: list[str] | None = None, store: Store | None = None) -> dict:
        """Apply creation of topic set symlinks with journal logging."""
        plan = self.preview_enable_set(topic, target_names)
        created = 0
        for item in plan["to_create"]:
            lp = Path(item["link_path"])
            sp = Path(item["source_path"])
            lp.parent.mkdir(parents=True, exist_ok=True)
            lp.symlink_to(sp)
            created += 1

        if store and hasattr(store, "_log"):
            store._log({
                "op": "catalog_enable",
                "topic": topic,
                "targets": target_names or ["agy", "codex"],
                "created": created,
                "diff_lines": created,
            })

        return {
            "topic": topic,
            "created": created,
            "summary": f"Enabled {topic}: created {created} symlinks.",
        }

    # ---------------------------------------------------------------- disable set
    def preview_disable_set(self, topic: str, target_names: list[str] | None = None) -> dict:
        """Dry-run preview of disabling a topic skill set (safety filtered to catalog source)."""
        topic_data = self.get_set(topic)
        skills = topic_data["skills"]
        all_targets = self.targets()
        sel_targets = [t for t in (target_names or ["agy", "codex"]) if t in all_targets]
        target_dir = (Path(topic_data["path"]) / "skills").resolve()

        to_remove = []
        for t_name in sel_targets:
            t_path = all_targets[t_name]
            if not t_path.is_dir():
                continue
            for s in skills:
                dest = t_path / s["dir_name"]
                if dest.is_symlink():
                    try:
                        # Safety check: ONLY remove if it resolves inside the catalog topic skills directory
                        if dest.resolve().parent == target_dir or dest.resolve() == Path(s["path"]).resolve():
                            to_remove.append({"target": t_name, "name": s["dir_name"], "path": str(dest)})
                    except Exception:
                        pass

        diff_lines = [f"--- {topic} (symlinks to remove)", "+++ /dev/null"]
        for r in to_remove:
            diff_lines.append(f"- [{r['target']}] {r['name']} -> {r['path']}")
        diff = "\n".join(diff_lines) if to_remove else ""

        return {
            "topic": topic,
            "changed": len(to_remove) > 0,
            "to_remove": to_remove,
            "diff": diff,
            "summary": f"Disable {topic}: {len(to_remove)} symlinks to remove.",
        }

    def apply_disable_set(self, topic: str, target_names: list[str] | None = None, store: Store | None = None) -> dict:
        """Apply removal of topic set symlinks with journal logging."""
        plan = self.preview_disable_set(topic, target_names)
        removed = 0
        for item in plan["to_remove"]:
            p = Path(item["path"])
            if p.is_symlink():
                p.unlink()
                removed += 1

        if store and hasattr(store, "_log"):
            store._log({
                "op": "catalog_disable",
                "topic": topic,
                "targets": target_names or ["agy", "codex"],
                "removed": removed,
                "diff_lines": -removed,
            })

        return {
            "topic": topic,
            "removed": removed,
            "summary": f"Disabled {topic}: removed {removed} symlinks.",
        }

    # ---------------------------------------------------------------- rip sync
    def preview_sync_rip(self, target_names: list[str] | None = None) -> dict:
        """Dry-run preview of deploying rip-it-apart family skills across runtimes."""
        rip_skills = self.get_rip_skills()
        all_targets = self.targets()
        sel_targets = [t for t in (target_names or list(all_targets.keys())) if t in all_targets]

        to_create = []
        already_exists = []
        for t_name in sel_targets:
            t_path = all_targets[t_name]
            for name, sdir in sorted(rip_skills.items()):
                dest = t_path / name
                if dest.is_symlink():
                    try:
                        if dest.resolve() == sdir.resolve():
                            already_exists.append({"target": t_name, "name": name})
                            continue
                    except Exception:
                        pass
                elif dest.exists():
                    already_exists.append({"target": t_name, "name": name})
                    continue
                to_create.append({"target": t_name, "name": name, "link_path": str(dest), "source_path": str(sdir)})

        diff_lines = ["--- /dev/null", "+++ rip-it-apart-family (symlinks to deploy)"]
        for c in to_create:
            diff_lines.append(f"+ [{c['target']}] {c['name']} -> {c['link_path']}")
        diff = "\n".join(diff_lines) if to_create else ""

        return {
            "changed": len(to_create) > 0,
            "to_create": to_create,
            "already_exists": already_exists,
            "diff": diff,
            "summary": f"Sync rip-family: {len(to_create)} symlinks to deploy across {len(sel_targets)} targets ({len(already_exists)} already deployed).",
        }

    def apply_sync_rip(self, target_names: list[str] | None = None, store: Store | None = None) -> dict:
        """Apply deployment of rip-it-apart family skills with journal logging."""
        plan = self.preview_sync_rip(target_names)
        created = 0
        for item in plan["to_create"]:
            lp = Path(item["link_path"])
            sp = Path(item["source_path"])
            lp.parent.mkdir(parents=True, exist_ok=True)
            if lp.is_symlink():
                lp.unlink()
            lp.symlink_to(sp)
            created += 1

        if store and hasattr(store, "_log"):
            store._log({
                "op": "sync_rip",
                "targets": target_names or list(self.targets().keys()),
                "created": created,
                "diff_lines": created,
            })

        return {
            "created": created,
            "summary": f"Synced rip-family: created {created} symlinks.",
        }
