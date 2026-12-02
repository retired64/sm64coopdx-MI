# Catálogo R2 de 1,342 mods y actualización explícita

Fecha: 2026-12-01. Rama: `mi-main`. Estado: integración local preparada,
sin commit ni push. La prueba física en Android sigue pendiente.

Este documento describe la adaptación del fork MI para usar la base de datos
publicada en Cloudflare R2 y para actualizarla desde el juego sin recompilar el
APK. Sustituye, para el estado actual, al modo incluido exclusivo descrito en
[INCLUDED_ONLY_BUILD.md](INCLUDED_ONLY_BUILD.md).

## Decisión

Se mantienen dos caminos:

1. **Incluido:** una SQLite ligera generada desde el catálogo actual de R2,
   embebida en `libmain.so`. Es la fuente de arranque y el fallback offline.
2. **Remoto explícito:** el botón `Actualizar catálogo` consulta el manifiesto
   público de R2, descarga la SQLite inmutable, la valida y la guarda en caché.
   Abrir el catálogo nunca hace red; solo este botón la hace.

No se usa el JSON schema 1 de `catalog-kotlin/v1` directamente en el parser MI,
ni la SQLite de `catalog-kotlin/v1`. El contrato remoto elegido es
`catalog-explorer/v1`, cuya SQLite ya es compatible con el lector nativo MI.

## Fuente y destinos

Catálogo fuente actual:

```text
https://mods-cdn.sm64cdpy.org/catalog-kotlin/v1/latest.json
https://mods-cdn.sm64cdpy.org/catalog-kotlin/v1/releases/ee20b72b21791de00fe09a4ba86fe02b3189cf6e500718bd05dd1c5fcd10fbd4/catalog.json
```

Base remota que consume el juego:

```text
https://mods-cdn.sm64cdpy.org/catalog-explorer/v1/latest.json
https://mods-cdn.sm64cdpy.org/catalog-explorer/v1/releases/77c18e5b8b02c9c76b6e52c1d1ab7d65c079aa502b1fa6ca189fe7543fc30200/catalog.db
```

Manifiesto actual:

```json
{
  "schema_version": 1,
  "selection_policy": "explorer-current-v1",
  "application_id": 1296646978,
  "database_schema": 1,
  "catalog_id": "sha256:3c52c414d6897488e81fe62d4126ecf14b2d883f3e15e7770ba29ed18c5b0d53",
  "generated_at": "2026-12-01T21:49:54.697942+00:00",
  "mod_count": 1342,
  "sqlite": {
    "url": "https://mods-cdn.sm64cdpy.org/catalog-explorer/v1/releases/77c18e5b8b02c9c76b6e52c1d1ab7d65c079aa502b1fa6ca189fe7543fc30200/catalog.db",
    "size_bytes": 10129408,
    "sha256": "77c18e5b8b02c9c76b6e52c1d1ab7d65c079aa502b1fa6ca189fe7543fc30200"
  }
}
```

## Por qué `catalog-explorer/v1` es compatible

La SQLite de Explorer tiene el mismo esquema base que la DB nativa MI:

```sql
metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL)
mods(ordinal, id, name, author, category, description, version, image_url)
translations(mod, locale, text)
versions(mod, ordinal, id, label, date, stamp, provider_date, resolved)
files(mod, version, ordinal, id, filename, label, role,
      recommended, requires_primary, url, status, size, sha256)
```

Además contiene `mod_media` y `mod_payloads`, que el lector MI ignora.

Comprobación con el lector nativo real, fuera del repositorio:

```text
status=MI_CATALOG_READY
mods=1342
files=1428
supported_files=1294
mods_with_supported=1294
mods_without_supported=48
EN/ES/PT: mismo resultado
application_id=1296646978
user_version=1
quick_check=ok
metadata: schema_version=2, catalog_status=complete, mod_count=1342
catalog_id=sha256:3c52c414...
files.status=available (1428/1428)
URLs bajo https://mods-cdn.sm64cdpy.org/ (1428/1428)
```

También se conservan las identidades. El mod 1 mantiene:

```text
version_id: source:315
file_id:    url:b7e7498b3c6edacf6d05
filename:   underworld.zip
```

Eso permite que los recibos existentes sigan comparándose por mod/versión/archivo.

## Catálogo incluido: generación

Se añadió `tools/mi/import_r2_catalog.py`. Convierte el JSON schema 1 de R2 al
contrato schema 2 que usa MI:

```text
schema_version: 1 → 2
catalog_status: añadir "complete"
catalog_id: recalcular sha256 sobre los mods transformados
file.url → file.mirror_url
file.size_bytes → file.mirror_size_bytes
añadir file.mirror_status = "available"
conservar file.sha256, file_id, filename, display_name, role,
           recommended, requires_primary
```

