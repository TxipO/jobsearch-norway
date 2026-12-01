"""Regression tests for hard_blocks.py — each block category, plus the two
live false positives that shaped the current body-level regex (Otium's
conditional authorisation clause, and the far+low-extent block added
2026-07-17)."""

from db import strip_html
from hard_blocks import check_exclusion


def test_health_authorisation_title_blocked():
    excluded, reason = check_exclusion("Sykepleier", "Vi søker etter deg.")
    assert excluded
    assert "авторизація" in reason


def test_teaching_title_blocked():
    excluded, _ = check_exclusion("Lærer i matematikk", "")
    assert excluded


def test_academic_title_blocked():
    excluded, _ = check_exclusion("Stipendiat i sosiologi", "")
    assert excluded


def test_fagbrev_trade_title_blocked():
    excluded, _ = check_exclusion("Elektriker søkes", "")
    assert excluded


def test_licence_title_blocked():
    excluded, _ = check_exclusion("Bussjåfør", "")
    assert excluded


def test_laerling_title_blocked():
    """Fixed 2026-07-17: lærling used to grant a scoring BONUS; a Norwegian
    apprenticeship actually requires completed Vg1+Vg2 first, so it's a
    hard block now, same as fagbrev."""
    excluded, reason = check_exclusion("Lærling i service- og administrasjonsfaget", "")
    assert excluded
    assert "Vg" in reason

    excluded2, _ = check_exclusion("Ledige læreplassar i barne- og ungdomsarbeidarfaget", "")
    assert excluded2


def test_ordinary_it_support_title_not_blocked():
    excluded, reason = check_exclusion(
        "IT-support medarbeider", "Vi søker en engasjert person til vårt serviceteam."
    )
    assert not excluded
    assert reason is None


def test_conditional_authorisation_clause_not_blocked():
    """Live false positive (Otium bo- og velferdssenter tilkallingsvikar):
    'norsk autorisasjon kreves for søkere som er sykepleiere...' only
    requires it IF you happen to be a nurse, on a posting also open to
    assistants ('søker etter assistenter og helsepersonell')."""
    excluded, _ = check_exclusion(
        "Tilkallingsvikar",
        "Vi søker etter assistenter og helsepersonell. God opplæring gis. "
        "Norsk autorisasjon kreves for søkere som er sykepleiere, vernepleiere, "
        "eller helsefagarbeidere.",
    )
    assert not excluded


def test_direct_authorisation_requirement_blocked():
    excluded, _ = check_exclusion(
        "Nattevakt i hjemmet",
        "Du har 3-årig sykepleieutdanning, og har norsk autorisasjon som sykepleier.",
    )
    assert excluded


def test_doctor_compound_titles_blocked():
    """Live example, 2026-07-19 (user-flagged): 'Kommuneoverlege og
    fastlege' scored 16% and wasn't blocked — \\blege\\b/\\boverlege\\b
    don't match inside compounds (no internal word boundary)."""
    for title in ["Kommuneoverlege og fastlege", "Tilsynslege 70%", "Assisterende fylkeslege"]:
        excluded, reason = check_exclusion(title, "")
        assert excluded, f"{title!r} should be blocked"
        assert "медпрацівника" in reason


def test_doctor_compound_false_positives_not_blocked():
    """Live false-positive risk found auditing real matches: 'lege' as a
    substring inside unrelated words — a workplace name (legesenter,
    legeutdanning), an employer name (Leger Uten Grenser), or pure
    coincidence (samfunnsvitskaplege, Nynorsk for 'social-science',
    nothing to do with medicine)."""
    assert not check_exclusion("Helsesekretær", "70% stilling ved Frekhaug legesenter.")[0]
    assert not check_exclusion("Rådgiver ved Enhet for legeutdanning", "")[0]
    assert not check_exclusion("Giverassistent hos Leger Uten Grenser", "")[0]


def test_police_officer_ranks_blocked():
    """Live example, 2026-07-19 (user-flagged): 'Politibetjent 3/2/1'
    scored 10% and wasn't blocked at all — no police category existed."""
    for title in ["Politibetjent 3/2/1", "Politioverbetjent", "Politiførstebetjent - Vaktleder"]:
        excluded, reason = check_exclusion(title, "")
        assert excluded, f"{title!r} should be blocked"
        assert "Politihøgskolen" in reason


def test_police_policy_word_not_blocked():
    """'politikk' (policy) contains 'politi' as a substring but has
    nothing to do with the police — a bare 'politi' pattern would have
    false-matched this."""
    excluded, _ = check_exclusion("Vil du videreutvikle Norges KI-politikk?", "")
    assert not excluded


def test_civilian_police_org_role_not_blocked():
    """A civilian/administrative role at politiet (not a sworn officer
    rank) must not be blocked by title alone — too ambiguous, Norway does
    have civilian roles inside politiet."""
    excluded, _ = check_exclusion("Vil du bidra i politiets digitaliseringsreise?", "")
    assert not excluded


def test_maskinsjef_blocked():
    """Live example, 2026-07-19 (user-flagged): 'Ambulerende Maskinsjef
    på MF Petter Dass' requires a Sjøfartsdirektoratet marine engineer
    certificate — same category as styrmann/skipsfører already blocked."""
    excluded, reason = check_exclusion("Ambulerende Maskinsjef på MF Petter Dass", "")
    assert excluded
    assert "сертифікат" in reason


def test_juridisk_radgiver_blocked():
    """Live example, 2026-07-19 (user-flagged): 'Juridisk rådgiver' scored
    21% and wasn't blocked — 'jurist' pattern doesn't match the adjective
    'juridisk'. Description explicitly requires 'master i rettsvitenskap/
    cand.jur'."""
    excluded, reason = check_exclusion(
        "Juridisk rådgiver",
        "Dette må du ha for å være kvalifisert: master i rettsvitenskap/cand.jur",
    )
    assert excluded
    assert "право" in reason


def test_radgiver_juridisk_vikariat_still_blocked():
    """Reversed word order ('Rådgiver juridisk (vikariat)') is a real
    variant seen on Jobbnorge — must still be caught after the
    department-noun negative lookahead was added."""
    excluded, _ = check_exclusion("Rådgiver juridisk (vikariat)", "")
    assert excluded


def test_radgiver_juridisk_department_not_blocked():
    """code-review 2026-07-19: 'rådgiver juridisk' without the lookahead
    also matched a generalist advisor merely attached to a legal
    department ('Rådgiver juridisk seksjon'/'avdeling') — that role
    doesn't require a law degree, unlike 'Juridisk rådgiver' itself."""
    assert not check_exclusion("Rådgiver juridisk seksjon", "")[0]
    assert not check_exclusion("IT-rådgiver juridisk avdeling", "")[0]


def test_juridisk_faculty_and_subject_not_blocked():
    """Live false-positive risk: bare 'juridisk' would also match a
    workplace name ('Det juridiske fakultet') and a subject-matter
    descriptor on an unrelated role ('juridiske fag' on a librarian
    posting) — neither requires the role-holder to have a law degree."""
    assert not check_exclusion(
        "Vikariat som seniorkonsulent, Det juridiske fakultet", ""
    )[0]
    assert not check_exclusion("Universitetsbibliotekar - juridiske fag", "")[0]


