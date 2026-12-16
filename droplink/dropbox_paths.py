"""Resolve existing Dropbox folders without creating duplicates."""

import dropbox
from dropbox.exceptions import ApiError


def get_dropbox_project_root(cloud_path: str, shared_folder: str) -> str:
    """Сохраняет родительский путь проекта из ссылки, включая общую папку."""
    parts = cloud_path.strip("/").split("/")
    if any(not part or part in (".", "..") or "\\" in part for part in parts):
        raise ValueError("Некорректный путь папки Dropbox.")

    shared_parts = shared_folder.strip("/").split("/") if shared_folder.strip("/") else []
    prefix_matches = shared_parts and (
        [part.lower() for part in parts[:len(shared_parts)]]
        == [part.lower() for part in shared_parts]
    )
    project_index = len(shared_parts) if prefix_matches else 0
    if project_index >= len(parts):
        raise ValueError("Ссылка ведёт на общую папку. Укажите папку проекта внутри неё.")
    if not prefix_matches and len(parts) > 1 and parts[1].lower() not in ("output", "project", "source"):
        raise ValueError(
            "Не удалось однозначно определить проект вне настроенной общей папки. "
            "Проверьте настройку общей папки и укажите ссылку на корень проекта."
        )
    return "/" + "/".join(parts[:project_index + 1])

def get_existing_dropbox_folder(dbx, path):
    """Только явный not_found означает отсутствие; остальные ошибки передаются выше."""
    try:
        metadata = dbx.files_get_metadata(path)
    except ApiError as error:
        if (isinstance(error.error, dropbox.files.GetMetadataError)
                and error.error.is_path() and error.error.get_path().is_not_found()):
            return None
        raise
    if not isinstance(metadata, dropbox.files.FolderMetadata):
        raise ValueError(f"В Dropbox путь '{path}' занят файлом, а не папкой.")
    return metadata

def ensure_dropbox_project_folders(dbx, project_root):
    """Проверяет всю структуру и создаёт только отсутствующие стандартные папки."""
    missing_paths = []
    for folder in ("Output", "Project", "Source"):
        path = f"{project_root}/{folder}"
        if get_existing_dropbox_folder(dbx, path) is None:
            missing_paths.append(path)

    created_paths = []
    for path in missing_paths:
        try:
            # При одновременном создании другим сотрудником не допускаем копию '(1)'.
            dbx.files_create_folder_v2(path, autorename=False)
            created_paths.append(path)
        except ApiError as error:
            if isinstance(error.error, dropbox.files.CreateFolderError) and error.error.is_path():
                path_error = error.error.get_path()
                if (path_error.is_conflict() and path_error.get_conflict().is_folder()
                        and get_existing_dropbox_folder(dbx, path) is not None):
                    continue
            raise
    return created_paths


def resolve_existing_project(dbx, cloud_root, shared_folder, *, allow_relative=False):
    """Read exact path first; a web-prefix alternative requires explicit UI confirmation."""
    metadata = get_existing_dropbox_folder(dbx, cloud_root)
    if metadata is not None or not allow_relative:
        return metadata, False
    prefix = '/' + shared_folder.strip('/') if shared_folder.strip('/') else ''
    if not prefix or not cloud_root.casefold().startswith(prefix.casefold() + '/'):
        return None, False
    relative = cloud_root[len(prefix):]
    # Only an exact project basename; never search unrelated folders by number.
    if not relative.strip('/') or '/' in relative.strip('/'):
        return None, False
    metadata = get_existing_dropbox_folder(dbx, relative)
    return metadata, metadata is not None
