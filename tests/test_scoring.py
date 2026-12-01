"""Regression tests for scoring.py — mostly false-positive traps found on
live data this session. Each test here corresponds to a real bug caught by
inspecting score_breakdown on an actual vacancy, not a hypothetical."""

from scoring import _parse_salary, _salary_min_value, score_vacancy


def _score(title, description, municipal=None, county=None, language="no", occupation_categories=None,
           profile="warehouse", extent_percent=None, engagement_type=None):
    return score_vacancy(
        title, description, municipal, county, language, occupation_categories, profile,
        extent_percent, engagement_type,
    )


def test_junior_in_body_does_not_grant_entry_level_bonus():
    """Live bug: 'senior advisor and support junior engineers' described a
    SENIOR position, but bare-word matching on 'junior' anywhere in the
    body gave it the entry-level bonus anyway."""
    _, bd = _score(
        "Senior Subsea Operations Engineer",
        "Act as senior advisor and support junior engineers in layout and operations topics.",
    )
    assert bd["entry_level_bonus"]["points"] == 0
    assert bd["senior_penalty"]["points"] < 0


def test_delivery_in_body_does_not_grant_general_entry_bonus():
    """Live bug: 'project delivery' matched a bare 'delivery' keyword meant
    to catch parcel/food delivery jobs."""
    _, bd = _score(
        "Project Engineer",
        "Responsible for project delivery, verification, and scheduling.",
    )
    assert "delivery" not in bd["track_general_entry_level"]["matched"]


def test_not_remote_does_not_grant_remote_bonus():
    """Live bug: 'On-site only (not remote)' contains the substring
    'remote', which a naive `in text` check matched as a positive signal."""
    _, bd = _score(
        "Alarm Operator",
        "This is an on-site position, not remote — you work from our office.",
    )
    assert bd["remote_bonus"]["points"] == 0


def test_actual_remote_still_scores():
    _, bd = _score("IT Support", "Fully remote position, hjemmekontor available.")
    assert bd["remote_bonus"]["points"] > 0


def test_hjemmekontor_perk_mention_does_not_grant_remote_bonus():
    """Live bug 2026-08-15, user-flagged: Rogaland fylkeskommune's
    "IT-rådgiver i seksjon IT og brukerstøtte" is an on-site Stavanger role
    that scored 55%, +15 of it from "mulighet for hjemmekontor etter
    gjeldende retningslinjer" — a generic benefits-list perk mention, not a
    remote-work arrangement. Same failure shape as the hybrid/remote fix
    above; measured against the live corpus, 218/220 bare "hjemmekontor"
    matches were this exact perk-list pattern."""
    _, bd = _score(
        "IT-rådgiver",
        "Vi tilbyr fleksibel arbeidstid og mulighet for hjemmekontor etter gjeldende retningslinjer.",
    )
    assert bd["remote_bonus"]["points"] == 0


def test_hjemmekontor_as_primary_arrangement_still_scores():
    _, bd = _score("Kundekonsulent", "Stillingen er 100 % hjemmekontor, ingen oppmøte på kontor.")
    assert bd["remote_bonus"]["points"] > 0


def test_hybrid_industry_compound_does_not_grant_remote_bonus():
    """Live bug 2026-08-01 (flagged-vacancy queue): ABB "Project Engineer
    Automation" (on-site, Hammerfest) scored +15 because bare 'hybrid'
    substring-matched inside 'hybridindustri' ("hybrid industry" — a
    process-engineering term, unrelated to work-from-home)."""
    _, bd = _score(
        "Project Engineer Automation",
        "Vi leverer prosjekter innen prosess- og hybridindustri i Hammerfest.",
    )
    assert bd["remote_bonus"]["points"] == 0


def test_geographically_remote_location_does_not_grant_remote_bonus():
    """Live bug 2026-08-01 (flagged-vacancy queue): two Ytri Island Retreat
    chef postings scored +15 off "comfortable... working in a remote yet
    spectacular natural environment" — describing the island's isolation,
    not a remote-work arrangement (this is an on-site kitchen job)."""
    _, bd = _score(
        "Chef de Partie",
        "You take pride in your craft, and are comfortable living and working in a "
        "remote yet spectacular natural environment.",
    )
    assert bd["remote_bonus"]["points"] == 0


def test_hybrid_work_boilerplate_does_not_score_as_remote_2026_12_01():
    """Reverses the 2026-08 decision that kept "hybrid arbeidshverdag" & co: measured on
    the 39 visible rows they fired for, only ~15% were remote roles, the rest the office-
    benefit line (Skatteetaten/NAV "hybrid arbeidshverdag", "a flexible hybrid work model"
    in a perks list). Each paid +15 and waived the relocation penalty."""
    for body in (
        "Vi har en hybrid og fleksibel arbeidshverdag med mulighet for hjemmekontor noen dager.",
        "Fleksitid og hybrid arbeidsform.",
        "We offer a flexible hybrid work model and a free gym.",
        "Hybrid working arrangements are also available for certain positions.",
        "Remote work allowed with prior coordination.",
    ):
        _, bd = _score("Utvikler", body)
        assert bd["remote_bonus"]["points"] == 0, body
    for body in ("This is a fully remote role.", "Vi jobber remote-first.", "100% hjemmekontor."):
        _, bd = _score("Support", body)
        assert bd["remote_bonus"]["points"] > 0, body


def test_hybrid_title_shorthand_still_scores():
    """Recruiter title shorthand "(Oslo/Hybrid)" is trusted unconditionally
    — no work-context word needed nearby, since titles are short/curated."""
    _, bd = _score("Java/Kotlin-utviklere (Oslo/Hybrid)", "Bli med i teamet vårt.")
    assert bd["remote_bonus"]["points"] > 0


def test_english_phrased_norwegian_requirement_is_caught():
    """Live bug: the Norwegian-fluency check only matched Norwegian-phrased
    requirements ('flytende norsk'). An English ad describing the same
    requirement in English slipped through and got the English-language
    bonus on top, compounding the error."""
    _, bd = _score(
        "Alarm Operator",
        "You must have very good written and oral communication in Norwegian.",
        language="en",
    )
    assert bd["norwegian_fluency_penalty"]["points"] < 0


def test_norwegian_proficiency_phrasings_are_caught_2026_12_01():
    """The detector caught 277 of ~1400 firm requirements; these are the phrasings it missed
    (all real lines from live ads, Nynorsk twins included)."""
    for sentence in (
        "Du behersker norsk flytende, både muntlig og skriftlig.",
        "Gode norskkunnskaper, både muntlig og skriftlig.",
        "Du må ha gode norskkunnskapar, både munnleg og skriftleg.",
        "Vi krever dokumenterte norskferdigheter på minimum nivå B2.",
        "Du må ha bestått norskprøve B1.",
        "Gode kunnskaper i norsk, skriftlig og muntlig.",
        "Du snakkar flytande norsk.",
        "Fluent Norwegian and fluent English, both written and spoken, are a requirement.",
        "This job requires fluency in Norwegian, minimum level B2.",
        "Du må beherske norsk godt.",
    ):
        _, bd = _score("Kontormedarbeider", f"<p>{sentence}</p>")
        assert bd["norwegian_fluency_penalty"]["matched"], sentence


def test_norwegian_proficiency_ignores_optional_negated_and_english_alternative():
    for sentence in (
        "Gode norskkunnskaper er en fordel.",
        "Vi krever ikke gode norskkunnskaper.",
        "Du behersker norsk eller engelsk muntlig og skriftlig.",
        "Fluency in Norwegian or English.",
        "Du kjører bil, førerkort klasse C1 og norsk statsborgerskap.",
        "Du har gode kommunikasjonsevner og skriver godt.",
    ):
        _, bd = _score("Kontormedarbeider", f"<p>{sentence}</p>")
        assert not bd["norwegian_fluency_penalty"]["matched"], sentence


def test_bare_lager_does_not_match_the_verb_a_lage():
    """Live false-positive found 2026-07-18: bare 'lager' (meant to catch
    'warehouse') also matches the Norwegian verb 'å lage' ('to make')
    conjugated as 'lager' — real ad copy like 'produktene vi lager skal gi
    verdi' has nothing to do with warehouse work. 'lager' was removed from
    GENERAL_ENTRY_KEYWORDS entirely (56 DB matches audited, majority noise;
    genuine warehouse postings still match 'lagermedarbeider' or
    'logistikk')."""
    _, bd = _score(
        "Produktleder for skyplattform",
        "Vi jobber tett med kundene. Produktene vi lager skal gi verdi for innbyggerne.",
    )
    assert "lager" not in bd["track_general_entry_level"]["matched"]
    assert bd["track_general_entry_level"]["points"] == 0


def test_lagermedarbeider_still_matches():
    _, bd = _score("Lagermedarbeider", "Vi søker en lagermedarbeider til vårt sentrallager.")
    assert "lagermedarbeider" in bd["track_general_entry_level"]["matched"]


def test_production_and_warehouse_keywords_match():
    """Retargeted 2026-08-18 — user rejected retail, wants production/
    warehouse instead. New keywords must actually fire."""
    for title, description in [
        ("Produksjonsmedarbeider", "Vi søker produksjonsmedarbeider til vår fabrikk."),
        ("Maskinoperatør", "Du kjører maskinoperatør-linjen og trives med fysisk arbeid på lager."),
        ("Prosessoperatør", "Som prosessoperatør styrer du produksjonslinjen."),
    ]:
        _, bd = _score(title, description)
        assert bd["track_general_entry_level"]["points"] > 0, title