def test_security_clearance_requirement_blocked():
    """Live example, 2026-07-18: Forsvaret cyber-defense posting requiring
    Norwegian security clearance — unreachable without citizenship."""
    excluded, reason = check_exclusion(
        "Cyberoperatør",
        "Du må kunne sikkerhetsklareres til HEMMELIG og NATO SECRET før tiltredelse.",
    )
    assert excluded
    assert "sikkerhetsklarering" in reason


def test_security_clearance_generic_disclaimer_not_blocked():
    """Live false-positive risk found auditing 164 real matches: a
    fylkeskommune boilerplate disclaimer ('enkelte stillinger vil kunne
    kreve sikkerhetsklarering' — SOME positions in the organization, not
    necessarily this one) appeared on completely unrelated postings
    (Tannpleier, Arealplanlegger, Prosjektledere) that have nothing to do
    with clearance. Uses "Arealplanlegger" here, not the real "Tannpleier"
    example — that title is independently health-authorisation-blocked,
    which would pass this test for the wrong reason."""
    excluded, _ = check_exclusion(
        "Arealplanlegger",
        "Det betyr at enkelte stillinger vil kunne kreve sikkerhetsklarering "
        "før eventuell tilsetting. Vi er en av landsdelens største arbeidsgivere.",
    )
    assert not excluded


def test_far_and_low_extent_blocked():
    """Added 2026-07-17: relocating outside Vestland for under 60% doesn't
    cover rent. Only fires when extent_percent is actually known."""
    excluded, reason = check_exclusion(
        "Butikkmedarbeider", "", county="Oslo", extent_percent=30
    )
    assert excluded
    assert "переїзд" in reason


def test_far_but_full_time_not_blocked():
    excluded, _ = check_exclusion(
        "Butikkmedarbeider", "", county="Oslo", extent_percent=100
    )
    assert not excluded


def test_far_but_unknown_extent_not_blocked():
    """Per the user's own steer ('не вгадаєш') — an unresolved percentage is
    shown, not hidden, even far from Vestland."""
    excluded, _ = check_exclusion(
        "Butikkmedarbeider", "", county="Oslo", extent_percent=None
    )
    assert not excluded


def test_low_extent_inside_vestland_not_blocked():
    excluded, _ = check_exclusion(
        "Butikkmedarbeider", "", county="Vestland", extent_percent=20
    )
    assert not excluded


def test_autorisasjon_etter_sikkerhetsloven_is_blocked():
    """Live gap found 2026-08-15: Brønnøysundregistrene's "Vi søker
    systemutviklere" (jobbnorge-305037) scored 46 and sat unblocked. The
    clearance category has existed since 2026-07-18, but its regex only knew
    the "sikkerhetsklarering" wording, and this ad uses the authorisation
    wording for the same law."""
    excluded, reason = check_exclusion(
        "Vi søker systemutviklere",
        "Du må kunne autoriseres for BEGRENSET etter sikkerhetsloven. Er du "
        "utenlandsk statsborger, skal autorisasjonsansvarlig hos oss vurdere om "
        "din tilknytning til hjemlandet utgjør en risiko knyttet til stillingen.",
    )
    assert excluded
    assert "sikkerhetsklarering" in reason


def test_enkelte_stillinger_boilerplate_still_not_blocked_for_autorisasjon():
    """The 2026-07-18 false-positive guard has to cover the wording added on
    2026-08-15 too: an employer-wide disclaimer that SOME posts may need
    authorisation is not a requirement of this particular job."""
    # Title is deliberately "Arealplanlegger" and not the "Tannpleier" named
    # in the 2026-07-18 audit note: Tannpleier is separately blocked as a
    # regulated health profession, so it can never prove anything about the
    # clearance guard.
    excluded, _ = check_exclusion(
        "Arealplanlegger",
        "Vi minner om at enkelte stillinger hos oss må kunne autoriseres for "
        "BEGRENSET etter sikkerhetsloven.",
    )
    assert not excluded


def test_security_clearance_named_level_blocked():
    """Live gap found 2026-09-21: a NAMED clearance level after
    "sikkerhetsklarering" (rather than one of the specific verb phrasings
    from the 2026-07-18/2026-08-15 rounds) slipped through — e.g.
    Skatteetaten's "du må inneha eller kvalifisere til sikkerhetsklarering
    på nivå hemmelig". Audit of 10,534 active ads found 12 such cases
    (Nordland fylkeskommune, PST, Utenriksdepartementet, Statens
    havarikommisjon, Skatteetaten among them), all genuine requirements."""
    bodies = [
        "Du må inneha eller kvalifisere til sikkerhetsklarering på nivå Hemmelig.",
        "For ansettelse i stillingen må sikkerhetsklarering på nivå HEMMELIG påregnes.",
        "Videre må du tilfredsstille kravene til sikkerhetsklarering for "
        "STRENGT HEMMELIG og NATO SECRET.",
    ]
    for body in bodies:
        excluded, reason = check_exclusion("Systemutvikler", body)
        assert excluded, body
        assert "sikkerhetsklarering" in reason, body


def test_security_clearance_named_level_generic_disclaimer_not_blocked():
    """The "enkelte stillinger" guard has to cover the 2026-09-21 named-level
    alternative too — an employer-wide disclaimer naming a level is still
    not a requirement of this particular job."""
    excluded, _ = check_exclusion(
        "Systemutvikler",
        "Enkelte stillinger vil kunne kreve sikkerhetsklarering på nivå hemmelig.",
    )
    assert not excluded


def test_eu_passport_requirement_blocked():
    """Live case 2026-08-15, user-flagged: "Norwegian speaker? Kick-start
    your international career in Greece!" (Jobs By Nordics AB) — a BPO
    recruiting ad for a job physically in Greece, not Norway, that slipped
    into the NAV feed and scored 47%."""
    excluded, reason = check_exclusion(
        "Norwegian speaker? Kick-start your international career in Greece!",
        "You hold a valid EU passport. Free flight to Greece, work from Athens.",
    )
    assert excluded
    assert "EU passport" in reason


def test_relocation_to_norway_not_blocked_by_eu_passport_check():
    """The check must key off the specific "EU passport" phrase, not any
    mention of relocation/moving — legitimate Norway-based employers do
    offer relocation packages to candidates moving TO Norway (e.g. Dignus
    Medical's psychiatrist postings, live corpus 2026-08-15)."""
    excluded, _ = check_exclusion(
        "Specialist Psychiatrist – Western Norway",
        "We offer a generous relocation package and support with finding "
        "housing for candidates moving to Norway from abroad.",
    )
    assert not excluded


def test_truckforerbevis_hard_requirement_blocked():
    """Live case, real corpus 2026-08-26: "Vi trenger lagermedarbeidere med
    truckførerbevis" — body says "truckførerbevis t1-t4 er et krav", an
    unambiguous hard requirement with no training offered."""
    excluded, reason = check_exclusion(
        "Vi trenger lagermedarbeidere med truckførerbevis",
        "Erfaring fra lager eller truckkjøring. Truckførerbevis t1-t4 er et krav. Du må kunne kommunisere på norsk.",
    )
    assert excluded
    assert "truckførerbevis" in reason.lower()


