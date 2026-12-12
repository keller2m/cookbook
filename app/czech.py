"""A small Czech inflection engine for ingredient phrases.

It is intentionally practical rather than a complete grammar.  It produces the
four forms a recipe needs: nominative singular/plural and genitive
singular/plural.  Common irregular nouns and fixed phrases are listed in
OVERRIDES; the rules cover the rest of the catalogue.
"""

INVARIANT = {
    "ks", "g", "kg", "mg", "ml", "l", "dl", "cl", "chilli", "kari",
    "oregano", "pyré", "koření", "zelí",
}

FEM_CONS = {
    "mrkev", "sůl", "petržel", "hrst", "věc", "kost", "broskev", "mrkev",
}

NEUTER_E = {
    "vejce", "kuře", "rajče", "tele", "sele", "house", "kotě", "děvče",
    "zvíře", "prsa", "játra", "stehna",
}

FEM_E = {
    "cibule", "lžíce", "brokolice", "kukuřice", "hořčice", "dýně", "mandle",
    "fazole", "rýže", "čočka",
}

MASC_ANIMATE = {
    "losos", "tuňák", "kapr", "králík", "kohout", "bažant", "křeček",
}


def _f(nom_sg, nom_pl, gen_sg, gen_pl, plural_only=False, ks="gen_sg"):
    return {"nom_sg": nom_sg, "nom_pl": nom_pl, "gen_sg": gen_sg,
            "gen_pl": gen_pl, "plural_only": plural_only, "ks": ks}


