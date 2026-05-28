# Публикация на GitHub

Репозиторий **только** `mcp-quik/` (Aphina в GitHub не выкладывается).

## 1. Подготовка (уже в репозитории)

- [x] `pyproject.toml`, `src/mcp_quik/`, `LICENSE` (MIT)
- [x] `.gitignore` (venv, `__pycache__`, `scripts/_*.log`)
- [x] `README.md`, `examples/cursor-mcp.json`
- [x] Без захардкоженных кодов клиента/счёта в коде

Перед push замените в `pyproject.toml` блок `[project.urls]` на ваш GitHub username/org.

## 2. Первый коммит (из каталога mcp-quik)

```powershell
cd d:\Projects\Aphina\mcp-quik
git init
git add .gitignore LICENSE README.md PUBLISH.md pyproject.toml src scripts examples
git status
git commit -m "Initial release: MCP server for QUIK via QUIKSharp"
```

Не добавляйте `src/mcp_quik.egg-info/` и `scripts/_*` — они в `.gitignore`.

## 3. Репозиторий на GitHub

В браузере: **New repository** → имя `mcp-quik` → **без** README/license (уже есть локально).

Или через CLI (нужен `gh auth login`):

```powershell
gh repo create mcp-quik --public --source=. --remote=origin --push
```

Вручную:

```powershell
git remote add origin https://github.com/SergeyGvozdev/mcp-quik.git
git branch -M main
git push -u origin main
```

## 4. Локальная копия в Aphina

После публикации можно держать код в Aphina как **git submodule** или периодически копировать изменения:

```powershell
# вариант: submodule в Aphina (если позже инициализируете git только для связки)
cd d:\Projects\Aphina
git submodule add https://github.com/SergeyGvozdev/mcp-quik.git mcp-quik
```

Либо оставить папку `mcp-quik` как есть и пушить изменения только из неё (`cd mcp-quik` → commit → push).

## 5. Cursor в Aphina

В `.cursor/mcp.json` проекта Aphina укажите **ваши** `QUIK_*` в `env` (файл не коммитить в публичный mcp-quik, если там секреты — держите env только локально).

## 6. Опционально

- **Release** `v0.1.0` на GitHub
- **PyPI**: `pip install build twine` → `python -m build` → upload
- **CI**: GitHub Action `pip install -e .` + import smoke test
