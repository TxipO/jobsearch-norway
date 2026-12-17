"""Rule-based match scoring for vacancies against profile/profile.md.

Keyword-based first pass (cheap, runs on every vacancy). An LLM-based second
pass over the top candidates is a later stage — see profile/cv-reference.md
and the project plan discussed with the user. Every rule here traces back to
a decision made with the user on 2026-07-16—2026-07-17 (see the
jobsearch-norway-profile memory file); don't add a signal here without a
matching entry there.
"""

import functools
import hashlib
import json
import re
from pathlib import Path

from db import strip_html
from hard_blocks import REQUIREMENT_VERB_RE, has_optional_marker, iter_requirement_clauses
from textnorm import normalize_text

# --- Track A: IT-support / helpdesk / servicedesk --------------------------
# Backed by 3+ years of real experience (Verna, PUMB, freelance repair).
# Keywords collected from real Norwegian IT-support postings, see
# profile/cv-reference.md section 6. This is the user's stated preference,
# so it carries the highest per-hit weight.
IT_SUPPORT_KEYWORDS = [
    "it-support", "it support", "brukerstøtte", "servicedesk", "service desk",
    "helpdesk", "help desk", "supportkonsulent", "it-konsulent",
    # "ikt-konsulent" added 2026-10-18: 3 visible titles, all real IT roles
    # ("ID 2487 IKT-konsulent innan drift, informasjonssikkerheit og beredskap"
    # scored only 33). "ikt konsulent" matches nothing live, so not added.
    "ikt-konsulent",
    "1. linje", "1.linje", "førstelinje", "2. linje", "2.linje", "andrelinje",
    "3. linje", "3.linje", "tredjelinje",
    "feilsøking", "troubleshooting", "on-site support",
    "windows", "microsoft 365", "office 365", "active directory", "azure ad",
    "entra id", "client management", "servicenow", "jira service", "topdesk",
    "ticketing", "teknisk support", "teknisk brukerstøtte",
    # Added 2026-08-16: job-title compounds for the exact roles being applied
    # to (Duell "Supportmedarbeider", Tieto "supportspesialist") — both
    # scored via unrelated body-text keywords, and Tieto matched nothing at
    # all (0/40 on the support track for a pure support vacancy). Kept to
    # narrow compounds deliberately: bare "kundestøtte"/"feilsøke" were
    # tried and reverted — they pulled in a bike mechanic, a Fast Food
    # Service technician, and a telemarketer (audited 2026-08-16).
    "supportspesialist", "supportmedarbeider",
    # 2026-12-01: English role titles with no body text (LinkedIn rows) scored 10-12 with
    # zero IT match. All 5 visible rows holding either phrase are genuine IT-support roles
    # ("Desktop Support Engineer" x4, "Information Technology Support Specialist").
    "desktop support", "information technology support",
]

# Subsets of IT_SUPPORT_KEYWORDS used by the gate in score_vacancy(): support-line
# words that also mean "first line" in non-IT work, and generic tool/skill words
# that do not by themselves show a support role.
LINE_LEVEL_KEYWORDS = {
    "1. linje", "1.linje", "førstelinje", "2. linje", "2.linje", "andrelinje",
    "3. linje", "3.linje", "tredjelinje",
}
IT_WEAK_CONTEXT_KEYWORDS = {"windows", "microsoft 365", "office 365", "feilsøking", "troubleshooting"}
# Words that never open IT relevance on their own or in pairs with each other
# (2026-10-22): "teknisk support" is mostly NOT a support role. Of the 77 active
# rows containing it, 57 (74%) carry only Jobbnorge's boilerplate (below) and of
# the other 20 most are field-service / sales / reception ads ("Vil du være med å
# utvikle teknologi…" 29 -> field service, "Elkjøp … Service Advisor", "Kristiania
# søker eksamensvakter"); paired with "feilsøking" it still reached the relevance
# bar. It counts again with any other IT keyword, or when the TITLE names it.
# 2026-12-01: the other weak-context words (windows, microsoft 365, office 365) join
# the set. Measured on 35 visible rows whose ONLY IT keyword was one of them: barnehage /
# skole / kultur / administrasjon ads ("Microsoft 365" in a skills list) scored 18-23 in
# the IT profile, and "Electrical Shift Technician" (troubleshooting + windows) 36.
IT_ALONE_ZERO_KEYWORDS = {"teknisk support"} | IT_WEAK_CONTEXT_KEYWORDS
# The standalone, capitalised word IT in a TITLE ("IT & Infrastructure Engineer", "Rådgiver IT")
# names the field, so windows/troubleshooting there are real IT (2026-12-01: the only two visible-
# or-not rows whose sole keywords were weak and whose title carried it were exactly such roles,
# one of them in the user's control set). Case-sensitive so the pronoun "it" never matches.
IT_WORD_TITLE_RE = re.compile(r"(?<![\w-])IT(?![\w-])")
# Jobbnorge's application-form boilerplate ("anbefaler vi at du tar kontakt med
# teknisk support hos Grade Jobbnorge", and the "i forbindelse med utfylling av
# søknaden" variant): the technical support of the portal, not of the job.
# Matched on all 58 live rows carrying it, 0 stragglers (measured 2026-10-22).
_JOBBNORGE_BOILERPLATE_RE = re.compile(
    r"teknisk support\s+(?:hos\s+grade\s+jobbnorge|i\s+forbindelse\s+med\s+utfylling\w*)"
)

# The user's target role family (2026-10-18: hybrid support + drift in a small
# organisation), TITLE-ONLY. Measured on the live corpus: LinkedIn rows have no
# description, so "IT-tekniker" (Bergen) and "IT-driftstekniker – server,
# nettverk og IT-infrastruktur" scored 12 with zero IT match. In the BODY these
# words are noise ("jobbe sammen med ikt-tekniker" in a lærling ad,
# "systemadministrator eller superbruker" in an HR-system ad), and bare
# "driftstekniker" is facilities work in 19 of 20 active titles (electro,
# buildings, medical gas, warehouse) — only the IT- compound is kept.
IT_TARGET_TITLE_KEYWORDS = [
    "it-medarbeider", "it medarbeider", "ikt-medarbeider", "ikt medarbeider",
    "it-tekniker", "it tekniker", "ikt-tekniker",
    "it-driftstekniker", "it-drift", "ikt-drift",
]
# Anchored at a word start: the plain substring test also matched "Kredit
# medarbeider" / "Audit medarbeider" ("it medarbeider" inside the word). No live
# title was affected (4 active titles match, 0 with a letter before the match),
# so this is hardening, checked 2026-10-18.
IKT_TITLE_RE = re.compile(r"(?<![a-zæøåäö])ikt(?![a-zæøåäö])")
IT_TARGET_TITLE_RE = re.compile(
    "(?<![a-zæøåäö])(?:" + "|".join(re.escape(kw) for kw in IT_TARGET_TITLE_KEYWORDS) + ")"
)

# --- Track B: general entry-level (production / warehouse / logistics) -----
# Retargeted 2026-08-18 — user explicitly rejected retail/shop-assistant and
# restaurant/hotel work ("вакансії продавця теж нахуй, я не буду"; їдальні/
# ресторани/готелі/магазини "в останню чергу"), overriding the 2026-07-17
# rationale below this list used to cite (Miniso retail experience). Retail
# keywords (butikkmedarbeider/selger/salg/resepsjon(ist)/retail/receptionist/
# sales assistant/shop assistant) removed. Replaced with production/
# warehouse/logistics terms backed by the same real experience angle (Verna:
# delivery, install, on-site tech service) plus the user's own steer toward
# factory/warehouse work. Each addition checked against the live corpus
# first (same discipline as the REMOTE_KEYWORDS fixes): "matproduksjon" and
# "varemottak" were tried and DROPPED — both are generic enough to appear
# constantly in kitchen/restaurant/café job ads ("Kokk", "kjøkkensjef",
# "tilkallingsvikar på kjøkkenet"), exactly the category just rejected.
# "industrimekaniker" was also dropped — it's itself a fagbrev-gated
# skilled trade (same class as elektriker/tømrer in hard_blocks.py), not an
# entry-level role; scoring it up would fight hard_blocks' own judgment on
# lookalike titles.
GENERAL_ENTRY_KEYWORDS = [
    "kundeservice", "kundebehandling", "lagermedarbeider", "logistikk",
    "ekstrahjelp", "sommerjobb", "montør", "vaktmester",
    "teknisk service", "customer service", "warehouse",
    "produksjonsmedarbeider", "produksjonsarbeider", "prosessoperatør",
    # Nynorsk twins (2026-12-01): "Produksjonsmedarbeidar" matched nothing.
    "produksjonsmedarbeidar", "produksjonsarbeidar", "lagermedarbeidar",
    "maskinoperatør", "lagerarbeid", "logistikkoperatør",
    "terminalarbeid", "pakkeri",
]
# "truckfører"/"truckførerbevis" removed 2026-08-29 — the user isn't
# pursuing the certificate independently (see hard_blocks.py's
# TRUCKFORERBEVIS block, added 2026-08-26), so a mention of it, soft or
# hard, is never actually a point in the vacancy's favor; a hard
# requirement is now a full exclusion, and a soft mention shouldn't earn a
# bonus for a certificate the user doesn't have either.
#
# "vikar"/"deltid" were moved OUT to a title-only list
# 2026-08-29 — same "bare word needs to describe the position itself, not
# just appear somewhere in the body" lesson as junior/trainee
# (ENTRY_LEVEL_TITLE_KEYWORDS above). Live audit: "vikar" matched 2377
# active ads' bodies but only 39% also had it in the title — the rest was
# generic HR boilerplate ("midlertidig engasjerte eller vikarer som har
# vært...", a legal-notice paragraph) or employee-benefits text
# ("fleksitid, deltid o.l."), nothing to do with the vacancy's own nature.
# Caught concretely on UiT's "Ledig stilling innen IT-infrastruktur"
# (Overingeniør, 3-year project post) picking up +12 from exactly this
# boilerplate.
# That title-only list (GENERAL_ENTRY_TITLE_KEYWORDS = ["vikar", "deltid"]) is
# GONE (2026-10-22): a vikar/deltid TITLE gave +6 and alone opened warehouse
# relevance (measured: 1006 visible titles hold one; 974 of them had no other
# warehouse signal - school/kindergarten tilkallingsvikar, butikk/vekter deltid,
# "Vikariat: Klaverpedagog"; removing it moves 447 visible warehouse scores by
# -1..-22 and none in the IT profile). The user, on whether short
# part-time/substitute work should rank: «Не треба, якщо вікарь менше року часу»
# - and he wants 100% extent. A real warehouse keyword or NAV category still makes
# such a row relevant.
# Customer-service words describe an office/call-centre/shop job, not
# warehouse or production work, so a TITLE hit no longer counts double or opens
# warehouse relevance (2026-10-22). Measured on the 42 visible titles holding
# one: 3 are warehouse-adjacent ("Lager og kundeservice medarbeider" - still
# matched by lagermedarbeider in the body, DSV Road administration, a car-dealer
# ad), the rest customer-service/sales desks that scored 22-44 in the warehouse
# profile ("Hyre ... kundeservicemedarbeider på deltid" 38, 25 of the 42 have no
# NAV category so the NAV retail penalty never reached them). As BODY keywords
# they still count once, as before.
ENTRY_TITLE_EXEMPT_KEYWORDS = {"kundeservice", "kundebehandling", "customer service"}
# NOTE: bare "lager" (meant as "warehouse") deliberately excluded — live
# false-positive audit 2026-07-18 found it matching the Norwegian verb
# "å lage" ("to make"), conjugated "lager" ("makes"), in ordinary business
# copy ("produktene vi lager skal gi verdi...", 7+ hits), a building name
# ("havnelageret" — an office building, not a warehouse job), and even
# "klager" (complaints/appeals — an unrelated word that merely contains the
# substring). Of 56 vacancies matching bare "lager" without also matching
# "lagermedarbeider", the clear majority were this kind of noise; the
# genuine warehouse-adjacent postings mostly also matched "logistikk"
# already. Same "single ambiguous word needs a compound/phrase instead"
# lesson as the junior/trainee split above.

# --- Track C: dev / cybersecurity ------------------------------------------
# Backed by education (bachelor's, unrecognized in Norway) but zero
# professional experience — lower weight until diploma recognition / residence-status
# changes. See jobsearch-norway-profile memory, "Напрямок пошуку" section.
DEV_SECURITY_KEYWORDS = [
    "python", "backend", "developer", "utvikler", "programmer", "programmerer",
    "cybersecurity", "cyber security", "informasjonssikkerhet",
    "software engineer", "software developer",
]
# Bare "sikkerhet" removed 2026-10-10: measured on the live corpus it was the
# ONLY dev-track match in 673 of 7530 visible vacancies (9%) — HMS/safety,
# security-guard, "sikkerhet og kvalitet" boilerplate, nothing to do with IT.
# Narrow compounds below keep the real cases.
DEV_SECURITY_KEYWORDS += ["it-sikkerhet", "cybersikkerhet", "datasikkerhet"]

# Specific enough phrases that they're safe to match anywhere in the body —
# unlike a bare "junior"/"trainee", these don't false-positive on ads that
# merely *mention* junior colleagues the hire would work alongside (e.g. a
# senior role that "supports junior engineers" — matched live, see git log /
# jobsearch-norway-sources memory for the case that prompted this split).
ENTRY_LEVEL_PHRASES = [
    "entry level", "entry-level", "nyutdannet", "ingen erfaring",
    "ingen krav til erfaring", "no experience required",
    "on-the-job training",
]

# Single-word markers ("junior", "trainee") are only trustworthy when they
# describe the position itself, i.e. appear in the title — in body text they
# too easily match mentoring/team-composition mentions instead.
# NOTE: "lærling" deliberately excluded — see hard_blocks.py. A Norwegian
# apprenticeship is not an entry-level opportunity for this profile; it
# requires completed Vg1+Vg2 videregående skole in the trade first. Live bug
# 2026-07-17: 10 lærling postings were scoring 22% as "good entry-level
# options" via this bonus when they were actually zero-chance.
ENTRY_LEVEL_TITLE_KEYWORDS = ["junior", "trainee"]

