# BDE Tools ⚡

Aplikasi web **Streamlit** untuk menghasilkan tiga blok SQL **STG / TXF / SRI** sekaligus dari daftar kolom atau schema.

## Fitur

- Tombol **Debug SQL** di tab indentasi memeriksa sintaks dan format, menampilkan detail temuan beserta baris/kolom input asli. Pemeriksaan juga berjalan saat merapikan SQL. Pilih dialek yang sesuai; fitur ini tidak menjalankan query atau memvalidasi tabel/kolom terhadap database.

- Tab **Rapikan Indentasi SQL** merapikan spasi, baris, dan indentasi query dengan pilihan 2 atau 4 spasi serta dialek Hive, Impala, Spark, atau SQL umum. Paste query lalu klik **Rapikan indentasi**; hasil bisa disalin atau di-download sebagai SQL. Sintaks yang belum terbaca menampilkan pesan untuk diperiksa.

- Pemisah dikenali otomatis: `|`, `||`, `|@~`, TAB, koma, titik koma, dan baris baru. Tidak perlu memilih format input.
- Paste satu baris header seperti `PERIODE|NO REK|SALDO` untuk langsung membuat STG, TXF, dan SRI dengan tipe `STRING`. Untuk membuat schema dari header, paste baris nama kolom saja.
- Paste deklarasi seperti `PERIODE varchar(100)` dan `SALDO decimal(18,2)`, satu per baris atau dipisahkan koma. Nama tanpa tipe memakai `STRING`.
- Nama kolom dengan spasi seperti `no rek string` dibaca sebagai `no_rek STRING` agar menjadi identifier SQL yang valid.
- Spasi berlebih, baris kosong, dan pemisah di tepi input dirapikan. Pratinjau memperlihatkan nama dan tipe yang benar-benar terbaca sebelum SQL disalin.
- Paste schema `nama|tipe|panjang|scale` atau tabel Markdown. **STG** memakai STRING, **TXF** berisi `CAST(TRIM(KOLOM) AS TIPE) AS KOLOM`, dan **SRI** memakai tipe input.
- Tab **Reverse SQL Hive** membaca `CREATE VIEW ... AS SELECT` berisi `CAST(TRIM(...))` atau `TO_DATE(...)`, `CREATE TABLE`, `SHOW CREATE TABLE`, dan output `DESCRIBE` Hive/Beeline. Pembungkus tabel `createtab_stmt` dan metadata dibersihkan sebelum menghasilkan tiga blok SQL. Nama VIEW/TABLE, tabel sumber `FROM`, dan nama tabel aslinya ditampilkan. Untuk view, SQL asal yang sudah dirapikan juga ditampilkan.
- CHAR(n) otomatis dirapikan menjadi VARCHAR(n) pada SRI/TXF. Pengaturan SQL memakai default fungsi tanpa panel pengaturan.
- SQL langsung tampil dan bisa disalin lewat ikon salin bawaan `st.code` (pojok kanan atas blok kode).
- Validasi nama kolom, kolom duplikat, tipe yang belum lengkap, serta sel schema yang salah format.
- Tab **Table Masking** menerima SQL atau teks shell script untuk menyamarkan database, tabel, IPv4/IPv6, serta user/host SSH. Alias konsisten per input, hasil bisa disalin atau di-download sebagai `masked_script.sh`.

## Table Masking

