import re
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote_plus
import xml.etree.ElementTree as ET

from django.core.management.base import BaseCommand, CommandError
from django.utils.text import slugify

from api.models import Residence

XML_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
XML_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML_NS_PACKAGE_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"m": XML_NS_MAIN, "r": XML_NS_REL, "pr": XML_NS_PACKAGE_REL}

HOUSE_SAMPLE_IMAGES = [
    "https://images.pexels.com/photos/106399/pexels-photo-106399.jpeg",
    "https://images.pexels.com/photos/323780/pexels-photo-323780.jpeg",
    "https://images.pexels.com/photos/2102587/pexels-photo-2102587.jpeg",
    "https://images.pexels.com/photos/1571460/pexels-photo-1571460.jpeg",
    "https://images.pexels.com/photos/1643384/pexels-photo-1643384.jpeg",
]

BEACH_SAMPLE_IMAGES = [
    "https://images.pexels.com/photos/1450360/pexels-photo-1450360.jpeg",
    "https://images.pexels.com/photos/189296/pexels-photo-189296.jpeg",
    "https://images.pexels.com/photos/261102/pexels-photo-261102.jpeg",
    "https://images.pexels.com/photos/1174732/pexels-photo-1174732.jpeg",
    "https://images.pexels.com/photos/457882/pexels-photo-457882.jpeg",
]

CITY_COORDS = {
    "Playa del Carmen": (20.6296, -87.0739),
    "Tulum": (20.2114, -87.4654),
    "Akumal": (20.3964, -87.3144),
}


class Command(BaseCommand):
    help = (
        "Importa residencias desde un archivo .xlsx, hoja 'Directorio de propiedades'. "
        "Ignora columnas de breezway/angelhost."
    )

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="Ruta al archivo .xlsx")
        parser.add_argument(
            "--sheet",
            default="Directorio de propiedades",
            help="Nombre de la pestaña a importar",
        )
        parser.add_argument(
            "--default-nightly-rate",
            type=int,
            default=150,
            help="Tarifa USD por noche cuando el Excel no trae precio",
        )
        parser.add_argument("--dry-run", action="store_true", help="No escribe en la BD")

    def handle(self, *args, **options):
        file_path = Path(options["file"]).expanduser()
        sheet_name = options["sheet"]
        default_rate = max(1, options["default_nightly_rate"])
        dry_run = options["dry_run"]

        if not file_path.exists():
            raise CommandError(f"No existe el archivo: {file_path}")
        if file_path.suffix.lower() != ".xlsx":
            raise CommandError("El archivo debe ser .xlsx")

        rows = _read_sheet_rows(file_path, sheet_name)
        if not rows:
            self.stdout.write(self.style.WARNING("No se encontraron filas para importar."))
            return

        created = 0
        updated = 0
        skipped = 0
        warnings: List[str] = []

        for row in rows:
            row_number = row["__rownum"]
            mapped = _map_row_to_residence(row, default_rate=default_rate)

            if mapped is None:
                skipped += 1
                continue

            slug = mapped["slug"]
            defaults = {k: v for k, v in mapped.items() if k != "slug"}
            exists = Residence.objects.filter(slug=slug).exists()

            if dry_run:
                updated += int(exists)
                created += int(not exists)
                continue

            _, was_created = Residence.objects.update_or_create(slug=slug, defaults=defaults)
            if was_created:
                created += 1
            else:
                updated += 1

            if not row.get("N"):
                warnings.append(
                    f"Fila {row_number}: MAPS vacío, se generó URL con dirección/coords."
                )

        mode = "DRY-RUN" if dry_run else "IMPORT"
        self.stdout.write(
            self.style.SUCCESS(
                f"[{mode}] creadas={created} actualizadas={updated} omitidas={skipped}"
            )
        )

        if warnings:
            self.stdout.write(self.style.WARNING("Avisos:"))
            for line in warnings[:20]:
                self.stdout.write(f"- {line}")
            if len(warnings) > 20:
                self.stdout.write(f"- ... {len(warnings) - 20} avisos adicionales")