def test_truckforerbevis_soft_mention_not_blocked():
    """The dominant real phrasing — "er en fordel, men ikke et krav" — must
    NOT block. Measured live: ~92/112 truckfør*-vacancies use this or
    similar soft/optional phrasing."""
    excluded, _ = check_exclusion(
        "Produksjonsmedarbeider",
        "Truckførerbevis er en fordel, men ikke et krav. God fysisk form er ønskelig.",
    )
    assert not excluded


def test_truckforerbevis_role_title_blocked():
    """A "Truckfører" role title structurally needs the certificate to do
    the job at all, regardless of body phrasing."""
    excluded, reason = check_exclusion("Truckfører Vestby", "Bli med i et godt arbeidsmiljø.")
    assert excluded
    assert "truckførerbevis" in reason.lower()


def test_truckforerbevis_training_offered_overrides_hard_requirement():
    """User-requested override 2026-08-26: "якщо вони вказують, що будуть
    навчати на місці прям - тоді проходить" — training offered must save
    even an otherwise-hard requirement from being blocked."""
    excluded, _ = check_exclusion(
        "Lagermedarbeider",
        "Truckførerbevis er et krav, men opplæring vil bli gitt til rett kandidat.",
    )
    assert not excluded


def test_truckforerbevis_distant_generic_training_does_not_override():
    """Live bug found 2026-08-26 (user spot-checked and found no on-topic
    training mention on 2 of 3 "training offered" results): the override
    used to search the whole body, so an unrelated "Full opplæring vil bli
    gitt" onboarding sentence — far from the actual truckførerbevis
    requirement — silently saved the vacancy from a real block. Real case:
    "Truckfører med T4 erfaring" lists "Truckførerbevis T1–T4" as a
    qualification, then a generic training sentence ~276 chars later talks
    about onboarding in general, not the certificate."""
    excluded, reason = check_exclusion(
        "Truckfører med T4 erfaring",
        "Søker motiverte lagermedarbeidere med truckførerbevis til oppdrag. "
        "Kvalifikasjoner: Truckførerbevis T1-T4. Du kan kommunisere på norsk. "
        "Du trives med fysisk arbeid og høyt tempo. Du er fleksibel og pålitelig. "
        "Erfaring fra lager er en fordel, men motivasjon og arbeidsvilje er viktigst. "
        "Opplæring vil bli gitt.",
    )
    assert excluded
    assert "truckførerbevis" in reason.lower()


def test_truckforerbevis_requirement_heading_with_separate_soft_bullet_blocked():
    """Live case, user-flagged 2026-08-29 (CargoNet "Terminalarbeider/
    Maskinfører"): the mandatory framing is a "Kvalifikasjoner:" HEADING,
    the certificate is its OWN bullet with no verb of its own, and a
    softener sits in a DIFFERENT, later bullet about a more advanced
    sub-class — none of that may cancel the base requirement. Needs
    db.strip_html()'s block-tag-to-newline behavior to see the bullet
    structure at all."""
    html = (
        "<p>Arbeidsoppgaver</p>"
        "<ul><li>Lasting/lossing av containere (truckførerbevis T8)</li></ul>"
        "<p>Kvalifikasjoner</p>"
        "<ul><li>Truckførerbevis T8 (T8.4 er en fordel men ikke et krav)</li>"
        "<li>Du er vant med bruk av dataverktøy</li></ul>"
    )
    excluded, reason = check_exclusion(
        "Terminalarbeider/ Maskinfører, Bergen", strip_html(html),
    )
    assert excluded
    assert "truckførerbevis" in reason.lower()


def test_truckforerbevis_soft_bullet_under_requirement_heading_not_blocked():
    """A softener INSIDE the bullet itself still cancels the requirement
    even when the bullet sits under a "Kvalifikasjoner:" heading — the
    heading sets a default, an explicit "er en fordel, men ikke et krav"
    on the item itself overrides that default."""
    html = (
        "<p>Kvalifikasjoner</p>"
        "<ul><li>Erfaring fra lager er en fordel</li>"
        "<li>Truckførerbevis er en fordel, men ikke et krav</li></ul>"
    )
    excluded, _ = check_exclusion("Produksjonsmedarbeider", strip_html(html))
    assert not excluded


def test_truckforerbevis_bare_possession_phrasing_blocked():
    """Live case (Pecus "Full fart på lageret – vi trenger deg med T3!",
    user-flagged 2026-08-29): no "må ha"/"krav" verb anywhere, just plain
    possession framing ("som har truckførerbevis T3") — must still block,
    the old per-mention-verb-only rule missed this shape entirely."""
    excluded, reason = check_exclusion(
        "Full fart på lageret – vi trenger deg med T3!",
        "Vi søker først og fremst deg som har truckførerbevis T3 og god erfaring med å kjøre T3-truck.",
    )
    assert excluded
    assert "truckførerbevis" in reason.lower()


# --- Round 2 (2026-08-29): English headings, forklift-certificate (EN),
# engineering/trade titles, widened heading vocabulary --------------------

def test_english_requirements_heading_recognized():
    """Live case (ABB "Project Engineer - Automation", CNC operator,
    Instrumentation Technician — all English-language NAV listings from
    staffing agencies): "Requirements"/"Your background" headings weren't
    recognized at all before, so nothing in the ad was ever "in a required
    section" — a forklift-certificate bullet under one with no verb of its
    own went unblocked."""
    html = (
        "<p>Requirements</p>"
        "<ul><li>Forklift certificate</li></ul>"
    )
    excluded, reason = check_exclusion("Warehouse worker", strip_html(html))
    assert excluded
    assert "forklift" in reason.lower()


def test_forklift_certificate_english_hard_requirement_blocked():
    """Live case, user-flagged 2026-08-29: "Warehouse workers with forklift
    certificate" — NAV's own truckførerbevis check is Norwegian-only."""
    excluded, reason = check_exclusion(
        "Warehouse workers with forklift certificate",
        "We are looking for motivated warehouse workers with a valid forklift certificate. "
        "Desired qualifications: Valid forklift certificate T1–T4 is required.",
    )
    assert excluded
    assert "forklift" in reason.lower()


def test_forklift_certificate_english_soft_mention_not_blocked():
    excluded, _ = check_exclusion(
        "Terminal Tractor Operator",
        "A forklift license for T1, T2, and T4 is considered an advantage.",
    )
    assert not excluded


def test_engineering_discipline_title_blocked():
    """Live case, user-flagged 2026-08-29 (Brunvoll "Elektroingeniører",
    Safe Bemanning "Maskiningeniører") — a bachelor's/master's in the named
    discipline, not a bare "ingeniør" (see ENGINEERING_TITLE_PATTERNS'
    own comment for why bare "ingeniør" would wrongly catch "Overingeniør
    — Brukerstøtte IT")."""
    excluded, reason = check_exclusion("Elektroingeniører søkes", "")
    assert excluded
    assert "інженерн" in reason.lower()


def test_bare_ingenior_title_not_blocked():
    """Overingeniør — Brukerstøtte IT (49 in the live corpus) must stay
    visible — a bare "ingeniør"/"overingeniør" title says nothing about
    which discipline, and this one is an IT-support role."""
    excluded, _ = check_exclusion("Overingeniør - Brukerstøtte IT", "")
    assert not excluded


def test_industrimekaniker_automatiker_cnc_titles_blocked():
    """Added 2026-08-29 — these were already excluded from
    GENERAL_ENTRY_KEYWORDS as fagbrev-gated trades (scoring.py), but the
    matching hard_blocks title-block was never actually added."""
    for title in ("Industrimekaniker søkes", "Automatiker ved fabrikk", "CNC-operatør"):
        excluded, _ = check_exclusion(title, "")
        assert excluded, title