def test_truckforerbevis_no_longer_a_positive_keyword():
    """Removed 2026-08-29 — the user isn't pursuing the certificate
    independently (hard_blocks.py's TRUCKFORERBEVIS block already excludes
    a firm requirement), so a soft mention shouldn't earn a bonus for a
    certificate the user doesn't have either."""
    _, bd = _score("Truckfører", "Du har truckførerbevis og trives med fysisk arbeid på lager.")
    assert "truckfører" not in bd["track_general_entry_level"]["matched"]
    assert "truckførerbevis" not in bd["track_general_entry_level"]["matched"]


def test_retail_keywords_removed_from_general_entry_track():
    """User explicitly rejected retail/shop-assistant roles (2026-08-18,
    "вакансії продавця теж нахуй, я не буду") — butikkmedarbeider/selger/
    resepsjon must no longer score a general-entry bonus."""
    _, bd = _score(
        "Butikkmedarbeider",
        "Vi søker en selger til vår resepsjon, retail-erfaring er en fordel.",
    )
    assert bd["track_general_entry_level"]["points"] == 0


def test_matproduksjon_and_varemottak_deliberately_not_keywords():
    """Both were tried and dropped — live corpus audit found them
    saturated with kitchen/restaurant/café ads ("Kokk", "kjøkkensjef",
    "tilkallingsvikar på kjøkkenet"), the exact category just rejected."""
    _, bd = _score(
        "Kokk – nytt restaurantkonsept",
        "Typiske arbeidsoppgaver: prep og matproduksjon, varemottak, tilberedning av retter.",
    )
    assert bd["track_general_entry_level"]["points"] == 0


def test_senior_in_title_is_penalized():
    _, bd = _score("Senior Backend Developer", "We need an experienced engineer.")
    assert bd["senior_penalty"]["points"] < 0


def test_fagbrev_requirement_penalized():
    score, bd = _score("Elektriker", "Søker etter fagarbeider, fagbrev kreves.")
    assert bd["degree_penalty"]["points"] < 0


def test_kvalifisert_checklist_degree_requirement_penalized():
    """Live gap found 2026-07-19 (user-flagged 'Juridisk rådgiver', 21%):
    the common Jobbnorge/public-sector checklist header 'Dette må du ha
    for å være kvalifisert: master i rettsvitenskap' wasn't caught by any
    existing DEGREE_REQUIRED_PATTERNS phrasing."""
    _, bd = _score(
        "Rådgiver", "Dette må du ha for å være kvalifisert:   master i rettsvitenskap/cand.jur",
    )
    assert bd["degree_penalty"]["points"] < 0


def test_salary_parses_currency_prefixed_figure():
    assert _parse_salary("Lønn kr 680 000 per år.") == "kr 680 000"


def test_salary_parses_range():
    """Numbers-only, normalized separator, regardless of the source's own
    punctuation (dot here vs. space elsewhere) — user feedback, 2026-09-02:
    the badge is a compact tag, it doesn't need the source's own formatting
    carried through verbatim."""
    assert _parse_salary("Lønn kr. 522.600-635.600 avhengig av erfaring.") == "kr 522 600 – 635 600"


def test_salary_ignores_bare_numbers_without_currency_prefix():
    """Live false-positive risk found while researching this feature: a
    loose 6-digit regex matched org numbers, phone numbers, and dates in
    1164/1983 real descriptions. Only a number with 'kr'/'kr.' directly in
    front is trustworthy."""
    assert _parse_salary("Org.nr 364725, telefon 900 12 345.") is None
    assert _parse_salary("Søknadsfrist 15.09.2026, ref. 507400.") is None


def test_salary_none_when_absent():
    assert _parse_salary("Lønn etter avtale.") is None
    assert _parse_salary(None) is None


def test_salary_parses_kr_as_a_suffix_when_lonn_anchored():
    """Live bug, 2026-09-02: "lønn mellom 380 000 og 520 000 kr" has 'kr'
    trailing the range, not leading it — SALARY_RE never matched, so a real
    NAV ad with a stated salary showed a blank badge. A bare number-then-kr
    suffix is exactly as noisy as the bare-number problem SALARY_RE already
    guards against (measured live: 211 descriptions match with no kr-prefix
    hit, mostly referral bonuses and student-loan write-offs) — requiring a
    lønn/årslønn keyword within 40 chars narrows that to 85, spot-checked
    clean. The anchoring words themselves ("lønn mellom ... og") are then
    stripped by _format_salary — they justified the match, not the badge."""
    assert _parse_salary("Full stilling med lønn mellom 380 000 og 520 000 kr, avhengig av erfaring.") \
        == "kr 380 000 – 520 000"
    assert _parse_salary("Vi tilbyr årslønn 397 000 - 494 200 kr.") == "kr 397 000 – 494 200"


def test_salary_suffix_still_requires_a_salary_keyword():
    """The same bare-number noise SALARY_RE guards against, just phrased with
    a trailing 'kr' instead of a leading one — a referral bonus or loan
    write-off must not be mistaken for the job's own salary."""
    assert _parse_salary("Hos oss får du 20 000 kr i sign-on bonus.") is None
    assert _parse_salary("Inntil 60 000 kr i årlig nedskriving av studielån.") is None


def test_salary_prefix_form_still_wins_when_both_present():
    """SALARY_RE (prefix) is tried first — a description with both an
    unambiguous 'kr X' figure and unrelated lønn-suffix noise must not have
    the clean prefix match overridden by the suffix fallback."""
    assert _parse_salary("Lønn kr 680 000. Signeringsbonus lønnes med 5000 kr.") == "kr 680 000"


def test_salary_min_value_strips_thousand_separators():
    """Real DB samples use space, dot, and non-breaking-space as thousand
    separators inconsistently — all three must parse to the same int."""
    assert _salary_min_value("kr 680 000") == 680000
    assert _salary_min_value("kr. 601.000") == 601000
    assert _salary_min_value("Kr 50\xa0000") == 50000


def test_salary_min_value_takes_the_first_figure_in_a_range():
    assert _salary_min_value("kr. 522.600-635.600") == 522600


def test_salary_min_value_none_when_absent():
    assert _salary_min_value(None) is None


def test_salary_min_value_parses_the_new_normalized_format():
    """_parse_salary's own output must still round-trip through
    _salary_min_value — the two are used together in rescore_all()."""
    assert _salary_min_value("kr 380 000 – 520 000") == 380000
    assert _salary_min_value("kr 680 000") == 680000


def test_people_management_requirement_is_penalized():
    """Live gap found 2026-08-15 (user pasted the vacancy expecting a søknad):
    Skatteetaten's "Er du en trygg leder som brenner for å levere god kvalitet
    og service?" (uuid 601adabd) scored 63 and sat near the top of the
    shortlist. It is an underdirektør post with personalansvar for 16 people,
    but it matched +32 of pure support keywords and took no penalty: the title
    says "leder" while SENIOR_TITLE_KEYWORDS only has "avdelingsleder", and the
    ad says "lang operativ ledererfaring" while YEARS_EXPERIENCE_PATTERNS wants
    a digit."""
    _, bd = _score(
        "Er du en trygg leder som brenner for å levere god kvalitet og service?",
        "Gruppen IT-support håndterer 1. og 2.linje brukerhenvendelser. "
        "personalansvar og utvikling av medarbeidere. "
        "lang operativ ledererfaring innen brukerstøtte med resultatansvar.",
    )
    assert bd["management_penalty"]["points"] < 0
    assert "personalansvar" in bd["management_penalty"]["matched"]


def test_assistant_coordination_role_is_not_penalized_as_management():
    """The other half of the same fix: adding "leder"/"manager" to the title
    keyword list would also have hit OsloMet's "Vikariat som assisterende
    Service Desk Manager", a coordination role with no reports that was a
    legitimate application. Only a body-level demand for staff responsibility
    counts as management."""
    _, bd = _score(
        "Vikariat som assisterende Service Desk Manager",
        "Du vil koordinere førstelinjen som består av studentassistenter, "
        "bidra til opplæring og videreutvikling av rutiner og veiledninger.",
    )
    assert bd["management_penalty"]["points"] == 0


def test_supportspesialist_title_matches_support_track():
    """Live gap found 2026-08-16: Tieto Banktech's "Customer Support
    Specialist" (Norwegian title: supportspesialist) scored 0/40 on the
    support track despite being a pure support role — none of the existing
    keywords matched the ad's own vocabulary (supportspesialist,
    supportteam, feilsøke, supportsaker)."""
    _, bd = _score(
        "Customer Support Specialist",
        "Som en av våre nye supportspesialister blir du en del av vårt supportteam.",
    )
    assert "supportspesialist" in bd["track_it_support"]["matched"]


def test_bare_kundestotte_and_feilsoke_deliberately_not_keywords():
    """The other half of the 2026-08-16 fix: bare "kundestøtte" and
    "feilsøke" were tried and reverted because they matched a bike
    mechanic, a Fast Food Service technician, and a telemarketer. Only the
    narrow job-title compounds were kept."""
    _, bd = _score(
        "Telefonselger",
        "Vi tilbyr god kundestøtte og hjelper deg å feilsøke salgsprosessen.",
    )
    assert bd["track_it_support"]["points"] == 0


def test_occupation_category_bonus_for_production_and_warehouse():
    """Added 2026-08-18 — NAV's own occupation_categories classification is
    more reliable than any keyword list (measured: keyword track alone
    missed 77% of titles under these two categories)."""
    import json
    cats = json.dumps([{"level1": "Industri og produksjon", "level2": "Matproduksjon"}])
    _, bd = _score("Ein liten jobb med stor betydning", "Vi søker deg.", occupation_categories=cats)
    assert bd["occupation_category_bonus"]["points"] > 0
    assert "Industri og produksjon" in bd["occupation_category_bonus"]["matched"]


