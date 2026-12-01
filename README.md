# chirpmap

Reporte diario de la Ciudad de México construido con datos abiertos:
**Ecobici** (estado de estaciones en tiempo real vía GBFS y viajes históricos) y **calidad del aire** (SIMAT).

> **Estado actual: exploración de datos completa.** Todavía no hay pipeline ni automatización.
> - [`docs/NOTEBOOKS.md`](docs/NOTEBOOKS.md): qué hace cada notebook, cómo y qué produce.
> - [`docs/EXPLORACION.md`](docs/EXPLORACION.md): lo aprendido de cada fuente, las validaciones que el pipeline tendrá
>   que hacer y las preguntas abiertas.

## Fuentes

| Fuente | Qué trae | URL |
|---|---|---|
| Ecobici GBFS | Estaciones, disponibilidad en tiempo real, alertas | `https://gbfs.mex.lyftbikes.com/gbfs/gbfs.json` |
| Ecobici viajes históricos | Un CSV por mes (2020–2025, con huecos) | archivos locales en `datahistorica/` (no versionados) |
| SIMAT (RAMA) | Calidad del aire horaria (PM2.5, O3 y otros), un `.xls` por contaminante | `http://www.aire.cdmx.gob.mx/descargas/Opendata/Bases_publicas/RAMA/25RAMA.zip` |

## Avance

- [x] **Setup**: entorno, estructura y `.gitignore` para datos pesados
- [x] **Parte 1: Ecobici en tiempo real (GBFS)**: [`notebooks/01_ecobici_gbfs.ipynb`](notebooks/01_ecobici_gbfs.ipynb)
  - [x] Índice de feeds, `station_information` y `station_status`
  - [x] Unión, grupos de estaciones (operativa con dato fresco / sin dato confiable / no operativa), vacías y llenas
  - [x] `system_alerts`
  - [x] Script de snapshots y comparación entre dos momentos
  - [x] Mapa de ocupación (nominal vs funcional)
  - [x] Resumen de métricas clave (`resumen_gbfs`, base del reporte diario)
- [x] **Parte 2: viajes históricos de Ecobici**: [`notebooks/02_ecobici_historico.ipynb`](notebooks/02_ecobici_historico.ipynb)
  - [x] Inventario (81 archivos, 2020-01 a 2026-10), inspección en crudo y esquemas de columnas
  - [x] Cruce de estaciones con GBFS por régimen
  - [x] Calidad: faltantes, duplicados, duraciones, estaciones inexistentes
  - [x] Viajes por día, perfil horario, top 10 de estaciones y demografía (solo en agregados)
- [x] **Parte 3: calidad del aire (SIMAT)**: [`notebooks/03_simat.ipynb`](notebooks/03_simat.ipynb)
  - [x] Descarga del ZIP anual de RAMA 2025 (con manifest SHA-256) y especificación oficial
  - [x] Estructura, hora 1–24, evidencia de zona horaria, estaciones y unidades
  - [x] Faltantes (`-99`) por estación y mes; umbrales de completitud
  - [x] Serie diaria y perfil horario de PM2.5 y O3 en 3 estaciones
- [x] **Parte 4: documentación**: [`docs/EXPLORACION.md`](docs/EXPLORACION.md), con campos reales, problemas,
  validaciones que debe hacer el pipeline y preguntas abiertas

## Flujo de datos: Parte 1 (GBFS)

![Flujo de datos de Ecobici GBFS: la API alimenta al notebook (fetch_json → data/raw/) y al script de snapshots (snapshot_gbfs.py → data/snapshots/); ambos pasan por validación y clasificación, que produce el resumen de métricas y el mapa de ocupación](docs/diagramas/gbfs-parte1.png)

Versión interactiva, con las tarjetas de reglas, validaciones y hallazgos: [`docs/diagramas/gbfs-parte1.html`](docs/diagramas/gbfs-parte1.html)
(descárgala y ábrela en el navegador; GitHub no renderiza HTML).

## Hallazgos hasta ahora (GBFS, 2026-12-01)

- El feed no declara `version` y usa banderas 0/1: parece **GBFS 1.0**.
- Cada estación tiene tres identificadores: `station_id` (interno), `short_name` (número de cicloestación,
  con ceros a la izquierda como `"090"`) y `name` (`"CE-710 …"`). Hay 12 estaciones fusionadas, como `"390-391"`.
- De 677 estaciones, ~93 % están operativas y con dato fresco. El resto, o no reportan desde hace más de 60 min,
  o están cerradas.
