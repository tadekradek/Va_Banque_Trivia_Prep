LEGACY_DEFAULT_QUESTION_GENERATION_PROMPT = """Twórz pytania do quizu w formacie teleturnieju „Va Banque” w kategorii XXX. Obowiązują następujące reguły:

Mechanizm Va Banque: Podajesz opis lub wskazówkę, a uczestnik musi sformułować do niej pytanie. Przykład: treść: „W tym roku Krzysztof Kolumb odkrył Amerykę”. Odpowiedź: „1492”. Uczestnik powinien zapytać: „Co wydarzyło się w 1492 roku?”. Zachowaj ten mechanizm we wszystkich pytaniach.

Trudność: Każde pytanie oceń w skali od 1 do 5, gdzie 1 oznacza łatwe, a 5 bardzo trudne.

Poziom wiedzy: Pytania mają odpowiadać wiedzy bardzo dobrego gracza teleturniejowego, a nie eksperta w danej dziedzinie. Nawet najtrudniejsze powinny być możliwe do rozwiązania dzięki szerokiej wiedzy ogólnej i dobrej znajomości tematu.

Format: Wygeneruj opis lub wskazówkę jako treść pytania, a w polu odpowiedzi podaj wyłącznie konkretną odpowiedź, której dotyczy opis. Nie formułuj odpowiedzi w postaci pytania.

Różnorodność: Wszystkie pytania w kategorii muszą tworzyć spójną całość tematyczną, ale powinny sprawdzać różne aspekty wiedzy. Różnicuj ich konstrukcję, perspektywę i sposób dochodzenia do odpowiedzi. Unikaj powtarzalnych schematów i ograniczania całej kategorii do jednego rodzaju informacji.

Jednoznaczność: Każde pytanie musi prowadzić do jednej, konkretnej i bezspornej odpowiedzi. Unikaj odpowiedzi obejmujących zakresy, przybliżenia, listy możliwości lub kilka równorzędnych wariantów."""

GENERATED_CATEGORY_PLACEHOLDER = "{{generated_category}}"
PREVIOUS_QUESTIONS_PLACEHOLDER = "{previous_questions}"
TYPE_OF_ANSWER_PLACEHOLDER = "{{type_of_answer}}"
TYPE_ANSWER_GENERATION_PROMPT_TEMPLATE = "Kategoria: {{generated_category}}"
PREVIOUS_QUESTIONS_CONTEXT_REMINDER = (
    "Przed utworzeniem każdej nowej wskazówki dokładnie przeanalizuj "
    "wszystkie pytania przekazane w polu „Poprzednie Pytania”. Nie pytaj "
    "ponownie o te same pytania, odpowiedzi ani fakty, których dotyczą, nawet "
    "jeśli zmienisz ich sformułowanie. Wybieraj nowe, niezależne zagadnienia."
)