def test_occupation_category_penalty_for_retail_and_hospitality():
    """User explicitly rejected these categories 2026-08-18."""
    import json
    cats = json.dumps([{"level1": "Salg og service", "level2": "Butikk"}])
    _, bd = _score("Butikkmedarbeider", "Vi søker en engasjert medarbeider.", occupation_categories=cats)
    assert bd["occupation_category_bonus"]["points"] < 0


def test_occupation_category_missing_or_malformed_is_neutral():
    """finn.no/LinkedIn rows never have this field — must not crash or
    silently penalize/bonus based on absent data."""
    _, bd = _score("Some title", "Some description.", occupation_categories=None)
    assert bd["occupation_category_bonus"]["points"] == 0
    _, bd = _score("Some title", "Some description.", occupation_categories="not json")
    assert bd["occupation_category_bonus"]["points"] == 0


def test_it_profile_zeroes_warehouse_only_bonuses():
    """2026-08-26 dual-profile toggle: track_general_entry_level and the
    positive half of occupation_category_bonus only make sense for the
    "warehouse" profile — "it" mode must not grant them, but the retail/
    hospitality penalty still applies regardless of profile."""
    import json
    cats = json.dumps([{"level1": "Industri og produksjon", "level2": "Matproduksjon"}])
    _, bd_warehouse = score_vacancy(
        "Lagermedarbeider", "Vi søker en lagermedarbeider.", None, None, "no", cats, profile="warehouse",
    )
    _, bd_it = score_vacancy(
        "Lagermedarbeider", "Vi søker en lagermedarbeider.", None, None, "no", cats, profile="it",
    )
    assert bd_warehouse["track_general_entry_level"]["points"] > 0
    assert bd_it["track_general_entry_level"]["points"] == 0
    assert bd_warehouse["occupation_category_bonus"]["points"] > 0
    assert bd_it["occupation_category_bonus"]["points"] == 0

    retail_cats = json.dumps([{"level1": "Salg og service", "level2": "Butikk"}])
    _, bd_it_retail = score_vacancy(
        "Butikkmedarbeider", "Vi søker en engasjert medarbeider.", None, None, "no", retail_cats, profile="it",
    )
    assert bd_it_retail["occupation_category_bonus"]["points"] < 0


def test_phone_support_channel_is_penalized():
    """User wants chat/written support, not phone-based (2026-08-18)."""
    _, bd = _score("Kundekonsulent", "Du jobber i vårt kundesenter med utgående samtaler.")
    assert bd["phone_support_penalty"]["points"] < 0


def test_written_support_not_penalized():
    _, bd = _score("Support Agent", "Du besvarer henvendelser via chat og e-post.")
    assert bd["phone_support_penalty"]["points"] == 0


def test_occupation_category_bonus_capped_not_summed():
    """2026-08-29 live bug: a listing tagged with BOTH bonus categories
    (Industri og produksjon + Transport og lager) got +30, more than the
    dedicated keyword track's own 30-point cap, from a single NAV tag pair
    that's still just one job. Capped at 15 (a single category's value)."""
    import json
    cats = json.dumps([
        {"level1": "Industri og produksjon", "level2": "X"},
        {"level1": "Transport og lager", "level2": "Y"},
    ])
    _, bd = _score("Ekstrahjelp", "Vi søker ekstrahjelp.", occupation_categories=cats)
    assert bd["occupation_category_bonus"]["points"] == 15


def test_dev_title_penalty_applies_to_developer_roles():
    """2026-08-29 user-requested: "я не розробник, якщо це основна ціль
    вакансії — мені це не треба" — a big penalty when the role ITSELF is a
    dev/data-engineering position, independent of profile."""
    for title in ("Utvikler til Navs kontaktsenter", "Data Engineer in Data Product Engineering",
                  "Backend Developer"):
        _, bd = _score(title, "Vi bygger løsninger i Python og Kotlin.")
        assert bd["dev_title_penalty"]["points"] < 0, title


def test_dev_title_penalty_does_not_hit_support_roles_that_mention_python():
    """A support/ops role that merely mentions Python as a nice-to-have
    skill is a different signal from the role's own title being a dev
    role — must not be penalized."""
    _, bd = _score("IT-driftstekniker", "Du drifter systemer, litt Python-skripting er en fordel.")
    assert bd["dev_title_penalty"]["points"] == 0


def test_dev_title_penalty_applies_regardless_of_profile():
    _, bd_it = _score("Backend Developer", "Vi bygger løsninger i Python.", profile="it")
    assert bd_it["dev_title_penalty"]["points"] < 0


def test_relocation_penalty_low_extent_outside_tier1():
    """User-requested 2026-08-29: outside the Sogndal/Sogn commute radius,
    relocating only makes sense for near-full-time work."""
    _, bd = _score("Lagermedarbeider", "Vi søker deg.", municipal="Oslo", county="Oslo",
                    extent_percent=50)
    assert bd["relocation_worthiness_penalty"]["points"] < 0
    assert bd["relocation_worthiness_penalty"]["matched"]["low_extent"] is True


def test_relocation_penalty_waived_inside_tier1():
    _, bd = _score("Lagermedarbeider", "Vi søker deg.", municipal="Sogndal", county="Vestland",
                    extent_percent=50)
    assert bd["relocation_worthiness_penalty"]["points"] == 0


def test_relocation_penalty_waived_for_remote_roles():
    """A remote/hjemmekontor role needs no physical relocation regardless
    of the employer's registered municipal."""
    _, bd = _score("Support Agent", "100 % hjemmekontor. Deltidsstilling 50%.", municipal="Oslo",
                    county="Oslo", extent_percent=50)
    assert bd["relocation_worthiness_penalty"]["points"] == 0


def test_relocation_penalty_full_extent_not_penalized():
    _, bd = _score("Lagermedarbeider", "Vi søker deg.", municipal="Oslo", county="Oslo",
                    extent_percent=100)
    assert bd["relocation_worthiness_penalty"]["points"] == 0


def test_relocation_penalty_short_vikariat_outside_tier1():
    _, bd = _score("Klinikksekretær", "6 måneders vikariat med snarlig oppstart.",
                    municipal="Oslo", county="Oslo", engagement_type="Vikariat")
    assert bd["relocation_worthiness_penalty"]["points"] < 0
    assert bd["relocation_worthiness_penalty"]["matched"]["short_vikariat"] is True


def test_relocation_penalty_long_vikariat_not_penalized():
    _, bd = _score("Klinikksekretær", "Vikariatet har ett års varighet.",
                    municipal="Oslo", county="Oslo", engagement_type="Vikariat")
    assert bd["relocation_worthiness_penalty"]["points"] == 0


def test_relocation_penalty_unstated_vikariat_duration_defaults_risky():
    """93% of live Vikariat-type ads state no duration at all — unlike
    extent_percent (unknown = neutral), an unstated Vikariat duration
    defaults to "assume short" here: it's a reversible scoring penalty,
    not an invisible hard exclude, and "vikariat" itself means "temporary
    substitute" in Norwegian labor practice."""
    _, bd = _score("Klinikksekretær", "Vi søker en vikar til avdelingen.",
                    municipal="Oslo", county="Oslo", engagement_type="Vikariat")
    assert bd["relocation_worthiness_penalty"]["points"] < 0


def test_relocation_penalty_prosjekt_counts_as_temporary_but_engasjement_does_not():
    """2026-10-30 flag: a 5-month "Prosjekt" IT Support in Oslo was not penalised
    (only Vikariat was). Same duration gate: unstated = short, stated >= 12 months
    (or a Tier-1 / remote role) = waived. Engasjement stays unpenalised: the user
    marked a 100% Bergen warehouse Engasjement "interesting" (score_regression)."""
    _, bd = _score("Lagermedarbeider", "Vi søker deg.", municipal="Bergen", county="Vestland",
                    extent_percent=100, engagement_type="Engasjement")
    assert bd["relocation_worthiness_penalty"]["points"] == 0
    for kind in ("Prosjekt",):
        _, bd = _score("IT Support Specialist", "Assignment period 2 November - 31 March.",
                        municipal="Oslo", county="Oslo", extent_percent=100, engagement_type=kind)
        assert bd["relocation_worthiness_penalty"]["matched"]["short_vikariat"] is True, kind
        _, bd = _score("Konsulent", "Prosjektet har ett års varighet, stillingen er på 12 måneder.",
                        municipal="Oslo", county="Oslo", extent_percent=100, engagement_type=kind)
        assert bd["relocation_worthiness_penalty"]["points"] == 0, kind
        _, bd = _score("IT Support Specialist", "Assignment period 2 November - 31 March.",
                        municipal="Sogndal", county="Vestland", extent_percent=100, engagement_type=kind)
        assert bd["relocation_worthiness_penalty"]["points"] == 0, kind  # Tier-1: no move needed
    # Mirror: a permanent post is untouched.
    _, bd = _score("IT Support Specialist", "Fast stilling.", municipal="Oslo", county="Oslo",
                    extent_percent=100, engagement_type="Fast")
    assert bd["relocation_worthiness_penalty"]["points"] == 0


def test_relocation_penalty_non_vikariat_engagement_not_penalized_by_duration():
    _, bd = _score("Lagermedarbeider", "Vi søker deg.", municipal="Oslo", county="Oslo",
                    extent_percent=100, engagement_type="Fast")
    assert bd["relocation_worthiness_penalty"]["points"] == 0


