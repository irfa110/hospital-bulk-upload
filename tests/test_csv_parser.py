import pytest

from app.csv_parser import parse_csv


def parse(text):
    return parse_csv(text.encode(), max_rows=20)


def test_reads_rows():
    result = parse('name,address,phone\nCity,"1 Main St, Pune",555\nApollo,2 Hill Rd,\n')

    assert result.errors == []
    assert [(r.number, r.name, r.address, r.phone) for r in result.rows] == [
        (1, "City", "1 Main St, Pune", "555"),
        (2, "Apollo", "2 Hill Rd", None),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "\ufeffname,address\nCity,Main St\n",
        "Name, ADDRESS ,Phone\nCity,Main St\n",
        "address,name\nMain St,City\n",
        "name,address,phone\r\n\r\nCity,Main St,\r\n,,\r\n",
    ],
    ids=["bom", "header case", "column order", "blank lines"],
)
def test_accepts_harmless_variations(text):
    result = parse(text)

    assert result.errors == []
    assert (result.rows[0].name, result.rows[0].address) == ("City", "Main St")
    assert len(result.rows) == 1


@pytest.mark.parametrize(
    "text, message",
    [
        ("", "File is empty"),
        ("name,address,phone\n", "File has no hospital rows"),
        ("name,phone\nCity,1\n", "Missing columns: address"),
        ("name,address,city\nA,B,C\n", "Unknown columns: 'city'"),
        ("name,address,name\nA,B,C\n", "Header has repeated columns"),
        ('name,address\n"City,Main St\n', "Malformed CSV"),
    ],
)
def test_rejects_bad_files(text, message):
    result = parse(text)

    assert result.rows == []
    assert result.errors[0].message.startswith(message)


def test_rejects_other_encodings():
    result = parse_csv("name,address\nCafé,Rd\n".encode("latin-1"), max_rows=20)

    assert result.errors[0].message == "File must be UTF-8 encoded"


def test_reports_every_bad_row():
    result = parse("name,address,phone\n,Rd,1\nA,,\nB,Rd,1,2\nC,Rd,\nc,rd,\n")

    assert [(e.row, e.message) for e in result.errors] == [
        (1, "name cannot be blank"),
        (2, "address cannot be blank"),
        (3, "Too many values, quote any field that contains a comma"),
        (5, "Duplicate of row 4"),
    ]


@pytest.mark.parametrize("count, valid", [(20, True), (21, False)])
def test_row_limit(count, valid):
    rows = "".join(f"H{i},Rd\n" for i in range(count))

    assert (parse("name,address\n" + rows).errors == []) is valid
