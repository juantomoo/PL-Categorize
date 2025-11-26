#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PL-Categorize v3.0 - Categorizador Profesional de Playlists IPTV

Características:
- Consulta bases de datos de IPTV (iptv-org) para categorización precisa
- Búsqueda fuzzy avanzada para matching de nombres de canales
- Soporte para múltiples formatos de salida (M3U, carpetas, JSON, CSV)
- Enriquecimiento de metadatos (categoría, idioma, país, logo, website)
- Caché local para rendimiento óptimo
- Fallback a patrones regex cuando no hay match en BD

Uso:
    python pl_categorize.py <playlist.m3u> [opciones]
    
Ejemplos:
    python pl_categorize.py lista.m3u -o salida.m3u --format folders
    python pl_categorize.py lista.m3u --enrich --stats
    python pl_categorize.py lista.m3u --update-db

Autor: Generado con asistencia de IA
Licencia: MIT
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Dict, List, Tuple, Any
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError
import unicodedata

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn
    from rich import box
    from rich.prompt import Confirm, Prompt
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False
    print("Advertencia: 'rich' no está instalado. Usando salida básica.")
    print("Instálalo con: pip install rich")

try:
    from rapidfuzz import fuzz, process
    FUZZY_AVAILABLE = True
except ImportError:
    FUZZY_AVAILABLE = False
    print("Advertencia: 'rapidfuzz' no está instalado. Matching básico activado.")
    print("Instálalo con: pip install rapidfuzz")

# =============================================================================
# CONFIGURACIÓN
# =============================================================================

VERSION = "3.0.0"
CACHE_DIR = Path.home() / ".cache" / "pl-categorize"
CACHE_EXPIRY_HOURS = 24 * 7  # 1 semana

# URLs de la API de iptv-org
IPTV_ORG_API = {
    "channels": "https://iptv-org.github.io/api/channels.json",
    "categories": "https://iptv-org.github.io/api/categories.json",
    "countries": "https://iptv-org.github.io/api/countries.json",
    "languages": "https://iptv-org.github.io/api/languages.json",
}

# Umbral de similitud para fuzzy matching (0-100)
FUZZY_THRESHOLD = 70

# Consola Rich
console = Console() if RICH_AVAILABLE else None


# =============================================================================
# MODELOS DE DATOS
# =============================================================================

@dataclass
class Channel:
    """Representa un canal de TV con todos sus metadatos."""
    name: str
    url: str
    # Metadatos originales del M3U
    tvg_id: str = ""
    tvg_name: str = ""
    tvg_logo: str = ""
    group: str = ""
    duration: int = -1
    # Metadatos enriquecidos desde BD
    category: Optional[str] = None
    categories: List[str] = field(default_factory=list)
    language: Optional[str] = None
    languages: List[str] = field(default_factory=list)
    country: Optional[str] = None
    country_code: Optional[str] = None
    country_flag: Optional[str] = None
    network: Optional[str] = None
    website: Optional[str] = None
    is_nsfw: bool = False
    # Metadatos de matching
    db_id: Optional[str] = None
    db_match_score: int = 0
    db_matched: bool = False
    # Atributos extras del M3U original
    extra_attrs: Dict[str, str] = field(default_factory=dict)
    
    def to_m3u_line(self, include_enriched: bool = True) -> str:
        """Genera la línea EXTINF para este canal (formato estándar IPTV)."""
        parts = [f"#EXTINF:{self.duration}"]
        
        # Atributos en orden estándar IPTV
        attrs = []
        
        # 1. Identificadores
        if self.tvg_id:
            attrs.append(f'tvg-id="{self.tvg_id}"')
        if self.tvg_name:
            attrs.append(f'tvg-name="{self.tvg_name}"')
        
        # 2. Logo
        if self.tvg_logo:
            attrs.append(f'tvg-logo="{self.tvg_logo}"')
        
        # 3. País e idioma (siempre incluir si están disponibles)
        if include_enriched and self.country_code:
            attrs.append(f'tvg-country="{self.country_code}"')
        if include_enriched and self.language:
            attrs.append(f'tvg-language="{self.language}"')
        
        # 4. Grupo/categoría - usar categoría enriquecida si está disponible
        group = self.group
        if include_enriched and self.category:
            group = self.category
        if group:
            attrs.append(f'group-title="{group}"')
        
        # 5. Atributos extras originales que no sobreescribimos
        preserved_attrs = {'tvg-id', 'tvg-name', 'tvg-logo', 'group-title', 
                          'tvg-country', 'tvg-language', 'tvg-chno', 'tvg-shift'}
        for key, value in self.extra_attrs.items():
            if key.lower() not in preserved_attrs:
                attrs.append(f'{key}="{value}"')
        
        if attrs:
            parts.append(" " + " ".join(attrs))
        
        parts.append(f",{self.name}")
        
        return "".join(parts)


@dataclass
class CategoryInfo:
    """Información de una categoría."""
    id: str
    name: str
    description: str = ""


@dataclass 
class CountryInfo:
    """Información de un país."""
    code: str
    name: str
    flag: str = ""
    languages: List[str] = field(default_factory=list)


@dataclass
class LanguageInfo:
    """Información de un idioma."""
    code: str
    name: str


# =============================================================================
# GESTOR DE BASE DE DATOS
# =============================================================================