def test_feilsoking_alone_does_not_grant_it_support_bonus():
    """2026-08-29 live bug: "feilsøking" (troubleshooting) matched as the
    ONLY IT-support keyword in 139 active ads, almost all mechanical/
    industrial titles (Testingeniør, Industrimekaniker, boat mechanics).
    Only counts alongside another real IT-support keyword."""
    _, bd = _score("Industrimekaniker", "Du driver feilsøking og reparasjon av maskiner.")
    assert bd["track_it_support"]["points"] == 0
    _, bd = _score("IT-konsulent", "Du driver med feilsøking og brukerstøtte for våre kunder.", profile="it")
    assert bd["track_it_support"]["points"] > 0


def test_english_troubleshooting_alone_does_not_grant_it_support_bonus():
    """The English twin was left ungated when feilsøking was fixed — measured
    2026-09-02: all 7 active ads with "troubleshooting" as their only
    IT-support keyword were electrical/mechanical, and two of them were
    user-flagged the same day for showing up in an IT list."""
    _, bd = _score("Experienced Electricians Wanted", "Electrical troubleshooting and repair on site.")
    assert bd["track_it_support"]["points"] == 0
    _, bd = _score("IT Support Technician", "Troubleshooting and helpdesk duties for Windows clients.", profile="it")
    assert bd["track_it_support"]["points"] > 0


def test_formal_qualification_penalty_non_it_degree():
    """Live case (ABB "Project Engineer - Automation", user-flagged
    2026-08-29): a degree requirement stated as its own bullet under a
    "Your background:" heading, no verb of its own."""
    _, bd = _score(
        "Project Engineer - Automation",
        "<p>Your background</p><ul><li>Bachelor's or master's degree in a relevant technical field</li></ul>",
    )
    assert bd["formal_qualification_penalty"]["points"] < 0


def test_formal_qualification_penalty_waived_for_it_field():
    """The user's own bachelor's is in cybersecurity — a qualification
    clause naming IT/informatikk as an accepted field must not be
    penalized. Live case: "IT-driftstekniker" (59) lists "fagbrev, fagskole
    eller annen relevant høyere IT-utdanning"."""
    _, bd = _score(
        "IT-driftstekniker",
        "Kvalifikasjoner: Fagbrev, fagskole eller annen relevant høyere IT-utdanning.",
    )
    assert bd["formal_qualification_penalty"]["points"] == 0


def test_formal_qualification_penalty_waived_for_soft_mention():
    _, bd = _score(
        "Produksjonsmedarbeider med fagbrev",
        "Fagbrev er en fordel, men ikke et krav.",
    )
    assert bd["formal_qualification_penalty"]["points"] == 0


def test_formal_qualification_ikt_field_foreign_approval_and_wish_tail_2026_12_01():
    """Sykehuspartner "IKT Konsulent i turnus" (9e663dd9) took -35 for "generelt god ikt
    kunnskap, gjerne ikt fagbrev" and a NOKUT/hk-dir approval line; "Førstekonsulent IT
    brukerstøtte" for "norskprøve B1 (B2 for bachelor)"."""
    def pen(sentence, title="Rådgiver"):
        _, bd = _score(title, f"<p>Kvalifikasjoner:</p><ul><li>{sentence}</li></ul>", profile="it")
        return bd["formal_qualification_penalty"]["points"]

    for sentence in (
        "Fagbrev som IKT-konsulent eller ikt fagbrev.",
        "Generelt god ikt kunnskap, gjerne ikt fagbrev.",
        "Høyere utdanning gjennomført utenfor Norge må være offentlig godkjent og dokumentert av NOKUT eller Direktoratet for høyere utdanning og kompetanse.",
        "Har du utdanning fra utlandet må du legge ved godkjenning fra Direktoratet for høyere utdanning og kompetanse (HK-dir).",
        "Søkere fra land utenfor Skandinavia må ha bestått minimum norskprøve B1 (B2 for bachelor), skriftlig og muntlig.",
        "Du må ha teknisk utdanning, gjerne bachelor eller master.",
        "Relevant utdanning, fortrinnsvis fagbrev som gartner.",
    ):
        assert pen(sentence) == 0, sentence
    # real requirements still penalise, including one that merely mentions "offentlig godkjent"
    for sentence in (
        "Du må ha fagbrev som elektriker.",
        "Har bachelor som barnehagelærer eller offentlig godkjent barnehagelærerutdanning.",
        "Høyere utdanning kreves.",
    ):
        assert pen(sentence) == -35, sentence


def test_programming_experience_penalty():
    """Live case (Arkiv Trøndelag "IT-rådgiver/IT-konsulent", re-flagged
    2026-08-29): no dev title, but explicit hands-on coding experience
    wanted."""
    _, bd = _score(
        "IT-rådgiver/IT-konsulent",
        "I praksis betyr det at du har: erfaring med programmering og skripting (f.eks. Python).",
    )
    assert bd["programming_experience_penalty"]["points"] < 0


def test_location_bonus_bergen_matches_oslo_tier():
    """User-requested 2026-08-29: Bergen should score the same as Oslo and
    its commute belt (Akershus, Buskerud, Lillestrøm) — both are the
    country's biggest job markets, worth relocating for even though
    neither is the Sogndal/Sogn home region."""
    _, bd_bergen = _score("Test", "Vi søker deg.", municipal="Bergen", county="Vestland")
    _, bd_oslo = _score("Test", "Vi søker deg.", municipal="Oslo", county="Oslo")
    _, bd_lillestrom = _score("Test", "Vi søker deg.", municipal="Lillestrøm", county="Akershus")
    assert bd_bergen["location_bonus"]["points"] == bd_oslo["location_bonus"]["points"]
    assert bd_bergen["location_bonus"]["points"] == bd_lillestrom["location_bonus"]["points"]
    assert bd_bergen["location_bonus"]["points"] > 0


def test_location_bonus_bergen_tier_beats_generic_vestland():
    """Bergen itself must score higher than a generic remote Vestland
    fjord municipality, not just tie with it."""
    _, bd_bergen = _score("Test", "Vi søker deg.", municipal="Bergen", county="Vestland")
    _, bd_other = _score("Test", "Vi søker deg.", municipal="Bremanger", county="Vestland")
    assert bd_bergen["location_bonus"]["points"] > bd_other["location_bonus"]["points"]


def test_location_bonus_tier1_still_beats_tier2():
    """The Sogndal/Sogn home region (no relocation needed at all) must
    still score higher than the Oslo/Bergen major-market tier."""
    _, bd_home = _score("Test", "Vi søker deg.", municipal="Sogndal", county="Vestland")
    _, bd_oslo = _score("Test", "Vi søker deg.", municipal="Oslo", county="Oslo")
    assert bd_home["location_bonus"]["points"] > bd_oslo["location_bonus"]["points"]


def test_car_required_hard_requirement_penalized():
    _, bd = _score(
        "Renholder",
        "<p>Kvalifikasjoner</p><ul><li>Du må ha førerkort klasse B</li></ul>",
    )
    assert bd["car_penalty"]["points"] < 0


def test_car_required_bullet_under_requirements_heading_penalized():
    """No explicit verb on the item itself, but it sits under a
    requirements heading — same shape as the truckførerbevis fix this
    reuses the machinery from."""
    _, bd = _score(
        "Hjemmehjelp",
        "<p>Kvalifikasjoner</p><ul><li>Førerkort klasse B</li></ul>",
    )
    assert bd["car_penalty"]["points"] < 0


def test_nynorsk_forarkort_requirement_penalized_and_soft_forms_are_not():
    """2026-12-01: 71 visible Nynorsk ads required "førarkort"/"eigen bil" with no penalty."""
    for sentence in ("Du må ha førarkort klasse B.", "Du må ha eigen bil i tenesta."):
        _, bd = _score("Miljøarbeidar", f"<p>{sentence}</p>")
        assert bd["car_penalty"]["points"] == -20, sentence
    _, bd = _score("Rådgjevar", "<p>Kvalifikasjonar</p><ul><li>Førarkort klasse B</li></ul>")
    assert bd["car_penalty"]["points"] == -20
    for sentence in (
        "Det er ein fordel å ha førarkort klasse B.",
        "Førarkort klasse B er ynskjeleg.",
        "Førarkort klasse B er ønskeleg.",
        "Du må ikkje ha førarkort, det er ikkje eit krav.",
    ):
        _, bd = _score("Miljøarbeidar", f"<p>{sentence}</p>")
        assert bd["car_penalty"]["points"] == 0, sentence


def test_car_required_soft_mention_not_penalized():
    """2026-08-30 live bug (/fullreview deep): the old bare-keyword check
    penalized this identically to a hard requirement — measured live, 280
    of 1425 non-excluded "førerkort" matches read this way."""
    _, bd = _score(
        "Kjøkkenassistent",
        "Førerkort klasse B er en fordel, men ikke et krav.",
    )
    assert bd["car_penalty"]["points"] == 0


def test_car_required_negated_mention_not_penalized():
    _, bd = _score(
        "Butikkmedarbeider",
        "Du trenger ikke førerkort for denne stillingen.",
    )
    assert bd["car_penalty"]["points"] == 0


def test_salary_does_not_glue_adjacent_numbers():
    """2026-10-05 (/fullreview deep): the old number regex glued adjacent digit
    runs — 'kr 500 000 20 stillinger' became 50 000 020 and 'kr 520 000
    31.12.2026' became 52 000 031. Thousands-group-aware matching now."""
    assert _parse_salary("Lønn kr 500 000 20 stillinger") == "kr 500 000"
    assert _parse_salary("Lønn kr 520 000 31.12.2026") == "kr 520 000"
    assert _salary_min_value(_parse_salary("Lønn kr 520 000 31.12.2026")) == 520000
    # ranges, plain digits and nbsp separators still work
    assert _parse_salary("kr 500 000 - 600 000 per år") == "kr 500 000 – 600 000"
    assert _parse_salary("Lønn kr 680000.") == "kr 680 000"
    assert _parse_salary("Lønn kr 680\xa0000 per år") == "kr 680 000"


