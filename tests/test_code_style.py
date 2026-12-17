from actions.code_style import code_only


def test_sum_example_without_explanations():
    example = """# Kullanıcıdan ilk sayıyı al
sayi1 = float(input("İlk sayı: "))

# İkinci sayı
sayi2 = float(input("İkinci sayı: "))

toplam = sayi1 + sayi2  # Sayıları topla
print(f"Toplam: {toplam}")"""
    assert code_only(example) == """sayi1 = float(input("İlk sayı: "))
sayi2 = float(input("İkinci sayı: "))
toplam = sayi1 + sayi2
print(f"Toplam: {toplam}")"""


def test_strings_and_indentation():
    code = '"""Örnek."""\ndef yaz():\n    """Türkçe\n    açıklama"""\n    print("#1") # not'
    assert code_only(code) == 'def yaz():\n    print("#1")'


def test_multiline_strings():
    code = 'metin = """ilk\n\n# ikinci\nson"""\nprint(metin)'
    assert code_only(code) == code


def test_required_directives_in_other_languages():
    code = "#include <stdio.h>\nint main() { return 0; }"
    assert code_only(code) == code


def test_docstring_only_suite():
    assert code_only('class A:\n    """Tanım"""') == 'class A:\n    pass'
