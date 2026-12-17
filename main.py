"""
SUPRENAMAR VIGÍA IA - Backend (FastAPI + SQLite)

Arranque en Render:
    uvicorn main:app --host 0.0.0.0 --port $PORT
"""
import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI(title="SUPRENAMAR VIGÍA IA", version="3.0")

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "vigia.db"
TEMPLATES_DIR = BASE_DIR / "app" / "templates"
STATIC_DIR = BASE_DIR / "app" / "static"
DESCARGAS_DIR = BASE_DIR / "descargas"
INSTALADOR_WINDOWS = DESCARGAS_DIR / "VigiaIA.exe"
VERSION_APP = "1.1.0"
MARCA_APP = "VigiaIA-App/"  # La app de escritorio agrega esto a su identificación (User-Agent).

# Usuario y contraseña generales para descargar la app desde el sitio web.
# Se cambian en Render > Environment (variables DESCARGA_USUARIO y DESCARGA_CLAVE).
DESCARGA_USUARIO = os.environ.get("DESCARGA_USUARIO", "descargas")
DESCARGA_CLAVE = os.environ.get("DESCARGA_CLAVE", "Suprenamar2026")

# Colombia no usa horario de verano: UTC-5 fijo (Render corre en UTC).
ZONA_CO = timezone(timedelta(hours=-5))
# La sesión del puesto de vigilancia no vence sola: solo se cierra con "Cerrar turno".
DURACION_SESION = timedelta(days=3650)
MAX_FOTO_BYTES = 1_500_000  # 1,5 MB de texto Base64 por foto
MAX_PERSONAS_HOGAR = 15
MAX_VEHICULOS_HOGAR = 10
TIPOS_VEHICULO = ("Carro", "Moto", "Bicicleta", "Otro")
ROLES_VALIDOS = ("admin", "guarda")  # usuarios de cada conjunto
# Acceso total: entra a TODOS los conjuntos y es el único que puede crearlos,
# eliminarlos y cambiar sus usuarios y contraseñas.
ROL_GENERAL = "general"
ETIQUETA_ROL = {"general": "Acceso total", "admin": "Administrador del conjunto", "guarda": "Guarda"}

if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def ahora_co() -> str:
    return datetime.now(ZONA_CO).strftime("%Y-%m-%d %H:%M:%S")


def limpio(valor: Optional[str]) -> str:
    return (valor or "").strip()


def hash_password(password: str) -> str:
    sal = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), sal.encode("utf-8"), 200_000)
    return f"pbkdf2${sal}${digest.hex()}"


def verificar_password(password: str, guardado: str) -> bool:
    guardado = guardado or ""
    if guardado.startswith("pbkdf2$"):
        try:
            _, sal, esperado = guardado.split("$", 2)
        except ValueError:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), sal.encode("utf-8"), 200_000)
        return hmac.compare_digest(digest.hex(), esperado)
    # Compatibilidad con contraseñas antiguas guardadas en texto plano.
    return hmac.compare_digest(password, guardado)


@contextmanager
def conectar_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def columnas(db, tabla: str) -> set:
    return {row["name"] for row in db.execute(f"PRAGMA table_info({tabla})").fetchall()}


def asegurar_columna(db, tabla: str, columna: str, definicion: str):
    """Agrega la columna si una base de datos antigua no la tiene."""
    if columna not in columnas(db, tabla):
        db.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} {definicion}")


