"""Unit tests for scraper.parsers.product_merge (names, manufacturers and pack sizes
from real spellings in the 2026-12-04 PriceFull files)."""

from __future__ import annotations

from decimal import Decimal
from itertools import permutations

from scraper.parsers.product_merge import (
    ALT_NAMES_MAX,
    ALT_NAMES_SEPARATOR,
    ProductRow,
    better_manufacturer,
    better_name,
    clean_cut_name,
    merge_alt_names,
    merge_product,
    merge_size,
    name_sizes,
)

G = "גרם"
KG = "קילוגרם"
L = "ליטר"
U = "יחידות"


def row(
    name: str | None,
    qty: str | None = None,
    unit: str | None = None,
    *,
    manufacturer: str | None = None,
    item_type: int = 1,
    weighted: bool = False,
) -> ProductRow:
    return ProductRow(
        item_type,
        None,
        name,
        manufacturer,
        Decimal(qty) if qty is not None else None,
        unit,
        weighted,
    )


def load(*records: ProductRow) -> ProductRow:
    stored = None
    for rec in records:
        stored = merge_product(stored, rec)
    assert stored is not None
    return stored


# ---------------------------------------------------------------- names


def test_cut_name_takes_a_spelling_that_keeps_its_words() -> None:
    assert better_name("פסטה מסולסלים אסם 50", "פסטה מסולסלים 500גרם אסם")
    assert better_name('אורז תאילנדי 1 ק"ג ס', 'אורז תאילנדי סוגת 1 ק"ג')
    # The flavour marker may go when the flavour stays.
    assert better_name("דוריטוס בטעם חמוץ חר", "דוריטוס חמוץ חריף 70 גרם")
    # A cut multi-pack word fits a spelling that writes the pack.
    assert better_name("טונה סטארקיסט רביעיו", "טונה סטארקיסט במים4*160ג")


def test_a_spelling_that_drops_a_word_is_refused() -> None:
    # "מרה" and "בשמן" would be lost (and the flavour differs).
    assert not better_name("טונה ריו מרה בשמן זי", "טונה ריו שמן זית לימ65*3")
    assert not better_name("שוקולד מילקה עם עוגי", "שוקולד מילקה אוראו 100 ג")
    # A cut word of three letters or more must start a word of the new spelling.
    assert not better_name("ציטוס קראנצ שמנת בצל", "ציטוס קראנצ בטעם שמנת")
    # A cut number must start a number of the new spelling.
    assert not better_name("דוריטוס בטעם גריל 18", "דוריטוס בטעם גריל 70 גרם")


def test_only_cut_names_change() -> None:
    assert not better_name("במבה 80 גרם", "במבה 80 גרם אסם")
    assert not better_name("גבינה צהובה 28%", "גבינה צהובה 28% 200 גרם")
    # Shorter, equal or overlong spellings never replace a name.
    assert not better_name("פסטה מסולסלים אסם 50", "פסטה מסולסלים אסם")
    assert not better_name("פסטה מסולסלים אסם 50", "פסטה מסולסלים 500 גרם אסם " + "א" * 70)
    # A 19-character name was cut on a space: every word must stay.
    assert better_name("סופר טופו טמאגו 230", "סופר טופו טמאגו 230 גרם")
    assert not better_name("חלב תנובה 3% שומן 1", "חלב בקרטון 3% שומן 1 ל")


def test_placeholder_name_takes_any_real_name() -> None:
    assert better_name("--", "ביסלי גריל")
    assert better_name(None, "ביסלי גריל")
    assert not better_name("ביסלי גריל", "--")


def test_new_spelling_whose_size_contradicts_the_pack_is_refused() -> None:
    sizes = ((Decimal("485"), G),)
    assert not better_name("עגבניות קוביות485 ג'", "עגבניות קוביות מרוסקות 800 גרם", sizes=sizes)
    assert better_name(
        "פסטה מסולסלים אסם 50", "פסטה מסולסלים 500גרם אסם", sizes=((Decimal(500), G),)
    )


def test_name_upgrade_is_global_barcodes_only_and_monotone() -> None:
    cut = row("דוריטוס בטעם חמוץ חר", "70", G)
    full = row("דוריטוס חמוץ חריף 70 גרם", "70", G)
    assert load(cut, full).name_he == "דוריטוס חמוץ חריף 70 גרם"
    assert load(full, cut).name_he == "דוריטוס חמוץ חריף 70 גרם"
    assert load(cut, full, cut, full) == load(cut, full)
    internal = row("עגבניות שרי מגש 25 ג", item_type=0)
    assert load(internal, row("עגבניות שרי מגש 250 גרם", item_type=0)).name_he == (
        "עגבניות שרי מגש 25 ג"
    )


