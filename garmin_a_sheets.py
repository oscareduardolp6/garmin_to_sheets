"""
garmin_a_sheets.py
==================
Descarga actividades de fuerza de Garmin Connect y las escribe
directamente en Google Sheets, sin tocar archivos en disco.

Uso:
    python garmin_a_sheets.py              # desde la última fecha en Sheets
    python garmin_a_sheets.py 2026-01-01   # desde una fecha específica

Requisitos (instalar una sola vez):
    pip install garminconnect gspread google-auth
"""

import sys
import os
import json
import struct
from datetime import date, datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

GARMIN_EMAIL      = os.getenv("GARMIN_EMAIL")
GARMIN_PASSWORD   = os.getenv("GARMIN_PASSWORD")
GOOGLE_CREDS_FILE = os.getenv("GOOGLE_CREDS_FILE", "google_creds.json")
SPREADSHEET_ID    = os.getenv("SPREADSHEET_ID")
SHEET_NAME        = os.getenv("SHEET_NAME", "Progreso")


# ── Constantes del protocolo FIT ────────────────────────────
FIT_EPOCH = 631065600  # diferencia entre Unix epoch y FIT epoch
MSG_SET   = 225        # ID del mensaje "set" en el perfil FIT

TYPE_MAP = {
    0x00: (1, False), 0x01: (1, True),  0x02: (1, False),
    0x83: (2, False), 0x84: (2, True),  0x85: (4, False),
    0x86: (4, True),  0x8B: (2, False), 0x8C: (4, False),
    0x0a: (2, False), 0x8a: (4, False),
}

INVALID = {
    (1, False): 0xFF,        (1, True): -128,
    (2, False): 0xFFFF,      (2, True): -32768,
    (4, False): 0xFFFFFFFF,  (4, True): -2147483648,
}


# ── Parser FIT ───────────────────────────────────────────────
def read_uint(data, offset, size):
    return int.from_bytes(data[offset:offset+size], "little")

def read_int(data, offset, size):
    return int.from_bytes(data[offset:offset+size], "little", signed=True)

def parsear_fit(raw_bytes, nombre_ejercicio):
    """
    Parsea bytes de un archivo .fit y devuelve lista de sets con:
    timestamp, ejercicio, serie_num, reps, peso_kg, volumen_kg, duracion_s, descanso_s
    """
    data = bytes(raw_bytes)
    local_defs = {}
    pos = 14  # saltar header FIT
    raw_sets = []

    while pos < len(data) - 1:
        header    = data[pos] & 0xFF; pos += 1
        is_def    = (header & 0x40) != 0
        local_num = header & 0x0F

        if is_def:
            if pos + 5 > len(data): break
            pos += 1  # reserved
            pos += 1  # endian
            global_num = read_uint(data, pos, 2); pos += 2
            n_fields   = data[pos]; pos += 1
            fields = []
            for _ in range(n_fields):
                if pos + 3 > len(data): break
                fn = data[pos]; pos += 1
                fs = data[pos]; pos += 1
                bt = data[pos]; pos += 1
                fields.append((fn, fs, bt))
            local_defs[local_num] = {"global": global_num, "fields": fields}

        else:
            if local_num not in local_defs: break
            defn = local_defs[local_num]
            msg  = {"_type": defn["global"]}

            for (fn, fs, bt) in defn["fields"]:
                if pos + fs > len(data): break
                start = pos; pos += fs

                val = None
                if bt in TYPE_MAP:
                    sz, signed = TYPE_MAP[bt]
                    if fs == sz:
                        val = read_int(data, start, fs) if signed else read_uint(data, start, fs)
                        if val == INVALID.get((sz, signed)): val = None
                elif bt == 0x07:
                    val = data[start:start+fs].decode("utf-8", errors="ignore").rstrip("\x00")
                else:
                    val = read_uint(data, start, min(fs, 4)) if fs <= 4 else None

                msg[fn] = val

            if defn["global"] == MSG_SET:
                raw_sets.append(msg)

    # ── Extraer sets activos ─────────────────────────────────
    # Campos del mensaje 225:
    #   fn[254] = timestamp sesión  (FIT epoch, seg)
    #   fn[6]   = timestamp inicio  (FIT epoch, seg)
    #   fn[0]   = duración          (ms)
    #   fn[3]   = repeticiones
    #   fn[4]   = peso × 16         (→ /16 = kg)
    #   fn[5]   = categoría         (1=activo, 0=descanso)

    sets        = []
    serie_num   = 0
    ultimo_desc = 0

    for s in raw_sets:
        cat = s.get(5)

        if cat == 0:
            dur_ms      = s.get(0)
            ultimo_desc = round(dur_ms / 1000) if dur_ms and dur_ms > 0 else 0
            continue

        if cat != 1: continue

        serie_num += 1

        ts_raw    = s.get(6) or s.get(254)
        timestamp = datetime.fromtimestamp(ts_raw + FIT_EPOCH, tz=timezone.utc) if ts_raw else None

        reps      = s.get(3) or 0
        peso_raw  = s.get(4)
        peso_kg   = round((peso_raw / 16) * 10) / 10 if peso_raw and peso_raw > 0 else 0
        volumen   = round(reps * peso_kg * 10) / 10

        dur_ms    = s.get(0)
        dur_s     = round(dur_ms / 1000) if dur_ms and dur_ms > 0 else 0

        sets.append({
            "timestamp":   timestamp,
            "ejercicio":   nombre_ejercicio,
            "serie_num":   serie_num,
            "reps":        reps,
            "peso_kg":     peso_kg,
            "volumen_kg":  volumen,
            "duracion_s":  dur_s,
            "descanso_s":  ultimo_desc,
        })

        ultimo_desc = 0

    return sets