# Title-level seniority markers — checked against the title specifically
# (not the full body) to avoid false positives from unrelated mentions of
# "senior management" etc. elsewhere in the ad text.
SENIOR_TITLE_KEYWORDS = [
    "senior", "teamlead", "team lead", "avdelingsleder",
    # Nynorsk twin (2026-10-22): 8 visible "Avdelingsleiar ..." titles took no penalty.
    "avdelingsleiar",
    "erfaren ",
]
# "lead" as a ROLE word. The old substring "lead " matched the verb ("Want to
# lead multidisciplinary engineering…", "Ready to lead some of Elkem's most
# important projects?") and, needing a trailing space, missed a title-final Lead
# (measured 2026-10-22 on 24 visible titles: "Information Security Lead",
# "Category Planning Lead", "Quality & Risk Lead", "System Integration Lead",
# "Activation Lead" took no penalty; 2 verb uses did). `(?<!\bto )` is the only
# verb form seen live.
SENIOR_LEAD_RE = re.compile(r"(?<!\bto )\blead\b")
# Management titles that carry no penalty keyword above (2026-10-18). Measured on
# the live corpus (7605 visible): "head of" 10 titles, "...sjef" 163, a title
# STARTING with leder/leiar/ledar 34, "vil du lede" 76 — every one a line-
# management or director role, e.g. "Head of Enterprise IT" 49, a "Teknologisjef
# / Head of Technology" 39, "Leder Brukerstøtte" 36 and "Vil du lede et av
# Norges viktigste miljøer for IT-brukerstøtte?" 26 in the IT top 30, and
# "MONTASJESJEF" 37 in warehouse. Narrow on purpose: `sjef\b` skips "bagasjeflyt"
# and "Restaurantsjefsstilling" (a waiter ad); a bare "leder" anywhere would hit
# "Vikariat som assisterende Service Desk Manager" and every prosjektleder.
# "teamleder" not added: all 29 live titles already score <= 10.
MANAGEMENT_TITLE_RE = re.compile(r"\bhead of\b|sjef\b|^\s*(?:leder|leiar|ledar)\b|\bvil du lede\b")

# Matched clause by clause through _firm_pattern_matches (2026-10-05,
# /fullreview deep) — a bare substring match penalised "Vi har over 25 års
# erfaring" (employer boilerplate), "ingen krav til 3 års erfaring" and
# "5 års erfaring er en fordel".
YEARS_EXPERIENCE_PATTERNS = [
    r"minimum \d+ år(s)? erfaring",
    r"\d+\+? år(s)? erfaring",
    r"\d+\+ years('? )?( of)? experience",
    # 2026-12-01: the "+" above was mandatory, so "5 years of experience", "15 years’
    # experience" (curly apostrophe), "5+ years of technical experience" and ranges
    # ("6–9 years of experience", lower bound counts) were all missed. Capped at 15 years
    # like the Norwegian word form: employer boilerplate ("75 years of experience") is
    # nearly always a larger number; "over/more than N" is skipped in _firm_pattern_matches.
    r"(?<![\d.,])\b(?:1[0-5]|[1-9])\+?(?:\s*(?:[-–—]|to)\s*\d{1,2}\+?)?\s*years?['’]?\s*(?:of\s+)?"
    r"(?:[a-z/&-]+\s+){0,3}?experience",
    r"flere års erfaring",
    # 2026-11-03 flag (Forbrukertilsynet "IKT-drift", score_it 56): "minimum fem
    # års relevant arbeidserfaring innen nettverk" slipped past every form above -
    # a number WORD, and words between "års" and a compound "-erfaring". Capped at
    # 15 so an age ("over 18 år, erfaring fra butikk") never reads as years; an
    # upper bound ("inntil tre års erfaring" = a junior programme) is skipped in
    # _firm_pattern_matches.
    r"\b(?:1[0-5]|[1-9]|ett|eitt|en|ein|to|tre|fire|fem|seks|sju|syv|åtte|ni|ti)\s*års?\s+"
    r"(?:[a-zæøå/-]+\s+){0,3}?[a-zæøå-]*erfaring",
]
_YEARS_WORDS = {"en": 1, "ein": 1, "ett": 1, "eitt": 1, "to": 2, "tre": 3, "fire": 4, "fem": 5, "seks": 6,
                "sju": 7, "syv": 7, "åtte": 8, "ni": 9, "ti": 10}
_YEARS_NUMBER_RE = re.compile(r"\d+|\b(?:" + "|".join(_YEARS_WORDS) + r")\b")

# The IT profile penalises a years requirement only from this many years up
# (2026-10-22, user: «Звідки взагалі цей штраф у айті? Втф?» - he has ~4.5 years of
# IT support, so "2 års erfaring" is not a barrier). Lower bound of a range counts
# ("2-4 års erfaring" = 2); "flere års erfaring" has no number = vague, no penalty.
# The warehouse profile keeps the any-mention -10.
IT_MIN_YEARS_PENALISED = 5
_YEARS_RANGE_BEFORE_RE = re.compile(r"\b(\d+|" + "|".join(_YEARS_WORDS) + r")\s*(?:-|–|—|til|to)\s*$")


def _years_value(token: str) -> int:
    return _YEARS_WORDS.get(token) or int(token)


def _required_years(found: list) -> int | None:
    """Largest years requirement among the firm YEARS_EXPERIENCE_PATTERNS
    matches of `_firm_pattern_matches(found=...)`; None when none carries a number."""
    best = None
    for clause, m in found:
        num = _YEARS_NUMBER_RE.search(m.group(0))
        if not num:
            continue  # "flere års erfaring"
        rng = _YEARS_RANGE_BEFORE_RE.search(clause[:m.start()])
        n = _years_value(rng.group(1) if rng else num.group(0))
        best = n if best is None else max(best, n)
    return best


# Title-level "this role IS a developer role" markers — user-requested
# 2026-08-29 ("я не розробник, якщо це основна ціль вакансії — мені це не
# треба"): a big penalty when the JOB ITSELF is a dev/data-engineering
# role, independent of and on top of DEV_SECURITY_KEYWORDS' own body-text
# bonus (that bonus is for a support/ops role that merely *mentions*
# Python/scripting as a nice-to-have skill — a genuinely different signal
# from the role's own title). Title-only, same reasoning as
# SENIOR_TITLE_KEYWORDS/ENTRY_LEVEL_TITLE_KEYWORDS: checked against the
# live corpus (2026-08-29, 38 dev-titled active ads) — 0 collide with
# support/servicedesk/brukerstøtte/drift titles.
DEV_TITLE_KEYWORDS = [
    "utvikler", "developer", "programmerer", "data engineer",
    "software engineer", "fullstack", "full-stack", "full stack",
    "backend", "frontend", "devops", "data scientist", "dataingeniør",
    # Added 2026-08-30 (/fullreview deep, Stage 2 check #1) — "data
    # engineer"/"software engineer" alone missed the same class of role
    # spelled with an extra word or a different noun: "Data & Analytics
    # Engineer" (47), "IT Cloud Platform Engineer" (35), "Database
    # Engineer" (27), "Analytics Engineer" (26) all slipped through
    # unpenalized. Checked against the live corpus — all 4 phrases match
    # only genuinely software/data-engineering titles, 0 collisions.
    "platform engineer", "cloud engineer", "analytics engineer", "database engineer",
]
DEV_TITLE_PENALTY = -40

# People-management requirement — checked against the BODY, not the title.
# Added 2026-08-15 after "Er du en trygg leder som brenner for å levere god
# kvalitet og service?" (Skatteetaten, uuid 601adabd) scored 63 and landed
# near the top of the shortlist. It is an underdirektør post with
# personalansvar for 16 people, i.e. a different profession, but it matched
# +32 of pure support keywords ("it-support", "brukerstøtte", "2.linje",
# "on-site support") and took no penalty at all: SENIOR_TITLE_KEYWORDS has
# "avdelingsleder" but not a bare "leder", and YEARS_EXPERIENCE_PATTERNS
# wants a digit while the ad says "lang operativ ledererfaring".
#
# The title is deliberately NOT the signal here. Adding "leder"/"manager" to
# SENIOR_TITLE_KEYWORDS would also have penalised OsloMet's "Vikariat som
# assisterende Service Desk Manager" — a coordination role with no reports,
# which was a legitimate application. What separates them is whether the ad
# demands responsibility for staff, and that only ever shows up in the body.
#
# Matched clause by clause through _firm_pattern_matches (2026-10-05,
# /fullreview deep): the bare substring match gave -30 to "Stillingen har
# ikke personalansvar", "uten personalansvar" and "ledererfaring er en
# fordel" — i.e. to the exact opposite of what this penalty is for.
MANAGEMENT_REQUIRED_PATTERNS = [
    r"personalansvar",
    r"ledererfaring",
    r"lederansvar",
    r"personalledelse",
    r"budsjettansvar",
    r"resultatansvar",
]

REMOTE_KEYWORDS = [
    "location independent", "distansearbeid",
    # "hybrid"/"remote" as bare words removed 2026-08-01 (flagged-vacancy
    # queue review) — even negation-checked, they matched Storebrand's
    # "hybridordning" pension product, "hybride miljøer"/"hybrid
    # skyarkitektur" (cloud infra), "hybride trusler" (security), "hybrid
    # intelligens"/"hybrid ai-optimization" (research), "hybridundervisning"
    # (teaching mode), "hybridindustri"/hybridfartøy/hybridferje (vehicles/
    # industry), a "hybrid lederstilling" (a leadership structure, not work
    # location), an eyelash technician's "hybrid" styling technique, "remote
    # operations center"/"remote weapon station" (hardware), "remote
    # sensing" (a PhD topic), "crash logs remotely" (device monitoring), and
    # "a remote yet spectacular natural environment" (the workplace's
    # geography, not telecommuting). Two live false positives from the
    # queue: ABB "Project Engineer Automation" (Hammerfest, on-site) scored
    # +15 off "hybridindustri", and two Ytri Island Retreat chef postings
    # scored +15 off that "remote... natural environment" phrase describing
    # the island, not the job — both on-site kitchen/engineering roles. A
    # proximity-window disambiguator ("hybrid/remote near a work word") was
    # tried and reverted — "comfortable living and WORKING in a REMOTE...
    # environment" still matched, since "working" is exactly the kind of
    # generic verb the false positives use nearby. Explicit phrases below
    # instead — verified against the live corpus 2026-08-01: every one of
    # the ~100 previously-matching vacancies not covered by a phrase here
    # was a confirmed false positive (see above), none a real loss.
    # The "hybrid ..." phrases (hybrid arbeidshverdag/-arbeidsordning/-arbeidsmodell/-arbeidsdag/
    # hybrid arbeid(sform)/hybrid kontor/hybrid work(ing)) and bare "remote work" removed
    # 2026-12-01: measured on the 39 visible rows they fired for, ~15% described a real
    # remote role; the rest are the office-benefit line ("fleksitid og hybrid arbeidshverdag",
    # "hybrid arbeidsform ... noe reisevirksomhet til hovedkontoret", "a flexible hybrid work
    # model" in a perks list, "hybrid working arrangements are also available for certain
    # positions") or "remote work allowed with prior coordination". Each paid +15 AND waived
    # the relocation penalty (needs_relocation). Only the role's OWN nature counts below; a
    # "(Oslo/Hybrid)" title shorthand is still trusted (is_remote).
    "remote arbeid", "remote-first", "remote friendly",
    "fullt remote", "100 % remote", "100% remote", "primært remote",
    # "hjemmekontor"/"fjernarbeid"/"home office" as bare words removed
    # 2026-08-15 (user-flagged false positive: Rogaland fylkeskommune
    # "IT-rådgiver i seksjon IT og brukerstøtte" — an on-site Stavanger role
    # scored 55%, +15 of it from "mulighet for hjemmekontor etter gjeldende
    # retningslinjer" buried in the generic benefits paragraph). Same
    # failure shape as "jobbe hjemmefra" below and the hybrid/remote fix
    # above — measured live against the full active corpus: 218/218 bare
    # "hjemmekontor" matches were this same perk-list pattern ("mulighet
    # for hjemmekontor", "fleksibel arbeidstid og [...] hjemmekontor",
    # "noe hjemmekontor etter avtale") except 2, both using the explicit
    # "100 % hjemmekontor" phrase kept below; "fjernarbeid" (5 matches) and
    # "home office" (1 match) showed the identical pattern, zero genuine
    # remote-first hits between them. Bare-keyword false positives in this
    # list are not a one-off — they're the default failure mode for any
    # single Norwegian/English word describing a work arrangement, since
    # employers copy-paste the same perks paragraph onto every posting
    # regardless of role. Audit every new addition here the same way.
    "fullt hjemmekontor", "100 % hjemmekontor", "100% hjemmekontor",
    "primært hjemmekontor", "utelukkende hjemmekontor", "kun hjemmekontor",
    "hjemmekontor som hovedarbeidssted", "hjemmekontor som arbeidsplass",
    "fullt fjernarbeid", "100 % fjernarbeid", "100% fjernarbeid",
    "primært fjernarbeid", "fully remote", "100% home office",
]
# "jobbe hjemmefra" removed 2026-07-21 (user-flagged false positive, live
# instance: Sweco "Industrirådgiver prosess" — an on-site industrial process
# engineering role scored 35, +15 of it from this single phrase). It's a
# generic HR flexibility-perk sentence ("du kan jobbe hjemmefra når du har
# behov for det") that gets copy-pasted into the benefits paragraph of many
# unrelated NAV postings by the same employer (43 active vacancies matched
# it — lawyer, foster-care coordinator, tax-crime investigator, archivist —
# none IT-support), not a signal the role itself is remote-friendly. The
# other keywords here describe the role's OWN nature, not an occasional
# perk, so they don't share this failure mode.

CAR_REQUIRED_KEYWORDS = [
    "egen bil", "førerkort", "eget kjøretøy", "driver's license",
    "driving licence", "must have a car",
    # Spelling variants added 2026-10-18. Measured on the live corpus: with the
    # forms above, 9 visible ads naming a licence as a requirement took no
    # penalty - Oda "Full-time/Part-Time Driver Lier/Alnabru" ("A valid driving
    # license (Class B)", 45 in the warehouse top 30), "Facility Manager"
    # ("driver's licence", US/UK mix), "Head Baker" (curly apostrophe). All
    # checked by eye as real requirements. "class b" alone adds nothing on top
    # of these; "kjøreseddel" (taxi licence) is left out.
    "driving license", "driver's licence", "driver’s license", "driver’s licence",
    "drivers license", "driver licence",
    # Nynorsk twins, 2026-12-01: "førarkort" sits in 99 visible ads, 71 of them firm
    # requirements that took no penalty ("Du må ha førarkort klasse B", bare bullets under
    # "Kvalifikasjonar"); "eigen bil" 12. The soft ones ("ein fordel", "ikkje eit krav",
    # "ynskjeleg") go through the same has_optional_marker as the Bokmål forms.
    "førarkort", "eigen bil", "eige køyretøy", "eige kjøretøy",
]


