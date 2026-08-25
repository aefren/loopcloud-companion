# Avisos de terceros

Este repositorio incluye dos bibliotecas binarias que **no son obra de este
proyecto**. Se redistribuyen sin modificar, para que la compañera pueda hablar
por el lector de pantalla que ya use la persona en lugar de sintetizar voz por
su cuenta.

Ambas son LGPL, que permite justamente esto: usarlas y redistribuirlas desde un
programa con otra licencia, siempre que se identifiquen, se incluya su licencia
y quien reciba el programa pueda sustituirlas por otra versión. Aquí se cargan
en tiempo de ejecución con `ctypes` (enlace dinámico), así que basta con
reemplazar el archivo `.dll` para cambiar de versión.

---

## Tolk

- **Archivo:** `Tolk.dll`
- **Autor:** Davy Kager
- **Origen:** https://github.com/dkager/tolk
- **Licencia:** GNU Lesser General Public License, versión 3
  → [`LGPL-3.0.txt`](LGPL-3.0.txt), que incorpora por referencia
  [`GPL-3.0.txt`](GPL-3.0.txt)
- **Modificaciones:** ninguna. Es el binario distribuido por su autor.

Capa universal de lectores de pantalla: detecta cuál está activo (JAWS, NVDA,
SuperNova, System Access, ZoomText) y habla por él, con SAPI como último
recurso.

## NVDA Controller Client

- **Archivo:** `nvdaControllerClient64.dll`
- **Autor:** NV Access Limited
- **Origen:** https://github.com/nvaccess/nvda
  (carpeta `extras/controllerClient`)
- **Licencia:** GNU Lesser General Public License, versión 2.1
  → [`LGPL-2.1.txt`](LGPL-2.1.txt)
- **Modificaciones:** ninguna. Es el binario distribuido por NV Access.

Permite que una aplicación externa envíe texto a NVDA para que lo pronuncie.
Tolk lo usa internamente para el controlador de NVDA.

---

## Sobre Loopcloud

Loopcloud es una aplicación comercial de Loopmasters. Este proyecto **no incluye
ni modifica ninguna parte de Loopcloud**: se limita a leer su ventana mediante
las API públicas de accesibilidad de Windows (UI Automation) y a reconocer el
texto que dibuja en pantalla. No se inyecta código en su proceso ni se alteran
sus archivos. Loopcloud y Loopmasters son marcas de sus respectivos titulares, y
este proyecto no está afiliado a ellos ni respaldado por ellos.