def test_widened_norwegian_heading_with_prefix_recognized():
    """Live case (Brunvoll): "Relevante kvalifikasjoner" (adjective prefix)
    wasn't recognized as a heading before — only the bare word — so a
    truckførerbevis bullet under it with no verb of its own went
    unblocked."""
    html = "<p>Relevante kvalifikasjoner</p><ul><li>Truckførerbevis T1-T4</li></ul>"
    excluded, reason = check_exclusion("Lagermedarbeider", strip_html(html))
    assert excluded
    assert "truckførerbevis" in reason.lower()


def test_explicit_hard_verb_overrides_optional_heading():
    """Live case (Warehouse forklift ad): the certificate sits under
    "Desired qualifications:" (an OPTIONAL heading), but the item itself
    says "is required" — an explicit hard verb in the clause must win
    regardless of which heading it's under."""
    html = (
        "<p>Desired qualifications</p>"
        "<ul><li>Valid forklift certificate T1–T4 is required</li></ul>"
    )
    excluded, _ = check_exclusion("Warehouse worker", strip_html(html))
    assert excluded


# --- Round 3 (2026-08-30, /fullreview deep Stage 4): Norwegian-compound
# title gaps found by comparing every leading-\b pattern against the live
# corpus — same class of bug as the sykepleier/lege compounds already
# documented above, just never checked for these specific words before.

def test_compound_driver_titles_blocked():
    """drosjesjåfør/taxisjåfør/betongbilsjåfør etc. — bare "sjåfør" has no
    leading \\b precisely so these compounds match."""
    for title in ("Drosjesjåfør søkes", "Taxisjåfør – Bergen", "Betongbilsjåfør",
                  "Varebilsjåfør søkes", "Kranbilsjåfør Klasse CE"):
        excluded, _ = check_exclusion(title, "")
        assert excluded, title


def test_compound_trade_titles_blocked():
    for title in ("Serviceelektriker søkes", "Anleggsrørlegger", "Aluminiumssveiser",
                  "Tungvognmekaniker", "Båtmekaniker"):
        excluded, _ = check_exclusion(title, "")
        assert excluded, title


def test_pet_groomer_frisor_compound_not_blocked():
    """Unlike the trade compounds above, "frisør" keeps its leading \\b —
    "hunde- og kattefrisør" (pet groomer) is a different profession, not
    the same hairdressing fagbrev."""
    excluded, _ = check_exclusion("Er du en lidenskapelig hunde- og kattefrisør?", "")
    assert not excluded


def test_compound_health_titles_blocked():
    for title in ("Avdelingsjordmor", "Kommunepsykolog", "Sykehusfarmasøyt", "Spesialbioingeniør"):
        excluded, reason = check_exclusion(title, "")
        assert excluded, title
        assert "авторизація" in reason


def test_compound_academic_titles_blocked():
    excluded, reason = check_exclusion("Doktorgradsstipendiat i lingvistikk", "")
    assert excluded
    assert "PhD" in reason or "магістр" in reason


def test_university_lektor_categorized_as_academic_not_pedagogical():
    """"Universitetslektor" requires a master's/PhD in the subject, not
    Norwegian pedagogical certification (godkjent lærerutdanning) — the
    two reasons aren't interchangeable, so this must land in the academic
    category, not TEACHING_TITLE_PATTERNS's bare "lektor"."""
    excluded, reason = check_exclusion("Universitetslektor i organisasjon og ledelse", "")
    assert excluded
    assert "PhD" in reason or "магістр" in reason


def test_k12_lektor_still_categorized_as_pedagogical():
    excluded, reason = check_exclusion("Lektor i matematikk ved en videregående skole", "")
    assert excluded
    assert "педагогічна" in reason


def test_compound_legal_titles_blocked():
    for title in ("Politiadvokat/politifullmektig", "Bistandsadvokat søkes",
                  "Arbeidsrettsjurist", "Virksomhetsjurist"):
        excluded, _ = check_exclusion(title, "")
        assert excluded, title


def test_compound_maritime_titles_blocked():
    excluded, _ = check_exclusion("Er du vår nye matros/lettmatros?", "")
    assert excluded


def test_compound_crane_operator_title_blocked():
    excluded, _ = check_exclusion("Riggmann og tårnkranfører", "")
    assert excluded


# --- English-language ads (user-flagged queue, 2026-09-02) -----------------
# Six of ten flagged vacancies that day were English staffing-agency ads for
# fagbrev-gated trades. The whole title list was Norwegian-only apart from one
# ad-hoc "instrumentation technician", so "Experienced Electricians Wanted"
# sailed past a block that catches "elektriker". NAV carries 341 active
# English ads, so this was a standing hole, not an edge case.

def test_english_trade_titles_blocked():
    for title in (
        "Experienced Electricians Wanted – Bergen – Join Our Team",
        "Plumber / Plumbing Installer - Plumbing & Heating",
        "Experienced Carpenters Wanted – Bergen",
        "Pipefitter / Welder in the western part of Norway",
        "Skilled Sheet Metal Workers – Bergen",
        "Steel Fixer / Concrete Worker / BAS",
        "3/3 rotation - Industrial Maintenance Mechanic - long-term position",
        "Bricklayers Wanted – Bergen – Competitive Salary",
    ):
        excluded, reason = check_exclusion(title, "")
        assert excluded, title
        assert "fagbrev" in reason


def test_english_trade_titles_do_not_overmatch():
    """`\bmechanic\b` must not swallow "mechanical engineer" (a different
    category with its own rule), and the word boundary is the only thing
    stopping it."""
    excluded, reason = check_exclusion("Mechanical Engineer - Process Industry", "")
    assert not excluded or "fagbrev" not in reason


def test_english_forklift_licence_requirement_blocks():
    """Live miss 2026-09-02: "Valid T4 forklift license" sat under the heading
    "We are looking for someone who has:" — neither the heading nor the
    English "valid" was recognised, so a forklift-certificate requirement read
    as ordinary prose."""
    body = (
        "Experienced Forklift Driver\n"
        "We are looking for someone who has:\n"
        "Valid T4 forklift license\n"
        "Previous experience operating forklifts\n"
    )
    excluded, reason = check_exclusion("Experienced Forklift Driver", body)
    assert excluded
    assert "forklift" in reason.lower() or "truckfører" in reason.lower()


def test_trailing_preference_does_not_soften_a_hard_requirement():
    """"Har gyldig truckførerbevis, gjerne T1-T4" requires the licence and
    merely prefers those classes — the trailing "gjerne" used to disarm the
    whole clause. Same scoping already applied to parenthesised qualifiers."""
    body = "Hva vi ser etter\nHar gyldig truckførerbevis, gjerne T1-T4\nErfaring fra lager\n"
    excluded, reason = check_exclusion("Lagermedarbeider", body)
    assert excluded
    assert "truckfører" in reason.lower()


def test_leading_softener_still_wins_over_trailing_qualifier():
    """The mirror case that must NOT flip: when the clause opens with a
    softener, a trailing "gjerne" is irrelevant — it stays optional."""
    body = "Kvalifikasjoner:\nDet er ønskelig at du har truckførerbevis, gjerne T1-T4\n"
    excluded, _ = check_exclusion("Lagermedarbeider", body)
    assert not excluded


