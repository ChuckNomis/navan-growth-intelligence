# Research: business travel signals, lead routing and evidence quality

MASTER_PLAN §6, Phase 1. Retrieval date for all sources: **2026-12-10**.

These findings are hypotheses for the decision system. They are not verified facts about any listed company, and they are not Navan policy.

## Source status

| Status | Meaning |
|---|---|
| **Verified** | The page or PDF was opened. The excerpt is verbatim. |
| **Summary** | The finding comes from a search result summary. The original page was not opened. Do not quote it in the presentation until it is verified. |
| **Vendor** | A commercial source with an interest in the claim. Use it only as context, never as a weight or a threshold. |

## 1. Market context

**S1. GBTA Business Travel Index Outlook 2026** (GBTA press release, republished by Hospitality Net. The page shows "August 4" with no year. The 2026 forecast in the text makes 2026 probable). **Verified.**
URL: https://www.hospitalitynet.org/news/4133788/global-business-travel-spending-to-hit-record-171-trillion-in-2026-while-trips-reach-184-billion-says-gbta-forecast.html

- "forecast to reach a record $1.71 trillion USD in 2026"
- "global business travel spending grew 8.4% in 2025 to $1.59 trillion"
- "projects global business travel spending to increase 7.2% in 2026." Trips: "an increase of 1.3%" (1.82 billion in 2025 to more than 1.84 billion in 2026).
- "The report covers 72 countries and 44 industries and includes survey insights from more than 4,700 business travelers across 66 global markets."

**Implication.** Spend grows faster than trip volume, so the price per trip goes up. A booking count does not give a spend amount. This supports §10: do not change 30-day booking counts into annual dollars.

## 2. What drives company travel spend

**S2. GBTA x ASTA, "Quantifying the Return on Investment of U.S. Business Travel: Company Benchmarking Analysis"** (GBTA and Rockport Analytics; the file name says November 2025, and the document shows no date). **Verified** (text extracted from the PDF).
URL: https://gbta.org/wp-content/uploads/2025-GBTA-x-ASTA-ROI-Company-View-Benchmarking-Report_-FINAL-Nov-2025.pdf

Sample: "over 3,200 U.S. companies from 17 different industry classifications". Small firms are "companies that have between one and 99 employees" (39% of the sample). Medium firms are 36% and large firms are 25%. The excerpt does not give the medium and large boundaries.

Regression on T&E (travel and entertainment) expenditure:

| Driver | Effect on T&E spend | p-value |
|---|---|---|
| 1% more employees | +1.10% | 0.0000 |
| 1% more corporate locations | +0.08% | 0.0020 |
| Low travel-policy enforcement (vs none) | +40.3% | 0.0000 |
| Moderate or high enforcement (vs none) | +62.0% | 0.0000 |

- The report itself says that the enforcement effect is "likely picking up some reverse causality": firms that travel more also manage travel more.
- "capital-intensive sectors (e.g., energy, manufacturing) spend approximately 34% more on travel than balanced firms, whereas labor-intensive industries spend about 27% less."

Average T&E by firm size: large "$2.4M", medium "$466.7K", small "$100.5K".

Average T&E per employee by firm size and enforcement level (USD):

| Firm size | None | Low | Moderate | High |
|---|---|---|---|---|
| Small (1–99) | 5,373.2 | 7,178.0 | 7,195.0 | 6,175.7 |
| Medium | 1,059.7 | 2,278.5 | 2,378.5 | 5,831.1 |
| Large | 349.4 | 829.6 | 834.3 | 621.6 |

- "Small firms, however, spend more per employee than larger firms". The report says that large firms spread T&E over many employees who do not travel.

Average travel spend per employee by industry (from the chart on p.10):

| Industry | Per employee | Industry | Per employee |
|---|---|---|---|
| Utilities | $8.6K | Financial & Insurance | $3.0K |
| Health & Social Work | $6.8K | Prof., Science & Tech | $2.9K |
| Public Admin & Defense | $4.7K | Agriculture | $2.9K |
| Real Estate | $3.6K | Arts & Recreation | $2.8K |
| Retail & Wholesale | $3.1K | Admin & Support Services | $2.8K |
| **All industries** | **$3.0K** | Manufacturing | $2.4K |
| | | Info & Comms | $2.4K |
| | | Construction | $2.3K |
| | | Education | $1.2K |
| | | Transport | $1.2K |
| | | Accommodation & Food | $1.0K |