# Norwegian-proficiency requirements (language_penalty, -20), matched clause by clause
# through _firm_pattern_matches. 2026-12-01: the original single pattern ("flytende norsk",
# "norsk skriftlig og muntlig", two English forms) caught 277 of ~1400 firm requirements in
# the visible corpus. Read on 1100+ new clauses, every group below was a genuine requirement
# (only exception handled: "norsk eller engelsk" - English is accepted - see the lookahead).
# For this user (A1, foreign applicant) the barnehage/skole "for søkere med annet førstespråk
# ... norskprøve/nivå B1/B2" clauses are requirements as well, so they count.
_NOT_ENGLISH_ALTERNATIVE = r"(?!\s*[,/]?\s*(?:eller|or)\s+(?:engelsk|english))"
NORWEGIAN_REQUIRED_PATTERNS = [
    r"flytende norsk|norsk (skriftlig og muntlig|muntlig og skriftlig)"
    r"|(written and oral|oral and written|verbal and written|spoken and written) "
    r"(communication )?(skills )?in norwegian"
    r"|fluent(ly)? in norwegian",
    # behersker norsk (flytende/godt), norsk flytende, flytande norsk
    r"\bbehersk\w*\s+norsk" + _NOT_ENGLISH_ALTERNATIVE
    + r"|\bnorsk\s+flyt\w+|\bflyt\w+\s+(?:i\s+|munnlege?\s+|muntlige?\s+)?norsk",
    # (gode|dokumenterte|nødvendige ...) [muntlige og skriftlige] norskkunnskaper/-ferdigheter
    r"\b(?:god|gode|godt|svært\s+gode?|meget\s+gode?|særs\s+gode?|solide?|høy\w*|dokumentert\w*|"
    r"tilstrekkelig\w*|nødvendig\w*)\s+(?:(?:muntlig|munnleg|muntleg|skriftlig|skriftleg)\w*\s+"
    r"(?:og\s+(?:muntlig|munnleg|muntleg|skriftlig|skriftleg)\w*\s+)?)?"
    r"norsk(?:kunnskap|ferdighet|ferdigheit|kompetanse|nivå)\w*"
    r"|\bgod\w*\s+(?:ferdigheit\w*|ferdighet\w*|kunnskap\w*)\s+(?:i|på)\s+norsk"
    r"|\bnorsk(?:kunnskap|ferdighet|ferdigheit|kompetanse)\w*\s+(?:er\s+(?:et\s+)?(?:krav|nødvendig|avgjerande|påkrevd)"
    r"|kreves|krevjast|på\s+(?:nivå|minimum)|tilsvarende)",
    # B1/B2/C1 named next to norsk / norskprøve / språkprøve / bergenstest ("klasse b1" = driving licence)
    r"\b(?:norsk\w*|bergenstest|språkprøve\w*)[^.\n]{0,60}(?<!klasse )\b[bc][12]\b"
    r"|(?<!klasse )\b[bc][12]\b[^.\n]{0,30}\bnorsk",
    # Nynorsk "skriftleg og munnleg" next to norsk
    r"\bnorsk[^.\n]{0,30}\b(?:munnleg|muntleg|skriftleg)"
    r"|\b(?:munnleg\w*|muntleg\w*|skriftleg\w*)\s+(?:og\s+\w+\s+)?(?:på\s+)?norsk",
    # English
    r"(?:\bfluent\s+norwegian|\bnorwegian\s+(?:language\s+)?(?:fluency|proficiency)"
    r"|\b(?:fluency|proficiency|command)\s+(?:in|of)\s+(?:the\s+)?norwegian"
    r"|\b(?:excellent|strong|good|very good|native|professional|advanced)\s+"
    r"(?:(?:written|spoken|oral|verbal)\s+(?:and\s+(?:written|spoken|oral|verbal)\s+)?)?(?:command\s+of\s+)?(?:the\s+)?norwegian"
    r"|\bnorwegian(?:\s+language)?(?:\s+skills)?\s+(?:is|are)\s+(?:required|a must|mandatory|essential|necessary))"
    + _NOT_ENGLISH_ALTERNATIVE,
]

# A negation shortly BEFORE the match inside its own clause ("har ikke
# personalansvar", "uten ledererfaring", "ingen krav til ...") turns a
# requirement keyword into its opposite. A window rather than the whole
# clause so an unrelated "ikke" earlier in a long sentence doesn't hide a
# real requirement.
_NEGATION_RE = re.compile(r"\b(?:ikke|uten|ingen|not|without)\b")
_NEGATION_WINDOW = 40
# Employer self-description, not a requirement on the applicant: "Vi har
# over 25 års erfaring", "med mer enn 30 års erfaring i bransjen".
_EMPLOYER_BOILERPLATE_BEFORE_RE = re.compile(
    r"\bvi (?:har|hadde)\b[^.;]*$|\bwe (?:have|had|['’]ve)\b[^.;]*$|\b(?:over|mer enn|more than)\s*$"
)
# An upper bound is the opposite of a requirement: "inntil tre års relevant
# arbeidserfaring" (Look North Trainee), "maks 2 års erfaring".
_YEARS_UPPER_BOUND_BEFORE_RE = re.compile(
    r"\b(?:inntil|opptil|maks(?:imalt|imum)?|under|up to|less than|fewer than|no more than|at most)\s*$"
)


class _Clauses:
    """The requirement clauses of ONE text, split on first use and shared by
    every clause-aware check in score_vacancy (they used to re-split the same
    text six times per call, twice per row)."""

    __slots__ = ("text", "_list")

    def __init__(self, text: str):
        self.text = text
        self._list = None

    def get(self) -> list:
        if self._list is None:
            self._list = list(iter_requirement_clauses(self.text))
        return self._list


_compile = functools.lru_cache(maxsize=None)(re.compile)


def _firm_pattern_matches(
    text: str, patterns: list[str], years_boilerplate: bool = False, clauses: _Clauses | None = None,
    found: list | None = None,
) -> list[str]:
    """Which of `patterns` match as a FIRM statement somewhere in `text`
    (already lowercased, one bullet/paragraph per line — see
    db.strip_html): not in a clause hard_blocks.has_optional_marker()
    softens ("er en fordel", "ikke et krav", "krever ikke"), and not
    directly preceded by a negation (ikke/uten/ingen). Same shared clause
    machinery as _has_unmet_car_requirement. Keyword lists themselves are
    unchanged — this only makes their existing matches respect negation and
    softness. `years_boilerplate` additionally skips a match preceded by
    "vi har ..." or a bare "over"/"mer enn" — unless the clause also states
    a requirement verb ("Du har over 3 års erfaring"), which keeps real
    requirements that happen to use "over".

    Speed (2026-10-20): a pattern absent from the whole text is absent from
    every clause (a clause is a substring of the text and none of these
    patterns has an anchor or lookbehind), so only patterns present anywhere
    are tried per clause, and the softener check runs only for a clause where
    one of them actually matched. `clauses` is the shared pre-split text.

    `found`, when given, additionally receives (clause, match) for EVERY firm
    match (not only the first per pattern) - the years parser needs the numbers."""
    compiled = [(p, _compile(p)) for p in patterns]
    present = [(p, rx) for p, rx in compiled if rx.search(text)]
    if not present:
        return []
    if clauses is None:
        clauses = _Clauses(text)
    firm: list[str] = []
    for clause, in_required_section in clauses.get():
        todo = [(p, rx) for p, rx in present if (found is not None or p not in firm) and rx.search(clause)]
        if not todo:
            continue
        # No equivalence alternatives: "3 års erfaring ... eller tilsvarende"
        # is still a years requirement (review 2026-10-05).
        if has_optional_marker(clause, include_equivalence=False):
            continue
        for p, rx in todo:
            if found is None and p in firm:  # the same pattern string listed twice
                continue
            for m in rx.finditer(clause):
                before = clause[:m.start()]
                if _NEGATION_RE.search(before[-_NEGATION_WINDOW:]):
                    continue
                if years_boilerplate and _YEARS_UPPER_BOUND_BEFORE_RE.search(before):
                    continue
                if (
                    years_boilerplate
                    and _EMPLOYER_BOILERPLATE_BEFORE_RE.search(before)
                    and not (REQUIREMENT_VERB_RE.search(clause) or in_required_section)
                ):
                    continue
                if p not in firm:
                    firm.append(p)
                if found is None:
                    break
                found.append((clause, m))
    return firm


def _has_unmet_car_requirement(text: str, clauses: _Clauses | None = None) -> bool:
    """Section/clause-aware, added 2026-08-30 (/fullreview deep, Stage 4):
    the previous bare `any(kw in text ...)` check gave the full -20 penalty
    to EVERY mention, including explicitly soft/negated ones — measured
    live: 280 of 1425 non-excluded matches for "førerkort" alone read as
    "er en fordel, men ikke et krav"/"ikke nødvendig"/similar, yet all got
    penalized identically to a hard "må ha førerkort". Same bug shape as
    the truckførerbevis/forklift-certificate checks, so it reuses their
    exact clause/section machinery (hard_blocks.iter_requirement_clauses)
    rather than reimplementing it."""
    if not any(kw in text for kw in CAR_REQUIRED_KEYWORDS):
        return False
    if clauses is None:
        clauses = _Clauses(text)
    for clause, in_required_section in clauses.get():
        if not any(kw in clause for kw in CAR_REQUIRED_KEYWORDS):
            continue
        if has_optional_marker(clause):
            continue
        if REQUIREMENT_VERB_RE.search(clause) or in_required_section:
            return True
    return False

# NAV's own occupation_categories JSON (level1 only — level2 is far more
# granular than useful here) — added 2026-08-18 alongside the Track B
# retarget above. More reliable than any keyword list: NAV already
# classifies ~83% of active listings, so this catches production/warehouse
# postings the keyword track misses (measured live: keyword-only matched
# just 23% of titles under "Transport og lager"/"Industri og produksjon").
# Bonus categories mirror the retargeted GENERAL_ENTRY_KEYWORDS above;
# penalty categories are exactly what the user explicitly ruled out
# 2026-08-18 ("вакансії продавця теж нахуй"; "їдальні та ресторани, готелі
# ... магазини" — Salg og service and Reiseliv og mat, specifically named).
# Helse og sosial/Utdanning deliberately NOT penalized here — not named as
# rejected, and hard_blocks.py already excludes the regulated professions
# that dominate those categories.
OCCUPATION_CATEGORY_BONUS = {
    "Industri og produksjon": 15,
    "Transport og lager": 15,
}
OCCUPATION_CATEGORY_PENALTY = {
    "Salg og service": -15,
    "Reiseliv og mat": -15,
}
# The same rejection (2026-08-18) read from the TITLE, for rows with no NAV
# category (finn/LinkedIn/manual never have one; the penalty above can only
# fire on NAV rows). Measured 2026-10-22: of the warehouse top 100, 9 were
# customer-service/sales ads - "Nyutdannet … salg og kundeservice" 44, "Thon …
# Hentepunkt/Kundeservice" 44, "Hyre … kundeservicemedarbeider" 38, a Telia sales
# team ad. Title-only, each word read on the live corpus (not-already-penalised
# titles): salg* 58, selger* 22, butikk* 57 ("nettbutikker" is NOT a hit: \b), kasse 2,
# kafé 3, restaurant 3, servitør 4, resepsjon 12, hotell 9, barista/bartender 6,
# retail/sales 15 - all sales/retail/hospitality work; one wrong hit seen
# ("…modellene du har utviklet, faktisk øker både salg og bunnlinje", a data role
# already at 12). Not applied on top of NAV's own penalty (no double count).
RETAIL_TITLE_PENALTY = -15
RETAIL_TITLE_RE = re.compile(
    r"\bsalg|\bselger|\bbutikk|\bkasse(?:medarbeider)?\b|\bkassa\b|\bcaf[eé]|\bkafé|\brestaurant|"
    r"\bservitør|\bservitrise|\bresepsjon|\breceptionist|\bhotell|\bhotel\b|\bbarista|\bbartender|"
    r"\bretail|\bsales\b"
)

# Explicit phone-channel markers — added 2026-08-18, user wants chat/
# written support, not phone-based ("звичайну підтримку по чатам... без
# телефонного режиму"). A positive "chat support" detector was considered
# and rejected: measured live, explicit chat mentions are far too sparse
# (16/5609 active listings) and most support ads name no channel at all —
# a positive filter would hide almost everything. This penalizes only the
# postings that explicitly commit to a phone-heavy role instead.
PHONE_SUPPORT_KEYWORDS = ["kundesenter", "telefonsalg", "utgående samtaler"]

# Municipalities in/around Sogndal kommune (post-2020 merger absorbed
# Balestrand and Leikanger into Sogndal) plus the immediate Sogn neighbors —
# realistic commute/local-community radius given no driving license.
TIER_1_MUNICIPALS = {
    "SOGNDAL", "BALESTRAND", "LEIKANGER", "LUSTER", "AURLAND", "LÆRDAL",
    "VIK", "HØYANGER", "ÅRDAL",
}

# "Major job market" tier — user-requested 2026-08-29: Bergen should score
# the same as Oslo, both are the two biggest job markets in the country and
# worth relocating for even though neither is the Sogndal/Sogn home region
# (TIER_1, still the highest bonus — no relocation needed there at all).
# Oslo-region is checked at COUNTY level (matches how the user phrased it —
# "Акерсхус, Бускеруд, Ліллестрьом" are fylke/kommune names covering the
# whole commute belt, and Oslo's own county is small enough that the fylke
# itself is a reasonable proxy). Bergen-region is checked at MUNICIPAL
# level instead, like TIER_1 — Vestland fylke is far too broad to treat
# uniformly (it already gets its own smaller VESTLAND_BONUS below for
# everywhere else in the fylke, mostly remote fjord country nowhere near
# Bergen's actual job market).
TIER_2_COUNTIES = {"OSLO", "AKERSHUS", "BUSKERUD"}
TIER_2_MUNICIPALS = {
    "BERGEN", "ASKØY", "ØYGARDEN", "ALVER", "OSTERØY", "VAKSDAL",
    "SAMNANGER", "BJØRNAFJORDEN", "AUSTEVOLL",
}
TIER_2_BONUS = 10