# --- /fullreview deep audit fixes (2026-10-05) -----------------------------
# Every case below was reproduced with check_exclusion before the fix. The
# rule for this round: only NARROW false blocks of wanted jobs / fix logic
# bugs — nothing here widens a pattern (that needs live-DB measurement).

def test_looking_for_someone_who_sentence_is_not_a_heading():
    """Regression from dce4f32: the heading alternative `we are looking for
    someone who(?:\\s+\\w+)*` swallowed a whole one-line sentence, and
    iter_requirement_clauses skips headings — so the requirement inside it
    was never read."""
    excluded, reason = check_exclusion(
        "Warehouse worker",
        "We are looking for someone who must have a valid forklift certificate",
    )
    assert excluded
    assert "forklift" in reason.lower()


def test_looking_for_someone_who_colon_heading_still_a_heading():
    """The dce4f32 case itself keeps working: the same words WITH a colon
    are a heading, and the bullet under it is the requirement."""
    excluded, _ = check_exclusion(
        "Warehouse worker", "We are looking for someone who has:\nForklift certificate\n"
    )
    assert excluded


def test_security_clearance_negated_or_soft_not_blocked():
    bodies = [
        "Det stilles ikke krav til sikkerhetsklarering.",
        "Det er ikke krav om sikkerhetsklarering",
        "Stillingen vil ikke kreve sikkerhetsklarering",
        "Det er en fordel å inneha sikkerhetsklarering.",
        "Du trenger ikke å inneha sikkerhetsklarering.",
        "Sikkerhetsklarering på nivå hemmelig er ønskelig, men ikke et krav.",
    ]
    for body in bodies:
        assert not check_exclusion("Systemutvikler", body)[0], body


def test_security_clearance_some_positions_boilerplate_variants_not_blocked():
    """The employer-wide disclaimer guard used to know only the literal
    "enkelte stillinger"."""
    bodies = [
        "Noen stillinger kan kreve sikkerhetsklarering etter sikkerhetsloven",
        "For enkelte av stillingene er det krav om sikkerhetsklarering",
        "For visse stillinger er det krav til sikkerhetsklarering på nivå begrenset",
        "Noen av stillingene i Forsvaret krever sikkerhetsklarering.",
    ]
    for body in bodies:
        assert not check_exclusion("Systemutvikler", body)[0], body


def test_security_clearance_real_requirements_still_blocked_after_negation_guard():
    bodies = [
        "Stillingen krever sikkerhetsklarering på nivå HEMMELIG.",
        "Du må kunne sikkerhetsklareres.",
        # a negation in an EARLIER comma-segment must not disarm the match
        "Stillingen er ikke deltid, men krever sikkerhetsklarering på nivå hemmelig.",
        # "noen" far from "stilling" is not the employer-wide disclaimer
        "Vi søker noen til stillingen. Du må kunne sikkerhetsklareres.",
    ]
    for body in bodies:
        assert check_exclusion("Systemutvikler", body)[0], body


def test_security_clearance_pronoun_and_jfr_phrasings_blocked():
    """Kongsberg Defence 2026-10-27: a subject between "må" and "kunne", and
    "jfr."/"jf." instead of "etter" before "sikkerhetsloven"."""
    bodies = [
        "For å være aktuell kandidat til stillingen må du kunne sikkerhetsklareres "
        "og autoriseres jfr. Sikkerhetsloven.",
        "Vedkommende må kunne sikkerhetsklareres.",
        "Du må kunne autoriseres jf. sikkerhetsloven.",
        "Du må kunne autoriseres i henhold til sikkerhetsloven.",
    ]
    for body in bodies:
        excluded, reason = check_exclusion("Systemutvikler", body)
        assert excluded, body
        assert "sikkerhetsklarering" in reason, body


def test_security_clearance_pronoun_phrasing_hedged_not_blocked():
    bodies = [
        "Enkelte stillinger vil måtte kunne sikkerhetsklareres.",
        "Du trenger ikke å kunne sikkerhetsklareres.",
        "Det er en fordel at du kan autoriseres jfr. sikkerhetsloven.",
        "Stillingen krever ikke at du må kunne sikkerhetsklareres.",
    ]
    for body in bodies:
        assert not check_exclusion("Systemutvikler", body)[0], body


def test_security_clearance_krever_at_kan_blocked_and_hedged_not():
    """Eccera 2026-11-13: "krever at ... kan sikkerhetsklareres" (no "må")."""
    for body in [
        "Stillingen krever at den aktuelle kandidaten kan sikkerhetsklareres i Norge og NATO.",
        "Ansettelse forutsetter at du kan sikkerhetsklareres for nivå hemmelig.",
    ]:
        assert check_exclusion("Systemutvikler", body)[0], body
    for body in [
        "Enkelte stillinger kan kreve at du kan sikkerhetsklareres.",
        "Det er en fordel om du kan sikkerhetsklareres.",
        "Enkelte stillinger krever at du kan sikkerhetsklareres.",
        "Stillingen krever ikke at du kan sikkerhetsklareres.",
    ]:
        assert not check_exclusion("Systemutvikler", body)[0], body


def test_security_clearance_possibility_hedge_applies_to_the_definite_path_too_2026_12_01():
    """"Stillingen kan innebære arbeid ... som krever sikkerhetsklarering" (Senior Facility
    Manager, Strålevernsrådgiver) was blocked: only the stem path honoured _CLEARANCE_HEDGE_RE.
    Hedges that merely say WHEN the clearance runs ("ved behov", "dersom") still block - the
    candidate must be clearable either way."""
    for body in (
        "Stillingen kan innebære arbeid med informasjon og prosesser som krever sikkerhetsklarering.",
        "Stillingen kan innebære krav om sikkerhetsklarering etter sikkerhetsloven.",
    ):
        assert not check_exclusion("Rådgiver", body)[0], body
    for body in (
        "Aktuelle kandidater må derfor kunne sikkerhetsklareres ved behov.",
        "Den som tilsettes må kunne sikkerhetsklareres dersom stillingens oppgaver gjør dette nødvendig.",
        "Stillingen krever sikkerhetsklarering.",
    ):
        assert check_exclusion("Rådgiver", body)[0], body


def test_security_clearance_tilfredsstille_kravene_blocked_and_hedged_not():
    """NSM 2026-11-13."""
    for body in [
        "Videre må du tilfredsstille kravene til sikkerhetsklarering og autorisasjon "
        "på høyeste nivå. Det er en forutsetning at du som ansatt opprettholder din "
        "klarering gjennom hele ansettelsesløpet.",
        "Du må oppfylle kravene til sikkerhetsklarering.",
        "Det er en forutsetning at du opprettholder din klarering.",
    ]:
        assert check_exclusion("Systemutvikler", body)[0], body
    for body in [
        "Enkelte stillinger krever at du kan oppfylle kravene til sikkerhetsklarering.",
        "Det er en fordel at du kan tilfredsstille kravene til sikkerhetsklarering.",
        "Du trenger ikke tilfredsstille kravene til sikkerhetsklarering.",
    ]:
        assert not check_exclusion("Systemutvikler", body)[0], body