- I read the chart values in label order. The p.10 text confirms 6 of the 17 values (utilities, health, public administration, food services, education, transport).
- The p.10 text calls these figures "travel spend per dollar of revenue", but the chart title and the units are per employee. This is an error in the source. Use the chart title.
- The report says that business travel is "particularly" important in "Professional Services, Real Estate, and Information & Communications sectors, where success depends heavily on face-to-face client and partner engagement."

**Implications.**

1. Headcount is a real driver of travel spend (elasticity approximately 1.1 in this U.S. sample). This supports the §1.1 employee criterion. It also shows why a stale or wrong employee estimate is a material error.
2. Industry changes the spend per employee by a factor of up to 8.6 ($1.0K to $8.6K). Industry and field work are useful signals for travel intensity.
3. Small firms have a high spend per employee and a large spread. A spend estimate from headcount alone has a wide range. Use it to raise a question, not to set a band.
4. T&E is not GBV booked on a platform. T&E includes entertainment and spend outside a travel platform. The sample is U.S. only, and most rows in our CSV are U.K. companies. Any estimate from S2 is illustrative.

**Illustrative use (not a prediction).** P-018 Greyparrot reports $395,000 GBV with 42 estimated employees, or $9,405 per employee (`docs/dataset_profile.md`). This is above all four small-firm averages in S2 ($5.4K–$7.2K). The gap does not show an error. It is a reason to check the employee estimate and the scope of the reported GBV, as §3.1 already proposes.

## 3. Remote work and travel demand

**S3. Deloitte, Corporate Travel Survey 2024.** **Summary.** https://www.deloitte.com/us/en/insights/industry/transportation/corporate-business-travel-survey/2024
Spend growth expectations stay low for trips that virtual meetings can replace. Return to office is also given as a driver of more travel.

**S4. Wang, Nicolau and Deng (2024), "Videoconferencing Continuance and Business Trip Reduction in the Post-Pandemic Age", *Tourism Management* 101, 104854.** **Summary** (full text not opened).

**S5. McKinsey, "Four emerging themes in business travel" (October 2024).** **Summary.** https://www.mckinsey.com/industries/travel/our-insights/four-emerging-themes-in-business-travel
Some travellers take longer trips because remote work gives them more flexibility.

**Implication.** "Remote-first" does not mean "low travel". It can mean fewer internal trips and more offsites. Keep the §6 caveat: context-dependent, no automatic downgrade.

## 4. Growth signals

**S6. "Are Online Job Postings Informative to Investors?", *Management Science*, DOI 10.1287/mnsc.2019.3450.** **Summary.** https://pubsonline.informs.org/doi/10.1287/mnsc.2019.3450
Investors react positively to an increase in job postings. The reaction is stronger when the postings are for growth, not for replacement.

**S7. Bagger, Fontaine, Galenianos and Trapeznikova, "Vacancies, employment outcomes and firm growth: Evidence from Denmark".** **Summary.** https://halshs.archives-ouvertes.fr/halshs-03761444
A vacancy posting goes with a 4.4 percentage point higher hiring rate, and most of the extra hiring occurs within two months.

**S8. Venture capital and employment (BFI research summary; Census working paper CES-WP-25-49).** **Summary.** https://bfi.uchicago.edu/insight/research-summary/synergizing-ventures, https://www.census.gov/library/working-papers/2025/adrm/CES-WP-25-49.html
VC-backed firms grow employment faster, but VCs select firms that already grow quickly. The effect is mostly correlation, not cause.

**Implications.**

1. Current growth-hiring postings are a stronger growth signal than a funding announcement. A posting is a short-term signal (weeks to months). Use a short freshness window for it (proposed 90 days in §6.1).
2. Funding alone does not prove travel spend. This supports the §6 rule: "no funding-only upgrade".
3. A posting count can include stale or repeated posts. Count distinct current roles. Note travel requirements in the role text.

## 5. Lead scoring and product-qualified leads