class IPTVDatabase:
    """Gestiona la base de datos de canales IPTV desde iptv-org."""
    
    def __init__(self):
        self.channels: Dict[str, dict] = {}
        self.channels_by_name: Dict[str, List[dict]] = {}
        self.categories: Dict[str, CategoryInfo] = {}
        self.countries: Dict[str, CountryInfo] = {}
        self.languages: Dict[str, LanguageInfo] = {}
        self._loaded = False
        self._cache_dir = CACHE_DIR
        self._cache_dir.mkdir(parents=True, exist_ok=True)
    
    def _get_cache_path(self, name: str) -> Path:
        """Obtiene la ruta del archivo de caché."""
        return self._cache_dir / f"{name}.json"
    
    def _is_cache_valid(self, name: str) -> bool:
        """Verifica si el caché es válido."""
        cache_path = self._get_cache_path(name)
        if not cache_path.exists():
            return False
        
        mtime = datetime.fromtimestamp(cache_path.stat().st_mtime)
        expiry = datetime.now() - timedelta(hours=CACHE_EXPIRY_HOURS)
        return mtime > expiry
    
    def _load_from_cache(self, name: str) -> Optional[Any]:
        """Carga datos desde el caché."""
        cache_path = self._get_cache_path(name)
        if cache_path.exists():
            try:
                with open(cache_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                return None
        return None
    
    def _save_to_cache(self, name: str, data: Any):
        """Guarda datos en el caché."""
        cache_path = self._get_cache_path(name)
        try:
            with open(cache_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False)
        except Exception as e:
            if console:
                console.print(f"[yellow]Advertencia: No se pudo guardar caché: {e}[/yellow]")
    
    def _fetch_json(self, url: str, name: str) -> Optional[Any]:
        """Descarga JSON desde una URL con manejo de caché."""
        # Intentar desde caché primero
        if self._is_cache_valid(name):
            cached = self._load_from_cache(name)
            if cached is not None:
                return cached
        
        # Descargar desde la API
        try:
            req = Request(url, headers={'User-Agent': 'PL-Categorize/3.0'})
            with urlopen(req, timeout=30) as response:
                data = json.loads(response.read().decode('utf-8'))
                self._save_to_cache(name, data)
                return data
        except (URLError, HTTPError) as e:
            # Intentar caché expirado como fallback
            cached = self._load_from_cache(name)
            if cached:
                if console:
                    console.print(f"[yellow]Usando caché expirado para {name}[/yellow]")
                return cached
            if console:
                console.print(f"[red]Error descargando {name}: {e}[/red]")
            return None
        except Exception as e:
            cached = self._load_from_cache(name)
            if cached:
                return cached
            if console:
                console.print(f"[red]Error: {e}[/red]")
            return None
    
    def load(self, force_update: bool = False, progress_callback=None):
        """Carga la base de datos completa."""
        if self._loaded and not force_update:
            return
        
        if force_update:
            # Limpiar caché
            for name in IPTV_ORG_API.keys():
                cache_path = self._get_cache_path(name)
                if cache_path.exists():
                    cache_path.unlink()
        
        # Cargar todos los recursos
        results = {}
        total_steps = len(IPTV_ORG_API)
        current_step = 0
        
        for name, url in IPTV_ORG_API.items():
            if progress_callback:
                progress_callback(current_step, total_steps, f"Descargando {name}...")
            results[name] = self._fetch_json(url, name)
            current_step += 1
        
        if progress_callback:
            progress_callback(total_steps, total_steps, "Procesando datos...")
        
        # Procesar categorías
        if results.get("categories"):
            for cat in results["categories"]:
                self.categories[cat["id"]] = CategoryInfo(
                    id=cat["id"],
                    name=cat["name"],
                    description=cat.get("description", "")
                )
        
        # Procesar países
        if results.get("countries"):
            for country in results["countries"]:
                self.countries[country["code"]] = CountryInfo(
                    code=country["code"],
                    name=country["name"],
                    flag=country.get("flag", ""),
                    languages=country.get("languages", [])
                )
        
        # Procesar idiomas
        if results.get("languages"):
            for lang in results["languages"]:
                self.languages[lang["code"]] = LanguageInfo(
                    code=lang["code"],
                    name=lang["name"]
                )
        
        # Procesar canales
        if results.get("channels"):
            for ch in results["channels"]:
                ch_id = ch.get("id", "")
                self.channels[ch_id] = ch
                
                # Indexar por nombre (normalizado)
                name_normalized = self._normalize_name(ch.get("name", ""))
                if name_normalized:
                    if name_normalized not in self.channels_by_name:
                        self.channels_by_name[name_normalized] = []
                    self.channels_by_name[name_normalized].append(ch)
                
                # Indexar nombres alternativos
                for alt_name in ch.get("alt_names", []):
                    alt_normalized = self._normalize_name(alt_name)
                    if alt_normalized:
                        if alt_normalized not in self.channels_by_name:
                            self.channels_by_name[alt_normalized] = []
                        self.channels_by_name[alt_normalized].append(ch)
        
        self._loaded = True
    
    @staticmethod
    def _normalize_name(name: str) -> str:
        """Normaliza un nombre para búsqueda."""
        if not name:
            return ""
        # Convertir a minúsculas
        name = name.lower()
        # Remover acentos
        name = unicodedata.normalize('NFKD', name)
        name = ''.join(c for c in name if not unicodedata.combining(c))
        # Remover caracteres especiales pero mantener espacios
        name = re.sub(r'[^\w\s]', '', name)
        # Normalizar espacios
        name = ' '.join(name.split())
        return name
    
    @staticmethod
    def _clean_channel_name(name: str) -> str:
        """Limpia el nombre del canal removiendo resoluciones y tags."""
        # Remover resoluciones como (1080p), (720p), (480p), etc.
        name = re.sub(r'\s*\(\d+p\)\s*', ' ', name, flags=re.IGNORECASE)
        # Remover tags como [Not 24/7], [Geo-blocked], etc.
        name = re.sub(r'\s*\[.*?\]\s*', ' ', name)
        # Remover HD, SD, FHD, UHD al final
        name = re.sub(r'\s+(HD|SD|FHD|UHD|4K)$', '', name, flags=re.IGNORECASE)
        # Normalizar espacios
        return ' '.join(name.split()).strip()
    
    def find_channel(self, name: str, country_hint: str = None) -> Tuple[Optional[dict], int]:
        """
        Busca un canal en la base de datos.
        
        Returns:
            Tupla (canal_encontrado, score_de_match)
        """
        if not self._loaded:
            return None, 0
        
        # Limpiar y normalizar el nombre
        clean_name = self._clean_channel_name(name)
        normalized = self._normalize_name(clean_name)
        
        if not normalized:
            return None, 0
        
        # Búsqueda exacta primero
        if normalized in self.channels_by_name:
            channels = self.channels_by_name[normalized]
            # Si hay country_hint, preferir ese país
            if country_hint and len(channels) > 1:
                for ch in channels:
                    if ch.get("country", "").upper() == country_hint.upper():
                        return ch, 100
            return channels[0], 100
        
        # Búsqueda fuzzy si está disponible
        if FUZZY_AVAILABLE and self.channels_by_name:
            # Obtener los mejores matches
            matches = process.extract(
                normalized,
                list(self.channels_by_name.keys()),
                scorer=fuzz.token_sort_ratio,
                limit=5
            )
            
            if matches and matches[0][1] >= FUZZY_THRESHOLD:
                best_match_name = matches[0][0]
                best_score = matches[0][1]
                channels = self.channels_by_name[best_match_name]
                
                # Filtrar por país si hay hint
                if country_hint and len(channels) > 1:
                    for ch in channels:
                        if ch.get("country", "").upper() == country_hint.upper():
                            return ch, best_score
                
                return channels[0], best_score
        
        return None, 0
    
    def get_category_name(self, cat_id: str) -> str:
        """Obtiene el nombre de una categoría."""
        if cat_id in self.categories:
            return self.categories[cat_id].name
        return cat_id.title()
    
    def get_country_name(self, code: str) -> str:
        """Obtiene el nombre de un país."""
        if code in self.countries:
            return self.countries[code].name
        return code
    
    def get_country_flag(self, code: str) -> str:
        """Obtiene la bandera emoji de un país."""
        if code in self.countries:
            return self.countries[code].flag
        return ""
    
    def get_language_name(self, code: str) -> str:
        """Obtiene el nombre de un idioma."""
        if code in self.languages:
            return self.languages[code].name
        return code


# =============================================================================
# PATRONES DE FALLBACK (cuando no hay match en BD)
# =============================================================================

FALLBACK_CATEGORY_PATTERNS = {
    "Sports": [
        r'espn', r'fox\s*sports?', r'bein', r'dazn', r'eurosport', r'sports?',
        r'deport[ei]', r'futbol', r'fútbol', r'football', r'soccer', r'gol\s*tv',
        r'tennis?', r'tenis', r'golf', r'nba', r'nfl', r'mlb', r'nhl',
        r'boxe?o?', r'ufc', r'mma', r'wwe', r'lucha', r'wrestling', r'tudn',
    ],
    "News": [
        r'cnn', r'bbc\s*news', r'fox\s*news', r'sky\s*news', r'euronews',
        r'al\s*jazeera', r'bloomberg', r'cnbc', r'france\s*24', r'ntn24',
        r'news', r'noticia', r'informativ', r'noticier', r'telesur',
    ],
    "Movies": [
        r'hbo', r'cinemax', r'showtime', r'starz', r'paramount', r'amc\b',
        r'tcm', r'mgm', r'tnt', r'axn', r'syfy', r'hallmark', r'lifetime',
        r'cinema', r'movie', r'film', r'pelicula', r'película', r'cine\b',
    ],
    "Kids": [
        r'disney', r'nickelodeon', r'nick\b', r'cartoon', r'boomerang',
        r'discovery\s*kids', r'kids?', r'niño', r'infantil', r'junior',
        r'animad', r'animation', r'anime',
    ],
    "Documentary": [
        r'discovery', r'nat\s*geo', r'national\s*geographic', r'history',
        r'animal\s*planet', r'smithsonian', r'docu', r'science', r'ciencia',
        r'nature', r'naturaleza', r'wildlife',
    ],
    "Music": [
        r'music', r'música', r'musica', r'mtv', r'vh1', r'hit\s*tv',
        r'radio', r'stereo', r'fm\b', r'rock', r'pop\b', r'jazz',
    ],
    "Religious": [
        r'ewtn', r'tbn', r'daystar', r'enlace', r'relig', r'cristian',
        r'gospel', r'evangelio', r'faith', r'iglesia', r'church',
        r'biblia', r'jesus', r'dios', r'catholic', r'catolica',
    ],
    "Entertainment": [
        r'entertainment', r'entretenimiento', r'variedad', r'reality',
        r'tlc', r'hgtv', r'food\s*network', r'travel', r'lifestyle',
        r'cooking', r'cocina', r'fashion', r'moda',
    ],
    "General": [
        r'\btv\b', r'\bcanal\b', r'\btele\b', r'television',
    ],
}


# =============================================================================
# CATEGORIZADOR PRINCIPAL
# =============================================================================

class PlaylistCategorizer:
    """Categorizador profesional de playlists IPTV."""
    
    def __init__(self):
        self.db = IPTVDatabase()
        self.channels: List[Channel] = []
        self._fallback_patterns = {}
        self._compile_fallback_patterns()
    
    def _compile_fallback_patterns(self):
        """Compila los patrones regex de fallback."""
        for cat, patterns in FALLBACK_CATEGORY_PATTERNS.items():
            combined = "|".join(f"(?:{p})" for p in patterns)
            self._fallback_patterns[cat] = re.compile(combined, re.IGNORECASE)
    
    def initialize(self, force_update: bool = False, progress_callback=None):
        """Inicializa cargando la base de datos."""
        self.db.load(force_update=force_update, progress_callback=progress_callback)
    
    def load_playlist(self, filepath: str) -> int:
        """
        Carga una playlist M3U/M3U8.
        
        Returns:
            Número de canales cargados.
        """
        self.channels = []
        path = Path(filepath)
        
        if not path.exists():
            raise FileNotFoundError(f"Archivo no encontrado: {filepath}")
        
        # Detectar encoding
        encodings = ['utf-8', 'latin-1', 'cp1252', 'iso-8859-1']
        content = None
        
        for enc in encodings:
            try:
                with open(path, 'r', encoding=enc) as f:
                    content = f.read()
                break
            except UnicodeDecodeError:
                continue
        
        if content is None:
            raise ValueError(f"No se pudo decodificar el archivo: {filepath}")
        
        lines = content.splitlines()
        
        # Parser de M3U
        current_channel = None
        
        for line in lines:
            line = line.strip()
            
            if not line or line.startswith('#EXTM3U'):
                continue
            
            if line.startswith('#EXTINF:'):
                # Parsear línea EXTINF
                current_channel = self._parse_extinf(line)
            
            elif not line.startswith('#') and current_channel:
                # Es una URL
                current_channel.url = line
                self.channels.append(current_channel)
                current_channel = None
        
        return len(self.channels)
    
    def _parse_extinf(self, line: str) -> Channel:
        """Parsea una línea #EXTINF."""
        channel = Channel(name="", url="")
        
        # Extraer duración
        match = re.match(r'#EXTINF:(-?\d+)', line)
        if match:
            channel.duration = int(match.group(1))
        
        # Extraer atributos
        attrs_pattern = r'(\w+(?:-\w+)*)="([^"]*)"'
        for attr_match in re.finditer(attrs_pattern, line):
            key = attr_match.group(1).lower()
            value = attr_match.group(2)
            
            if key == 'tvg-id':
                channel.tvg_id = value
            elif key == 'tvg-name':
                channel.tvg_name = value
            elif key == 'tvg-logo':
                channel.tvg_logo = value
            elif key == 'group-title':
                channel.group = value
            elif key == 'tvg-country':
                channel.country_code = value
            elif key == 'tvg-language':
                channel.language = value
            else:
                channel.extra_attrs[key] = value
        
        # Extraer nombre del canal (después de la última coma)
        comma_idx = line.rfind(',')
        if comma_idx != -1:
            channel.name = line[comma_idx + 1:].strip()
        
        return channel
    
    def categorize_all(self, progress_callback=None) -> Tuple[int, int]:
        """
        Categoriza todos los canales.
        
        Returns:
            Tupla (canales_con_match_bd, canales_con_fallback)
        """
        db_matches = 0
        fallback_matches = 0
        total = len(self.channels)
        
        for i, channel in enumerate(self.channels):
            self._categorize_channel(channel)
            
            if channel.db_matched:
                db_matches += 1
            elif channel.category:
                fallback_matches += 1
            
            if progress_callback:
                progress_callback(i + 1, total)
        
        return db_matches, fallback_matches
    
    def _categorize_channel(self, channel: Channel):
        """Categoriza un canal individual."""
        # Intentar match en base de datos
        country_hint = channel.country_code or channel.extra_attrs.get('tvg-country')
        db_channel, score = self.db.find_channel(channel.name, country_hint)
        
        if db_channel and score >= FUZZY_THRESHOLD:
            # Enriquecer con datos de la BD
            channel.db_matched = True
            channel.db_match_score = score
            channel.db_id = db_channel.get("id")
            
            # Categorías
            categories = db_channel.get("categories", [])
            if categories:
                channel.categories = categories
                # Usar la primera categoría como principal
                cat_id = categories[0]
                channel.category = self.db.get_category_name(cat_id)
            
            # País
            if not channel.country_code:
                channel.country_code = db_channel.get("country")
            if channel.country_code:
                channel.country = self.db.get_country_name(channel.country_code)
                channel.country_flag = self.db.get_country_flag(channel.country_code)
            
            # Idioma - obtener del país si no está definido
            if not channel.language and channel.country_code:
                country_info = self.db.countries.get(channel.country_code)
                if country_info and country_info.languages:
                    lang_code = country_info.languages[0]
                    channel.language = self.db.get_language_name(lang_code)
                    channel.languages = country_info.languages
            
            # Otros metadatos
            channel.network = db_channel.get("network")
            channel.website = db_channel.get("website")
            channel.is_nsfw = db_channel.get("is_nsfw", False)
            
            # Logo (usar de BD si no tiene)
            if not channel.tvg_logo and db_channel.get("logo"):
                channel.tvg_logo = db_channel.get("logo")
        
        else:
            # Fallback a patrones regex
            self._categorize_by_patterns(channel)
    
    def _categorize_by_patterns(self, channel: Channel):
        """Categoriza usando patrones regex como fallback."""
        # Texto a analizar
        search_text = f"{channel.name} {channel.tvg_name} {channel.group}"
        
        # Limpiar resoluciones y tags
        search_text = re.sub(r'\(\d+p\)|\[.*?\]', '', search_text, flags=re.IGNORECASE)
        
        # Prioridad de categorías
        priority = ["Sports", "News", "Movies", "Kids", "Documentary", 
                   "Music", "Religious", "Entertainment", "General"]
        
        for cat in priority:
            if cat in self._fallback_patterns:
                if self._fallback_patterns[cat].search(search_text):
                    channel.category = cat
                    return
    
    def get_statistics(self) -> Dict[str, Any]:
        """Genera estadísticas de la categorización."""
        stats = {
            "total_channels": len(self.channels),
            "db_matched": sum(1 for c in self.channels if c.db_matched),
            "with_category": sum(1 for c in self.channels if c.category),
            "with_country": sum(1 for c in self.channels if c.country),
            "with_language": sum(1 for c in self.channels if c.language),
            "nsfw_count": sum(1 for c in self.channels if c.is_nsfw),
            "categories": {},
            "countries": {},
            "match_scores": [],
        }
        
        for channel in self.channels:
            # Categorías
            cat = channel.category or "Sin categoría"
            stats["categories"][cat] = stats["categories"].get(cat, 0) + 1
            
            # Países
            if channel.country:
                country_display = f"{channel.country_flag} {channel.country}" if channel.country_flag else channel.country
                stats["countries"][country_display] = stats["countries"].get(country_display, 0) + 1
            
            # Scores
            if channel.db_matched:
                stats["match_scores"].append(channel.db_match_score)
        
        # Ordenar
        stats["categories"] = dict(sorted(stats["categories"].items(), key=lambda x: -x[1]))
        stats["countries"] = dict(sorted(stats["countries"].items(), key=lambda x: -x[1]))
        
        return stats
    
    def save_playlist(self, filepath: str, sort_by: str = "category", 
                     include_enriched: bool = True, format: str = "m3u"):
        """
        Guarda la playlist procesada.
        
        Args:
            filepath: Ruta del archivo de salida
            sort_by: Criterio de ordenación (category, country, name, original)
            include_enriched: Incluir metadatos enriquecidos
            format: Formato de salida (m3u, json, csv, folders)
        """
        if format == "m3u":
            self._save_m3u(filepath, sort_by, include_enriched)
        elif format == "json":
            self._save_json(filepath)
        elif format == "csv":
            self._save_csv(filepath)
        elif format == "folders":
            self._save_folders(filepath, sort_by)
        else:
            raise ValueError(f"Formato no soportado: {format}")
    
    def _save_m3u(self, filepath: str, sort_by: str, include_enriched: bool):
        """Guarda como M3U/M3U8 (formato estándar IPTV)."""
        # Ordenar canales
        channels = self._sort_channels(sort_by)
        
        # Agrupar por categoría/país si corresponde
        groups = {}
        for channel in channels:
            if sort_by == "category":
                key = channel.category or "Sin categoría"
            elif sort_by == "country":
                key = channel.country or "Internacional"
            else:
                key = "Todos"
            
            if key not in groups:
                groups[key] = []
            groups[key].append(channel)
        
        # Escribir archivo (siempre UTF-8 para m3u8)
        with open(filepath, 'w', encoding='utf-8') as f:
            # Header compatible con VLC y apps IPTV
            f.write("#EXTM3U\n")
            f.write(f"#PLAYLIST:PL-Categorize v{VERSION}\n")
            
            for group_name in sorted(groups.keys()):
                # Comentario de sección (opcional, ayuda a navegación)
                f.write(f"\n# === {group_name} ({len(groups[group_name])} canales) ===\n")
                for channel in groups[group_name]:
                    f.write(channel.to_m3u_line(include_enriched) + "\n")
                    f.write(channel.url + "\n")
    
    def _save_json(self, filepath: str):
        """Guarda como JSON."""
        data = {
            "generated": datetime.now().isoformat(),
            "version": VERSION,
            "total_channels": len(self.channels),
            "channels": []
        }
        
        for channel in self.channels:
            ch_data = {
                "name": channel.name,
                "url": channel.url,
                "category": channel.category,
                "categories": channel.categories,
                "country": channel.country,
                "country_code": channel.country_code,
                "language": channel.language,
                "logo": channel.tvg_logo,
                "network": channel.network,
                "website": channel.website,
                "is_nsfw": channel.is_nsfw,
                "db_matched": channel.db_matched,
                "match_score": channel.db_match_score,
            }
            data["channels"].append(ch_data)
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    
    def _save_csv(self, filepath: str):
        """Guarda como CSV."""
        import csv
        
        fieldnames = ['name', 'url', 'category', 'country', 'language', 
                     'logo', 'network', 'website', 'is_nsfw', 'db_matched', 'match_score']
        
        with open(filepath, 'w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            
            for channel in self.channels:
                writer.writerow({
                    'name': channel.name,
                    'url': channel.url,
                    'category': channel.category or '',
                    'country': channel.country or '',
                    'language': channel.language or '',
                    'logo': channel.tvg_logo or '',
                    'network': channel.network or '',
                    'website': channel.website or '',
                    'is_nsfw': channel.is_nsfw,
                    'db_matched': channel.db_matched,
                    'match_score': channel.db_match_score,
                })
    
    def _save_folders(self, base_path: str, sort_by: str):
        """Guarda en estructura de carpetas con archivos M3U8 separados."""
        base = Path(base_path)
        base.mkdir(parents=True, exist_ok=True)
        
        # Agrupar
        groups = {}
        for channel in self.channels:
            if sort_by == "category":
                key = channel.category or "Sin categoría"
            elif sort_by == "country":
                key = channel.country or "Internacional"
            else:
                key = "Todos"
            
            # Sanitizar nombre para sistema de archivos
            safe_key = re.sub(r'[<>:"/\\|?*]', '_', key)
            
            if safe_key not in groups:
                groups[safe_key] = []
            groups[safe_key].append(channel)
        
        # Crear archivo por cada grupo (UTF-8 = .m3u8)
        for group_name, channels in groups.items():
            group_file = base / f"{group_name}.m3u8"
            
            with open(group_file, 'w', encoding='utf-8') as f:
                f.write("#EXTM3U\n")
                f.write(f"#PLAYLIST:{group_name}\n")
                for channel in channels:
                    f.write(channel.to_m3u_line(True) + "\n")
                    f.write(channel.url + "\n")
        
        # Crear archivo índice
        index_file = base / "_index.m3u8"
        with open(index_file, 'w', encoding='utf-8') as f:
            f.write("#EXTM3U\n")
            f.write("#PLAYLIST:Índice de Categorías\n")
            for group_name in sorted(groups.keys()):
                f.write(f"#EXTINF:-1 group-title=\"Índice\",📁 {group_name} ({len(groups[group_name])} canales)\n")
                f.write(f"{group_name}.m3u8\n")
    
    def _sort_channels(self, sort_by: str) -> List[Channel]:
        """Ordena los canales según el criterio especificado."""
        if sort_by == "category":
            return sorted(self.channels, key=lambda c: (c.category or "zzz", c.name.lower()))
        elif sort_by == "country":
            return sorted(self.channels, key=lambda c: (c.country or "zzz", c.name.lower()))
        elif sort_by == "name":
            return sorted(self.channels, key=lambda c: c.name.lower())
        else:
            return self.channels


# =============================================================================
# INTERFAZ DE LÍNEA DE COMANDOS
# =============================================================================

def print_banner():
    """Muestra el banner de la aplicación."""
    if console:
        console.print(Panel(
            "[bold cyan]🎬 PL-Categorize v3.0[/bold cyan]\n"
            "[dim]Categorizador Profesional de Playlists IPTV[/dim]\n"
            "[dim]Base de datos: iptv-org.github.io[/dim]",
            box=box.ROUNDED
        ))
    else:
        print("=" * 50)
        print("  PL-Categorize v3.0")
        print("  Categorizador Profesional de Playlists IPTV")
        print("=" * 50)


def print_stats(stats: Dict[str, Any]):
    """Muestra las estadísticas."""
    if not console:
        print(f"\nTotal canales: {stats['total_channels']}")
        print(f"Con match en BD: {stats['db_matched']}")
        print(f"Con categoría: {stats['with_category']}")
        return
    
    # Panel de resumen
    total = stats['total_channels']
    db_pct = stats['db_matched'] / total * 100 if total > 0 else 0
    cat_pct = stats['with_category'] / total * 100 if total > 0 else 0
    country_pct = stats['with_country'] / total * 100 if total > 0 else 0
    
    summary = f"""
   [bold]Total de canales:[/bold]     {total:,}
   [bold]Match en BD:[/bold]          {stats['db_matched']:,} ({db_pct:.1f}%)
   [bold]Con categoría:[/bold]        {stats['with_category']:,} ({cat_pct:.1f}%)
   [bold]Con país:[/bold]             {stats['with_country']:,} ({country_pct:.1f}%)
   [bold]Contenido adulto:[/bold]     {stats['nsfw_count']:,}
"""
    console.print(Panel(summary, title="📊 RESUMEN", box=box.ROUNDED))
    
    # Tabla de categorías
    if stats['categories']:
        table = Table(title="📁 Distribución por Categoría", box=box.ROUNDED)
        table.add_column("Categoría", style="cyan")
        table.add_column("Canales", justify="right")
        table.add_column("Porcentaje", justify="right")
        table.add_column("Barra", width=20)
        
        max_count = max(stats['categories'].values()) if stats['categories'] else 1
        for cat, count in list(stats['categories'].items())[:15]:
            pct = count / total * 100
            bar_len = int(count / max_count * 20)
            bar = "█" * bar_len + "░" * (20 - bar_len)
            table.add_row(cat, str(count), f"{pct:.1f}%", bar)
        
        console.print(table)
    
    # Tabla de países (top 10)
    if stats['countries']:
        table = Table(title="🌍 Distribución por País (Top 10)", box=box.ROUNDED)
        table.add_column("País", style="green")
        table.add_column("Canales", justify="right")
        table.add_column("Porcentaje", justify="right")
        
        for country, count in list(stats['countries'].items())[:10]:
            pct = count / total * 100
            table.add_row(country, str(count), f"{pct:.1f}%")
        
        console.print(table)


def print_preview(categorizer: PlaylistCategorizer, limit: int = 30):
    """Muestra una vista previa de los canales."""
    if not console:
        for i, ch in enumerate(categorizer.channels[:limit], 1):
            print(f"{i}. {ch.name} | {ch.category or '---'} | {ch.country or '---'}")
        return
    
    table = Table(title=f"📺 Vista Previa ({limit} canales)", box=box.ROUNDED)
    table.add_column("#", style="dim", width=4)
    table.add_column("Canal", style="white", max_width=30)
    table.add_column("Categoría", style="cyan")
    table.add_column("País", style="green")
    table.add_column("Idioma", style="yellow")
    table.add_column("Match", style="magenta", justify="right")
    
    for i, ch in enumerate(categorizer.channels[:limit], 1):
        country_display = f"{ch.country_flag} {ch.country}" if ch.country_flag else (ch.country or "---")
        match_display = f"{ch.db_match_score}%" if ch.db_matched else "regex"
        table.add_row(
            str(i),
            ch.name[:30],
            ch.category or "---",
            country_display[:15],
            ch.language or "---",
            match_display
        )
    
    console.print(table)


def interactive_mode(filepath: str):
    """Modo interactivo con prompts."""
    print_banner()
    
    categorizer = PlaylistCategorizer()
    
    # Cargar BD
    if console:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            transient=True
        ) as progress:
            task = progress.add_task("📥 Cargando base de datos de canales...", total=None)
            categorizer.initialize(force_update=False)
            progress.update(task, completed=True)
        
        db_info = f"BD: {len(categorizer.db.channels):,} canales | {len(categorizer.db.categories)} categorías | {len(categorizer.db.countries)} países"
        console.print(f"[green]✓[/green] {db_info}")
    else:
        print("Cargando base de datos...")
        categorizer.initialize()
        print(f"BD cargada: {len(categorizer.db.channels)} canales")
    
    # Cargar playlist
    if console:
        console.print(f"\n📂 Cargando playlist: [cyan]{filepath}[/cyan]")
    
    try:
        count = categorizer.load_playlist(filepath)
        if console:
            console.print(f"[green]✓[/green] Cargados {count:,} canales")
        else:
            print(f"Cargados {count} canales")
    except Exception as e:
        if console:
            console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)
    
    # Categorizar
    if console:
        console.print("\n🔍 Categorizando canales...")
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
        ) as progress:
            task = progress.add_task("Analizando...", total=len(categorizer.channels))
            
            def update_progress(current, total):
                progress.update(task, completed=current)
            
            db_matches, fallback_matches = categorizer.categorize_all(update_progress)
        
        console.print(f"[green]✓[/green] Match en BD: {db_matches:,} | Fallback: {fallback_matches:,}")
    else:
        db_matches, fallback_matches = categorizer.categorize_all()
    
    # Estadísticas
    stats = categorizer.get_statistics()
    print_stats(stats)
    
    # Vista previa
    if console and Confirm.ask("\n[cyan]¿Ver vista previa de canales?[/cyan]", default=True):
        print_preview(categorizer)
    
    # Guardar
    if console and Confirm.ask("\n[cyan]¿Guardar playlist categorizada?[/cyan]", default=True):
        console.print("\n[cyan]Formato de salida:[/cyan]")
        console.print("  [bold]1.[/bold] M3U (estándar)")
        console.print("  [bold]2.[/bold] Carpetas (un archivo M3U por categoría)")
        console.print("  [bold]3.[/bold] JSON (datos estructurados)")
        console.print("  [bold]4.[/bold] CSV (hoja de cálculo)")
        
        format_choice = Prompt.ask("Selección", choices=["1", "2", "3", "4"], default="1")
        format_map = {"1": "m3u", "2": "folders", "3": "json", "4": "csv"}
        output_format = format_map[format_choice]
        
        console.print("\n[cyan]Organizar por:[/cyan]")
        console.print("  [bold]1.[/bold] Categoría")
        console.print("  [bold]2.[/bold] País")
        console.print("  [bold]3.[/bold] Nombre")
        console.print("  [bold]4.[/bold] Original")
        
        sort_choice = Prompt.ask("Selección", choices=["1", "2", "3", "4"], default="1")
        sort_map = {"1": "category", "2": "country", "3": "name", "4": "original"}
        sort_by = sort_map[sort_choice]
        
        # Generar nombre de salida
        input_path = Path(filepath)
        if output_format == "folders":
            output_path = str(input_path.parent / f"{input_path.stem}_categorizado")
        else:
            ext = {"m3u": ".m3u", "json": ".json", "csv": ".csv"}[output_format]
            output_path = str(input_path.parent / f"{input_path.stem}_categorizado{ext}")
        
        console.print(f"\n💾 Guardando: [cyan]{output_path}[/cyan]")
        categorizer.save_playlist(output_path, sort_by=sort_by, format=output_format)
        
        if output_format == "folders":
            folder_count = len(list(Path(output_path).glob("*.m3u")))
            console.print(f"[green]✓[/green] Creados {folder_count} archivos")
        else:
            console.print(f"[green]✓[/green] Guardado correctamente")
    
    if console:
        console.print("\n[bold green]✨ Proceso completado[/bold green]")


