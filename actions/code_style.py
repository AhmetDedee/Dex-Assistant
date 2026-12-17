"""Formatting rules shared by the online and local inline writers."""
import ast
import io
import tokenize

CODE_INSTRUCTION = (
    "Yalnızca istenen kodu döndür. Yorum satırı, satır sonu yorumu, docstring, "
    "açıklama, Markdown veya kod çiti ekleme. Kod çalıştırma. "
    "Dil belirtilmediyse Python 3 kullan. Basit sorularda doğrudan, kısa ve "
    "anlaşılır öğrenci tarzında yaz. Gereksiz fonksiyon, sınıf, doğrulama veya "
    "boş satır ekleme. Kullanıcı aksini istemedikçe sayi1, sayi2, toplam gibi "
    "Türkçe değişken adları ve kısa Türkçe giriş istemleri kullan. "
    "Python stil örneği aşağıdadır. Sadece biçimini örnek al.\n"
    'sayi1 = float(input("İlk sayıyı giriniz: "))\n'
    'sayi2 = float(input("İkinci sayıyı giriniz: "))\n'
    'toplam = sayi1 + sayi2\n'
    'print(toplam)'
)


def code_only(source: str) -> str:
    """Preserve string literals and original spacing, including f-string expressions."""
    source = source.strip()
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        # Other languages may require #include, #define, etc.
        return source

    lines = source.split("\n")
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            row, column = token.start
            lines[row - 1] = lines[row - 1][:column].rstrip()

    for scope in ast.walk(tree):
        if not isinstance(scope, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if ast.get_docstring(scope) is None:
            continue
        doc = scope.body[0]
        first, last = doc.lineno - 1, doc.end_lineno - 1
        # AST offsets count UTF-8 bytes, unlike tokenize's character offsets.
        prefix = lines[first].encode()[:doc.col_offset].decode()
        suffix = lines[last].encode()[doc.end_col_offset:].decode()
        if suffix.lstrip().startswith(";"):
            suffix = suffix.lstrip()[1:].lstrip()
        elif len(scope.body) == 1 and not isinstance(scope, ast.Module):
            suffix = "pass"
        lines[first] = prefix + suffix
        for index in range(first + 1, last + 1):
            lines[index] = ""

    cleaned = "\n".join(lines)
    # Empty lines that belong to multiline strings aren't NL tokens.
    blanks = {t.start[0] for t in tokenize.generate_tokens(io.StringIO(cleaned).readline)
              if t.type == tokenize.NL and not t.line.strip()}
    result = "\n".join(line for i, line in enumerate(lines, 1) if i not in blanks).strip()
    ast.parse(result)
    return result