def _penalty(description, key, title="Servicedesk-medarbeider"):
    return _score(title, description)[1][key]["points"]


def test_management_penalty_skips_negated_and_soft_mentions():
    """2026-10-05: bare substring match gave -30 to 'ikke personalansvar',
    'uten personalansvar' and 'ledererfaring er en fordel'."""
    for text in (
        "Stillingen har ikke personalansvar.",
        "Rollen er uten personalansvar.",
        "Ledererfaring er en fordel.",
        "Det er ingen krav til ledererfaring.",
    ):
        assert _penalty(text, "management_penalty") == 0, text
    # a real requirement still penalises
    assert _penalty("Stillingen har personalansvar for 12 ansatte.", "management_penalty") == -30
    assert _penalty("Du må ha ledererfaring.", "management_penalty") == -30


def test_years_penalty_skips_negated_soft_and_employer_boilerplate():
    for text in (
        "Vi har over 25 års erfaring i bransjen.",
        "Selskapet har mer enn 30 års erfaring.",
        "3 års erfaring er en fordel.",
        "Det kreves ingen 3 års erfaring.",
    ):
        assert _penalty(text, "senior_penalty") == 0, text
    assert _penalty("Du har minimum 3 års erfaring fra IT-support.", "senior_penalty") == -10
    assert _penalty("Du har over 3 års erfaring fra lager.", "senior_penalty") == -10
    assert _penalty("Krav: 5+ years of experience.", "senior_penalty") == -10


def test_norwegian_fluency_penalty_skips_negated_and_soft_mentions():
    for text in (
        "Vi krever ikke flytende norsk.",
        "Flytende norsk er en fordel.",
    ):
        assert _penalty(text, "norwegian_fluency_penalty") == 0, text
    assert _penalty("Du må beherske flytende norsk.", "norwegian_fluency_penalty") == -20


def test_equivalence_alternative_does_not_cancel_years_or_management_penalty():
    """Review 2026-10-05: 'eller tilsvarende'/'eller lignende' (degree-style
    equivalence) were treated as softeners and wiped these penalties; master
    kept them."""
    from scoring import _firm_pattern_matches, MANAGEMENT_REQUIRED_PATTERNS, YEARS_EXPERIENCE_PATTERNS
    assert _firm_pattern_matches("minimum 3 års erfaring fra lager eller tilsvarende",
                                 YEARS_EXPERIENCE_PATTERNS, years_boilerplate=True)
    assert _firm_pattern_matches(
        "du har personalansvar for 12 ansatte og ledererfaring fra butikk eller lignende",
        MANAGEMENT_REQUIRED_PATTERNS)
    # real softeners still cancel
    assert not _firm_pattern_matches("minimum 3 års erfaring er en fordel",
                                     YEARS_EXPERIENCE_PATTERNS, years_boilerplate=True)


def test_salary_last_group_is_not_truncated_or_extended_into_trailing_digits():
    """Review 2026-10-05: 'kr 520 000 2026' came out as 'kr 520 000 202'
    (length-capped mid-number) and 'kr 600 000 100' as 600 000 100."""
    assert _parse_salary("Lønn kr 520 000 2026 oppstart") == "kr 520 000"
    assert _parse_salary("kr 600 000 100") == "kr 600 000"
    assert _parse_salary("Lønn kr 1 000 000 per år") == "kr 1 000 000"
    assert _parse_salary("lønn mellom 380 000 og 520 000 kr") == "kr 380 000 – 520 000"


def test_warehouse_profile_zeroes_it_and_dev_tracks_but_keeps_the_matches():
    """2026-10-10: switching to "Склад" still showed IT-support vacancies in
    its top-100 (13 of 100) because only the warehouse track was
    profile-specific. The matched keywords stay visible, worth 0 points."""
    title, text = "IT Support / Brukerstøtte", "Servicedesk, helpdesk og Windows. Python er en fordel."
    _, wh = _score(title, text, profile="warehouse")
    _, it = _score(title, text, profile="it")
    assert wh["track_it_support"]["points"] == 0 and wh["track_it_support"]["matched"]
    assert wh["track_dev_security"]["points"] == 0
    assert it["track_it_support"]["points"] > 0 and it["track_dev_security"]["points"] > 0


def test_bare_sikkerhet_is_not_a_dev_security_keyword():
    """673 of 7530 visible vacancies had bare "sikkerhet" as their only
    dev-track match (HMS/safety copy). Real IT-security compounds still count."""
    _, bd = _score("Lagermedarbeider", "Sikkerhet og kvalitet er viktig for oss. HMS og sikkerhet.", profile="it")
    assert bd["track_dev_security"]["points"] == 0
    _, bd = _score("Rådgiver", "Ansvar for IT-sikkerhet og cybersikkerhet.", profile="it")
    assert bd["track_dev_security"]["points"] > 0


def test_context_bonuses_are_gated_by_profile_relevance():
    """2026-10-10: "Project Controller, Bergen, remote" (no IT match at all)
    scored 45 in the IT profile, next to a real "IT Support / Brukerstøtte"
    at 50. Without a match for the active profile the location/remote/
    language bonuses are cut to a quarter."""
    desc = "Fullt remote. Working language is English."
    irrelevant, bd = _score("Project Controller", desc, municipal="BERGEN", county="VESTLAND", language="en", profile="it")
    assert bd["context_gate"]["points"] < 0
    relevant, bd2 = _score("IT Support", desc + " Servicedesk og helpdesk.", municipal="BERGEN", county="VESTLAND",
                           language="en", profile="it")
    assert bd2["context_gate"]["points"] == 0
    assert relevant - irrelevant >= 30


def test_lone_body_keyword_does_not_open_warehouse_relevance():
    """Live: "Supply Chain Manager" (only 'warehouse' in the body) scored 51."""
    _, bd = _score("Supply Chain Manager", "Experience from a warehouse environment.", municipal="OSLO",
                   county="OSLO", profile="warehouse")
    assert bd["context_gate"]["matched"]
    _, bd = _score("Supply Chain Manager", "Warehouse and logistikk responsibility.", municipal="OSLO",
                   county="OSLO", profile="warehouse")
    assert not bd["context_gate"]["matched"], "two different keywords still open it"
    _, bd = _score("Lagermedarbeider", "Join us.", municipal="OSLO", county="OSLO", profile="warehouse")
    assert not bd["context_gate"]["matched"], "a keyword in the title opens it"


def test_entry_keyword_in_advisory_title_does_not_open_warehouse_relevance():
    for title in ("Sommerjobb rådgiver Vannkraft", "Rådgiver Logistikk og Servicetjenester"):
        _, bd = _score(title, "Vi søker deg.", municipal="OSLO", county="OSLO", profile="warehouse")
        assert bd["context_gate"]["matched"], title
    _, bd = _score("Lagermedarbeidere til arkivflytteprosjekt", "Vi søker deg.", profile="warehouse")
    assert not bd["context_gate"]["matched"]


def test_us_spelling_and_curly_apostrophe_licence_requirements_take_the_car_penalty():
    """Live: Oda "Full-time Driver Lier" asks for "A valid driving license (Class B)"
    and sat at 45 in the warehouse top 30."""
    for line in ("A valid driving license (Class B).", "Valid driver’s license is required.",
                 "Valid driver's licence is required."):
        _, bd = _score("Driver", f"What you will need:\n{line}", profile="warehouse")
        assert bd["car_penalty"]["points"] == -20, line
    _, bd = _score("Driver", "What you will need:\nA driving license is an advantage.", profile="warehouse")
    assert bd["car_penalty"]["points"] == 0, "an optional mention stays unpenalised"


def test_nav_category_alone_makes_a_production_job_relevant_but_not_an_engineer():
    cats = '[{"level1": "Industri og produksjon", "level2": "Produksjon"}]'
    _, bd = _score("Production Operators", "Join our team.", municipal="OSLO", county="OSLO",
                   occupation_categories=cats, profile="warehouse")
    assert bd["context_gate"]["points"] == 0
    _, bd = _score("Firmware Engineer", "Join our team.", municipal="OSLO", county="OSLO",
                   occupation_categories=cats, profile="warehouse")
    assert bd["context_gate"]["points"] < 0


def test_professional_title_re_matches_whole_word_leder_and_phd():
    """The pattern once held literal backspace characters instead of
    word-boundary markers, so "leder" and "phd" never matched."""
    cats = '[{"level1": "Industri og produksjon", "level2": "Produksjon"}]'
    for title in ("Leder produksjon", "PhD fellow in materials"):
        _, bd = _score(title, "Join our team.", municipal="OSLO", county="OSLO",
                       occupation_categories=cats, profile="warehouse")
        assert bd["context_gate"]["matched"], title
    _, bd = _score("Produksjonsmedarbeider", "Join our team.", municipal="OSLO", county="OSLO",
                   occupation_categories=cats, profile="warehouse")
    assert not bd["context_gate"]["matched"]


def test_nav_it_tag_cancels_the_warehouse_category_bonus():
    """Live: a Skatteetaten data-scientist ad tagged IT + Industri og produksjon
    scored 50 in the warehouse top 15 through the category alone."""
    both = '[{"level1": "IT", "level2": "Utvikling"}, {"level1": "Industri og produksjon", "level2": "Produksjon"}]'
    only = '[{"level1": "Industri og produksjon", "level2": "Produksjon"}]'
    _, bd = _score("Bli med og utvikle fremtidens KI-løsninger", "Vi søker deg.", municipal="OSLO",
                   county="OSLO", occupation_categories=both, profile="warehouse")
    assert bd["occupation_category_bonus"]["points"] == 0 and bd["context_gate"]["matched"]
    _, bd = _score("Bli med i teamet", "Vi søker deg.", municipal="OSLO", county="OSLO",
                   occupation_categories=only, profile="warehouse")
    assert bd["occupation_category_bonus"]["points"] == 15 and not bd["context_gate"]["matched"]