# Place names (poststed) -> the tier municipality they belong to, 2026-10-22.
# finn/LinkedIn/Jobbnorge rows keep the advertised place name in `municipal`
# ("VIK I SOGN" x3, KAUPANGER, GAUPNE; Fyllingsdalen, Nesttun, Isdalstø,
# Laksevåg, Kokstad... ~100 Bergen-area rows), so the tier sets above never
# matched them: Sogn places got the Vestland 7 instead of 15, Bergen suburbs 7
# instead of 10 (and the Sogn ones were wrongly charged the relocation penalty).
# Source: Posten/Bring's official postal-code registry, the same file
# jobbnorge_client.fetch_poststed_to_municipality() reads, filtered to the
# municipalities of the two tiers and fetched 2026-10-22 - nothing here is
# guessed. Applied only for county Vestland, because several of these words are
# also place names elsewhere ("Os", "Ask", "Seim", "Fusa").
_TIER_PLACE_NAMES = {
    "SOGNDAL": ("FARDAL", "FJÆRLAND", "KAUPANGER", "SLINDA"),
    "LUSTER": ("FORTUN", "GAUPNE", "HAFSLO", "HØYHEIMSVIK", "JOSTEDAL", "MARIFJØRA", "ORNES",
               "SKJOLDEN", "SOLVORN", "VEITASTROND"),
    "VIK": ("FEIOS", "FRESVIK", "VANGSNES", "VIK I SOGN"),
    "HØYANGER": ("BJORDAL", "KYRKJEBØ", "LAVIK", "NESSANE", "VADHEIM"),
    "ÅRDAL": ("ÅRDALSTANGEN", "ØVRE ÅRDAL"),
    "AURLAND": ("FLÅM", "GUDVANGEN", "MYRDAL", "UNDREDAL"),
    "LÆRDAL": ("BORGUND", "FRØNNINGEN"),
    "BERGEN": ("ARNATVEIT", "BJØRNDALSTRÆ", "BLOMSTERDALEN", "BREISTEIN", "BØNES", "EIDSVÅG I ÅSANE",
               "EIDSVÅGNESET", "ESPELAND", "FANA", "FLAKTVEIT", "FYLLINGSDALEN", "GARNES", "GODVIK",
               "HAUKELAND", "HJELLESTAD", "HORDVIK", "HYLKJE", "INDRE ARNA", "KALANDSEIDET", "KOKSTAD",
               "LAKSEVÅG", "LODDEFJORD", "MATHOPEN", "MJØLKERÅEN", "MORVIK", "NESTTUN", "NYBORG",
               "OLSVIK", "PARADIS", "RÅDAL", "SALHUS", "SANDSLI", "STRAUMSGREND", "SØREIDGREND",
               "TERTNES", "TRENGEREID", "ULSET", "YTRE ARNA", "ØVRE ERVIK"),
    "ASKØY": ("ASK", "ERDAL", "FLORVÅG", "FOLLESE", "HAUGLANDSHELLA", "HERDLA", "HETLEVIK",
              "KJERRGARDEN", "KLEPPESTØ", "STRUSSHAMN"),
    "ØYGARDEN": ("BJØRØYHAMN", "BRATTHOLMEN", "FJELL", "GLESVÆR", "HELLESØY", "HERNAR", "KLOKKARVIK",
                 "KNARREVIK", "KOLLTVEIT", "MISJE", "RONG", "SKOGSVÅG", "STEINSLAND", "STRAUME",
                 "TELAVÅG", "TJELDSTØ", "TURØY", "ÅGOTNES"),
    "ALVER": ("ALVERSUND", "BØVÅGEN", "EIKANGERVÅG", "FREKHAUG", "HJELMÅS", "HUNDVIN", "ISDALSTØ",
              "LINDÅS", "MANGER", "MONGSTAD", "MYKING", "OSTEREIDET", "ROSSLAND", "SEIM", "SLETTA",
              "SÆBØVÅGEN", "VIKANES"),
    "OSTERØY": ("BRUVIK", "FOTLANDSVÅG", "HAUS", "LONEVÅG", "TYSSEBOTNEN", "VALESTRANDSFOSSEN"),
    "VAKSDAL": ("DALEKVAM", "EIDSLANDET", "STAMNES", "STANGHELLE"),
    "SAMNANGER": ("TYSSE", "ÅRLAND"),
    "BJØRNAFJORDEN": ("BALDERSHEIM", "EIKELANDSOSEN", "FUSA", "HAGAVIK", "HOLMEFJORD", "LEPSØY",
                      "LYSEKLOSTER", "NORDSTRØNO", "NORDTVEITGREND", "OS", "STRANDVIK", "SÆVAREID",
                      "SØFTELAND"),
    "AUSTEVOLL": ("BAKKASUND", "BEKKJARVIK", "KOLBEINSVIK", "LITLAKALSØY", "MØKSTER", "STOLMEN",
                  "STOREBØ", "TORANGSVÅG", "VESTRE VINNESVÅG"),
}
PLACE_TO_TIER_MUNICIPAL = {
    place: muni for muni, places in _TIER_PLACE_NAMES.items() for place in places
}

# Relocation-worthiness penalty — user-requested 2026-08-29: within
# TIER_1_MUNICIPALS (or remote — no physical move needed either way), a
# short/part-time contract is a fine way to earn locally. Beyond that, it's
# only worth actually relocating for if the job pays like a real move —
# under 80% extent, or a Vikariat not proven to run at least a year, isn't
# ("все інше — це буде переїзд, а там вже треба нормальні гроші
# заробляти"). Two independent axes, checked in score_vacancy():
#   - RELOCATION_MIN_EXTENT_PERCENT: extent_percent below this = penalty.
#   - VIKARIAT_LONG_DURATION_RE: a Vikariat-family engagement_type not
#     matching this = penalty. Proximity-scoped to the word "vikariat"/
#     "engasjement"/"stilling"/"kontrakt" itself (not a bare "X år"
#     anywhere in the text, which mostly means "years of experience
#     required", not contract length — measured live 2026-08-29: a bare
#     "\d+ år" match hit "20 års erfaring" and similar nonsense 100% of the
#     time in a first pass). 93% of live Vikariat-type ads (1703/1837)
#     state no duration at all — unlike extent_percent (where "unknown"
#     stays neutral, the hard_blocks.py convention), an unstated Vikariat
#     duration defaults to "assume short" here: "vikariat" itself means
#     "temporary substitute" in Norwegian labor practice, and the stakes
#     are lower than a hard exclude — this is a reversible scoring
#     penalty, still visible via the score toggle, not an invisible block.
#     Measured against the full live corpus: 106 ads cleanly match as
#     >=12 months (0 false positives against "years of experience"
#     collisions), 28 cleanly state <12 months, the rest are unstated.
RELOCATION_MIN_EXTENT_PERCENT = 80
RELOCATION_PENALTY = -40
VIKARIAT_LONG_DURATION_RE = re.compile(
    r"(?:vikariat|engasjement|stilling(?:en)?|kontrakt)\D{0,20}(?:i |på |for )?"
    r"(?:(?:ett|1|12)\s*(?:-årig|års?)|1[2-9]\s*måneder|(?:1[2-9]|[2-9]\d)\s*måneders)|"
    r"(?:(?:ett|1|12)\s*(?:-årig|års?)|1[2-9]\s*måneder|(?:1[2-9]|[2-9]\d)\s*måneders)"
    r"\D{0,20}(?:vikariat|engasjement|stilling(?:en)?|kontrakt)|"
    # 2026-10-22: "to år"/"2 år" and "NN måneder" (20+; only the genitive was
    # listed) were missing. Deliberately TIGHTER than the forms above because a bare
    # "2 år" is common noise ("binding i 2 år i denne stillingen", "minst 2 år",
    # "barn fra 1-2 år og stillingen"): the word must sit right next to the
    # engagement noun. Live vikariat rows gained: "100 % vikariat i to år"
    # (Fagkonsulent), "80% stilling i 2 år" x2 (Prosjektleder); "24 måneder" has
    # no live row, 0 false positives in the 11.7k-row scan.
    r"(?:vikariat|engasjement|stilling(?:en)?|kontrakt)\s+(?:i|på|for)\s+(?:to|2)\s*år\b|"
    r"\b(?:to|2)\s*(?:-årig|års?)\s+(?:vikariat|engasjement|stilling(?:en)?|kontrakt)|"
    r"(?:vikariat|engasjement|stilling(?:en)?|kontrakt)\D{0,20}(?:i |på |for )?(?:2\d|[3-9]\d)\s*måneder\b"
)

DEGREE_REQUIRED_PATTERNS = [
    r"bachelorgrad (kreves|er (et )?krav)",
    r"mastergrad (kreves|er (et )?krav)",
    r"krever (en )?(relevant )?(bachelor|master)",
    r"høyere utdanning (kreves|er (et )?krav)",
    r"fagbrev (kreves|er (et )?krav)",
    r"krever fagbrev",
    # The "Dette må du ha for å være kvalifisert: ..." checklist header,
    # common in Jobbnorge/public-sector postings, wasn't caught by any
    # pattern above — verified live 2026-07-19 against 12 real active
    # postings, every one a genuine hard degree requirement (master i
    # rettsvitenskap, bachelor i regnskap og revisjon, etc.), no false
    # positives in the sample.
    r"kvalifisert:?\s{0,15}(master|bachelor)",
]

# Section-aware formal-qualification / programming-experience penalties —
# added 2026-08-29, round 2 of the flagged-queue audit. DEGREE_REQUIRED_PATTERNS
# above only catches a requirement phrased directly as "bachelorgrad
# kreves" — misses the far more common shape where the diploma/fagbrev
# sits as its own bullet under a "Kvalifikasjoner:"/"Requirements" heading
# with no verb of its own (same structural gap the truckførerbevis block
# was rewritten for). Reuses hard_blocks.py's shared clause/section
# machinery rather than reimplementing it (see that module's
# iter_requirement_clauses/REQUIREMENT_VERB_RE/OPTIONAL_MARKER_RE). A
# scoring PENALTY, not a hard_blocks.py exclusion — user-requested
# 2026-08-29: unlike truckførerbevis/forklift (a hard yes/no), a stated
# degree requirement is softer terrain (the user's own bachelor's, or
# relevant self-taught experience, can sometimes argue around it), so it
# demotes rather than hides.
FORMAL_QUALIFICATION_RE = re.compile(
    r"\bfagbrev\b|\bsvennebrev\b|\bfagskole\b|trade certificate|"
    r"competency certificate|vocational (?:diploma|certificate)|"
    r"\bbachelor|\bmastergrad|\bmaster i\b|høyere utdanning|høgare utdanning|"
    r"\bsivilingeniør|bachelor'?s degree|master'?s degree|\bbsc\b|\bmsc\b"
)
# The user's own bachelor's is in cybersecurity (recognized in Norway — see
# jobsearch-norway-profile memory) — a qualification requirement naming the
# IT field is one the user can actually point to, so it must not be
# penalized even though it's still a "formal qualification" in shape. Live
# case: "IT-driftstekniker" (59) explicitly lists "fagbrev, fagskole eller
# annen relevant høyere IT-utdanning" — the IT alternative IS what the user
# has.
FORMAL_QUALIFICATION_IT_FIELD_RE = re.compile(
    r"\bit\b|informatikk|datateknikk|datateknologi|informasjonsteknologi|"
    r"\bcyber|informasjonssikkerhet|informasjonssystem|computer science|\bsoftware\b|"
    # "ikt" added 2026-12-01 ("ikt fagbrev", "ikt-utdanning"): Sykehuspartner's IKT-konsulent
    # asked for "generelt god ikt kunnskap, gjerne ikt fagbrev" and took -35.
    r"\bikt\b"
)
# A clause that names a degree only to say how a FOREIGN one is approved or which language test
# applies is not a degree requirement (2026-12-01): "høyere utdanning gjennomført utenfor Norge
# må være offentlig godkjent og dokumentert av NOKUT eller Direktoratet for høyere utdanning og
# kompetanse", "må ha bestått minimum norskprøve B1 (B2 for bachelor)".
_FORMAL_QUALIFICATION_NOT_A_REQUIREMENT_RE = re.compile(
    r"\bnokut\b|\bhk-?dir\b|direktoratet for h(?:øyere|øgare) utdanning|offentlig godkjent og dokumentert|"
    r"\bnorskprøve|\bspråkprøve|\bbergenstest"
)
# "..., gjerne X" / ", helst X" names X as a wish: the qualification sits in an optional tail.
_FORMAL_QUALIFICATION_WISH_BEFORE_RE = re.compile(r",\s*(?:gjerne|helst|fortrinnsvis|ideelt sett|primært)\b[^,]*$")
FORMAL_QUALIFICATION_PENALTY = -35

# Catches roles that don't title themselves as a developer (dev_title_penalty
# above wouldn't fire) but still explicitly want hands-on coding experience —
# live case: "IT-rådgiver/IT-konsulent" (digital archivist role, re-flagged
# 2026-08-29) wants "erfaring med programmering og skripting (f.eks. Python,
# C#, JavaScript)" as a listed qualification.
PROGRAMMING_EXPERIENCE_RE = re.compile(
    r"erfaring med programmering|erfaring med (?:å )?(?:kode|skripting)|"
    r"programming experience|experience with programming"
)
PROGRAMMING_EXPERIENCE_PENALTY = -25


def _has_unmet_formal_qualification(text: str, clauses: _Clauses | None = None) -> bool:
    if not FORMAL_QUALIFICATION_RE.search(text):
        return False
    if clauses is None:
        clauses = _Clauses(text)
    for clause, in_required_section in clauses.get():
        m = FORMAL_QUALIFICATION_RE.search(clause)
        if not m:
            continue
        if FORMAL_QUALIFICATION_IT_FIELD_RE.search(clause):
            continue
        if _FORMAL_QUALIFICATION_NOT_A_REQUIREMENT_RE.search(clause):
            continue
        if _FORMAL_QUALIFICATION_WISH_BEFORE_RE.search(clause[:m.start()]):
            continue
        if has_optional_marker(clause):
            continue
        if REQUIREMENT_VERB_RE.search(clause) or in_required_section:
            return True
    return False


def _has_programming_experience_requirement(text: str, clauses: _Clauses | None = None) -> bool:
    if not PROGRAMMING_EXPERIENCE_RE.search(text):
        return False
    if clauses is None:
        clauses = _Clauses(text)
    for clause, _ in clauses.get():
        if PROGRAMMING_EXPERIENCE_RE.search(clause) and not has_optional_marker(clause):
            return True
    return False


# Context bonuses (location, remote, English-language, entry-level) say how
# nice a job is, not whether it is one of ours. Without a gate a vacancy with
# NO match for the active profile still collected up to +47 of them: measured
# 2026-10-10, 33 of the IT-profile top 50 had zero IT match ("Project
# Controller, Bergen, remote" 45 vs "IT Support / Brukerstøtte" 50) and the
# warehouse top 30 held Firmware/GTM/Engineering Managers whose only
# "warehouse" signal was NAV's broad "Industri og produksjon" tag.
CONTEXT_GATE_FACTOR = 0.25
# Professional-role titles: NAV's "Industri og produksjon"/"Transport og lager"
# tag alone does not make these warehouse/production work.
_PROFESSIONAL_TITLE_RE = re.compile(
    r"engineer|ingeniør|manager|\bleder\b|sjef|controller|analyst|arkitekt|rådgiver|rådgjevar|"
    r"advis[eo]r|konsulent|consultant|special|spesialist|designer|developer|utvikler|"
    r"scientist|forsker|physicist|\bphd\b|prosjekt|project"
)
# Advisory roles whose title keyword is a topic, not the work: "Sommerjobb
# rådgiver Vannkraft" (Sweco students), "Rådgiver Logistikk og Servicetjenester"
# (parking administration), "Technical Customer Service Specialist". Narrower
# than _PROFESSIONAL_TITLE_RE on purpose: its "prosjekt" also sits in
# "lagermedarbeidere til arkivflytteprosjekt" and "montør til prosjektbasert
# arbeid" - of the 16 live titles with an entry keyword AND a professional
# word (2026-10-18) those two were the only real warehouse/installer ads.
_ADVISORY_TITLE_RE = re.compile(
    r"rådgiver|rådgjevar|advis[eo]r|konsulent|consultant|special|spesialist|manager|engineer|ingeniør"
)


