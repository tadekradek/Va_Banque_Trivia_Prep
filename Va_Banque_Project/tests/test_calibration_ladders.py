from openpyxl import Workbook

from features.vabanque_engine.calibration_ladders import (
    load_calibration_ladders,
    sample_calibration_ladders,
)
from features.vabanque_engine.prompts import AGENT_MESSAGE_TEMPLATES
from shared.tabular_database import import_workbook


def test_agent_prompts_include_requested_difficulty_and_calibration_fields():
    difficulty_guidance = (
        "Poziom trudności: 1/5 – najbardziej podstawowe, powszechnie znane "
        "informacje z kategorii; odpowiedź oczywista dla przeciętnego "
        "uczestnika teleturnieju z podstawową wiedzą ogólną. Unikaj wiedzy "
        "specjalistycznej.",
        "Poziom trudności: 2/5 – dobrze znane informacje z kategorii; "
        "odpowiedź znana większości osób z dobrą wiedzą ogólną, ale nie tak "
        "oczywista jak na poziomie 1. Wybieraj znane encje lub popularne "
        "fakty, unikaj wiedzy specjalistycznej.",
        "Poziom trudności: 3/5 – średni poziom teleturniejowy; odpowiedź zna "
        "osoba, która regularnie ogląda teleturnieje lub interesuje się "
        "tematem. Wybieraj encje lub fakty znane tylko częściowo, ale bez "
        "wiedzy specjalistycznej.",
        "Poziom trudności: 4/5 – trudniejszy poziom; odpowiedź zna osoba "
        "dobrze obeznana z dziedziną, ale nadal w zasięgu erudyty. Wybieraj "
        "mniej oczywiste encje lub mniej znane fakty o znanych encjach, bez "
        "wiedzy akademickiej i niszowej.",
        "Poziom trudności: 5/5 – pytania dla doświadczonych graczy "
        "teleturniejowych; mniej oczywista encja lub fakt, który zna tylko "
        "ktoś bardzo dobrze obeznany z kategorią. Nadal musi być możliwy do "
        "znania przez erudytę: bez wiedzy specjalistycznej, akademickiej i "
        "nadmiernie niszowej.",
    )

    assert len(AGENT_MESSAGE_TEMPLATES) == len(difficulty_guidance) == 5
    for template, guidance in zip(AGENT_MESSAGE_TEMPLATES, difficulty_guidance):
        assert guidance in template
        assert "Skala odniesienia (przykłady skali rozpoznawalności, nie wzór stylu):" in template
        assert "{{calibration_ladders}}" in template
    assert "Poprzednie Pytania:" not in AGENT_MESSAGE_TEMPLATES[0]
    assert all(
        "Poprzednie Pytania:\n{{previous_questions}}" in template
        for template in AGENT_MESSAGE_TEMPLATES[1:]
    )


def test_sample_excludes_matching_hierarchy_and_uses_available_unique_rows(
    tmp_path,
):
    source_path = tmp_path / "calibration_ladders.xlsx"
    database_path = tmp_path / "calibration_ladders.sqlite3"
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Sheet1"
    worksheet.append(
        (
            "Level_1_hierarchy",
            "Kategoria",
            "1",
            "2",
            "3",
            "4",
            "5",
        )
    )
    worksheet.append(("Category A", "Excluded", "a1", "a2", "a3", "a4", "a5"))
    worksheet.append(("Category B", "Ladder B", "b1", "b2", "b3", "b4", "b5"))
    worksheet.append(("Category C", "Ladder C", "c1", "c2", "c3", "c4", "c5"))
    workbook.save(source_path)
    workbook.close()
    import_workbook(source_path, database_path)

    ladders = load_calibration_ladders(database_path)
    sampled = sample_calibration_ladders(
        "category a",
        sample_size=10,
        database_path=database_path,
    )

    assert len(sampled) == 2
    assert len(set(sampled)) == 2
    assert {ladder.category for ladder in sampled} == {"Ladder B", "Ladder C"}
    assert {ladder.level_1_hierarchy for ladder in sampled} == {
        "Category B",
        "Category C",
    }
    assert sampled[0].as_prompt_value() == {
        "category": sampled[0].category,
        "1": sampled[0].levels[0],
        "2": sampled[0].levels[1],
        "3": sampled[0].levels[2],
        "4": sampled[0].levels[3],
        "5": sampled[0].levels[4],
    }
    assert len(ladders) == 3