OVERRIDES = {
    # Units and irregular nouns that appear constantly.
    "ks": _f("ks", "ks", "ks", "ks"),
    "stroužek": _f("stroužek", "stroužky", "stroužku", "stroužků"),
    "lžíce": _f("lžíce", "lžíce", "lžíce", "lžic"),
    "lžička": _f("lžička", "lžičky", "lžičky", "lžiček"),
    "hrnek": _f("hrnek", "hrnky", "hrnku", "hrnků"),
    "šálek": _f("šálek", "šálky", "šálku", "šálků"),
    "plátek": _f("plátek", "plátky", "plátku", "plátků"),
    "kulička": _f("kulička", "kuličky", "kuličky", "kuliček"),
    "snítka": _f("snítka", "snítky", "snítky", "snítek"),
    "stonek": _f("stonek", "stonky", "stonku", "stonků"),
    "list": _f("list", "listy", "listu", "listů"),
    "špetka": _f("špetka", "špetky", "špetky", "špetek"),
    "hrst": _f("hrst", "hrsti", "hrsti", "hrstí"),
    "svazek": _f("svazek", "svazky", "svazku", "svazků"),
    "balení": _f("balení", "balení", "balení", "balení"),
    "plechovka": _f("plechovka", "plechovky", "plechovky", "plechovek"),
    "konzerva": _f("konzerva", "konzervy", "konzervy", "konzerv"),
    "větvička": _f("větvička", "větvičky", "větvičky", "větviček"),
    "hlava": _f("hlava", "hlavy", "hlavy", "hlav"),
    "kousek": _f("kousek", "kousky", "kousku", "kousků"),
    "šálek": _f("šálek", "šálky", "šálku", "šálků"),
    "pórky": _f("pórek", "pórky", "pórku", "pórků"),
    "žloutek": _f("žloutek", "žloutky", "žloutku", "žloutků", ks="gen_pl"),
    "bílek": _f("bílek", "bílky", "bílku", "bílků", ks="gen_pl"),
    "krutony": _f("krutony", "krutony", "krutonů", "krutonů",
                  plural_only=True),
    # Ingredients.
    "sůl": _f("sůl", "soli", "soli", "solí"),
    "mrkev": _f("mrkev", "mrkve", "mrkve", "mrkví"),
    "petržel": _f("petržel", "petržele", "petržele", "petrželí"),
    "cibule": _f("cibule", "cibule", "cibule", "cibulí"),
    "hořčice": _f("hořčice", "hořčice", "hořčice", "hořčic"),
    "brokolice": _f("brokolice", "brokolice", "brokolice", "brokolic"),
    "kukuřice": _f("kukuřice", "kukuřice", "kukuřice", "kukuřic"),
    "dýně": _f("dýně", "dýně", "dýně", "dýní"),
    "mandle": _f("mandle", "mandle", "mandle", "mandlí"),
    "fazole": _f("fazole", "fazole", "fazole", "fazolí"),
    "rýže": _f("rýže", "rýže", "rýže", "rýží"),
    "čočka": _f("čočka", "čočky", "čočky", "čoček"),
    "vejce": _f("vejce", "vejce", "vejce", "vajec", ks="gen_pl"),
    "kuře": _f("kuře", "kuřata", "kuřete", "kuřat", ks="gen_pl"),
    "rajče": _f("rajče", "rajčata", "rajčete", "rajčat", ks="gen_pl"),
    "mléko": _f("mléko", "mléka", "mléka", "mlék"),
    "máslo": _f("máslo", "másla", "másla", "másel"),
    "jablko": _f("jablko", "jablka", "jablka", "jablek", ks="gen_pl"),
    "ocet": _f("ocet", "octy", "octa", "octů"),
    "chléb": _f("chléb", "chleby", "chleba", "chlebů"),
    "sýr": _f("sýr", "sýry", "sýra", "sýrů"),
    "med": _f("med", "medy", "medu", "medů"),
    "česnek": _f("česnek", "česneky", "česneku", "česneků"),
    "kmín": _f("kmín", "kmíny", "kmínu", "kmínů"),
    "pepř": _f("pepř", "pepře", "pepře", "pepřů"),
    "olej": _f("olej", "oleje", "oleje", "olejů"),
    "zázvor": _f("zázvor", "zázvory", "zázvoru", "zázvorů"),
    "hrách": _f("hrách", "hrachy", "hrachu", "hrachů"),
    "vývar": _f("vývar", "vývary", "vývaru", "vývarů"),
    "kečup": _f("kečup", "kečupy", "kečupu", "kečupů"),
    "bujón": _f("bujón", "bujóny", "bujónu", "bujónů"),
    "koriandr": _f("koriandr", "koriandry", "koriandru", "koriandrů"),
    "tvaroh": _f("tvaroh", "tvarohy", "tvarohu", "tvarohů"),
    "jogurt": _f("jogurt", "jogurty", "jogurtu", "jogurtů"),
    "džem": _f("džem", "džemy", "džemu", "džemů"),
    "čaj": _f("čaj", "čaje", "čaje", "čajů"),
    "salát": _f("salát", "saláty", "salátu", "salátů"),
    "brambora": _f("brambora", "brambory", "brambory", "brambor", ks="gen_pl"),
    "mouka": _f("mouka", "mouky", "mouky", "mouk"),
    "šunka": _f("šunka", "šunky", "šunky", "šunek"),
    "majoránka": _f("majoránka", "majoránky", "majoránky", "majoránek"),
    "ředkvička": _f("ředkvička", "ředkvičky", "ředkvičky", "ředkviček",
                    ks="gen_pl"),
    "borůvka": _f("borůvka", "borůvky", "borůvky", "borůvek", ks="gen_pl"),
    "hruška": _f("hruška", "hrušky", "hrušky", "hrušek", ks="gen_pl"),
    "houba": _f("houba", "houby", "houby", "hub", ks="gen_pl"),
    "cizrna": _f("cizrna", "cizrny", "cizrny", "cizrn"),
    "smetana": _f("smetana", "smetany", "smetany", "smetan"),
    "majonéza": _f("majonéza", "majonézy", "majonézy", "majonéz"),
    "čokoláda": _f("čokoláda", "čokolády", "čokolády", "čokolád"),
    "bageta": _f("bageta", "bagety", "bagety", "baget", ks="gen_pl"),
    "rohlík": _f("rohlík", "rohlíky", "rohlíku", "rohlíků", ks="gen_pl"),
    "banán": _f("banán", "banány", "banánu", "banánů", ks="gen_pl"),
    "citron": _f("citron", "citrony", "citronu", "citronů", ks="gen_pl"),
    "pomeranč": _f("pomeranč", "pomeranče", "pomeranče", "pomerančů",
                   ks="gen_pl"),
    "dýně": _f("dýně", "dýně", "dýně", "dýní", ks="gen_pl"),
    "klobása": _f("klobása", "klobásy", "klobásy", "klobás", ks="gen_pl"),
    "cuketa": _f("cuketa", "cukety", "cukety", "cuket", ks="gen_pl"),
    "limeta": _f("limeta", "limety", "limety", "limet", ks="gen_pl"),
    "tortilla": _f("tortilla", "tortilly", "tortilly", "tortill",
                   ks="gen_pl"),
    "paprika": _f("paprika", "papriky", "papriky", "paprik", ks="gen_pl"),
    "okurka": _f("okurka", "okurky", "okurky", "okurek", ks="gen_pl"),
    "jahoda": _f("jahoda", "jahody", "jahody", "jahod", ks="gen_pl"),
    "avokádo": _f("avokádo", "avokáda", "avokáda", "avokád", ks="gen_pl"),
    "pivo": _f("pivo", "piva", "piva", "piv"),
    "víno": _f("víno", "vína", "vína", "vín"),
    "těsto": _f("těsto", "těsta", "těsta", "těst"),
    # Plural products.
    "těstoviny": _f("těstovina", "těstoviny", "těstoviny", "těstovin", True),
    "ovesné vločky": _f("ovesná vločka", "ovesné vločky", "ovesné vločky",
                        "ovesných vloček", True),
    "rozinky": _f("rozinka", "rozinky", "rozinky", "rozinek", True),
    "krevety": _f("kreveta", "krevety", "krevety", "krevet", True),
    "játra": _f("játro", "játra", "játra", "jater", True),
    "prsa": _f("prso", "prsa", "prsa", "prsou", True),
    "stehna": _f("stehno", "stehna", "stehna", "stehen", True),
    "fazolky": _f("fazolka", "fazolky", "fazolky", "fazolek", True),
    "krájená rajčata": _f("krájené rajče", "krájená rajčata", "krájeného rajčete",
                          "krájených rajčat", True),
    "pasírovaná rajčata": _f("pasírované rajče", "pasírovaná rajčata",
                             "pasírovaného rajčete", "pasírovaných rajčat", True),
    "lesní plody": _f("lesní plod", "lesní plody", "lesního plodu",
                      "lesních plodů", True),
    "mražené lesní plody": _f("mražený lesní plod", "mražené lesní plody",
                              "mraženého lesního plodu", "mražených lesních plodů",
                              True),
    # Adjective nouns (meat).
    "hovězí": _f("hovězí", "hovězí", "hovězího", "hovězích"),
    "vepřové": _f("vepřové", "vepřová", "vepřového", "vepřových"),
    "jehněčí": _f("jehněčí", "jehněčí", "jehněčího", "jehněčích"),
    "kapr": _f("kapr", "kapři", "kapra", "kaprů"),
    "losos": _f("losos", "lososi", "lososa", "lososů"),
    "tuňák": _f("tuňák", "tuňáci", "tuňáka", "tuňáků"),
    "oříšek": _f("oříšek", "oříšky", "oříšku", "oříšků"),
}


