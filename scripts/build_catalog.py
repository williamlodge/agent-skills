#!/usr/bin/env python3
"""Build the README catalog, machine manifest, and public browsing page."""

from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote
import html
import json
import yaml

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO / "all-skills"
DOCS = REPO / "docs"
INVENTORY = REPO / "inventory"
REPO_URL = "https://github.com/williamlodge/agent-skills"
RAW_URL = "https://raw.githubusercontent.com/williamlodge/agent-skills/main"
PLATFORMS = ("shared-agents", "claude", "kimi")
LABELS = {"shared-agents": "Shared", "claude": "Claude", "kimi": "Kimi"}


def read_skill(path: Path) -> dict:
    relative = path.relative_to(ROOT)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    metadata = {}
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            try:
                metadata = yaml.safe_load(parts[1]) or {}
            except yaml.YAMLError:
                metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}
    return {
        "name": str(metadata.get("name") or relative.parts[-2]).strip(),
        "description": " ".join(str(metadata.get("description") or "No description provided.").split()),
        "platform": relative.parts[0],
        "path": relative.parent.as_posix(),
        "skill_md": relative.as_posix(),
    }


def clean_description(value: str) -> str:
    return html.escape(value, quote=False).replace("|", "\\|")


def link(path: str) -> str:
    return quote(path, safe="/")


def platform_rank(platform: str) -> int:
    return PLATFORMS.index(platform) if platform in PLATFORMS else len(PLATFORMS)


def test_key(entry: dict) -> tuple:
    return (entry.get("group"), entry.get("skill"))


def build_inventory() -> dict | None:
    """Render inventory/README.md from discovery files and the test log.

    Discovery and testing stay separate: a skill counts as tested only when
    tests.json holds an entry for its group and name.
    """
    discovered = sorted((INVENTORY / "discovered").glob("*.json")) if INVENTORY.is_dir() else []
    if not discovered:
        return None
    tests_path = INVENTORY / "tests.json"
    tests = json.loads(tests_path.read_text(encoding="utf-8")).get("tests", []) if tests_path.exists() else []
    tested = defaultdict(list)
    for entry in tests:
        tested[test_key(entry)].append(entry)

    sections, sources, total = [], [], 0
    for path in discovered:
        data = json.loads(path.read_text(encoding="utf-8"))
        agent = data.get("agent", path.stem)
        for group in data["groups"]:
            skills = group["skills"]
            total += len(skills)
            sources.append({
                "agent": agent,
                "id": group["id"],
                "name": group["name"],
                "kind": group["kind"],
                "location": group["location"],
                "version": group.get("version") or "unknown",
                "enabled": group.get("enabled") or "unknown",
                "skill_count": len(skills),
            })
            source = group.get("source_url")
            facts = [
                f"- **Status:** {group['status']} ({agent}, {group['discovered_on']})",
                f"- **Location type:** {group['location']}",
                f"- **Publisher:** {group.get('publisher') or 'unknown'}",
                f"- **Source:** {f'<{source}>' if source else 'unknown'}",
                f"- **Version:** {group.get('version') or 'unknown'}",
                f"- **Enabled:** {group.get('enabled') or 'unknown'}",
                f"- **License:** {group.get('license') or 'unknown'}",
            ]
            for extra, label in (("catalog_revision", "Catalog revision"), ("git_commit", "Git commit"), ("marketplace", "Marketplace")):
                if group.get(extra):
                    facts.append(f"- **{label}:** {group[extra]}")
            rows = ["| Skill | Tested |", "|---|---|"]
            for skill in skills:
                runs = tested.get((group["id"], skill), [])
                status = "; ".join(
                    f"{r.get('result', 'unknown')} on {r.get('agent', '?')} / {r.get('model', '?')} ({r.get('date', '?')})" for r in runs
                ) or "unknown"
                rows.append(f"| {clean_description(skill)} | {clean_description(status)} |")
            sections.append(
                f"### {group['name']}\n\n<a id=\"{group['id']}\"></a>\n\n" + "\n".join(facts)
                + f"\n\n<details><summary>{len(skills)} skills</summary>\n\n" + "\n".join(rows) + "\n\n</details>"
            )

    toc = ["| Source | Location type | Version | Enabled | Skills |", "|---|---|---|---|---|"]
    for s in sources:
        toc.append(
            f"| [{clean_description(s['name'])}](#{s['id']}) | {s['location']} | {clean_description(s['version'])} "
            f"| {clean_description(s['enabled'])} | {s['skill_count']} |"
        )
    tested_count = sum(1 for key in tested)
    stats = (
        f"**{total} skills found in {len(sources)} sources · {tested_count} with a recorded test.**"
    )
    page = (INVENTORY / "README.template.md").read_text(encoding="utf-8")
    page = page.replace("{{INVENTORY_STATS}}", stats).replace(
        "{{INVENTORY}}", "## Sources\n\n" + "\n".join(toc) + "\n\n## Skills by source\n\n" + "\n\n".join(sections)
    )
    (INVENTORY / "README.md").write_text(page, encoding="utf-8")
    print(f"Inventoried {total} found skills across {len(sources)} sources; {tested_count} tested.")
    return {"found_skills": total, "tested_skills": tested_count, "sources": sources}


