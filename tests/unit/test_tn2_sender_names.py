import pytest

from modules.documents.domain.tn2_sender import personal_name


@pytest.mark.parametrize(("legal_name", "expected"), [
    ("Индивидуальный предприниматель Образцов Дмитрий Викторович", "Образцов Д. В."),
    ("ИП Образцов Д.В.", "Образцов Д. В."),
    ("ИП Образцов-Другой Д. В.", "Образцов-Другой Д. В."),
    ("ИП Образцов", ""),
    ("ИП Образцов Дмитрий", ""),
    ("ИП Образцов Д.", ""),
    ("", ""),
])
def test_tn2_only_confirmed_initials(legal_name, expected):
    assert personal_name("individual_entrepreneur", legal_name, "", "Поверенный Иван Петрович",
                         "power_of_attorney") == expected


def test_tn2_personal_signer_fallback_is_for_proprietor_only():
    assert personal_name("individual_entrepreneur", "", "", "Образцов Д.В.", "self") == "Образцов Д. В."
    assert personal_name("organization", "", "", "Образцов Д.В.", "statutory_body") is None


def test_display_label_does_not_invent_proprietor_initials():
    from modules.documents.application.tn2_sender import snapshot_personal_name

    label = "Мир хорошего климата"
    args = ("individual_entrepreneur", "ИП Иванов Иван", label)
    assert personal_name(*args, "Иванов Иван Иванович", "self") == "Иванов И. И."
    assert personal_name(*args, "", "self") == ""
    assert personal_name("individual_entrepreneur", "", "ИП Иванов И.И.", "", "self") == "Иванов И. И."
    assert snapshot_personal_name({
        "conditions": {"seller.is_individual_entrepreneur": True},
        "values": {"seller.legal_name": label, "seller.display_name": label},
    }) == ""