def _category(qty):
    if qty is None:
        return "nom_sg"
    value = float(qty)
    if abs(value - round(value)) > 1e-9:
        return "gen_sg"
    number = int(round(value))
    if number == 1:
        return "nom_sg"
    last = number % 10
    teen = number % 100
    if last in (2, 3, 4) and not (12 <= teen <= 14):
        return "nom_pl"
    return "gen_pl"


def _adjective_forms(word):
    """Return (stem, soft) for a Czech adjective."""
    low = word.lower()
    if low.endswith("í"):
        return word[:-1], True
    if low.endswith(("ý", "á", "é")):
        return word[:-1], False
    return None, None


def _inflect_adjective(word, case, number, gender):
    stem, soft = _adjective_forms(word)
    if stem is None:
        return word
    if soft:
        if case == "gen" and number == "sg" and gender in ("m", "n"):
            return stem + "ího"
        if case == "gen" and number == "sg":
            return stem + "í"
        if case == "gen":
            return stem + "ích"
        return stem + "í"
    if case == "gen" and number == "sg" and gender in ("m", "n"):
        return stem + "ého"
    if case == "gen" and number == "sg":
        return stem + "é"
    if case == "gen":
        return stem + "ých"
    if case == "nom" and number == "sg":
        if gender == "m":
            return stem + "ý"
        if gender == "f":
            return stem + "á"
        return stem + "é"
    # nominative plural
    if gender == "m" and word.lower().endswith("ý") and word in MASC_ANIMATE:
        return stem + "í"
    if gender == "n":
        return stem + "á"
    return stem + "é"