def _count_keyword_hits(text: str, keywords: list[str]) -> tuple[int, list[str]]:
    hits = [kw for kw in keywords if kw in text]
    return len(hits), hits


NEGATIONS = ("not ", "ikke ", "no ", "non-")


def _keyword_present_unnegated(text: str, keywords: list[str]) -> bool:
    """Plain substring matching can't tell "remote work available" from
    "on-site only (not remote)" — both contain "remote". Live false positive
    2026-07-17 (Sector Alarm listing, explicitly on-site). Checks the ~6
    characters immediately before each match for a negation word."""
    for kw in keywords:
        start = 0
        while (idx := text.find(kw, start)) != -1:
            before = text[max(0, idx - 6):idx]
            if not any(before.endswith(neg) for neg in NEGATIONS):
                return True
            start = idx + len(kw)
    return False


def _parse_occupation_category_level1(occupation_categories: str | None) -> set[str]:
    """`occupation_categories` is a JSON array like
    '[{"level1": "Industri og produksjon", "level2": "..."}, ...]' — NAV's
    own classification, stored verbatim by nav_client.py. Malformed/missing
    JSON (finn.no/LinkedIn rows never have this field) yields an empty set,
    not an error — this is an optional bonus signal, never a hard failure."""
    if not occupation_categories:
        return set()
    try:
        cats = json.loads(occupation_categories)
    except (ValueError, TypeError):
        return set()
    return {c.get("level1") for c in cats if isinstance(c, dict) and c.get("level1")}


def _has_nav_it_operations_tag(occupation_categories: str | None) -> bool:
    """NAV's IT/"Drift, vedlikehold" subcategory (IT operations, support).
    Deliberately NOT a penalty for IT/"Utvikling": measured 2026-10-10, that
    tag also sits on IT-konsulent / M365 / applikasjonstekniker roles the
    user applied to (139 of 179 active IT vacancies carry only it), so it is
    no dev signal."""
    if not occupation_categories:
        return False
    try:
        cats = json.loads(occupation_categories)
    except (ValueError, TypeError):
        return False
    return any(
        isinstance(c, dict) and c.get("level1") == "IT" and c.get("level2") == "Drift, vedlikehold"
        for c in cats
    )


def score_vacancy(
    title: str | None,
    description_html: str | None,
    municipal: str | None,
    county: str | None,
    language: str | None = None,
    occupation_categories: str | None = None,
    profile: str = "warehouse",
    extent_percent: int | None = None,
    engagement_type: str | None = None,
) -> tuple[int, dict]:
    return _score_profiles(
        title, description_html, municipal, county, language, occupation_categories,
        (profile,), extent_percent, engagement_type,
    )[profile]


def score_both_profiles(
    title: str | None,
    description_html: str | None,
    municipal: str | None,
    county: str | None,
    language: str | None = None,
    occupation_categories: str | None = None,
    extent_percent: int | None = None,
    engagement_type: str | None = None,
    plain_description: str | None = None,
) -> tuple[tuple[int, dict], tuple[int, dict]]:
    """((warehouse score, breakdown), (it score, breakdown)) for one vacancy,
    sharing the profile-independent work (text normalisation, keyword scans,
    clause splitting, every regex check) that two score_vacancy() calls used to
    repeat in full - 2026-10-20: score_vacancy was 71 of 88 profiled seconds of
    rescore_all. `plain_description`, when the caller already holds
    strip_html(description_html), skips recomputing it."""
    res = _score_profiles(
        title, description_html, municipal, county, language, occupation_categories,
        ("warehouse", "it"), extent_percent, engagement_type, plain_description,
    )
    return res["warehouse"], res["it"]


def _score_profiles(
    title: str | None,
    description_html: str | None,
    municipal: str | None,
    county: str | None,
    language: str | None,
    occupation_categories: str | None,
    profiles: tuple[str, ...],
    extent_percent: int | None,
    engagement_type: str | None,
    plain_description: str | None = None,
) -> dict[str, tuple[int, dict]]:
    """Everything that does not depend on the profile is computed once at the
    top; the loop at the bottom only assembles the per-profile breakdown, in the
    same key order score_vacancy() has always produced."""
    # normalize_text like hard_blocks.check_exclusion does for the same title: 219
    # live titles carry a non-breaking or double space ("Lager\xa0medarbeider")
    # that made multi-word keywords ("team lead", "it support") miss here while
    # the hard block saw them (2026-10-22).
    title_l = normalize_text(title).lower()
    if plain_description is None:
        plain_description = strip_html(description_html)
    text = f"{title_l} {plain_description}".lower()
    clauses = _Clauses(text)

    language_score = 10 if language == "en" else 0

    it_hits, it_kw = _count_keyword_hits(_JOBBNORGE_BOILERPLATE_RE.sub(" ", text), IT_SUPPORT_KEYWORDS)
    # "feilsøking" (troubleshooting) alone is too generic a word to mean
    # IT-support — measured live 2026-08-29: 139 active ads matched it as
    # the ONLY IT-support keyword present, almost all mechanical/industrial
    # titles (Testingeniør, Industrimekaniker, boat/train mechanics...).
    # Only counts when at least one other IT-support keyword is also there.
    # Same for its English twin, which was left ungated when feilsøking was
    # fixed — measured 2026-09-02: 7 active ads had "troubleshooting" as
    # their only IT-support keyword, and all 7 were electrical/mechanical
    # (Electricians ×2, Industrial Maintenance Mechanic, Sheet Metal
    # Workers, Hardware Test Engineer, power systems, a camper-rental
    # manager). Two of them were user-flagged the same day.
    # A target title (IT_TARGET_TITLE_KEYWORDS) is itself a real IT signal, so it
    # switches both gates below off: an "IT-tekniker" ad that mentions
    # "1. linje" or "feilsøking" keeps those hits like any other IT ad.
    target_match = IT_TARGET_TITLE_RE.search(title_l)
    target_title = target_match.group(0) if target_match else None
    # Support-line words ("førstelinje", "1. linje", "andrelinje"...) also mean
    # "first line" of child welfare, vets, law firms, call centres. Measured
    # 2026-10-18: 65 visible ads contain one, 54 of them as the ONLY IT match
    # (Barnevernkonsulent, Skatteetaten "Kompetansemiljø eiendom", brannmester,
    # veterinarian, saksbehandler...), 3 more with only windows/microsoft 365/
    # feilsøking, and Barnevernkonsulent "førstelinje" + "andrelinje" + "microsoft
    # 365" reached the relevance bar. They now count only with a real support
    # keyword next to them (or when the position's own title carries one).
    if (
        not target_title
        and any(kw in LINE_LEVEL_KEYWORDS for kw in it_kw)
        and not any(kw in title_l for kw in it_kw if kw in LINE_LEVEL_KEYWORDS)
        and all(kw in LINE_LEVEL_KEYWORDS or kw in IT_WEAK_CONTEXT_KEYWORDS for kw in it_kw)
    ):
        it_kw = [kw for kw in it_kw if kw not in LINE_LEVEL_KEYWORDS]
        it_hits = len(it_kw)
    if (
        not target_title
        and it_kw
        and all(kw in IT_ALONE_ZERO_KEYWORDS for kw in it_kw)
        and "teknisk support" not in title_l  # a title naming it is a real support role
        and not IT_WORD_TITLE_RE.search(normalize_text(title))  # "IT & Infrastructure Engineer"
    ):
        it_hits, it_kw = 0, []
    # 2026-10-10: the IT-support and dev tracks are zeroed in the "warehouse"
    # profile (matched keywords stay in the breakdown), mirroring how the
    # "it" profile zeroes the warehouse track. Before this the warehouse
    # top-100 held 13 IT-support vacancies — the user switches to "Склад"
    # precisely to not see them.
    # A keyword in the TITLE describes the position itself and counts double
    # (2026-10-10): every role the user actually applied to has its IT word in
    # the title, while the same words in the body are often just the tools
    # list or employer copy. Same cap as before.
    it_title_hits = sum(1 for kw in it_kw if kw in title_l)
    # A target title counts as one keyword in the title (i.e. double, like the
    # rest), once — "IT-driftstekniker" also contains "it-drift".
    # Bare "ikt" as a whole word in the TITLE ("Rådgiver IKT Valdres", "Bli IKT-
    # rådgiver hos Agder politidistrikt", "Systemansvarleg – IKT og helsedata")
    # counts as a target title too, but only when no IT keyword already sits in
    # the title ("IKT-konsulent" must not count twice). Measured 2026-10-18: 12
    # visible titles, all IT roles; in the BODY it is boilerplate ("god IKT-
    # kompetanse", "IKT-systemer" in teacher, nurse and cleaner ads - 216 of
    # 243 body-only matches had no other IT keyword), so title-only.
    if not target_title and not it_title_hits and IKT_TITLE_RE.search(title_l):
        target_title = "ikt"
    if target_title:
        it_title_hits += 2
        it_kw = it_kw + [target_title]
    it_score_if_it = min((it_hits + it_title_hits) * 8, 40)
    # The tag counts only next to a real IT keyword match (2026-10-18): measured
    # on the live corpus, 26 of the 37 visible ads carrying it had NO IT keyword
    # and it alone put a data engineer ("Vil du bygge dataløsninger…"), an SAP
    # SuccessFactors HRIS lead, an Avinor baggage-data role and a Bane NOR
    # service owner into the IT top 30 (+8 and the relevance gate).
    nav_it_tag = _has_nav_it_operations_tag(occupation_categories)

    # Two profiles, 2026-08-27 user-requested toggle: "warehouse" is the
    # 2026-08-18 retarget (production/склад/логистика, current default),
    # "it" restores IT-support as the dominant track by zeroing this
    # track's points — matched keywords still shown in the breakdown for
    # transparency, just worth 0 in this profile, not hidden. Retail is
    # NOT revived in "it" mode — that keyword removal was a separate,
    # permanent decision (see jobsearch-norway-profile memory), independent
    # of which profile is active.
    entry_hits, entry_kw = _count_keyword_hits(text, GENERAL_ENTRY_KEYWORDS)
    # The customer-service words count only next to a real warehouse/production keyword
    # (2026-12-01): ~5% precision on rows where they were the ONLY warehouse match - NAV
    # retail/cafe/call-centre ads ("kundeservice" 258, "kundebehandling" 152 of the 608 such
    # rows measured 2026-10-18). Same rule as IT_ALONE_ZERO_KEYWORDS.
    if entry_kw and all(kw in ENTRY_TITLE_EXEMPT_KEYWORDS for kw in entry_kw):
        entry_hits, entry_kw = 0, []
    # Title match counts double and opens relevance - except the customer-service
    # words (ENTRY_TITLE_EXEMPT_KEYWORDS).
    entry_kw_in_title = sum(1 for kw in entry_kw if kw in title_l and kw not in ENTRY_TITLE_EXEMPT_KEYWORDS)
    entry_track_score_if_wh = min((entry_hits + entry_kw_in_title) * 6, 30)

    dev_hits, dev_kw = _count_keyword_hits(text, DEV_SECURITY_KEYWORDS)
    dev_score_if_it = min(dev_hits * 3, 15)

    is_dev_title = any(kw in title_l for kw in DEV_TITLE_KEYWORDS)
    dev_title_penalty = DEV_TITLE_PENALTY if is_dev_title else 0

    is_entry_level = (
        any(kw in text for kw in ENTRY_LEVEL_PHRASES)
        or any(kw in title_l for kw in ENTRY_LEVEL_TITLE_KEYWORDS)
    )
    entry_level_bonus = 12 if is_entry_level else 0

    is_senior_title = (
        any(kw in title_l for kw in SENIOR_TITLE_KEYWORDS)
        or bool(SENIOR_LEAD_RE.search(title_l))
        or bool(MANAGEMENT_TITLE_RE.search(title_l))
    )
    # Warehouse: any firm years mention. IT: only a requirement of
    # IT_MIN_YEARS_PENALISED+ years (measured 2026-10-22 on 131 live matches: 55
    # ask 1-4 years, 51 ask 5+, 25 are the vague "flere års erfaring"); parsed once
    # here, applied per profile below.
    years_found: list = []
    requires_years = bool(
        _firm_pattern_matches(
            text, YEARS_EXPERIENCE_PATTERNS, years_boilerplate=True, clauses=clauses, found=years_found,
        )
    )
    years_n = _required_years(years_found)
    requires_years_it = years_n is not None and years_n >= IT_MIN_YEARS_PENALISED

    management_matches = _firm_pattern_matches(text, MANAGEMENT_REQUIRED_PATTERNS, clauses=clauses)
    management_penalty = -30 if management_matches else 0

    # "/hybrid)" title shorthand ("Java/Kotlin-utviklere (Oslo/Hybrid)") is
    # trusted unconditionally — titles are short and curated, unlike body
    # text nobody pads a title with an unrelated "hybrid" compound.
    is_remote = _keyword_present_unnegated(text, REMOTE_KEYWORDS) or "/hybrid)" in title_l
    remote_score = 15 if is_remote else 0

    municipal_u = (municipal or "").strip().upper()
    county_u = (county or "").upper()
    if county_u == "VESTLAND":
        municipal_u = PLACE_TO_TIER_MUNICIPAL.get(municipal_u, municipal_u)
    if municipal_u in TIER_1_MUNICIPALS:
        location_score = 15
        location_reason = f"kommune {municipal}: Sogndal/Sogn-regionen"
    elif county_u in TIER_2_COUNTIES or municipal_u in TIER_2_MUNICIPALS:
        location_score = TIER_2_BONUS
        location_reason = f"{municipal or county}: Oslo/Bergen-regionen"
    elif county_u == "VESTLAND":
        location_score = 7
        location_reason = "fylke Vestland"
    else:
        location_score = 0
        location_reason = "utenfor Vestland"

    requires_car = _has_unmet_car_requirement(text, clauses)
    car_penalty = -20 if requires_car else 0

    requires_degree = any(_compile(p).search(text) for p in DEGREE_REQUIRED_PATTERNS)
    degree_penalty = -10 if requires_degree else 0

    # Clause-aware like car_penalty (2026-10-05, /fullreview deep): "Vi
    # krever ikke flytende norsk" and "Flytende norsk er en fordel" used to
    # take the full -20.
    requires_norwegian_fluency = bool(
        _firm_pattern_matches(text, NORWEGIAN_REQUIRED_PATTERNS, clauses=clauses)
    )
    language_penalty = -20 if requires_norwegian_fluency else 0

    # Same "it" profile carve-out as track_general_entry_level above: the
    # Industri og produksjon/Transport og lager BONUS is warehouse-specific
    # and zeroed in "it" mode, but the Salg og service/Reiseliv og mat
    # PENALTY always applies — rejecting retail/hospitality was a separate,
    # permanent decision, not tied to which track is currently favored.
    category_l1 = _parse_occupation_category_level1(occupation_categories)
    # Capped at the single-category value (15), not summed — a listing
    # tagged with both bonus categories (e.g. "Industri og produksjon" +
    # "Transport og lager") is still just one job, not doubly relevant.
    # Live case 2026-08-29: "Ekstrahjelp Skanem Bergen" got +30 from this
    # stacking alone, more than track_general_entry_level's own 30-point cap.
    category_bonus_raw = sum(OCCUPATION_CATEGORY_BONUS.get(c, 0) for c in category_l1)
    # Not when NAV also tags the ad "IT" (2026-10-18): 13 visible ads carry IT
    # plus Industri/Transport and none is warehouse work - a Skatteetaten data
    # scientist ("Bli med og utvikle fremtidens KI-løsninger", 50 in the top
    # 15), "Vil du bygge dataløsninger…", cybersecurity and engineer-network
    # ads, an air-traffic coordinator. The sentence titles evade
    # _PROFESSIONAL_TITLE_RE, so the tag itself has to be the signal. A
    # dev-keyword rule (>= 2 DEV_SECURITY hits) was measured too and dropped:
    # "utvikler"/"programmer" are common verbs, it added only 3 more ads.
    category_bonus_if_wh = min(category_bonus_raw, 15) if "IT" not in category_l1 else 0
    category_penalty = sum(OCCUPATION_CATEGORY_PENALTY.get(c, 0) for c in category_l1)
    category_matched = sorted(category_l1)
    if not category_penalty and (retail_m := RETAIL_TITLE_RE.search(title_l)):
        category_penalty = RETAIL_TITLE_PENALTY
        category_matched.append(f"tittel: {retail_m.group(0)}")

    is_phone_support = any(kw in text for kw in PHONE_SUPPORT_KEYWORDS)
    phone_penalty = -10 if is_phone_support else 0

    # See RELOCATION_MIN_EXTENT_PERCENT/VIKARIAT_LONG_DURATION_RE for the
    # full rationale. Waived inside TIER_1 (local, no relocation needed) and
    # for a remote/hjemmekontor role (is_remote, computed above — physical
    # municipal doesn't matter when the work itself isn't tied to it).
    needs_relocation = municipal_u not in TIER_1_MUNICIPALS and not is_remote
    low_extent = needs_relocation and extent_percent is not None and extent_percent < RELOCATION_MIN_EXTENT_PERCENT
    # Prosjekt is a time-limited contract like Vikariat (2026-10-30 flag: a
    # 5-month "Prosjekt" IT Support in Oslo sat at 78 in the IT top) - same
    # duration gate. Engasjement is deliberately NOT included: the control set
    # holds a 100% Bergen warehouse Engasjement the user marked "interesting",
    # so he does take those (14 visible out-of-region ones score 40+).
    is_vikariat = (engagement_type or "").lower().startswith(("vikariat", "prosjekt"))
    short_vikariat = needs_relocation and is_vikariat and not VIKARIAT_LONG_DURATION_RE.search(text)
    relocation_penalty = (RELOCATION_PENALTY if low_extent else 0) + (RELOCATION_PENALTY if short_vikariat else 0)

    requires_formal_qualification = _has_unmet_formal_qualification(text, clauses)
    formal_qualification_penalty = FORMAL_QUALIFICATION_PENALTY if requires_formal_qualification else 0

    requires_programming_experience = _has_programming_experience_requirement(text, clauses)
    programming_experience_penalty = PROGRAMMING_EXPERIENCE_PENALTY if requires_programming_experience else 0

    context_points = sum(max(v, 0) for v in (location_score, remote_score, language_score, entry_level_bonus))

    results: dict[str, tuple[int, dict]] = {}
    for profile in profiles:
        is_it = profile == "it"
        years_penalised = requires_years_it if is_it else requires_years
        senior_penalty = (-15 if is_senior_title else 0) + (-10 if years_penalised else 0)
        it_score = it_score_if_it if is_it else 0
        nav_it_ops = nav_it_tag and it_score > 0
        nav_it_ops_points = 8 if nav_it_ops and is_it else 0
        entry_track_score = entry_track_score_if_wh if profile == "warehouse" else 0
        dev_score = dev_score_if_it if is_it else 0
        category_bonus = category_bonus_if_wh if profile == "warehouse" else 0

        # Relevance gate (see CONTEXT_GATE_FACTOR). "Relevant" = the active
        # profile's own track matched; for warehouse NAV's category tag also
        # counts, unless the title reads as a professional role.
        if is_it:
            # Two weighted hits, not one: a lone "førstelinje" is also a law
            # firm's / call centre's "first line" (measured 2026-10-10: it made
            # "Bruk jussen til å løse eiendomsspørsmål" a top-10 IT result).
            relevant = it_score >= 16 or nav_it_ops
        else:
            # A lone BODY keyword is not enough (2026-10-18): of 2215 visible
            # warehouse-relevant ads 645 matched exactly one keyword, not in the
            # title and with no NAV category - 608 of them NAV retail/cafe ads
            # ("kundeservice" 258, "kundebehandling" 152, "logistikk" 101), plus
            # "Trainee prosjektledelse serviceanlegg", "Supply Chain Manager" (only
            # "warehouse"), a Statnett trainee, "Desktop Support Engineer" (only
            # "customer service"). About 7 real production titles ("Fabrikkoperatør",
            # "Gjenbruksoperatør") lose the gate too but scored <= 16 anyway. So:
            # a keyword in the title (not on an advisory title, _ADVISORY_TITLE_RE),
            # or two different keywords anywhere (a vikar/deltid title word no longer
            # counts, 2026-10-22 - see GENERAL_ENTRY_KEYWORDS).
            entry_relevant = (
                (entry_kw_in_title > 0 and not _ADVISORY_TITLE_RE.search(title_l))
                or entry_hits >= 2
            )
            relevant = entry_relevant or (category_bonus > 0 and not _PROFESSIONAL_TITLE_RE.search(title_l))
        # IT profile with NOT ONE IT keyword (and no NAV IT-operations tag): the context bonuses
        # (location/remote/English/entry-level) are worth nothing at all, not a quarter
        # (2026-12-01): 20 of the IT top 40 were such rows ("Business Trainees", "Junior
        # Roofer", barnehage ads) sitting at 17-22 on base + a quarter of ~50 context points.
        no_it_signal = is_it and not it_kw and not nav_it_ops
        gate_factor = 0 if no_it_signal else CONTEXT_GATE_FACTOR
        gate_points = 0 if relevant else -(round(context_points * (1 - gate_factor)) + max(category_bonus, 0))

        # Key order is the stored JSON's key order - keep it as it always was.
        breakdown = {
            "language_bonus": {"points": language_score, "language": language},
            "track_it_support": {"points": it_score, "matched": list(it_kw)},
            "nav_it_operations": {"points": nav_it_ops_points, "matched": nav_it_ops},
            "track_general_entry_level": {"points": entry_track_score, "matched": entry_kw},
            "track_dev_security": {"points": dev_score, "matched": list(dev_kw)},
            "dev_title_penalty": {"points": dev_title_penalty, "matched": is_dev_title},
            "entry_level_bonus": {"points": entry_level_bonus, "matched": is_entry_level},
            "senior_penalty": {
                "points": senior_penalty,
                "matched": {"senior_title": is_senior_title, "years_required": years_penalised},
            },
            "management_penalty": {"points": management_penalty, "matched": list(management_matches)},
            "remote_bonus": {"points": remote_score, "matched": is_remote},
            "location_bonus": {"points": location_score, "reason": location_reason},
            "car_penalty": {"points": car_penalty, "matched": requires_car},
            "degree_penalty": {"points": degree_penalty, "matched": requires_degree},
            "norwegian_fluency_penalty": {"points": language_penalty, "matched": requires_norwegian_fluency},
            "occupation_category_bonus": {
                "points": category_bonus + category_penalty, "matched": list(category_matched),
            },
            "phone_support_penalty": {"points": phone_penalty, "matched": is_phone_support},
            "relocation_worthiness_penalty": {
                "points": relocation_penalty,
                "matched": {"low_extent": low_extent, "short_vikariat": short_vikariat},
            },
            "formal_qualification_penalty": {
                "points": formal_qualification_penalty, "matched": requires_formal_qualification,
            },
            "programming_experience_penalty": {
                "points": programming_experience_penalty, "matched": requires_programming_experience,
            },
            "context_gate": {"points": gate_points, "matched": not relevant},
        }

        base = 10
        total = base + sum(v["points"] for v in breakdown.values())
        total = max(0, min(100, total))
        breakdown["base"] = base
        breakdown["total"] = total
        results[profile] = (total, breakdown)

    return results


