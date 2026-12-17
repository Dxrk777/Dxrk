## Qué cambia

<!-- Descripción breve del cambio y por qué. -->

## Tipo de cambio

- [ ] feat (nueva funcionalidad)
- [ ] fix (corrección de bug)
- [ ] refactor (sin cambio de comportamiento)
- [ ] docs (documentación)
- [ ] test (tests)
- [ ] ci (pipelines)
- [ ] chore (mantenimiento)

## Verificaciones

- [ ] `uvx ruff==0.16.4 check dxrk tests scripts` y `uvx ruff==0.16.4 format --check dxrk tests scripts` pasan
- [ ] `uv run mypy dxrk scripts` pasa
- [ ] `uv run python -m pytest -q` pasa (con los tests nuevos si corresponde)
- [ ] `uv audit` sin vulnerabilidades nuevas
- [ ] `uv run zensical build --strict` pasa
- [ ] Tests para cambios de comportamiento agregados

## Cómo se probó

<!-- Comandos y pasos manuales si aplican. -->

## Links

Closes #<!-- issue si aplica -->
