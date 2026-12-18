import csv
import io
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

from validation import EMAIL_PATTERN


def normalize_roster_rows(rows):
    members_by_email = {}
    names_by_key = {}
    for name, email in rows:
        clean_name = " ".join(str(name).split())[:80]
        clean_email = str(email).strip().lower()
        if not clean_name or not EMAIL_PATTERN.fullmatch(clean_email):
            continue
        previous = members_by_email.get(clean_email)
        members_by_email[clean_email] = {
            "name": clean_name,
            "email": clean_email,
            "points": None,
        }
        if previous and previous["name"] != clean_name:
            raise ValueError("Một email trong danh sách đang gắn với nhiều tên khác nhau.")
        name_key = clean_name.casefold()
        previous_email = names_by_key.get(name_key)
        if previous_email and previous_email != clean_email:
            raise ValueError("Mỗi thành viên cần có tên riêng biệt để gán đúng công việc.")
        names_by_key[name_key] = clean_email
    return list(members_by_email.values())


def parse_xlsx_roster(file_bytes):
    namespace = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as archive:
            shared_strings = []
            if "xl/sharedStrings.xml" in archive.namelist():
                root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
                for item in root.findall("a:si", namespace):
                    shared_strings.append("".join(
                        text.text or "" for text in item.findall(".//a:t", namespace)
                    ))
            sheet_names = sorted(
                name for name in archive.namelist()
                if re.fullmatch(r"xl/worksheets/sheet[0-9]+\.xml", name)
            )
            if not sheet_names:
                raise ValueError("Tệp Excel không có trang tính.")
            root = ET.fromstring(archive.read(sheet_names[0]))
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError) as error:
        raise ValueError("Không đọc được tệp .xlsx.") from error

    rows = []
    for row in root.findall(".//a:sheetData/a:row", namespace):
        values = {}
        for cell in row.findall("a:c", namespace):
            reference = cell.get("r", "")
            column = re.match(r"[A-Z]+", reference)
            if not column:
                continue
            value_node = cell.find("a:v", namespace)
            value = value_node.text if value_node is not None else ""
            if cell.get("t") == "s" and value.isdecimal():
                value = shared_strings[int(value)]
            elif cell.get("t") == "inlineStr":
                value = "".join(text.text or "" for text in cell.findall(".//a:t", namespace))
            values[column.group(0)] = value
        if values:
            rows.append(values)
    if len(rows) < 2:
        raise ValueError("Bảng Excel cần có dòng tiêu đề và ít nhất một thành viên.")
    return rows


def column_index_from_reference(reference):
    letters = re.match(r"[A-Z]+", reference or "")
    if not letters:
        return None
    result = 0
    for character in letters.group(0):
        result = result * 26 + ord(character) - ord("A") + 1
    return result - 1


def roster_header_type(value):
    normalized = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", value))
    normalized = "".join(
        character for character in normalized
        if not unicodedata.combining(character)
    ).casefold().replace("đ", "d")
    key = "".join(character for character in normalized if character.isalnum())
    name_headers = (
        "name",
        "fullname",
        "studentname",
        "hovaten",
        "hovatenhocsinh",
        "hoten",
        "hotenhocsinh",
        "hotensinhvien",
        "tenthanhvien",
        "ten",
        "tensinhvien",
        "tenhocsinh",
        "hotennguoinop",
    )
    email_headers = (
        "email",
        "gmail",
        "emailaddress",
        "gmailaddress",
        "diachiemail",
        "diachigmail",
        "diachinguoinop",
        "emailnguoinop",
        "gmailnguoinop",
    )
    if key in name_headers:
        return "name"
    if key in email_headers:
        return "email"
    return None


def roster_from_xlsx(file_bytes):
    rows = parse_xlsx_roster(file_bytes)
    header_row_index = None
    name_column = None
    email_column = None
    for row_index, row in enumerate(rows[:10]):
        candidate_name_column = None
        candidate_email_column = None
        for column, value in row.items():
            header_type = roster_header_type(value)
            if header_type == "name":
                candidate_name_column = column
            elif header_type == "email":
                candidate_email_column = column
        if candidate_name_column and candidate_email_column:
            header_row_index = row_index
            name_column = candidate_name_column
            email_column = candidate_email_column
            break
    if header_row_index is None or not name_column or not email_column:
        raise ValueError(
            "Không tìm thấy hàng tiêu đề Tên/Họ tên và Email/Gmail trong 10 dòng đầu của trang tính đầu tiên."
        )
    raw_members = [
        (row.get(name_column, ""), row.get(email_column, ""))
        for row in rows[header_row_index + 1:]
    ]
    return normalize_roster_rows(raw_members)