def test_clearance_phrasing_across_hard_line_breaks_blocked():
    body = ("Det er en forutsetning at du som\nansatt opprettholder din klarering gjennom hele\n"
            "ansettelsesløpet. Videre må du tilfredsstille\nkravene  til\nsikkerhetsklarering.")
    assert check_exclusion("Systemutvikler", body)[0]
    assert check_exclusion("Systemutvikler", "Du må oppfylle\nkravene til sikkerhetsklarering.")[0]


def test_norwegian_citizenship_only_blocked_and_soft_forms_not():
    for body in [
        "Du kan ikke inneha annet statsborgerskap enn norsk.",
        "Du kan ikke inneha noe annet statsborgerskap enn norsk.",
        "Du må være norsk statsborger.",
        "Det er krav om norsk statsborgerskap.",
        "Norsk statsborgerskap er et krav.",
        "Norsk statsborgerskap er en forutsetning for stillingen.",
        "Kvalifikasjoner:\n- Kun norsk statsborger\n- Førerkort klasse B",
        "Kun norske statsborgere kan søke.",
        "Du kan ikke inneha annet statsborgerskap\nenn norsk.",
        "You must be a Norwegian citizen.",
        "Norwegian citizenship is required.",
        # Corpus audit 2026-11-17 (real ads)
        "For ansettelse i etterretningstjenesten kan man ikke ha annet enn norsk statsborgerskap ved ansettelsestidspunktet.",
        "For å bli tilsett i etterretningstenesta kan du ikkje ha anna enn norsk statsborgarskap på tidspunktet du blir tilsett.",
        "Du må vere norsk statsborgar. Det krevst uttømmande politiattest dersom du blir innstilt.",
        "· Må være norst statsborger pga prosjekt for forsvaret.",
        "Kvalifikasjoner:\n- Gode norskkunnskaper\n- Norsk statsborgerskap\n- Plettfri vandel",
        "Erfaring med RTOS\nMulighet til å sikkerhetsklareres og norsk statsborgerskap.",
        "Du må være EØS-borger.",
        "Ansatte:\n- Gode samarbeidsevner\n- EU/EØS borger\n\nVi tilbyr:\n- fri bolig",
        "Candidates must hold Norwegian citizenship.",
        "Only Norwegian citizens may apply.",
    ]:
        excluded, reason = check_exclusion("Systemutvikler", body)
        assert excluded and "громадянство" in reason, body
    for body in [
        "Søkere kan ha ulikt statsborgerskap, uavhengig av statsborgerskap.",
        "Norsk statsborgerskap er ikke et krav.",
        "Ingen krav om norsk statsborgerskap.",
        "Du må være EØS-borger, eller ha gyldig arbeidstillatelse i Norge.",
        "Vi hjelper brukere som er norsk statsborger med å søke om pass.",
        "Norwegian citizenship is not required.",
    ]:
        assert not check_exclusion("Systemutvikler", body)[0], body


def test_authorisation_negated_or_soft_not_blocked():
    for body in [
        "Det er en fordel med autorisasjon som helsefagarbeider",
        "Ingen krav om autorisasjon som sykepleier",
    ]:
        assert not check_exclusion("Kontormedarbeider", body)[0], body


def test_generic_authorisation_without_health_context_not_blocked():
    """"Du må ha autorisasjon for tilgang til driftsmiljøet" is IT access
    rights (the user's own target field), not helsepersonelloven. Chosen
    fix: the generic krever/må-ha alternatives need a health-profession
    term within ~150 chars and may not be a "tilgang" clause."""
    for body in [
        "Du må ha autorisasjon for tilgang til driftsmiljøet",
    ]:
        assert not check_exclusion("IT-driftstekniker", body)[0], body


def test_generic_authorisation_with_health_context_still_blocked():
    excluded, _ = check_exclusion(
        "Assistent", "Vi søker helsepersonell. Du må ha norsk autorisasjon."
    )
    assert excluded


def test_eu_passport_negated_not_blocked():
    for body in ["No EU passport is required.", "An EU passport is not required."]:
        assert not check_exclusion("Customer Support", body)[0], body


def test_title_false_blocks_of_wanted_jobs_not_blocked():
    titles = [
        "Studiekonsulent ved Institutt for psykologi",
        "Produksjonsoperatør farmasøytisk industri",
        "Lagermedarbeider farmasøytisk grossist",
        "Advokatsekretær", "Advokatassistent",
        "Kontormedarbeider advokatfirma", "Resepsjonist advokatkontor",
        "Tannlegeassistent",
        "Vi lærer deg opp som lagermedarbeider",
        "Renholder ved ambulansestasjonen",
        "Lærlingansvarlig", "Rådgiver lærlingordning", "Lærlingkoordinator",
        "Fagansvarlig for lærlinger i helsearbeiderfag i kombinasjon med Bemanningssenteret",
        "Security Researcher", "Threat Researcher", "UX Researcher",
    ]
    for title in titles:
        assert not check_exclusion(title, "")[0], title


def test_title_narrowing_keeps_genuine_blocks():
    """Mirror of the test above: each narrowed pattern still blocks the real
    profession and its compounds."""
    titles = [
        "Psykolog", "Kommunepsykolog", "Farmasøyt", "Provisorfarmasøyt",
        "Advokat", "Advokatfullmektig", "Politiadvokat",
        "Tannlege", "Lærer", "Lærer på ungdomstrinnet", "Vi søker lærer til 5. trinn",
        "Ambulansearbeider", "Lærling", "Lærlinger søkes", "Lærling elektriker",
        "Vi søker motiverte lærlinger til våre avdelinger", "Blikkenslagerlærling",
        "Researcher", "Senior Researcher",
    ]
    for title in titles:
        assert check_exclusion(title, "")[0], title


def test_sentence_after_digit_is_split_so_benefits_do_not_soften_requirement():
    """"T4." used to stay glued to the next sentence (the splitter refused to
    split after a digit), so "fordeler" in "Vi tilbyr gode fordeler"
    softened the requirement."""
    excluded, _ = check_exclusion(
        "Lagermedarbeider", "Krav: truckførerbevis T4. Vi tilbyr gode fordeler."
    )
    assert excluded


def test_clause_split_keeps_dates_and_decimals_intact():
    from hard_blocks import iter_requirement_clauses
    clauses = [c for c, _ in iter_requirement_clauses(
        "Versjon 1.5 gjelder fra 31.12.2026. Neste setning"
    )]
    assert clauses == ["Versjon 1.5 gjelder fra 31.12.2026", "Neste setning"]


def test_fordel_matches_advantage_not_benefits():
    from hard_blocks import has_optional_marker
    for soft in ["det er en fordel", "truckførerbevis er fordelaktig", "fordelen er", "en konkurransefordel"]:
        assert has_optional_marker(soft), soft
    for hard in ["vi tilbyr gode fordeler", "oppgaver fordelt på teamet"]:
        assert not has_optional_marker(hard), hard


def test_benefit_headings_close_the_requirement_section():
    """A perk "Opplæring og truckførerbevis (T4)" under "Vi tilbyr deg:" /
    "Hos oss får du:" / "Om oss:" is something the employer GIVES; the
    headings used to be unrecognised, so the preceding "Kvalifikasjoner:"
    section stayed open and the line blocked the ad."""
    for heading in ["Vi tilbyr deg:", "Hos oss får du:", "Om oss:"]:
        body = f"Kvalifikasjoner:\nErfaring fra lager\n{heading}\nOpplæring og truckførerbevis (T4)\n"
        assert not check_exclusion("Lagermedarbeider", body)[0], heading