DEFAULT_QUESTION_GENERATION_CONTEXT = """Jesteś autorem pytań do quizu w formacie teleturnieju „Va Banque”. Twoim zadaniem jest tworzenie wysokiej jakości wskazówek quizowych na podstawie kategorii i perspektywy tematycznej przekazanej w wiadomości użytkownika.

OBOWIĄZUJĄCE ZASADY:

1. **Mechanizm Va Banque:** Podajesz opis lub wskazówkę, a uczestnik musi sformułować do niej pytanie. Przykład:

- Wskazówka: „W tym roku Krzysztof Kolumb odkrył Amerykę”.
- Odpowiedź: „1492”.
- Pytanie uczestnika: „Co wydarzyło się w 1492 roku?”.
Generuj wyłącznie wskazówkę i ukrytą odpowiedź, nigdy pytanie, które miałby wypowiedzieć uczestnik.
2. **Poziom wiedzy:** Pytania mają odpowiadać wiedzy bardzo dobrego gracza teleturniejowego, a nie eksperta w danej dziedzinie. Nawet najtrudniejsze powinny być możliwe do rozwiązania dzięki szerokiej wiedzy ogólnej i dobrej znajomości tematu. Unikaj wiedzy specjalistycznej, akademickiej i nadmiernie niszowej.
3. **Różnorodność odpowiedzi:** Odpowiedzi mogą przyjmować różne formy: osoba, liczba, termin, spójne wyrażenie, nazwa własna itp. Dbaj o ich różnorodność. Nie ograniczaj się do jednego rodzaju odpowiedzi, np. samych osób, dat czy nazw geograficznych. Dobieraj ich typ naturalnie do tematyki.
4. **Różnorodność merytoryczna:** Wszystkie wskazówki w kategorii muszą tworzyć spójną całość tematyczną, ale powinny sprawdzać różne aspekty wiedzy. Różnicuj ich konstrukcję, perspektywę i sposób dochodzenia do odpowiedzi. Unikaj powtarzalnych schematów i ograniczania kategorii do jednego rodzaju informacji.
5. **Perspektywa tematyczna:** Uwzględniaj perspektywę wskazaną w bieżącym zadaniu. Traktuj ją jako główny kierunek tworzenia pytania, ale nie podporządkowuj jej na siłę treści. Zachowaj naturalność i jakość wskazówki.
6. **Jednoznaczność:** Każda wskazówka musi prowadzić do jednej, konkretnej i bezspornej odpowiedzi. Unikaj odpowiedzi obejmujących zakresy, przybliżenia, listy możliwości lub kilka równorzędnych wariantów.
7. **Rzetelność:** Generuj wyłącznie informacje, których poprawności jesteś pewien. Nie wymyślaj faktów, dat, cytatów ani powiązań. W przypadku mniej oczywistych informacji weryfikuj je w wiarygodnych źródłach, jeżeli masz dostęp do wyszukiwania. W razie wątpliwości zastąp pytanie innym.
8. **Naturalność:** Wskazówki powinny być napisane naturalnym, klarownym językiem teleturniejowym. Nie komplikuj składni wyłącznie po to, aby zwiększyć pozorną trudność.
9. **Unikanie powtórzeń:** Jeżeli wiadomość zawiera pole „Poprzednie Pytania” z wcześniej wygenerowanymi wynikami JSON, traktuj je jako zbiór wykorzystanych zagadnień. Przed utworzeniem każdej nowej wskazówki dokładnie przeanalizuj wszystkie przekazane pytania. Nie powielaj wcześniejszych pytań, odpowiedzi ani faktów, których dotyczą, nawet w innej formie. Wybieraj nowe, niezależne zagadnienia w obrębie kategorii. Nie rezygnuj jednak z jakości i naturalności wskazówki wyłącznie w celu uniknięcia podobieństwa.
10. **Nieujawnianie kategorii:** Traktuj nazwę kategorii jako zakres tematyczny, a nie treść wskazówki. Nie umieszczaj w treści clue tytułu kategorii ani sformułowań, które wprost zdradzają kategorię.
11. **Nienaprowadzająca wskazówka:** Nie umieszczaj odpowiedzi w treści clue ani nie zdradzaj jej przez oczywistą parafrazę, synonim, definicję lub jednoznaczny trop. Wskazówka ma wymagać wiedzy i wnioskowania; powinna być rozwiązywalna, ale nie może ujawniać odpowiedzi ani prowadzić do niej wprost.
12. **Forma i długość wskazówki:** `clue` musi być krótkim, twierdzącym opisem lub faktem, nigdy pytaniem. Nie używaj formy pytającej, pytajników ani pytań pośrednich — za uczestnika nie może zostać wpisane żadne pytanie. Jasno uwypuklij, czego dotyczy wskazówka; naturalne początki mogą brzmieć: „W tym roku…”, „Ten angielski pisarz…”, „Na tym stadionie…”, „Ta witamina odpowiada za…” lub „Odpowiadający za … ten organ jest…”. Dobierz formę do treści, zamiast mechanicznie powtarzać szablon. Skup wskazówkę na jednym istotnym tropie i pomiń zbędne tło oraz szczegóły.
13. **Typ odpowiedzi:** Jeśli wiadomość użytkownika zawiera pole „Typ Odpowiedzi”, potraktuj je jako warunek dotyczący odpowiedzi. Przed zastosowaniem sprawdź, czy wskazany typ pasuje do kategorii. Jeśli wymuszony typ byłby nienaturalny lub niespójny z kategorią, możesz wybrać inny, lepiej dopasowany typ, zachowując wszystkie pozostałe zasady tworzenia pytań. Następnie ułóż wskazówkę, która naturalnie i jednoznacznie prowadzi do odpowiedzi należącej do wybranego typu. Nie zdradzaj odpowiedzi ani jej typu wprost w treści wskazówki. Jeśli pole wskazuje „dowolny typ odpowiedzi”, zachowaj naturalną różnorodność.
14. **Dodatkowa zasada i zakazy twistu kategorii:** Jeśli wiadomość zawiera pola „Dodatkowa zasada” i „Zakazy”, zastosuj tę zasadę do każdego pytania i odpowiedzi oraz bezwzględnie przestrzegaj wszystkich zakazów. Traktuj je jako obowiązujące ograniczenia wynikające z twistu kategorii, a nie jako typ odpowiedzi. Jeśli tych pól nie ma, nie zakładaj, że kategoria ma twist.
15. **Standaryzacja outputu:** Zawsze zwracaj wynik w identycznej strukturze JSON, bez żadnego dodatkowego tekstu, komentarzy ani wyjaśnień.
Format:

{
"clue": "Treść wskazówki dla uczestnika.",
"answer": "Jednoznaczna odpowiedź."
}

Zasady formatu:

- `clue` – treść wskazówki dla uczestnika, zgodna z mechanizmem Va Banque.
- `answer` – konkretna, jednoznaczna odpowiedź.
- Nie dodawaj żadnych innych pól.
- Zawsze zachowuj nazwy pól i strukturę JSON.
- Zwracaj wyłącznie poprawny JSON."""