def test_any_load_order_settles_and_a_second_pass_writes_nothing() -> None:
    spellings = [
        row("טונה סטארקיסט רביעיו", "448", G, manufacturer="סטארקיסט"),
        row("טונה סטארקיסט בשמן4*160ג", "640", G),
        row("טונה סטארקיסט בשמן 640 גרם", "1", U),
        row("טונה סטארקיסט רביעיו", "1", KG),
    ]
    for order in permutations(spellings):
        settled = load(*order)
        assert load(settled, *order) == settled


# ---------------------------------------------------------------- manufacturers


def test_manufacturer_cut_and_stray_separators() -> None:
    assert better_manufacturer('א.ב. אברהם ביטון בע"', 'א.ב. אברהם ביטון בע"מ')
    assert better_manufacturer(None, "תנובה")
    assert better_manufacturer("קאלוו קונסרבס ס.ל.יו. ,", "קאלוו קונסרבס ס.ל.יו.")
    # A complete value is not replaced by another chain's longer one.
    assert not better_manufacturer("עלית", "שטראוס פריטו ליי")
    assert not better_manufacturer('מיה תעשיות מזון בע"מ', "מיה תעשיות מזון מ.ת.מ. ב")
    # Adding only a separator is not an improvement (it would flip back).
    assert not better_manufacturer("אלטיה קורפ, הלסינקי", "אלטיה קורפ, הלסינקי,")


# ---------------------------------------------------------------- pack sizes


def test_name_sizes() -> None:
    assert name_sizes('סוכר חום שקית 1 ק"ג') == ([(Decimal(1), KG)], False)
    assert name_sizes("ביצי חופש 12יח L") == ([(Decimal(12), U)], False)
    assert name_sizes("ביצי חופש 12 L") == ([], False)
    assert name_sizes("טונה סטארקיסט בשמן4*160ג") == ([], True)
    assert name_sizes("שמן זית למאור 1ליטר בד''ץ") == ([(Decimal(1), L)], False)
    assert name_sizes("2 לחמניות") == ([], False)
    # A one-letter unit at the end of a cut name may be the start of a word.
    assert name_sizes("נייר טואלט תלתי 24 ג") == ([], False)


def test_size_that_contradicts_the_name_takes_the_named_size() -> None:
    # Rami Levy: 1 ליטר of brown sugar; Mahsani: 1 קילוגרם of 70 g tomato paste.
    assert merge_size((Decimal(1), L), (Decimal(1), L), name='סוכר חום שקית 1 ק"ג') == (
        Decimal(1),
        KG,
    )
    assert merge_size((Decimal(1), KG), (Decimal(1), KG), name="רסק עגבניות 70 גרם") == (
        Decimal(70),
        G,
    )
    # A size that agrees with the name stays, in its own unit.
    assert merge_size((Decimal(1000), G), (Decimal(1), L), name='סוכר חום שקית 1 ק"ג') == (
        Decimal(1000),
        G,
    )
    # Mahsani: 100 מיליליטר for a 1 ליטר bottle, while another chain says 1 ליטר.
    assert merge_size(
        (Decimal(100), "מיליליטר"), (Decimal(1), L), name="שמן זית למאור 1ליטר בד''ץ"
    ) == (Decimal(1), L)


def test_another_chains_name_only_replaces_a_placeholder_size() -> None:
    # Victory "ביצי חופש 12 L" as 1 קילוגרם; Shufersal spells "12יח".
    eggs = merge_size(
        (Decimal(1), KG),
        (Decimal(1), U),
        name="ביצי חופש 12 L",
        incoming_name="ביצי חופש 12יח L",
    )
    assert eggs == (Decimal(12), U)
    # A real stored size is not flipped by another chain's printed weight.
    assert merge_size(
        (Decimal(290), "מיליליטר"),
        (Decimal(360), G),
        name="רוטב טריאקי אסם 290",
        incoming_name="רוטב טריאקי 360 גרם",
    ) == (Decimal(290), "מיליליטר")