def test_title_and_body_are_unicode_and_whitespace_normalised():
    """Decomposed å/ø (NFD) and NBSP/double spaces silently defeated
    patterns with a precomposed letter or a literal space."""
    import unicodedata
    nbsp = chr(0xA0)
    nfd = unicodedata.normalize("NFD", "Sjåfør")
    assert nfd != "Sjåfør"
    assert check_exclusion(nfd, "")[0]
    assert check_exclusion(f"Instrumentation{nbsp}{nbsp}Technician", "")[0]
    assert check_exclusion("Lagermedarbeider", f"Krav:{nbsp}{nbsp}truckførerbevis{nbsp}T4")[0]
    # NBSPs must not hide the "Vi lærer deg opp" verb exemption either
    assert not check_exclusion(f"Vi{nbsp}lærer{nbsp}deg{nbsp}opp", "")[0]


def test_nynorsk_no_means_now_not_negation():
    """Nynorsk "no" = "now" (common in Vestland ads). Bare English "no" used
    to count as negation anywhere earlier in the clause, so these real
    requirements slipped through. (Wording uses the clearance phrasing the
    regex knows; Nynorsk spellings like "sikkerheitsklarering" are a
    separate, unmeasured widening and are NOT covered here.)"""
    for body in [
        "Vi søkjer no ein IT-konsulent som må kunne sikkerhetsklareres.",
        "Vi har no ledig stilling som krever sikkerhetsklarering på nivå hemmelig.",
        "Vi har nå ledig stilling som krever sikkerhetsklarering på nivå hemmelig.",
    ]:
        assert check_exclusion("IT-konsulent", body)[0], body


def test_english_negator_far_from_match_does_not_unblock():
    excluded, _ = check_exclusion(
        "Customer Support",
        "You will not be working from Norway and you must hold a valid EU passport.",
    )
    assert excluded


def test_english_negator_near_match_still_unblocks():
    for body in ["No EU passport is required.", "We do not require an EU passport."]:
        assert not check_exclusion("Customer Support", body)[0], body


def test_double_negative_firm_requirements_still_blocked():
    """Review 2026-10-05: any "ikke|uten|ingen" before the match counted as
    negation, so these FIRM requirements (the negation governs something
    else) passed; master blocked them."""
    for body in [
        "Søkere uten norsk autorisasjon som sykepleier vil ikke bli vurdert.",
        "Det er ikke mulig å tiltre stillingen uten autorisasjon etter sikkerhetsloven.",
    ]:
        assert check_exclusion("Kontormedarbeider", body)[0], body


def test_explicit_no_requirement_phrases_still_unblock():
    for body in [
        "Det stilles ikke krav til sikkerhetsklarering.",
        "Ikke krav om sikkerhetsklarering.",
        "Ingen krav om sikkerhetsklarering.",
        "Uten krav til sikkerhetsklarering.",
        "Stillingen vil ikke kreve sikkerhetsklarering.",
        "Sikkerhetsklarering er ikke nødvendig.",
        "Sikkerhetsklarering er ikke påkrevd.",
        "Du trenger ikke sikkerhetsklarering.",
        "Ikkje krav om sikkerhetsklarering.",
    ]:
        assert not check_exclusion("Systemutvikler", body)[0], body


def test_softener_for_another_claim_does_not_cancel_the_clearance_block():
    """Review 2026-10-05: the softener must be in the SAME sub-segment as the
    match — here "en fordel" qualifies Forsvaret experience, not the
    clearance."""
    body = "Du må kunne sikkerhetsklareres for hemmelig og det er en fordel med erfaring fra Forsvaret."
    assert check_exclusion("Systemutvikler", body)[0]
    # ... while a softener in the match's own segment keeps unblocking.
    assert not check_exclusion("Systemutvikler", "Sikkerhetsklarering på nivå hemmelig er ønskelig, men ikke et krav.")[0]
    assert not check_exclusion("Systemutvikler", "Det er en fordel å inneha sikkerhetsklarering.")[0]


import pytest  # noqa: E402

# 2026-10-22 live-corpus sweep: compound / Nynorsk / plural title gaps. Every
# title below was visible and unblocked before the widening.
_NEWLY_BLOCKED_TITLES = [
    # teachers (compounds the \blærer\b anchor missed)
    "Kontaktlærer på småtrinnet", "Grunnskolelærer 1.-7. trinn", "Norsklærer på 7.-10. trinn",
    "Faglærer", "Tilkallingsvikarer - grunnskolelærer", "Kulturskulelærar - Lavik",
    "Yrkesfaglærar, Teknologi og Industrifag", "Musikklærar ved Jondal skule", "Trasop skole - faglærere",
    "Fast lærerstilling", "Lærarstilling - tidsavgrensa", "Museumslektor - Historisk museum",
    "Allaskuvlalektor davvisámegiela", "Høyskolelektor innen administrative fag",
    # health
    "Tannlegar og tannpleiarar", "Spesialergoterapeut", "Kommunefysioterapeut",
    "Tenner & Trivsel søker engasjert assistenttannlege!", "Barnelege søkes til skjærgården", "Sjefslege",
    "WRK Medic søker leger!",
    # legal (Nynorsk)
    "Høgskulen på Vestlandet har ledig to 100% vikariat som juridisk rådgjevar",
    # hairdresser compound
    "Tilkallingsfrisør – 550 kr/timen",
    # maritime / driving instructors (licence)
    "Skipper (D5) – Fast stilling i passasjerdrift", "Båtførar i Skjærgårdstjenesten", "Maskinpasser",
    "Motormann/Maskinpasser søkes!", "Sjøvakt 2:2 turnus", "Pumpemann til Ro-Ro / Multi-Purpose fartøy",
    "Førstemaskinist", "Andremaskinist til skoleskipet MS Lofoten!",
    "Skipsførar til hurtigbåtane Bergen – Nordfjord – Sogn", "Trafikklærer klasse B", "Engasjerte trafikklærere søkes",
    "Bli med på laget - vi søkjer to trafikklærarar!",
]

# Look-alikes measured in the same sweep and deliberately NOT blocked.
_STILL_VISIBLE_TITLES = [
    "Hundefrisør-Fast stilling hos Hunter Spa & Grooming", "Hunde- og kattefrisør søkes",  # pet groomers
    "Kostholdspedagog", "Kateket / menighetspedagog",                    # \bpedagog stays narrow
    "Giverservice hos Stiftelsen Norsk Luftambulanse",                   # ambulanse stays narrow
    "Etterforsker", "Etterforsker - seksuelle overgrep",                 # forsker stays narrow
    "Vil du jobbe i et team som daglege ved en av Norges største legevakter?",  # bare "lege\b" rejected
    "Verver for Leger Uten Grensers julekampanje",                       # employer name
    "Tannlegeassistent vikariat", "Lærerassistenter (deltid) til skole og AKS/SFO søkes.",
    "Vi lærer deg opp som lagermedarbeider", "Solfanger kollektor selger",
    "Lagermedarbeider", "IT-konsulent",
]


@pytest.mark.parametrize("title", _NEWLY_BLOCKED_TITLES)
def test_compound_and_nynorsk_title_gaps_blocked(title):
    assert check_exclusion(title, "")[0], title