# ---------------------------------------------------------------------------
# Base de datos: creación + migración de esquemas antiguos
# ---------------------------------------------------------------------------
def inicializar_db():
    with conectar_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS conjuntos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT UNIQUE NOT NULL,
                activo INTEGER DEFAULT 1,
                creado_en TEXT
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS usuarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                nombre_completo TEXT NOT NULL,
                rol TEXT NOT NULL,
                conjunto_id INTEGER
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS residentes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL,
                documento TEXT DEFAULT '',
                torre TEXT NOT NULL,
                apto TEXT NOT NULL,
                placa TEXT DEFAULT '',
                puesto TEXT DEFAULT '',
                foto_rostro TEXT DEFAULT '',
                creado_en TEXT,
                conjunto_id INTEGER
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS visitantes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL,
                anfitrion TEXT NOT NULL,
                tipo TEXT NOT NULL,
                placa TEXT DEFAULT '',
                hora TEXT,
                dentro INTEGER DEFAULT 1,
                conjunto_id INTEGER
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS domicilios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL,
                empresa TEXT NOT NULL,
                torre TEXT NOT NULL,
                apto TEXT NOT NULL,
                placa TEXT DEFAULT '',
                hora TEXT,
                dentro INTEGER DEFAULT 1,
                conjunto_id INTEGER
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS movimientos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                hora TEXT NOT NULL,
                persona TEXT NOT NULL,
                tipo TEXT NOT NULL,
                evento TEXT NOT NULL,
                conjunto_id INTEGER
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS sesiones (
                token TEXT PRIMARY KEY,
                usuario_id INTEGER NOT NULL,
                expira_en TEXT NOT NULL
            )
        """)
        # Personas que viven en el apartamento del residente titular.
        db.execute("""
            CREATE TABLE IF NOT EXISTS residente_personas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                residente_id INTEGER NOT NULL,
                conjunto_id INTEGER NOT NULL,
                nombre TEXT NOT NULL,
                documento TEXT DEFAULT '',
                parentesco TEXT DEFAULT '',
                foto_rostro TEXT DEFAULT '',
                creado_en TEXT
            )
        """)
        # Vehículos del apartamento.
        db.execute("""
            CREATE TABLE IF NOT EXISTS residente_vehiculos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                residente_id INTEGER NOT NULL,
                conjunto_id INTEGER NOT NULL,
                tipo TEXT DEFAULT 'Carro',
                placa TEXT DEFAULT '',
                marca TEXT DEFAULT '',
                color TEXT DEFAULT '',
                puesto TEXT DEFAULT '',
                creado_en TEXT
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_personas_res ON residente_personas(residente_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_vehiculos_res ON residente_vehiculos(residente_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_vehiculos_placa ON residente_vehiculos(conjunto_id, placa)")

        # Migración: bases de datos creadas con versiones anteriores.
        asegurar_columna(db, "conjuntos", "activo", "INTEGER DEFAULT 1")
        asegurar_columna(db, "conjuntos", "creado_en", "TEXT")
        asegurar_columna(db, "usuarios", "conjunto_id", "INTEGER DEFAULT 1")
        for col in ("documento", "placa", "puesto", "foto_rostro"):
            asegurar_columna(db, "residentes", col, "TEXT DEFAULT ''")
        asegurar_columna(db, "residentes", "creado_en", "TEXT")
        asegurar_columna(db, "residentes", "telefono", "TEXT DEFAULT ''")
        asegurar_columna(db, "residentes", "conjunto_id", "INTEGER DEFAULT 1")
        asegurar_columna(db, "visitantes", "placa", "TEXT DEFAULT ''")
        asegurar_columna(db, "visitantes", "foto_rostro", "TEXT DEFAULT ''")
        asegurar_columna(db, "domicilios", "foto_rostro", "TEXT DEFAULT ''")
        asegurar_columna(db, "visitantes", "puesto", "TEXT DEFAULT ''")
        asegurar_columna(db, "visitantes", "salida", "TEXT DEFAULT ''")
        # Puestos escritos antes en formatos distintos ("P-012", "puesto 12") quedan como "12".
        for fila in db.execute("SELECT id, puesto FROM residente_vehiculos WHERE puesto <> ''").fetchall():
            nuevo = normalizar_puesto(fila["puesto"])
            if nuevo != fila["puesto"]:
                db.execute("UPDATE residente_vehiculos SET puesto = ? WHERE id = ?", (nuevo, fila["id"]))
        # Ajustes de cada conjunto (por ejemplo, el color que la IA busca en las cámaras).
        db.execute("""
            CREATE TABLE IF NOT EXISTS ajustes (
                conjunto_id INTEGER NOT NULL,
                clave TEXT NOT NULL,
                valor TEXT NOT NULL,
                PRIMARY KEY (conjunto_id, clave)
            )
        """)
        # Detecciones de la IA en las cámaras (con la imagen del momento).
        db.execute("""
            CREATE TABLE IF NOT EXISTS detecciones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conjunto_id INTEGER NOT NULL,
                hora TEXT NOT NULL,
                camara TEXT NOT NULL,
                color TEXT NOT NULL,
                foto TEXT DEFAULT ''
            )
        """)
        asegurar_columna(db, "detecciones", "domiciliario", "TEXT DEFAULT ''")
        asegurar_columna(db, "visitantes", "conjunto_id", "INTEGER DEFAULT 1")
        asegurar_columna(db, "domicilios", "placa", "TEXT DEFAULT ''")
        asegurar_columna(db, "domicilios", "conjunto_id", "INTEGER DEFAULT 1")
        asegurar_columna(db, "movimientos", "conjunto_id", "INTEGER DEFAULT 1")

        if not db.execute("SELECT id FROM conjuntos WHERE id = 1").fetchone():
            db.execute(
                "INSERT INTO conjuntos(id, nombre, activo, creado_en) VALUES(1, 'Conjunto Residencial Principal', 1, ?)",
                (ahora_co(),),
            )
        if not db.execute("SELECT id FROM usuarios WHERE username = 'admin'").fetchone():
            db.execute(
                "INSERT INTO usuarios(username, password_hash, nombre_completo, rol, conjunto_id) VALUES('admin', ?, 'Acceso total SUPRENAMAR', 'general', 1)",
                (hash_password("12345"),),
            )
        # Versiones anteriores: el usuario "admin" principal pasa a ser el de acceso total.
        if not db.execute("SELECT id FROM usuarios WHERE rol = ?", (ROL_GENERAL,)).fetchone():
            db.execute("UPDATE usuarios SET rol = ? WHERE username = 'admin'", (ROL_GENERAL,))
        asegurar_columna(db, "sesiones", "conjunto_activo", "INTEGER")
        db.execute("DELETE FROM sesiones WHERE expira_en < ?", (ahora_co(),))

        # Migración: la placa y el puesto que antes iban en el residente pasan a "vehículos".
        antiguos = db.execute(
            """
            SELECT r.id, r.conjunto_id, r.placa, r.puesto, r.creado_en FROM residentes r
            WHERE TRIM(COALESCE(r.placa, '')) <> ''
              AND NOT EXISTS (SELECT 1 FROM residente_vehiculos v WHERE v.residente_id = r.id)
            """
        ).fetchall()
        for r in antiguos:
            db.execute(
                "INSERT INTO residente_vehiculos(residente_id, conjunto_id, tipo, placa, puesto, creado_en) VALUES(?, ?, 'Carro', ?, ?, ?)",
                (r["id"], r["conjunto_id"] or 1, normalizar_placa(r["placa"]), r["puesto"] or "", r["creado_en"] or ahora_co()),
            )


def normalizar_placa(placa: Optional[str]) -> str:
    """'abc-123 ' -> 'ABC123' (para buscar y comparar placas sin importar guiones o espacios)."""
    return "".join(ch for ch in (placa or "").upper() if ch.isalnum())


def normalizar_puesto(puesto: Optional[str]) -> str:
    """'p-012', 'Puesto 12', ' 12 ' -> '12'; 'v3' -> 'V3'; otros textos en mayúscula y sin espacios dobles."""
    import re
    texto = " ".join((puesto or "").upper().split())
    if not texto:
        return ""
    m = re.fullmatch(r"(?:P|PUESTO|PARQ(?:UEADERO)?)?\s*[-#.]?\s*0*(\d{1,4})", texto)
    if m:
        return m.group(1) or "0"
    m = re.fullmatch(r"V\s*[-#.]?\s*0*(\d{1,3})", texto)
    if m:
        return "V" + (m.group(1) or "0")
    return texto[:12]


def foto_valida(foto: Optional[str]) -> str:
    foto = limpio(foto)
    if foto and (not foto.startswith("data:image/") or len(foto) > MAX_FOTO_BYTES):
        return ""  # Foto inválida o demasiado grande: se guarda el registro sin foto.
    return foto


inicializar_db()


# ---------------------------------------------------------------------------
# Respuestas de error SIEMPRE en JSON (nunca texto plano "Internal Server Error")
# ---------------------------------------------------------------------------
@app.exception_handler(StarletteHTTPException)
async def manejar_http(request: Request, exc: StarletteHTTPException):
    detalle = exc.detail if isinstance(exc.detail, str) else "Error en la petición."
    return JSONResponse(status_code=exc.status_code, content={"detail": detalle})


@app.exception_handler(RequestValidationError)
async def manejar_validacion(request: Request, exc: RequestValidationError):
    campos = []
    for err in exc.errors():
        loc = [str(x) for x in err.get("loc", []) if x not in ("body", "query")]
        if loc:
            campos.append(".".join(loc))
    texto = "Datos inválidos"
    if campos:
        texto += ": revise " + ", ".join(sorted(set(campos)))
    return JSONResponse(status_code=422, content={"detail": texto + "."})


@app.exception_handler(Exception)
async def manejar_inesperado(request: Request, exc: Exception):
    print(f"[ERROR] {request.method} {request.url.path}: {exc!r}")
    return JSONResponse(
        status_code=500,
        content={"detail": "Error interno del servidor. Intente de nuevo en unos segundos."},
    )


# ---------------------------------------------------------------------------
# Esquemas Pydantic
# ---------------------------------------------------------------------------
class EntradaTexto(BaseModel):
    """Convierte números a texto y acepta null en cualquier campo de texto."""

    @field_validator("*", mode="before")
    @classmethod
    def a_texto(cls, v: Any):
        if v is None:
            return None
        if isinstance(v, (int, float)):
            return str(v)
        return v


class PersonaHogar(EntradaTexto):
    nombre: Optional[str] = ""
    documento: Optional[str] = ""
    parentesco: Optional[str] = ""
    foto_rostro: Optional[str] = ""


class VehiculoHogar(EntradaTexto):
    tipo: Optional[str] = "Carro"
    placa: Optional[str] = ""
    marca: Optional[str] = ""
    color: Optional[str] = ""
    puesto: Optional[str] = ""


class Residente(EntradaTexto):
    """Registro de un apartamento: residente titular, personas que viven ahí y vehículos."""
    nombre: Optional[str] = ""
    documento: Optional[str] = ""
    telefono: Optional[str] = ""
    torre: Optional[str] = ""
    apto: Optional[str] = ""
    foto_rostro: Optional[str] = ""
    # Formato antiguo (un solo vehículo): se sigue aceptando.
    placa: Optional[str] = ""
    puesto: Optional[str] = ""
    personas: Optional[list[PersonaHogar]] = None
    vehiculos: Optional[list[VehiculoHogar]] = None


class Visitante(EntradaTexto):
    nombre: Optional[str] = ""
    anfitrion: Optional[str] = ""
    tipo: Optional[str] = "Visitante"
    placa: Optional[str] = ""
    foto_rostro: Optional[str] = ""
    puesto: Optional[str] = ""


class AjusteParqueadero(BaseModel):
    residentes: int = 0   # puestos numerados 1..N para residentes (0 = solo los que registren)
    visitantes: int = 6   # puestos V1..Vn para visitantes


class Domicilio(EntradaTexto):
    nombre: Optional[str] = ""
    empresa: Optional[str] = ""
    torre: Optional[str] = ""
    apto: Optional[str] = ""
    placa: Optional[str] = ""
    foto_rostro: Optional[str] = ""


class Deteccion(EntradaTexto):
    camara: Optional[str] = ""
    color: Optional[str] = ""
    foto: Optional[str] = ""
    domiciliario: Optional[str] = ""


class BusquedaColor(BaseModel):
    activa: bool = False
    colores: list[str] = []
    sensibilidad: int = 2  # 1 = baja, 2 = media, 3 = alta


class ConjuntoNuevo(EntradaTexto):
    nombre: Optional[str] = ""
    username: Optional[str] = ""
    password: Optional[str] = ""
    rol: Optional[str] = "admin"


class UsuarioLogin(EntradaTexto):
    username: Optional[str] = ""
    password: Optional[str] = ""


class CambioConjunto(BaseModel):
    conjunto_id: int


class UsuarioNuevo(EntradaTexto):
    username: Optional[str] = ""
    password: Optional[str] = ""
    rol: Optional[str] = "guarda"
    nombre: Optional[str] = ""


class NuevaClave(EntradaTexto):
    password: Optional[str] = ""


class CambioPassword(EntradaTexto):
    username: Optional[str] = ""
    password_actual: Optional[str] = ""
    password_nueva: Optional[str] = ""


# ---------------------------------------------------------------------------
# Sesiones y control de roles (validado en el servidor, no solo en pantalla)
# ---------------------------------------------------------------------------
def _token_de(authorization: Optional[str]) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return ""


def _buscar_usuario(token: str):
    if not token:
        return None
    with conectar_db() as db:
        fila = db.execute(
            """
            SELECT u.id, u.username, u.nombre_completo, u.rol, s.token,
                   c.id AS conjunto_id, c.nombre AS conjunto_nombre
            FROM sesiones s
            JOIN usuarios u ON u.id = s.usuario_id
            JOIN conjuntos c ON c.id = CASE
                WHEN u.rol = ? AND s.conjunto_activo IN (SELECT id FROM conjuntos) THEN s.conjunto_activo
                ELSE u.conjunto_id END
            WHERE s.token = ? AND s.expira_en > ?
            """,
            (ROL_GENERAL, token, ahora_co()),
        ).fetchone()
        return dict(fila) if fila else None


def usuario_opcional(authorization: Optional[str] = Header(default=None)):
    return _buscar_usuario(_token_de(authorization))


def usuario_actual(authorization: Optional[str] = Header(default=None)):
    usuario = _buscar_usuario(_token_de(authorization))
    if not usuario:
        raise HTTPException(status_code=401, detail="Su sesión expiró. Inicie sesión nuevamente.")
    return usuario


def solo_admin(usuario=Depends(usuario_actual)):
    """Administrador del conjunto o acceso total."""
    if usuario["rol"] not in ("admin", ROL_GENERAL):
        raise HTTPException(status_code=403, detail="Acceso denegado: esta función es solo para administradores.")
    return usuario


def solo_general(usuario=Depends(usuario_actual)):
    if usuario["rol"] != ROL_GENERAL:
        raise HTTPException(status_code=403, detail="Acceso denegado: solo la cuenta de acceso total puede gestionar conjuntos.")
    return usuario


def validar_conjunto(db, conjunto_id: int):
    if not db.execute("SELECT id FROM conjuntos WHERE id = ?", (conjunto_id,)).fetchone():
        raise HTTPException(status_code=404, detail="Conjunto residencial no encontrado.")


def registrar_movimiento(db, persona: str, tipo: str, evento: str, conjunto_id: int):
    db.execute(
        "INSERT INTO movimientos(hora, persona, tipo, evento, conjunto_id) VALUES(?, ?, ?, ?, ?)",
        (ahora_co(), persona, tipo, evento, conjunto_id),
    )


# ---------------------------------------------------------------------------
# Páginas
# ---------------------------------------------------------------------------
def es_app_escritorio(request: Request) -> bool:
    return MARCA_APP in request.headers.get("user-agent", "")


@app.get("/")
def pagina_descarga():
    # El sitio web solo muestra la página de descarga de la aplicación.
    return FileResponse(str(TEMPLATES_DIR / "descarga.html"))


@app.get("/app")
def panel_vigia(request: Request):
    # El panel de Vigía solo se abre dentro de la aplicación de escritorio.
    if not es_app_escritorio(request):
        return RedirectResponse("/", status_code=302)
    return FileResponse(str(TEMPLATES_DIR / "index.html"), headers={"Cache-Control": "no-store"})


class CredencialesDescarga(EntradaTexto):
    usuario: Optional[str] = ""
    clave: Optional[str] = ""


@app.get("/api/descarga/info")
def info_descarga():
    disponible = INSTALADOR_WINDOWS.is_file()
    tamano = round(INSTALADOR_WINDOWS.stat().st_size / (1024 * 1024), 1) if disponible else 0
    return {"disponible": disponible, "version": VERSION_APP, "tamano_mb": tamano, "sistema": "Windows 10 / 11"}


@app.post("/api/descarga")
def descargar_app(d: CredencialesDescarga):
    # El usuario no distingue mayúsculas (los celulares suelen poner la primera en mayúscula).
    usuario_ok = hmac.compare_digest(limpio(d.usuario).lower(), DESCARGA_USUARIO.strip().lower())
    clave_ok = hmac.compare_digest(limpio(d.clave), DESCARGA_CLAVE)
    if not (usuario_ok and clave_ok):
        time.sleep(1.5)  # Frena intentos repetidos de adivinar la clave.
        raise HTTPException(status_code=401, detail="Usuario o contraseña de descarga incorrectos.")
    if not INSTALADOR_WINDOWS.is_file():
        raise HTTPException(status_code=503, detail="El instalador no está disponible en este momento.")
    return FileResponse(
        str(INSTALADOR_WINDOWS),
        media_type="application/octet-stream",
        filename="VigiaIA.exe",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/residente")
def read_residente_portal():
    return FileResponse(str(TEMPLATES_DIR / "residente.html"))


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/manifest.json")
def manifest():
    return {
        "name": "SUPRENAMAR VIGÍA IA",
        "short_name": "SUPRENAMAR",
        "start_url": "/residente",
        "display": "standalone",
        "background_color": "#07111f",
        "theme_color": "#0a1727",
        "icons": [{"src": "/static/logo.png", "sizes": "192x192", "type": "image/png"}],
    }


# ---------------------------------------------------------------------------
# Autenticación
# ---------------------------------------------------------------------------
@app.post("/api/login")
def login_sistema(d: UsuarioLogin):
    username = limpio(d.username)
    password = limpio(d.password)
    if not username or not password:
        raise HTTPException(status_code=400, detail="Ingrese usuario y contraseña.")
    with conectar_db() as db:
        user = db.execute(
            """
            SELECT u.*, c.nombre AS conjunto_nombre
            FROM usuarios u
            JOIN conjuntos c ON u.conjunto_id = c.id
            WHERE u.username = ?
            """,
            (username,),
        ).fetchone()
        if not user or not verificar_password(password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos.")

        # Si la contraseña estaba en texto plano, se protege automáticamente.
        if not str(user["password_hash"]).startswith("pbkdf2$"):
            db.execute("UPDATE usuarios SET password_hash = ? WHERE id = ?", (hash_password(password), user["id"]))

        token = secrets.token_urlsafe(32)
        expira = (datetime.now(ZONA_CO) + DURACION_SESION).strftime("%Y-%m-%d %H:%M:%S")
        db.execute("INSERT INTO sesiones(token, usuario_id, expira_en) VALUES(?, ?, ?)", (token, user["id"], expira))
        db.execute("DELETE FROM sesiones WHERE expira_en < ?", (ahora_co(),))

        return {
            "mensaje": "Acceso concedido",
            "token": token,
            "username": user["username"],
            "nombre": user["nombre_completo"],
            "rol": user["rol"],
            "conjunto_id": user["conjunto_id"],
            "conjunto_nombre": user["conjunto_nombre"],
        }


@app.get("/api/sesion")
def sesion_actual(usuario=Depends(usuario_actual)):
    """La app vuelve a abrir el turno guardado sin pedir la contraseña otra vez."""
    return {
        "username": usuario["username"],
        "nombre": usuario["nombre_completo"],
        "rol": usuario["rol"],
        "conjunto_id": usuario["conjunto_id"],
        "conjunto_nombre": usuario["conjunto_nombre"],
    }


@app.post("/api/sesion/conjunto")
def cambiar_conjunto_activo(d: CambioConjunto, usuario=Depends(solo_general)):
    """La cuenta de acceso total elige en qué conjunto trabajar."""
    with conectar_db() as db:
        validar_conjunto(db, d.conjunto_id)
        db.execute("UPDATE sesiones SET conjunto_activo = ? WHERE token = ?", (d.conjunto_id, usuario["token"]))
    return sesion_actual(_buscar_usuario(usuario["token"]))


@app.post("/api/logout")
def logout(authorization: Optional[str] = Header(default=None)):
    token = _token_de(authorization)
    if token:
        with conectar_db() as db:
            db.execute("DELETE FROM sesiones WHERE token = ?", (token,))
    return {"mensaje": "Sesión cerrada"}


@app.post("/api/cambiar-password")
def cambiar_password(d: CambioPassword):
    username = limpio(d.username)
    actual = limpio(d.password_actual)
    nueva = limpio(d.password_nueva)
    if not username or not actual or not nueva:
        raise HTTPException(status_code=400, detail="Complete usuario, contraseña actual y nueva contraseña.")
    if len(nueva) < 4:
        raise HTTPException(status_code=400, detail="La nueva contraseña debe tener al menos 4 caracteres.")
    with conectar_db() as db:
        user = db.execute("SELECT * FROM usuarios WHERE username = ?", (username,)).fetchone()
        if not user or not verificar_password(actual, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Usuario o contraseña actual incorrectos.")
        db.execute("UPDATE usuarios SET password_hash = ? WHERE id = ?", (hash_password(nueva), user["id"]))
    return {"mensaje": "Contraseña actualizada con éxito"}


# ---------------------------------------------------------------------------
# Conjuntos residenciales
# ---------------------------------------------------------------------------
@app.get("/api/conjuntos")
def listar_conjuntos():
    # Público: el portal de residentes lo necesita para el selector.
    with conectar_db() as db:
        res = db.execute("SELECT id, nombre FROM conjuntos WHERE activo = 1 ORDER BY id").fetchall()
        return [dict(row) for row in res]


@app.post("/api/conjuntos")
def crear_conjunto(d: ConjuntoNuevo, admin=Depends(solo_general)):
    nombre = limpio(d.nombre)
    username = limpio(d.username)
    password = limpio(d.password)
    rol = limpio(d.rol).lower() or "admin"

    if not nombre:
        raise HTTPException(status_code=400, detail="El nombre del conjunto es obligatorio.")
    if not username or not password:
        raise HTTPException(status_code=400, detail="El usuario y la contraseña son obligatorios.")
    if len(password) < 4:
        raise HTTPException(status_code=400, detail="La contraseña debe tener al menos 4 caracteres.")
    if rol not in ROLES_VALIDOS:
        raise HTTPException(status_code=400, detail="El rol debe ser 'admin' (administrador del conjunto) o 'guarda'.")

    with conectar_db() as db:
        if db.execute("SELECT id FROM conjuntos WHERE nombre = ?", (nombre,)).fetchone():
            raise HTTPException(status_code=400, detail="Ya existe un conjunto con ese nombre.")
        if db.execute("SELECT id FROM usuarios WHERE username = ?", (username,)).fetchone():
            raise HTTPException(status_code=400, detail="Ese nombre de usuario ya está en uso. Elija otro.")
        cur = db.execute(
            "INSERT INTO conjuntos(nombre, activo, creado_en) VALUES(?, 1, ?)",
            (nombre, ahora_co()),
        )
        conjunto_id = cur.lastrowid
        etiqueta = "Administrador" if rol == "admin" else "Guarda"
        db.execute(
            "INSERT INTO usuarios(username, password_hash, nombre_completo, rol, conjunto_id) VALUES(?, ?, ?, ?, ?)",
            (username, hash_password(password), f"{etiqueta} {nombre}", rol, conjunto_id),
        )
    return {"id": conjunto_id, "nombre": nombre, "username": username, "rol": rol}


@app.delete("/api/conjuntos/{conjunto_id}")
def eliminar_conjunto(conjunto_id: int, admin=Depends(solo_general)):
    if conjunto_id == 1:
        raise HTTPException(status_code=400, detail="No se puede eliminar el conjunto principal del sistema.")
    if conjunto_id == admin["conjunto_id"]:
        raise HTTPException(status_code=400, detail="Está trabajando en ese conjunto. Cambie a otro conjunto antes de eliminarlo.")
    with conectar_db() as db:
        validar_conjunto(db, conjunto_id)
        db.execute(
            "DELETE FROM sesiones WHERE usuario_id IN (SELECT id FROM usuarios WHERE conjunto_id = ?)",
            (conjunto_id,),
        )
        for tabla in ("residente_personas", "residente_vehiculos", "residentes", "visitantes", "domicilios", "movimientos", "detecciones", "ajustes", "usuarios"):
            db.execute(f"DELETE FROM {tabla} WHERE conjunto_id = ?", (conjunto_id,))
        # Tabla de versiones antiguas, si existe.
        if db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='alertas_ia'").fetchone():
            db.execute("DELETE FROM alertas_ia WHERE conjunto_id = ?", (conjunto_id,))
        db.execute("DELETE FROM conjuntos WHERE id = ?", (conjunto_id,))
    return {"mensaje": "Conjunto eliminado correctamente"}


# ---------------------------------------------------------------------------
# Usuarios de cada conjunto (solo acceso total)
# ---------------------------------------------------------------------------
def _validar_credenciales(username: str, password: str):
    if not username or not password:
        raise HTTPException(status_code=400, detail="El usuario y la contraseña son obligatorios.")
    if len(username) < 3 or " " in username:
        raise HTTPException(status_code=400, detail="El usuario debe tener al menos 3 letras y no llevar espacios.")
    if len(password) < 4:
        raise HTTPException(status_code=400, detail="La contraseña debe tener al menos 4 caracteres.")


@app.get("/api/admin/conjuntos")
def resumen_conjuntos(general=Depends(solo_general)):
    with conectar_db() as db:
        conjuntos = [dict(c) for c in db.execute("SELECT id, nombre, creado_en FROM conjuntos ORDER BY id").fetchall()]
        for c in conjuntos:
            c["usuarios"] = [
                {**dict(u), "rol_texto": ETIQUETA_ROL.get(u["rol"], u["rol"])}
                for u in db.execute(
                    "SELECT id, username, nombre_completo, rol FROM usuarios WHERE conjunto_id = ? ORDER BY rol = 'general' DESC, id",
                    (c["id"],),
                ).fetchall()
            ]
            c["apartamentos"] = db.execute("SELECT COUNT(*) FROM residentes WHERE conjunto_id = ?", (c["id"],)).fetchone()[0]
            c["vehiculos"] = db.execute("SELECT COUNT(*) FROM residente_vehiculos WHERE conjunto_id = ?", (c["id"],)).fetchone()[0]
        return conjuntos


@app.post("/api/conjuntos/{conjunto_id}/usuarios")
def crear_usuario_conjunto(conjunto_id: int, d: UsuarioNuevo, general=Depends(solo_general)):
    username, password = limpio(d.username), limpio(d.password)
    rol = limpio(d.rol).lower() or "guarda"
    _validar_credenciales(username, password)
    if rol not in ROLES_VALIDOS:
        raise HTTPException(status_code=400, detail="El rol debe ser administrador del conjunto o guarda.")
    with conectar_db() as db:
        validar_conjunto(db, conjunto_id)
        if db.execute("SELECT id FROM usuarios WHERE username = ?", (username,)).fetchone():
            raise HTTPException(status_code=400, detail="Ese nombre de usuario ya está en uso. Elija otro.")
        nombre_conjunto = db.execute("SELECT nombre FROM conjuntos WHERE id = ?", (conjunto_id,)).fetchone()["nombre"]
        nombre = limpio(d.nombre) or f"{'Administrador' if rol == 'admin' else 'Guarda'} {nombre_conjunto}"
        cur = db.execute(
            "INSERT INTO usuarios(username, password_hash, nombre_completo, rol, conjunto_id) VALUES(?, ?, ?, ?, ?)",
            (username, hash_password(password), nombre, rol, conjunto_id),
        )
    return {"id": cur.lastrowid, "username": username, "rol": rol}


@app.post("/api/usuarios/{usuario_id}/password")
def restablecer_password(usuario_id: int, d: NuevaClave, general=Depends(solo_general)):
    password = limpio(d.password)
    if len(password) < 4:
        raise HTTPException(status_code=400, detail="La contraseña debe tener al menos 4 caracteres.")
    with conectar_db() as db:
        u = db.execute("SELECT id, username FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
        if not u:
            raise HTTPException(status_code=404, detail="Usuario no encontrado.")
        db.execute("UPDATE usuarios SET password_hash = ? WHERE id = ?", (hash_password(password), usuario_id))
        # Por seguridad se cierran los turnos abiertos con la contraseña anterior (menos el propio).
        db.execute("DELETE FROM sesiones WHERE usuario_id = ? AND token <> ?", (usuario_id, general["token"]))
    return {"mensaje": f"Contraseña de {u['username']} actualizada."}


@app.delete("/api/usuarios/{usuario_id}")
def eliminar_usuario(usuario_id: int, general=Depends(solo_general)):
    with conectar_db() as db:
        u = db.execute("SELECT id, username, rol, conjunto_id FROM usuarios WHERE id = ?", (usuario_id,)).fetchone()
        if not u:
            raise HTTPException(status_code=404, detail="Usuario no encontrado.")
        if u["rol"] == ROL_GENERAL:
            raise HTTPException(status_code=400, detail="La cuenta de acceso total no se puede eliminar.")
        otros = db.execute(
            "SELECT COUNT(*) FROM usuarios WHERE conjunto_id = ? AND id <> ? AND rol <> ?", (u["conjunto_id"], usuario_id, ROL_GENERAL)
        ).fetchone()[0]
        if not otros:
            raise HTTPException(status_code=400, detail="Cada conjunto debe tener al menos un usuario. Cree otro antes de eliminar este.")
        db.execute("DELETE FROM sesiones WHERE usuario_id = ?", (usuario_id,))
        db.execute("DELETE FROM usuarios WHERE id = ?", (usuario_id,))
    return {"mensaje": f"Usuario {u['username']} eliminado."}


# ---------------------------------------------------------------------------
# Residentes
# ---------------------------------------------------------------------------
# Cada registro es un apartamento: el residente titular, las personas que viven
# con él (cada una con su foto) y los vehículos. Todo queda en su conjunto.
def _hogares(db, conjunto_id: int, residente_id: Optional[int] = None, con_fotos: bool = False):
    filtro, params = "conjunto_id = ?", [conjunto_id]
    if residente_id is not None:
        filtro += " AND id = ?"
        params.append(residente_id)
    titulares = db.execute(
        f"""
        SELECT id, nombre, documento, telefono, torre, apto, foto_rostro, creado_en, conjunto_id
        FROM residentes WHERE {filtro} ORDER BY id DESC
        """,
        params,
    ).fetchall()
    if not titulares:
        return []
    ids = [t["id"] for t in titulares]
    marcas = ",".join("?" * len(ids))
    personas: dict = {}
    for p in db.execute(
        f"SELECT id, residente_id, nombre, documento, parentesco, foto_rostro FROM residente_personas WHERE residente_id IN ({marcas}) ORDER BY id",
        ids,
    ).fetchall():
        dato = {"id": p["id"], "nombre": p["nombre"], "documento": p["documento"], "parentesco": p["parentesco"],
                "tiene_foto": bool(p["foto_rostro"])}
        if con_fotos:
            dato["foto_rostro"] = p["foto_rostro"]
        personas.setdefault(p["residente_id"], []).append(dato)
    vehiculos: dict = {}
    for v in db.execute(
        f"SELECT id, residente_id, tipo, placa, marca, color, puesto FROM residente_vehiculos WHERE residente_id IN ({marcas}) ORDER BY id",
        ids,
    ).fetchall():
        vehiculos.setdefault(v["residente_id"], []).append(
            {k: v[k] for k in ("id", "tipo", "placa", "marca", "color", "puesto")}
        )
    resultado = []
    for t in titulares:
        h = dict(t)
        h["personas"] = personas.get(t["id"], [])
        h["vehiculos"] = vehiculos.get(t["id"], [])
        # Compatibilidad con pantallas antiguas: primera placa y puesto.
        h["placa"] = h["vehiculos"][0]["placa"] if h["vehiculos"] else ""
        h["puesto"] = h["vehiculos"][0]["puesto"] if h["vehiculos"] else ""
        resultado.append(h)
    return resultado


@app.get("/api/residentes")
def listar_residentes(usuario=Depends(usuario_actual)):
    with conectar_db() as db:
        return _hogares(db, usuario["conjunto_id"])


@app.get("/api/residentes/{residente_id}")
def detalle_residente(residente_id: int, usuario=Depends(usuario_actual)):
    with conectar_db() as db:
        hogares = _hogares(db, usuario["conjunto_id"], residente_id, con_fotos=True)
    if not hogares:
        raise HTTPException(status_code=404, detail="Registro de residente no encontrado en este conjunto.")
    return hogares[0]


@app.delete("/api/residentes/{residente_id}")
def eliminar_residente(residente_id: int, admin=Depends(solo_admin)):
    with conectar_db() as db:
        fila = db.execute(
            "SELECT nombre FROM residentes WHERE id = ? AND conjunto_id = ?", (residente_id, admin["conjunto_id"])
        ).fetchone()
        if not fila:
            raise HTTPException(status_code=404, detail="Registro de residente no encontrado en este conjunto.")
        db.execute("DELETE FROM residente_personas WHERE residente_id = ?", (residente_id,))
        db.execute("DELETE FROM residente_vehiculos WHERE residente_id = ?", (residente_id,))
        db.execute("DELETE FROM residentes WHERE id = ?", (residente_id,))
        registrar_movimiento(db, fila["nombre"], "Residente", "Registro del apartamento eliminado", admin["conjunto_id"])
    return {"mensaje": "Registro eliminado"}


@app.get("/api/vehiculos")
def listar_vehiculos(q: Optional[str] = None, usuario=Depends(usuario_actual)):
    filtro, params = "v.conjunto_id = ?", [usuario["conjunto_id"]]
    buscada = normalizar_placa(q)
    if buscada:
        filtro += " AND v.placa LIKE ?"
        params.append(f"%{buscada}%")
    with conectar_db() as db:
        filas = db.execute(
            f"""
            SELECT v.id, v.tipo, v.placa, v.marca, v.color, v.puesto,
                   r.id AS residente_id, r.nombre AS residente, r.torre, r.apto, r.telefono
            FROM residente_vehiculos v
            JOIN residentes r ON r.id = v.residente_id
            WHERE {filtro}
            ORDER BY r.torre, r.apto, v.placa
            """,
            params,
        ).fetchall()
        return [dict(f) for f in filas]


@app.post("/api/residentes")
def crear_residente(d: Residente, conjunto_id: Optional[int] = None, usuario=Depends(usuario_opcional)):
    # Personal logueado: siempre su propio conjunto.
    # Portal público /residente: el conjunto elegido en el formulario.
    if usuario:
        conjunto_id = usuario["conjunto_id"]
    elif not conjunto_id:
        raise HTTPException(status_code=400, detail="Seleccione el conjunto residencial.")

    nombre = limpio(d.nombre)
    torre = limpio(d.torre)
    apto = limpio(d.apto)
    if not nombre or not torre or not apto:
        raise HTTPException(status_code=400, detail="Nombre, torre y apartamento son obligatorios.")

    # Personas del hogar (se ignoran las filas vacías).
    personas = []
    for p in d.personas or []:
        p_nombre = limpio(p.nombre)
        if not p_nombre:
            if limpio(p.documento) or limpio(p.foto_rostro):
                raise HTTPException(status_code=400, detail="Escriba el nombre de cada persona que vive en el apartamento.")
            continue
        personas.append((p_nombre, limpio(p.documento), limpio(p.parentesco), foto_valida(p.foto_rostro)))
    if len(personas) > MAX_PERSONAS_HOGAR:
        raise HTTPException(status_code=400, detail=f"Máximo {MAX_PERSONAS_HOGAR} personas por apartamento.")

    # Vehículos (formato nuevo en lista o el campo único antiguo).
    vehiculos_in = list(d.vehiculos or [])
    if not vehiculos_in and (limpio(d.placa) or limpio(d.puesto)):
        vehiculos_in = [VehiculoHogar(placa=d.placa, puesto=d.puesto)]
    vehiculos = []
    for v in vehiculos_in:
        tipo = limpio(v.tipo).capitalize() or "Carro"
        if tipo not in TIPOS_VEHICULO:
            tipo = "Otro"
        placa = normalizar_placa(v.placa)
        marca, color, puesto = limpio(v.marca), limpio(v.color), normalizar_puesto(v.puesto)
        if not placa and not marca and not color and not puesto:
            continue
        if not placa and tipo not in ("Bicicleta", "Otro"):
            raise HTTPException(status_code=400, detail=f"Escriba la placa del vehículo ({tipo}).")
        if placa and not (5 <= len(placa) <= 7):
            raise HTTPException(status_code=400, detail=f"La placa {placa} no es válida. Ejemplos: ABC123 (carro) o ABC12D (moto).")
        vehiculos.append((tipo, placa, marca, color, puesto))
    if len(vehiculos) > MAX_VEHICULOS_HOGAR:
        raise HTTPException(status_code=400, detail=f"Máximo {MAX_VEHICULOS_HOGAR} vehículos por apartamento.")
    placas = [v[1] for v in vehiculos if v[1]]
    if len(placas) != len(set(placas)):
        raise HTTPException(status_code=400, detail="Hay una placa repetida en el formulario.")
    puestos = sorted({v[4] for v in vehiculos if v[4]})
    for pu in puestos:
        if pu.startswith("V") and pu[1:].isdigit():
            raise HTTPException(status_code=400, detail=f"El puesto {pu} es de visitantes. Escriba el número de su parqueadero asignado.")

    ahora = ahora_co()
    with conectar_db() as db:
        validar_conjunto(db, conjunto_id)
        for placa in placas:
            dueno = db.execute(
                """
                SELECT r.torre, r.apto FROM residente_vehiculos v JOIN residentes r ON r.id = v.residente_id
                WHERE v.conjunto_id = ? AND v.placa = ?
                """,
                (conjunto_id, placa),
            ).fetchone()
            if dueno:
                raise HTTPException(
                    status_code=400,
                    detail=f"La placa {placa} ya está registrada en Torre {dueno['torre']}, Apto {dueno['apto']}. "
                           "Si es un error, pida a la administración que corrija el registro.",
                )
        plano = leer_ajuste_parqueadero(db, conjunto_id)
        for pu in puestos:
            if plano.residentes and not (pu.isdigit() and 1 <= int(pu) <= plano.residentes):
                raise HTTPException(
                    status_code=400,
                    detail=f"El parqueadero {pu} no existe en este conjunto (los puestos van del 1 al {plano.residentes}).",
                )
            ocupado = db.execute(
                """
                SELECT r.torre, r.apto FROM residente_vehiculos v JOIN residentes r ON r.id = v.residente_id
                WHERE v.conjunto_id = ? AND v.puesto = ? LIMIT 1
                """,
                (conjunto_id, pu),
            ).fetchone()
            if ocupado:
                raise HTTPException(
                    status_code=400,
                    detail=f"El parqueadero {pu} ya está asignado a Torre {ocupado['torre']}, Apto {ocupado['apto']}. "
                           "Revise el número o pida a la administración que lo corrija.",
                )
        cur = db.execute(
            """
            INSERT INTO residentes(nombre, documento, telefono, torre, apto, placa, puesto, foto_rostro, creado_en, conjunto_id)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (nombre, limpio(d.documento), limpio(d.telefono), torre, apto,
             vehiculos[0][1] if vehiculos else "", vehiculos[0][4] if vehiculos else "",
             foto_valida(d.foto_rostro), ahora, conjunto_id),
        )
        nuevo_id = cur.lastrowid
        for p in personas:
            db.execute(
                """
                INSERT INTO residente_personas(residente_id, conjunto_id, nombre, documento, parentesco, foto_rostro, creado_en)
                VALUES(?, ?, ?, ?, ?, ?, ?)
                """,
                (nuevo_id, conjunto_id, *p, ahora),
            )
        for v in vehiculos:
            db.execute(
                """
                INSERT INTO residente_vehiculos(residente_id, conjunto_id, tipo, placa, marca, color, puesto, creado_en)
                VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (nuevo_id, conjunto_id, *v, ahora),
            )
        detalle = f"Registro del apartamento Torre {torre} - Apto {apto}: {1 + len(personas)} persona(s)"
        detalle += f", vehículos: {', '.join(placas)}" if placas else ", sin vehículos"
        registrar_movimiento(db, nombre, "Residente", detalle, conjunto_id)
    return {"id": nuevo_id, "status": "ok", "personas": 1 + len(personas), "vehiculos": len(vehiculos)}


# ---------------------------------------------------------------------------
# Movimientos, visitantes y domicilios
# ---------------------------------------------------------------------------
@app.get("/api/movimientos")
def listar_movimientos(usuario=Depends(usuario_actual)):
    with conectar_db() as db:
        res = db.execute(
            "SELECT * FROM movimientos WHERE conjunto_id = ? ORDER BY id DESC LIMIT 30",
            (usuario["conjunto_id"],),
        ).fetchall()
        return [dict(row) for row in res]


@app.post("/api/visitantes")
def crear_visitante(d: Visitante, usuario=Depends(usuario_actual)):
    nombre = limpio(d.nombre)
    anfitrion = limpio(d.anfitrion)
    if not nombre or not anfitrion:
        raise HTTPException(status_code=400, detail="Indique el nombre del visitante y el residente que autoriza.")
    tipo = limpio(d.tipo) or "Visitante"
    placa = normalizar_placa(d.placa)
    puesto = normalizar_puesto(d.puesto)
    conjunto_id = usuario["conjunto_id"]
    if puesto and not placa:
        raise HTTPException(status_code=400, detail="Para asignar un parqueadero escriba la placa del vehículo del visitante.")
    with conectar_db() as db:
        if puesto:
            plano = leer_ajuste_parqueadero(db, conjunto_id)
            if not (puesto.startswith("V") and puesto[1:].isdigit() and 1 <= int(puesto[1:]) <= plano.visitantes):
                raise HTTPException(status_code=400, detail=f"El puesto {puesto} no es un parqueadero de visitantes.")
            ocupado = db.execute(
                "SELECT nombre, placa FROM visitantes WHERE conjunto_id = ? AND puesto = ? AND salida = '' LIMIT 1",
                (conjunto_id, puesto),
            ).fetchone()
            if ocupado:
                raise HTTPException(
                    status_code=400,
                    detail=f"El puesto {puesto} está ocupado por {ocupado['nombre']} (placa {ocupado['placa']}). Elija otro.",
                )
        if placa:
            adentro = db.execute(
                "SELECT puesto FROM visitantes WHERE conjunto_id = ? AND placa = ? AND puesto <> '' AND salida = '' LIMIT 1",
                (conjunto_id, placa),
            ).fetchone()
            if adentro:
                raise HTTPException(
                    status_code=400,
                    detail=f"El vehículo {placa} ya está adentro, en el puesto {adentro['puesto']}. Registre su salida primero.",
                )
        db.execute(
            "INSERT INTO visitantes(nombre, anfitrion, tipo, placa, foto_rostro, puesto, salida, hora, conjunto_id) "
            "VALUES(?, ?, ?, ?, ?, ?, '', ?, ?)",
            (nombre, anfitrion, tipo, placa, foto_valida(d.foto_rostro), puesto, ahora_co(), conjunto_id),
        )
        evento = f"Ingreso autorizado a {anfitrion}" + (f" - Placa: {placa}" if placa else "") + (f" - Parqueadero {puesto}" if puesto else "")
        registrar_movimiento(db, nombre, "Visitante", evento, conjunto_id)
    return {"status": "ok"}


@app.post("/api/domicilios")
def crear_domicilio(d: Domicilio, usuario=Depends(usuario_actual)):
    nombre = limpio(d.nombre)
    empresa = limpio(d.empresa)
    torre = limpio(d.torre)
    apto = limpio(d.apto)
    if not nombre or not empresa or not torre or not apto:
        raise HTTPException(status_code=400, detail="Complete nombre, empresa, torre y apartamento.")
    placa = limpio(d.placa).upper()
    conjunto_id = usuario["conjunto_id"]
    with conectar_db() as db:
        db.execute(
            "INSERT INTO domicilios(nombre, empresa, torre, apto, placa, foto_rostro, hora, conjunto_id) VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            (nombre, empresa, torre, apto, placa, foto_valida(d.foto_rostro), ahora_co(), conjunto_id),
        )
        registrar_movimiento(
            db, nombre, "Domiciliario", f"Ruta autorizada Torre {torre} - Apto {apto} ({empresa})", conjunto_id
        )
    return {"status": "ok"}


@app.get("/api/visitantes")
def listar_visitantes(usuario=Depends(usuario_actual)):
    with conectar_db() as db:
        filas = db.execute(
            "SELECT id, nombre, anfitrion, tipo, placa, foto_rostro, puesto, salida, hora FROM visitantes WHERE conjunto_id = ? ORDER BY id DESC LIMIT 30",
            (usuario["conjunto_id"],),
        ).fetchall()
        return [dict(f) for f in filas]


@app.get("/api/domicilios")
def listar_domicilios(usuario=Depends(usuario_actual)):
    with conectar_db() as db:
        filas = db.execute(
            "SELECT id, nombre, empresa, torre, apto, placa, foto_rostro, hora FROM domicilios WHERE conjunto_id = ? ORDER BY id DESC LIMIT 30",
            (usuario["conjunto_id"],),
        ).fetchall()
        return [dict(f) for f in filas]


# Minutos que la IA sigue a un domiciliario después de autorizarlo en la portería.
MINUTOS_SEGUIMIENTO = 10


@app.get("/api/domicilios/activos")
def domiciliarios_activos(usuario=Depends(usuario_actual)):
    """Domiciliarios autorizados en los últimos 10 minutos: solo a ellos los sigue la IA."""
    limite = (datetime.now(ZONA_CO) - timedelta(minutes=MINUTOS_SEGUIMIENTO)).strftime("%Y-%m-%d %H:%M:%S")
    with conectar_db() as db:
        filas = db.execute(
            "SELECT id, nombre, empresa, torre, apto, hora FROM domicilios "
            "WHERE conjunto_id = ? AND hora >= ? ORDER BY id DESC LIMIT 20",
            (usuario["conjunto_id"], limite),
        ).fetchall()
    return {"minutos": MINUTOS_SEGUIMIENTO, "domiciliarios": [dict(f) for f in filas]}


# ---------------------------------------------------------------------------
# IA: seguimiento de domiciliarios por color en las cámaras (ajuste de cada conjunto)
# ---------------------------------------------------------------------------
COLORES_BUSQUEDA = ("naranja", "rojo", "amarillo", "verde", "azul", "morado", "rosado")


@app.get("/api/ajustes/busqueda-color")
def leer_busqueda_color(usuario=Depends(usuario_actual)):
    with conectar_db() as db:
        fila = db.execute(
            "SELECT valor FROM ajustes WHERE conjunto_id = ? AND clave = 'busqueda_color'", (usuario["conjunto_id"],)
        ).fetchone()
    if not fila:
        return {"activa": False, "colores": ["naranja"], "sensibilidad": 2}
    try:
        return BusquedaColor.model_validate_json(fila["valor"]).model_dump()
    except Exception:
        return {"activa": False, "colores": ["naranja"], "sensibilidad": 2}


@app.put("/api/ajustes/busqueda-color")
def guardar_busqueda_color(d: BusquedaColor, admin=Depends(solo_admin)):
    colores = [c for c in dict.fromkeys(x.strip().lower() for x in d.colores) if c in COLORES_BUSQUEDA]
    if d.activa and not colores:
        raise HTTPException(status_code=400, detail="Elija al menos un color para buscar.")
    ajuste = BusquedaColor(activa=d.activa, colores=colores, sensibilidad=min(3, max(1, d.sensibilidad)))
    with conectar_db() as db:
        db.execute(
            "INSERT INTO ajustes(conjunto_id, clave, valor) VALUES(?, 'busqueda_color', ?) "
            "ON CONFLICT(conjunto_id, clave) DO UPDATE SET valor = excluded.valor",
            (admin["conjunto_id"], ajuste.model_dump_json()),
        )
        estado = "activada" if ajuste.activa else "desactivada"
        registrar_movimiento(db, admin["nombre_completo"], "Sistema",
                             f"Búsqueda IA por color {estado}: {', '.join(colores) or 'sin colores'}", admin["conjunto_id"])
    return ajuste.model_dump()


@app.post("/api/detecciones")
def registrar_deteccion(d: Deteccion, usuario=Depends(usuario_actual)):
    camara = limpio(d.camara)[:80] or "Cámara"
    domiciliario = limpio(d.domiciliario)[:200]
    color = limpio(d.color).lower()
    if color not in COLORES_BUSQUEDA:
        raise HTTPException(status_code=400, detail="Color no válido.")
    with conectar_db() as db:
        cur = db.execute(
            "INSERT INTO detecciones(conjunto_id, hora, camara, color, foto, domiciliario) VALUES(?, ?, ?, ?, ?, ?)",
            (usuario["conjunto_id"], ahora_co(), camara, color, foto_valida(d.foto), domiciliario),
        )
        registrar_movimiento(db, domiciliario or "Domiciliario", "IA",
                             f"Seguimiento: color {color} detectado en {camara}", usuario["conjunto_id"])
        # Solo se guardan las últimas 200 detecciones por conjunto.
        db.execute(
            "DELETE FROM detecciones WHERE conjunto_id = ? AND id NOT IN "
            "(SELECT id FROM detecciones WHERE conjunto_id = ? ORDER BY id DESC LIMIT 200)",
            (usuario["conjunto_id"], usuario["conjunto_id"]),
        )
    return {"id": cur.lastrowid}


@app.get("/api/detecciones")
def listar_detecciones(usuario=Depends(usuario_actual)):
    with conectar_db() as db:
        filas = db.execute(
            "SELECT id, hora, camara, color, foto, domiciliario FROM detecciones WHERE conjunto_id = ? ORDER BY id DESC LIMIT 24",
            (usuario["conjunto_id"],),
        ).fetchall()
        return [dict(f) for f in filas]


# ---------------------------------------------------------------------------
# Parqueadero: puestos de residentes y de visitantes
# ---------------------------------------------------------------------------
def leer_ajuste_parqueadero(db, conjunto_id: int) -> AjusteParqueadero:
    fila = db.execute(
        "SELECT valor FROM ajustes WHERE conjunto_id = ? AND clave = 'parqueadero'", (conjunto_id,)
    ).fetchone()
    if fila:
        try:
            return AjusteParqueadero.model_validate_json(fila["valor"])
        except Exception:
            pass
    return AjusteParqueadero()


def _clave_puesto(p: str):
    return (0, int(p), "") if p.isdigit() else (1, 0, p)


@app.get("/api/parqueadero")
def ver_parqueadero(usuario=Depends(usuario_actual)):
    cid = usuario["conjunto_id"]
    with conectar_db() as db:
        plano = leer_ajuste_parqueadero(db, cid)
        asignados = db.execute(
            """
            SELECT v.puesto, v.tipo, v.placa, v.marca, v.color, r.torre, r.apto, r.nombre AS titular
            FROM residente_vehiculos v JOIN residentes r ON r.id = v.residente_id
            WHERE v.conjunto_id = ? AND v.puesto <> ''
            ORDER BY v.id
            """,
            (cid,),
        ).fetchall()
        visitantes = db.execute(
            "SELECT id, nombre, anfitrion, placa, puesto, hora FROM visitantes "
            "WHERE conjunto_id = ? AND puesto <> '' AND salida = '' ORDER BY id",
            (cid,),
        ).fetchall()

    por_puesto: dict[str, dict] = {}
    for a in asignados:
        p = por_puesto.setdefault(a["puesto"], {"puesto": a["puesto"], "torre": a["torre"], "apto": a["apto"],
                                                "titular": a["titular"], "vehiculos": []})
        p["vehiculos"].append({"tipo": a["tipo"], "placa": a["placa"], "marca": a["marca"], "color": a["color"]})

    nombres = {str(n) for n in range(1, plano.residentes + 1)} | set(por_puesto)
    residentes = []
    for p in sorted(nombres, key=_clave_puesto):
        dato = por_puesto.get(p, {"puesto": p, "vehiculos": []})
        dato["asignado"] = p in por_puesto
        dato["fuera_de_plano"] = bool(plano.residentes) and not (p.isdigit() and 1 <= int(p) <= plano.residentes)
        residentes.append(dato)

    ocupados = {v["puesto"]: dict(v) for v in visitantes}
    lista_visitantes = []
    for n in range(1, plano.visitantes + 1):
        p = f"V{n}"
        lista_visitantes.append({"puesto": p, "ocupado": p in ocupados, "visitante": ocupados.get(p)})
    return {"ajuste": plano.model_dump(), "residentes": residentes, "visitantes": lista_visitantes}


@app.put("/api/parqueadero")
def guardar_parqueadero(d: AjusteParqueadero, admin=Depends(solo_admin)):
    if not (0 <= d.residentes <= 500) or not (0 <= d.visitantes <= 100):
        raise HTTPException(status_code=400, detail="Residentes: de 0 a 500 puestos. Visitantes: de 0 a 100 puestos.")
    cid = admin["conjunto_id"]
    with conectar_db() as db:
        ocupado_fuera = db.execute(
            "SELECT puesto FROM visitantes WHERE conjunto_id = ? AND puesto <> '' AND salida = '' "
            "AND CAST(SUBSTR(puesto, 2) AS INTEGER) > ? LIMIT 1",
            (cid, d.visitantes),
        ).fetchone()
        if ocupado_fuera:
            raise HTTPException(status_code=400, detail=f"El puesto {ocupado_fuera['puesto']} tiene un visitante adentro. Registre su salida antes de reducir los puestos.")
        db.execute(
            "INSERT INTO ajustes(conjunto_id, clave, valor) VALUES(?, 'parqueadero', ?) "
            "ON CONFLICT(conjunto_id, clave) DO UPDATE SET valor = excluded.valor",
            (cid, d.model_dump_json()),
        )
        registrar_movimiento(db, admin["nombre_completo"], "Sistema",
                             f"Parqueadero: {d.residentes} puestos de residentes y {d.visitantes} de visitantes", cid)
    return d.model_dump()


@app.post("/api/visitantes/{visitante_id}/salida")
def salida_visitante(visitante_id: int, usuario=Depends(usuario_actual)):
    cid = usuario["conjunto_id"]
    with conectar_db() as db:
        v = db.execute(
            "SELECT nombre, placa, puesto, salida FROM visitantes WHERE id = ? AND conjunto_id = ?", (visitante_id, cid)
        ).fetchone()
        if not v:
            raise HTTPException(status_code=404, detail="Visitante no encontrado.")
        if v["salida"]:
            raise HTTPException(status_code=400, detail="La salida de este visitante ya estaba registrada.")
        hora = ahora_co()
        db.execute("UPDATE visitantes SET salida = ? WHERE id = ?", (hora, visitante_id))
        detalle = "Salida registrada" + (f" - Parqueadero {v['puesto']} libre" if v["puesto"] else "")
        registrar_movimiento(db, v["nombre"], "Visitante", detalle, cid)
    return {"status": "ok", "salida": hora}
