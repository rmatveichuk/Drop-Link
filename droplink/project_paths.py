"""Local project naming and ignored files."""

import re


def is_ignored_file(filename: str) -> bool:
    """Проверяет, является ли файл временным или служебным, который не нужно синхронизировать."""
    name_lower = filename.lower()
    if name_lower.startswith('.droplink-') and name_lower.endswith('.part'):
        return True
    # Временные файлы AutoCAD lock
    if name_lower.endswith(('.dwl', '.dwl2')):
        return True
    # Временные файлы MS Office
    if name_lower.startswith('~$'):
        return True
    # Системные файлы
    if name_lower in ('thumbs.db', '.ds_store', 'desktop.ini'):
        return True
    return False

def clean_win_filename(name: str) -> str:
    """Очищает строку от символов, запрещенных в Windows для имен папок."""
    # Заменяем слэши на дефисы
    name = re.sub(r'[\\/]', '-', name)
    # Удаляем двоеточия, кавычки и прочее
    name = re.sub(r'[:*?"<>|]', '', name)
    return name.strip().strip('.')

def parse_multi_project_folder(folder_name: str) -> tuple[str, str]:
    """
    Разбирает имя папки (например, "30002 & 46/59 & 6/214 - Courtyard, Demo City")
    и возвращает:
      - Номер проекта (самое большое число среди связанных)
      - Очищенное имя папки для локального диска (номер + описание)
    """
    if '-' not in folder_name:
        clean_name = clean_win_filename(folder_name)
        # Ищем цифры в начале
        match = re.match(r'^(\d+)', clean_name)
        project_num = match.group(1) if match else clean_name
        return project_num, clean_name
        
    parts = folder_name.split('-', 1)
    numbers_part = parts[0].strip()
    description_part = parts[1].strip()
    
    # Извлекаем все группы цифр
    digit_groups = re.findall(r'\d+', numbers_part)
    if not digit_groups:
        clean_name = clean_win_filename(folder_name)
        return clean_name, clean_name
        
    # Ищем базовое 5-значное число
    base_num = None
    for group in digit_groups:
        if len(group) == 5:
            base_num = group
            break
            
    if not base_num:
        base_num = digit_groups[0].zfill(5)
        
    reconstructed_numbers = []
    
    for group in digit_groups:
        group_len = len(group)
        if group_len == 5:
            reconstructed_numbers.append(int(group))
        elif group_len == 3:
            reconstructed_numbers.append(int(base_num[:2] + group))
        elif group_len == 2:
            reconstructed_numbers.append(int(base_num[:3] + group))
        elif group_len == 1:
            reconstructed_numbers.append(int(base_num[:3] + "0" + group))
        elif group_len == 4:
            reconstructed_numbers.append(int(base_num[:1] + group))
            
    largest_num = max(reconstructed_numbers)
    # Название папки на ПК: самое большое число + описание
    clean_desc = clean_win_filename(description_part)
    new_folder_name = f"{largest_num} - {clean_desc}"
    return str(largest_num), clean_win_filename(new_folder_name)
