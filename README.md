# MazerVideoCoding

Pipeline local para producir el piloto animado **«La noche de la casa DeVir»** (8 min, 66 planos) en estilo de animación de televisión de los 90.

Funciona en local, sin pagar, en una RTX 4060 de 8 GB, siguiendo la *Guía de producción*. El objetivo es que **cada personaje, escenario y voz sea el mismo en todos los planos**.

Es un proyecto de fans sin ingresos. Varios modelos (MMAudio, Qwen3-TTS según su licencia) solo permiten uso no comercial. Los personajes y lugares son propiedad de Wizards of the Coast.

## Cómo se consigue la consistencia

| Elemento | Qué se fija una vez | Cómo se reutiliza |
| --- | --- | --- |
| Estilo | Prefijo de estilo y negativo (`biblia/personajes.yaml`) | Se pone delante de todos los prompts |
| Personaje | Token de texto, paleta, semilla y hoja de referencia elegida (`refs/personajes/<id>.png`) | Token en cada prompt + IP-Adapter con la hoja; LoRA propia opcional |
| Escenario | Token, luz, semilla y placa elegida (`refs/escenarios/<id>.png`) | La placa es la base (img2img) de cada fotograma de ese lugar |
| Voz | Descripción, frase de casting y toma elegida (`voces/<id>.wav`) | Cada línea se clona desde esa toma con Qwen3-TTS |
| Efectos | Prompt por plano (`planos.csv`) y ambiente por escena (`sonido.yaml`) | MMAudio; en acción, sincronizado con el clip |

Nunca se escribe un prompt a mano: el código los arma siempre con los mismos bloques.

## Estructura

```
proyecto/piloto/
  biblia/personajes.yaml   estilo, 12 personajes y 7 extras
  biblia/escenarios.yaml   13 escenarios
  biblia/voces.yaml        12 voces
  planos.csv               66 planos: escena, duración, tipo, escenario, personajes, prompt, efecto
  dialogos.yaml            42 líneas con su plano y su voz
  sonido.yaml              música y ambiente por escena
  refs/  elegidos/  voces/  musica/  salida/   (se crean al trabajar)
flujos/                    flujos de ComfyUI en formato API (hoja, fotograma, wan_i2v)
mazer/                     el código
```

En `planos.csv`, la columna `personajes` admite variantes: `malicia+embarazada`, `zaknafein+escarcha`. La columna `infra` con `s` fuerza la infravisión.

## Instalación (Windows)

1. Instala ComfyUI, los nodos y los modelos como dice la guía. Añade además **ComfyUI_IPAdapter_plus** desde el Manager, con sus modelos (preset *PLUS*).
2. Instala Python 3.12 y, en esta carpeta:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -e .[dev]
   pip install -e .[voces]        # Qwen3-TTS
   ```
3. Instala MMAudio en su propia carpeta siguiendo su README (https://github.com/hkchengrex/MMAudio).
4. Instala ffmpeg y comprueba que `ffmpeg -version` funciona en la terminal.
5. Copia `config.example.yaml` como `config.yaml` y ajusta las rutas.
6. Abre `flujos/*.json` y cambia los nombres de los modelos por los tuyos: `IN_MODELO`, `IN_LORA_ESTILO`, `IN_UNET_ALTO` y `IN_UNET_BAJO`.

### Si prefieres tus propios flujos

Exporta tu flujo desde ComfyUI con *Workflow > Export (API)* y ponles a los nodos estos títulos (clic derecho > *Title*). El código busca los nodos por el título, no por el número.

| Flujo | Títulos obligatorios | Opcionales |
| --- | --- | --- |
| `hoja.json` (hojas y placas) | `IN_POSITIVO`, `IN_NEGATIVO`, `IN_SEED`, `IN_LATENTE` | `IN_LORA_PJ` |
| `fotograma.json` | los anteriores salvo `IN_LATENTE`, más `IN_FONDO`, `IN_REF_1`, `IN_REF_2`, `IN_IPA_1`, `IN_IPA_2` | `IN_LORA_PJ`, `IN_TAMANO` |
| `wan_i2v.json` | `IN_IMAGEN`, `IN_POSITIVO`, `IN_NEGATIVO`, `IN_DURACION`, `IN_SEED` | |

## Orden de trabajo

Cada comando se puede lanzar las veces que haga falta: lo ya generado no se repite, así que puedes dejarlo de noche y continuar al día siguiente. `mazer estado` dice qué falta.

```
mazer validar                          # comprueba la biblia y los planos

# 1. Personajes y escenarios
mazer hojas --tomas 4                  # salida/hojas/<id>_t1..4.png
mazer elegir personaje malicia 3       # la toma 3 pasa a ser la oficial
mazer placas --tomas 3
mazer elegir escenario sala_audiencias 2

# 2. Voces (antes de animar: la voz marca la duración del plano)
mazer casting --tomas 4                # voces/casting/<id>_t1..4.wav
mazer elegir voz dinin 2
mazer voces                            # voces/lineas/L001..L042.wav

# 3. Planos
mazer fotogramas --tomas 2             # salida/fotogramas/EP01_P020_v1.png
mazer elegir plano 20 1
mazer acciones --tomas 3               # Wan 2.2 en los 22 planos de acción
mazer elegir clip 6 2

# 4. Sonido y montaje
mazer sfx                              # efectos por plano y ambientes por escena
mazer animatic                         # salida/EP01_animatic.mp4 + timeline.csv
```

Para trabajar solo una parte, usa `--ids malicia briza` o `--planos 6 7 10`.

La música se descarga a mano de Incompetech a `proyecto/piloto/musica/` con los nombres de `sonido.yaml`. Cita a Kevin MacLeod en la descripción del vídeo.

El animatic se puede montar desde el primer día. Usa lo que haya en cada plano: el clip elegido, si no el fotograma elegido, si no la placa del escenario y, como último recurso, negro. Sirve para ver el ritmo antes de generar nada. El montaje fino se hace en DaVinci Resolve con `EP01_animatic_timeline.csv` como guía.

## Motores

- **Imagen**: SDXL de ilustración (Illustrious-XL) + LoRA de estilo de los 90 + IP-Adapter PLUS, en ComfyUI.
- **Vídeo**: Wan 2.2 14B imagen a vídeo en GGUF Q4 con la LoRA Lightx2v (4 pasos), 832×480, 16 fps, clips de hasta 5 s.
- **Voces**: Qwen3-TTS 1.7B: el modelo VoiceDesign hace el casting y el Base clona cada línea, uno cada vez para caber en 8 GB. Alternativa para las líneas: `mazer voces --motor chatterbox` (Chatterbox multilingüe), que regula la intensidad según la acotación.
- **Efectos**: MMAudio (`large_44k_v2`). Escucha el clip en los planos de acción y trabaja solo con texto en el resto.
- **Montaje**: ffmpeg para el animatic y DaVinci Resolve para el final.

## Pruebas

```
pytest
```

Las pruebas no necesitan GPU. ComfyUI y los motores de voz y de sonido se sustituyen por versiones falsas, y el animatic se monta de verdad con ffmpeg.