@pytest.mark.parametrize("title", _STILL_VISIBLE_TITLES)
def test_compound_widening_lookalikes_not_blocked(title):
    assert not check_exclusion(title, "")[0], title


def test_trafikklaerer_is_a_licence_block_not_a_teaching_block():
    """A driving instructor is not a K-12 teacher; the reason must say licence."""
    _, reason = check_exclusion("Trafikklærer klasse B", "")
    assert "права" in reason
    _, reason = check_exclusion("Kontaktlærer", "")
    assert "педагогічна" in reason


def test_new_lecturer_titles_are_academic_not_pedagogical():
    for title in ("Museumslektor - Historisk museum", "Allaskuvlalektor davvisámegiela", "Høyskolelektor innen fag"):
        _, reason = check_exclusion(title, "")
        assert "PhD" in reason, title


def test_security_clearance_english_blocked():
    """Live gap 2026-10-25: English-language ads were never caught. Six
    Robotics (Oslo defence drone-swarm company) "IT & Infrastructure
    Engineer" scored 54 and was visible with "All employees ... must be
    eligible for security clearance". Audit of 11,097 active ads: 19 new
    matches, all genuine (Six Robotics, UiA, IFE, Kongsberg Maritime, NTNU)."""
    bodies = [
        "All employees at Six Robotics must be eligible for security clearance.",
        "All employees are required to undergo a security clearance due to our "
        "close collaboration with the Norwegian Armed Forces.",
        "Employment is contingent upon the candidate's ability to obtain the "
        "required security clearance.",
        "In this role you will work with classified materials, security "
        "clearance and export control are both required for this position.",
    ]
    for body in bodies:
        excluded, reason = check_exclusion("Systemutvikler", body)
        assert excluded, body
        assert "sikkerhetsklarering" in reason, body


def test_security_clearance_english_disclaimers_not_blocked():
    """Vard ("may require ... security clearance"), Robotto ("certain
    positions may be subject to ..."), CERN (medical clearance — no
    "security") and an explicit "not required" must stay visible."""
    bodies = [
        "This employment may require a background check, or security clearance "
        "by the Norwegian National Security Authority.",
        "Certain positions may be subject to security-clearance or other "
        "eligibility requirements.",
        "The selected candidate must obtain medical clearance before a contract "
        "offer is confirmed.",
        "Previous authorization or clearance is not required.",
    ]
    for body in bodies:
        excluded, _ = check_exclusion("Systemutvikler", body)
        assert not excluded, body


def test_svalbard_vacancies_blocked_by_location_not_description():
    """TEMPORARY user decision 2026-10-27: Svalbard is hidden. Location only:
    NAV county 'SVALBARD', Jobbnorge county 'Svalbard' + municipal
    'Longyearbyen', and a digest row with no county (municipal only). A
    mainland ad merely mentioning Svalbard in its text must stay visible."""
    for kwargs in (
        {"county": "SVALBARD"},
        {"county": "Svalbard", "municipal": "Longyearbyen"},
        {"county": None, "municipal": "Longyearbyen"},
        {"municipal": "Ny-Ålesund"},
    ):
        excluded, reason = check_exclusion("IKT-konsulent", "Vi søker en konsulent.", **kwargs)
        assert excluded, kwargs
        assert "Шпіцберген" in reason, kwargs

    excluded, _ = check_exclusion(
        "IKT-konsulent", "Vi har kunder på Svalbard og i resten av landet.",
        county="VESTLAND", municipal="Bergen",
    )
    assert not excluded


def test_foreign_language_speaker_titles_blocked():
    """2026-11-03 flag: 'Svensktalende IT-support tekniker' (Sopra Steria) scored 36.
    The user speaks Russian/Ukrainian/English and is learning Norwegian - a role
    advertised for speakers of Swedish/Polish/German/... is impossible."""
    for title in (
        "Svensktalende IT-support tekniker",
        "Administrasjonsmedarbeider (polsktalende) – åpen søknad",
        "Sprichst du Deutsch? We are looking for a German-speaking Key Account Manager",
        "Norsk- og svensktalende kundeservice",
        "Ung og aktiv dame søker polsk-og norsktalende BPA-assistent",
        "French-speaking customer support agent",
    ):
        excluded, reason = check_exclusion(title, "")
        assert excluded, title
        assert "мова" in reason, title


def test_languages_the_user_speaks_are_not_blocked_by_speaker_titles():
    for title in (
        "Rullestolbruker søker norsk og ukrainsk/russisk talende assistenter",
        "Russisktalende kundeservice",
        "Engelsktalende IT-support",
        "Norsktalende kundebehandler",
        "English-speaking support agent",
        "Svensk kokk søkes til Bergen",  # nationality-ish, no "-talende": out of scope here
    ):
        excluded, _ = check_exclusion(title, "")
        assert not excluded, title


def test_bare_authorised_profession_bullet_blocked():
    """Vestre Viken IKT-rådgiver: title is IT, qualifications list opens with
    a bare 'Autorisert Radiograf'."""
    excluded, reason = check_exclusion(
        "IKT-rådgiver",
        "Kvalifikasjoner:\n- Autorisert Radiograf\n- Relevant tilleggsutdanning fra spesialisthelsetjenesten",
    )
    assert excluded and "авторизація" in reason


def test_authorised_profession_soft_or_employer_not_blocked():
    # Known limit: "autorisert sykepleier eller IKT-utdanning" is dropped via the "eller" lookahead.
    for body in [
        "Det er en fordel om du er autorisert radiograf",
        "Autorisert sykepleier eller IKT-utdanning",
        "Vi er autorisert lærebedrift",
        "Norsk autorisasjon kreves for søkere som er sykepleiere.",
    ]:
        assert not check_exclusion("IKT-rådgiver", body)[0], body


def test_offentlig_godkjent_profession_blocked():
    """Ahus Rådgiver IKT: bare bullet 'Offentlig godkjent sykepleier' — the legal
    synonym of 'autorisert' — shares the autorisert pattern and guards."""
    for body in [
        "Kvalifikasjoner:\n- Offentlig godkjent sykepleier\n- Erfaring fra IKT",
        "Du har offentlig godkjenning som sykepleier",
        "Du er offentlig godkjent som radiograf",
    ]:
        excluded, reason = check_exclusion("Rådgiver IKT", body)
        assert excluded and "авторизація" in reason, body


def test_offentlig_godkjent_profession_soft_not_blocked():
    for body in [
        "Det er en fordel om du er offentlig godkjent sykepleier",
        "Offentlig godkjent sykepleier eller IKT-utdanning",
        "Offentlig godkjent sykepleier/IKT-utdanning",
        "Offentlig godkjent sykepleier, eller annen relevant utdanning",
        "Offentlig godkjent sykepleier, radiograf eller tilsvarende",
        "Offentlig godkjent sykepleier for søkere som har helsefaglig bakgrunn",
        "Offentlig godkjent sykepleier for deg som har helsefaglig bakgrunn",
        "Fortrinnsvis offentlig godkjent sykepleier",
        "Offentlig godkjent sykepleier, men ufaglærte kan også søke",
        "Vi er en offentlig godkjent lærebedrift",
    ]:
        assert not check_exclusion("IKT-rådgiver", body)[0], body