# Only trusted when "kr"/"kr." directly precedes the figure — a bare 6-digit
# number alone is far too likely to be a phone number, org number, postal
# code, or reference ID. Verified live 2026-07-17: a loose \d{6} match hit
# 1164/1983 descriptions (almost all noise — dates, IDs); requiring the "kr"
# prefix narrowed that to 549/1983 genuine salary mentions, spot-checked.
SALARY_RE = re.compile(
    # (?!\d): the {4,10} tail is a hard length cap, so "kr 520 000 2026" used to
    # be cut mid-number to "kr 520 000 202" (review 2026-10-05); the guard
    # makes the regex backtrack to the last complete group instead.
    r"kr\.?\s?\d[\d\s.]{4,10}(?:\s?[-–]\s?\d[\d\s.]{4,10})?(?!\d)",
    re.I,
)

# "kr" as a SUFFIX instead of a prefix — "lønn mellom 380 000 og 520 000 kr",
# "årslønn 397 000 - 494 200 kr". Missed entirely by SALARY_RE above (live
# case, 2026-09-02: real "lønn mellom X og Y kr" text, salary badge blank).
# A bare number-then-kr suffix alone is just as noisy as the bare-number
# problem SALARY_RE already guards against — measured live: 211/~9800
# descriptions have one with no "kr"-prefix match, and most are referral
# bonuses/student-loan write-offs ("Hos oss får du 20 000 kr i sign-on"),
# not salary. Anchoring on a lønn/årslønn keyword within 40 chars before the
# figure narrows that to 85, spot-checked clean (one stray "vi avlønner med
# 10 000 kr pr veiledet student" — a mentoring stipend, not the job's own
# salary — accepted as noise at this rate).
SALARY_SUFFIX_RE = re.compile(
    r"(?:lønn\w*|årslønn)\b[^.]{0,40}?\d[\d\s.]{4,10}(?:\s?(?:og|til|[-–])\s?\d[\d\s.]{4,10})?\s?kr\b",
    re.I,
)


# Thousands-group-aware (2026-10-05, /fullreview deep): the previous
# `\d[\d\s.\xa0]*\d` glued ANY adjacent digit runs into one number —
# "Lønn kr 500 000 20 stillinger" became 50 000 020, "kr 520 000 31.12.2026"
# became 52 000 031. A separator only continues a number when exactly three
# digits follow it. Also (review 2026-10-05) a group must not be followed by a
# further digit ("520 000 2026" is 520 000 + a year, not 520 000 202), and at
# most 7 digits make a salary: "1 000 000" (1-digit lead, two groups) or
# "NNN NNN" (one group) — so "kr 600 000 100" is 600 000 plus unrelated text.
_SALARY_NUMBER_RE = re.compile(
    r"\d[ .\xa0]\d{3}[ .\xa0]\d{3}(?!\d)|\d{1,3}[ .\xa0]\d{3}(?!\d)|\d+"
)
# What may sit between the two ends of a range ("380 000 og 520 000",
# "522.600-635.600"); anything else between two numbers means the second one
# is unrelated trailing text, not part of the salary.
_SALARY_RANGE_GAP_RE = re.compile(r"\s*(?:og|til|[-–])\s*", re.I)


def _format_salary(raw_match: str) -> str:
    """Numbers only, normalized to a single space thousand-separator, 'kr'
    prefix — regardless of which regex matched or how the source spaced/
    punctuated it (space, dot, nbsp all appear in the wild; the lønn-suffix
    match also drags along words like "lønn mellom ... og"). User feedback,
    2026-09-02: the badge is a compact list-row tag, the surrounding words
    are read-once noise there even when they're informative in the source
    text — collapse everything to what the badge actually needs."""
    nums = []
    prev_end = None
    for m in _SALARY_NUMBER_RE.finditer(raw_match):
        if prev_end is not None and (
            len(nums) >= 2 or not _SALARY_RANGE_GAP_RE.fullmatch(raw_match[prev_end:m.start()])
        ):
            break
        digits = re.sub(r"[\s.\xa0]", "", m.group(0))
        if digits:
            nums.append(f"{int(digits):,}".replace(",", " "))
        prev_end = m.end()
    if not nums:
        return raw_match.strip(" .-")
    return "kr " + " – ".join(nums[:2])


def _parse_salary(text: str | None) -> str | None:
    if not text:
        return None
    m = SALARY_RE.search(text)
    if not m:
        m = SALARY_SUFFIX_RE.search(text)
    if not m:
        return None
    return _format_salary(m.group(0))


_SALARY_FIGURE_RE = re.compile(r"\d[\d\s.]*")


def _salary_min_value(salary_text: str | None) -> int | None:
    """First figure in an already-matched salary_text (still has its "kr"
    prefix), thousand separators stripped, as a plain int for `>=` filtering.
    Not a normalized annual/monthly value — see the salary_min column
    comment in db.py for why that distinction matters here."""
    if not salary_text:
        return None
    m = _SALARY_FIGURE_RE.search(salary_text)
    if not m:
        return None
    digits = re.sub(r"[\s.]", "", m.group(0))
    return int(digits) if digits else None


_NORM_SUFFIX_RE = re.compile(r"\b(as|asa|kf|ans)\b\.?", re.I)
_NORM_STRIP_RE = re.compile(r"[^a-z0-9æøå ]")


def _dedup_key(business_name: str | None, title: str | None, municipal: str | None) -> tuple[str, str, str]:
    def norm(s):
        s = (s or "").lower()
        s = _NORM_SUFFIX_RE.sub("", s)
        s = _NORM_STRIP_RE.sub(" ", s)
        return re.sub(r"\s+", " ", s).strip()
    return (norm(business_name), norm(title), (municipal or "").strip().upper())