def main() -> None:
    inventory = build_inventory()
    if not ROOT.is_dir():
        if inventory is not None:
            print("No all-skills directory yet; skipped the library catalog.")
            return
        raise SystemExit("No all-skills directory found; import an archive first.")

    copies = [read_skill(path) for path in ROOT.rglob("SKILL.md")]
    if not copies:
        raise SystemExit("No SKILL.md files found.")

    grouped = defaultdict(list)
    for copy in copies:
        grouped[copy["name"]].append(copy)

    def rank(copy: dict) -> tuple:
        return (
            "/synced/" in f"/{copy['path']}/",
            platform_rank(copy["platform"]),
            copy["path"].count("/"),
            copy["path"],
        )

    skills = []
    table = ["| Skill | Description | Available for |", "|---|---|---|"]
    for name in sorted(grouped, key=str.casefold):
        entries = sorted(grouped[name], key=rank)
        primary = entries[0]
        platforms = sorted({entry["platform"] for entry in entries}, key=platform_rank)
        manifest_copies = []
        for entry in sorted(entries, key=lambda item: (platform_rank(item["platform"]), item["path"])):
            manifest_copies.append({
                "platform": entry["platform"],
                "path": entry["path"],
                "skill_md": entry["skill_md"],
                "raw_url": f"{RAW_URL}/all-skills/{link(entry['skill_md'])}",
            })
        folder_url = f"{REPO_URL}/tree/main/all-skills/{link(primary['path'])}"
        skills.append({
            "name": name,
            "description": primary["description"],
            "platforms": platforms,
            "primary_path": primary["path"],
            "primary_skill_md": primary["skill_md"],
            "primary_raw_url": f"{RAW_URL}/all-skills/{link(primary['skill_md'])}",
            "folder_url": folder_url,
            "copies": manifest_copies,
        })
        platform_text = ", ".join(LABELS.get(item, item) for item in platforms)
        table.append(f"| [{name}]({folder_url}) | {clean_description(primary['description'])} | {platform_text} |")

    all_files = [path for path in ROOT.rglob("*") if path.is_file()]
    size_mb = sum(path.stat().st_size for path in all_files) / 1_000_000
    counts = Counter(copy["platform"] for copy in copies)
    stats = (
        f"**{len(skills)} unique skills · {len(copies)} platform copies · "
        f"{len(all_files):,} files · {size_mb:.1f} MB unpacked**\n\n"
        f"Shared agents: {counts['shared-agents']} copies · "
        f"Claude: {counts['claude']} copies · Kimi: {counts['kimi']} copies."
    )

    template = (REPO / "README.template.md").read_text(encoding="utf-8")
    readme = template.replace("{{STATS}}", stats).replace("{{CATALOG}}", "\n".join(table))
    (REPO / "README.md").write_text(readme, encoding="utf-8")
    manifest = {
        "version": 1,
        "repository": REPO_URL,
        "default_branch": "main",
        "skill_count": len(skills),
        "copy_count": len(copies),
        "file_count": len(all_files),
        "skills": skills,
    }
    if inventory is not None:
        manifest["inventory"] = inventory
    (REPO / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    page_template = (DOCS / "catalog.template.html").read_text(encoding="utf-8")
    browser_data = json.dumps(skills, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    replacements = {
        "{{SKILLS_JSON}}": browser_data,
        "{{SKILL_COUNT}}": str(len(skills)),
        "{{COPY_COUNT}}": str(len(copies)),
        "{{FILE_COUNT}}": f"{len(all_files):,}",
        "{{SIZE_MB}}": f"{size_mb:.1f}",
    }
    page = page_template
    for marker, value in replacements.items():
        page = page.replace(marker, value)
    (DOCS / "index.html").write_text(page, encoding="utf-8")
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")
    print(f"Cataloged {len(skills)} unique skills across {len(copies)} platform copies.")


if __name__ == "__main__":
    main()
