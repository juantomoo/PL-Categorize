# 🎬 PL-Categorize

**Categorizador Profesional de Playlists IPTV** con base de datos integrada.

[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

## ✨ Características

- 🔍 **Base de datos iptv-org** - 38,000+ canales con metadatos verificados
- 🎯 **Fuzzy matching** - Coincidencia inteligente de nombres (94%+ precisión)
- 📊 **Estadísticas detalladas** - Análisis visual con Rich
- 🌍 **Metadatos completos** - País, idioma, logo, categoría
- 📁 **Múltiples formatos** - M3U8, JSON, CSV, carpetas
- ⚡ **Cache local** - Rendimiento óptimo sin consultas repetidas

## 📋 Requisitos

```bash
pip install rich rapidfuzz
```

## 🚀 Instalación

```bash
git clone https://github.com/tu-usuario/PL-Categorize.git
cd PL-Categorize
pip install -r requirements.txt
```

## 📖 Uso

### Modo básico
```bash
# Ver estadísticas sin guardar
python pl_categorize.py playlist.m3u --stats-only

# Categorizar y guardar
python pl_categorize.py playlist.m3u -o salida.m3u8

# Previsualizar primeros 20 canales
python pl_categorize.py playlist.m3u --preview 20
```

### Formatos de salida
```bash
# M3U8 (recomendado - UTF-8 garantizado)
python pl_categorize.py playlist.m3u -o salida.m3u8 --format m3u

# JSON estructurado
python pl_categorize.py playlist.m3u -o datos.json --format json

# CSV para análisis
python pl_categorize.py playlist.m3u -o canales.csv --format csv

# Carpetas por categoría
python pl_categorize.py playlist.m3u -o carpeta/ --format folders --by category

# Carpetas por país
python pl_categorize.py playlist.m3u -o carpeta/ --format folders --by country
```

### Opciones avanzadas
```bash
# Actualizar base de datos
python pl_categorize.py playlist.m3u --update-db

# Sin metadatos enriquecidos
python pl_categorize.py playlist.m3u -o salida.m3u8 --no-enrich
```

## 📺 Compatibilidad

### Formato M3U8 Estándar IPTV

PL-Categorize genera archivos **100% compatibles** con:

| Aplicación | Compatibilidad |
|------------|----------------|
| VLC Player | ✅ Completa |
| Kodi | ✅ Completa |
| IPTV Smarters | ✅ Completa |
| TiviMate | ✅ Completa |
| GSE Smart IPTV | ✅ Completa |
| Perfect Player | ✅ Completa |

### Atributos EXTINF soportados

```
#EXTINF:-1 tvg-id="canal.es" tvg-name="Canal HD" tvg-logo="http://..." tvg-country="ES" tvg-language="Spanish" group-title="News",Canal HD
http://stream.url/canal.m3u8
```

| Atributo | Descripción |
|----------|-------------|
| `tvg-id` | ID para EPG |
| `tvg-name` | Nombre alternativo |
| `tvg-logo` | URL del logo |
| `tvg-country` | Código ISO país |
| `tvg-language` | Idioma del canal |
| `group-title` | Categoría/grupo |

## 🔄 Flujo de Trabajo Recomendado

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│   Playlist      │────▶│  PL-Categorize  │────▶│   Playlist      │
│   Original      │     │   (Enriquecer)  │     │   Categorizada  │
│   .m3u/.m3u8    │     │                 │     │   .m3u8         │
└─────────────────┘     └─────────────────┘     └────────┬────────┘
                                                         │
                                                         ▼
                                               ┌─────────────────┐
                                               │   PL-Checker    │
                                               │  (Verificar +   │
                                               │   Limpiar)      │
                                               └────────┬────────┘
                                                         │
                                                         ▼
                                               ┌─────────────────┐
                                               │   Playlist      │
                                               │   Final         │
                                               │   .m3u8         │
                                               └─────────────────┘
```

### Pasos:

1. **PL-Categorize**: Enriquecer playlist con categorías, países, logos
2. **PL-Checker**: Verificar canales online/offline, eliminar duplicados
3. **Resultado**: Playlist limpia, categorizada y verificada

> ⚠️ **Importante**: PL-Checker preserva TODOS los atributos enriquecidos al guardar

## 📊 Ejemplo de Salida

```
╭─────────────────────────────────────────╮
│ 🎬 PL-Categorize v3.0                   │
│ Categorizador Profesional de Playlists  │
│ IPTV                                    │
│ Base de datos: iptv-org.github.io       │
╰─────────────────────────────────────────╯

✓ BD: 38,251 canales | 30 categorías
✓ Cargados 568 canales
✓ BD: 538 | Fallback: 14

╭────────────── 📊 RESUMEN ───────────────╮
│    Total de canales:     568            │
│    Match en BD:          538 (94.7%)    │
│    Con categoría:        428 (75.4%)    │
│    Con país:             538 (94.7%)    │
╰─────────────────────────────────────────╯
```

## 🗂️ Categorías Disponibles

La base de datos incluye 30 categorías oficiales:

| Categoría | Descripción |
|-----------|-------------|
| Animation | Canales de animación |
| Business | Negocios y finanzas |
| Classic | TV clásica |
| Comedy | Comedias |
| Documentary | Documentales |
| Education | Educación |
| Entertainment | Entretenimiento general |
| General | Canales generalistas |
| Kids | Contenido infantil |
| Legislative | Parlamentos y gobierno |
| Movies | Películas |
| Music | Música |
| News | Noticias |
| Religious | Contenido religioso |
| Series | Series de TV |
| Sports | Deportes |
| ... | y más |

## 🌍 Idiomas y Países

Soporta todos los códigos ISO:
- **Países**: ISO 3166-1 alpha-2 (ES, US, MX, AR, etc.)
- **Idiomas**: ISO 639 (Spanish, English, Portuguese, etc.)

## 📁 Estructura de Archivos

```
PL-Categorize/
├── pl_categorize.py      # Script principal
├── requirements.txt      # Dependencias
├── README.md             # Este archivo
└── ~/.cache/pl-categorize/  # Cache de BD (auto-generado)
    ├── channels.json
    ├── categories.json
    ├── countries.json
    └── languages.json
```

## 🤝 Integración con PL-Checker

PL-Categorize está diseñado para trabajar junto con **PL-Checker**:

- **PL-Categorize**: Enriquece metadatos y categoriza
- **PL-Checker**: Verifica estado y limpia offline/duplicados

Ambas herramientas usan el mismo formato M3U8 estándar y **preservan todos los atributos**.

## 📝 M3U vs M3U8

| Característica | M3U | M3U8 |
|---------------|-----|------|
| Encoding | Variable | UTF-8 (garantizado) |
| Compatibilidad | Buena | Excelente |
| Emojis/Unicode | Puede fallar | ✅ Siempre funciona |
| **Recomendado** | No | **Sí** |

> 💡 **Recomendación**: Usar siempre `.m3u8` para nuevos archivos

## 🔧 API Base de Datos

Datos proporcionados por [iptv-org](https://github.com/iptv-org/iptv):

- `https://iptv-org.github.io/api/channels.json`
- `https://iptv-org.github.io/api/categories.json`
- `https://iptv-org.github.io/api/countries.json`
- `https://iptv-org.github.io/api/languages.json`

Cache local: 7 días (configurable)

## 📜 Licencia

MIT License - Ver [LICENSE](LICENSE)

## 🙏 Créditos

- Base de datos: [iptv-org](https://github.com/iptv-org/iptv)
- CLI: [Rich](https://github.com/Textualize/rich)
- Fuzzy matching: [RapidFuzz](https://github.com/maxbachmann/RapidFuzz)
