#!/usr/bin/env python3
"""Empaquette les skills en archives ZIP importables dans Claude Desktop.

Claude Desktop importe les skills sous forme d'archive contenant un `SKILL.md`
à sa racine (Réglages → Capacités → Skills).

Usage :
    python mcp_server/scripts/package_skills.py
    python mcp_server/scripts/package_skills.py --output ~/Desktop
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "dist" / "skills"

FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)


def validate(skill_md: Path) -> tuple[str, str]:
    """Vérifie qu'un SKILL.md porte bien un frontmatter `name` et `description`."""
    content = skill_md.read_text(encoding="utf-8")
    match = FRONTMATTER.match(content)
    if match is None:
        raise ValueError(f"{skill_md} : frontmatter YAML absent")

    header = match.group(1)
    name = re.search(r"^name:\s*(.+)$", header, re.MULTILINE)
    description = re.search(r"^description:\s*(.+)$", header, re.MULTILINE | re.DOTALL)
    if name is None:
        raise ValueError(f"{skill_md} : champ `name` absent du frontmatter")
    if description is None:
        raise ValueError(f"{skill_md} : champ `description` absent du frontmatter")

    declared = name.group(1).strip()
    if declared != skill_md.parent.name:
        raise ValueError(
            f"{skill_md} : `name: {declared}` ne correspond pas au dossier "
            f"`{skill_md.parent.name}`"
        )
    # Le frontmatter utilise un scalaire replié (`description: >-`) : on retire le
    # marqueur YAML pour n'afficher que le texte.
    texte = " ".join(description.group(1).split()).removeprefix(">-").strip()
    return declared, texte[:110]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    skills = sorted(path for path in SKILLS_DIR.iterdir() if path.is_dir())
    if not skills:
        print(f"Aucune skill trouvée dans {SKILLS_DIR}", file=sys.stderr)
        return 1

    for skill in skills:
        skill_md = skill / "SKILL.md"
        if not skill_md.exists():
            print(f"{skill.name} : SKILL.md manquant, ignoré", file=sys.stderr)
            return 1
        name, description = validate(skill_md)

        archive = args.output / f"{name}.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED) as bundle:
            for file in sorted(skill.rglob("*")):
                if file.is_file():
                    bundle.write(file, file.relative_to(skill))
        size_ko = archive.stat().st_size / 1024
        print(f"{archive.name} ({size_ko:.1f} Ko) — {description}…")

    print(
        f"\n{len(skills)} skill(s) empaquetée(s) dans {args.output}.\n"
        "Import dans Claude Desktop : Réglages → Capacités → Skills → importer "
        "chaque archive."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