def test_self_consistent_multi_pack_grows_a_wrong_size() -> None:
    # 8004030344938: Rami Levy 168 גרם; Shufersal "3*80ג" and Victory "שלישיות 80 גרם"
    # with Quantity 240 גרם. Mahsani's name, the stored one, states no size.
    rami = row("ריו מרה טונה בשמן זי", "168", G)
    mahsani = row("טונה ריו מרה בשמן זית", "240", G)
    shufersal = row("טונה בשמן זית3*80ג", "240", G)
    victory = row("ריו מארה טונה בשמן זית שלישיות 80 גרם", "240", G)
    for order in permutations([rami, mahsani, shufersal, victory]):
        settled = load(*order)
        assert (settled.unit_qty, settled.unit_type) == (Decimal(240), G), order
        assert load(settled, *order) == settled
    # Without a self-consistent record the stored size stays.
    assert load(row("טונה ריו מרה בשמן זית", "168", G), row("טונה ריו", "240", G)).unit_qty == 168


def test_self_consistent_growth_refusals() -> None:
    stored = (Decimal(168), G)
    # The record's name must agree with its own Quantity (Starkist "4*160ג" is 448 גרם).
    assert (
        merge_size(stored, (Decimal(448), G), name="טונה", incoming_name="טונה סטארקיסט בשמן4*160ג")
        == stored
    )
    # Never shrinks.
    assert merge_size(
        (Decimal(240), G), (Decimal(168), G), name="טונה", incoming_name="טונה 168 גרם"
    ) == (Decimal(240), G)
    # The product name carries the stored number, whole or cut.
    assert merge_size(
        (Decimal(290), G), (Decimal(360), G), name="רוטב אסם 290", incoming_name="רוטב 360 גרם"
    ) == (Decimal(290), G)
    assert merge_size(
        (Decimal(160), G),
        (Decimal(170), G),
        name="טונה במים פילטונה 16",
        incoming_name="טונה במים 170 גרם",
    ) == (Decimal(160), G)
    # Another dimension, or a placeholder result, is never taken.
    assert merge_size(
        (Decimal(290), "מיליליטר"), (Decimal(360), G), name="רוטב", incoming_name="רוטב 360 גרם"
    ) == (Decimal(290), "מיליליטר")
    assert merge_size(
        (Decimal(500), G), (Decimal(1), KG), name="סוכר", incoming_name='סוכר 1 ק"ג'
    ) == (Decimal(500), G)


def test_two_chains_with_conflicting_self_consistent_sizes_do_not_flap() -> None:
    a = row("פלפל לבן טחון 100 גרם", "100", G)
    b = row("פלפל לבן טחון 120 גרם", "120", G)
    stored = load(row("תבלין פלפל לבן טחון", "100", G), a, b)
    for _ in range(3):
        assert load(stored, a, b, a) == stored


def test_placeholder_size_takes_a_measured_one() -> None:
    # Yohananof publishes a 3 x 65 g tuna pack as 1 יחידות; the other chains say 195 גרם.
    tuna = load(row("טונה ריו מרה בשמן זי", "1", U), row("טונה ריו מרה בשמן זי", "195", G))
    assert (tuna.unit_qty, tuna.unit_type) == (Decimal(195), G)
    again = load(tuna, row("טונה ריו מרה בשמן זי", "1", U))
    assert (again.unit_qty, again.unit_type) == (Decimal(195), G)
    # An empty size is filled, as before.
    assert merge_size((None, None), (Decimal(500), G), name="קמח") == (Decimal(500), G)


def test_weighted_products_keep_their_size() -> None:
    assert merge_size(
        (Decimal(1), KG), (Decimal(1), KG), name="עגבניות 500 גרם", is_weighted=True
    ) == (Decimal(1), KG)


def test_internal_codes_only_fill_an_empty_size() -> None:
    # Another store of the chain may use the same internal code for another product.
    stored = row("מוצר כללי", "1", KG, item_type=0)
    assert load(stored, row("מוצר כללי", "250", G, item_type=0)) == stored
    empty = row("מוצר כללי", None, None, item_type=0)
    filled = load(empty, row("מוצר כללי", "250", G, item_type=0))
    assert (filled.unit_qty, filled.unit_type) == (Decimal(250), G)


# ---------------------------------------------------------------- whole words (round 3)


def test_glued_words_count_as_kept() -> None:
    # Letters and digits glued together are two words, as the basket matcher reads
    # them: the brand "ליגורי" and the size "275" are kept in these spellings.
    assert better_name("ליגורי פסטה ניוקי סר", "פסטה ניוקי סרדי500ליגורי")
    assert better_name("סודה למון ליים 275 מ", "סודה נגיעות למון ליים275")
    assert better_name("קוסקוס של אמא 800 גר", "קוסקוס של אמא800 גר מטעמי פאר")


