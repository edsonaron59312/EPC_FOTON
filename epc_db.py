"""
epc_db.py — Capa de Conexión PostgreSQL / Supabase Resiliente con Auto-Reconexión (Pre-Ping).
Evita errores SSL EOF / 'connection already closed' tras periodos de inactividad en Serverless o escritorio.
"""
import os
import time
from contextlib import contextmanager
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor

PG_CONFIG = {
    "host": os.environ.get("PG_HOST", "127.0.0.1"),
    "database": os.environ.get("PG_DATABASE", "DB_MINIMARKET"),
    "user": os.environ.get("PG_USER", "postgres"),
    "password": os.environ.get("PG_PASSWORD", "1234"),
    "port": int(os.environ.get("PG_PORT", 5432)),
}

_supa_url = (os.environ.get("SUPABASE_DATABASE_URL") or "").strip().strip('"')
_neon_url = (os.environ.get("NEON_DATABASE_URL") or "").strip().strip('"')
_gen_url = (os.environ.get("DATABASE_URL") or "").strip().strip('"')
DB_DSN = (_supa_url or _neon_url or _gen_url).replace("&channel_binding=require", "")
ES_SERVERLESS = bool(os.environ.get("VERCEL"))


def crear_pool_conexiones():
    if DB_DSN:
        proveedor = "Supabase" if _supa_url else ("Neon" if _neon_url else "PostgreSQL Cloud")
        modo = "serverless" if ES_SERVERLESS else "pool multihilo"
        print(f"[DB] Conectando a {proveedor} ({modo})...", flush=True)
        return pool.ThreadedConnectionPool(
            minconn=1 if ES_SERVERLESS else 2,
            maxconn=4 if ES_SERVERLESS else 16,
            dsn=DB_DSN,
            keepalives=1,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=5,
        )
    print(f"[DB] Conectando a PostgreSQL local ({PG_CONFIG['host']}:{PG_CONFIG['port']}/{PG_CONFIG['database']})...", flush=True)
    return pool.ThreadedConnectionPool(minconn=2, maxconn=25, **PG_CONFIG)


pg_pool = crear_pool_conexiones()
_ultimo_uso_conn = {}


def _adquirir_conexion_sana():
    """Obtiene una conexión del pool verificando el socket TCP/SSL solo si estuvo inactiva >25s."""
    ahora = time.monotonic()
    for intento in range(3):
        conn = pg_pool.getconn()
        try:
            if conn.closed != 0:
                _ultimo_uso_conn.pop(id(conn), None)
                pg_pool.putconn(conn, close=True)
                continue
            if conn.info.transaction_status != psycopg2.extensions.TRANSACTION_STATUS_IDLE:
                conn.rollback()
            if ahora - _ultimo_uso_conn.get(id(conn), 0.0) > 25.0:
                with conn.cursor() as chk:
                    chk.execute("SELECT 1")
                if not conn.autocommit and conn.info.transaction_status != psycopg2.extensions.TRANSACTION_STATUS_IDLE:
                    conn.commit()
                _ultimo_uso_conn[id(conn)] = time.monotonic()
            return conn
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            _ultimo_uso_conn.pop(id(conn), None)
            try:
                pg_pool.putconn(conn, close=True)
            except Exception:
                pass
            if intento == 2:
                raise
    return pg_pool.getconn()


@contextmanager
def get_db(readonly: bool = False):
    conn = _adquirir_conexion_sana()
    descartar = False
    try:
        if readonly and not conn.autocommit:
            conn.autocommit = True
        elif not readonly and conn.autocommit:
            conn.autocommit = False
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        if not readonly and conn.closed == 0:
            conn.commit()
        _ultimo_uso_conn[id(conn)] = time.monotonic()
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        descartar = True
        _ultimo_uso_conn.pop(id(conn), None)
        raise
    except Exception:
        if conn.closed == 0 and not conn.autocommit:
            try:
                conn.rollback()
            except Exception:
                descartar = True
        raise
    finally:
        if descartar or conn.closed != 0:
            _ultimo_uso_conn.pop(id(conn), None)
        try:
            pg_pool.putconn(conn, close=descartar or (conn.closed != 0))
        except Exception:
            pass