# ── Google Sheets ────────────────────────────────────────────
def conectar_sheets():
    import gspread
    from google.oauth2.service_account import Credentials

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    creds = Credentials.from_service_account_file(GOOGLE_CREDS_FILE, scopes=scopes)
    return gspread.authorize(creds)

def obtener_ultima_fecha(sheet):
    """Lee la última fecha registrada en la hoja."""
    todas = sheet.get_all_values()
    if len(todas) <= 1:  # solo header o vacío
        return None
    ultima_fila = todas[-1]
    try:
        return datetime.fromisoformat(ultima_fila[0]).replace(tzinfo=timezone.utc)
    except Exception:
        return None
def escribir_en_sheets(sheet, filas):
    """Escribe todas las filas de una sola llamada a la API."""
    if not filas:
        return

    # Crear headers si la hoja está vacía
    if not sheet.get_all_values():
        sheet.append_row([
            "Fecha", "Ejercicio", "Serie #", "Repeticiones",
            "Peso (kg)", "Volumen (kg)", "Duración set (s)", "Descanso (s)"
        ])

    # Preparar todas las filas como lista de listas
    rows = [
        [
            f["timestamp"].strftime("%Y-%m-%d %H:%M") if f["timestamp"] else "",
            f["ejercicio"],
            f["serie_num"],
            f["reps"],
            f["peso_kg"],
            f["volumen_kg"],
            f["duracion_s"],
            f["descanso_s"],
        ]
        for f in filas
    ]

    # Una sola llamada a la API para todas las filas
    sheet.append_rows(rows, value_input_option="USER_ENTERED")
    print(f"  ✅ {len(rows)} sets escritos en Sheets")

# ── Garmin Connect ───────────────────────────────────────────
def conectar_garmin():
    from garminconnect import Garmin, GarminConnectAuthenticationError

    token_file = Path.home() / ".garminconnect" / "session.json"

    api = Garmin(GARMIN_EMAIL, GARMIN_PASSWORD)

    # Intentar reutilizar token guardado para no hacer login cada vez
    if token_file.exists():
        try:
            with open(token_file) as f:
                api.login(tokenstore=str(token_file.parent))
            print("✅ Sesión reutilizada (sin login)")
            return api
        except Exception:
            pass

    # Login fresco y guardar token
    print("🔐 Haciendo login en Garmin Connect...")
    api.login()
    token_file.parent.mkdir(parents=True, exist_ok=True)
    api.garth.dump(str(token_file.parent))
    print("✅ Token guardado para próximas ejecuciones")
    return api


def nombre_desde_actividad(actividad):
    """Extrae el nombre del ejercicio del objeto de actividad de Garmin."""
    nombre = actividad.get("activityName", "")
    # Garmin a veces devuelve "Strength Training" genérico
    # Si el nombre es genérico, usar el título personalizado si existe
    if nombre.lower() in ("strength training", "entreno de fuerza", "fuerza", ""):
        nombre = actividad.get("activityDescription", "") or nombre
    # Limpiar y normalizar
    return nombre.strip() or "Entrenamiento"