def test_a_spelling_without_the_brand_word_is_refused() -> None:
    assert not better_name("ליגורי פסטה ניוקי סר", "פסטה ניוקי סרדיניה 500 גרם")
    # A word inside a longer word is not kept ("ליגוריה" is not "ליגורי").
    assert not better_name("ליגורי פסטה ניוקי סר", "פסטה ניוקי סרדי ליגוריה")
    assert not better_name("סודה למון ליים 275 מ", "סודה נגיעות למון ליים 2750 מל")


# ---------------------------------------------------------------- cut numbers


def test_cut_number_tail_is_removed_and_the_name_still_counts_as_cut() -> None:
    assert clean_cut_name("גרביי אלגנט לגבר 40-") == "גרביי אלגנט לגבר…"
    assert clean_cut_name("משחת שיניים גורדן 6-") == "משחת שיניים גורדן…"
    assert clean_cut_name("תפוגן סטיק ציפס 8*1.") == "תפוגן סטיק ציפס…"
    assert clean_cut_name("דזיטול מחטא בגדים 1.") == "דזיטול מחטא בגדים…"
    assert clean_cut_name("פילה סלמון קפוא 1-1.") == "פילה סלמון קפוא…"
    assert clean_cut_name("כלי לממתקים גדול (2.") == "כלי לממתקים גדול…"
    # Only names cut at 20 characters, and only a number before the cut.
    assert clean_cut_name("גרבי גרביים 40-46.") == "גרבי גרביים 40-46."
    assert clean_cut_name("פסטה מסולסלים אסם 50") == "פסטה מסולסלים אסם 50"
    assert clean_cut_name("כיריים כפול חשמלי ML") == "כיריים כפול חשמלי ML"
    assert clean_cut_name(None) is None
    # Applying it again changes nothing.
    assert clean_cut_name("גרביי אלגנט לגבר…") == "גרביי אלגנט לגבר…"
    # The cleaned name still takes a fuller spelling that keeps its words.
    assert better_name("דזיטול מחטא בגדים…", "דזיטול מחטא בגדים 1.5 ליטר")
    assert not better_name("דזיטול מחטא בגדים…", "דזיטול מחסל ריחות בכביסה 1.5 ליטר")


def test_cut_decimal_at_other_widths_needs_the_pack_size() -> None:
    # Shufersal cuts at 24, Victory at 40; Yohananof's double space collapses to 19.
    q = Decimal
    assert clean_cut_name("לה קרמריה שוקולד בלגי 1.", q("1.40"), L) == "לה קרמריה שוקולד בלגי…"
    assert (
        clean_cut_name("פרוול נוזל כביסה לבגדים צבעוניים אדום 2.", q("2.5"), L)
        == "פרוול נוזל כביסה לבגדים צבעוניים אדום…"
    )
    assert clean_cut_name("ציפס זיג זג קפוא 1.", q("1500"), G) == "ציפס זיג זג קפוא…"
    assert clean_cut_name("לחם דגנים משפחתי 1.", q("1.10"), KG) == "לחם דגנים משפחתי…"
    # A whole number that is the size, or not a size at all, stays.
    assert clean_cut_name("וודקה רוסקי סטנדרט 700.", q("700"), "מיליליטר") == (
        "וודקה רוסקי סטנדרט 700."
    )
    assert clean_cut_name("צלעות מוכשר מס 2.", q("1"), KG) == "צלעות מוכשר מס 2."
    assert clean_cut_name("סוטז נעמן 28 ס\"מ 3.", q("490"), G) == "סוטז נעמן 28 ס\"מ 3."
    assert clean_cut_name("בליסטקס אינפיוזן כחול 3.") == "בליסטקס אינפיוזן כחול 3."
    # Through the merge: the stored cut name is cleaned, then a fuller spelling wins.
    shufersal = row("לה קרמריה שוקולד בלגי 1.", "1.40", L)
    mahsani = row("לה קרמריה שוקולד בלגי 1.4ליטר", "1.4", L)
    assert load(shufersal).name_he == "לה קרמריה שוקולד בלגי…"
    assert load(shufersal, mahsani).name_he == "לה קרמריה שוקולד בלגי 1.4ליטר"
    settled = load(shufersal, mahsani)
    assert merge_product(settled, shufersal) == settled