def _guess_gender(head):
    low = head.lower()
    if low in NEUTER_E:
        return "n"
    if low in FEM_E or low in FEM_CONS:
        return "f"
    if low.endswith("a"):
        return "f"
    if low.endswith(("o", "í", "é")):
        return "n"
    if low.endswith("e"):
        return "f"
    if low.endswith(("ost",)):
        return "f"
    return "m"


def _noun_forms(head):
    low = head.lower()
    if low in OVERRIDES:
        return OVERRIDES[low]
    if low in INVARIANT:
        return _f(head, head, head, head)

    gender = _guess_gender(head)

    # Feminine in -a.
    if low.endswith("a"):
        stem = head[:-1]
        nom_pl = stem + "y"
        if low.endswith("ka"):
            gen_pl = stem[:-1] + "ek"
        elif low.endswith(("ha", "cha", "ga")):
            gen_pl = stem[:-1] + ("h" if low.endswith("ha") else
                                 ("ch" if low.endswith("cha") else "h"))
        else:
            gen_pl = stem
        return _f(head, nom_pl, nom_pl, gen_pl)

    # Soft feminine in -e.
    if gender == "f" and low.endswith("e"):
        stem = head[:-1]
        if low.endswith(("ice", "íce")):
            gen_pl = stem[:-1] + "c"
        else:
            gen_pl = stem + "í"
        return _f(head, head, head, gen_pl)

    # Neuter in -e.
    if gender == "n" and low.endswith("e"):
        return _f(head, head, head, head)

    # Neuter in -o.
    if low.endswith("o"):
        stem = head[:-1]
        nom_pl = stem + "a"
        gen_pl = stem
        if low.endswith("ko"):
            gen_pl = stem + "ek"
        if low.endswith("lo"):
            gen_pl = stem + "el"
        return _f(head, nom_pl, nom_pl, gen_pl)

    # Neuter nouns in -í/-é are invariant (droždí, koření, pyré).
    if gender == "n" and low.endswith(("í", "é")):
        return _f(head, head, head, head)

    # Feminine consonant stems.
    if gender == "f":
        if low.endswith("ev"):
            nom_pl = head[:-2] + "ve"
            return _f(head, nom_pl, nom_pl, head[:-1] + "í")
        return _f(head, head + "i", head + "i", head + "í")

    # Masculine in -ek with a movable e (pórek, žloutek, hřebíček).
    if low.endswith("ek"):
        stem = head[:-2]
        return _f(head, stem + "ky", stem + "ku", stem + "ků")

    # Masculine.
    soft = low.endswith(("č", "š", "ž", "ř", "c", "j", "ď", "ť", "ň"))
    animate = low in MASC_ANIMATE
    if animate:
        stem = head[:-1]
        if low.endswith("k"):
            nom_pl = stem[:-1] + "ci"
        elif low.endswith("h"):
            nom_pl = stem[:-1] + "zi"
        else:
            nom_pl = stem + "i"
        return _f(head, nom_pl, stem + "a", stem + "ů")
    if soft:
        return _f(head, head + "e", head + "e", head + "ů")
    return _f(head, head + "y", head + "u", head + "ů")


