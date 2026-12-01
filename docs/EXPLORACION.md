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

## Ecobici viajes históricos: hallazgos (Parte 2)

Fuente: `datahistorica/` (81 CSV, 5.07 GB, 81,857,024 filas, de 2020-01 a 2026-10; **falta 2025-04**).
Notebook: `notebooks/02_ecobici_historico.ipynb`. Los resúmenes derivados están en `data/raw/derivados/` (no versionados).

### Archivos y formato
- Todos están en UTF-8 sin BOM, separados por coma. El fin de línea es `\r\n` o `\n` según el archivo, y 4 archivos no terminan en salto de línea.
- Hay 5 convenciones de nombre: `YYYY-MM.csv`, `ecobici_YYYY_MM|mes.csv`, `datosabiertos_YYYY_mes.csv`,
  `datos_abiertos_YYYY_MM|mes[-1-1].csv` y `public_data_web_YYYY-MM[_2].csv`. Algunos usan meses en español.
- Hay **7 esquemas de encabezado** que se alternan sin orden (E1 → E5 → E1 → E5 → E7):
  - `Ciclo_EstacionArribo` sin guion bajo;
  - `"Fecha Arribo"` y `"Hora Arribo"` con espacio;
  - `CE_retiro` y `CE_arribo` en minúsculas (2022-09);
  - una columna extra `BikeID` (2020-08);
  - **2021-06 repite `Hora_Retiro` en la 9.ª columna**, que en realidad es la hora de arribo (corregida y validada: su mediana de duración es de 11 min, igual que sus vecinos).
- En 2024-08 todos los campos van entre comillas, y en 2026-06 en adelante (`public_data_web`) la edad viene como decimal (`26.0`).
- **2021-08 trae 11,084 filas totalmente vacías al final** (`,,,,,,,,`).
- **El mes del archivo es el mes de ARRIBO**: el 100 % de los arribos cae en el mes del archivo, pero hay retiros de hasta 2 años antes.

### Cambio de régimen (sep-2022)
| | hasta 2022-08 | 2022-09 | desde 2022-10 |
|---|---|---|---|
| ID de bici | ≤5 dígitos | mezcla | 7 dígitos |
| ID de estación | sin ceros a la izquierda (`52`) | mezcla | 3 dígitos (`052`) + fusionadas (`271-272`) |
| fecha | `dd/mm/aaaa` | 61 % en `dd/mm/aa` | `dd/mm/aaaa` |
| código de género faltante | vacío | — | `?` (desde 2023-03); aparece `O` (desde 2022-08) |

### Estaciones vs GBFS
- Normalización: los IDs numéricos llevan `zfill(3)`, siempre como `str`; las fusionadas se quedan igual.
- **Sistema nuevo: el 100 % de los viajes cruza.** Los IDs que no cruzan son operativos o inválidos: `1000` (bodega o taller, casi solo arribos), `Temporal 1–4` (2026), `CE-642`/`CE-622` (el nombre en lugar del ID), `NULL`, `Tag ID defectuosa`, `kiosco…` y `4422222`.
- **Sistema anterior: cruza el 93.1 % de los viajes, o el 98.6 % contando las fusionadas.** GBFS tiene 12 estaciones fusionadas, y sus componentes (`271`, `272`…) son los IDs viejos sin match. Quedan 27 IDs viejos sin explicación (`289`, `311`, `344`, `400`–`435`…), con el 1.3 % de los viajes.
- En el sistema anterior, el match es **de ID, no de ubicación**: sin coordenadas no se puede comprobar que el mismo número sea la misma esquina.

### Calidad
- **2021-03 a 2021-05 usan reloj de 12 h sin AM/PM** (las horas solo van de 1 a 12). De ahí vienen las 21,727 duraciones negativas (≈ −12 h). Las horas no tienen arreglo confiable; las fechas y las estaciones sí sirven.
- **2022-08 (la migración)**: 10,039 viajes de más de 24 h (2.8 % del mes), con retiros desde mayo. Parecen viajes abiertos que se cerraron al apagar el sistema.
- Duplicados exactos: 8 en total dentro de archivos y 0 entre meses vecinos.
- Mediana de duración: 12 min en ambos regímenes.
- Edad: 13,488 vacías o no numéricas (11,084 son las filas vacías de 2021-08) y 2,404 fuera de 16–90.

### Patrones (agregados)
- Promedio de viajes por día: ~11 mil (2020–2021) → 33 mil (2023) → **61 mil (2024, máximo)** → 55 mil (2025) → 51 mil (2026).
- Entre semana hay picos a las 8 h y a las 18 h; en fin de semana, uno solo a las 12–13 h. **Es igual en ambos regímenes.**
- La `271-272` (Jesús García – Carlos J. Meneses) es la estación con más uso y está desbalanceada: 1.06 M llegadas contra 0.66 M salidas.
- Demografía (solo agregados): ~68–72 % M, ~26–29 % F. Mediana de edad: 33 años (sistema anterior) y 32 (actual).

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