1. Buka tab **Table Masking**, lalu paste script atau klik **Isi contoh**.
2. Database dan tabel dideteksi dari konteks SQL umum (`USE`, `CREATE TABLE/VIEW`, `FROM`, `JOIN`, `INSERT INTO`, `INSERT OVERWRITE TABLE`, dan lainnya), URL JDBC Hive/MySQL/PostgreSQL, serta assignment seperti `DB_NAME`, `DATABASE`, `TABLE_NAME`, atau `SOURCE_TBL`.
3. Masking IP dan SSH selalu aktif di aplikasi. SSH mencakup `user@host`, host langsung, opsi `-l`, `-J`, `-o HostName` / `User` / `ProxyJump`, serta variabel `SSH_HOST` / `SSH_USER` dan `REMOTE_HOST` / `REMOTE_USER`.
4. Isi **Nama tambahan yang perlu dimasking** untuk pola yang belum terbaca, satu nilai literal per baris. Nilai berulang diganti alias yang sama seperti `DB_001`, `TABLE_001`, `IP_001`, `HOST_001`, dan `USER_001`.
5. Periksa hasil, lalu salin blok kode atau download. Mapping berisi nama asli tersedia di expander terpisah dan tidak dimasukkan ke file hasil.
6. Mapping otomatis disimpan di memori sesi Streamlit, tanpa database atau file. Alias tetap konsisten saat memasking query berikutnya di sesi yang sama. Paste query hasil GPT ke **Pulihkan query hasil GPT** untuk otomatis mengembalikan alias ke nilai asli, lalu salin atau download `restored_query.sql`.

Minta GPT mempertahankan alias seperti `DB_001.TABLE_001`; perubahan huruf besar/kecil masih dikenali, tetapi alias baru seperti `db1.table1` tidak ditebak. Alias yang tidak dikenal dibiarkan apa adanya. Pemulihan juga berlaku di komentar/string dan mencakup seluruh nilai yang dimasking. Tombol **Bersihkan** hanya membersihkan input; **Hapus mapping & input sesi masking** menghapus mapping dan teks masking/pemulihan. Refresh atau sesi baru dapat menghilangkan mapping. Penyimpanan ini berada di memori server untuk sesi masing-masing, bukan penyimpanan permanen atau browser local storage.

Masking path folder / file otomatis aktif: `/x/x/bot/s/f_147/tXLON_102` menjadi `PATH_001`. Seluruh path diganti dengan satu alias yang konsisten, termasuk dalam assignment, komentar, dan tujuan SCP. Path Unix absolut, `~/`, `./`, dan `../` didukung; path dengan spasi perlu diapit tanda kutip. Shebang dan URL tidak dianggap path file. Path dinamis yang mengandung variabel shell serta path Windows dapat ditambahkan lewat input manual.

Deteksi ini memakai heuristik, bukan parser SQL/shell lengkap. Nama dinamis, daftar tabel dengan koma, atau sintaks khusus dapat memerlukan input tambahan. Penggantian literal bersifat case-sensitive, mengikuti batas kata, dan berlaku juga dalam komentar/string. Password, private key, dan credential lain tidak otomatis dimasking; tambahkan nilai yang perlu disamarkan secara manual. Script hanya diproses sebagai teks, tidak dijalankan, dan tidak membuka koneksi SSH. Hasil ditujukan untuk dibagikan sebagai contoh, bukan langsung dijalankan.

## Masking Hasil Query / CSV

Pemulihan alias SQL/script mendukung suffix underscore: `TABLE_001_test` menjadi nama tabel asli dengan `_test`, dan `PATH_001_test` menjadi path asli dengan `_test`. Huruf besar/kecil alias boleh berubah. Alias yang nomornya berbeda atau memakai prefix baru tidak ditebak.

Tab **Masking Hasil Query** menerima hasil data (baris dan kolom), bukan SQL. Copy hasil Impala beserta header dalam format TAB, CSV, atau tabel `|`, atau upload CSV UTF-8 hingga 20 MB. Pilih **Kolom sensitif yang disamarkan**. Header dan kolom yang tidak dipilih tetap asli. Hasil paste tersedia sebagai TSV; CSV yang diupload dapat diunduh lagi sebagai CSV.

Gaya **Natural** membuat nama pengganti yang tampak wajar dan angka acak dengan panjang serta pemisah desimal yang sama. Gaya **Alias acak** memakai token huruf/angka acak. Nilai berulang dalam kolom yang sama tetap memakai pengganti yang sama dan sel kosong tetap kosong.