def roster_from_csv(file_bytes):
    try:
        try:
            text = file_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = file_bytes.decode("cp1258")
        sample = text[:8192]
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
        except csv.Error:
            delimiter = max((",", ";", "\t"), key=sample.count)
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except (UnicodeDecodeError, csv.Error) as error:
        raise ValueError("Không đọc được CSV. Hãy lưu tệp ở dạng UTF-8 và dùng dấu phẩy, chấm phẩy hoặc tab để ngăn cột.") from error
    header_row_index = None
    name_index = None
    email_index = None
    for row_index, row in enumerate(rows[:10]):
        candidate_name_index = None
        candidate_email_index = None
        for index, value in enumerate(row):
            header_type = roster_header_type(value)
            if header_type == "name":
                candidate_name_index = index
            elif header_type == "email":
                candidate_email_index = index
        if candidate_name_index is not None and candidate_email_index is not None:
            header_row_index = row_index
            name_index = candidate_name_index
            email_index = candidate_email_index
            break
    if header_row_index is None or name_index is None or email_index is None:
        raise ValueError(
            "Không tìm thấy hàng tiêu đề Tên/Họ tên và Email/Gmail trong 10 dòng đầu của CSV."
        )
    raw_members = [
        (
            row[name_index] if name_index < len(row) else "",
            row[email_index] if email_index < len(row) else "",
        )
        for row in rows[header_row_index + 1:]
    ]
    return normalize_roster_rows(raw_members)


def roster_from_docx(file_bytes):
    namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError) as error:
        raise ValueError("Không đọc được tệp .docx.") from error

    rows = []
    for row in root.findall(".//w:tbl/w:tr", namespace):
        cells = []
        for cell in row.findall("w:tc", namespace):
            cells.append(" ".join(
                text.text or "" for text in cell.findall(".//w:t", namespace)
            ).strip())
        if cells:
            rows.append(cells)
    for header_row_index, header_row in enumerate(rows[:10]):
        name_index = None
        email_index = None
        for index, value in enumerate(header_row):
            header_type = roster_header_type(value)
            if header_type == "name":
                name_index = index
            elif header_type == "email":
                email_index = index
        if name_index is not None and email_index is not None:
            raw_members = [
                (
                    row[name_index] if name_index < len(row) else "",
                    row[email_index] if email_index < len(row) else "",
                )
                for row in rows[header_row_index + 1:]
            ]
            members = normalize_roster_rows(raw_members)
            if members:
                return members

    body = root.find(".//w:body", namespace)
    paragraph_rows = []
    if body is not None:
        for paragraph in body.findall("w:p", namespace):
            parts = []
            for node in paragraph.iter():
                if node.tag == "{%s}t" % namespace["w"]:
                    parts.append(node.text or "")
                elif node.tag == "{%s}tab" % namespace["w"]:
                    parts.append("\t")
            text = "".join(parts).strip()
            if text:
                paragraph_rows.append(text.split("\t"))
    for header_row_index, header_row in enumerate(paragraph_rows[:10]):
        name_index = None
        email_index = None
        for index, value in enumerate(header_row):
            header_type = roster_header_type(value)
            if header_type == "name":
                name_index = index
            elif header_type == "email":
                email_index = index
        if name_index is not None and email_index is not None:
            return normalize_roster_rows(
                (
                    row[name_index] if name_index < len(row) else "",
                    row[email_index] if email_index < len(row) else "",
                )
                for row in paragraph_rows[header_row_index + 1:]
            )

    raise ValueError(
        "Không tìm thấy danh sách trong tệp Word. Hãy dùng .docx với bảng có cột "
        "Tên/Họ tên và Email/Gmail, hoặc các dòng văn bản phân tách bằng phím Tab."
    )

