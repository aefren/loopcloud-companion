# Compañera de accesibilidad para Loopcloud

Aplicación acompañante que hace audible la ventana de Loopcloud para lectores de
pantalla. **Loopcloud no se modifica en ningún momento**: no se inyecta código,
no se envían teclas ni clics a la aplicación y no se tocan sus archivos. La
compañera solo lee la ventana y habla.

---

## 1. Resultado del análisis de viabilidad

Se analizó `C:\Program Files\Loopcloud` y la ventana en ejecución. Resumen:

| Pregunta | Respuesta | Evidencia |
|---|---|---|
| ¿Con qué está hecho Loopcloud? | JUCE **7.0.9**, ejecutable único de 96 MB | cadenas `JUCE v7.0.9` en `Loopcloud.exe` |
| ¿Tiene capa de accesibilidad? | **Sí**, compilada | símbolos `UiaReturnRawElementProvider`, `IRawElementProvider`, `AccessibilityHandler` |
| ¿Se pueden leer los botones con Tab? | **Sí** | el foco recorre la aplicación y UI Automation lo reporta en cada pulsación |
| ¿Se lee el texto de la lista? | **No directamente** | 203 elementos `Custom`, **0 elementos `Text`**: los textos están dibujados a mano |
| ¿Se sabe qué fila está seleccionada? | **Sí, de forma fiable** | `SelectionItemPattern.IsSelected` sobre las filas |

### Qué expone Loopcloud por sí solo

Estructura completa y utilizable: `Window > … > Table > Header` con las siete
columnas (`WAVEFORM`, `NAME`, `BPM`, `KEY`, `FAVOURITE`, `MENU`, `STATE`) y las
filas visibles como `ListItem`. Con nombre propio aparecen las pestañas
`Store`, `My Sounds`, `Packs`, `Collections`, el transporte (`play`, `stop`,
`loop`) y varios botones más. Los iconos de la barra lateral derecha no tienen
nombre pero sí **descripción emergente**, que resulta muy informativa:

> «Open the audio attribute sidebar. Refine your search by looking for bass
> heavy sounds, short sounds, or sounds in a particular key for example.»

### Qué no expone

El texto que importa: nombre del sample, etiquetas, BPM y tonalidad. Loopcloud
los pinta directamente, así que ningún lector de pantalla puede alcanzarlos.
**Ese es exactamente el hueco que rellena esta compañera.**

---

## 2. Cómo funciona

La solución es híbrida, y cada capa hace lo que sabe hacer bien:

1. **UI Automation → estructura.** Qué fila está seleccionada, qué control tiene
   el foco y, sobre todo, **el rectángulo exacto de cada celda**.
2. **OCR → texto.** Se recorta *justo* por esos rectángulos y se reconoce cada
   celda por separado. Recortar por celda es lo que hace fiable el OCR: nunca se
   lee la pantalla entera a ciegas.
3. **Voz → salida.** NVDA si está disponible, SAPI5 si no.

Dos decisiones técnicas que marcan la diferencia:

- **`PrintWindow(PW_RENDERFULLCONTENT)`** en vez de captura de pantalla. Copia
  la ventana aunque esté tapada por otra o no tenga el foco. Durante las pruebas
  la captura de pantalla devolvió el contenido de un diálogo superpuesto,
  mientras que `PrintWindow` leyó la fila correcta. Nunca se roba el foco.
- **Borrado selectivo de los guiones bajos.** El motor de Windows trata
  `HMTR_126_Hat_Loop_VIBRANCE_Open` como una sola palabra y falla. Los guiones
  viven en una banda por debajo de la línea base; ahí se eliminan solo los
  trazos horizontales largos, de modo que los descendentes de `p`, `g` e `y`
  sobreviven y `Loop` no acaba convertido en `LOOD`.

El OCR usa `Windows.Media.Ocr`, que es **local y sin conexión**: nada sale del
equipo.

---

## 3. Instalación

Requiere Python 3.10 o superior y Windows 10/11.

```bash
pip install -r requirements.txt
```

### Salida de voz

Se elige sola al arrancar, en este orden:

1. **Tolk** (`Tolk.dll`) — capa universal: detecta el lector activo (NVDA, JAWS,
   SuperNova, System Access, ZoomText) y habla por él.
2. **NVDA** (`nvdaControllerClient64.dll`) — conexión directa con NVDA.
3. **SAPI5** — siempre disponible en Windows, como respaldo.