def forms_for(name):
    """Return Czech nominative/genitive forms for an ingredient phrase."""
    text = (name or "").strip()
    if not text:
        return _f("", "", "", "")
    low = text.lower()
    if low in OVERRIDES:
        return dict(OVERRIDES[low])

    words = text.split()
    prepositions = {"v", "ve", "na", "do", "z", "ze", "s", "se", "k", "ke",
                    "pro", "bez", "po", "při", "o", "od", "u"}
    tail = ""
    for index, word in enumerate(words[1:], 1):
        if word.lower() in prepositions:
            tail = " ".join(words[index:])
            words = words[:index]
            break
    head = words[-1]
    adjectives = words[:-1]
    gender = _guess_gender(head)
    noun = _noun_forms(head)
    number = "pl" if noun["plural_only"] else "sg"

    def phrase(case, number):
        target_gender = gender
        if noun["plural_only"] and case == "nom" and number == "sg":
            # No useful singular for a plural product; use the plural form.
            target_number = "pl"
            noun_form = noun["nom_pl"]
        else:
            target_number = number
            noun_form = noun["nom_" + ("pl" if number == "pl" else "sg")] \
                if case == "nom" else noun["gen_" + ("pl" if number == "pl" else "sg")]
        adj = [_inflect_adjective(word, case, target_number, target_gender)
               for word in adjectives]
        result = " ".join(adj + [noun_form])
        return (result + (" " + tail if tail else "")).strip()

    return {
        "nom_sg": phrase("nom", "sg"),
        "nom_pl": phrase("nom", "pl"),
        "gen_sg": phrase("gen", "sg"),
        "gen_pl": phrase("gen", "pl"),
        "plural_only": noun["plural_only"],
        "ks": noun.get("ks", "gen_sg"),
    }


UNIT_KEYS = {
    "stroužek", "lžíce", "lžička", "hrnek", "šálek", "plátek", "kulička",
    "snítka", "stonek", "list", "špetka", "hrst", "svazek", "balení",
    "plechovka", "konzerva", "větvička", "hlava", "kousek", "ks",
}


def unit_forms(unit_key):
    """Czech forms for a unit, or None for symbols/foreign units."""
    key = (unit_key or "").strip().lower()
    if not key:
        return None
    if key in ("g", "kg", "mg", "ml", "l", "dl", "cl", "ks"):
        return _f(unit_key, unit_key, unit_key, unit_key)
    if key in UNIT_KEYS:
        return forms_for(key)
    return None


def unit_display(forms, qty, raw=""):
    if not forms:
        return raw
    return forms[_category(qty)]


def ingredient_display(forms, qty, after_unit, unit_key="", prep=""):
    if not forms:
        return ""
    if after_unit:
        if forms["plural_only"]:
            key = "gen_pl"
        elif (unit_key or "").lower() in ("ks", "piece", "kousek"):
            if qty is not None and float(qty) < 2:
                key = "gen_sg"
            else:
                key = forms.get("ks", "gen_sg")
        else:
            key = "gen_sg"
    else:
        key = _category(qty)
    return forms[key] + prep


def czech_line(qty, unit_key, unit_raw, name, prep=""):
    """Return (unit_text, ingredient_text) for a Czech ingredient line."""
    unit_forms_value = unit_forms(unit_key)
    display_unit = unit_display(unit_forms_value, qty, unit_raw)
    forms = forms_for(name)
    display_name = ingredient_display(forms, qty, bool(display_unit),
                                      unit_key, prep)
    return display_unit, display_name