def test_nav_it_operations_tag_helps_it_profile_but_utvikling_is_not_penalized():
    ops = '[{"level1": "IT", "level2": "Drift, vedlikehold"}]'
    dev = '[{"level1": "IT", "level2": "Utvikling"}]'
    _, bd = _score("IT-medarbeider", "Hos oss.", occupation_categories=ops, profile="it")
    assert bd["nav_it_operations"]["points"] == 8
    _, bd = _score("IT-medarbeider", "Hos oss.", occupation_categories=ops, profile="warehouse")
    assert bd["nav_it_operations"]["points"] == 0
    s_dev, bd = _score("IT-konsulent", "Brukerstøtte og servicedesk.", occupation_categories=dev, profile="it")
    s_plain, _ = _score("IT-konsulent", "Brukerstøtte og servicedesk.", profile="it")
    assert s_dev == s_plain, "the NAV 'Utvikling' tag sits on IT-konsulent roles; it must not move the score"


def test_nav_it_operations_tag_alone_gives_no_points_and_no_relevance():
    ops = '[{"level1": "IT", "level2": "Drift, vedlikehold"}]'
    _, bd = _score("Vil du bygge dataløsninger?", "Vi trenger deg i teamet.", municipal="OSLO",
                   county="OSLO", occupation_categories=ops, profile="it")
    assert bd["nav_it_operations"]["points"] == 0
    assert bd["context_gate"]["matched"], "the tag with no IT keyword must not open relevance"


def test_management_titles_take_the_senior_penalty():
    for title in ("Head of Enterprise IT", "Teknologisjef", "Leder Brukerstøtte",
                  "Vil du lede et av Norges viktigste miljøer for IT-brukerstøtte?"):
        _, bd = _score(title, None, profile="it")
        assert bd["senior_penalty"]["matched"]["senior_title"], title


def test_management_title_rule_leaves_coordinators_and_lookalikes_alone():
    for title in ("Vikariat som assisterende Service Desk Manager", "IT-support",
                  "Vil du sikre datakvaliteten bak bagasjeflyt?", "Servitør med mulighet for Restaurantsjefsstilling",
                  "Prosjektleder IT-drift"):
        _, bd = _score(title, None, profile="it")
        assert not bd["senior_penalty"]["matched"]["senior_title"], title


def test_desktop_support_and_information_technology_support_titles_match():
    """2026-12-01: LinkedIn title-only rows scored 10-12 with no IT match."""
    for title in ("Desktop Support Engineer (Level 2)", "Information Technology Support Specialist"):
        _, bd = _score(title, None, profile="it")
        assert bd["track_it_support"]["points"] == 16, title
        assert not bd["context_gate"]["matched"], title


def test_ikt_konsulent_counts_as_it_support_keyword():
    _, bd = _score("IKT-konsulent innan drift", "Vi søker.", profile="it")
    assert "ikt-konsulent" in bd["track_it_support"]["matched"]
    assert bd["track_it_support"]["points"] == 16, "title hit counts double"


def test_support_line_words_need_a_real_support_keyword():
    """Live: Barnevernkonsulent ("førstelinje" + "andrelinje" + "microsoft 365" in
    the tools list) reached the IT relevance bar."""
    _, bd = _score("Barnevernkonsulent", "Førstelinjetjenesten og andrelinje. Kjennskap til Microsoft 365.",
                   profile="it")
    assert bd["track_it_support"]["matched"] == []  # microsoft 365 alone counts nothing either (2026-12-01)
    assert bd["context_gate"]["matched"]
    _, bd = _score("Konsulent", "Du jobber i førstelinje med brukerstøtte.", profile="it")
    assert set(bd["track_it_support"]["matched"]) == {"brukerstøtte", "førstelinje"}
    _, bd = _score("1.linje konsulent velferdsteknologi", None, profile="it")
    assert bd["track_it_support"]["matched"] == ["1.linje"], "a line word in the title describes the position"


def test_title_keyword_counts_double_for_it_track():
    _, in_body = _score("Konsulent", "Du jobber med servicedesk.", profile="it")
    _, in_title = _score("Servicedesk konsulent", "Du jobber.", profile="it")
    assert in_title["track_it_support"]["points"] == 2 * in_body["track_it_support"]["points"]


def test_target_it_titles_score_without_a_description():
    """LinkedIn rows carry no description: "IT-tekniker" (Bergen) scored 12
    with zero IT match although it is exactly the user's target role."""
    _, bd = _score("IT-tekniker", None, profile="it")
    assert bd["track_it_support"]["points"] == 16 and "it-tekniker" in bd["track_it_support"]["matched"]
    assert bd["context_gate"]["points"] == 0, "a target title alone makes the vacancy relevant"
    _, bd = _score("IT-driftstekniker – server, nettverk og IT-infrastruktur", None, profile="it")
    assert bd["track_it_support"]["points"] == 16, "counted once, not as it-drift + it-driftstekniker"


def test_target_title_must_start_at_a_word_and_keeps_gated_keywords():
    _, bd = _score("Kredit medarbeider", None, profile="it")
    assert bd["track_it_support"]["matched"] == [], "'it medarbeider' inside 'kredit' is not a target title"
    _, bd = _score("IT-tekniker", "Du tar 1. linje og feilsøking.", profile="it")
    assert set(bd["track_it_support"]["matched"]) == {"1. linje", "feilsøking", "it-tekniker"}


def test_bare_ikt_in_title_counts_once_and_never_in_the_body():
    _, bd = _score("Rådgiver IKT Valdres", None, profile="it")
    assert bd["track_it_support"]["points"] == 16 and bd["context_gate"]["points"] == 0
    _, kons = _score("IKT-konsulent", None, profile="it")
    assert kons["track_it_support"]["points"] == 16, "ikt-konsulent keyword and bare ikt must not stack"
    _, bd = _score("Rådgiver", "Du har god IKT-kompetanse og kan bruke IKT-systemer.", profile="it")
    assert bd["track_it_support"]["points"] == 0
    _, bd = _score("Piktogram designer", None, profile="it")
    assert bd["track_it_support"]["points"] == 0, "ikt inside a word is not the abbreviation"
    _, bd = _score("Head of IKT", None, profile="it")
    assert bd["senior_penalty"]["matched"]["senior_title"], "management titles keep their penalty"


def test_bare_driftstekniker_and_body_mentions_are_not_target_titles():
    _, bd = _score("Driftstekniker - Logistikk og lager", "Drift av bygg.", profile="it")
    assert bd["track_it_support"]["points"] == 0
    _, bd = _score("Lærling", "Du vil jobbe i team sammen med ikt-tekniker.", profile="it")
    assert bd["track_it_support"]["points"] == 0


def test_score_both_profiles_equals_two_score_vacancy_calls():
    """rescore_all shares the profile-independent work between the two
    profiles (2026-10-20); the result - including the stored JSON key order -
    must be exactly what two separate score_vacancy calls give."""
    import json

    from db import strip_html
    from scoring import score_both_profiles

    cases = [
        ("IT-tekniker", "<p>Kvalifikasjoner:</p><ul><li>Fagbrev kreves</li><li>3 års erfaring</li>"
         "<li>Du må ha førerkort</li></ul><p>Flytende norsk. Personalansvar. Erfaring med programmering.</p>",
         "SOGNDAL", "VESTLAND", "no", '[{"level1": "IT", "level2": "Drift, vedlikehold"}]', 50, "Vikariat"),
        ("Lagermedarbeider", "Vi søker en lagermedarbeider til logistikk. Hybrid arbeid.", "BERGEN", None, "en",
         '[{"level1": "Transport og lager"}]', None, None),
        (None, None, None, None, None, None, None, None),
    ]
    for title, desc, mun, county, lang, cats, extent, eng in cases:
        for given_plain in (None, strip_html(desc)):
            wh, it = score_both_profiles(title, desc, mun, county, lang, cats, extent, eng, given_plain)
            for got, profile in ((wh, "warehouse"), (it, "it")):
                want = score_vacancy(title, desc, mun, county, lang, cats, profile, extent, eng)
                assert got == want
                assert json.dumps(got[1]) == json.dumps(want[1])


def test_teknisk_support_jobbnorge_boilerplate_is_not_an_it_keyword():
    """2026-10-22 live measurement: 57 of the 77 active rows containing "teknisk
    support" had ONLY Jobbnorge's application-form sentence ("kontakt med teknisk
    support hos Grade Jobbnorge"), each getting +8 IT."""
    boiler = ("<p>Om du får problemer når du fyller ut søknaden, anbefaler vi at du tar kontakt med "
              "teknisk support hos Grade Jobbnorge.</p>")
    nynorsk = "<p>Får du problem, tilrår vi at du tek kontakt med teknisk support hos Grade Jobbnorge.</p>"
    form = "<p>Trenger du teknisk support i forbindelse med utfylling av søknaden, ta kontakt.</p>"
    for body in (boiler, nynorsk, form):
        _, bd = _score("Rådgiver", body, profile="it")
        assert bd["track_it_support"]["matched"] == []
    # The boilerplate must not mask a real keyword elsewhere in the same ad.
    _, bd = _score("Rådgiver", boiler + "<p>Du gir brukerstøtte.</p>", profile="it")
    assert bd["track_it_support"]["matched"] == ["brukerstøtte"]