- `system_alerts` existe, pero lista las estaciones afectadas **en texto libre**, sin `station_ids` ni fechas.
  No sirve para automatizar: el estado de la estación (`is_renting` / `is_returning`) es la fuente confiable.
- ~8 % de la capacidad instalada no funciona (casi todo bicis dañadas), y se concentra en el centro de la ciudad.

## Hallazgos hasta ahora (viajes históricos, 2020–2026)

- 81 archivos mensuales con **5 convenciones de nombre** y **7 esquemas de columnas** que van y vienen
  (incluida una columna con nombre repetido). Se normalizan a un esquema canónico **por posición**.
- **Cambio de régimen en septiembre de 2022**: los IDs de bici pasan de ≤5 a 7 dígitos, y las estaciones pasan a tener
  ceros a la izquierda y fusiones (`271-272`). Desde 2022-10 el **100 %** de los viajes cruza con GBFS. En el sistema
  anterior cruza el 93 %, o el 98.6 % si se toman en cuenta las estaciones fusionadas.
- **Los archivos de 2021-03 a 2021-05 usan reloj de 12 h sin AM/PM**: sus horas no sirven para perfiles horarios.
- El uso creció **5×** con el sistema nuevo, llegó a su máximo en 2024 (~61 mil viajes/día) y bajó ~10–15 % en 2025–2026.
- El perfil horario (picos a las 8 h y a las 18 h entre semana; a las 13 h en fin de semana) es igual en ambos sistemas.

## Hallazgos hasta ahora (SIMAT 2025)

- El CSV anual ya no está publicado (404). La fuente vigente es un ZIP con un `.xls` por contaminante, en formato ancho
  (una columna por estación) y con `-99` como código de faltante.
- La hora va de **1 a 24** (no existe la hora 0). La zona horaria no está documentada, pero el pico de ozono a las 14–15 h
  indica **hora local** (UTC−6 en 2025).
- Faltan **31 % de las horas de O3 y 48 % de las de PM2.5**. Varias estaciones no tienen ningún dato en todo el año, y otras
  se apagan durante meses. Solo 6 de 22 estaciones de PM2.5 tienen al menos 75 % de horas válidas.
- PM2.5 alcanza su máximo a media mañana y en abril (temporada seca); el pico del año fue la madrugada del 1 de enero
  (pirotecnia). El O3 alcanza su máximo a las 14 h y en marzo.

Detalle completo en [`docs/EXPLORACION.md`](docs/EXPLORACION.md).

## Estructura

```
notebooks/        exploración por fuente (01_ecobici_gbfs, 02_ecobici_historico, 03_simat)
scripts/          utilidades (snapshot_gbfs.py)
docs/             documentación de la exploración y diagramas
data/raw/         respuestas crudas de las APIs y archivos descargados   (no versionado)
data/snapshots/   snapshots periódicos de GBFS                           (no versionado)
datahistorica/    viajes históricos de Ecobici                           (no versionado)
```

## Datos: qué no está en el repo y cómo obtenerlo

Los datos **no se suben a GitHub**: pesan ~5 GB, y las respuestas de las APIs son evidencia local de cada corrida.
`.gitignore` excluye `datahistorica/`, `data/raw/*` y `data/snapshots/*`; solo se versionan los `.gitkeep`, para
conservar la estructura de carpetas.

![Datos locales: Ecobici datos abiertos se descarga a mano a datahistorica/; GBFS lo descargan el notebook 01 (a data/raw/) y snapshot_gbfs.py (a data/snapshots/); el SIMAT lo descarga el notebook 03 (a data/raw/simat/); el notebook 02 genera cachés en data/raw/derivados/](docs/diagramas/datos-locales.png)

Versión interactiva: [`docs/diagramas/datos-locales.html`](docs/diagramas/datos-locales.html).

### Así se ve la carpeta con los datos descargados