Basta con dejar las DLL junto a `run.bat`. En este equipo ya están, y la
compañera arranca anunciando `voz: Tolk (NVDA)`, es decir, hablando por tu NVDA
con tu voz y tu velocidad. Sin ellas funcionaría igual, pero con la voz Helena
de SAPI5.

---

## 4. Uso

```bash
run.bat
```

Para ver por consola todo lo que se anuncia:

```bash
run.bat --verbose
```

Para comprobar la calidad de lectura sin escuchar nada:

```bash
run.bat --diagnose
```

### Anuncios automáticos

- **Flechas arriba y abajo** (y RePág, AvPág, Inicio, Fin): al cambiar de sonido
  se anuncia el nuevo nombre. Es la lectura rápida, de un solo OCR, para que no
  haya retardo al recorrer la lista.
- **Tabulador**: se anuncia el elemento que recibe el foco, con su descripción
  emergente cuando la tiene.

### Atajos

Son globales pero **solo actúan con Loopcloud en primer plano**; en cualquier
otra aplicación se ignoran en silencio y no se interceptan.

| Atajo | Qué anuncia |
|---|---|
| `Ctrl+Mayús+I` | Ficha completa del sonido seleccionado: nombre, etiquetas, BPM, tonalidad y **precio en créditos** |
| `Ctrl+Mayús+C` | Solo el **precio en créditos** del sonido seleccionado |
| `Ctrl+Mayús+P` | Sonido en reproducción: nombre cargado, tempo actual y calidad de la vista previa |
| `Ctrl+Mayús+F` | Elemento que tiene el foco |
| `Ctrl+Mayús+N` | Barra de navegación (Search, Explore, Library…) |
| `Ctrl+Mayús+E` | Estado de la búsqueda («200 results of 39883») |
| `Ctrl+Mayús+→` / `←` | **Recorrer los filtros que el tabulador no alcanza** (Bass, Drum, Intro Packs…) |
| `Ctrl+Mayús+Intro` | **Activar** el filtro en el que estás |
| `Ctrl+Mayús+R` | Repetir el último anuncio |
| `Ctrl+Mayús+H` | Leer esta lista de atajos |

### Tres huecos concretos que se rellenan

**Precio en créditos.** Loopcloud sí publica el precio, pero no donde se ve: el
botón se llama `AuditionMasterBuyButton`, y el dato real está en la descripción
emergente del botón de compra de cada fila, con el texto
`Purchase item for 2 points`. Es **exacto y sin OCR**. Se anuncia como «cuesta 2
créditos», con singular correcto para uno. Si la fila no tiene precio no se
inventa nada: puede que ese sonido ya sea tuyo.

**Botones que el tabulador no alcanza.** Los chips de filtro bajo el buscador
(`Bass`, `Drum`, `Intro Packs`…) quedan fuera del orden de tabulación de
Loopcloud. Pero **sí son botones de UI Automation y aceptan `Invoke`**, así que
la compañera mantiene un foco virtual sobre ellos: `Ctrl+Mayús+→` y `←` los
recorren anunciando «Drum. filtro 2 de 18», y `Ctrl+Mayús+Intro` los activa sin
tocar el ratón. Es el mismo mecanismo que serviría para cualquier otro grupo de
controles que Loopcloud deje fuera del tabulador.

**Botones de cierre de etiqueta.** El tabulador sí llega a ellos, pero solo
decían `TagCloseButton`. El nombre del filtro se dibuja en el chip que contiene
al botón, y `GetParentControl` no sirve porque devuelve la barra de búsqueda
entera; se localiza por geometría el contenedor más pequeño que rodea al botón.
Ahora se anuncia **«quitar filtro Intro Packs. botón»**.

Leer esos chips exigió tres trucos, cada uno por un motivo distinto:

1. **Se lee la franja entera de una vez**, no chip a chip, y luego se reparten
   las palabras por su posición horizontal. Con contexto el motor acierta mucho
   más que con recortes sueltos.
2. **Se recorta con margen interior de 3 px.** Las esquinas redondeadas del chip
   son píxeles oscuros sobre fondo oscuro, y el umbral los tomaba por tinta,
   rodeando la letra de ruido.
3. **Los rótulos de uno o dos caracteres se repiten tres veces** antes de
   reconocerlos. La etiqueta de tonalidad `B` no se lee de ninguna manera —ni
   ampliada, ni con margen, ni dentro de la línea—, porque el motor descarta los
   glifos aislados estrechos por ruido. Repetida (`BBB`) sí la lee, y se
   devuelve la unidad que se repite. Vale igual para `A#` o `Bb`.

