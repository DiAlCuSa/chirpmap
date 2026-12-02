# Diseño del reporte diario

Arquitectura del reporte diario de la CDMX (Ecobici, y calidad del aire cuando haya una fuente en tiempo real).
Se basa en lo aprendido en la exploración: [`EXPLORACION.md`](EXPLORACION.md) (hallazgos, validaciones I/G/V/S) y
[`NOTEBOOKS.md`](NOTEBOOKS.md) (cómo se obtuvo cada dato).

**Estado:** decisiones tomadas el 2026-12-01 y revisadas el mismo día (conexión a Ollama, autonomía gradual del
merge, MVP y compactación diaria). Ninguna parte está implementada todavía; el orden de trabajo está en
[Fases de implementación](#fases-de-implementación), empezando por el [MVP](#mvp-primer-reporte-publicado).

Contenido:
1. [Resumen de decisiones](#resumen-de-decisiones)
2. [Arquitectura](#arquitectura)
3. [Decisiones](#decisiones) (1–8)
4. [Fases de implementación](#fases-de-implementación) (incluye el MVP)
5. [Pendientes por verificar](#pendientes-por-verificar)

---

## Resumen de decisiones

| # | tema | decisión |
|---|---|---|
| 1a | frecuencia de snapshots | **cada hora** (minuto :17) |
| 1b | almacenamiento | **rama huérfana `data`** con **un Parquet por día**; las horas del día en curso esperan en una rama temporal `data-buffer` que se vacía al compactar |
| 2 | retrasos y saltos de Actions | **tolerante + redundante**: ventana de ±90 min, 3 disparos idempotentes, `workflow_dispatch` |
| 3a | calidad del aire | **investigar una fuente horaria** antes de fijar métricas; el reporte arranca solo con Ecobici |
| 3 | métricas | **foto actual + dinámica del día anterior**, siempre sobre `operativa_fresca` y con su base *n* |
| 4 | anomalías | **umbrales fijos** desde el día 1 → **mediana ± k·MAD** con ≥ 4 semanas de histórico |
| 5 | paso con el LLM | **JSON estructurado con marcadores**: el modelo nunca escribe cifras |
| 6 | flujo del PR | **PR diario con autonomía gradual**: al inicio, merge **siempre manual** registrando cada corrección; el merge automático se activa cuando las validaciones atrapan lo que atrapaba la revisión humana |
| 7 | GitHub Pages | **sitio estático** con texto, tarjetas, mapa PNG y gráfica; archivo por fecha |
| 8a | credenciales | **secretos de un environment `reporte`** restringido a `main` |
| 8b | modelo y conexión | **modelo propio en Ollama**, **con autenticación** y escuchando **solo en la tailnet**; el runner entra con **llave efímera de Tailscale** y una **ACL** que solo abre el puerto de Ollama |
| 8b | si Ollama falla | **reporte parcial** sin texto + `requiere-revision`; los reintentos vuelven a intentar |
| 8b | límites | **tope de tokens de entrada y salida + timeout de 3 min + máximo 2 intentos** |
| — | hora del reporte | **~08:00 CDMX** (cron 14:17 UTC, reintentos 15:17 y 16:17 UTC) |

---

## Arquitectura

```
                 cada hora (:17)                          diario ~02:40 CDMX
GBFS Ecobici ──► workflow `snapshot` ──► rama `data-buffer` ──► workflow `compactar` ──► rama `data`
                 (valida G1–G5)          HH.parquet + HH.json    (24 horas → 1 archivo;    gbfs/AAAA/MM/DD.parquet
                                         del día en curso         vacía el buffer)          alertas/AAAA/MM/DD.json
                                                                                            info/AAAA/MM/DD.parquet
                                                                                                    │
                          diario 14:17 UTC (+15:17, +16:17) = ~08:00 CDMX                           │
                          workflow `reporte` ◄──────────────────────────────────────────────────────┘
                          │ 1. métricas: foto (último snapshot del buffer) + día anterior (archivo diario)
                          │ 2. anomalías (umbrales / MAD)
                          │ 3. texto: Ollama (con autenticación) vía Tailscale → JSON con marcadores → verificación
                          │ 4. mapa PNG + gráfica + reporte.md
                          ▼
                          PR `reporte/AAAA-MM-DD` → main
                          ├─ etapa de revisión: merge manual siempre + registro de correcciones
                          └─ etapa autónoma: se fusiona solo si pasa; si no, `requiere-revision`
                                          │ (push a main)
                                          ▼
                          workflow `pages` → GitHub Pages (sitio estático)
```

El [MVP](#mvp-primer-reporte-publicado) usa solo una parte de este flujo: la foto actual, sin buffer, sin compactación
y sin LLM.

Principios que vienen de la exploración:
- **Toda métrica de ocupación se calcula sobre `operativa_fresca`** y declara su base (*n*).
- **El estado de una estación sale de `is_renting` / `is_returning`**; `system_alerts` es solo contexto, se copia tal cual.
- **Los tiempos se guardan en UTC** y se convierten a `America/Mexico_City` solo para agrupar por día y mostrar.
- **Nada falla en silencio:** cada validación detiene el proceso o deja una advertencia visible en el reporte y en el PR.

---

## Decisiones

### 1. Frecuencia de snapshots y almacenamiento

**Contexto.** Un `station_status` pesa ~166 KB en JSON (677 estaciones). La línea base necesita meses de historia,
y GitHub Actions retrasa los `cron` (5–30 min es común).

**1a. Frecuencia**

| opción | a favor | en contra |
|---|---|---|
| **Cada hora** ✅ | 24 fotos/día bastan para la dinámica del día (picos de 8 h y 18 h); un retraso de 20 min no cambia el análisis | no capta vaciados de minutos |
| Cada 15 min | capta rebalanceos (vimos −20 bicis en 45 min) | intervalos irregulares por los retrasos; ~4× datos y minutos de Actions |
| Pocas veces fijas | barato y simple | sin dinámica del día; un salto deja un hueco grande |

**1b. Dónde se guardan**

| opción | a favor | en contra |
|---|---|---|
| **Rama `data` + Parquet** ✅ | gratis, versionado, sin secretos extra; `main` queda limpio | el repo crece; git no es ideal para binarios |
| Releases mensuales | no infla git; permanente | más plomería; el mes en curso vive en otro lado |
| R2 / S3 | escala sin límite | cuenta, secretos y posible costo |

**Diseño resultante: un Parquet por día**

Dos ramas huérfanas (sin historia en común con `main`):

```
data-buffer/                       # TEMPORAL: solo el día en curso; se reinicia en cada compactación
  gbfs/HH.parquet                  # station_status normalizado de esa hora (HH = hora UTC real)
  alertas/HH.json                  # system_alerts tal cual (bytes del servidor)
  info.parquet                     # station_information del día

data/                              # PERMANENTE: un archivo por día, nunca se reescribe
  gbfs/AAAA/MM/DD.parquet          # las ~24 horas del día CDMX, 677 filas por hora
  alertas/AAAA/MM/DD.json          # las alertas de cada hora, en una lista con su snapshot_utc
  info/AAAA/MM/DD.parquet          # station_information del día
  mapa_base/                       # mosaicos OSM en caché (ver decisión 7)
```

- **Por qué dos ramas:** git guarda en su historia todo lo que alguna vez se commiteó. Si las horas se commitearan
  en `data` y se borraran al compactar, la historia las conservaría igual y el repo crecería el doble.
  En `data-buffer` las horas se commitean una por una; al compactar, la rama **se reinicia** (un commit huérfano
  nuevo, con *force push*). Así su historia vieja deja de estar referenciada y git la elimina. En `data` solo
  entra el archivo diario, **una vez por día**, sin reescrituras.
- **Workflow `compactar`** (diario, ~02:40 CDMX, con margen por si el snapshot de las 23 h llega tarde):
  1. toma del buffer las horas que pertenecen al día CDMX anterior;
  2. valida: sin horas duplicadas, todas las filas con el mismo esquema, `station_id` como `str`;
  3. escribe `gbfs/AAAA/MM/DD.parquet`, `alertas/AAAA/MM/DD.json` e `info/AAAA/MM/DD.parquet` en `data`
     y registra en el commit cuántas horas tuvo el día (cobertura D1);
  4. **solo después de que el push a `data` termina bien**, reinicia `data-buffer` conservando las horas del día
     nuevo que ya hubieran llegado.

  Si el paso 3 falla, el buffer **no se toca** y el siguiente intento vuelve a empezar desde ahí.
- **Idempotencia:** si `data` ya tiene el archivo del día, `compactar` no hace nada. Si el workflow `reporte` no
  encuentra el archivo del día anterior, corre la compactación antes de calcular.
- **Foto actual:** el workflow `reporte` la toma del último `HH.parquet` del buffer.
- Columnas del Parquet de `gbfs`: `snapshot_utc`, `feed_last_updated_utc`, `station_id` (str), `num_bikes_available`,
  `num_bikes_disabled`, `num_docks_available`, `num_docks_disabled`, `is_installed`, `is_renting`, `is_returning` (bool),
  `last_reported_utc`. `short_name`, `capacity` y coordenadas salen de `info/` al unir (G2, G4).
- El JSON crudo de `station_status` **no** se guarda (tamaño). Si una validación falla, el crudo se sube como
  *artifact* del workflow (7 días) para depurar.
- `concurrency` compartida entre `snapshot` y `compactar` para que nunca escriban al buffer al mismo tiempo.
- **Tamaño estimado, no medido:** al juntar las 24 horas, los IDs y los valores repetidos comprimen mejor que en
  archivos sueltos; del orden de decenas de MB por año. Se mide en la fase de snapshots.
- **Alternativa descartada:** guardar las horas como *artifacts* de Actions y compactarlas desde ahí. Evita la rama
  temporal, pero obliga a buscar artifacts de otras corridas por API, y no se pueden inspeccionar tan fácil como una rama.

### 2. Tolerancia a retrasos y saltos de GitHub Actions

| opción | a favor | en contra |
|---|---|---|
| **Tolerante + redundante** ✅ | sin dependencias externas; un salto no deja el día sin reporte | más lógica de idempotencia |
| Solo tolerante | lo más simple | si se salta el cron del reporte, no hay reporte hasta dispararlo a mano |
| Disparador externo | puntual | un servicio externo más y un token con permisos sobre el repo |

**Diseño resultante**
- **Minutos poco usados** (`:17`), lejos de la congestión de `:00`.
- **Snapshot:** se guarda con su **hora real** (`snapshot_utc`), no con la hora programada; la hora de la ruta (`HH`)
  es la hora UTC real de la descarga.
- **Reporte:** tres disparos (14:17, 15:17 y 16:17 UTC) + `workflow_dispatch`. **Idempotente:** si el reporte de la
  fecha ya existe en `main` o tiene un PR abierto, la corrida termina sin hacer nada.
- **Foto actual:** el snapshot más reciente con antigüedad ≤ **90 min** a la hora de la corrida. Si no hay ninguno → reporte parcial (decisión 6).
- **Día anterior:** se cuentan los snapshots disponibles de las 24 horas CDMX. Con < 18 → la dinámica del día se marca
  como "cobertura insuficiente" y se reporta sin anomalías.
- **Desactivación por inactividad:** GitHub apaga los workflows programados de repos públicos tras 60 días sin actividad.
  Los PR diarios fusionados a `main` deberían contar como actividad; **se verifica en la fase 3**.

### 3a. Calidad del aire: fuente en tiempo real

| opción | a favor | en contra |
|---|---|---|
| **Investigar fuente horaria** ✅ | el reporte tendría el aire del día | trabajo extra; puede requerir scraping o una API key |
| ZIP mensual (`26RAMA.zip`) | fuente oficial ya explorada | no es información del día |
| Sin aire por ahora | lo más simple | se pierde la mitad de la idea |

**Diseño resultante:** el reporte **arranca solo con Ecobici**. La fase 10 explora candidatas (página "última hora" del
SIMAT, OpenAQ u otra) con el mismo método de la exploración; según lo que salga, se agregan métricas de aire en la fase 11.

### 3. Métricas del reporte

| opción | a favor | en contra |
|---|---|---|
| **Foto + dinámica del día** ✅ | aprovecha los 24 snapshots; menos dependiente de la hora | más métricas que validar |
| Solo foto | ya probada en el notebook 01 | depende mucho de la hora (vacías 17.8 % → 12.6 % en 2 h) |
| Foto + día + mensual | más completo | requiere descargar CSV sin licencia; es más bien un reporte mensual |

**Definiciones** (todas con su base *n* en el JSON de métricas):

| id | métrica | definición | base | validación |
|---|---|---|---|---|
| F1 | estaciones por grupo | `operativa_fresca` / `operativa_stale` / `no_operativa` (stale = `last_reported` ≥ 60 min antes del `last_updated` del feed) | total de estaciones | los grupos suman el total (G7) |
| F2 | % vacías | `num_bikes_available == 0` | `operativa_fresca` | n > 0 |
| F3 | % llenas | `num_docks_available == 0` | `operativa_fresca` | n > 0 |
| F4 | % capacidad no funcional | Σ(`bikes_disabled` + `docks_disabled`) / Σ `capacity` | `operativa_fresca` | suma de anclajes = capacidad (G6, advierte) |
| F5 | ocupación mediana | nominal: `bicis / capacity`; funcional: `bicis / (bicis + anclajes libres)` | `operativa_fresca` | 0–100 % |
| F6 | alertas | `summary` + `description` tal cual | — | lista (puede estar vacía) |
| D1 | cobertura del día | snapshots con dato / 24 | horas CDMX del día anterior | < 18 → "cobertura insuficiente" |
| D2 | % estación-horas vacías | estación-horas con 0 bicis / estación-horas en `operativa_fresca` | estación-horas frescas | n > 0 |
| D3 | % estación-horas llenas | igual con 0 anclajes libres | estación-horas frescas | n > 0 |
| D4 | estaciones crónicamente vacías | vacías en ≥ 50 % de sus horas frescas, con ≥ 12 horas frescas | estaciones con ≥ 12 h frescas | lista con `short_name` (str) y nombre |
| D5 | hora con más vacías | hora CDMX con el mayor % de estaciones frescas vacías | por hora | — |
| D6 | estaciones con más horas sin dato confiable | top 5 por horas en `stale` o `no_operativa` | 24 h | — |

Las fórmulas son las del notebook 01 (`clasificar()`, `resumen_gbfs`) y se reutilizan como código con pruebas (fase 1).

### 4. Línea base y anomalías

| opción | a favor | en contra |
|---|---|---|
| **Umbrales fijos → estadística** ✅ | avisa desde el día 1; mejora sola con el tiempo | los umbrales iniciales son una estimación |
| Sin anomalías al inicio | lo más honesto | el primer mes no avisa de nada |
| Línea base desde viajes | demanda esperada desde el día 1 | no sirve para la ocupación; depende de la descarga manual |

**Diseño resultante**
- **Etapa A (menos de 28 días de histórico):** umbrales absolutos sacados de la exploración. Los valores observados
  el 2026-12-01 están entre paréntesis:
  - `operativa_stale` > 5 % del total (1.8–3.7 %);
  - `no_operativa` > 5 % del total (3.4 %);
  - F2 vacías > 25 % de las frescas (12.6–17.8 %);
  - D2 > 25 % de las estación-horas;
  - D1 < 18 snapshots.
- **Etapa B (≥ 28 días):** para cada métrica, la mediana y la MAD del **mismo día de la semana** en las últimas
  4 semanas. Es anomalía si |valor − mediana| > k·MAD (k = 3 inicial; con MAD = 0 se usa el umbral de la etapa A).
- El JSON de métricas y el reporte dicen **qué método se usó** ("umbral fijo" o "comparado con las últimas 4 semanas").

### 5. El paso con el LLM

| opción | a favor | en contra |
|---|---|---|
| **Marcadores + JSON estructurado** ✅ | los números no pueden estar mal por construcción | el prompt tiene que enseñar los marcadores |
| Texto libre + verificación | texto más natural | comparar formatos de números es frágil |
| Plantilla + LLM solo contexto | riesgo mínimo | suena a plantilla; el LLM aporta poco |

**Entrada.** El `dict` de métricas (F1–F6, D1–D6, anomalías, método y cobertura) como JSON. Cada valor lleva una
**clave de marcador** (por ejemplo `F2.pct`, `D4.estaciones.0.nombre`). Las instrucciones dicen:
- usar solo los marcadores que existen;
- no escribir ningún dígito;
- mencionar todas las anomalías;
- copiar las alertas sin interpretarlas;
- límite de extensión.

**Salida** (esquema JSON fijo):
```json
{
  "titulo": "texto sin dígitos, con {marcadores}",
  "parrafos": ["...", "..."],
  "anomalias_mencionadas": ["F2", "D1"]
}
```

**Verificación** (en código, antes de publicar):
1. La respuesta es JSON válido y cumple el esquema.
2. Cada `{marcador}` existe en el `dict`.
3. **No hay dígitos fuera de los marcadores** (regex `[0-9]` sobre el texto sin marcadores). Los nombres de estación
   también son marcadores (`CE-271-272` tiene dígitos).
4. `anomalias_mencionadas` incluye todas las anomalías detectadas.
5. Longitud dentro del límite.

Si algo falla → **un reintento** con la lista de errores. Si vuelve a fallar → reporte parcial (sin texto) +
`requiere-revision`. El código sustituye los marcadores con formato es-MX (un decimal, `%`, separador de miles).

### 6. Flujo del PR

| opción | a favor | en contra |
|---|---|---|
| PR diario, se fusiona solo si pasa | registro diario visible; revisión solo cuando hace falta | confía en las validaciones desde el día 1 |
| Commit directo, PR por excepción | menos ruido | se pierde el registro diario |
| PR diario, siempre revisión manual | máximo control | tarea diaria; sin revisión no se publica |
| **Autonomía gradual** ✅ | empieza con revisión manual y gana autonomía con evidencia | las primeras semanas son tarea diaria |

**Decisión: autonomía gradual.** El merge automático no se activa por calendario, sino cuando hay evidencia de que
las validaciones atrapan lo mismo que atrapaba la revisión humana.

**Qué incluye el PR** (rama `reporte/AAAA-MM-DD`, carpeta `reportes/AAAA-MM-DD/`):
`reporte.md`, `metricas.json`, `mapa.png`, `horas_vacias.png` y `meta.json` (cobertura, snapshots usados, modelo,
tokens, duración, validaciones, advertencias y método de anomalías).

**Etiquetas que pone el workflow** (en las dos etapas):

| situación | etiquetas |
|---|---|
| todo pasa, sin advertencias | `reporte-diario` |
| hay anomalías (el dato es real) | `reporte-diario`; las anomalías van en el texto y en las tarjetas (no es un error) |
| advertencias: G3/G6, D1 < 18, el LLM necesitó reintento | `requiere-revision` |
| no hay texto (Ollama no responde o falla la verificación) | `reporte-parcial` + `requiere-revision`: métricas, mapa y gráfica sin texto |
| no hay foto actual (sin snapshot ≤ 90 min) pero sí día anterior | `reporte-parcial` + `requiere-revision` |
| validación crítica falla (G1, G2, G4, G5) o no hay datos del día | **no hay PR**: se abre o actualiza un issue `reporte no generado AAAA-MM-DD` |

**Etapa 1: revisión (desde el MVP).** Ningún PR se fusiona solo. Cada día:
1. Se revisa el PR (texto, tarjetas, mapa, gráfica) contra una lista de comprobación en la plantilla del PR.
2. Si algo se corrige o se rechaza, se registra una fila en **`docs/REGISTRO_REVISION.md`**:

   | fecha | PR | qué se corrigió | categoría | ¿las validaciones lo marcaron? | validación que lo atraparía |
   |---|---|---|---|---|---|
   | 2026-12-15 | #23 | el texto llamó "llena" a una estación con bicis dañadas | texto engañoso | no | regla nueva en el prompt + revisión de F3 vs F4 |

   Categorías iniciales: *número incorrecto*, *texto engañoso*, *dato faltante*, *visual*, *estación mal identificada*, *otra*.
   Los días sin correcciones también se anotan ("sin correcciones"), para saber cuántos reportes se revisaron.
3. Cada fila con "no" se convierte en trabajo: se agrega la validación que la habría atrapado, con una prueba
   construida con los datos de ese día.
4. Se fusiona a mano.

**Criterio para pasar a la etapa 2** (propuesta, ajustable):
- **Cobertura de categorías:** cada categoría que apareció en el registro tiene al menos una validación automática,
  y al volver a correr las validaciones sobre los días registrados, esos días salen con `requiere-revision`.
- **Racha limpia:** en los últimos **14 reportes revisados**, ninguna corrección quedó fuera de las validaciones
  (todas las filas de esos días dicen "sí" o "sin correcciones").

**Etapa 2: autónoma.** El workflow fusiona solo los PR que salen con `reporte-diario` sin `requiere-revision`.
Los demás esperan revisión, y se sigue registrando cualquier corrección.
**Regreso a la etapa 1:** si aparece una corrección que las validaciones no marcaron, el merge automático se
apaga (una variable del repo, `AUTO_MERGE=false`) hasta que haya una validación para ese caso y otra racha limpia.

**Nota técnica.** Un PR abierto con el `GITHUB_TOKEN` **no dispara otros workflows**, así que las validaciones
corren en el mismo job, y en la etapa 2 el propio workflow fusiona con `gh pr merge --squash`. Si la protección de
`main` exigiera *status checks*, esos checks nunca correrían en estos PR: la protección no debe exigirlos para
`reportes/**`, o el workflow usa un token de GitHub App (se decide al activar la etapa 2).

### 7. GitHub Pages

| opción | a favor | en contra |
|---|---|---|
| **Sitio estático con imágenes** ✅ | reutiliza lo hecho; se ve en cualquier navegador | sin interactividad |
| Interactivo (Leaflet + JS) | mejor para portafolio | más frontend; los mosaicos los pide cada visitante |
| Solo markdown | mínimo trabajo | sin mapas ni gráficas |

**Diseño resultante**
- Workflow `pages` en cada push a `main`: un script de Python genera HTML (plantillas Jinja2, que ya viene con
  Jupyter) y lo despliega con las acciones oficiales de Pages.
- **Portada (`index.html`, último reporte):**
  - título y texto del día;
  - **tarjetas** F1–F5 y D2 con su base *n* y marca de anomalía;
  - mapa de ocupación (PNG sobre OpenStreetMap, © OpenStreetMap contributors);
  - gráfica de % de estaciones vacías por hora del día anterior;
  - alertas tal cual;
  - cobertura, método de anomalías y fuentes.
- **Archivo:** una página por fecha y un índice.
- **Mosaicos del mapa:** el área es fija, así que se descargan una vez (con el `User-Agent` del proyecto, como exige
  la política de OSM) y se guardan en `data/mapa_base/`; se refrescan como mucho una vez al mes.
- Lo interactivo (Leaflet) queda como mejora posterior.

### 8. Secretos, modelo y límites

**8a. Credenciales**

| opción | a favor | en contra |
|---|---|---|
| **Secretos de environment** ✅ | solo el workflow en `main` los ve; nunca PRs de forks | hay que crear el environment |
| Secretos de repositorio | lo más simple | cualquier workflow de cualquier rama los lee |
| Federación de identidad | sin secretos de larga duración | más configuración |

Environment **`reporte`**, con política de despliegue limitada a la rama `main`:

| nombre | tipo | uso |
|---|---|---|
| `TS_OAUTH_CLIENT_ID` / `TS_OAUTH_SECRET` (o `TS_AUTHKEY`) | secreto | unir el runner a la tailnet como nodo **efímero** con etiqueta `tag:ci` |
| `OLLAMA_URL` | secreto | dirección de Ollama dentro de la tailnet (no es pública, pero no se publica) |
| `OLLAMA_TOKEN` | secreto | credencial de la autenticación de Ollama |
| `OLLAMA_MODEL` | variable | nombre del modelo en Ollama |

Ningún paso imprime secretos y solo el paso del LLM los recibe.

**8b. Modelo y conexión: Ollama propio con autenticación, solo en la tailnet**

**Riesgos de depender de un Ollama propio**

| riesgo | qué pasa | mitigación |
|---|---|---|
| **PC apagada, suspendida o reiniciándose** a las 08:00 CDMX | no hay texto ese día | reporte parcial + reintentos a las 15:17 y 16:17 UTC; el registro de revisión muestra cuántos días pasa |
| **Modelo no cargado en memoria** | la primera llamada tarda más (decenas de segundos) y puede chocar con el timeout | timeout de 180 s; se puede pedir a Ollama que mantenga el modelo cargado (`keep_alive`) |
| **Acceso del runner a la tailnet** | el runner es una máquina compartida de GitHub; si un workflow se compromete (dependencia maliciosa, workflow alterado), quien lo controle entra a la tailnet | nodo **efímero** `tag:ci`; **ACL** que solo permite el puerto de Ollama; **Ollama con autenticación**, así que estar en la tailnet no basta para usarlo; secretos solo en el environment de `main` |
| **Credenciales que caducan** | la llave o el cliente OAuth de Tailscale vencen; el token de Ollama puede filtrarse | rotación programada; si falla la conexión, reporte parcial e issue |
| **Servicios externos caídos** | Tailscale o el proveedor de internet de la PC fallan | igual que con la PC apagada |

**Opciones comparadas**

| opción | a favor | en contra |
|---|---|---|
| Runner self-hosted en la PC | Ollama en `localhost`; nada se expone | en repo público, un PR de un fork podría ejecutar código en la PC; si la PC está apagada, el job se queda en cola |
| **Tailscale con llave efímera + ACL al puerto de Ollama** ✅ | sin costo por token; nada expuesto a internet; el runner solo ve un puerto | si la PC está apagada no hay texto; un workflow comprometido llegaría hasta ese puerto (por eso la autenticación) |
| API de Claude + Ollama como comparación | disponible aunque la PC esté apagada; la comparación puede correr en la PC sin que GitHub entre a la red | costo por token (~$2/mes estimado con Claude Opus 5.5); otra credencial que cuidar |

**Decisión: Tailscale, con dos protecciones extra**
- **Ollama con autenticación:** cada llamada lleva `OLLAMA_TOKEN`. Estar en la tailnet no basta para usar el modelo.
  El mecanismo exacto (un proxy con token delante de Ollama o la autenticación que soporte la versión instalada)
  se fija y se prueba en la fase del LLM.
- **Ollama escucha solo en la interfaz de Tailscale** de la PC (no en `0.0.0.0` ni en la red local), así que solo
  responde a dispositivos de la tailnet.
- El workflow se une con la acción oficial de Tailscale como nodo **efímero** `tag:ci`, y la **ACL** permite a
  `tag:ci` llegar **solo** al puerto del servicio de Ollama en la PC. El nodo desaparece al terminar el job.
- **Riesgo que queda: la PC apagada.** Se acepta: ese día sale el reporte parcial.

**Si Ollama no responde: reporte parcial**

| opción | a favor | en contra |
|---|---|---|
| **Reporte parcial sin texto** ✅ | sin costo ni terceros; los reintentos lo recuperan | algunos días sin texto |
| Respaldo con la API de Anthropic | casi siempre hay texto | dos proveedores; el estilo varía |
| Plantilla determinista | siempre hay texto | suena a plantilla |

**Límites por corrida**

| opción | a favor | en contra |
|---|---|---|
| **Topes de tokens + timeout** ✅ | protege el servidor de respuestas que se enredan | un tope muy bajo puede cortar el JSON (se detecta y cuenta como fallo) |
| Solo timeout | lo más simple | el modelo puede ocupar el servidor hasta el timeout |

- **Entrada:** se estima antes de llamar (caracteres / 4); si pasa de **~6,000 tokens**, se aborta sin llamar.
- **Salida:** `num_predict` = **1,500 tokens**.
- **Tiempo:** timeout de **180 s** por llamada; **máximo 2 intentos** (el reintento de la verificación cuenta).
- **Registro:** `meta.json` guarda los tokens reales que reporta Ollama (`prompt_eval_count`, `eval_count`), la duración y el modelo.

---

## Fases de implementación

Cada fase es **un PR pequeño**, revisable por sí solo, y deja el repo funcionando. El orden prioriza llegar primero
a un reporte publicado (el MVP) y después completar el diseño pieza por pieza.

### MVP: primer reporte publicado

**Objetivo:** el camino más corto a un reporte visible en GitHub Pages, generado por un workflow.

**Qué incluye**
- **Solo la foto actual** (F1–F6): un snapshot de GBFS tomado por el mismo workflow del reporte. No necesita
  historia, buffer ni compactación.
- Mapa de ocupación (PNG sobre OSM) y tarjetas con las métricas y su base *n*. Como la rama `data` todavía no existe,
  los mosaicos del mapa se guardan con `actions/cache` (llave: proveedor + zoom + área) y pasan a `data/mapa_base/` en la fase 5.
- **Texto de plantilla determinista**, sin LLM: frases fijas con los mismos marcadores que usará el LLM, así que la
  sustitución y el formato de números ya quedan probados.
- PR diario con **merge manual** (etapa 1 de la decisión 6) y `docs/REGISTRO_REVISION.md` desde el primer día.
- Sitio estático mínimo: portada con el último reporte y una lista de fechas.

**Qué deja para después:** snapshots horarios y dinámica del día (D1–D6), anomalías, LLM, merge automático y aire.

**Listo cuando:** un reporte generado por el workflow programado, revisado y fusionado a mano, se ve en la URL
pública de GitHub Pages.

### Orden de fases

| fase | PR | contenido | listo cuando |
|---|---|---|---|
| 0 | `diseno-reporte` | este documento | aprobado |
| **1 · MVP** | `paquete-base` | paquete `chirpmap/` con la lógica de la exploración: descarga de GBFS, normalización, `clasificar()`, validaciones G1–G7, métricas **F1–F6**; `pyproject.toml`; **pruebas** con JSON de ejemplo (recortados de `data/raw/`); CI con `pytest` | `pytest` pasa en local y en CI; F1–F6 de un snapshot real coinciden con el notebook 01 |
| **2 · MVP** | `render-reporte` | mapa PNG (mosaicos OSM en caché), `reporte.md` con texto de plantilla y marcadores, `metricas.json`, `meta.json`; CLI `python -m chirpmap.reporte --salida reportes/AAAA-MM-DD/` | los archivos de una fecha se generan en local |
| **3 · MVP** | `workflow-reporte` | workflow `reporte` (14:17 UTC + reintentos, idempotente): snapshot → métricas → render → PR con etiquetas o issue; plantilla del PR con la lista de comprobación; `docs/REGISTRO_REVISION.md`; environment `reporte` | llegan PR diarios que se revisan y fusionan a mano |
| **4 · MVP** | `pages` | sitio estático (portada con el último reporte, tarjetas, mapa, lista de fechas) y workflow `pages` en cada push a `main` | **🎯 MVP: el primer reporte está publicado en GitHub Pages** |
| 5 | `snapshots-horarios` | workflow `snapshot` cada hora → `data-buffer`; workflow `compactar` diario → `data/…/DD.parquet`; validaciones de compactación; **medir el tamaño real** | una semana de archivos diarios, con cobertura anotada, sin huecos inesperados |
| 6 | `dinamica-del-dia` | métricas **D1–D6** desde `data`, gráfica de % de vacías por hora, anomalías de la **etapa A** (umbrales fijos); se agregan al reporte y al sitio | el reporte cubre el día anterior completo |
| 7 | `texto-llm` | Ollama con autenticación vía Tailscale (nodo efímero + ACL); prompt, esquema JSON, verificación de marcadores, límites y reintento; si falla, se usa el texto de plantilla o el reporte parcial; **verificar que el modelo cumple el esquema** (`format`) | 7 días seguidos con texto verificado, o fallos marcados como `requiere-revision` |
| 8 | `merge-automatico` | etapa 2 de la decisión 6: el workflow fusiona solo con `AUTO_MERGE=true`; se apaga solo si aparece una corrección no detectada. **Se abre cuando se cumple el criterio**, no en una fecha fija | criterio de la decisión 6 cumplido y documentado con el registro |
| 9 | `linea-base` | anomalías de la **etapa B** (mediana ± k·MAD, mismo día de la semana) con ≥ 28 días en `data` | el reporte dice "comparado con las últimas 4 semanas" |
| 10 | `explorar-aire-tiempo-real` | notebook `04_aire_tiempo_real`: candidatas de fuente horaria, formato, latencia, cobertura y términos de uso | decisión documentada sobre la fuente de aire |
| 11 | `metricas-aire` | (si la fase 10 encuentra fuente) métricas de aire en el reporte, con las validaciones S1–S10 adaptadas | el reporte incluye calidad del aire del día |

**Dependencias:** 1 → 2 → 3 → 4 (MVP). Después, 5 → 6 → 9, y 7 puede ir en paralelo con 5–6. 8 depende de que
exista el registro (fase 3) y de que se cumpla el criterio. 10 → 11 son independientes de Ecobici.

---

## Pendientes por verificar

Se resuelven en la fase indicada y se anotan aquí:

- Si los PR diarios fusionados a mano cuentan como **actividad** para la regla de 60 días (fase 3).
- **Tamaño real** del Parquet diario y del crecimiento de `data`; que el reinicio de `data-buffer` libere espacio (fase 5).
- **Modelo concreto en Ollama**, su versión, el mecanismo de **autenticación** y si respeta el esquema JSON vía `format` (fase 7).
- Configuración de **Tailscale**: OAuth client o auth key, etiqueta `tag:ci`, ACL al puerto de Ollama, Ollama escuchando solo en la interfaz de Tailscale (fase 7).
- Si conviene un **token de GitHub App** para fusionar PRs con la protección de `main` activa (fase 8).
- **Umbrales** de la etapa A, revisados con las primeras 2–4 semanas de datos propios (fases 6 y 9).
- **Números del criterio** de autonomía (14 reportes en racha limpia), revisados con el registro (fase 8).
- **Fuente de calidad del aire** en tiempo real (fase 10).

Las preguntas abiertas de la exploración que siguen vigentes están en [`EXPLORACION.md` § 4](EXPLORACION.md#4-preguntas-abiertas).
