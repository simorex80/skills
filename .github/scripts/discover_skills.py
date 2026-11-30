from pathlib import Path


def reject_link(path: Path) -> None:
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"Linked path is not a marketplace resource: {str(path)!r}")


def discover(root: Path) -> list[Path]:
    """Return the manifests of distributed skills, in path order."""
    skills = root / "skills"
    reject_link(skills)
    if not skills.is_dir():
        raise ValueError(f"Missing skill directory: {str(skills)!r}")

    discovered = []
    for candidate in sorted(skills.iterdir()):
        reject_link(candidate)
        if not candidate.is_dir():
            continue
        manifest = candidate / "SKILL.md"
        reject_link(manifest)
        if manifest.is_file():
            discovered.append(manifest)
        elif manifest.exists():
            raise ValueError(f"Not a skill manifest: {str(manifest)!r}")

    if not discovered:
        raise ValueError(f"No distributed skills found in {str(skills)!r}")
    return discovered