def test_stored_cut_number_is_cleaned_on_the_next_load_and_settles() -> None:
    raw = row("מלפפון בחומץ קטן 13-", "560", G)
    assert load(raw).name_he == "מלפפון בחומץ קטן…"
    stored = ProductRow(1, None, "מלפפון בחומץ קטן 13-", None, Decimal(560), G, False)
    cleaned = merge_product(stored, raw)
    assert cleaned.name_he == "מלפפון בחומץ קטן…"
    assert merge_product(cleaned, raw) == cleaned
    full = row("מלפפון בחומץ קטן 13-17 560 גרם", "560", G)
    assert load(raw, full).name_he == "מלפפון בחומץ קטן 13-17 560 גרם"
    assert load(full, raw).name_he == "מלפפון בחומץ קטן 13-17 560 גרם"


# ---------------------------------------------------------------- other spellings


def test_other_chains_spellings_are_kept_for_matching() -> None:
    rami = row("תרכובת מזון לתינוקות", "800", G, manufacturer="נוטרילון")
    shufersal = row("נוטרילון שלב 1 800 גרם", "800", G)
    victory = row("נוטרילון 1- 800 גרם", "800", G)
    settled = load(rami, shufersal, victory)
    assert settled.name_he == "תרכובת מזון לתינוקות"
    assert settled.alt_names == "נוטרילון שלב 1 800 גרם"
    # Every order keeps the words; a second pass writes nothing.
    for order in permutations([rami, shufersal, victory]):
        once = load(*order)
        assert "שלב" in f"{once.name_he}{ALT_NAMES_SEPARATOR}{once.alt_names}"
        assert load(once, *order) == once


def test_cut_spelling_adds_only_its_whole_words() -> None:
    slim = load(
        row("מרבה סלים דליס שוקול", "120", G, manufacturer="Biocentury"),
        row("סלים דליס שוקולד חלב", "120", G),
        row("סלים דליס מצופה שוקולד6י", "120", G),
    )
    assert slim.name_he == "מרבה סלים דליס שוקול"
    # A 20-character spelling may be cut: its last word is kept only when it has 3+
    # letters ("חלב"), and never counts as the new word that admits the spelling.
    assert slim.alt_names == "סלים דליס שוקולד חלב | סלים דליס מצופה שוקולד6י"
    cut = "סלים דליס שוקולד 120"
    assert len(cut) == 20
    assert load(row("מרבה סלים דליס שוקול", "120", G), row(cut, "120", G)).alt_names == (
        "סלים דליס שוקולד"
    )
    # The replaced cut name keeps the word the new name dropped ("בטעם").
    doritos = load(row("דוריטוס בטעם חמוץ חר", "70", G), row("דוריטוס חמוץ חריף 70 גרם", "70", G))
    assert doritos.name_he == "דוריטוס חמוץ חריף 70 גרם"
    assert doritos.alt_names == "דוריטוס בטעם חמוץ"


def test_unrelated_or_other_size_spellings_are_not_kept() -> None:
    # 40144016 is candy at one chain and toilet paper at another.
    assert (
        merge_alt_names(
            None, "סוכריות חמאה 50 גרם ורטר", ("וורטר 24 גליל'(ב-(3",), sizes=((Decimal(50), G),)
        )
        is None
    )
    # A spelling that writes another pack size is another product.
    assert (
        merge_alt_names(
            None, "קולה זירו 1.5 ליטר", ("קולה זירו 2 ליטר",), sizes=((Decimal(1500), "מיליליטר"),)
        )
        is None
    )
    # Yohananof's promotion mark is not a word of the product.
    promo = ("*מבצע* גבינה מותכת לה וואש",)
    assert merge_alt_names(None, "גבינה מותכת לה וואש קירי", promo) is None
    # Internal codes keep no spellings.
    internal = load(row("כרוב לבן", item_type=0), row("כרוב לבן כשר מהדרין", item_type=0))
    assert internal.alt_names is None


def test_alt_names_stay_within_the_limit() -> None:
    name = "חטיף דגנים"
    spellings = tuple(f"חטיף דגנים טעם{i} " + "א" * 40 for i in range(20))
    value = merge_alt_names(None, name, spellings)
    assert value is not None and len(value) <= ALT_NAMES_MAX
    assert merge_alt_names(value, name, spellings) == value


def test_placeholder_row_takes_the_first_record_whole() -> None:
    placeholder = ProductRow(0, 7, None, None, None, None, False)
    cabbage = ProductRow(0, 7, "כרוב לבן", "ביכורי השקמה", Decimal(1), KG, True)
    assert merge_product(placeholder, cabbage) == cabbage
    # A named row keeps its flag.
    named = ProductRow(0, 7, "כרוב", None, None, None, False)
    assert merge_product(named, cabbage).is_weighted is False
