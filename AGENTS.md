# AGENTS.md

Instrucciones para agentes de IA que trabajan en **Dxrk** (configurador/orquestador de ecosistemas para agentes de IA, Python 3.14+).

## Comandos

- Setup: `uv sync --all-extras --dev` (requiere Python 3.14+ y uv)
- Test SIEMPRE: `uv run python -m pytest -q` — **nunca `uv run pytest`** (resuelve a `/usr/bin/pytest` del sistema, que no ve `textual` ni el venv)
- Test con cobertura: `uv run python -m pytest -q --cov=dxrk --cov-report=term-missing --cov-fail-under=100`
- Lint: `uvx ruff==0.16.4 check dxrk tests scripts` y `uvx ruff==0.16.4 format --check dxrk tests scripts` (regla `--fix` también usada)
- Typecheck: `uv run mypy dxrk scripts` (excluye `tests/`)
- Audit de dependencias: `uv audit`
- Docs: `uv run zensical build --strict` (config `mkdocs.yml`; el deploy versionado sigue con `mkdocs` + `mike`)
- Release: tag `v*` desde `main` dispara changelog + GitHub release (sin PyPI; distribución vía git, ver `.github/workflows/publish.yml:26-29`) (no tocar workflows de release)

## Arquitectura

- Paquete raíz `dxrk/` (`dxrk/commands/*.py`, Python). Entry point CLI/TUI: `dxrk/__main__.py` (`main()`); console script publicado: `dxrk-py` (no `dxrk`).
- **Comandos CLI**: cada módulo en `dxrk/commands/*.py` expone `register_<name>_command(reg: Registry) -> None`; TODOS se registran en `dxrk/commands/__init__.py` (`register_all`). Al crear un comando hay que agregarlo ahí.
- `dxrk/commands/registry.py` define `Command`, `CommandContext` (out/err como `TextIO`, default `sys.stdout`/`sys.stderr`), `Registry` (`add_command`, `execute(argv, out, err)`), `go_quote`.
- Submódulos por dominio: `agents/`, `autonomy/`, `cli/`, `commands/`, `components/`, `config/`, `mcp/`, `rag/`, `scholar/`, `security/`, `tui/`, `utils/`.
- `utils/http/` es paquete (client, pool, transport, retry, context, errors, logging + subpaquetes `proxy/`, `tls/`), no el monolito histórico `utils/http.py`; `utils/image.py` (148 líneas, facade que re-exporta `image_cache.py`, `image_codec.py`, `image_detect.py`, `image_format.py`, `image_pdf.py`, `image_processor.py`, `image_transform.py`). `utils/` contiene helpers con sus propios tests (`tests/test_utils_*.py`).
- Config de usuario en `~/.config/dxrk/` (p.ej. `hooks.json`).

## Tests

- `pytest.ini_options` en `pyproject.toml`: `testpaths=["tests"]`, `pythonpath=["."]`, `asyncio_mode="auto"` (no hace falta `@pytest.mark.asyncio`).
- Tests por módulo espejo de `dxrk/`: `tests/test_<modulo>.py`, helpers en `tests/test_utils_*.py`. Fixture global `temp_dir` en `tests/conftest.py`.
- Tests de adapters usan markers (`.claude`, `.opencode`, etc.) definidos en `pyproject.toml`.
- Gate de cobertura: **100%** (`.github/workflows/ci.yml`, `CONTRIBUTING.md`). CI corre en ubuntu/macos/windows; tests POSIX-only se marcan `skipif(win32)`; el gate de coverage solo aplica en non-Windows.
- Gotchas httpx: `httpx.Timeout` no tiene atributo `.timeout` (usar `.connect`/`.read` o `isinstance`); `httpx.Headers` no tiene `.append` (construir con lista de pares).
- Tests de `dxrk/commands/session.py`: para simular errores de I/O monkeypatch `builtins.open` (no `dxrk.commands.session.open`) y `dxrk.commands.session.os.listdir` con `lambda *a: (_ for _ in ()).throw(OSError())`; los IDs en salida de list se truncan a 8 chars (`s.id[:8]`).

## Convenciones

- Commits: Conventional Commits (`feat:`/`fix:`/`docs:`/`refactor:`/`test:`/`ci:`/`chore:`), en inglés, chicos y atómicos. Si no hay user.name/email configurados: `git -c user.name='Dxrk System' -c user.email='dxrk@local' commit -m "..."`.
- Código: mypy estricto sin `Any` innecesarios (mypy excluye `tests/`), ruff `line-length=120`, select `E,F,I,UP`. Nombres descriptivos en inglés (excepto strings de UI).
- Idioma de respuestas y docs de proyecto: español.
- Cambios de API/CLI deben reflejarse en `docs/` (mkdocs + mkdocstrings).

## Referencias

- `CONTRIBUTING.md` — convenciones de contribución y flujo de PR a `main`.
- `README.md` — visión, instalación y uso.
- `.github/workflows/ci.yml` — los checks exactos que corren en CI (fuente de verdad: si pasa local con los comandos de arriba, pasa en CI).