Kolom sensitif otomatis dipilih berdasarkan nama header seperti `no`, `nomor`, `number`, `key`, `cif`, `name`/`nama`, `address`/`alamat`, rekening, email, telepon, NIK, dan NPWP. Pilihan bisa ditambah atau dilepas manual dan dipertahankan selama header tidak berubah. Header baru memicu deteksi ulang; tombol **Pilih ulang hasil deteksi otomatis** mengembalikan pilihan otomatis. Deteksi ini hanya berdasarkan nama kolom, bukan jaminan semua data sensitif terdeteksi.

Periksa header dan kolom yang tidak dipilih sebelum mengirim hasil ke AI. Fitur ini mengolah data di server aplikasi tanpa menyimpannya ke file/database atau mengirimnya ke AI. Alias berlaku untuk input saat ini dan tidak memakai mapping pemulihan SQL. Gunakan **Hapus input hasil query** untuk membersihkan input sesi.

## Penjelasan SQL / Shell Script

Tab **Penjelasan SQL / Shell Script** menerima paste atau upload file UTF-8
(`.sql`, `.hql`, `.sh`, `.bash`, `.txt`; maksimal 200.000 karakter). Pilih dialek
Hive, Impala, Spark, atau SQL umum, lalu klik **Analisis script**. Jenis input
dideteksi otomatis dan dapat dikoreksi manual.

Hasil mencakup ringkasan bahasa Indonesia, source/target, directed graph,
tahapan sesuai urutan kode, transformasi, efek perubahan/penghapusan data,
parameter runtime, dependencies, detail command, dan download JSON. Klik
referensi baris pada temuan untuk menuju kode asli. Rentang baris SQL menunjuk
statement asal; rentang Bash menunjuk command atau blok asal, bukan posisi
kolom AST yang diperkirakan. Hasil lama disembunyikan ketika input berubah.

Implementasi terpisah:

- `script_analyzer.py`: fungsi `analyze_script(source, dialect="hive", input_type="auto")`,
  tanpa import Streamlit. Menghasilkan dictionary yang dapat diserialisasi JSON.
- `explanation_ui.py`: input, presentasi temuan, Graphviz, dan navigasi baris.
- `operation_dictionary.json`: deskripsi bahasa Indonesia dan kategori efek operasi.
  Tambahkan key command dengan `description`, `effect`, dan opsional `paths`
  (`source`, `target`, `transfer`) untuk command sederhana dengan argumen path.
  Normalisasi `hadoop fs` memakai key `hdfs dfs`. Command dengan aturan argumen
  khusus tetap membutuhkan penanganan parser; kamus tidak menebak semantik syntax baru.