# ── Flujo principal ──────────────────────────────────────────
def main():
    # Determinar fecha de inicio
    fecha_inicio_arg = sys.argv[1] if len(sys.argv) > 1 else None

    # Conectar a Sheets primero para saber la última fecha
    print("📊 Conectando a Google Sheets...")
    gc     = conectar_sheets()
    sh     = gc.open_by_key(SPREADSHEET_ID)
    sheet  = sh.worksheet(SHEET_NAME)

    ultima_fecha_sheet = obtener_ultima_fecha(sheet)

    if fecha_inicio_arg:
        # Fecha pasada por parámetro
        fecha_inicio = datetime.fromisoformat(fecha_inicio_arg).replace(tzinfo=timezone.utc)
        print(f"📅 Usando fecha de parámetro: {fecha_inicio.date()}")
    elif ultima_fecha_sheet:
        # Fecha automática desde Sheets
        fecha_inicio = ultima_fecha_sheet
        print(f"📅 Última fecha en Sheets: {fecha_inicio.date()} — importando desde ahí")
    else:
        # Hoja vacía — importar últimos 30 días
        from datetime import timedelta
        fecha_inicio = datetime.now(tz=timezone.utc) - timedelta(days=30)
        print(f"📅 Hoja vacía — importando últimos 30 días desde {fecha_inicio.date()}")

    fecha_fin = datetime.now(tz=timezone.utc)

    # Conectar a Garmin
    print("\n🏃 Conectando a Garmin Connect...")
    api = conectar_garmin()

    # Obtener lista de actividades en el rango de fechas
    print(f"\n🔍 Buscando actividades desde {fecha_inicio.date()} hasta {fecha_fin.date()}...")
    actividades = api.get_activities_by_date(
        fecha_inicio.strftime("%Y-%m-%d"),
        fecha_fin.strftime("%Y-%m-%d"),
        activitytype="fitness_equipment"
    )

    if not actividades:
        print("  ℹ️  No se encontraron actividades nuevas")
        return

    print(f"  Encontradas: {len(actividades)} actividades")

    # Procesar cada actividad
    todos_los_sets = []

    for act in actividades:
        activity_id   = act.get("activityId")
        activity_name = nombre_desde_actividad(act)
        activity_date = act.get("startTimeLocal", "")[:10]

        print(f"\n📥 Descargando: [{activity_date}] {activity_name} (ID: {activity_id})")

        try:
            # Descargar FIT en memoria (sin tocar el disco)
            fit_data = api.download_activity(
                activity_id,
                dl_fmt=api.ActivityDownloadFormat.ORIGINAL
            )

            fit_bytes = extraer_fit_de_descarga(fit_data, activity_id)

            sets = parsear_fit(fit_bytes, activity_name) if fit_bytes else []

            # Filtrar solo sets posteriores a la última fecha en Sheets
            sets_nuevos = [
                s for s in sets
                if s["timestamp"] and s["timestamp"] > fecha_inicio
            ]

            print(f"  Sets encontrados: {len(sets)} | Sets nuevos: {len(sets_nuevos)}")
            for s in sets_nuevos:
                print(f"    Serie {s['serie_num']}: {s['reps']} reps × {s['peso_kg']}kg = {s['volumen_kg']}kg vol")

            todos_los_sets.extend(sets_nuevos)

        except Exception as e:
            print(f"  ⚠️  Error: {e}")
            continue

    # Ordenar todo por fecha y escribir en Sheets
    todos_los_sets.sort(key=lambda s: s["timestamp"] or datetime.min.replace(tzinfo=timezone.utc))

    print(f"\n📝 Escribiendo {len(todos_los_sets)} sets en Google Sheets...")
    escribir_en_sheets(sheet, todos_los_sets)

    print(f"\n✅ Listo. {len(todos_los_sets)} sets importados desde {len(actividades)} actividades.")

def extraer_fit_de_descarga(data, activity_id):
    """
    La API de Garmin devuelve el archivo como ZIP.
    Esta función detecta el formato y extrae los bytes del .fit.
    """
    import zipfile
    import io

    data_bytes = bytes(data)
    primeros = data_bytes[:4]

    # ZIP: empieza con PK (50 4b 03 04)
    if primeros[:2] == b'PK':
        print(f"  📦 Formato ZIP detectado — descomprimiendo...")
        try:
            with zipfile.ZipFile(io.BytesIO(data_bytes)) as z:
                # Buscar el primer archivo .fit dentro del zip
                fit_files = [f for f in z.namelist() if f.lower().endswith('.fit')]
                if not fit_files:
                    print(f"  ⚠️  ZIP sin archivos .fit")
                    return None
                fit_name = fit_files[0]
                print(f"  📄 Extrayendo: {fit_name}")
                return z.read(fit_name)
        except Exception as e:
            print(f"  ⚠️  Error descomprimiendo ZIP: {e}")
            return None

    # FIT puro: empieza con 0e (header size = 14)
    elif data_bytes[0] == 0x0e and data_bytes[8:12] == b'.FIT':
        print(f"  📄 FIT puro detectado")
        return data_bytes

    # Formato desconocido — loggear para debug
    else:
        print(f"  ⚠️  Formato desconocido: primeros bytes = {primeros.hex()}")
        return None

if __name__ == "__main__":
    main()