def _read_sheet_rows(file_path: Path, sheet_name: str) -> List[Dict[str, str]]:
    with zipfile.ZipFile(file_path) as zf:
        shared_strings = _read_shared_strings(zf)
        workbook = ET.fromstring(zf.read("xl/workbook.xml"))
        workbook_rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))

        rel_map = {
            rel.attrib["Id"]: rel.attrib["Target"]
            for rel in workbook_rels.findall("pr:Relationship", NS)
        }

        sheets = workbook.find("m:sheets", NS)
        if sheets is None:
            raise CommandError("No se encontró la lista de hojas en el workbook.")

        target = None
        for sheet in sheets.findall("m:sheet", NS):
            if sheet.attrib.get("name") == sheet_name:
                rid = sheet.attrib.get(f"{{{XML_NS_REL}}}id")
                if rid:
                    target = rel_map.get(rid)
                break

        if not target:
            available = [s.attrib.get("name", "") for s in sheets.findall("m:sheet", NS)]
            raise CommandError(
                f"No se encontró la hoja '{sheet_name}'. Hojas disponibles: {available}"
            )

        sheet_xml_path = f"xl/{target.lstrip('/')}"
        if sheet_xml_path not in zf.namelist():
            raise CommandError(f"No se encontró el XML de la hoja: {sheet_xml_path}")

        sheet_xml = ET.fromstring(zf.read(sheet_xml_path))
        sheet_data = sheet_xml.find("m:sheetData", NS)
        if sheet_data is None:
            return []

        rows = []
        for row in sheet_data.findall("m:row", NS):
            row_num = int(row.attrib.get("r", "0") or "0")
            if row_num <= 2:
                continue

            values: Dict[str, str] = {"__rownum": str(row_num)}
            has_content = False
            for cell in row.findall("m:c", NS):
                ref = cell.attrib.get("r", "")
                col = _cell_col(ref)
                if not col:
                    continue
                value = _cell_text(cell, shared_strings)
                values[col] = value
                if value:
                    has_content = True

            if has_content:
                rows.append(values)

        return rows