### Ejemplo real

```
Ctrl+Mayús+I → «HTR 130 Hat Loop open Unstable 01. Loops, Open Hi Hat,
                Techno, WAV, HY2ROGEN. 130 pulsos por minuto.
                cuesta 2 creditos»
Ctrl+Mayús+→ → «Drum. filtro 2 de 18»
Tab sobre ×  → «quitar filtro Intro Packs. boton»
Ctrl+Mayús+P → «HTR 130 Hat Loop Open Unstable 01 .wav. 130 pulsos.
                vista previa de baja calidad»
Ctrl+Mayús+N → «Search Explore Library Wav»
```

---

## 5. Estructura del código

| Archivo | Responsabilidad |
|---|---|
| `loopcompanion/ocr.py` | Captura con `PrintWindow` y OCR (Otsu, polaridad automática, borrado de guiones) |
| `loopcompanion/model.py` | Modelo de la ventana: tabla, columnas, fila seleccionada, foco, transporte |
| `loopcompanion/speech.py` | Voz: Tolk, NVDA y SAPI5 como respaldo, en su propio hilo |
| `loopcompanion/companion.py` | Bucle principal, vigilancia de la selección y atajos |

Todo el trabajo de UI Automation ocurre en **un único hilo**. Las teclas solo
encolan órdenes y nunca tocan COM directamente, que es el error clásico al
automatizar interfaces.

---

## 6. Limitaciones conocidas

- **El OCR no es perfecto en los nombres.** Las etiquetas salen prácticamente
  siempre bien porque el vocabulario es cerrado y se corrigen contra una lista
  conocida (`LEXICON` y `ALIASES` en `model.py`). Los nombres de archivo, al ser
  arbitrarios, muestran deslices ocasionales: `Tight` → `Tiaht`,
  `ZMR` → `zmR`. Se entienden al oído, pero no son exactos carácter a carácter.
- **La barra de reproducción cuela algo de ruido** de los controles de tempo y
  del dibujo de la onda.
- La columna `KEY` aparece vacía en los sonidos percusivos: es correcto, esos
  samples no tienen tonalidad asignada.
- Los atajos son globales; si chocan con otra aplicación, cámbialos en el
  diccionario `HOTKEYS` de `companion.py`.
- **NVDA sigue leyendo el nombre interno un instante.** Al tabular, NVDA anuncia
  por su cuenta lo que Loopcloud publica (`TagCloseButton`) y la compañera lo
  interrumpe unos 110 ms después con el texto bueno («quitar filtro WAV»). Se
  oye el corte. Eliminarlo del todo exigiría un complemento de NVDA que
  reetiquete esos controles, porque un programa externo no puede impedir que
  NVDA anuncie un foco.

## 7. Licencia

El código propio de este proyecto está bajo licencia **MIT** (ver [`LICENSE`](LICENSE)).

Se redistribuyen sin modificar dos bibliotecas de terceros, ambas **LGPL**, que
conservan su propia licencia:

| Archivo | Autor | Licencia |
|---|---|---|
| `Tolk.dll` | Davy Kager · [dkager/tolk](https://github.com/dkager/tolk) | LGPL 3.0 |
| `nvdaControllerClient64.dll` | NV Access · [nvaccess/nvda](https://github.com/nvaccess/nvda) | LGPL 2.1 |

Los textos completos y la atribución están en
[`third-party/THIRD-PARTY-NOTICES.md`](third-party/THIRD-PARTY-NOTICES.md).

Loopcloud es una aplicación comercial de Loopmasters. Este proyecto no incluye
ni modifica ninguna parte de ella, y no está afiliado a Loopmasters ni
respaldado por ellos.

## 8. Mejora pendiente más prometedora

Loopcloud mantiene sus propias bases SQLite en
`%APPDATA%\Loopcloud\<cuenta>\`:

- `local.db` — tabla `CLOUDITEMS` con **nombre y BPM reales** de 4.149 sonidos,
  más `AssignedTags` y `audio_attributes` (duración, tonalidad, energía…).
- `child_info_cache.db` — relación de etiquetas por archivo.

Para la pestaña **My Sounds** se puede sustituir el OCR por una consulta directa
a esas tablas (en modo solo lectura) y obtener metadatos **exactos**, usando el
OCR únicamente como respaldo. Los resultados del **Store** seguirán necesitando
OCR, porque llegan del servidor y no se guardan en local.