# A summary-only Jobbnorge row (~90-256 chars, before its own full-text
# backfill runs) isn't substantial enough to lend — same rough cutoff
# jobbnorge_client.py itself uses to detect "already enriched" (300) minus
# some margin, since a merely-decent summary is still much more signal
# than finn.no's bare title.
_LENDABLE_DESCRIPTION_MIN_LEN = 200


def _build_description_lender_lookup(rows) -> dict[tuple, tuple[str, str]]:
    """dedup_key -> (lender_uuid, description) for NAV/Jobbnorge rows with a
    substantial description — finn.no rows matching one on employer+title+
    municipal borrow its text for scoring, since finn.no's robots.txt rules
    out ever fetching a real description of its own (see finn_client.py).

    Matching on employer+title+municipal (not employer+municipal alone) is
    the whole point, not a nicety: a large employer (a kommune, a chain)
    posts many distinct jobs at once, so an employer-only match would
    confidently score a finn listing using a COMPLETELY UNRELATED job's
    text. Measured live 2026-07-18 on the real DB: employer+municipal alone
    over-counted matches at 19/60 finn rows; the correct employer+title+
    municipal key found the true, safe number — 11/60 (18%).

    Also used by linkedin rows (2026-08-09) — same shape of gap: LinkedIn's
    job-alert digest emails carry title/employer/location only, no
    description, and we deliberately don't fetch linkedin.com job pages to
    fill it in (ban risk to the user's real profile, see linkedin_client.py's
    own docstring).

    Several lenders can share one key (live 2026-10-22: 411 active keys, 7 of
    them reached by a finn/LinkedIn row, with DIFFERING texts - e.g. a NAV and
    a Jobbnorge copy, or two NAV ads of one employer). The old last-write-wins
    loop followed the order of an unordered SELECT, so which text a finn row
    borrowed - and thus its score - could flip between runs (same class as the
    2026-08-15 dedup tie-break bug). The winner is now a pure function of the
    data: NAV before Jobbnorge, then the longest description, then the
    smallest uuid; input order no longer matters."""
    lookup: dict[tuple, tuple[str, str]] = {}
    rank: dict[tuple, tuple] = {}
    for row in rows:
        if row["source"] not in ("nav", "jobbnorge"):
            continue
        description = row["description"]
        if not description or len(strip_html(description)) < _LENDABLE_DESCRIPTION_MIN_LEN:
            continue
        key = _dedup_key(row["business_name"], row["title"], row["municipal"])
        this_rank = (row["source"] != "nav", -len(description), row["uuid"])
        if key not in rank or this_rank < rank[key]:
            rank[key] = this_rank
            lookup[key] = (row["uuid"], description)
    return lookup


def rescore_one(conn, uuid: str) -> dict | None:
    """Same per-row scoring work as rescore_all()'s loop body, for a single
    row — used right after manually adding a vacancy (web/app.py's "Додати
    вакансію" form) so it gets an immediate score instead of sitting
    unscored until the next full sync. Deliberately skips the description-
    lending and cross-source-dedup passes that wrap the loop in
    rescore_all(): those are batch concerns (borrowing a description from a
    matching NAV/Jobbnorge row, deciding which physical duplicate "wins")
    that don't apply to a single freshly-added row in isolation — a manual
    add already carries whatever description the user typed in."""
    import db
    from hard_blocks import check_exclusion
    from jobbnorge_client import _parse_extent_percent

    row = db.get_vacancy(conn, uuid)
    if row is None:
        return None

    description = row["description"]
    language = row["language"]
    plain_description = strip_html(description)

    extent_pct = _parse_extent_percent(row["extent"], row["title"], plain_description)
    if extent_pct != row["extent_percent"]:
        db.set_extent_percent(conn, uuid, extent_pct)

    salary = _parse_salary(plain_description)
    salary_min = _salary_min_value(salary)
    if salary != row["salary_text"] or salary_min != row["salary_min"]:
        db.set_salary_text(conn, uuid, salary, salary_min)

    is_excluded, reason = check_exclusion(
        row["title"], plain_description, row["county"], extent_pct, municipal=row["municipal"],
    )
    db.set_exclusion(conn, uuid, is_excluded, reason)

    (score, breakdown), (score_it, breakdown_it) = score_both_profiles(
        row["title"], description, row["municipal"], row["county"], language,
        row["occupation_categories"], extent_percent=extent_pct,
        engagement_type=row["engagement_type"], plain_description=plain_description,
    )
    db.set_score(conn, uuid, score, breakdown)
    db.set_score_it(conn, uuid, score_it, breakdown_it)
    db.forget_rescore_cache(conn, uuid)  # its own verdict there may be stale now

    return {"score": score, "score_it": score_it, "excluded": is_excluded, "exclusion_reason": reason}


# Modules whose code decides rescore_all's per-row results: scoring and
# hard_blocks themselves, textnorm (normalize_text), db (strip_html) and
# jobbnorge_client (_parse_extent_percent). Whole files are hashed on purpose:
# any edit to them - a keyword, a regex, a threshold - invalidates every cached
# row, at the cost of one full rescore after an unrelated db.py change.
_RESCORE_CODE_MODULES = ("scoring", "hard_blocks", "textnorm", "db", "jobbnorge_client")


@functools.lru_cache(maxsize=None)
def _rescore_code_fingerprint() -> str:
    import sys
    import db  # noqa: F401  (make sure every listed module is loaded)
    import hard_blocks  # noqa: F401
    import jobbnorge_client  # noqa: F401
    import textnorm  # noqa: F401

    h = hashlib.sha256(sys.version.encode())  # unicodedata/re behaviour
    for name in _RESCORE_CODE_MODULES:
        h.update(name.encode())
        h.update(Path(sys.modules[name].__file__).read_bytes())
    return h.hexdigest()