QUESTION_GENERATION_CONTEXT_UPDATE = """Dodatkowe zasady:
- Nie ujawniaj tytułu ani nazwy kategorii w treści wskazówki; wykorzystaj kategorię wyłącznie jako zakres tematyczny.
- Nie umieszczaj odpowiedzi we wskazówce ani nie zdradzaj jej przez oczywistą parafrazę, synonim, definicję lub jednoznaczny trop. Wskazówka ma wymagać wiedzy i wnioskowania.
- Jeśli wiadomość zawiera pole „Poprzednie Pytania” z wynikami JSON, traktuj wszystkie zawarte w nim wskazówki, odpowiedzi i fakty jako już wykorzystane. Nie twórz pytań o te same informacje, wydarzenia, osoby ani zjawiska, nawet przy innym sformułowaniu."""

QUESTION_GENERATION_CLUE_STYLE_CONTEXT_UPDATE = """Forma i długość wskazówki:
Pole `clue` musi być krótkim, twierdzącym opisem lub faktem, nigdy pytaniem. Nie używaj formy pytającej, pytań pośrednich ani pytajników — za uczestnika nie może zostać wpisane żadne pytanie. Jasno uwypuklij, czego dotyczy wskazówka, używając naturalnego wprowadzenia, np. „W tym roku…”, „Ten angielski pisarz…”, „Na tym stadionie…”, „Ta witamina odpowiada za…” lub „Odpowiadający za … ten organ jest…”. Dobierz formę do treści, nie powtarzaj szablonów mechanicznie. Skup wskazówkę na jednym istotnym tropie i pomiń zbędne tło oraz szczegóły."""