Comando reproducible:

```sh
python3 tools/mi/import_r2_catalog.py \
  https://mods-cdn.sm64cdpy.org/catalog-kotlin/v1/releases/ee20b72b21791de00fe09a4ba86fe02b3189cf6e500718bd05dd1c5fcd10fbd4/catalog.json
python3 tools/mi/embed_catalog.py
```

Resultado de esta integración:

```text
assets/mi/catalog.json
  schema_version: 2
  catalog_status: complete
  mod_count:      1342
  catalog_id:     sha256:8c30f6ea8722efef48f15d04b5ebb2015b675e5aa5e349502c5eb8a766f7a1e9
  bytes:          2,963,940
  sha256:         50a8af8f5f68afdf7bff1b029ff0654213e0cbf85f455c7e842a93ae73c29896

assets/mi/catalog.db
  application_id: 1296646978
  user_version:   1
  schema_version: 2
  catalog_status: complete
  mod_count:      1342
  versions:       1342
  files:          1428
  bytes:          3,039,232
  sha256:         46f47a1cccc444518a9063628f4cc9db443986a52da403b8d2c072a7dc740d46

src/pc/mod_integrations/mi_catalog_bundled.inc
  bytes: 12,441,925
```

La DB incluida es una proyección ligera: no copia `mod_payloads` ni `mod_media`.
Su tamaño es prácticamente igual al de la DB MI anterior (3,072,000 bytes), por
lo que el APK no crece como crecería al incrustar la DB de Explorer (10.1 MB).

`tools/mi/embed_catalog.py --check` sigue siendo la puerta de build y ahora valida
la nueva fuente y la nueva DB.

## Apertura y actualización

### Apertura

`mi_catalog_request_start()` usa modo base de datos:

1. Lee `catalog-mi-v2.cache`.
2. Si no existe o no es válida, lee `catalog-mi-v2.last-good`.
3. Si tampoco existe, carga la DB incluida.
4. No hace red.

### Actualización explícita

El botón `Actualizar catálogo` llama a `mi_catalog_request_refresh()`:

1. Publica la copia local/incluida mientras el worker sigue.
2. GET del manifiesto (`catalog-explorer/v1/latest.json`), máximo 16 KiB,
   sin redirecciones.
3. Valida `schema_version`, `selection_policy`, `application_id`,
   `database_schema`, `catalog_id`, `mod_count`, URL, tamaño y SHA-256.
4. GET de la SQLite, máximo 16 MiB, sin redirecciones.
5. Verifica tamaño y SHA-256.
6. La pasa a `mi_catalog_parse_database()`, que valida:
   cabecera SQLite, `application_id=1296646978`, `user_version=1`,
   `quick_check`, `metadata`, `schema_version=2`, `catalog_status=complete`,
   `catalog_id`, `mod_count`, ordinales, IDs, huérfanos, URLs, formatos,
   `requires_primary`, DynOS y versiones resueltas.
7. Compara el `catalog_id` y `mod_count` del manifiesto con la metadata de la DB.
8. Rechaza una reducción superior al 25 % frente al catálogo vigente.
9. Guarda la copia anterior como `.last-good`, escribe la nueva con un temporal,
   `fsync` y `rename` atómico.
10. Publica el snapshot a DJUI e invalida resultados de actualizaciones.

Un fallo de red, 404, hash, tamaño, esquema, conteo, cancelación, falta de espacio
o cierre conserva la copia anterior o la incluida. No se modifica la DB recibida.

## Caché

Namespace nuevo, separado del JSON viejo:

```text
<fs_writepath>/mi/catalog-mi-v2.cache
<fs_writepath>/mi/catalog-mi-v2.last-good
```

Cabecera:

```text
MI-CATALOG-DB-1 <savedAt> <sha256> <size>\n
<bytes de la SQLite>
```

La lectura verifica tamaño, SHA-256 y todas las invariantes de la DB. El CRC del
namespace JSON antiguo no se reutiliza para la DB.

## Interfaz

El encabezado del catálogo incorpora:

```text
Actualizar catálogo
```

Estados nuevos:

```text
REMOTE          = catálogo actualizado desde el CDN
REMOTE_FAILED   = no se pudo actualizar; se mantiene la copia anterior
CATALOG_STORAGE = la DB se cargó pero no se pudo guardar
```

Se conservan `BUNDLED`, `USING_SAVED`, `UPDATING`, `LOADING` y el filtro local
`Actualizaciones`. Las cadenas EN/ES/PT se regeneraron con
`tools/mi/embed_catalog.py`.