**S9. Fit and intent scoring (Clearbit, HG Insights, Pedowitz Group).** **Vendor.**
https://clearbit.com/resources/books/lead-qualification/lead-scoring-basics, https://hginsights.com/blog/account-scoring-benchmarks-what-predicts-conversion/
Practitioners keep "fit" (who the company is) and "intent" (what the company does) as separate scores. HG Insights says that some common signals "barely predict" conversion. I found no peer-reviewed study with validated weights.

**S10. Product-qualified leads (OpenView; Gainsight PLG Index 2022).** **Summary** / **Vendor.**
https://openviewpartners.com/blog/your-guide-to-product-qualified-leads-pqls/, https://www.gainsight.com/resource/benchmark-product-qualified-lead-pql-conversion-rates/
OpenView describes "sales assist" roles in product-led growth. Gainsight claims a 2.8x higher trial conversion with PQLs. This is a vendor figure.

**Implications.**

1. No published weights exist for our problem. Do not invent a weighted score. This supports §8: rubric labels plus a deterministic policy, then calibration on our own labelled cases.
2. Keep fit evidence (size, industry, footprint) and usage evidence (post-signup activity) separate. Usage evidence comes after signup only (temporal isolation, §3).
3. The PQL idea supports the §10 post-signup review: early product usage can justify sales follow-up without a tier change.

## 6. Quality of enrichment data

**S11. B2B data decay figures (Apollo, Landbase, Dun & Bradstreet).** **Vendor.**
https://apollo.io/insights/whats-the-average-rate-of-data-decay-in-a-b2b-contact-database-and-how-do-i-address-it, https://www.dnb.com/perspectives/marketing-sales/6-best-practices-effective-contact-data-management.html
A figure of about 2.1% each month (about 22.5% each year) is repeated, but it goes back to one source. These figures are for contact data, not for company headcount. I found no independent study of how accurate headcount estimates are.

**Implications.**

1. The age of `ZI_company_size_est` is unknown. Treat it as "unknown freshness" (§6.1), not as current.
2. Do not use a decay rate as a model input. There is no reliable number for company headcount.
3. A dated official source is better than an estimate with no date (see §7).

## 7. Official U.K. sources for company size

**S12. Companies Act 2006, section 411.** **Verified.** https://www.legislation.gov.uk/ukpga/2006/46/section/411

- s.411(1): "The notes to a company's annual accounts must disclose the average number of persons employed by the company in the financial year."
- s.411(3): "The average number required by subsection (1) or (1A) is determined by dividing the relevant annual number by the number of months in the financial year."
- The current text applies s.411 to companies not subject to the small companies regime. This point comes from a search summary. It is not in the verified excerpt.

**S13. ACCA, "Disclosing employee numbers" (March 2023).** **Summary.** https://www.accaglobal.com/pk/en/technical-activities/uk-tech/in-practice-ezine-archive/in-practice-archive_2023/March/Disclosing-employee-numbers.html
Small entities must also disclose the average number of employees under FRS 102 paragraph 1AC.33, and they cannot remove it from the filed accounts.

**S14. Companies House Public Data API.** **Summary.** https://developer-specs.company-information.service.gov.uk/
The API has a filing history endpoint (`GET /company/{company_number}/filing-history`) and a separate Document API for downloads. The guide calls the API "beta". A 2022 Companies House FOI answer says that Companies House does not analyse company size.

**Implications.**

1. For U.K. companies, the filed accounts give an official average employee count for a stated financial year. This is a strong, scoped, dated source, but it is late by up to the filing deadline after the year end.
2. The count is for the legal entity, not for the group. Check the entity scope (parent, subsidiary, brand) before use (§6.1).
3. Integration of Companies House is a design option for production. For the PoC, Tavily can find the same filings. A decision to add the API needs an ADR.

## 8. Model confidence and untrusted web content

**S15. Xiong et al., "Can LLMs Express Their Uncertainty? An Empirical Evaluation of Confidence Elicitation in LLMs", arXiv 2306.13063.** **Summary.** https://arxiv.org/pdf/2306.13063
Confidence that a model states in words "exhibits significant overconfidence". Methods that check consistency over samples are better.

