# PDPL data-handling note: W3 Discovery + Retrieval

**Project:** Dubai Business Setup Research Copilot
**Stream:** W3 (search, page download, text extraction)
**Status:** Draft for integrator review. This note describes how the system is designed. It is not legal advice.
**Law checked:** _Federal Decree by Law No. (45) of 2021 Concerning the Protection of Personal Data_ (the "PDPL"). Official English text on uaelegislation.gov.ae, legislation 1972, read on 2026-11-23.

## 1. The law in brief (what we checked)

| Point               | What the official text says                                                                                                                                                                                         | Article           |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------- |
| Official title      | "Federal Decree by Law No. (45) of 2021 Concerning the Protection of Personal Data"                                                                                                                                 | Title             |
| In force            | From 2 January 2022                                                                                                                                                                                                 | Art. 31           |
| Personal data       | Any data about a specific natural person, or data that can identify one directly or indirectly (name, image, ID number, etc.)                                                                                       | Art. 1            |
| Processing          | Any operation on personal data, including collecting, storing, sharing and erasing                                                                                                                                  | Art. 1            |
| Who it covers       | Data subjects in the UAE; controllers/processors in the UAE; controllers/processors abroad processing data of people in the UAE                                                                                     | Art. 2(1)         |
| Not covered         | Government data and government entities; security/judicial authorities; personal use; health and banking/credit data under their own laws; free-zone companies with their own data-protection law (e.g. DIFC, ADGM) | Art. 2(2)         |
| Sending data abroad | Allowed to countries with adequate protection (Art. 22) or, without it, only in listed cases such as a protective contract or the data subject's explicit consent (Art. 23)                                         | Arts. 22-23       |
| Regulator           | UAE Data Office, set up by Federal Decree-Law No. 44 of 2021                                                                                                                                                        | Preamble / Art. 1 |

## 2. Public data only

W3 only touches two kinds of data.

1. **Search queries.** W2's planner writes 2-3 short queries per research question (for example "MOHRE new work permit fees"). W3 sends them to the search providers.
2. **Public web pages from official UAE sources.** Only pages on `ALLOWED_DOMAINS` (`app/discovery/domains.py`: u.ae, dubai.ae, dubaidet.gov.ae, investindubai.gov.ae, mohre.gov.ae, gdrfad.gov.ae, icp.gov.ae, uaelegislation.gov.ae, dmcc.ae, difc.ae, dda.gov.ae) get past the filter. These are rules, fees and procedures that government bodies publish for everyone to read.

W3 never logs in, never submits forms, never accepts or stores cookies between requests, and never tries to get past captchas or anti-bot pages. A page that blocks us is marked `blocked` and replaced with the next official result.

## 3. No personal data stored

- W3 does not collect, ask for or store information about the person using the copilot. No name, email, Emirates ID, IP address or account.
- The `session_id` is used only inside our own process. It is **never** sent to Tavily or DuckDuckGo.
- Official pages can mention people by name, for example an official quoted in a press release. W3 does not search for people, build profiles, or pull names out on purpose. Any such names are incidental public text and are used only to answer the business-setup question.
- `canned_cache/` holds 8-14 official government pages saved for offline demos. They contain public rules and fees, not personal records.
- `tests/w3_discovery/fixtures/` holds recorded search-engine results (titles, URLs, snippets) for the same public topics.

## 4. Search queries leave the UAE (cross-border note)

Tavily (BYOK search API) and DuckDuckGo are run outside the UAE. If a user types personal details into their question (for example their own name or passport number), those words _could_ end up in a query sent abroad (PDPL Arts. 22-23).

Mitigations:

- **W5 (UI):** show a short notice on the question form: "Do not include personal details. Ask about business rules, not about yourself by name."
- **W2 (planner):** queries describe topics ("freelance permit Dubai cost") and should not copy names or ID numbers from the user's text. _Open item for W2 to confirm._
- **W3:** adds nothing about the user to queries, sends only the query text plus the official domain list, and keeps no copy of queries outside the session.

## 5. API keys handled as secrets

- `TAVILY_API_KEY` lives only in `.env`. The integrator sends it privately; it is never committed or zipped.
- The key is read from the environment at call time and sent only in the HTTPS `Authorization` header to `api.tavily.com`.
- The key is never written to logs, error messages, fixtures or the canned cache. `record_fixtures.py` saves the request body, and the body contains no key.
- If the key is missing, Tavily is skipped and DuckDuckGo (no key) is used.

## 6. Retention: session only

- **Design target:** search results and page text are kept only for the life of one research session, to build that session's report.
- W3 itself keeps nothing between sessions except the canned cache and test fixtures (public pages, see §3).
- **Open item for W1:** session data (sources, evidence, events) is stored in SQLite by the orchestrator. W1 to confirm how and when a session's rows are deleted, so that "session only" is true end to end.

## 7. Summary

| Question                                | Answer                                                                                  |
| --------------------------------------- | --------------------------------------------------------------------------------------- |
| Do we process personal data on purpose? | No. Public official pages only.                                                         |
| Do we store user identity?              | No.                                                                                     |
| Can personal data leave the UAE?        | Only if a user types it into a question. Reduced by a UI notice and topic-only queries. |
| Are secrets protected?                  | Yes. `.env` only, header only, never logged or shipped.                                 |
| How long is data kept?                  | Session only (W1 to confirm the deletion mechanism).                                    |
