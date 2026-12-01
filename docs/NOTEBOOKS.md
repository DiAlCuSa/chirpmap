# Resumen de los notebooks de exploración

Qué hace cada notebook, cómo lo hace, qué produce y qué encontró. Los hallazgos completos, las validaciones para el
pipeline y las preguntas abiertas están en [`EXPLORACION.md`](EXPLORACION.md). Cómo obtener los datos que no se
versionan está en el [README](../README.md#datos-qué-no-está-en-el-repo-y-cómo-obtenerlo).

| notebook | fuente | entradas | genera | primera ejecución |
|---|---|---|---|---|
| [01_ecobici_gbfs](../notebooks/01_ecobici_gbfs.ipynb) | GBFS de Ecobici (tiempo real) | API GBFS; `data/snapshots/` | `data/raw/*.json`, `data/raw/mapa_base/` | < 1 min |
| [02_ecobici_historico](../notebooks/02_ecobici_historico.ipynb) | Viajes históricos (81 CSV, 82 M filas) | `datahistorica/`; `station_information` de `data/raw/` | `data/raw/derivados/*.csv` | ~10 min (después, segundos) |
| [03_simat](../notebooks/03_simat.ipynb) | SIMAT, red RAMA 2025 | sitio `aire.cdmx.gob.mx` | `data/raw/simat/` | < 1 min |

Se corren con `.venv/bin/jupyter notebook notebooks/`, en orden: el 02 usa el `station_information` que descarga el 01.

---

## Convenciones comunes

- **Nada se descarga dos veces.** Cada respuesta de API o archivo descargado se guarda crudo, con un timestamp UTC
  (`YYYYMMDDTHHMMSSZ`) o un manifest (SHA-256, `Last-Modified`). Al re-ejecutar se usa la copia local.
- **Límite por feed:** nunca más de una llamada por minuto al mismo endpoint; todas las llamadas llevan `timeout`.
- **Primero en crudo, luego pandas:** cada fuente se inspecciona en bytes o celdas (encoding, separador, tipos)
  antes de cargarla. Todo se lee como texto (`dtype=str`) para no perder ceros a la izquierda.
- **Escaneos grandes con caché:** el notebook 02 recorre los 5 GB por chunks, cuenta valores únicos con `Counter`
  y guarda el resultado en `data/raw/derivados/`. `RECALCULAR = True` fuerza el escaneo.
- **Validaciones como `assert`:** uniones 1:1, tipos (`short_name` como `str`), grupos que suman el total y
  columnas mapeadas sin huecos. Si algo cambia en la fuente, el notebook se detiene en vez de seguir con datos malos.
- **Privacidad:** edad y género solo en agregados. En la vista cruda se muestra la *forma* del valor (`99`, `A`),
  nunca el valor; las tablas cruzadas suprimen celdas con < 10 viajes.
- **Gráficas:** paleta azul / naranja / aqua (validada para daltonismo), escalas de un solo tono para magnitudes,
  faltantes como hueco y no como cero, y cada imagen se revisó a simple vista.

---

## 01 · Ecobici en tiempo real (GBFS)

**Objetivo:** entender los feeds GBFS de Ecobici y definir qué estado de una estación es confiable para un reporte diario.

| sección | qué se hizo | resultado principal |
|---|---|---|
| 0. Configuración | `fetch_json()`: descarga con `timeout`, guarda los bytes exactos en `data/raw/`, reutiliza la copia y limita 1 llamada/min **por feed** | 3 llamadas a la API en toda la exploración |
| 1. Índice | `gbfs.json`: idiomas y feeds | 5 feeds en `es`; sin `version` → probablemente GBFS 1.0; `ttl` 10 s |
| 2. Información y estado | una estación cruda por feed + cobertura de campos (en cuántas estaciones aparece cada llave y con qué tipo) | 677 estaciones, todos los campos al 100 %; banderas como `int 0/1`; tres IDs por estación (`station_id`, `short_name`, `name`) |
| 3. Unión | merge `outer` 1:1 + `assert`; diferencia de `last_updated` ≤ 30 s; antigüedad medida contra el feed (reproducible); 3 grupos excluyentes con `np.select` | 629 / 25 / 23 (fresca / stale / no operativa); vacías 17.8 % y llenas 2.9 % sobre `operativa_fresca`; la capacidad cuadra en las 677 |
| 4. Alertas | `system_alerts` y cruce exploratorio (regex) del texto libre con los grupos | 1 alerta sin `station_ids` ni `times`; explica 23/23 cierres, pero solo como texto → no se puede automatizar |
| 5. Snapshots | `scripts/snapshot_gbfs.py` (par status + alertas, escritura atómica); comparación A↔B con `clasificar()` | 45 min de diferencia: 0 cambios de `is_renting`; las estaciones vecinas que pierden ~20 bicis sugieren rebalanceo; neto −207 bicis |
| 6. Mapa | ocupación nominal (`bicis/capacidad`) vs funcional (`bicis/(bicis+anclajes libres)`) y su brecha, sobre OpenStreetMap (Web Mercator, mosaicos en caché, `User-Agent` del proyecto) | 8 % de la capacidad no funciona (casi todo bicis dañadas), concentrado en Juárez y Cuauhtémoc |
| 7. Resumen | `resumen_gbfs`: `dict` de tipos nativos, serializable a JSON | insumo para que un LLM redacte el reporte (no calcula métricas) |

**Decisiones:** la métrica principal se calcula solo sobre `operativa_fresca`; `system_alerts` es contexto, nunca
estado; el reporte usa el snapshot más reciente con su par de alertas.

**Lo que se corrigió en el camino:** el límite de llamadas pasó de global a por feed; CARTO Positron pide clave
de API y OpenStreetMap bloquea `User-Agent` genéricos, así que el mapa usa OSM en gris con un `User-Agent` propio y
una validación de que el proveedor no requiera clave.

---

## 02 · Ecobici: viajes históricos

**Objetivo:** entender 81 CSV mensuales (2020-01 a 2026-10), comprobar si hubo un cambio de régimen por la migración
del sistema, y medir la calidad y el cruce con GBFS.

| sección | qué se hizo | resultado principal |
|---|---|---|
| 1. Inventario | parseo de nombres (5 convenciones, meses en español, sufijos); líneas contadas en binario | 81 archivos, 5.07 GB; falta solo 2025-04; los saltos de bytes/línea marcan cambios de formato |
| 2. En crudo | BOM, encoding, separador, fin de línea y `repr()` de las primeras líneas en 9 archivos representativos, **con edad y género enmascarados** | todo UTF-8 sin BOM; cambian los nombres de columna, las comillas y el formato de hora; IDs de bici de 4 → 7 dígitos |
| 3a. Esquemas | encabezados de los 81 archivos → 7 esquemas; `CANON` + `columnas_canonicas()` **por posición**, con `CORRECCIONES` explícitas | 2021-06 repite `Hora_Retiro` (corregido); los nombres no siguen el régimen |
| 3a. Formatos | regex por campo sobre 50 mil filas por archivo (fecha, hora, estación, bici, edad, género) | el corte está en 2022-09: bici ≤5 → 7 dígitos, estaciones con ceros y fusionadas, 61 % de fechas `dd/mm/aa` |
| 3b. Fechas | escaneo completo de 2 columnas; conversión solo de valores únicos, separando `%Y` de `%y` | el archivo = mes de **arribo** (100 %); 11,084 filas vacías en 2021-08; 4 archivos sin salto final |
| 4. Estaciones vs GBFS | `normalizar_id()` (`zfill(3)`, fusionadas, `formato_raro`) con casos de prueba; tasa de match por régimen en IDs y en viajes | sistema actual 100 %; anterior 93.1 % → **98.6 %** al reconocer que GBFS fusionó pares de estaciones (`271`+`272` → `271-272`) |
| 5. Calidad | faltantes, duplicados (hash por fila, dentro del archivo y entre meses vecinos), duraciones, demografía en conteos | **2021-03..05 usan reloj de 12 h sin AM/PM** (21,727 duraciones negativas); 2022-08 cierra 10 mil viajes de > 24 h; 8 duplicados en 82 M |
| 6. Gráficas | viajes por día (abr-2025 como hueco), perfil horario por régimen (sin los meses de 12 h), top 10 de estaciones | uso 5× tras la migración, pico en 2024 (61 mil/día), −10–15 % después; perfil horario idéntico en ambos sistemas; `271-272` desbalanceada |
| 7. Demografía | conteos por edad y código de género, cuartiles por régimen, tabla grupo × año con supresión < 10 | mediana 33 → 32 años; más jóvenes de 20–24 en el sistema actual; el faltante de género cambia de vacío a `?` |

**Decisiones:** el régimen se asigna por el **contenido** (IDs), no por el nombre del archivo; el perfil horario
excluye los archivos con reloj de 12 h (detectados por código, no por lista fija); el top 10 usa solo el
sistema actual (cruza 100 % con GBFS y tiene nombres); el match del sistema anterior es de ID, no de ubicación.

**Lo que se corrigió en el camino:**
- El primer inventario veía 50 archivos (un `ls | head`) y una regex demasiado estricta dejaba fuera 24.
- La vista cruda imprimió edad y género individuales: se rehízo con máscara y quedó como regla.
- Una columna con nombre repetido rompió la lectura: se resolvió con un mapeo por posición.
- `valores_dd_mm_aa` contaba valores únicos en vez de filas: se renombró a `filas_dd_mm_aa` y se corrigió.
- Una ejecución en segundo plano falló sin avisar: desde entonces se corre con `pipefail`.

---

## 03 · Calidad del aire: SIMAT (RAMA) 2025

**Objetivo:** encontrar y bajar los datos horarios de PM2.5 y O3 de 2025, entender su formato y medir su completitud.

| sección | qué se hizo | resultado principal |
|---|---|---|
| 0. Descarga | búsqueda de la URL real (el CSV anual da 404; la URL del ZIP la arma un script); `descargar_una_vez()` con manifest SHA-256 y verificación de bytes; especificación en PDF | `25RAMA.zip` (3.1 MB, 9 `.xls`); PM25, NO y NOX republicados en mayo de 2026 |
| 1. En crudo y carga | `xlrd` celda por celda con tipo; lectura desde el ZIP sin extraer; formato largo con `melt` | una hoja, sin metadatos; `FECHA` es número de serie de Excel; 8,760 filas = 365 × 24 |
| 2. Tiempo y estaciones | continuidad de horas; `inicio = FECHA + (HORA−1) h`; zona horaria inferida del pico de ozono; estaciones por contaminante; rangos plausibles | **hora 1–24** (sin hora 0); pico de O3 en la HORA 15 → **hora local**; 36 columnas de O3 y 22 de PM2.5 |
| 3. Faltantes | solo `-99` (verificado, no supuesto); % por estación; mapa de calor estación × mes; umbrales de completitud | faltan 30.6 % (O3) y **47.6 % (PM2.5)**; estaciones sin ningún dato; huecos en bloques de meses; 6/22 estaciones de PM2.5 con ≥ 75 % |
| 4. Series y perfil | 3 estaciones (CCA, MER, TLA): PM2.5 promedio diario y O3 máximo diario (solo días con ≥ 18 h válidas); perfil horario; extremos | PM2.5 alto en abril y bajo en septiembre; O3 alto en marzo; máximo del año: 268 µg/m³ el 1-ene a las 5 h (pirotecnia) |

**Decisiones:** se usa el ZIP oficial (agrega `xlrd` como dependencia); `-99` → `NaN` en una columna nueva,
conservando el valor original; un día cuenta si tiene ≥ 18 de 24 horas válidas; la convención de hora y la zona horaria
quedan documentadas como **supuestos** (no están en la especificación oficial).

---

## Archivos que se generan al correr

| carpeta | lo genera | contenido |
|---|---|---|
| `data/raw/` | notebook 01 | `gbfs_<UTC>.json`, `station_information_<UTC>.json`, `station_status_<UTC>.json`, `system_alerts_<UTC>.json` |
| `data/raw/mapa_base/` | notebook 01 | mosaicos de OpenStreetMap (`.png`) + extensión y atribución (`.json`) |
| `data/snapshots/` | `scripts/snapshot_gbfs.py` | pares `station_status_<UTC>.json` + `system_alerts_<UTC>.json` |
| `data/raw/derivados/` | notebook 02 | `hist_rango_fechas.csv`, `hist_viajes_por_dia_retiro.csv`, `hist_estaciones_por_archivo.csv`, `hist_calidad_por_archivo.csv`, `hist_duracion_minutos.csv`, `hist_genero_codigos.csv`, `hist_horas_por_archivo.csv`, `hist_perfil_hora.csv`, `hist_edad_por_archivo.csv` |
| `data/raw/simat/` | notebook 03 | `25RAMA.zip`, `RAMAxls.pdf`, `manifest_25RAMA.json`, `manifest_RAMAxls.json` |

Todas estas carpetas están en `.gitignore`. Los cachés de `derivados/` solo contienen conteos agregados, nunca
registros individuales.