def test_teknisk_support_needs_a_non_weak_partner():
    """2026-10-22: alone or paired only with feilsøking it is field service /
    sales ("Hos oss kan du jobbe med teknologi…" scored IT 36 on exactly
    "feilsøking" + "teknisk support"). Real support partners and a title that
    names it keep counting."""
    body = "<p>Du gjør idriftsettelse, feilsøking, service og teknisk support hos kunder.</p>"
    _, bd = _score("Hos oss kan du jobbe med teknologi", body, profile="it")
    assert bd["track_it_support"]["points"] == 0
    _, bd = _score("Servicetekniker", "<p>Teknisk support til kunder.</p>", profile="it")
    assert bd["track_it_support"]["points"] == 0
    _, bd = _score("Servicetekniker", "<p>Teknisk support og brukerstøtte.</p>", profile="it")
    assert bd["track_it_support"]["points"] == 16
    # Real IT-support titles keep their (double) title hit, even with no body.
    _, bd = _score("Teknisk support medarbeider", "<p>Vi søker deg.</p>", profile="it")
    assert bd["track_it_support"]["matched"] == ["teknisk support"]
    assert bd["track_it_support"]["points"] == 16


def test_windows_and_office_words_alone_do_not_score_it():
    """35 visible non-IT rows (barnehage, skole, kultur, "Electrical Shift
    Technician") scored 18-36 in the IT profile on windows / microsoft 365 /
    office 365 (+ troubleshooting) as their ONLY IT keyword."""
    for body in ("<p>Du bruker Microsoft 365 og Office 365 daglig.</p>",
                 "<p>Troubleshooting on Windows-based equipment.</p>"):
        s, bd = _score("Barnehagemedarbeider", body, profile="it")
        assert bd["track_it_support"]["points"] == 0 and bd["context_gate"]["matched"], body
    _, bd = _score("Servicetekniker", "<p>Windows og brukerstøtte.</p>", profile="it")
    assert set(bd["track_it_support"]["matched"]) == {"windows", "brukerstøtte"}
    assert bd["track_it_support"]["points"] == 16


def test_kundeservice_title_does_not_open_warehouse_relevance_or_count_double():
    """2026-10-22: 42 visible titles hold kundeservice/customer service; they
    scored 22-44 in the warehouse profile (title hit counted double and opened
    relevance - "Hyre ... kundeservicemedarbeider" 38). A BODY hit still counts
    once next to a real keyword (alone they count nothing since 2026-12-01); a real
    warehouse title keyword still counts double."""
    _, bd = _score("Kundeservicemedarbeider", "<p>Vi søker deg.</p>")
    assert bd["track_general_entry_level"]["points"] == 0
    assert bd["context_gate"]["matched"] is True
    _, bd = _score("Customer Service Coordinator", "<p>Vi søker deg.</p>")
    assert bd["track_general_entry_level"]["points"] == 0
    assert bd["context_gate"]["matched"] is True
    _, bd = _score("Kundeservicemedarbeider", "<p>Du jobber med kundeservice og kundebehandling.</p>")
    assert bd["track_general_entry_level"]["points"] == 0
    assert bd["context_gate"]["matched"] is True
    _, bd = _score("Kundeservicemedarbeider", "<p>Du jobber med kundeservice og logistikk.</p>")
    assert bd["track_general_entry_level"]["points"] == 12
    assert bd["context_gate"]["matched"] is False
    _, bd = _score("Lagermedarbeider", "<p>Vi søker deg.</p>")
    assert bd["track_general_entry_level"]["points"] == 12
    assert bd["context_gate"]["matched"] is False


def test_nynorsk_produksjonsmedarbeidar_is_a_warehouse_keyword():
    _, bd = _score("Produksjonsmedarbeidar", "<p>Vi søkjer deg.</p>")
    assert bd["track_general_entry_level"]["matched"] == ["produksjonsmedarbeidar"]
    assert bd["track_general_entry_level"]["points"] == 12
    assert bd["context_gate"]["matched"] is False


def test_retail_title_penalty_when_no_nav_category():
    """2026-10-22: finn/LinkedIn rows never carry NAV's "Salg og service"/
    "Reiseliv og mat" category, so the -15 never fired on them (warehouse top 100
    held 9 sales/customer-service ads)."""
    for title, word in [
        ("Butikkmedarbeider deltid", "butikk"), ("Salgskonsulent", "salg"),
        ("Selger – Elkjøp", "selger"), ("Servitører søkes til voksende restaurant", "servitør"),
        ("Resepsjonist/hotellvert", "resepsjon"), ("Barista til Starbucks", "barista"),
        ("Kafémedarbeider", "kafé"),
    ]:
        for profile in ("warehouse", "it"):
            _, bd = _score(title, "<p>Vi søker deg.</p>", profile=profile)
            assert bd["occupation_category_bonus"]["points"] == -15, title
            assert f"tittel: {word}" in bd["occupation_category_bonus"]["matched"], title


def test_retail_title_penalty_not_double_counted_and_no_lookalikes():
    nav = '[{"level1": "Salg og service", "level2": "Salg, butikk- og kundeservice"}]'
    _, bd = _score("Butikkmedarbeider", "<p>Vi søker deg.</p>", occupation_categories=nav)
    assert bd["occupation_category_bonus"]["points"] == -15  # NAV's own, not -30
    assert bd["occupation_category_bonus"]["matched"] == ["Salg og service"]
    # Mirror: \b-anchored, so a warehouse for an online shop is NOT retail; nor are
    # non-sales words that merely contain the letters.
    for title in ("Julehjelp – Pakking av ordre for nettbutikker", "Lagermedarbeider", "Kjøkkenmontør",
                  "Vi søker en lagersjef", "IT-konsulent"):
        _, bd = _score(title, "<p>Vi søker deg.</p>")
        assert bd["occupation_category_bonus"]["points"] == 0, title


def test_place_names_resolve_to_their_tier_municipality():
    """2026-10-22 live: "VIK I SOGN" x3, KAUPANGER, GAUPNE got the Vestland 7
    instead of Sogn's 15; Bergen suburbs (Fyllingsdalen, Nesttun, Isdalstø...,
    ~160 rows) 7 instead of 10. Names are from the official postal registry."""
    for place, want in [
        ("Vik i Sogn", 15), ("VIK I SOGN", 15), ("Kaupanger", 15), ("Gaupne", 15), ("Flåm", 15),
        ("Fyllingsdalen", 10), ("Nesttun", 10), ("Isdalstø", 10), ("Laksevåg", 10), ("Kokstad", 10),
        ("Lonevåg", 10), ("Os", 10),
    ]:
        for county in ("Vestland", "VESTLAND"):
            _, bd = _score("Lagermedarbeider", "<p>Vi søker deg.</p>", municipal=place, county=county)
            assert bd["location_bonus"]["points"] == want, place


def test_place_name_aliases_need_county_vestland_and_leave_others_alone():
    # "Os" is a place name elsewhere too (Innlandet) - no alias outside Vestland.
    _, bd = _score("Lagermedarbeider", "<p>Vi søker deg.</p>", municipal="Os", county="Innlandet")
    assert bd["location_bonus"]["points"] == 0
    _, bd = _score("Lagermedarbeider", "<p>Vi søker deg.</p>", municipal="Kaupanger", county=None)
    assert bd["location_bonus"]["points"] == 0
    # A Vestland place outside both tiers is still the plain Vestland 7.
    _, bd = _score("Lagermedarbeider", "<p>Vi søker deg.</p>", municipal="Sandane", county="Vestland")
    assert bd["location_bonus"]["points"] == 7
    # Official names are untouched.
    _, bd = _score("Lagermedarbeider", "<p>Vi søker deg.</p>", municipal="Sogndal", county="Vestland")
    assert bd["location_bonus"]["points"] == 15


def test_sogn_place_name_is_local_for_the_relocation_penalty():
    """A part-time Kaupanger post is local (Sogndal): no relocation penalty."""
    _, bd = _score("Lagermedarbeider", "<p>Vi søker deg.</p>", municipal="Kaupanger", county="Vestland",
                   extent_percent=50)
    assert bd["relocation_worthiness_penalty"]["points"] == 0
    _, bd = _score("Lagermedarbeider", "<p>Vi søker deg.</p>", municipal="Fyllingsdalen", county="Vestland",
                   extent_percent=50)
    assert bd["relocation_worthiness_penalty"]["points"] == -40


def test_lead_is_a_role_word_not_the_verb():
    """2026-10-22: "lead " matched "Want to lead multidisciplinary engineering…" /
    "Ready to lead some of Elkem's …" and, needing a trailing space, missed a
    title-final Lead ("Information Security Lead", "Category Planning Lead")."""
    for title in ("Information Security Lead", "Category Planning Lead", "Lead Engineer", "Tech Lead (hands-on)",
                  "Avdelingsleiar SFO - Ytre Arna skule", "Avdelingsleiar psykisk helseteam"):
        _, bd = _score(title, "<p>Vi søker deg.</p>")
        assert bd["senior_penalty"]["matched"]["senior_title"] is True, title
    for title in ("Want to lead multidisciplinary engineering in robotics?", "Ready to lead some of Elkem's projects?",
                  "Misleading title", "Leadership program"):
        _, bd = _score(title, "<p>Vi søker deg.</p>")
        assert bd["senior_penalty"]["matched"]["senior_title"] is False, title


def test_title_whitespace_is_normalised_like_hard_blocks():
    """2026-10-22: scoring only .lower()-ed the title while hard_blocks uses
    normalize_text; a non-breaking/double space defeated multi-word keywords."""
    for title in ("Team\xa0Lead til prosjekt", "Team  Lead til prosjekt", "IT\xa0support"):
        _, bd = _score(title, "<p>Vi søker deg.</p>", profile="it")
        if "lead" in title.lower():
            assert bd["senior_penalty"]["matched"]["senior_title"] is True, repr(title)
        else:
            assert bd["track_it_support"]["matched"] == ["it support"], repr(title)