## Pruebas

Ejecutadas en local:

```text
python3 tools/mi/test_r2_import.py      PASS
python3 tools/mi/test_catalog.py        PASS
python3 tools/mi/test_requests.py       PASS
python3 tools/mi/test_updates.py        PASS
python3 tools/mi/test_install.py        PASS
python3 tools/mi/test_maintenance.py    PASS
python3 tools/mi/test_replacement.py    PASS
python3 tools/mi/test_thumbnails.py     PASS
python3 tests/mi/apk_test.py            PASS
git diff --check                        pendiente de la revisión final
```

`test_requests.py` cubre ahora:

- apertura local sin red;
- refresco de manifiesto + SQLite local;
- caché y reapertura;
- manifiesto inválido, hash incorrecto, DB corrupta, conteo incorrecto y 404;
- cancelación durante la descarga de la DB;
- el transporte JSON schema 2 antiguo, solo por URL explícita de prueba;
- `--live` contra `catalog-explorer/v1` real (opcional).

## Límites actuales

Con las reglas MI actuales (solo `.lua`/`.zip`, sin `requires_primary`, sin
categoría DynOS):

```text
1,342 mods
1,428 archivos
1,294 archivos instalables
1,294 mods con al menos un archivo instalable
48 mods sin archivo instalable
86 archivos requires_primary
21 archivos .rar
39 archivos en mods DynOS
```

Comparado con la DB MI anterior:

```text
MI anterior: 1,311 mods, 1,270 mods con archivo instalable, 41 sin
Explorer:    1,342 mods, 1,294 mods con archivo instalable, 48 sin
```

Ganancias y pérdidas:

- 32 mods nuevos aparecen y son instalables.
- 1 mod anterior ya no está: `1256`.
- 8 mods que antes tenían archivo instalable ahora no lo tienen:
  `1233, 1238, 1256, 1277, 1315, 1374, 1476, 570`.
- Neto: +24 mods con al menos un archivo instalable.
- El catálogo es current-only: una versión por mod. Se pierde el historial de
  versiones anterior.

`.rar`, `requires_primary` y DynOS siguen siendo limitaciones del instalador MI,
no del catálogo R2.

## Cambio futuro a `catalog-mi/v1`

La ruta remota acepta también un manifiesto con `selection_policy=mi-current-v1`
y DB bajo `catalog-mi/v1/releases/<sha>/catalog.db`. Para publicar una DB MI
ligera propia:

1. transformar el catálogo R2 con `import_r2_catalog.py`;
2. generar la DB con `build_catalog_db.py`;
3. validar con `test_catalog.py` y `test_r2_import.py`;
4. publicar `catalog-mi/v1/releases/<sha>/catalog.db` y después
   `catalog-mi/v1/latest.json`;
5. cambiar `CATALOG_MANIFEST_URL` en `mi_catalog_request.cpp` al manifiesto
   `catalog-mi/v1`.

La ventaja sería una descarga de ~3 MB en vez de ~10 MB. La DB de Explorer sigue
siendo válida como compatibilidad inmediata.

## Archivos modificados

```text
src/pc/mod_integrations/mi_catalog.cpp
src/pc/mod_integrations/mi_catalog.h
src/pc/mod_integrations/mi_catalog_database.inc
src/pc/mod_integrations/mi_catalog_request.cpp
src/pc/mod_integrations/mi_catalog_request.h
src/pc/mod_integrations/mi_catalog_panel.c
src/pc/mod_integrations/mi_catalog_bundled.inc
src/pc/mod_integrations/mi_catalog_strings.inc
tools/mi/import_r2_catalog.py
tools/mi/test_r2_import.py
tools/mi/test_requests.py
tests/mi/request_cli.cpp
tests/mi/catalog_database_test.cpp
assets/mi/catalog.json
assets/mi/catalog.db
lang/English.ini
lang/Spanish.ini
lang/Portuguese.ini
.github/workflows/mi-actions-build.yml
README.md
AGENTS.md
mi-docs/R2_CATALOG_INTEGRATION.md
```

No se hizo commit ni push.

## Pendiente físico

- Abrir sin red con la DB incluida.
- Pulsar `Actualizar catálogo` con red y comprobar la DB de 1,342.
- Cerrar durante la descarga y verificar que no queda una caché parcial.
- Reabrir y comprobar que se usa `catalog-mi-v2.cache`.
- Probar un fallo de red/404 y confirmar que se conserva la copia anterior.
- Instalar un `.lua` y un `.zip` desde `current-v1`.
- Revisar los 48 mods sin archivo instalable.
- Confirmar el tamaño final del APK y la compilación Gradle/NDK.