def _rescore_input_hash(fingerprint: str, row, description: str | None, language: str | None) -> str:
    """Every value the row's own scoring work reads (description and language
    AFTER borrowing), plus the code fingerprint."""
    payload = json.dumps(
        [fingerprint, row["title"], description, row["municipal"], row["county"], language,
         row["occupation_categories"], row["extent"], row["engagement_type"]],
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _rescore_output_hash(score, breakdown_json, score_it, breakdown_it_json) -> str:
    """Ties a cache entry to the exact score columns it was computed with, so
    a row whose scores were written by anything else (rescore_one, a manual
    edit, a restored backup) is recomputed instead of trusted."""
    payload = json.dumps([score, breakdown_json, score_it, breakdown_it_json], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def rescore_all(conn, use_cache: bool = True) -> dict:
    """Rescores every ACTIVE row. `use_cache=False` recomputes every row even
    when its inputs and the scoring code are unchanged (the results are the
    same either way; for checking exactly that)."""
    import db
    from hard_blocks import check_exclusion
    from jobbnorge_client import _parse_extent_percent

    rows = db.iter_scorable_vacancies(conn)
    fingerprint = _rescore_code_fingerprint()
    cache = db.load_rescore_cache(conn) if use_cache else {}
    cache_entries: list[tuple] = []
    recomputed = 0
    lender_lookup = _build_description_lender_lookup(rows)
    # Rows hidden as a cross-source "Дублікат" going into this pass. Read
    # BEFORE the loop: the loop resets every row's exclusion to its own
    # hard-block verdict, which would otherwise erase this fact (see
    # _keep_orphaned_duplicate_exclusions).
    previously_duplicate = {
        r[0] for r in conn.execute(
            "SELECT uuid FROM vacancies WHERE status = 'ACTIVE' AND excluded = 1 "
            "AND exclusion_reason LIKE 'Дублікат%'"
        )
    }
    excluded_count = 0
    all_candidates: list[dict] = []  # every scored row, for hard-block propagation + the dedup pass after
    # The loop below only READS (rows were fetched up front, nothing in it
    # queries the DB), so its writes are collected and applied in ONE
    # transaction afterwards (db.apply_rescore_batch) - 2026-10-20: 36 498
    # per-row commits were 2.4 s of fsync plus the per-call statement overhead.
    # Side effect: an exception inside the loop now leaves the DB untouched
    # instead of half-rescored.
    borrowed_updates: list[tuple] = []
    extent_updates: list[tuple] = []
    salary_updates: list[tuple] = []
    score_updates: list[tuple] = []
    for row in rows:
        description = row["description"]
        language = row["language"]
        detected = False

        # finn.no and linkedin rows never have a real description of their
        # own (see finn_client.py / linkedin_client.py) — borrow one from a
        # matching NAV/Jobbnorge listing if one exists. Skip when the
        # current description is neither empty nor a previous borrow — that
        # would mean something else (a future manual-entry feature) put
        # real text there, and this must never clobber it.
        if row["source"] in ("finn", "linkedin") and (row["description_borrowed_from"] or not description):
            key = _dedup_key(row["business_name"], row["title"], row["municipal"])
            lender = lender_lookup.get(key)
            if lender is None and row["description_borrowed_from"] and description:
                # Lender gone (INACTIVE/deleted, or no longer long enough) —
                # KEEP the borrowed text, don't clear it (2026-10-05). Clearing
                # dropped the hard-blocks the text carried, so a closed/blocked
                # job resurfaced as a fresh unblocked finn/LinkedIn row the
                # moment its NAV/Jobbnorge twin expired. The row is retired by
                # age instead (db.retire_stale_digest_rows).
                lender = (row["description_borrowed_from"], description)
            lender_uuid, description = lender or (None, None)
            if description != row["description"] or lender_uuid != row["description_borrowed_from"]:
                # Only re-detect language when something actually changed —
                # code-review 2026-07-19 found this used to run
                # detect_language unconditionally on every pass (even
                # unchanged ones, duplicating set_borrowed_description's own
                # internal detection on the passes that did change).
                language = db.detect_language(description)
                borrowed_updates.append((description, lender_uuid, language, row["uuid"]))
                detected = True
        if language is None and description and not detected:
            # A NULL language next to a real description is "never detected" (the
            # digest-upsert bug, db.upsert_vacancy_row, 2026-10-22, wiped it for
            # borrowed descriptions and nothing re-detected it while the borrowed
            # text stayed the same). Heal it here; only such rows pay for it.
            language = db.detect_language(description)
            if language is not None:
                borrowed_updates.append((description, row["description_borrowed_from"], language, row["uuid"]))

        # Everything from here to the score_updates append is a pure function
        # of these inputs and the scoring code (_rescore_input_hash). A row
        # whose inputs and code are unchanged since the last pass reuses that
        # pass's results instead of re-running ~4 ms of regex work.
        input_hash = _rescore_input_hash(fingerprint, row, description, language)
        hit = cache.get(row["uuid"]) if use_cache else None
        if (
            hit is not None and hit[0] == input_hash
            and hit[1] == _rescore_output_hash(
                row["score"], row["score_breakdown"], row["score_it"], row["score_it_breakdown"],
            )
        ):
            extent_pct, salary, salary_min, cached_excluded, reason = hit[2:]
            is_excluded = bool(cached_excluded)
            if extent_pct != row["extent_percent"]:
                extent_updates.append((extent_pct, row["uuid"]))
            if salary != row["salary_text"] or salary_min != row["salary_min"]:
                salary_updates.append((salary, salary_min, row["uuid"]))
            if is_excluded:
                excluded_count += 1
            score, score_it = row["score"], row["score_it"]
            score_updates.append((
                1 if is_excluded else 0, reason,
                score, row["score_breakdown"], score_it, row["score_it_breakdown"], row["uuid"],
            ))
            all_candidates.append({
                "uuid": row["uuid"], "score": score, "score_it": score_it, "source": row["source"],
                "key": _dedup_key(row["business_name"], row["title"], row["municipal"]),
                "excluded": is_excluded, "reason": reason, "user_status": row["user_status"],
            })
            continue
        recomputed += 1

        plain_description = strip_html(description)

        # Recomputed for every row on every pass (both sources — NAV never
        # had this at all, jobbnorge only got it at sync time), unconditionally
        # — not "only if still NULL" — so a scoring-regex improvement takes
        # effect on the next rescore instead of needing a separate backfill.
        # Cheap: a regex match against text already in memory.
        extent_pct = _parse_extent_percent(row["extent"], row["title"], plain_description)
        if extent_pct != row["extent_percent"]:
            extent_updates.append((extent_pct, row["uuid"]))

        salary = _parse_salary(plain_description)
        salary_min = _salary_min_value(salary)
        # Also fires when only salary_min is stale (e.g. the column was just
        # added by migration and existing rows have salary_text but a NULL
        # salary_min) — not just when the text itself changed.
        if salary != row["salary_text"] or salary_min != row["salary_min"]:
            salary_updates.append((salary, salary_min, row["uuid"]))

        is_excluded, reason = check_exclusion(
            row["title"], plain_description, row["county"], extent_pct, municipal=row["municipal"],
        )
        if is_excluded:
            excluded_count += 1

        # Second profile, stored separately (score_it/score_it_breakdown) —
        # the "IT-support like before the warehouse retarget" toggle
        # (2026-08-27). Dedup/hard-block decisions below are profile-
        # independent — which physical row is the visible "keeper" of a
        # cross-source duplicate is a structural fact about the vacancy, not
        # something that should flip depending on which profile you're
        # currently viewing. The keeper is ranked by the BEST score across
        # both profiles (twins' descriptions differ, so a copy can be weak
        # for warehouse yet strong for IT; 2026-11-03 Forbrukertilsynet).
        (score, breakdown), (score_it, breakdown_it) = score_both_profiles(
            row["title"], description, row["municipal"], row["county"], language,
            row["occupation_categories"], extent_percent=extent_pct,
            engagement_type=row["engagement_type"], plain_description=plain_description,
        )
        breakdown_json = json.dumps(breakdown, ensure_ascii=False)
        breakdown_it_json = json.dumps(breakdown_it, ensure_ascii=False)
        score_updates.append((
            1 if is_excluded else 0, reason,
            score, breakdown_json,
            score_it, breakdown_it_json,
            row["uuid"],
        ))
        cache_entries.append((
            row["uuid"], input_hash, _rescore_output_hash(score, breakdown_json, score_it, breakdown_it_json),
            extent_pct, salary, salary_min, 1 if is_excluded else 0, reason,
        ))

        all_candidates.append({
            "uuid": row["uuid"], "score": score, "score_it": score_it, "source": row["source"],
            "key": _dedup_key(row["business_name"], row["title"], row["municipal"]),
            "excluded": is_excluded, "reason": reason, "user_status": row["user_status"],
        })

    db.apply_rescore_batch(conn, borrowed_updates, extent_updates, salary_updates, score_updates)
    # After the score writes: a crash between the two leaves rows without a
    # cache entry (recomputed next pass), never an entry without its scores.
    db.save_rescore_cache(conn, cache_entries)

    user_status_synced = _propagate_user_status_across_group(conn, all_candidates)
    excluded_count += _propagate_hard_blocks_across_group(conn, all_candidates)

    # ALL candidates, not only the non-excluded ones: whether a key group is an
    # unambiguous twin set must be judged on every active row (a hard-blocked
    # same-source sibling still proves the key covers distinct postings).
    duplicates_excluded = _exclude_cross_source_duplicates(conn, all_candidates)
    excluded_count += duplicates_excluded
    excluded_count += _keep_orphaned_duplicate_exclusions(conn, all_candidates, previously_duplicate)

    return {
        "scored": len(rows), "recomputed": recomputed,
        "excluded": excluded_count, "user_status_synced": user_status_synced,
    }


def _is_unambiguous_twin_set(sources: list[str]) -> bool:
    """The single rule for "these ACTIVE rows (same _dedup_key) are copies of
    ONE real posting": they span >= 2 distinct sources AND no source occurs
    more than once. If some source appears twice, the key covers >= 2 distinct
    postings of that source (e.g. one Coop ad per store) and a copy from
    another source duplicates only ONE of them — we can't tell which, so NO
    status or hard-block is propagated in such a group (found 2026-10-05,
    review of the same-source fix: nav-a + nav-b + finn-c; trashing nav-a
    archived finn-c, the next rescore filled nav-b from finn-c, and
    delete_archived() deleted all three). Used identically by
    _cross_source_groups (rescore) and set_user_status_with_twins (click)."""
    return len(sources) >= 2 and len(set(sources)) == len(sources)


def _cross_source_groups(candidates: list[dict]) -> list[list[dict]]:
    """Groups of ACTIVE rows sharing a _dedup_key that are an unambiguous twin
    set (_is_unambiguous_twin_set): >= 2 sources, each at most once. Rows of
    the SAME source with the same key are distinct postings, not twins (found
    2026-10-05, /fullreview deep: three separate same-source "Lagermedarbeider
    / Coop AS / BERGEN" ads — one per store — were treated as one posting, so
    trashing one trashed all three and delete_archived() then deleted 3
    rows), and a group containing such a pair is ambiguous, so skipped whole."""
    groups: dict[tuple, list[dict]] = {}
    for c in candidates:
        groups.setdefault(c["key"], []).append(c)
    return [g for g in groups.values() if _is_unambiguous_twin_set([c["source"] for c in g])]


# Which twin's status wins when several non-default ones exist and a 'new'
# twin has to be filled in: most-advanced application stage first. A real
# outcome/progress record beats a mere bookmark ('interesting'), and
# 'archived' (the trash mark, see db.USER_STATUSES) is last on purpose — an
# automatic rescore must never let a trash mark outrank real application
# history. uuid is the final tiebreak so the choice is reproducible.
_STATUS_FILL_PRIORITY = ("offer", "interview", "applied", "rejected", "ignored", "interesting", "archived")


def _status_fill_key(c: dict) -> tuple:
    status = c["user_status"]
    rank = _STATUS_FILL_PRIORITY.index(status) if status in _STATUS_FILL_PRIORITY else len(_STATUS_FILL_PRIORITY)
    return (rank, c["uuid"])


def _propagate_user_status_across_group(conn, candidates: list[dict]) -> int:
    """user_status ('applied', 'interview', ...) is stored per-uuid, but the
    dedup tie-break below (highest score wins, ties broken by a fixed source
    order) can flip which twin of a cross-source duplicate is the visible
    one from one rescore_all() run to the next — same real-world posting,
    different uuid becomes the keeper. If the user had marked the
    now-hidden twin 'applied', the newly-visible one still reads 'new' and
    the tracked application looks lost — same failure shape as the
    2026-07-29 data-loss incident that motivated db.backup_db(). So a twin
    still at 'new' is FILLED from a cross-source twin that carries a
    non-default status, and a flip can never surface a stale 'new'.

    Rewritten 2026-10-05 (/fullreview deep): this used to force the
    uuid-sorted-first non-default status onto EVERY row of the key group,
    over other non-default statuses. Reproduced: the user marks the visible
    keeper 'applied' while its hidden twin is 'interesting' -> the next
    rescore reverted the keeper to 'interesting', and the user could never
    reset a row to 'new' (the twin re-infected it). Now: (a) only groups
    spanning >= 2 distinct sources count (_cross_source_groups), (b) only
    rows still at 'new' are written, never one non-default status over
    another — twins that disagree are left as the user set them, (c) a 'new'
    row only copies from a twin of a DIFFERENT source, picked by
    _STATUS_FILL_PRIORITY (uuid last). A deliberate change on one twin is
    pushed to the others by set_user_status_with_twins() instead — that is
    the user-action path, this one is only the background safety net."""
    import db

    synced = 0
    for group in _cross_source_groups(candidates):
        donors = sorted((c for c in group if c["user_status"] != "new"), key=_status_fill_key)
        if not donors:
            continue
        for c in group:
            if c["user_status"] != "new":
                continue
            donor = next((d for d in donors if d["source"] != c["source"]), None)
            if donor is None:
                continue
            # Conditional write: the snapshot in `candidates` is from the start of the rescore,
            # the user may have changed this row's status since (2026-12-01).
            if not db.fill_user_status_if_new(conn, c["uuid"], donor["user_status"]):
                continue
            c["user_status"] = donor["user_status"]
            synced += 1
    return synced


def set_user_status_with_twins(conn, uuid: str, status: str) -> int:
    """User-action path: sets `status` on `uuid` AND on every ACTIVE
    cross-source twin (same _dedup_key, different source) — unlike the
    rescore-time _propagate_user_status_across_group, this DOES overwrite a
    twin's existing status, because a deliberate click is the only way a
    reset to 'new' or an interesting -> applied change can stick (a
    fill-only background pass would otherwise bring the old value back).
    Same-source rows with the same key are distinct postings and are left
    alone, and when ANY source occurs twice among the ACTIVE rows sharing the
    key the whole group is ambiguous and nothing but `uuid` itself is set
    (see _is_unambiguous_twin_set). Only ACTIVE twins, matching what
    rescore_all groups: stamping a dead INACTIVE row with a non-'new' status
    would make delete_inactive keep it forever.

    Validates like db.set_user_status (ValueError on an unknown status,
    before anything is written). Returns the number of rows set, including
    `uuid` itself (0 if `uuid` doesn't exist)."""
    import db

    if status not in db.USER_STATUSES:
        raise ValueError(f"Unknown user_status: {status!r}")
    row = db.get_vacancy(conn, uuid)
    if row is None:
        return 0
    key = _dedup_key(row["business_name"], row["title"], row["municipal"])
    # Same key => same municipal component, so pre-filter on it in SQL and
    # only run the regex-heavy full key on the few rows that remain (this
    # used to load and key every ACTIVE row on each click, 2026-10-05).
    # SQLite's own upper()/trim() are ASCII-only (they would never match
    # 'ÅLESUND'), so register the exact Python expression _dedup_key uses.
    conn.create_function("dedup_municipal", 1, lambda m: (m or "").strip().upper(), deterministic=True)
    same_key = [
        r for r in conn.execute(
            "SELECT uuid, source, business_name, title, municipal FROM vacancies "
            "WHERE status = 'ACTIVE' AND uuid != ? AND dedup_municipal(municipal) = ?",
            (uuid, key[2]),
        ).fetchall()
        if _dedup_key(r["business_name"], r["title"], r["municipal"]) == key
    ]
    # `uuid` itself counts as a member of the group (even if it is INACTIVE:
    # then it is a copy too, and a same-source ACTIVE row would still make
    # the group ambiguous).
    if not _is_unambiguous_twin_set([row["source"], *(r["source"] for r in same_key)]):
        twins = []
    else:
        twins = [r["uuid"] for r in same_key]
    for u in [uuid, *twins]:
        db.set_user_status(conn, u, status)
    return 1 + len(twins)


def _propagate_hard_blocks_across_group(conn, candidates: list[dict]) -> int:
    """A hard block (sikkerhetsklarering, missing authorisation, etc.) is a
    fact about the real-world JOB, not about which source's scraped copy
    happened to contain matchable text. Live case (2026-08-10): a Politiets
    IT-enhet posting requiring sikkerhetsklarering was correctly blocked on
    its NAV/Jobbnorge copies (full description, regex matched), but its
    finn.no copy — same job, slightly different/shorter scraped text — did
    NOT match the clearance regex and stayed visible, unblocked, at 47%.
    Once one copy in a cross-source dedup group is hard-blocked for a real
    reason, every other copy in that group describes the same job and must
    be blocked too, before the (separate) highest-score-wins dedup pass
    below ever sees them.

    Restricted 2026-10-05 (/fullreview deep) to groups spanning >= 2
    distinct sources, and a block is only copied from a row of a DIFFERENT
    source (see _cross_source_groups): a per-row fact like an extent-based
    block (this posting is 20 %) must not leak onto a different same-source
    posting that merely shares employer+title+municipal."""
    import db

    propagated = 0
    for group in _cross_source_groups(candidates):
        # Snapshot of the rows blocked BEFORE this pass, in a fixed order —
        # a row blocked by propagation below must not itself become a donor.
        donors = sorted((c for c in group if c["excluded"] and c["reason"]), key=lambda c: c["uuid"])
        if not donors:
            continue
        for c in group:
            if c["excluded"]:
                continue
            donor = next((d for d in donors if d["source"] != c["source"]), None)
            if donor is None:
                continue
            db.set_exclusion(conn, c["uuid"], True, donor["reason"])
            c["excluded"] = True
            c["reason"] = donor["reason"]
            propagated += 1
    return propagated


# Tie-break order when two duplicate copies score identically (common —
# near-identical description text scores near-identically). Roughly
# data-completeness order: nav/jobbnorge/easycruit always carry a real own
# description, finn/linkedin never do (borrowed at best) — see
# jobsearch-norway-sources memory. Anything not listed sorts last.
# Explicit for every live source (2026-08-30, /fullreview deep Stage 4 —
# "manual"/"work.ua" existed in the DB but fell through to the .get()
# fallback of 99 implicitly) — both are hand-entered/low-volume sources,
# deliberately lowest priority: if the same posting also appears via an
# official feed, that copy should win the tiebreak as the visible keeper.
_SOURCE_TIE_BREAK_PRIORITY = {
    "nav": 0, "jobbnorge": 1, "easycruit": 2, "finn": 3, "linkedin": 4,
    "work.ua": 5, "manual": 6,
    # 2026-12-01: hand-entered/low-volume sources that fell to the implicit 99 are listed explicitly.
    "facebook": 7, "nuu": 8,
}


def _keep_orphaned_duplicate_exclusions(conn, candidates: list[dict], previously_duplicate: set) -> int:
    """A row hidden as "Дублікат" must stay hidden when its twin closes.

    rescore_all only sees ACTIVE rows, so once the keeper (the NAV/Jobbnorge
    twin) goes INACTIVE the group shrinks to one row, the dedup pass no
    longer fires, and the finn/LinkedIn copy surfaces as a fresh "new"
    listing for a job that is already closed — finn/LinkedIn rows are never
    marked INACTIVE themselves (the digest re-parse forces ACTIVE), so
    nothing else would ever hide it again until the 60-day retirement
    (db.retire_stale_digest_rows). Found 2026-10-05 (/fullreview deep,
    Stage 2 item 3 across time) and reproduced on master.

    Only re-applies the exclusion to a row that WAS a duplicate going into
    this pass and has no other-source twin left among the active rows; if
    the twin is still there, _exclude_cross_source_duplicates has already
    decided. Still reversible via the "show excluded" toggle."""
    import db

    sources_by_key: dict[tuple, set] = {}
    for c in candidates:
        sources_by_key.setdefault(c["key"], set()).add(c["source"])

    kept = 0
    for c in candidates:
        if c["uuid"] not in previously_duplicate:
            continue
        if sources_by_key[c["key"]] - {c["source"]}:
            continue  # a twin is still active — the normal dedup pass decides
        row = db.get_vacancy(conn, c["uuid"])
        if row is not None and not row["excluded"]:
            db.set_exclusion(
                conn, c["uuid"], True,
                "Дублікат закритого оголошення — його двійник на іншому джерелі вже неактивний",
            )
            kept += 1
    return kept


def _exclude_cross_source_duplicates(conn, candidates: list[dict]) -> int:
    """Same real-world posting appearing under more than one source (NAV +
    finn.no digest, so far — measured live 2026-07-17: 3 confirmed pairs
    out of ~2000 active rows, all TINE/ONEPARK/Gullfunn postings that hit
    both NAV's feed and a finn.no saved-search digest). Small enough in
    practice that a full merge-and-relink UI isn't worth building yet —
    reuses the existing excluded/exclusion_reason mechanism instead: keep
    the row with the best score across both profiles (max of score and
    score_it, so the choice never flips with the UI toggle), flag the rest. Auditable and
    reversible via the same "show excluded" toggle hard_blocks already
    uses, not a silent delete.

    The sort key must be fully deterministic — score alone isn't, because
    ties are common and Python's stable sort then falls back to `group`'s
    build order, which mirrors iter_scorable_vacancies()'s unordered SELECT
    and isn't guaranteed stable across separate rescore_all() runs. Live
    bug (2026-08-15): with score-only sort, 4 duplicate pairs flipped which
    twin was excluded between two back-to-back rescore_all() runs on the
    same data — harmless that time (both twins were user_status='new'), but
    the flip itself is real: a status tracked on the twin that becomes
    hidden would otherwise look lost (see _propagate_user_status_across_group,
    the other half of this fix). source priority, then uuid, make the
    keeper choice reproducible even when score ties.

    Only identity-proven groups are deduplicated (_cross_source_groups /
    _is_unambiguous_twin_set: >= 2 sources, each at most once - the same rule
    the status and hard-block propagation use). The raw key groups used before
    2026-10-22 also fired for e.g. nav-a + nav-b + jobbnorge-c, where the
    other-source copy duplicates at most ONE of the two NAV ads and the
    highest-score pick hid DISTINCT postings as "Дублікат" (live: 5 groups,
    "Fagarbeider" with both NAV ads hidden). `candidates` is every active row
    (excluded ones too - they still count for the group test); already
    excluded rows are neither keepers nor hidden again."""
    import db

    excluded = 0
    for group in _cross_source_groups(candidates):
        group = [c for c in group if not c.get("excluded")]
        if len(group) < 2:
            continue
        group.sort(key=lambda c: (
            -max(c["score"], c["score_it"]), _SOURCE_TIE_BREAK_PRIORITY.get(c["source"], 99), c["uuid"],
        ))
        keeper = group[0]
        for dupe in group[1:]:
            db.set_exclusion(
                conn, dupe["uuid"], True,
                f"Дублікат — та сама вакансія вже є на джерелі «{keeper['source']}»",
            )
            excluded += 1
    return excluded