SQL memakai [AST SQLGlot](https://sqlglot.com/) dan resolusi scope untuk lineage
tabel (termasuk CTE, subquery, UNION, dan referensi baca ke target sendiri).
Impala dianalisis dengan grammar Hive pada parser utama. SQLFluff menjadi fallback
sintaks/referensi dengan **raw templater**, tanpa menjalankan Jinja atau macro.
Fallback tidak mengklaim peran source/target yang belum terverifikasi. SQLLineage
tidak menjadi dependency MVP karena lineage tabel sudah diturunkan dari AST yang
sama dengan deteksi efek operasi.

Bash memakai [Tree-sitter](https://tree-sitter.github.io/py-tree-sitter/).
Ekstraksi SQL mencakup `-e`, `-q`, `--execute=`, `--query=`, serta heredoc langsung
ke Hive, Beeline, Impala Shell, dan Spark SQL. Kutip tunggal dan heredoc berquoted
tidak diinterpolasi sebagai variabel shell. Assignment literal dan interpolasi
sederhana didukung; parameter `$1`, environment yang tidak tersedia, substitusi
command, ekspansi kompleks, atau nilai multiline yang diinterpolasi tetap ditandai
**Tidak dapat dipastikan**. Assignment di cabang/loop tidak dianggap pasti berlaku
setelah blok selesai. File `-f`, script lain, dan aplikasi `spark-submit` dicatat
sebagai dependency; tidak dibuka otomatis.

Analisis menerangkan **maksud kode, bukan keberhasilan eksekusi**. Cabang, loop,
fungsi, pipeline, dynamic SQL, command yang belum dikenal, dan syntax yang gagal
diparse diberi catatan ketidakpastian. Garis putus-putus pada grafik menunjukkan
nilai atau jalur eksekusi belum pasti. File wildcard tidak diekspansi, filesystem
tidak diperiksa, efek UDF/script eksternal tidak diasumsikan, dan fungsi shell
tidak dievaluasi. Grafik adalah lineage tingkat statement, bukan rencana eksekusi
engine atau lineage per kolom. `LOCATION` adalah lokasi objek, bukan otomatis
klaim perpindahan data.

Tidak ada SQL, shell, SSH, atau Spark yang dijalankan. Tidak ada pengiriman kode
ke AI/layanan eksternal. Seluruh analisis berjalan di proses aplikasi; untuk
pemrosesan sepenuhnya di komputer sendiri jalankan Streamlit secara lokal.

Test analyzer dan integrasi UI:

```bash
python -m pytest tests/test_script_analyzer.py tests/test_explanation_ui.py -q
```

## Jalankan lokal

Pastikan Python 3.10+ telah terpasang.

```bash
pip install -r requirements.txt
streamlit run app.py
```

Browser akan membuka `http://localhost:8501`.

## Deploy Streamlit Community Cloud

1. Upload semua file/folder (`app.py`, `formatter.py`, `masking.py`, `requirements.txt`, `.streamlit/config.toml`) ke sebuah repository GitHub.
2. Di https://share.streamlit.io buka **Create app** → **Deploy a public app from GitHub**.
3. Pilih repo, branch, dan `app.py` sebagai entry point, lalu tekan **Deploy**.
4. Untuk data internal perusahaan, **jangan deploy publik**; pakai server internal atau penerapan privat sesuai kebijakan keamanan organisasi.

## Contoh input → output

Input:

```text
PERIODE varchar(100)
SALDO decimal(18,2)
TGL date
```

Output STG:

```sql
PERIODE STRING,
SALDO STRING,
TGL STRING
```

Output TXF:

```sql
CAST(TRIM(PERIODE) AS VARCHAR(100)) AS PERIODE,
CAST(TRIM(SALDO) AS DECIMAL(18,2)) AS SALDO,
CAST(TRIM(TGL) AS DATE) AS TGL
```

Output SRI:

```sql
PERIODE VARCHAR(100),
SALDO DECIMAL(18,2),
TGL DATE
```

Untuk reverse SQL, paste misalnya output Hive berikut di tab **Reverse SQL Hive**:

```text
+----------+---------------+---------+
| col_name | data_type     | comment |
+----------+---------------+---------+
| PERIODE  | varchar(100)  | bulan   |
| SALDO    | decimal(18,2) |         |
+----------+---------------+---------+
```

Aplikasi menampilkan ulang STG, TXF, dan SRI yang rapi dan bisa langsung disalin.

Hasil `SHOW CREATE VIEW` yang tercopy sebagai tabel `createtab_stmt` juga bisa dipaste. Kolom sumber dan alias tetap dibedakan saat TXF disusun ulang.

## Keamanan dan keterbatasan

Kode tidak mengirim input ke layanan AI atau database. Namun bila aplikasi di-host di internet, input diproses di server hosting. Jangan paste schema/data perusahaan yang sensitif ke instance cloud publik tanpa izin.

Format SQL ditujukan untuk Hive/Impala dan mungkin perlu penyesuaian untuk dialek lain. Input dari Excel dapat ditempel sebagai teks/tab. Untuk tipe kompleks `ARRAY<...>` dan `STRUCT<...>` perlu format manual.

## Test

```bash
pip install pytest
pytest -q
```
