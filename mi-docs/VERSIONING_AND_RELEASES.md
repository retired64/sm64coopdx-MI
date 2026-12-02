# Versionado y catálogo incluido

## Política permanente

- Mantener el applicationId, namespace, carpetas y firma heredados del upstream Android estable. No generar otra identidad de aplicación para MI.
- Conservar exactamente el versionCode de la versión upstream integrada. No calcular contadores Android propios para cada revisión MI.
- Personalizar únicamente versionName con `<versión upstream>-mi.<revisión>`. Referencia actual: `1.5.1-mi.2`, versionCode `42`. La revisión 2 actualiza el catálogo incluido a 1,342 mods y añade la actualización explícita desde R2.
- Mantener alineados platform/app/build.gradle y platform/app/src/main/AndroidManifest.xml: Gradle y la compilación local deben mostrar la misma versión.
- No modificar SM64COOPDX_VERSION, VERSION_NUMBER ni MINOR_VERSION_NUMBER del protocolo para introducir la etiqueta MI.
- Al sincronizar upstream, revisar ambos archivos Android, conservar su nuevo versionCode y actualizar la base del nombre visible. La revisión MI empieza en 1 para cada nueva base.
- El tag de una futura release será, por ejemplo, `v1.5.1-mi.2`. Publicarlo requiere autorización explícita; compilar no publica una release.
- Las revisiones MI de la misma base comparten versionCode. No usar ese entero para distinguirlas en un futuro actualizador propio: deberá considerar la etiqueta MI.
- Las claves heredadas son públicas: no constituyen una identidad privada exclusiva de MI. No cambiar firma, paquete o rutas durante una actualización sin una decisión expresa.

## Catálogo incluido actualizado — 2026-12-01

La fuente pública contiene 1,342 mods. assets/mi/catalog.json es la proyección
reproducible schema 2 del catálogo R2; tools/mi/import_r2_catalog.py la genera y
tools/mi/embed_catalog.py produce assets/mi/catalog.db y el bloque binario. La
DB se abre en solo lectura y se verifica contra el JSON en inglés, español y
portugués. La apertura sigue siendo local; `Actualizar catálogo` descarga la
SQLite de `catalog-explorer/v1` con verificación y caché. Ver
[R2_CATALOG_INTEGRATION.md](R2_CATALOG_INTEGRATION.md).
Los benchmarks anteriores conservan sus datos históricos; no son mediciones
de este nuevo conjunto.

El workflow manual existente compila artefactos. No añade publicación de releases
ni se ejecuta automáticamente por este cambio. Las pruebas físicas y el resultado
Gradle/NDK en GitHub deben confirmarse después de la compilación solicitada.


## Workflow manual de releases

Preparado: [RELEASE_WORKFLOW.md](RELEASE_WORKFLOW.md). Reutiliza el build verificado
y publica solo al ejecutarlo explícitamente. Ejecución remota pendiente.
