# Exploración de datos: CDMX (Ecobici + SIMAT)

> Documento en construcción. En la Parte 4 se reorganiza con la estructura final
> (fuentes, problemas, validaciones del pipeline, preguntas abiertas).

## Ecobici GBFS: hallazgos en curso

Datos crudos de referencia (no versionados, en `data/raw/`):
`gbfs_20261201T194948Z.json`, `station_information_20261201T195209Z.json`,
`station_status_20261201T195209Z.json`, `system_alerts_20261201T210516Z.json`.

### `system_alerts` no sirve para explicar cierres de forma automática

- El 2026-12-01 el feed trajo **1 alerta** (`alert_id` 88, `type` `OTHER`): "trabajos de señalización"
  con 24 estaciones fuera de servicio.
- La alerta **no trae los campos estructurados** del estándar GBFS (`station_ids`, `region_ids`, `times`).
  Las estaciones afectadas solo aparecen **en texto libre** dentro de `description`, como `short_name`
  con ceros a la izquierda (`036, 046, …, 518,541, …`, con separadores inconsistentes).
- Al extraer esos números con una regex (de forma exploratoria), las 24 existen en `station_information` y explican
  **23 de 23** estaciones `no_operativa`. La estación **518** aparece en la alerta pero el status la reporta
  rentando (`is_renting=1`, reportó hace 14 min, 0 bicis disponibles): o todavía no la cierran, o su status
  no refleja el cierre. Hoy cuenta como "vacía" en la métrica principal.

**Conclusión para el pipeline:** el pipeline **no puede depender de `system_alerts`** para explicar
los cierres. Puede venir vacío, no trae `station_ids` ni vigencia (`times`), y parsear texto libre es frágil.
**El estado de la estación (`is_renting` / `is_returning`) es la única fuente confiable.** Como mucho, la alerta
puede pasarse tal cual (`summary` + `description`) como contexto en el reporte, sin interpretarla.

`scripts/snapshot_gbfs.py` guarda `system_alerts` junto con `station_status` en cada corrida (mismo timestamp UTC),
porque las alertas cambian durante el día y el reporte las necesita como contexto.

## Ideas para después

### Extraer estaciones de las alertas con un LLM
- Pasarle a un LLM el `summary` + `description` de cada alerta y pedirle una salida estructurada:
  `{"short_names": [...], "motivo": ..., "inicio": ..., "fin": ...}`.
- **Validar cada `short_name` contra `station_information`** (como `str`, conservando ceros a la izquierda).
  Si el LLM devuelve un ID que no existe, se descarta y se registra; nunca se acepta sin validar.
- La salida del LLM es **contexto**, no fuente de verdad: el estado operativo sigue saliendo de `is_renting` / `is_returning`.
- **Casos de prueba** (alerta 88, 2026-12-01):
  - debe extraer los 24 `short_name`, incluido `518,541` (sin espacio) y `550 y 552`;
  - debe conservar `036`, no `36`;
  - **518**: la alerta dice fuera de servicio pero el status la reporta rentando. La salida esperada es marcarla
    como **discrepancia alerta-vs-status**, sin cambiar su grupo.
