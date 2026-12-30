"""Parse pasted result tables and mask selected cells without storing data."""
import csv
import io
import re
import secrets
import string


NAME_GIVEN = ('Aditya', 'Ayu', 'Bagas', 'Dewi', 'Dimas', 'Fajar', 'Intan', 'Nadia',
              'Raka', 'Rani', 'Rizky', 'Sari', 'Taufik', 'Wulan', 'Yusuf', 'Zahra')
NAME_FAMILY = ('Pratama', 'Lestari', 'Wijaya', 'Saputra', 'Putri', 'Hidayat',
               'Permata', 'Ramadhan', 'Kusuma', 'Nugraha', 'Maharani', 'Santoso')


def detect_sensitive_columns(headers: list[str]) -> list[int]:
    """Suggest columns from header names, without inspecting or storing cell values."""
    keywords = ('nomor', 'number', 'key', 'cif', 'name', 'nama', 'address',
                'alamat', 'email', 'phone', 'telepon', 'telpon', 'telp',
                'mobile', 'rekening', 'norek', 'account', 'acct', 'ktp',
                'npwp', 'passport', 'paspor', 'password', 'passwd',
                'secret', 'token', 'nik', 'tanggal_lahir', 'birth')
    short_words = {'no', 'id', 'hp', 'dob', 'ssn', 'pin'}
    selected = []
    for index, header in enumerate(headers):
        # Split camelCase as well as underscore, spaces, punctuation and digits.
        spaced = re.sub(r'([a-z])([A-Z])', r'\1 \2', header)
        words = set(re.findall(r'[a-z]+', spaced.lower()))
        normalized = re.sub(r'[^a-z0-9]+', '_', header.lower())
        compact_no = re.search(r'(?:^no(?:rek|rekening|kartu|customer|nasabah)|no$)', normalized)
        if words & short_words or any(word in normalized for word in keywords) or compact_no:
            selected.append(index)
    return selected


def parse_result(raw: str, delimiter: str = 'auto') -> tuple[list[str], list[list[str]]]:
    if not raw.strip():
        return [], []
    text = raw.strip('\r\n')
    first = text.splitlines()[0]
    if delimiter == 'auto':
        delimiter = next((sep for sep in ('\t', '|@~', '||', '|', ';', ',') if sep in first), ',')
        if re.fullmatch(r'\s*\+(?:[-+]+)\s*', first):
            delimiter = '|'
    if delimiter in {'|', '||', '|@~'}:
        lines = []
        for line in text.splitlines():
            if re.fullmatch(r'\s*\+(?:[-+]+)\s*', line):
                continue
            cells = line.strip().removeprefix(delimiter).removesuffix(delimiter).split(delimiter)
            if all(re.fullmatch(r'\s*:?-+:?\s*', cell) for cell in cells):
                continue
            lines.append([cell.strip() for cell in cells])
        records = lines
    else:
        try:
            records = list(csv.reader(io.StringIO(text), delimiter=delimiter, strict=True))
        except csv.Error as exc:
            raise ValueError('Format tabel tidak valid. Periksa tanda kutip dan pemisah.') from exc
    if not records:
        return [], []
    headers, *rows = records
    if not headers or any(not name.strip() for name in headers):
        raise ValueError('Baris pertama harus berisi nama setiap kolom.')
    for index, row in enumerate(rows, 2):
        if len(row) != len(headers):
            raise ValueError(f'Baris {index}: ditemukan {len(row)} kolom, seharusnya {len(headers)}. Periksa pemisah atau copy ulang tabel beserta header.')
    return headers, rows


def _natural_value(header: str, value: str, reserved: set[str]) -> str:
    """Make a plausible replacement while keeping numeric width and name-like columns natural."""
    header_words = re.sub(r'([a-z])([A-Z])', r'\1_\2', header)
    normalized = re.sub(r'[^a-z0-9]+', '_', header_words.lower())
    is_name = bool(re.search(r'(?:^|_)(?:nama|name|nasabah|customer)(?:_|$)', normalized))
    if is_name:
        while True:
            replacement = f'{secrets.choice(NAME_GIVEN)} {secrets.choice(NAME_FAMILY)}'
            if replacement not in reserved:
                return replacement

    numeric = re.fullmatch(r'([+-]?)(\d+)([.,]\d+)?', value)
    if numeric:
        sign, whole, fraction = numeric.groups()
        def digits_like(part: str) -> str:
            if len(part) == 1:
                return str(secrets.randbelow(10))
            shuffled = list(part)
            secrets.SystemRandom().shuffle(shuffled)
            # Replace one digit so the result does not retain the source digit multiset.
            shuffled[secrets.randbelow(len(shuffled))] = str(secrets.randbelow(10))
            return ''.join(shuffled)
        replacement = sign + digits_like(whole)
        if fraction:
            replacement += fraction[0] + digits_like(fraction[1:])
        if replacement == value:
            replacement = sign + str((int(whole) + 1) % (10 ** len(whole))).zfill(len(whole))
            if fraction:
                replacement += fraction[0] + digits_like(fraction[1:])
        return replacement

    # Keep the broad text shape (letters, spaces, punctuation) without retaining words.
    letters = [secrets.choice(string.ascii_lowercase) for char in value if char.isalpha()]
    replacement_chars = iter(letters)
    replacement = ''.join(next(replacement_chars) if char.isalpha() else char for char in value)
    if replacement == value:
        replacement = replacement[::-1]
    return replacement


def mask_result(headers: list[str], rows: list[list[str]], selected: list[int], *,
                style: str = 'natural', delimiter: str = '\t') -> str:
    """Return delimited text; repeated values within a column share a replacement."""
    reserved = set(headers) | {cell for row in rows for cell in row}
    mappings: dict[tuple[int, str], str] = {}
    output = io.StringIO(newline='')
    writer = csv.writer(output, delimiter=delimiter, lineterminator='\n')
    writer.writerow(headers)
    for row in rows:
        masked = list(row)
        for column in selected:
            value = row[column]
            if value == '':
                continue
            key = (column, value)
            if key not in mappings:
                while True:
                    alias = (_natural_value(headers[column], value, reserved) if style == 'natural'
                             else secrets.choice(string.ascii_letters) + ''.join(
                                 secrets.choice(string.ascii_letters + string.digits)
                                 for _ in range(11)))
                    if alias not in reserved:
                        break
                mappings[key] = alias
                reserved.add(alias)
            masked[column] = mappings[key]
        writer.writerow(masked)
    return output.getvalue()