def main():
    """Función principal."""
    parser = argparse.ArgumentParser(
        description="PL-Categorize v3.0 - Categorizador Profesional de Playlists IPTV",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ejemplos:
  %(prog)s lista.m3u                          # Modo interactivo
  %(prog)s lista.m3u -o salida.m3u            # Especificar archivo de salida
  %(prog)s lista.m3u --format json            # Exportar como JSON
  %(prog)s lista.m3u --format folders         # Crear carpetas por categoría
  %(prog)s lista.m3u --by country             # Organizar por país
  %(prog)s lista.m3u --update-db              # Forzar actualización de la BD
  %(prog)s lista.m3u --stats-only             # Solo mostrar estadísticas
        """
    )
    
    parser.add_argument("playlist", help="Archivo playlist M3U/M3U8 de entrada")
    parser.add_argument("-o", "--output", help="Archivo o directorio de salida")
    parser.add_argument("--by", choices=["category", "country", "name", "original"],
                       default="category", help="Criterio de organización (default: category)")
    parser.add_argument("--format", choices=["m3u", "json", "csv", "folders"],
                       default="m3u", help="Formato de salida (default: m3u)")
    parser.add_argument("--update-db", action="store_true",
                       help="Forzar actualización de la base de datos")
    parser.add_argument("--stats-only", action="store_true",
                       help="Solo mostrar estadísticas, no guardar")
    parser.add_argument("--no-enrich", action="store_true",
                       help="No incluir metadatos enriquecidos en la salida")
    parser.add_argument("--preview", type=int, metavar="N",
                       help="Mostrar vista previa de N canales")
    parser.add_argument("-v", "--version", action="version", version=f"%(prog)s {VERSION}")
    
    args = parser.parse_args()
    
    # Verificar archivo
    if not Path(args.playlist).exists():
        print(f"Error: Archivo no encontrado: {args.playlist}")
        sys.exit(1)
    
    # Si no hay output y no es stats-only, modo interactivo
    if not args.output and not args.stats_only and RICH_AVAILABLE:
        interactive_mode(args.playlist)
        return
    
    # Modo directo
    print_banner()
    
    categorizer = PlaylistCategorizer()
    
    # Cargar BD
    if console:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            transient=True
        ) as progress:
            task = progress.add_task("📥 Cargando base de datos...", total=None)
            categorizer.initialize(force_update=args.update_db)
            progress.update(task, completed=True)
        
        db_info = f"BD: {len(categorizer.db.channels):,} canales | {len(categorizer.db.categories)} categorías"
        console.print(f"[green]✓[/green] {db_info}")
    else:
        print("Cargando base de datos...")
        categorizer.initialize(force_update=args.update_db)
    
    # Cargar playlist
    if console:
        console.print(f"\n📂 Cargando: [cyan]{args.playlist}[/cyan]")
    
    count = categorizer.load_playlist(args.playlist)
    
    if console:
        console.print(f"[green]✓[/green] Cargados {count:,} canales")
    
    # Categorizar
    if console:
        console.print("\n🔍 Categorizando...")
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
        ) as progress:
            task = progress.add_task("Analizando...", total=len(categorizer.channels))
            
            def update_progress(current, total):
                progress.update(task, completed=current)
            
            db_matches, fallback_matches = categorizer.categorize_all(update_progress)
        
        console.print(f"[green]✓[/green] BD: {db_matches:,} | Fallback: {fallback_matches:,}")
    else:
        db_matches, fallback_matches = categorizer.categorize_all()
    
    # Estadísticas
    stats = categorizer.get_statistics()
    print_stats(stats)
    
    # Vista previa
    if args.preview and args.preview > 0:
        print_preview(categorizer, args.preview)
    
    # Guardar
    if not args.stats_only:
        output_path = args.output
        if not output_path:
            input_path = Path(args.playlist)
            if args.format == "folders":
                output_path = str(input_path.parent / f"{input_path.stem}_categorizado")
            else:
                ext = {"m3u": ".m3u", "json": ".json", "csv": ".csv"}[args.format]
                output_path = str(input_path.parent / f"{input_path.stem}_categorizado{ext}")
        
        if console:
            console.print(f"\n💾 Guardando ({args.format}): [cyan]{output_path}[/cyan]")
        
        categorizer.save_playlist(
            output_path,
            sort_by=args.by,
            include_enriched=not args.no_enrich,
            format=args.format
        )
        
        if console:
            if args.format == "folders":
                folder_count = len(list(Path(output_path).glob("*.m3u")))
                console.print(f"[green]✓[/green] Creadas {folder_count} carpetas/archivos")
            else:
                console.print(f"[green]✓[/green] Guardado correctamente")
    
    if console:
        console.print("\n[bold green]✨ Proceso completado[/bold green]")


if __name__ == "__main__":
    main()