def _read_shared_strings(zf: zipfile.ZipFile) -> List[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []

    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    out: List[str] = []
    for item in root.findall("m:si", NS):
        text_parts = [node.text or "" for node in item.iter(f"{{{XML_NS_MAIN}}}t")]
        out.append("".join(text_parts))
    return out


def _cell_col(cell_ref: str) -> str:
    match = re.match(r"([A-Z]+)", cell_ref or "")
    return match.group(1) if match else ""


def _cell_text(cell: ET.Element, shared: List[str]) -> str:
    cell_type = cell.attrib.get("t")
    v_node = cell.find("m:v", NS)
    inline_node = cell.find("m:is", NS)

    if cell_type == "s" and v_node is not None and v_node.text:
        index = int(v_node.text)
        if 0 <= index < len(shared):
            return shared[index].strip()
        return v_node.text.strip()

    if cell_type == "inlineStr" and inline_node is not None:
        t_node = inline_node.find("m:t", NS)
        return (t_node.text or "").strip() if t_node is not None else ""

    if v_node is not None and v_node.text:
        return v_node.text.strip()

    return ""


def _map_row_to_residence(row: Dict[str, str], default_rate: int) -> Optional[Dict]:
    row_num = int(row.get("__rownum", "0") or "0")
    code = _clean(row.get("F"))
    name = _clean(row.get("H"))
    category = _clean(row.get("L"))

    if not name:
        return None
    if "cuentas cerradas" in name.lower():
        return None
    if not category:
        return None

    slug_base = slugify(code or name)[:150]
    if not slug_base:
        return None
    slug = _build_row_slug(slug_base, row_num=row_num)

    address = _clean(row.get("M"))[:200]
    map_url = _clean(row.get("N"))
    destination = _normalize_destination(row.get("G"), address=address, name=name, map_url=map_url)

    lat_lon = _extract_lat_lon(map_url)
    if lat_lon is None:
        lat_lon = CITY_COORDS.get(destination, CITY_COORDS["Playa del Carmen"])
    latitude, longitude = lat_lon

    if not map_url:
        map_url = _build_map_url(address=address, latitude=latitude, longitude=longitude)
    if len(map_url) > 200:
        map_url = _build_map_url(address="", latitude=latitude, longitude=longitude)

    bedrooms = max(1, _parse_int(row.get("Q"), default=1))
    beds = max(1, bedrooms)
    guests = max(2, beds * 2)
    bathrooms = _parse_bathrooms(row.get("R"), default=Decimal("1.0"))
    amenities = _build_amenities(row)
    status = Residence.Status.ACTIVE if _parse_bool(row.get("K")) else Residence.Status.DRAFT

    owner = _clean(row.get("I")) or "Vimex Property Team"
    view_text = _clean(row.get("P"))
    short_description = _build_short_description(category=category, destination=destination, view=view_text)
    description = _build_description(
        category=category,
        address=address,
        destination=destination,
        view=view_text,
    )

    image_url, image_gallery = _build_sample_images(
        slug=slug,
        destination=destination,
        view=view_text,
    )
    nightly_rate_usd, promotional_nightly_rate_usd = _build_sample_rates(
        slug=slug,
        bedrooms=bedrooms,
        destination=destination,
        category=category,
        fallback_rate=default_rate,
    )

    return {
        "slug": slug,
        "name": name[:200],
        "owner_display_name": owner[:120],
        "status": status,
        "short_description": short_description,
        "description": description,
        "destination": destination[:120],
        "zone": "",
        "address": address,
        "latitude": latitude,
        "longitude": longitude,
        "map_location_url": map_url,
        "category": category[:120],
        "bedrooms": bedrooms,
        "beds": beds,
        "bathrooms": bathrooms,
        "guests": guests,
        "amenities": amenities,
        "nightly_rate_usd": nightly_rate_usd,
        "promotional_nightly_rate_usd": promotional_nightly_rate_usd,
        "min_nights": 1,
        "image_url": image_url,
        "image_gallery": image_gallery,
    }


def _clean(value: Optional[str]) -> str:
    return (value or "").strip()


def _normalize_destination(raw_value: Optional[str], address: str, name: str, map_url: str) -> str:
    raw = _clean(raw_value).lower()
    if raw:
        if "playa" in raw:
            return "Playa del Carmen"
        if "tulum" in raw:
            return "Tulum"
        if "akumal" in raw:
            return "Akumal"
        return _clean(raw_value).title()

    joined = f"{address} {name} {map_url}".lower()
    if "tulum" in joined:
        return "Tulum"
    if "akumal" in joined:
        return "Akumal"
    if "playa del carmen" in joined or "playacar" in joined:
        return "Playa del Carmen"
    return "Playa del Carmen"


def _parse_int(value: Optional[str], default: int = 0) -> int:
    text = _clean(value)
    if not text:
        return default

    match = re.search(r"\d+", text)
    if not match:
        return default
    try:
        return int(match.group(0))
    except ValueError:
        return default


def _parse_bathrooms(value: Optional[str], default: Decimal) -> Decimal:
    text = _clean(value).lower().replace(",", ".")
    if not text:
        return default

    half_match = re.match(r"^\s*(\d+)\s*y\s*1/2\s*$", text)
    if half_match:
        return (Decimal(half_match.group(1)) + Decimal("0.5")).quantize(Decimal("0.1"))

    direct_match = re.search(r"\d+(?:\.\d+)?", text)
    if direct_match:
        try:
            return Decimal(direct_match.group(0)).quantize(Decimal("0.1"))
        except (InvalidOperation, ValueError):
            return default

    return default


def _parse_bool(value: Optional[str]) -> bool:
    text = _clean(value).lower()
    if not text:
        return False

    if text in {"1", "si", "sí", "yes", "true", "y", "x"}:
        return True
    if text in {"0", "no", "false"}:
        return False

    try:
        return float(text) > 0
    except ValueError:
        return False


def _build_amenities(row: Dict[str, str]) -> List[str]:
    amenities: List[str] = []

    if _parse_bool(row.get("S")):
        amenities.append("hot-tub")
    if any(_parse_bool(row.get(col)) for col in ("V", "W", "X")):
        amenities.append("patio")
    if any(_parse_bool(row.get(col)) for col in ("Y", "Z")):
        amenities.append("parking")
    if any(_parse_bool(row.get(col)) for col in ("AA", "AB")):
        amenities.append("pool")
    if _parse_bool(row.get("AC")):
        amenities.append("laundry")

    view_value = _clean(row.get("P")).lower()
    if "mar" in view_value or "ocean" in view_value:
        amenities.append("ocean-view")

    return _unique_list(amenities)


def _build_short_description(category: str, destination: str, view: str) -> str:
    base = f"{category} en {destination}"
    if view:
        return f"{base} con vista {view.lower()}."
    return f"{base}."


def _build_description(category: str, address: str, destination: str, view: str) -> str:
    parts = [f"{category} ubicado en {destination}."]
    if address:
        parts.append(f"Dirección: {address}.")
    if view:
        parts.append(f"Vista: {view}.")
    return " ".join(parts)


def _build_sample_images(slug: str, destination: str, view: str) -> Tuple[str, List[str]]:
    pool = BEACH_SAMPLE_IMAGES if _is_beach_property(destination=destination, view=view) else HOUSE_SAMPLE_IMAGES
    start = _stable_index(slug, size=len(pool))
    ordered = [pool[(start + offset) % len(pool)] for offset in range(4)]
    return ordered[0], ordered[1:]


def _build_sample_rates(
    slug: str,
    bedrooms: int,
    destination: str,
    category: str,
    fallback_rate: int,
) -> Tuple[int, Optional[int]]:
    nightly_rate = _build_sample_nightly_rate(
        slug=slug,
        bedrooms=bedrooms,
        destination=destination,
        category=category,
        fallback_rate=fallback_rate,
    )

    # Promotional discount for roughly half the properties.
    has_promo = _stable_index(f"{slug}-promo-flag", size=2) == 0
    if not has_promo:
        return nightly_rate, None

    discount_steps = [0.10, 0.12, 0.15, 0.18]
    discount = discount_steps[_stable_index(f"{slug}-promo-rate", size=len(discount_steps))]
    promotional_rate = _round_to_nearest_5(nightly_rate * (1 - discount))
    if promotional_rate >= nightly_rate:
        promotional_rate = max(1, nightly_rate - 5)

    return nightly_rate, promotional_rate


def _build_sample_nightly_rate(
    slug: str,
    bedrooms: int,
    destination: str,
    category: str,
    fallback_rate: int,
) -> int:
    destination_bonus_map = {
        "Playa del Carmen": 40,
        "Tulum": 90,
        "Akumal": 70,
    }
    destination_bonus = destination_bonus_map.get(destination, 50)

    category_text = _clean(category).lower()
    if "villa" in category_text:
        category_bonus = 120
    elif "penthouse" in category_text:
        category_bonus = 100
    elif "casa" in category_text or "home" in category_text:
        category_bonus = 80
    elif "departamento" in category_text or "apartment" in category_text:
        category_bonus = 35
    else:
        category_bonus = 55

    bedrooms_value = max(1, bedrooms)
    seeded_offset = _stable_index(f"{slug}-rate", size=15) * 14
    computed = 95 + (bedrooms_value * 65) + destination_bonus + category_bonus + seeded_offset
    base = max(fallback_rate, computed)
    return _round_to_nearest_5(base)


def _is_beach_property(destination: str, view: str) -> bool:
    destination_text = _clean(destination).lower()
    view_text = _clean(view).lower()
    beach_keywords = (
        "playa",
        "beach",
        "mar",
        "ocean",
        "sea",
        "tulum",
        "akumal",
        "cancun",
        "mayakoba",
        "riviera",
        "cozumel",
    )
    return any(keyword in destination_text for keyword in beach_keywords) or any(
        keyword in view_text for keyword in beach_keywords
    )


def _stable_index(seed: str, size: int) -> int:
    if size <= 0:
        return 0
    return sum(ord(char) for char in seed) % size


def _round_to_nearest_5(value: float) -> int:
    return int(round(value / 5.0) * 5)


def _build_map_url(address: str, latitude: float, longitude: float) -> str:
    if address:
        query = quote_plus(address)
        return f"https://www.google.com/maps/search/?api=1&query={query}"
    return f"https://www.google.com/maps/search/?api=1&query={latitude},{longitude}"


def _extract_lat_lon(map_url: str) -> Optional[Tuple[float, float]]:
    if not map_url:
        return None

    patterns = [
        r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)",
        r"query=(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)",
        r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)",
    ]
    for pattern in patterns:
        match = re.search(pattern, map_url)
        if not match:
            continue
        try:
            return float(match.group(1)), float(match.group(2))
        except ValueError:
            continue

    return None


def _build_row_slug(base: str, row_num: int) -> str:
    return f"{base}-{row_num}"[:160]


def _unique_list(values: Iterable[str]) -> List[str]:
    seen = set()
    result = []
    for item in values:
        if item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result