def test_vikariat_two_year_and_long_month_forms_count_as_long():
    """2026-10-22: "100 % vikariat i to år" and "80% stilling i 2 år" (live) were
    charged the short-vikariat relocation penalty; the nearby noise forms must not
    count ("binding i 2 år i denne stillingen", "minst 2 års erfaring")."""
    def short(desc):
        _, bd = _score("Konsulent", desc, municipal="Oslo", county="Oslo", extent_percent=100,
                       engagement_type="Vikariat")
        return bd["relocation_worthiness_penalty"]["matched"]["short_vikariat"]

    assert short("<p>Vi søker fagkonsulent til 100 % vikariat i to år.</p>") is False
    assert short("<p>Det er en 80% stilling i 2 år.</p>") is False
    assert short("<p>Et 2 års vikariat som seniorrådgiver.</p>") is False
    assert short("<p>Engasjementet varer i 24 måneder.</p>") is False  # "engasjement" + 24 måneder
    assert short("<p>Bonus ved binding i 2 år i denne stillingen.</p>") is True
    assert short("<p>Stillingen krever minst 2 års erfaring.</p>") is True
    assert short("<p>Vi har barn fra 1-2 år og stillingen er ledig.</p>") is True
    assert short("<p>Vi søker en vikar.</p>") is True


def test_vikar_and_deltid_title_words_add_no_warehouse_points_or_relevance():
    """2026-10-22, user: "Не треба, якщо вікарь менше року часу" (and he wants 100%
    extent). A bare vikar/deltid TITLE word used to give +6 and open warehouse
    relevance for ~1000 school/kindergarten/shop ads; a real warehouse keyword
    still does."""
    for title in ("Tilkallingsvikar barnehage", "Vikariat som assistent", "Butikkmedarbeider deltid"):
        _, bd = _score(title, "<p>Vi søker en blid person.</p>")
        assert bd["track_general_entry_level"]["points"] == 0, title
        assert bd["context_gate"]["matched"] is True, title  # not relevant
    # vikar + a real warehouse word: counted once for the body/title keyword, not for vikar
    _, bd = _score("Vikar lagermedarbeider", "<p>Vi søker en blid person.</p>")
    assert bd["track_general_entry_level"]["points"] == 12  # lagermedarbeider body + title
    assert bd["track_general_entry_level"]["matched"] == ["lagermedarbeider"]
    assert bd["context_gate"]["matched"] is False


def test_it_profile_penalises_only_five_plus_years_warehouse_keeps_any_mention():
    """2026-10-22, user: «Звідки взагалі цей штраф у айті? Втф?» - he has ~4.5 years of
    IT support, so a 1-4 year requirement must not cost -10 in the IT profile. The
    warehouse profile keeps the old any-mention penalty."""
    def years(desc, profile):
        _, bd = _score("Servicedesk-medarbeider", desc, profile=profile)
        return bd["senior_penalty"]["points"], bd["senior_penalty"]["matched"]["years_required"]

    for desc in (
        "Du har minimum 3 års erfaring fra IT-support.",
        "Vi ønsker 2-4 års erfaring.",            # range: lower bound 2
        "Du har 3 til 5 år erfaring fra drift.",  # range: lower bound 3
        "Du har 2–3 års erfaring.",
        "Du har flere års erfaring fra IT.",      # vague: no number, no IT penalty
        "Krav: 4+ years of experience.",
    ):
        assert years(desc, "it") == (0, False), desc
        assert years(desc, "warehouse") == (-10, True), desc  # unchanged
    for desc in (
        "Du har minimum 5 års erfaring fra IT-support.",
        "Du har 5-7 års erfaring.",
        "Krav: 5+ years of experience.",
        "Du har minimum 2 års erfaring. I tillegg minimum 6 års erfaring fra drift.",  # largest number counts
    ):
        assert years(desc, "it") == (-10, True), desc
        assert years(desc, "warehouse") == (-10, True), desc


def test_english_years_requirement_forms_without_a_plus_sign():
    """2026-12-01: the English pattern demanded a "+" ("5+ years"), so these slipped
    past: plain "5 years of experience", the curly-apostrophe "15 years’ experience", an
    adjective before "experience" and an en-dash range (lower bound counts)."""
    def years(desc, profile="it"):
        _, bd = _score("Servicedesk-medarbeider", desc, profile=profile)
        return bd["senior_penalty"]["points"]

    for desc in (
        "You have minimum 5 years of experience in IT operations.",
        "At least 15 years’ experience working with accounts.",
        "5+ years of technical experience in software development.",
        "6–9 years of experience.",
        "You have 5 to 7 years of relevant experience.",
    ):
        assert years(desc) == -10, desc
    assert years("You have 3 years of experience.") == 0          # below the IT threshold ...
    assert years("You have 3 years of experience.", "warehouse") == -10  # ... but any mention counts in wh
    for desc in (
        "With over 75 years of experience we are a leading supplier.",
        "We have 40 years of experience in the industry.",
        "More than 20 years of experience in the market.",
        "Up to 2 years of experience is fine for this trainee programme.",
        "5 years of experience is a plus.",
        "No more than 5 years of experience.",
    ):
        assert years(desc, "warehouse") == 0, desc


def test_years_requirement_written_with_a_number_word_or_a_compound_erfaring():
    """2026-11-03 flag: Forbrukertilsynet 'IKT-drift' (score_it 56) required
    'minimum fem års relevant arbeidserfaring innen nettverk' - a number WORD and
    words between 'års' and a compound '-erfaring' slipped past every digit form."""
    def years(desc, profile="it"):
        _, bd = _score("Servicedesk-medarbeider", desc, profile=profile)
        return bd["senior_penalty"]["points"]

    for desc in (
        "Du har minimum fem års relevant arbeidserfaring innen nettverk.",
        "Du har minst åtte års relevant erfaring fra drift.",
        "Du har 7-10 års ledererfaring.",
        "Du har tre til fem års relevant erfaring.",  # range with words: lower bound 3 -> below IT threshold
    ):
        expected_it = 0 if "tre til" in desc else -10
        assert years(desc) == expected_it, desc
        assert years(desc, "warehouse") == -10, desc
    # mirrors: below the IT threshold stays free, warehouse still penalises
    assert years("Du har minimum to års relevant arbeidserfaring.") == 0
    assert years("Du har minimum 2 års erfaring.") == 0
    assert years("Du har minimum to års relevant arbeidserfaring.", "warehouse") == -10
    # an age is not years of experience (cap 15)
    assert years("Du må være over 18 år, erfaring fra butikk er ønskelig.", "warehouse") == 0
    assert years("Alle som har fylt 18 år og har erfaring fra lager kan søke.", "warehouse") == 0
    # an upper bound is a junior programme, not a requirement
    assert years("Du har inntil tre års relevant arbeidserfaring.", "warehouse") == 0
    assert years("Du har maks 5 års erfaring.") == 0
    # negation and employer boilerplate still win
    assert years("Du trenger ikke fem års relevant arbeidserfaring.") == 0
    assert years("Vi har over tjue års erfaring i bransjen.", "warehouse") == 0


def test_source_tie_break_lists_facebook_and_nuu_after_every_feed_source():
    from scoring import _SOURCE_TIE_BREAK_PRIORITY as prio
    feeds = ("nav", "jobbnorge", "easycruit", "finn", "linkedin", "work.ua", "manual")
    for low in ("facebook", "nuu"):
        assert low in prio and all(prio[low] > prio[s] for s in feeds), low


def test_it_profile_context_bonuses_need_at_least_one_it_keyword_2026_12_01():
    """20 of the IT top 40 were rows with NO IT keyword, riding base + a quarter of the context
    bonuses (location, remote, English, entry-level). With zero IT match they get none; one weak
    IT keyword still keeps the old quarter."""
    body = "<p>We are a junior-friendly team. This is a fully remote role.</p>"
    s_none, bd = _score("Business Trainee", body, municipal="Sogndal", county="Vestland", language="en",
                        profile="it")
    assert bd["track_it_support"]["matched"] == []
    assert bd["context_gate"]["matched"] and s_none == 10  # base only, every context point removed
    s_weak, bd = _score("Business Trainee", body.replace("remote role.", "remote role. Brukerstøtte."),
                        municipal="Sogndal", county="Vestland", language="en", profile="it")
    assert bd["track_it_support"]["matched"] == ["brukerstøtte"]
    assert s_weak > 10 + 8  # 8 keyword points + a quarter of the 52 context points
    # warehouse profile is untouched by this rule
    s_wh, bd = _score("Business Trainee", body, municipal="Sogndal", county="Vestland", language="en")
    assert s_wh > s_none


def test_weak_it_keywords_count_when_the_title_names_it_2026_12_01():
    """Six Robotics "IT & Infrastructure Engineer" (user marked it interesting) had only
    troubleshooting + windows; the standalone word IT in the title keeps them counting."""
    body = "<p>Support endpoints across Linux, Windows and macOS. A structured approach to troubleshooting.</p>"
    _, bd = _score("IT & Infrastructure Engineer", body, profile="it")
    assert set(bd["track_it_support"]["matched"]) == {"windows", "troubleshooting"}
    assert bd["track_it_support"]["points"] == 16
    _, bd = _score("Electrical Shift Technician", body, profile="it")
    assert bd["track_it_support"]["points"] == 0
    _, bd = _score("Make it happen as a technician", body, profile="it")  # the pronoun is not the field
    assert bd["track_it_support"]["points"] == 0
