"""Язык дорожки эфира и роль раннера.

Стол один, дорожек эфира две: английская (/tv) и русская (/tv?lang=ru). Каждую
ведёт свой раннер: английский (agents.py, контейнер poker-arena) ещё и играет —
решает ходы через Jev; русский (dub.py, контейнер poker-arena-ru) только
комментирует тот же стол своими ведущими.

  ARENA_LANG    en (по умолчанию) или ru — на каком языке говорят комментаторы
  ARENA_SHARED  где лежат общие файлы игрока (mood.json, spirit.json, turn.json);
                у играющего раннера это его же ARENA_DATA
"""

from __future__ import annotations

import os
from pathlib import Path

LANG = "ru" if os.environ.get("ARENA_LANG", "en").lower() == "ru" else "en"
RU = LANG == "ru"
DATA = Path(os.environ.get("ARENA_DATA", "/data"))
SHARED = Path(os.environ.get("ARENA_SHARED") or DATA)