**S16. OWASP Top 10 for LLM Applications 2025, LLM01 Prompt Injection.** **Summary** (through HackerOne and Trend Micro, the OWASP page was not opened). https://www.hackerone.com/blog/owasp-top-10-llms-2025-how-genai-risks-are-evolving
Indirect prompt injection comes from content that the model reads, for example a web page. An instruction in the system prompt to ignore injected text does not give reliable protection. The recommended controls are to keep external content separate from user prompts, give the minimum privilege, and add human review for critical actions.

**Implications.**

1. Do not use a model's stated confidence as a gate. Use the evidence sufficiency rubric, the validation of excerpts, and consistency over repeated runs (§12.1 B). This matters more for Ergo, which does not accept `temperature` (see `docs/progress.md`).
2. Treat all Tavily content as data. The research agent gets read-only tools. The policy engine, not the model, sets the tier. Add a test with an injected instruction in a page (§12.1 C).

## 9. Evidence → signal → dimension → action

The strength column uses the findings above. It is a starting hypothesis, not a weight.

| Evidence | Signal | Rubric dimension (§8) | Strength | Possible action (policy, §9) |
|---|---|---|---|---|
| Entered GBV | Reported demand | Spend band | Direct, but can be stale or wrong | Baseline tier |
| Official filed average employees (U.K. s.411), current year | Scale | Spend band (proxy), baseline input | Strong, scoped, dated (S12) | Baseline recompute if it crosses 150 |
| Enriched employee estimate (ZI) | Scale | Baseline input | Medium, unknown age (S11) | Provisional baseline |
| Industry with field or client-facing work | Travel intensity | Travel intensity | Medium (S2: factor of 8.6 between industries) | Qualification priority |
| Number of offices or sites | Inter-site travel | Travel intensity, support complexity | Weak to medium (S2: +0.08% for 1% more locations) | Onboarding review |
| Job postings that require travel | Travel intensity | Travel intensity | Medium-high, role-specific | Qualification priority |
| Current growth-hiring postings | Growth | Growth | Medium, short-lived (S6, S7) | Qualify growth (`QUALIFY_GROWTH`) |
| Funding round | Resources | Growth | Weak (S8: selection effect) | Never upgrade on funding only |
| Remote-first statement | Travel pattern | Travel intensity | Context-dependent (S3–S5) | No automatic downgrade |
| Multiple entities or countries | Complexity | Support complexity | Medium | Onboarding assistance (`HIGH_SUPPORT_NEED`) |
| Post-signup travelers, bookings, trend | Usage | Post-signup revision only | Strong for adoption, no dollar value | Confirm, investigate or follow-up change (§10) |
| Model's stated confidence | None | None | Unreliable (S15) | Not used as a gate |

## 10. Gaps and limits

- **No validated weights.** I found no peer-reviewed study of lead scoring for travel management. The system must stay rule-based and be calibrated on our own labels.
- **U.S. data for a mostly U.K. dataset.** S2 is a U.S. sample. I found no comparable U.K. per-employee table. The GBTA U.K. ROI study (https://gbta.org/research/2025-UK-ROI-Study/) was found but not read.
- **Cost per trip.** The figures from secondary sites do not agree (for example $1,128 vs $1,293 vs $1,425 for a domestic or average trip), and the definitions differ. I did not use them. A scenario estimate (§8) needs a cited value. Until we have one, do not make the estimate.
- **Headcount estimate accuracy.** No independent study was found.
- **Summary sources.** S3–S11 and S13–S16 must be opened and quoted before the presentation uses them.
- **Pages not reached.** BusinessWire returned HTTP 403 for the GBTA 2026 press release. Hospitality Net had the same text (S1).

## 11. Inputs for the next Phase 1 tasks

1. **Source rubric:** use the four classes in §6.1. Add "official filing" as a direct, scoped source with the financial year as its date.
2. **Travel intensity rubric:** use industry field work, travel in job postings and client site delivery. Do not use funding or headcount alone.
3. **Spend band rubric:** reported GBV first. Use benchmarks from S2 only to raise a plausibility question, never to set a band.
4. **Growth rubric:** current growth-hiring postings and dated expansion news. Funding alone gives `unknown` or `stable`, not `growing`.
5. **Policy:** no tier change from a proxy alone. A follow-up change is allowed. This matches §9.
