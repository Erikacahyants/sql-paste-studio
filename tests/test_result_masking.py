import sys
import re
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from result_masking import mask_result, parse_result, detect_sensitive_columns
from formatter import parse_schema


@pytest.mark.parametrize('separator', ['\t', ',', ';', '|', '||', '|@~'])
def test_auto_delimiters_without_ui_settings(separator):
    header = separator.join(['nama', 'rekening', 'saldo'])
    data = separator.join(['Budi', '00123', '100'])
    assert [column.name for column in parse_schema(header)] == ['nama', 'rekening', 'saldo']
    assert parse_result(header + '\n' + data) == (
        ['nama', 'rekening', 'saldo'], [['Budi', '00123', '100']])


def test_detect_sensitive_headers_in_common_naming_styles():
    headers = ['NO', 'no_rek', 'nomor_kartu', 'accountNumber', 'customer_key',
               'CIF', 'cifname', 'fullName', 'nama_nasabah', 'ADDRESS',
               'alamat_rumah', 'email', 'noHP', 'NIK', 'NPWP', 'customer_id',
               'norekening', 'telp', 'tanggal_lahir']
    assert detect_sensitive_columns(headers) == list(range(len(headers)))


def test_detection_leaves_ordinary_measure_columns_unselected():
    assert detect_sensitive_columns(['saldo', 'nominal', 'amount', 'periode',
                                     'note', 'quantity', 'status']) == []


def test_selected_columns_repeated_values_and_leading_zeroes():
    headers, rows = parse_result('name\taccount\tamount\nBudi\t00123\t100\nBudi\t00456\t200')
    output = mask_result(headers, rows, [0], style='alias')
    masked_headers, masked_rows = parse_result(output)
    alias = masked_rows[0][0]
    assert re.fullmatch(r'[A-Za-z][A-Za-z0-9]{11}', alias)
    assert masked_headers == headers
    assert masked_rows == [[alias, '00123', '100'], [alias, '00456', '200']]
    assert 'Budi' not in output


def test_impala_ascii_and_markdown_tables():
    for raw in ('+------+-----+\n| name | id |\n+------+-----+\n| Budi | 01 |\n+------+-----+',
                '| name | id |\n| --- | --- |\n| Budi | 01 |'):
        assert parse_result(raw) == (['name', 'id'], [['Budi', '01']])


def test_csv_quoted_newlines_and_empty_cells():
    headers, rows = parse_result('name,note,amount\nBudi,"a,b\nc",\nSari,,001')
    assert rows == [['Budi', 'a,b\nc', ''], ['Sari', '', '001']]
    output = mask_result(headers, rows, [0, 1], style='alias')
    masked = parse_result(output)[1]
    assert masked[0][2] == ''
    assert masked[1][1:] == ['', '001']
    aliases = [masked[0][0], masked[0][1], masked[1][0]]
    assert len(set(aliases)) == 3
    assert all(re.fullmatch(r'[A-Za-z][A-Za-z0-9]{11}', alias) for alias in aliases)
    assert not set(aliases) & {cell for row in rows for cell in row}


def test_reject_misaligned_rows_and_missing_headers():
    with pytest.raises(ValueError):
        parse_result('name\tid\nBudi\t01\textra')
    with pytest.raises(ValueError):
        parse_result('name\t\nBudi\t01')


def test_duplicate_headers_and_alias_collision(monkeypatch):
    choices = iter('a' * 12 + 'b' * 12 + 'c' * 12 + 'd' * 12)
    monkeypatch.setattr('result_masking.secrets.choice', lambda alphabet: next(choices))
    headers = ['a' * 12, 'a' * 12]
    rows = [['Budi', 'b' * 12], ['Sari', 'unchanged']]
    assert parse_result(mask_result(headers, rows, [0], style='alias')) == (
        headers, [['c' * 12, 'b' * 12], ['d' * 12, 'unchanged']])
