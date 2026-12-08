# Supply Alfamart (contoh)
1. Instal Python 3.10+
2. `python -m venv venv` lalu aktifkan (`venv\Scripts\activate` di Windows / `source venv/bin/activate` di Mac/Linux)
3. `pip install -r requirements.txt`
4. Hapus `alfamart.db` lama jika ada (skema berubah)
5. `python app.py`
6. Buka http://127.0.0.1:5000

Akun demo: admin/admin123, kasir/kasir123, gudang/gudang123
Ganti `app.secret_key` di app.py sebelum dipakai sungguhan.
