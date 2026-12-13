# Agentes soportados

Dxrk configura y orquesta los siguientes 14 agentes de IA:

| Agente | ID |
| --- | --- |
| Claude Code | `claude-code` |
| OpenCode | `opencode` |
| Kilo Code | `kilocode` |
| Gemini CLI | `gemini-cli` |
| Cursor | `cursor` |
| VS Code Copilot | `vscode-copilot` |
| Codex | `codex` |
| Windsurf | `windsurf` |
| Antigravity | `antigravity` |
| Kimi Code | `kimi` |
| Kiro IDE | `kiro-ide` |
| Qwen Code | `qwen-code` |
| Pi | `pi` |
| OpenClaw | `openclaw` |

## Presets

Al instalar (`dxrk-py install --agent <id> --preset <preset>`) se aplican
configuraciones por agente, por ejemplo `full-dxrk` para una integración
completa con el ecosistema (skills, hooks, MCP, memoria).

## OpenCode V2: permisos y policies

Dxrk escribe las reglas de OpenCode V2 en `~/.config/opencode/opencode.json`.
El archivo `~/.config/opencode/opencode.jsonc` es del usuario y se carga
después, así que sus reglas de permisos pueden tener prioridad: la última regla
que coincide gana.

Para cerrar esa prioridad, Dxrk agrega cuatro **policies** duras que deniegan
la lectura de secretos y credenciales:

- `read:**/secrets/**`
- `read:**/credentials.json`
- `read:secrets/**`
- `read:credentials.json`

Las policies se evalúan después de los permisos y de las aprobaciones
guardadas, por lo que un `read *: allow` posterior en `opencode.jsonc` no las
puede anular.

> **Requisito:** OpenCode **2.5.1 o superior**. Las versiones anteriores ignoran
> las policies `tool.use` en silencio. `dxrk install` y `dxrk sync` abortan si
> detectan una versión anterior, para no escribir reglas que el runtime ignora.
> `dxrk doctor` también reporta la versión detectada.

Verificación:

```sh
opencode api get /api/config
```

El documento de `opencode.json` debe mostrar 14 permisos y 4 policies. El
desinstalador elimina solo las entradas administradas por Dxrk y conserva las
reglas del usuario.