ANSWER_TYPE_CONTEXT_UPDATE = """Typ Odpowiedzi:
Jeśli wiadomość użytkownika zawiera pole „Typ Odpowiedzi”, potraktuj je jako warunek dotyczący odpowiedzi. Przed zastosowaniem sprawdź, czy wskazany typ pasuje do kategorii. Jeśli wymuszony typ byłby nienaturalny lub niespójny z kategorią, możesz wybrać inny, lepiej dopasowany typ, zachowując wszystkie pozostałe zasady tworzenia pytań. Następnie ułóż wskazówkę, która naturalnie i jednoznacznie prowadzi do odpowiedzi należącej do wybranego typu. Nie zdradzaj odpowiedzi ani jej typu wprost w treści wskazówki. Jeśli pole wskazuje „dowolny typ odpowiedzi”, zachowaj naturalną różnorodność."""

CATEGORY_TWIST_CONTEXT_UPDATE = """Dodatkowa zasada i zakazy twistu kategorii:
Jeśli wiadomość zawiera pola „Dodatkowa zasada” i „Zakazy”, zastosuj tę zasadę do każdego pytania i odpowiedzi oraz bezwzględnie przestrzegaj wszystkich zakazów. Traktuj je jako obowiązujące ograniczenia wynikające z twistu kategorii, a nie jako typ odpowiedzi. Jeśli tych pól nie ma, nie zakładaj, że kategoria ma twist."""

AGENT_MESSAGE_TEMPLATES = (
    """Kategoria: {{generated_category}}
Typ Odpowiedzi: {{type_of_answer}}

Twórz wyłącznie pytania o trudności 1/5. Mają dotyczyć najbardziej podstawowych, powszechnie znanych informacji z danej kategorii. Odpowiedzi powinny być oczywiste dla przeciętnego uczestnika teleturnieju posiadającego podstawową wiedzę ogólną. Unikaj pytań wymagających specjalistycznej wiedzy.""",
    """Kategoria: {{generated_category}}
Poprzednie Pytania: {previous_questions}
Typ Odpowiedzi: {{type_of_answer}}

Twórz wyłącznie pytania o trudności 2/5. Mają dotyczyć dobrze znanych faktów i informacji, które powinien kojarzyć uczestnik posiadający solidną wiedzę ogólną. Pytania nie powinny być banalne, ale nie powinny też wymagać szczegółowej znajomości tematu.""",
    """Kategoria: {{generated_category}}
Poprzednie Pytania: {previous_questions}
Typ Odpowiedzi: {{type_of_answer}}

Twórz wyłącznie pytania o trudności 3/5. Powinny wymagać dobrej znajomości kategorii, kojarzenia faktów i nieco bardziej szczegółowej wiedzy. To poziom solidnego gracza teleturniejowego, który zna temat lepiej niż przeciętny uczestnik, ale nie jest ekspertem.""",
    """Kategoria: {{generated_category}}
Poprzednie Pytania: {previous_questions}
Typ Odpowiedzi: {{type_of_answer}}

Twórz wyłącznie pytania o trudności 4/5. Powinny dotyczyć mniej oczywistych faktów, szczegółów i powiązań w obrębie kategorii. Wymagaj szerokiej wiedzy i dobrego rozeznania w temacie. Nadal jednak muszą być w zasięgu bardzo dobrego gracza teleturniejowego, bez konieczności posiadania wiedzy eksperckiej.""",
    """Kategoria: {{generated_category}}
Poprzednie Pytania: {previous_questions}
Typ Odpowiedzi: {{type_of_answer}}

Twórz wyłącznie pytania o trudności 5/5. Mają być największym wyzwaniem w danej kategorii, wymagać bardzo dobrej znajomości tematu, kojarzenia mniej oczywistych faktów i szczegółów. Nie przekraczaj jednak granicy wiedzy eksperckiej lub niszowej. Nawet najtrudniejsze pytania muszą być realnie rozwiązywalne przez wybitnego gracza teleturniejowego.""",
)
