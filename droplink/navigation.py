"""Local project navigation; filtering never changes synchronization scope."""
import ntpath
import os
import re


def project_year(project):
    path = project.get("local_root_path", "")
    parent = ntpath.basename(ntpath.dirname(path.rstrip("/\\")))
    return parent if re.fullmatch(r"20\d{2}", parent) else "Без года"


def local_roots(settings, projects=None):
    candidates = [settings.get("base_local_dir", ""), *settings.get("local_roots", [])]
    candidates += [ntpath.dirname(p.get("local_root_path", "")) for p in (projects or {}).values()]
    result, seen = [], set()
    for path in candidates:
        key = ntpath.normcase(ntpath.normpath(path)) if path else ""
        if key and key not in seen:
            result.append(path)
            seen.add(key)
    return result


def matching_local_projects(roots, number, clean_name):
    matches = []
    for root in roots:
        if not os.path.isdir(root):
            raise ValueError(f"Локальный корень недоступен: {root}. Проверьте настройки перед добавлением проекта.")
        with os.scandir(root) as entries:
            for entry in entries:
                prefix = re.match(r"^\d+", entry.name)
                same_number = prefix and prefix.group() == number
                if entry.is_dir() and (same_number or entry.name.casefold() == clean_name.casefold()):
                    matches.append(entry.path)
    return sorted(set(matches))


def active_project_names(config):
    return [name for name, project in config["projects"].items() if project.get("active", True)]
