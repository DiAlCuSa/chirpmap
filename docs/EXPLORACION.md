# Exploración de datos: CDMX (Ecobici + SIMAT)

Exploración previa al pipeline del reporte diario de la CDMX. Hecha el **2026-12-01**.
Fuentes: Ecobici en tiempo real (GBFS), viajes históricos de Ecobici y calidad del aire del SIMAT.

| Notebook | Fuente |
|---|---|
| [`notebooks/01_ecobici_gbfs.ipynb`](../notebooks/01_ecobici_gbfs.ipynb) | Ecobici GBFS |
| [`notebooks/02_ecobici_historico.ipynb`](../notebooks/02_ecobici_historico.ipynb) | Viajes históricos (`datahistorica/`) |
| [`notebooks/03_simat.ipynb`](../notebooks/03_simat.ipynb) | SIMAT RAMA 2025 |

Qué hace cada notebook, cómo y qué produce: [`NOTEBOOKS.md`](NOTEBOOKS.md).

Contenido:
1. [Qué trae cada fuente](#1-qué-trae-cada-fuente)
2. [Lo raro o problemático](#2-lo-raro-o-problemático)
3. [Validaciones que el pipeline debe hacer](#3-validaciones-que-el-pipeline-debe-hacer)
4. [Preguntas abiertas](#4-preguntas-abiertas)
5. [Ideas para después](#5-ideas-para-después)
6. [Apéndice: detalle por fuente](#apéndice-detalle-por-fuente)

---

## 1. Qué trae cada fuente

### 1.1 Ecobici GBFS (tiempo real)

- **Índice:** `https://gbfs.mex.lyftbikes.com/gbfs/gbfs.json`. Tiene idiomas `en` y `es`. No declara `version`, lo que indica **GBFS 1.0**. `ttl` = 10 s.
- **Feeds en `es`:** `system_information`, `free_bike_status`, `station_status`, `station_information` y `system_alerts`,
  en `https://gbfs.mex.lyftbikes.com/gbfs/es/<feed>.json`.
- Todos los feeds tienen la estructura `{last_updated: epoch s (UTC), ttl, data: {...}}`.

**`station_information`** (`data.stations`, 677 estaciones; todos los campos presentes en el 100 % de las estaciones):

| campo | tipo | ejemplo / nota |
|---|---|---|
| `station_id` | str | `"1"`: ID interno de Lyft (1–705, con huecos) |
| `external_id` | str | UUID |
| `name` | str | `"CE-710 Molino del Rey - Glorieta de la Lealtad"` |
| `short_name` | **str** | `"710"`, `"090"`, `"390-391"`: número de cicloestación (es el que usan los viajes) |
| `lat`, `lon` | float | |
| `capacity` | int | |
| `rental_methods` | list | `["KEY", "CREDITCARD"]` |
| `is_charging`, `has_kiosk`, `eightd_has_key_dispenser`, `electric_bike_surcharge_waiver` | bool | |

**`station_status`** (`data.stations`, 677 estaciones):

| campo | tipo | nota |
|---|---|---|
| `station_id` | str | llave para unir con `station_information` |
| `num_bikes_available`, `num_bikes_disabled` | int | |
| `num_docks_available`, `num_docks_disabled` | int | la suma de los 4 campos = `capacity` en el 100 % de las estaciones |
| `is_installed`, `is_renting`, `is_returning` | **int 0/1** | no son bool |
| `last_reported` | int (epoch s) | se reporta por estación y puede tener días de antigüedad |
| `eightd_has_available_keys`, `is_charging` | bool | |

No hay campos de bici eléctrica (`num_ebikes_available`, `vehicle_types`).

**`system_alerts`** (`data.alerts`): `alert_id`, `type`, `url`, `summary`, `description`, `last_updated`.
No trae `station_ids`, `region_ids` ni `times`.

### 1.2 Ecobici viajes históricos

- **Fuente oficial:** `https://ecobici.cdmx.gob.mx/datos-abiertos/`, sección "Información Histórica": un CSV por mes,
  agrupado por año (desde 2010-02), con enlaces a `https://ecobici.cdmx.gob.mx/wp-content/uploads/<AAAA>/<MM>/<nombre>.csv`.
  La carpeta de subida **no coincide con el mes de los datos**, y la página **no declara una licencia**.
- **Copia local:** `datahistorica/` (descarga manual, no versionada). Son **81 CSV mensuales**, de **2020-01 a 2026-10** (**falta 2025-04**), con 5.07 GB y 81,857,024 filas.
- Encoding UTF-8 sin BOM, separados por coma. **Cada archivo contiene los viajes cuyo ARRIBO ocurrió en ese mes.**

**Esquema canónico** (se asigna **por posición**; los nombres crudos tienen 7 variantes, ver [A.2](#a2-viajes-históricos)):

| canónico | ejemplo de nombre crudo | formato |
|---|---|---|
| `genero` | `Genero_Usuario` | `M`, `F`, `O`, `?`, vacío, `NULL` (**solo en agregados**) |
| `edad` | `Edad_Usuario` | entero; decimal (`26.0`) desde 2026-06 (**solo en agregados**) |
| `bici` | `Bici` | ≤5 dígitos (sistema anterior) / 7 dígitos (sistema actual) |
| `estacion_retiro` | `Ciclo_Estacion_Retiro` / `CE_retiro` | `52` (anterior) / `052`, `271-272` (actual) |
| `fecha_retiro` | `Fecha_Retiro` | `dd/mm/aaaa` (y `dd/mm/aa` en 2022-09) |
| `hora_retiro` | `Hora_Retiro` | `hh:mm:ss` o `h:mm:ss` |
| `estacion_arribo` | `Ciclo_Estacion_Arribo` / `Ciclo_EstacionArribo` / `CE_arribo` | igual que retiro |
| `fecha_arribo` | `Fecha_Arribo` / `"Fecha Arribo"` | igual que retiro |
| `hora_arribo` | `Hora_Arribo` / `"Hora Arribo"` | igual que retiro |
| `bike_id` | `BikeID` | solo en 2020-08 |

### 1.3 SIMAT: Red Automática de Monitoreo Atmosférico (RAMA)

- **Descarga:** `http://www.aire.cdmx.gob.mx/descargas/Opendata/Bases_publicas/RAMA/<AA>RAMA.zip` (2025 → `25RAMA.zip`, 3.1 MB).
- **Especificación:** `http://www.aire.cdmx.gob.mx/descargas/datos/excel/RAMAxls.pdf`.
- El ZIP contiene **un `.xls` por contaminante**: `2025CO`, `NO`, `NO2`, `NOX`, `O3`, `PM10`, `PM25`, `PMCO` y `SO2`.
- Cada `.xls` tiene una hoja, sin metadatos, en **formato ancho**:

| columna | tipo | nota |
|---|---|---|
| `FECHA` | número de serie de Excel (sistema 1900) | día/mes/año según el PDF |
| `HORA` | int | **1 a 24** |
| una columna por estación (`ACO`, `AJM`, …) | int | concentración; **`-99` = faltante** |

| contaminante | unidad (PDF) | columnas de estación | con algún dato |
|---|---|---|---|
| O3 | ppb | 36 | 33 |
| PM2.5 (`PM25`) | µg/m³ | 22 | 18 |

---

## 2. Lo raro o problemático

### 2.1 Tiempo y zonas horarias
| fuente | problema | impacto |
|---|---|---|
| GBFS | `last_updated` y `last_reported` están en **epoch UTC** | convertir con `ZoneInfo("America/Mexico_City")`; no restar 6 h a mano |
| GBFS | `last_reported` puede tener **días** de antigüedad (máximo observado: 5.4 días) | sin filtrar, el dato viejo parece actual |
| Viajes | **2021-03 a 2021-05 usan reloj de 12 h sin AM/PM** (horas 1–12) | 21,727 duraciones negativas (≈ −12 h); las horas de esos meses no sirven |
| Viajes | 2022-09 mezcla `dd/mm/aaaa` y `dd/mm/aa` (61 % de las fechas) | `%Y` convierte `22` en el año 22 d. C. |
| Viajes | El archivo se asigna por **mes de arribo**; hay retiros de hasta 2 años antes | conteos por día de retiro con bordes cortados; duraciones absurdas |
| SIMAT | **`HORA` va de 1 a 24**; no existe la hora 0 | la hora 24 no debe pasar al día siguiente |
| SIMAT | **La zona horaria no está documentada**; los datos indican hora local (pico de O3 a la HORA 15) | supuesto, no dato oficial |
| SIMAT | No se documenta si la hora N es el inicio o el fin del periodo | supuesto: `inicio = FECHA + (HORA−1) h` |

### 2.2 Códigos de faltante
| fuente | código | nota |
|---|---|---|
| SIMAT | `-99` | único código (no hay `NaN` ni otros centinelas) |
| Viajes (género) | vacío (2020–2022-08) → **`?`** (desde 2023-03); `NULL` esporádico | el código cambia de un régimen a otro |
| Viajes (género) | `O` (desde 2022-08, ~2 %) | no se sabe si significa "otro" o "no especificado" |
| Viajes | filas totalmente vacías `,,,,,,,,` (11,084 al final de 2021-08) | |
| Viajes | `NULL` como ID de estación o como hora | |
| GBFS | `system_alerts` puede venir vacío o sin campos estructurados | |

### 2.3 IDs que no coinciden
- **GBFS tiene tres identificadores por estación**: `station_id` (interno), `short_name` (número de cicloestación) y `name` (`CE-<short_name> …`). **Los viajes usan `short_name`**, no `station_id`.
- `short_name` tiene **ceros a la izquierda** (`"090"`), y en el sistema anterior los viajes los escribían sin ceros (`"52"`).
- **Estaciones fusionadas:** GBFS tiene 12 (`271-272`, `390-391`, `264-275`…). En el sistema anterior eran dos estaciones separadas.
- **IDs operativos o inválidos** en los viajes: `1000` (bodega o taller), `1002`, `3000`–`3003`, `Temporal 1–4`, `CE-642` (el nombre en lugar del ID), `Tag ID defectuosa`, `kiosco100-FallaRTC`, `4422222`.
- **27 IDs del sistema anterior sin explicación** (`289`, `311`, `344`, `400`–`435`…), con el 1.3 % de los viajes de esa época.
- En el sistema anterior, el match es **de ID, no de ubicación**.
- **Las alertas usan `short_name` en texto libre** (`518,541`, `550 y 552`).

### 2.4 Formatos que cambian
- **Cambio de régimen en Ecobici (sep-2022):** los IDs de bici pasan de ≤5 a 7 dígitos, aparecen las estaciones con ceros y fusionadas, cambia el código de género faltante y el volumen crece 5×.
- **7 esquemas de encabezado** en los viajes, que se alternan sin orden. Incluye **una columna con nombre repetido** (2021-06: `Hora_Retiro` dos veces).
- **5 convenciones de nombre de archivo** (`ecobici_2023_01.csv`, `datosabiertos_2023_octubre.csv`, `public_data_web_2026-08_2.csv`…), con meses en español y sufijos.
- Comillas en todos los campos (2024-08), edad decimal (desde 2026-06), `\r\n` contra `\n`, archivos sin salto de línea final.
- GBFS mezcla banderas `int 0/1` con `bool` reales.

### 2.5 Cobertura y huecos
- **SIMAT:** faltan 30.6 % de las horas de O3 y **47.6 % de las de PM2.5**. Hay **columnas de estación sin ningún dato en todo el año** (O3: SFE, SJA, COY; PM2.5: SFE, MGH, XAL, y MON con 98 %). Los faltantes vienen en **bloques de meses**, sobre todo en octubre–diciembre.
- **SIMAT:** solo **6 de 22** estaciones de PM2.5 tienen al menos 75 % de horas válidas. Un "promedio de la ciudad" **cambia de composición** según qué estaciones tengan dato.
- **Viajes:** falta 2025-04, y 2022-08 tiene 10,039 viajes de más de 24 h (cierre de viajes abiertos durante la migración).
- **GBFS:** 23 estaciones cerradas que siguen reportando bicis "disponibles" (21) y anclajes libres (58).

### 2.6 Fuentes inestables
- **SIMAT:** el CSV anual (`opendata/anuales_horarios_gz/...`) **ya no existe** (404). El sitio está en "versión ligera por mantenimiento" y **la URL de descarga la arma un script**. PM25, NO y NOX se republicaron 4 meses después que los demás contaminantes.
- **SIMAT:** pandas 3 marca el motor `xlrd` como obsoleto.

---

## 3. Validaciones que el pipeline debe hacer

**Falla** = detiene el pipeline (dato roto o contrato violado). **Advierte** = continúa, pero lo registra y lo marca en el reporte.
Las constantes (`MAX_FEED_GAP_S`, `MAX_STALE_MIN`, …) van en la configuración.

### 3.1 Ingesta (todas las fuentes)
| # | validación | acción | por qué |
|---|---|---|---|
| I1 | Toda llamada lleva `timeout` y `raise_for_status` | falla | Parte 1 |
| I2 | Máximo 1 llamada por minuto **al mismo feed** | falla (no llama) | regla de uso |
| I3 | Guardar la respuesta cruda (bytes exactos) con timestamp UTC, con **escritura atómica** | falla si no se puede escribir | reproducibilidad y evidencia |
| I4 | Archivos descargados: comparar `Content-Length` con los bytes recibidos, guardar SHA-256 y `Last-Modified` en un manifest | falla | SIMAT |
| I5 | Si un archivo ya descargado cambia de hash, conservar la versión anterior y registrar la nueva | advierte | SIMAT republica archivos |
| I6 | La URL de la fuente responde 200 (SIMAT ya retiró un formato) | falla, con un mensaje claro | CSV del SIMAT con 404 |

### 3.2 GBFS
| # | validación | acción |
|---|---|---|
| G1 | Cada feed tiene `last_updated` (int) y `data.<lista>` (`stations` / `alerts`) | falla |
| G2 | `station_information` ⋈ `station_status` por `station_id` es **1:1** y no hay estaciones en un solo feed | falla |
| G3 | \|`last_updated` status − `last_updated` info\| ≤ `MAX_FEED_GAP_S` (30 s) | advierte |
| G4 | `short_name` es `str` en **cada** valor y es único | falla |
| G5 | `is_installed`, `is_renting` e `is_returning` ∈ {0, 1} antes de convertir a bool | falla |
| G6 | `bikes_available + bikes_disabled + docks_available + docks_disabled == capacity` | advierte (listar sin corregir) |
| G7 | Clasificar en `operativa_fresca` / `operativa_stale` (`last_reported` ≥ `MAX_STALE_MIN` = 60 min) / `no_operativa`; los grupos suman el total | falla si no suman |
| G8 | Vacías y llenas **solo sobre `operativa_fresca`**, y el reporte dice la base (n) | — |
| G9 | `system_alerts` se pasa tal cual como contexto, **nunca** se usa para el estado de una estación | — |
| G10 | Antigüedad medida contra `last_updated` del feed, no contra el reloj (reproducible) | — |

### 3.3 Viajes históricos
| # | validación | acción |
|---|---|---|
| V1 | El nombre de archivo se reconoce (5 convenciones, meses en español, sufijos) y no hay dos archivos para el mismo mes | falla |
| V2 | El encabezado mapea a `CANON` **por posición**, sin columnas sin mapa ni nombres repetidos (con `CORRECCIONES` explícitas) | falla |
| V3 | Leer todo como `str` (`dtype=str`, `keep_default_na=False`) | — |
| V4 | Quitar las filas totalmente vacías y contarlas | advierte |
| V5 | Fechas: separar `dd/mm/aaaa` de `dd/mm/aa` **antes** de convertir; contar las que no se pueden convertir | advierte si > 0 |
| V6 | El 100 % de las fechas de arribo cae en el mes del archivo | advierte |
| V7 | Rango de horas por archivo: si solo hay horas 1–12, **marcar el archivo como reloj de 12 h** y excluir sus horas | advierte |
| V8 | Duración < 0 o > 24 h → se excluye de los análisis de duración | advierte (con conteo) |
| V9 | ID de estación: `zfill(3)` si es numérico, como `str`; clasificar en existe en GBFS / componente de fusionada / operativo / sin explicación | advierte si "sin explicación" > umbral |
| V10 | Asignar un régimen a cada archivo (anterior < 2022-09, transición, actual) **por el contenido** (longitud del ID de bici), no por el nombre | advierte si no coincide con la fecha |
| V11 | Duplicados exactos dentro del archivo y entre meses vecinos | advierte |
| V12 | Demografía: solo agregados; suprimir celdas con < 10 viajes; nunca cruzar con estación u hora | — |

### 3.4 SIMAT
| # | validación | acción |
|---|---|---|
| S1 | El ZIP contiene `<AAAA><CONT>.xls` para cada contaminante esperado | falla |
| S2 | Encabezado: `FECHA`, `HORA` y claves de 3 letras mayúsculas | falla |
| S3 | `FECHA` cubre el periodo sin huecos; cada fecha tiene exactamente las horas 1..24; sin duplicados (`FECHA`, `HORA`) | falla |
| S4 | `HORA` ∈ 1..24 (no 0) → `inicio = FECHA + (HORA−1) h`, sin cruzar de día | falla |
| S5 | `-99` es el único valor negativo; no hay `NaN` | advierte si aparece otro código |
| S6 | Rango plausible (O3 0–250 ppb; PM2.5 0–400 µg/m³) | advierte |
| S7 | Columnas con 100 % de `-99` → no cuentan como estación | advierte |
| S8 | Por estación y día: ≥ 18 de 24 horas válidas para calcular un indicador diario | se excluye el día |
| S9 | Indicador de ciudad: reportar **cuántas estaciones** lo respaldan | — |
| S10 | Pico de O3 promedio entre las 12 y las 17 h (verificación de zona horaria) | advierte |

---

## 4. Preguntas abiertas

**Reporte diario**
1. **¿A qué hora se toma la foto de GBFS?** Las vacías pasaron de 17.8 % (13:52) a 12.6 % (16:05) el mismo día.
2. ¿El reporte da un **promedio de la ciudad** o **por estación**? Si es de la ciudad, ¿con un conjunto fijo de estaciones?
3. **Umbral de completitud del SIMAT:** ¿75 % anual, ≥ 18 h por día, otro? (PM2.5 se queda con 6 estaciones al 75 %.)
4. ¿Se incluyen los límites de la norma (NOM-025 / NOM-020)? Si sí, falta verificar los valores vigentes en la fuente oficial.
5. ¿Se usan las bicis dañadas (`num_bikes_disabled`, ~8 % de la capacidad) como métrica? ¿Ocupación nominal o funcional?

**Datos**
6. ¿El SIMAT publica datos **validados** o preliminares? ¿Por qué PM25, NO y NOX se republicaron en mayo de 2026?
7. **Convención de `HORA`** del SIMAT: ¿la hora N es el inicio o el fin del periodo? ¿Cuál es la zona horaria oficial?
8. ¿Los huecos de octubre a diciembre en el SIMAT son fallas reales o datos pendientes de carga?
9. **Catálogo de estaciones del SIMAT** (nombres y coordenadas): ¿de dónde se obtiene?
10. ¿Qué significa `O` en género? ¿`?` equivale a "no respondió"?
11. **Sistema anterior de Ecobici:** ¿existe un catálogo de estaciones viejo con coordenadas, para confirmar que el mismo número es la misma esquina? ¿Qué pasó con los 27 IDs sin explicación?
12. ¿La caída de uso de Ecobici en 2025–2026 (~10–15 % contra 2024) se debe a la demanda, al precio o a la oferta de bicis?

**Técnicas**
13. ¿Cambiar a `engine="calamine"` (nueva dependencia `python-calamine`) antes de que pandas quite `xlrd`?
14. Si el CSV del SIMAT vuelve, ¿cambiamos de fuente? (Habría que comparar si los datos son idénticos.)
15. ¿Cuánto historial de snapshots de GBFS se guarda y dónde (git no, por tamaño)?
16. ¿Se procesan los viajes de 2021-03 a 2021-05 (fechas y estaciones sí sirven) o se excluyen por completo?

---

## 5. Ideas para después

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

---

## Apéndice: detalle por fuente

### A.1 Ecobici GBFS

Datos crudos de referencia (no versionados, en `data/raw/`): `gbfs_20261201T194948Z.json`,
`station_information_20261201T195209Z.json`, `station_status_20261201T195209Z.json`, `system_alerts_20261201T210516Z.json`.
Snapshots en `data/snapshots/` (pares `station_status` + `system_alerts` con el mismo timestamp, generados por `scripts/snapshot_gbfs.py`).

- **Diferencia entre `last_updated` de info y status:** 0 s (los dos feeds se generan juntos).
- **Grupos (16:05 CDMX):** `operativa_fresca` 642 (94.8 %), `operativa_stale` 12 (1.8 %), `no_operativa` 23 (3.4 %).
  A las 13:52: 629 / 25 / 23.
- **Vacías y llenas (base `operativa_fresca`):** 81 (12.6 %) y 8 (1.2 %) a las 16:05; 112 (17.8 %) y 18 (2.9 %) a las 13:52.
  Sobre el total, las vacías suben 3.6 puntos.
- **Las 23 no operativas** no rentan **ni** reciben. Las 677 estaciones están instaladas.
- **Ocupación:** la mediana nominal (`bicis/capacidad`) es 13.0 % y la funcional (`bicis/(bicis+anclajes libres)`) 14.3 %.
  Las bicis y anclajes no funcionales son 1,373 (8.0 % de la capacidad), y **1,371 son bicis dañadas**. Las 8 estaciones "llenas" tienen bicis dañadas ocupando lugares.
  La brecha se concentra en el centro (Juárez, Cuauhtémoc, Roma Norte).
- **Snapshots a 45 min de distancia:** 0 cambios de `is_renting`; 8 estaciones cambian entre fresca y stale en el umbral de 60 min;
  hay estaciones vecinas que pierden ~20 bicis (¿rebalanceo?); Δ bicis ≠ −Δ anclajes cuando cambian las dañadas.

#### `system_alerts` no sirve para explicar cierres de forma automática
- El 2026-12-01 el feed trajo **1 alerta** (`alert_id` 88, `type` `OTHER`): "trabajos de señalización", con 24 estaciones fuera de servicio.
- La alerta **no trae los campos estructurados** del estándar GBFS (`station_ids`, `region_ids`, `times`). Las estaciones solo aparecen
  **en texto libre** dentro de `description`, como `short_name` con ceros a la izquierda y separadores inconsistentes.
- Al extraer esos números con una regex (de forma exploratoria), las 24 existen en `station_information` y explican **23 de 23** estaciones
  `no_operativa`. La **518** aparece en la alerta pero el status la reporta rentando (0 bicis): hoy cuenta como "vacía".
- **Conclusión:** el pipeline **no puede depender de `system_alerts`**. **`is_renting` / `is_returning` es la única fuente confiable.**

### A.2 Viajes históricos

**Archivos y formato**
- Hay 5 convenciones de nombre: `YYYY-MM.csv`, `ecobici_YYYY_MM|mes.csv`, `datosabiertos_YYYY_mes.csv`,
  `datos_abiertos_YYYY_MM|mes[-1-1].csv` y `public_data_web_YYYY-MM[_2].csv`.
- **Esquemas de encabezado:**

| esquema | diferencia | periodos |
|---|---|---|
| E1 | `Ciclo_Estacion_Arribo`, `Fecha_Arribo` | 2020-01..2021-02 (salvo 2020-08), 2022-02..07 |
| E2 | + `BikeID` (10 columnas) | 2020-08 |
| E3 | `Ciclo_EstacionArribo`, `"Fecha Arribo"`, `"Hora Arribo"` | 2021-03..05 (**reloj de 12 h**) |
| E4 | `Hora_Retiro` repetida en la 9.ª columna | 2021-06 |
| E5 | `Ciclo_EstacionArribo`, `"Fecha Arribo"` | 2021-07..2022-01, 2022-08, 2022-10..2024-07 (intercalado) |
| E6 | `CE_retiro`, `CE_arribo`, minúsculas | 2022-09 |
| E7 | `Ciclo_EstacionArribo`, `Fecha_Arribo` | 2024-04, 2024-08..2026-10 |

**Cambio de régimen (sep-2022)**

| | hasta 2022-08 | 2022-09 | desde 2022-10 |
|---|---|---|---|
| ID de bici | ≤5 dígitos | ~70 % / ~30 % | 7 dígitos |
| ID de estación | sin ceros (`52`) | mezcla | `052` + fusionadas (`271-272`) |
| fecha | `dd/mm/aaaa` | 61 % `dd/mm/aa` | `dd/mm/aaaa` |
| género faltante | vacío | — | `?` (desde 2023-03), `O` (desde 2022-08) |

**Estaciones contra GBFS** (% de viajes, contando retiros y arribos)

| categoría | sistema anterior | sistema actual |
|---|---|---|
| existe en GBFS | 93.1 % | 99.997 % |
| componente de fusionada | 5.5 % | 0 % |
| operativa o inválida | 0.09 % | 0.003 % |
| sin explicación | 1.28 % | ~0 % |

Las 677 estaciones de GBFS tienen viajes en los últimos 6 meses.

**Calidad** (sobre 81.9 M de filas)

| problema | anterior | transición | actual |
|---|---|---|---|
| filas vacías | 11,084 | 0 | 0 |
| duplicados exactos | 8 | 0 | 0 |
| duración negativa | 21,727 (todas en 2021-03..05) | 0 | 0 |
| duración > 24 h | 21,394 | 291 | 2,026 |
| duración > 30 días | 6,351 | 0 | 267 |
| mediana de duración | 12 min | 13 min | 12 min |

**Patrones** (agregados)
- Promedio de viajes por día: 11.0 mil (2020), 11.8 mil (2021), 14.3 mil (2022), 33.4 mil (2023), **60.8 mil (2024)**, 54.9 mil (2025), 50.9 mil (2026).
- Entre semana hay picos a las 8 h (8.2 %) y a las 18 h (~9.2 %); en fin de semana, uno a las 12–13 h (~9 %). **Es igual en ambos regímenes.**
- Top: la `271-272` tiene 1.06 M llegadas contra 0.66 M salidas. El top 10 concentra solo 5–6 % de los viajes.
- Demografía (agregada): M ~67–72 %, F ~26–29 %. Mediana de edad: 33 años (anterior) y 32 (actual); el grupo de 20–24 años sube de 7.5 % (2020) a 12.8 % (2024).

### A.3 SIMAT (RAMA) 2025

- **Archivo:** `25RAMA.zip`, 3,118,698 bytes, SHA-256 `9e9a66aec9efc2e6e6eec287ced67855ebed845e35b9da77e5f798157abae23a`,
  `Last-Modified` 2026-05-13, descargado el 2026-12-01. Fechas internas: PM25, NO y NOX 2026-05-13; el resto 2026-01-27.
- **Estaciones:** 22 miden O3 y PM2.5; solo O3: ACO, ATI, CHO, COY, CUA, CUT, FAC, IZT, LLA, LPR, SJA, TAH, TLI, VIF.
- **Valores válidos:** O3 218,823 (mediana 25 ppb, p99 113, máximo 168, 1,393 ceros); PM2.5 100,985 (mediana 18 µg/m³, p99 54, máximo 268).
- **Completitud anual (≥ 75 %):** O3 19/36; PM2.5 6/22 (CCA, MER, NEZ, PED, TLA, UAX). Solo CCA pasa de 90 % en PM2.5.
- **Perfil (CCA, MER, TLA):** PM2.5 tiene su pico a las 10–11 h y su mínimo a las 20–23 h; O3 su pico a las 14 h y su mínimo a las 6 h.
- **Estacionalidad:** PM2.5 es máximo en abril (23.1) y mínimo en septiembre (13.5); O3 (máximo diario) es máximo en marzo (100 ppb) y mínimo en junio (62.9).
- **Extremos de PM2.5:** las 10 horas más altas son de la madrugada del 2025-01-01 (NEZ, SAC; máximo 268 µg/m³). Otros días altos: 2025-12-25 y 2025-04-17..19.
- **Espacial:** CCA (sur) tiene menos PM2.5 pero más O3 que MER (centro) y TLA (norte).
