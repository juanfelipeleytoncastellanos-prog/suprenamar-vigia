"""
SUPRENAMAR VIGÍA IA - Backend (FastAPI + SQLite)

Arranque en Render:
    uvicorn main:app --host 0.0.0.0 --port $PORT
"""
import hashlib
import hmac
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

app = FastAPI(title="SUPRENAMAR VIGÍA IA", version="3.0")

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "vigia.db"
TEMPLATES_DIR = BASE_DIR / "app" / "templates"
STATIC_DIR = BASE_DIR / "app" / "static"

# Colombia no usa horario de verano: UTC-5 fijo (Render corre en UTC).
ZONA_CO = timezone(timedelta(hours=-5))
DURACION_SESION = timedelta(hours=12)
MAX_FOTO_BYTES = 3 * 1024 * 1024  # 3 MB de texto Base64
ROLES_VALIDOS = ("admin", "guarda")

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

        # Migración: bases de datos creadas con versiones anteriores.
        asegurar_columna(db, "conjuntos", "activo", "INTEGER DEFAULT 1")
        asegurar_columna(db, "conjuntos", "creado_en", "TEXT")
        asegurar_columna(db, "usuarios", "conjunto_id", "INTEGER DEFAULT 1")
        for col in ("documento", "placa", "puesto", "foto_rostro"):
            asegurar_columna(db, "residentes", col, "TEXT DEFAULT ''")
        asegurar_columna(db, "residentes", "creado_en", "TEXT")
        asegurar_columna(db, "residentes", "conjunto_id", "INTEGER DEFAULT 1")
        asegurar_columna(db, "visitantes", "placa", "TEXT DEFAULT ''")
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
                "INSERT INTO usuarios(username, password_hash, nombre_completo, rol, conjunto_id) VALUES('admin', ?, 'Administrador General', 'admin', 1)",
                (hash_password("12345"),),
            )
        db.execute("DELETE FROM sesiones WHERE expira_en < ?", (ahora_co(),))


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


class Residente(EntradaTexto):
    nombre: Optional[str] = ""
    documento: Optional[str] = ""
    torre: Optional[str] = ""
    apto: Optional[str] = ""
    placa: Optional[str] = ""
    puesto: Optional[str] = ""
    foto_rostro: Optional[str] = ""


class Visitante(EntradaTexto):
    nombre: Optional[str] = ""
    anfitrion: Optional[str] = ""
    tipo: Optional[str] = "Visitante"
    placa: Optional[str] = ""


class Domicilio(EntradaTexto):
    nombre: Optional[str] = ""
    empresa: Optional[str] = ""
    torre: Optional[str] = ""
    apto: Optional[str] = ""
    placa: Optional[str] = ""


class ConjuntoNuevo(EntradaTexto):
    nombre: Optional[str] = ""
    username: Optional[str] = ""
    password: Optional[str] = ""
    rol: Optional[str] = "admin"


class UsuarioLogin(EntradaTexto):
    username: Optional[str] = ""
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
            SELECT u.id, u.username, u.nombre_completo, u.rol, u.conjunto_id, c.nombre AS conjunto_nombre
            FROM sesiones s
            JOIN usuarios u ON u.id = s.usuario_id
            JOIN conjuntos c ON c.id = u.conjunto_id
            WHERE s.token = ? AND s.expira_en > ?
            """,
            (token, ahora_co()),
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
    if usuario["rol"] != "admin":
        raise HTTPException(status_code=403, detail="Acceso denegado: esta función es solo para administradores.")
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
@app.get("/")
def read_index():
    return FileResponse(str(TEMPLATES_DIR / "index.html"))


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
        "start_url": "/",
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
def crear_conjunto(d: ConjuntoNuevo, admin=Depends(solo_admin)):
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
        raise HTTPException(status_code=400, detail="El rol debe ser 'admin' o 'guarda'.")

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
def eliminar_conjunto(conjunto_id: int, admin=Depends(solo_admin)):
    if conjunto_id == 1:
        raise HTTPException(status_code=400, detail="No se puede eliminar el conjunto principal del sistema.")
    if conjunto_id == admin["conjunto_id"]:
        raise HTTPException(status_code=400, detail="No puede eliminar el conjunto con el que inició sesión.")
    with conectar_db() as db:
        validar_conjunto(db, conjunto_id)
        db.execute(
            "DELETE FROM sesiones WHERE usuario_id IN (SELECT id FROM usuarios WHERE conjunto_id = ?)",
            (conjunto_id,),
        )
        for tabla in ("residentes", "visitantes", "domicilios", "movimientos", "usuarios"):
            db.execute(f"DELETE FROM {tabla} WHERE conjunto_id = ?", (conjunto_id,))
        # Tabla de versiones antiguas, si existe.
        if db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='alertas_ia'").fetchone():
            db.execute("DELETE FROM alertas_ia WHERE conjunto_id = ?", (conjunto_id,))
        db.execute("DELETE FROM conjuntos WHERE id = ?", (conjunto_id,))
    return {"mensaje": "Conjunto eliminado correctamente"}


# ---------------------------------------------------------------------------
# Residentes
# ---------------------------------------------------------------------------
@app.get("/api/residentes")
def listar_residentes(usuario=Depends(usuario_actual)):
    with conectar_db() as db:
        res = db.execute(
            """
            SELECT id, nombre, documento, torre, apto, placa, puesto, foto_rostro, creado_en, conjunto_id
            FROM residentes WHERE conjunto_id = ? ORDER BY id DESC
            """,
            (usuario["conjunto_id"],),
        ).fetchall()
        return [dict(row) for row in res]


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

    documento = limpio(d.documento)
    placa = limpio(d.placa).upper()
    puesto = limpio(d.puesto)
    foto = limpio(d.foto_rostro)
    if foto and (not foto.startswith("data:image/") or len(foto) > MAX_FOTO_BYTES):
        foto = ""  # Foto inválida o demasiado grande: se guarda el registro sin foto.

    with conectar_db() as db:
        validar_conjunto(db, conjunto_id)
        cur = db.execute(
            """
            INSERT INTO residentes(nombre, documento, torre, apto, placa, puesto, foto_rostro, creado_en, conjunto_id)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (nombre, documento, torre, apto, placa, puesto, foto, ahora_co(), conjunto_id),
        )
        nuevo_id = cur.lastrowid
        registrar_movimiento(
            db,
            nombre,
            "Residente",
            f"Registro biométrico, placa: {placa or 'N/A'} - Parqueadero: {puesto or 'N/A'}",
            conjunto_id,
        )
    return {"id": nuevo_id, "status": "ok"}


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
    placa = limpio(d.placa).upper()
    conjunto_id = usuario["conjunto_id"]
    with conectar_db() as db:
        db.execute(
            "INSERT INTO visitantes(nombre, anfitrion, tipo, placa, hora, conjunto_id) VALUES(?, ?, ?, ?, ?, ?)",
            (nombre, anfitrion, tipo, placa, ahora_co(), conjunto_id),
        )
        evento = f"Ingreso autorizado a {anfitrion}" + (f" - Placa: {placa}" if placa else "")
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
            "INSERT INTO domicilios(nombre, empresa, torre, apto, placa, hora, conjunto_id) VALUES(?, ?, ?, ?, ?, ?, ?)",
            (nombre, empresa, torre, apto, placa, ahora_co(), conjunto_id),
        )
        registrar_movimiento(
            db, nombre, "Domiciliario", f"Ruta autorizada Torre {torre} - Apto {apto} ({empresa})", conjunto_id
        )
    return {"status": "ok"}
