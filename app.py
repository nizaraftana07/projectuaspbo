"""Aplikasi Supply Jual-Beli Barang (contoh untuk toko ritel ala Alfamart).
Flask + SQLite | OOP: Database -> Repository -> Service | Login & peran | Keranjang | Laporan"""
import sqlite3
from datetime import datetime
from functools import wraps
from flask import Flask, jsonify, request, send_from_directory, session
from werkzeug.security import generate_password_hash, check_password_hash


class Database:
    """Koneksi & skema database."""
    def __init__(self, path="alfamart.db"):
        self.path = path
        self._init_schema()

    def connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema(self):
        with self.connect() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin','kasir','gudang')));
            CREATE TABLE IF NOT EXISTS supplier(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nama TEXT NOT NULL, telepon TEXT, alamat TEXT);
            CREATE TABLE IF NOT EXISTS barang(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kode TEXT UNIQUE NOT NULL, nama TEXT NOT NULL,
                harga_beli INTEGER NOT NULL DEFAULT 0, harga_jual INTEGER NOT NULL DEFAULT 0,
                stok INTEGER NOT NULL DEFAULT 0, stok_min INTEGER NOT NULL DEFAULT 5);
            CREATE TABLE IF NOT EXISTS transaksi(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                jenis TEXT NOT NULL CHECK(jenis IN ('beli','jual')),
                supplier_id INTEGER REFERENCES supplier(id),
                user_id INTEGER NOT NULL REFERENCES users(id),
                total INTEGER NOT NULL, tanggal TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS item(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                transaksi_id INTEGER NOT NULL REFERENCES transaksi(id),
                barang_id INTEGER NOT NULL REFERENCES barang(id),
                qty INTEGER NOT NULL CHECK(qty > 0),
                harga_satuan INTEGER NOT NULL, subtotal INTEGER NOT NULL);
            """)
            if not c.execute("SELECT 1 FROM users").fetchone():
                for u, p, r in [("admin", "admin123", "admin"), ("kasir", "kasir123", "kasir"),
                                ("gudang", "gudang123", "gudang")]:
                    c.execute("INSERT INTO users(username,password,role) VALUES(?,?,?)",
                              (u, generate_password_hash(p), r))


class BaseRepository:
    """Induk repository: CRUD + pencarian."""
    table, fields, search = "", [], ["nama"]

    def __init__(self, db: Database):
        self.db = db

    def all(self, q=""):
        sql, args = f"SELECT * FROM {self.table}", []
        if q:
            sql += " WHERE " + " OR ".join(f"{f} LIKE ?" for f in self.search)
            args = [f"%{q}%"] * len(self.search)
        with self.db.connect() as c:
            return [dict(r) for r in c.execute(sql + " ORDER BY id DESC", args)]

    def create(self, d):
        with self.db.connect() as c:
            cur = c.execute(f"INSERT INTO {self.table}({','.join(self.fields)}) "
                            f"VALUES({','.join('?' * len(self.fields))})", [d.get(f) for f in self.fields])
            return cur.lastrowid

    def update(self, id_, d):
        sets = ",".join(f"{f}=?" for f in self.fields)
        with self.db.connect() as c:
            c.execute(f"UPDATE {self.table} SET {sets} WHERE id=?", [d.get(f) for f in self.fields] + [id_])

    def delete(self, id_):
        with self.db.connect() as c:
            c.execute(f"DELETE FROM {self.table} WHERE id=?", (id_,))


class BarangRepository(BaseRepository):
    table = "barang"
    fields = ["kode", "nama", "harga_beli", "harga_jual", "stok", "stok_min"]
    search = ["kode", "nama"]

    def menipis(self):
        with self.db.connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM barang WHERE stok <= stok_min ORDER BY stok")]


class SupplierRepository(BaseRepository):
    table = "supplier"
    fields = ["nama", "telepon", "alamat"]


class UserRepository:
    def __init__(self, db: Database):
        self.db = db

    def authenticate(self, username, password):
        with self.db.connect() as c:
            u = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if u and check_password_hash(u["password"], password or ""):
            return {"id": u["id"], "username": u["username"], "role": u["role"]}
        return None


class TransaksiService:
    """Logika bisnis: transaksi multi-item, update stok, struk, laporan."""
    def __init__(self, db: Database):
        self.db = db

    def catat(self, jenis, items, user_id, supplier_id=None):
        if not items:
            raise ValueError("Keranjang kosong")
        if jenis == "beli" and not supplier_id:
            raise ValueError("Pilih supplier untuk pembelian")
        with self.db.connect() as c:  # error di tengah jalan => rollback otomatis
            rows, total = [], 0
            for it in items:
                qty = int(it["qty"])
                b = c.execute("SELECT * FROM barang WHERE id=?", (it["barang_id"],)).fetchone()
                if qty <= 0 or not b:
                    raise ValueError("Item tidak valid")
                if jenis == "beli":
                    harga, delta = b["harga_beli"], qty
                else:
                    harga, delta = b["harga_jual"], -qty
                    if b["stok"] < qty:
                        raise ValueError(f"Stok {b['nama']} tidak cukup (sisa {b['stok']})")
                rows.append((b["id"], qty, harga, delta))
                total += harga * qty
            tid = c.execute("INSERT INTO transaksi(jenis,supplier_id,user_id,total,tanggal) VALUES(?,?,?,?,?)",
                            (jenis, supplier_id or None, user_id, total,
                             datetime.now().strftime("%Y-%m-%d %H:%M"))).lastrowid
            for bid, qty, harga, delta in rows:
                c.execute("INSERT INTO item(transaksi_id,barang_id,qty,harga_satuan,subtotal) VALUES(?,?,?,?,?)",
                          (tid, bid, qty, harga, harga * qty))
                c.execute("UPDATE barang SET stok = stok + ? WHERE id=?", (delta, bid))
            return tid

    def riwayat(self):
        with self.db.connect() as c:
            return [dict(r) for r in c.execute("""SELECT t.*, s.nama AS supplier, u.username
                FROM transaksi t LEFT JOIN supplier s ON s.id=t.supplier_id
                JOIN users u ON u.id=t.user_id ORDER BY t.id DESC""")]

    def detail(self, tid):
        with self.db.connect() as c:
            t = c.execute("""SELECT t.*, s.nama AS supplier, u.username FROM transaksi t
                LEFT JOIN supplier s ON s.id=t.supplier_id JOIN users u ON u.id=t.user_id
                WHERE t.id=?""", (tid,)).fetchone()
            if not t:
                return None
            d = dict(t)
            d["items"] = [dict(r) for r in c.execute(
                "SELECT i.*, b.nama FROM item i JOIN barang b ON b.id=i.barang_id WHERE transaksi_id=?", (tid,))]
            return d

    def laporan(self):
        with self.db.connect() as c:
            harian = [dict(r) for r in c.execute("""SELECT substr(tanggal,1,10) tgl, jenis,
                COUNT(*) jumlah, SUM(total) total FROM transaksi
                GROUP BY tgl, jenis ORDER BY tgl DESC LIMIT 14""")]
            terlaris = [dict(r) for r in c.execute("""SELECT b.nama, SUM(i.qty) qty FROM item i
                JOIN transaksi t ON t.id=i.transaksi_id JOIN barang b ON b.id=i.barang_id
                WHERE t.jenis='jual' GROUP BY b.id ORDER BY qty DESC LIMIT 5""")]
        return harian, terlaris


# ---------- Wiring & API ----------
app = Flask(__name__, static_folder="static")
app.secret_key = "ganti-dengan-kunci-rahasia-anda"
db = Database()
barang_repo, supplier_repo = BarangRepository(db), SupplierRepository(db)
user_repo, transaksi = UserRepository(db), TransaksiService(db)


def need(*roles):
    """Wajib login; jika roles diisi, peran harus cocok."""
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            if "user" not in session:
                return jsonify(error="Silakan login"), 401
            if roles and session["user"]["role"] not in roles:
                return jsonify(error="Akses ditolak untuk peran Anda"), 403
            return f(*a, **k)
        return w
    return deco


def crud(name, repo, write):
    @need()
    def listing():
        return jsonify(repo.all(request.args.get("q", "")))

    @need(*write)
    def create():
        try:
            return jsonify(id=repo.create(request.json)), 201
        except sqlite3.IntegrityError:
            return jsonify(error="Data duplikat atau tidak valid"), 400

    @need(*write)
    def update(id_):
        try:
            repo.update(id_, request.json)
            return jsonify(ok=True)
        except sqlite3.IntegrityError:
            return jsonify(error="Data duplikat atau tidak valid"), 400

    @need(*write)
    def remove(id_):
        try:
            repo.delete(id_)
            return jsonify(ok=True)
        except sqlite3.IntegrityError:
            return jsonify(error="Data masih dipakai transaksi"), 400

    app.add_url_rule(f"/api/{name}", f"{name}_l", listing, methods=["GET"])
    app.add_url_rule(f"/api/{name}", f"{name}_c", create, methods=["POST"])
    app.add_url_rule(f"/api/{name}/<int:id_>", f"{name}_u", update, methods=["PUT"])
    app.add_url_rule(f"/api/{name}/<int:id_>", f"{name}_d", remove, methods=["DELETE"])


crud("barang", barang_repo, ("admin", "gudang"))
crud("supplier", supplier_repo, ("admin", "gudang"))


@app.post("/api/login")
def login():
    d = request.json or {}
    u = user_repo.authenticate(d.get("username"), d.get("password"))
    if not u:
        return jsonify(error="Username atau password salah"), 400
    session["user"] = u
    return jsonify(u)


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get("/api/me")
def me():
    return (jsonify(session["user"]) if "user" in session else (jsonify(error="belum login"), 401))


@app.post("/api/transaksi")
@need()
def buat_transaksi():
    d, u = request.json, session["user"]
    allowed = ("admin", "gudang") if d["jenis"] == "beli" else ("admin", "kasir")
    if u["role"] not in allowed:
        return jsonify(error="Akses ditolak untuk peran Anda"), 403
    try:
        tid = transaksi.catat(d["jenis"], d["items"], u["id"], d.get("supplier_id"))
        return jsonify(id=tid), 201
    except ValueError as e:
        return jsonify(error=str(e)), 400


@app.get("/api/transaksi")
@need()
def list_transaksi():
    return jsonify(transaksi.riwayat())


@app.get("/api/transaksi/<int:tid>")
@need()
def detail_transaksi(tid):
    d = transaksi.detail(tid)
    return jsonify(d) if d else (jsonify(error="Tidak ditemukan"), 404)


@app.get("/api/dashboard")
@need()
def dashboard():
    harian, terlaris = transaksi.laporan()
    return jsonify(menipis=barang_repo.menipis(), harian=harian, terlaris=terlaris)


@app.get("/")
def index():
    return send_from_directory("static", "index.html")


if __name__ == "__main__":
    app.run(debug=True)