```
chirpmap/
├── datahistorica/                         ← MANUAL (ver abajo)
│   ├── 2020-01.csv … 2022-08.csv
│   ├── 202209.csv
│   ├── ecobici_2022_10.csv … ecobici_2024_enero.csv
│   ├── datosabiertos_2023_octubre.csv, datos_abiertos_2024_03-1-1.csv, …
│   ├── 2024-02.csv … 2026-05.csv          (2024-05-1.csv, 2025-10-1.csv con sufijo)
│   └── public_data_web_2026-06.csv … public_data_web_2026-10.csv
└── data/
    ├── raw/                               ← automático (notebooks 01 y 03)
    │   ├── gbfs_<UTC>.json
    │   ├── station_information_<UTC>.json
    │   ├── station_status_<UTC>.json
    │   ├── system_alerts_<UTC>.json
    │   ├── simat/
    │   │   ├── 25RAMA.zip                 (9 .xls, uno por contaminante)
    │   │   ├── RAMAxls.pdf                (especificación oficial)
    │   │   └── manifest_25RAMA.json, manifest_RAMAxls.json   (URL, SHA-256, Last-Modified)
    │   ├── mapa_base/                     ← mosaicos de OpenStreetMap del mapa del notebook 01 (+ .json)
    │   └── derivados/                     ← lo genera el notebook 02 (cachés CSV)
    └── snapshots/                         ← automático (scripts/snapshot_gbfs.py)
        ├── station_status_<UTC>.json
        └── system_alerts_<UTC>.json       (mismo <UTC> que su station_status)
```

`<UTC>` tiene el formato `YYYYMMDDTHHMMSSZ` (por ejemplo `20261201T195209Z`).

### Cómo obtener cada fuente

| carpeta | fuente | cómo se obtiene |
|---|---|---|
| `datahistorica/` | [Ecobici: datos abiertos](https://ecobici.cdmx.gob.mx/datos-abiertos/), sección **"Información Histórica"** | **A mano.** Descarga un CSV por mes (la página los agrupa por año, de 2010-02 a la fecha) y guárdalo **con el nombre original**. El notebook 02 reconoce las 5 convenciones de nombre, incluidos los meses en español y los sufijos `-1`, `_2`. La exploración usó de 2020-01 a 2026-10 (falta 2025-04). |
| `data/raw/*.json` | [GBFS Ecobici](https://gbfs.mex.lyftbikes.com/gbfs/gbfs.json) | **Automático** al correr `notebooks/01_ecobici_gbfs.ipynb`. Si ya hay una copia, la reutiliza; nunca consulta el mismo feed más de una vez por minuto. |
| `data/snapshots/` | GBFS (`station_status` + `system_alerts`) | **Automático** con `.venv/bin/python scripts/snapshot_gbfs.py`. Cada corrida guarda un par con el mismo timestamp. |
| `data/raw/simat/` | [SIMAT, red RAMA](http://www.aire.cdmx.gob.mx/rama.php) | **Automático** al correr `notebooks/03_simat.ipynb`. Baja una sola vez `descargas/Opendata/Bases_publicas/RAMA/25RAMA.zip` y el PDF de especificación, y escribe un manifest con el SHA-256. |
| `data/raw/mapa_base/` | [OpenStreetMap](https://www.openstreetmap.org/copyright) (mosaicos) | **Automático** al correr el mapa del notebook 01 (`contextily`). Se descarga una sola vez y se identifica con un `User-Agent` del proyecto, como exige la [política de uso de mosaicos de OSM](https://operations.osmfoundation.org/policies/tiles/). © OpenStreetMap contributors. |
| `data/raw/derivados/` | `datahistorica/` | **Automático** al correr `notebooks/02_ecobici_historico.ipynb` (tarda ~10 min la primera vez). Con `RECALCULAR = True` se regenera. |

> **Licencia de los viajes históricos:** la página de datos abiertos de Ecobici no declara una licencia de uso,
> así que este repo **no redistribuye** los CSV: cada quien los descarga de la fuente oficial.

> **SIMAT:** el CSV anual (`opendata/anuales_horarios_gz/...`) ya no está publicado (404). Si el ZIP cambia de
> versión, el SHA-256 del manifest no coincidirá con el nuevo archivo; ver `docs/EXPLORACION.md`.

## Cómo correrlo

Requiere Python 3.12.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 1. descargar a mano los viajes históricos a datahistorica/ (ver "Datos" arriba)

# 2. abrir los notebooks (01 y 03 descargan sus datos solos)
.venv/bin/jupyter notebook notebooks/

# guardar un snapshot de station_status + system_alerts (máx. 1 vez por minuto)
.venv/bin/python scripts/snapshot_gbfs.py
```

Los notebooks guardan cada respuesta de la API en `data/raw/` y, al re-ejecutarse, usan esa copia local
en lugar de volver a consultar el servicio.

## Visión a largo plazo

Mapa de cobertura de señal LoRa de la Ciudad de México construido a partir de recorridos en bicicleta,
con predicción de señal mediante ML y un servidor MCP para agentes de IA.
