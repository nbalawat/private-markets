# Knowledge graph curation for private markets: process, ontology guidance and gap analysis

**Status:** research note, for review · **Date:** 2026-12-13 · **Scope:** PM-ONT (`model/ontology.yaml`), PM-CDM (`model/canonical/*.yaml`), KG hydration (`src/pm_canonical/graph.py`, `src/pipelines/kg/build_graph.py`)

**How to read the citations.** `[Rn]` refers to the reference list in section 12. Every URL was accessed on 2026-12-13.
- **(verified)** means the claim was checked this session against the primary artifact. For example, FIBO class IRIs were read from the ontology source files in `edmcouncil/fibo` on branch `master`. The latest release tag there is `master_2026Q3`, published 2026-10-20.
- **(background)** means the claim comes from well-established literature that was not re-fetched this session.
- **Uncertain** marks a claim that is uncertain or time-sensitive.

---

## 1. Executive summary

1. **The industry process is stable, and our design already follows its core.** The process is: competency questions, then ontology, then declarative source-to-graph mapping, then identity resolution, then provenance and time, then validation, then human curation, then versioned release. Our design already has several of these pieces:
   - a declarative ontology with SQL mappings (comparable to R2RML/RML in intent);
   - stable `'<Class>:<key>'` node IDs;
   - per-element provenance (`source`, `method`, `confidence`, `hydrated_at`);
   - valid-time on edges;
   - a structural quality view (`kg.graph_quality`).

   The main missing pieces are:
   - written competency questions with tests;
   - external identifiers such as LEI, with LEI Level 2 parent edges;
   - transaction time (bitemporality);
   - a real entity-resolution and curation loop, beyond exact normalised-name matching;
   - shape constraints, meaning cardinality, ranges and temporal rules;
   - ontology and graph versioning.
2. **Keep a labeled property graph (LPG) on Delta as the system of record, and treat FIBO as an alignment target rather than a runtime schema.** Publish an optional RDF projection when you need OWL or SHACL tooling or interoperability. GQL (ISO/IEC 39075:2024) and SQL/PGQ (ISO/IEC 9075-16:2023) are now the standard LPG query languages. Engine support is uneven, and Databricks has no native SQL/PGQ that I could confirm (**uncertain**; see section 3).
3. **Three of our `fibo_ref` IRIs do not exist in current FIBO, and one has moved (verified).** See section 8.1:
   - `fibo-fbc-fct-fse:Investor` does not exist.
   - `fibo-sec-fund-fund:Fund` does not exist.
   - `fibo-be-le-lp:GeneralPartner` does not exist.
   - `fibo-be-le-lp:LegalPerson` is now `cmns-org:LegalPerson`, in OMG Commons.

   FIBO now has `fibo-sec-fund-fund:PrivateEquityFund` and `fibo-sec-fund-fund:PrivateCreditFund`, both subclasses of `fibo-sec-sec-pls:PrivateFund`. These are better targets for our `Fund` class.
4. **No private-markets ontology is published as a standard.** The relevant data standards are:
   - ILPA templates: Reporting Template v2.0 and Performance Template v1.1 (2025), and the Capital Call & Distribution Template (Sept 2025).
   - ILPA's ESG Data Convergence Initiative (EDCI) metric set.
   - GLEIF Level 2 relationship data, which includes fund relationship types (`IS_FUND-MANAGED_BY`, `IS_SUBFUND_OF`, `IS_FEEDER_TO`).

   Open Protocol (OPERA) is a hedge-fund risk-aggregation template. It has little relevance to PE or private credit (**uncertain**: I found no private-markets variant).
5. **LLM extraction should be schema-guided, evidence-bearing and gated by review.** Each extracted assertion should carry a span of evidence, the model and prompt version, and a confidence score. Assertions should enter the graph only through a review queue with confidence bands. The main failure modes are hallucinated relations, entity conflation (the same name for different entities), stale facts with no time qualifier, schema drift, and uncalibrated confidence scores.

---

## 2. The canonical KG construction lifecycle (industry practice)

### 2.1 Ontology design: start from competency questions
- **Competency questions (CQs)** are natural-language questions the ontology must be able to answer. They define the scope and are the acceptance tests for the ontology. The practice originates with Grüninger & Fox (1995) [R1] (background). It is used in the NeOn methodology and in LOT (Linked Open Terms), an industrial methodology [R2] (background).
  - LOT's loop is: requirements as CQs, then implementation, then publication, then maintenance.
  - Each CQ is formalised as a query (SPARQL, Cypher/GQL or SQL), and the query is kept as a regression test.
- **Reuse before inventing.** Align with an upper or domain ontology (FIBO, and OMG Commons for parties, locations and documents) through annotations or mapping axioms. Keep the operational model pragmatic.
- **Separate T-box from A-box.** The T-box is the schema: classes, relations and constraints. The A-box is the instance data. Version them independently.
- Hogan et al.'s survey [R3] (background) is the standard reference for the following definitions: KG data models (RDF vs property graph), identity, context (time and provenance), quality dimensions, and refinement.

### 2.2 Source-to-graph mapping
- **R2RML** is the W3C Recommendation (2012) for declarative relational-to-RDF mappings [R4]. **Direct Mapping** is its schema-derived default.
- **RML** generalises R2RML to CSV, JSON, XML and other sources. It is maintained by the W3C Knowledge Graph Construction Community Group:
  - RML-Core reached Final Community Group Report on 2025-10-31.
  - A proposed W3C Working Group charter aims to take RML to Recommendation. The move from Community Group to Working Group was announced in January 2026 [R5][R6].
  - RML is **not yet** a W3C standard (verified; **uncertain** whether the Working Group has formally started).
- **OBDA / virtual knowledge graphs (VKG).** The ontology plus mappings are exposed as a graph, and queries are rewritten to SQL against the sources.
  - Ontop is the reference open-source VKG engine. It accepts R2RML or its native mappings. Its documentation lists Databricks as a supported database since v5.0.0 and Apache Spark as a federator since v4.2.0 [R7] (verified via the Ontop guide).
  - Commercial equivalents are Stardog Virtual Graphs (R2RML or SMS2 mappings, with a bundled Databricks driver) [R8] and Neo4j Virtual Graph (Cypher translated to SQL on Databricks or Snowflake, governed by Unity Catalog) [R9].
- **Materialised vs virtual graphs:**

| | Materialised (ETL to graph store or Delta node/edge tables) | Virtual (VKG/OBDA, query rewriting) |
|---|---|---|
| Freshness | Depends on the refresh cadence | Live |
| Query performance | Fast multi-hop traversal and graph algorithms | Bounded by SQL plans; deep traversals are expensive |
| Reasoning / ER / curation | Easy to add derived edges, ER links and curated assertions | Hard: you cannot store curated facts without a writable layer |
| Governance | Duplicate copy that needs its own access control | Inherits source access control (for example, Unity Catalog) |
| Typical use | Analytics, graph data science, GraphRAG, look-through | Semantic access layer and federated lookups |

Most enterprise designs are **hybrid**. They materialise the curated core, which includes ER links, derived exposures and extracted facts. They virtualise high-volume or volatile facts such as transactions and prices. Our design is materialised in Delta (`kg.nodes`/`kg.edges`), which suits a curated, quarterly look-through graph.

### 2.3 Entity resolution and identity
- **Stable internal IDs.** Mint an opaque, never-reused ID per real-world entity, and keep source keys as identifiers that point to it. The IRI or `node_id` should not embed mutable attributes such as names.
- **External identifiers, in order of authority for legal entities:**
  - **LEI** (ISO 17442). GLEIF Level 1 answers "who is who" and Level 2 answers "who owns whom". Level 2 has direct and ultimate accounting-consolidation parents, international branches, and since RR-CDF 2.1 fund relationships: `IS_FUND-MANAGED_BY`, `IS_SUBFUND_OF`, `IS_FEEDER_TO` [R10][R11] (verified).
    - Relationship records carry `RelationshipPeriod` types: `ACCOUNTING_PERIOD`, `RELATIONSHIP_PERIOD` and `DOCUMENT_FILING_PERIOD`.
    - Where no parent is reported, Level 2 publishes **reporting exceptions** instead.
    - GLEIF also publishes L1 and L2 OWL ontologies [R12].
  - **PermID** (LSEG, open identifiers for organisations, instruments and people) [R13] (background).
  - **FIGI / OpenFIGI** (instrument identifier, OMG standard; mapping API) [R14] (background). This identifier applies to securities only; most private loans and LP interests have none.
- **Matching:** follow this order:
  1. Deterministic matching on shared identifiers.
  2. Probabilistic record linkage (Fellegi–Sunter, for example Splink [R15], background).
     - Block on cheap keys such as country or a name prefix.
     - Score similarity across name, address, sector, website/domain and LEI parents.
     - Put scores into bands: auto-merge, review, or reject.
  3. Human adjudication of the review band.
  4. Persist the decisions, including "do-not-merge" decisions, so that rebuilds are deterministic.

### 2.4 Provenance (PROV-O)
- **W3C PROV-O** (Recommendation, 2013) [R16] models provenance as follows:
  - `prov:Entity` is the data;
  - `prov:Activity` is the pipeline run, extraction or review;
  - `prov:Agent` is a system, model or person;
  - the relations are `wasGeneratedBy`, `wasDerivedFrom`, `wasAttributedTo` and `used`.
- In an LPG, apply PROV-O as **properties on every node and edge**: source system, source record key, run ID, method, agent and confidence. For a richer trail, add **Activity nodes**, especially for LLM extraction and human review.
- RDF 1.2 adds triple terms ("RDF-star"), which let you annotate statements without classic reification. RDF 1.2 Concepts and Semantics reached Candidate Recommendation on 2026-04-07 [R17] (verified; final Recommendation status is **uncertain** as of today).

### 2.5 Temporal modelling
- **Valid time** is when the fact is true in the world, for example a commitment from 2021-03-31.
- **Transaction time** is when the system knew or recorded the fact, for example a NAV restated on 2026-05-15.
- Systems that support both are **bitemporal**. Bitemporality matters in private markets because valuations and NAVs are restated. Our canonical model already versions valuations (`version`) and NAV reports (`report_status`, `reported_at`).
- **Representation options:**
  - **Edge properties** (`valid_from`, `valid_to`, `as_of_date`). This is idiomatic in an LPG and is what we use.
  - **Reification or event nodes**, where the relationship becomes a node: a Commitment, Valuation or CovenantTest. Use this when the relationship has its own identity, many attributes, documents or lifecycle events.
  - **Named graphs or snapshots per period.** This is idiomatic in RDF.
  - **RDF 1.2 triple terms.**
- **Rules of thumb:**
  - Reify when a relationship is referenced by other facts. Examples: a commitment has a side letter; a covenant test belongs to a covenant on a loan.
  - Keep high-frequency measures as edge properties or as lakehouse facts referenced by key.
  - W3C OWL-Time [R18] (background) is the alignment target for time intervals.

### 2.6 Validation (SHACL and equivalents)
- **SHACL** (W3C Recommendation, 2017) [R19] validates RDF graphs against shapes, covering cardinality, datatypes, value ranges, class of target and SPARQL constraints. SHACL 1.2 (Core, SPARQL, Rules, Profiling) is still at Working Draft as of mid-2026 [R20] (verified; **uncertain** whether it has advanced since).
- **LPG equivalents:**
  - Neo4j constraints (uniqueness, existence, property type, key);
  - GQL graph types;
  - or, in our case, **declarative constraints compiled to SQL checks**. This extends `kg.graph_quality`, which currently checks dangling endpoints and domain/range only.
- **Validate at two levels:**
  - *structural*: types, cardinality, dangling references;
  - *business*: shares sum to 1, `valid_from <= valid_to`, a loan has exactly one obligor, an open loan is not past maturity.

### 2.7 Curation / human-in-the-loop
- Curated assertions are first-class. They are stored separately from machine-generated data, carry author and timestamp, and override machine assertions by precedence (curated > deterministic > probabilistic > LLM).
- Typical queues are:
  - ER review (merge or split);
  - LLM-extracted relation review;
  - ontology change requests;
  - data-quality exceptions.
- Reviewer decisions become training data for the matchers and extractors.

### 2.8 Versioning and release
- **Ontology:**
  - semantic versioning (major = breaking rename or removal);
  - a changelog;
  - deprecation instead of deletion (`deprecated: true`, `replaced_by`);
  - owl:versionIRI if an RDF projection is published.
- **Graph:**
  - immutable, dated releases: Delta table versions or tags; for RDF, named graphs per release;
  - a release manifest recording the ontology version, source snapshot versions, ER decision-set version and extraction model versions;
  - consumers and LLM agents pin to a release.

---

## 3. RDF/OWL vs labeled property graph (LPG) for enterprise analytics and LLM agents

| Dimension | RDF / OWL (+SPARQL, SHACL) | LPG (+Cypher/GQL, SQL/PGQ) |
|---|---|---|
| Identity | Global IRIs, so cross-dataset linking is native | Local IDs; global identity is up to you |
| Schema and semantics | OWL classes and properties, formal semantics and reasoning (subclass, inverse, transitivity) | Labels and properties; GQL graph types; no standard reasoning |
| Edge attributes | Reification, named graphs, RDF 1.2 triple terms | Native edge properties (amounts, dates, shares), which suits measured exposures |
| Validation | SHACL (W3C) | Engine constraints, GQL graph types, custom checks |
| Standards alignment | FIBO, GLEIF L1/L2, PROV-O, SKOS, DCAT, OWL-Time are all RDF/OWL | Alignment through annotations or an RDF export |
| Analytics and graph algorithms | Weaker; depends on the store | Strong (centrality, paths, community detection) |
| Lakehouse fit | Through R2RML/RML or VKG (Ontop, Stardog) | Through node/edge tables, the Spark connector, or SQL/PGQ over tables |
| LLM agents | SPARQL is harder for LLMs to generate; the explicit schema helps grounding | Cypher/GQL and SQL generation are mature; NL2GQL is offered by Microsoft Fabric [R21] |

**Standards status:**
- **GQL (ISO/IEC 39075:2024)** was published on 2024-04-12. It is the first ISO database language since SQL and is largely Cypher-derived. A technical corrigendum (Cor 1:2026) has since been published [R22] (verified).
- **SQL/PGQ (ISO/IEC 9075-16, part of SQL:2023)** defines property graphs as views over tables (`CREATE PROPERTY GRAPH`) and queries them with `GRAPH_TABLE(... MATCH ...)` inside SQL. This is the most natural fit for lakehouse tables.

**Which engines support SQL/PGQ or GQL (as of 2026-12-13):**

| Engine | Status | Notes |
|---|---|---|
| Oracle Database 23ai / 26ai | SQL/PGQ supported [R23] | Some restrictions compared with the full standard |
| Google Spanner Graph | GQL and SQL/PGQ (`GRAPH_TABLE`, feature G900) over Spanner tables via `CREATE PROPERTY GRAPH` [R24] | Does not support GQL `CREATE GRAPH TYPE` |
| Google BigQuery Graph | Lists SQL/PGQ and `GRAPH_TABLE` as supported; can span Iceberg tables in Unity Catalog, Glue or Snowflake [R25] | Not verified in depth (**uncertain** on GA status) |
| DuckDB (DuckPGQ community extension) | SQL/PGQ (research prototype, CWI, PVLDB 2023) [R26] | Version-pinned and incomplete |
| PostgreSQL | SQL/PGQ was committed for v19 and then **reverted on 2026-09-07** before release. Earliest return is v20 (~Sept 2027) [R27] (verified) | Not available in released PG 19 (2026-11-19) |
| Microsoft Fabric Graph | GQL (ISO/IEC 39075) over **lakehouse tables**, plus NL2GQL [R21] | Public preview; 10 graphs per workspace; schema-enabled lakehouses not supported |
| Neo4j | Cypher, converging on GQL; Virtual Graph over Databricks/Snowflake [R9] | Virtual Graph GA on Aura GCP per Neo4j's blog, but docs still say "preview" (**uncertain**) |
| Databricks | No native SQL/PGQ or GQL found [R28] | Graph through partners: Neo4j Virtual Graph, PuppyGraph, Stardog, Ontop (**uncertain**; re-check 2026 release notes) |

**Recommendation:**
- Keep the Delta LPG (`kg.nodes`/`kg.edges`) as the governed system of record. It is queried with SQL and recursive CTEs or GraphFrames today.
- Write the ontology so it can be **compiled** to:
  - a SQL/PGQ or GQL graph definition, when an engine is adopted;
  - an RDF/OWL projection, generated from `fibo_ref` and the mappings, for FIBO alignment, SHACL and external exchange.
- Do not run two systems of record.

---

## 4. Financial and private-markets ontologies and standards

### 4.1 FIBO (EDM Council; also OMG standard)
- FIBO is an MIT-licensed set of OWL ontologies with quarterly releases on GitHub. The latest tag is `master_2026Q3`, published 2026-10-20 [R29] (verified).
- Ontologies have a maturity of Release, Provisional or Informative. Since 2024–25, many foundational concepts (organisations, legal persons, locations, documents, identifiers, classifiers) have moved to the **OMG Commons Ontology Library** (`cmns-*` prefixes, `https://www.omg.org/spec/Commons/...`) [R30] (verified from imports).
- **Modules relevant to us** (all verified as Release unless marked):

| Need | FIBO module (prefix) | Key classes |
|---|---|---|
| Funds | SEC/Funds/Funds (`fibo-sec-fund-fund`) | `PrivateEquityFund`, `PrivateCreditFund` (both ⊑ `fibo-sec-sec-pls:PrivateFund`), `CollectiveInvestmentVehicle`, `FundManager`, `FundAdministrator`, `FundHolder`, `FundHolding`, `FundPosition`, `FundOfFunds`, `PensionFund`, `SovereignWealthFund`, `ClosedEndInvestment` |
| Fund performance (temporal) | MD/CIVTemporal/FundsTemporal (`fibo-md-civx-fun`), **Provisional** | `MoneyWeightedRateOfReturnPerformanceDeterminationMethod`, `TimeWeightedRate…`, `FundUnitPerformance`, `AccruedFees` |
| Partnerships | BE/Partnerships/Partnerships (`fibo-be-ptr-ptr`) | `LimitedPartnership`, `GeneralPartner`, `LimitedPartner`, `PartnershipAgreement` |
| Legal entities and LEI | BE/LegalEntities/LegalPersons, CorporateBodies, LEIEntities (`fibo-be-le-lp`, `-cb`, `-lei`) and `cmns-org` | `cmns-org:LegalPerson`, `cmns-org:LegalEntity`, `fibo-be-le-cb:PrivatelyHeldCompany`, `fibo-be-le-lp:SpecialPurposeVehicle`, `fibo-be-le-lei:LegalEntityIdentifier`, `LEIRegisteredEntity`, `RelationshipRecord` |
| Ownership and control | BE/OwnershipAndControl (`fibo-be-oac-opty`, `-cown`, `-cpty`) | `Investor`, `InvestmentEquity`, `EntityOwner`, `Shareholder`, `Shareholding`, `BeneficialOwner`, `EntityControllingParty`, `MajorityControllingParty`, `ControlledParty` |
| Debt | FBC/DebtAndEquities/Debt (`fibo-fbc-dae-dbt`) | `Borrower`, `Lender`, `Creditor`, `Debtor`, `CreditAgreement`, `CreditFacility`, `CommittedCreditFacility`, `RevolvingLineOfCredit`, `Collateral`, `FloatingInterestRate`, `InterestRateReset` |
| Loans | LOAN/LoansGeneral/Loans (`fibo-loan-ln-ln`), LOAN/LoansSpecific/CommercialLoans (`fibo-loan-spc-com`), LOAN/LoansGeneral/LoanEvents (**Provisional**) | `Loan`, `SecuredLoan`, `CommercialLoan`, `LenderLienPosition`, `LoanToValueRatio`, `Servicer`; `Prepayment`, `LoanDefaultProceeding` |
| Syndication | SEC/Debt/DistributedLoans (`fibo-sec-dbt-dln`) | `SyndicatedLoan`, `FinanceSyndicate`, `AdministrativeAgent`, `LeadArranger` |
| Ratings | FBC/DebtAndEquities/CreditRatings (`fibo-fbc-dae-crt`), **Provisional** | `CreditRating`, `CreditRatingScale`, `OrganizationCreditRating` |
| Contracts and covenants | FND/Agreements/Contracts (`fibo-fnd-agr-ctr`) | `Contract`, `ContractualCommitment`, `BreachOfCovenant`, `Representation`, `ExtensionProvision` (no dedicated financial-covenant class found; **uncertain**) |
| Classifiers | FND/Arrangements/ClassificationSchemes (`fibo-fnd-arr-cls`) | `IndustrySectorClassifier`, `IndustrySectorClassificationScheme` |
| Indices | IND/MarketIndices/BasketIndices (`fibo-ind-mkt-bas`) | `EquityIndex`, `ReferenceIndex`, `CreditIndex` |
| Securities IDs | SEC/Securities/SecuritiesIdentification | `SecurityIdentifier`, `InternationalSecuritiesIdentificationNumber` |
| Equity instruments | SEC/Equities/EquityInstruments (`fibo-sec-eq-eq`) | `LimitedPartnershipUnit`, `PreferredShare`, `CommonShare`, `PrivatelyHeldShare` |
| Family offices (investor type) | BE/FunctionalEntities/FunctionalEntities (`fibo-be-fct-fct`) | `FamilyOffice` |

- **FIBO models roles separately from the entities that play them.** For example, `Borrower` is a subclass of `Debtor` and of `ContractParty`, and a `GeneralPartner` is a `Partner` with liability capacity. In FIBO the *same* legal entity plays many roles: GP of one fund, sponsor of a borrower, lender in another deal. This is the main modelling lesson for us (see section 8.2).

### 4.2 GLEIF (LEI Level 1 and Level 2)
- **Level 1** holds legal name, other names, legal form (ISO 20275 ELF), legal and HQ address, registration authority and ID, status, and registration status.
- **Level 2** holds the direct and ultimate accounting-consolidation parent relationships, `IS_INTERNATIONAL_BRANCH_OF`, and the fund relationships `IS_FUND-MANAGED_BY`, `IS_SUBFUND_OF` and `IS_FEEDER_TO`. It also publishes reporting exceptions where no parent is reported [R10][R11] (verified).
  - A GLEIF snapshot from mid-2026 showed about 654k relationship records and about 6.0M reporting exceptions [R31]. Coverage of private-company parents is therefore thin.
  - Use Level 2 where it exists, but expect most PE portfolio companies to resolve only through their fund or HoldCo, or not at all.
- **Practitioner pattern:**
  - Resolve every legal entity to an LEI where one exists.
  - Hydrate `PARENT_OF` edges from Level 2 with `relationship_period` and `relationship_status`.
  - Hydrate `MANAGED_BY` and `FEEDER_TO` from fund relationships.
  - Use the parent chain for credit "group exposure" aggregation.
  - GLEIF's ontologies [R12] give the RDF vocabulary if you export.

### 4.3 Private-markets data standards (not ontologies)
- **ILPA Reporting Template v2.0** (January 2025) and **ILPA Performance Template** (v1.0 January 2025, v1.1 April 2025, gross/net and granular methodologies) [R32][R33][R34].
  - Implementation timing differs by source: data capture from Q1 2026 for new funds, and Performance Template delivery "after Q1 2027" in the FAQ (**uncertain**; check ILPA).
  - **Capital Call & Distribution Template** refreshed September 2025.
  - **Portfolio Company Metrics Template** being refreshed [R35].
  - These templates define the *line items and definitions* LPs expect: fees, expenses, carried interest, offsets, contributions and distributions by type, and performance metrics. Treat them as a **vocabulary source** for cash-flow types and metric definitions, and map our `fund_transaction_type` and `fund_transaction_subtype` vocabularies to ILPA line items.
- **ESG Data Convergence Initiative (EDCI).**
  - A standard portfolio-company ESG metric set with ILPA as Secretariat since 2022.
  - Infrastructure was added in 2024 and private credit in 2025.
  - The metric set is reviewed annually [R36].
  - Model this as `EsgMetricObservation` (company × metric × year) keyed by EDCI metric code.
- **Open Protocol (OPERA).**
  - Albourne and Thomson Reuters, 2011.
  - A risk-aggregation template designed for **hedge funds** [R37].
  - I found no PE or private-credit variant (**uncertain**). It has low relevance to us.
- **Other identifiers used in practice:** SEC Form ADV / Form PF fund IDs (`805-` private fund IDs), CIK, company registry numbers, and vendor IDs (PitchBook, Preqin, Burgiss). These are commercial and licence-restricted, so store them as identifiers with a source and licence flag.
  - (Background; not re-verified this session.)

### 4.4 How practitioners align a pragmatic LPG to FIBO
The pattern I recommend, which is also what vendors such as Stardog and Neo4j's neosemantics/n10s describe:
1. Keep LPG class and edge names business-friendly (`Fund`, `HOLDS_LOAN`).
2. Annotate each class and relation with one or more FIBO/Commons IRIs and a **match type**, borrowed from SKOS:
   - `exact` (`owl:equivalentClass` or `skos:exactMatch`);
   - `narrower` (our class ⊑ FIBO class);
   - `close` (`skos:closeMatch`, similar but not logically safe).
   Most of our mappings are `narrower` or `close`.
3. Map **roles** explicitly. A node that is an entity, like our `Borrower`, should map to `cmns-org:LegalEntity` and declare which FIBO role it plays (`fibo-fbc-dae-dbt:Borrower`).
4. Generate the RDF projection mechanically from `ontology.yaml`. Node IRI = `<base>/<Class>/<key>`. `rdf:type` comes from `fibo_ref` only when the match type is exact or narrower. Edges map to object properties. Edge properties map to RDF 1.2 annotations or reified statements.
5. Validate the projection with SHACL shapes derived from the same constraints you check in SQL.
6. Re-check the IRIs against each FIBO quarterly release in CI, because IRIs do move (see section 8.1).

---

## 5. LLM-assisted KG construction from documents

**Recommended pipeline:**
1. **Schema-guided extraction.** Give the model the *closed* target schema: allowed entity types, relation types, required arguments and value types, taken from `ontology.yaml`. Use structured output (JSON schema). Schema-constrained extraction is more precise and consistent than open IE [R38][R39].
   - Pattern: Extract → Define → Canonicalise (EDC) [R40], meaning extract, then map to the canonical schema, then refine.
2. **Entity linking to existing nodes.** Candidate generation comes from the graph: name, alias, LEI, and context such as the fund, period or borrower. The LLM or a matcher chooses among candidates, or proposes "new entity", which goes to review. Never mint a new business node directly from an LLM output.
3. **Evidence and provenance.** Every assertion stores:
   - document ID, page and character span, and the quoted evidence;
   - model ID and version, prompt or template version, and extraction run ID;
   - extraction timestamp;
   - the document's period (valid time).
4. **Confidence.** Combine signals:
   - model self-reported confidence, which is poorly calibrated, so do not use it alone;
   - agreement across samples or models (self-consistency);
   - linker match score;
   - constraint checks, for example whether the relation is consistent with structured data.
   Calibrate thresholds on a labelled set. Repeated-run stability is a known issue [R41].
5. **Review queue with bands:**
   - ≥ τ_high and passes constraints: auto-accept (still marked `method=ai_extraction`);
   - between τ_low and τ_high: human review;
   - below τ_low: discard but log.
   Precedence is curated > structured > LLM.
6. **Feedback.** Reviewer decisions become gold labels for regression evaluation of prompts and models (precision and recall per relation type).

**Known failure modes:**

| Failure mode | Mitigation |
|---|---|
| Hallucinated or over-inferred relations, for example "X acquired Y" read from speculation | Require an evidence span |
| Entity conflation or splitting ("Apex Holdings" vs "Apex Group"; subsidiaries vs parents) | Linker with context features and LEI |
| Missing temporal qualification (facts true in Q2 asserted forever) | Require the period |
| Negation, hedging and modality ("may breach covenant") | Add a `modality` attribute |
| Coreference errors across long documents | Chunk overlap and doc-level coreference [R39] |
| Schema drift, where the model invents relation types | Closed schema and validator |
| Number and unit errors (thousands vs millions, currency, LTM vs quarter) | Typed values and unit fields, cross-checks against structured financials |
| Prompt injection from document text | Treat document text as data, sandbox the tool, no tool execution |
| Non-determinism across runs or models | Pin model versions, use temperature 0, run regression suites |
| Duplicated assertions across re-runs | Idempotent assertion keys: hash of (subject, predicate, object, period, doc) |

---

## 6. Vendor reference architectures for hydrating from a lakehouse

| Vendor | Mechanism | Source |
|---|---|---|
| Neo4j | (a) **Spark Connector**: write DataFrames from Delta/Databricks as nodes and relationships, batch or streaming. (b) **Virtual Graph**: Cypher translated to SQL on Databricks/Snowflake, zero-copy, Unity Catalog permissions | [R9][R42] |
| Stardog | **Virtual Graphs** over Databricks (bundled driver) using R2RML or SMS2 mappings. Can **materialise** virtual graphs | [R8] |
| TigerGraph | **Spark Connector** reads Delta, Iceberg or Hudi and writes through predefined loading jobs (batch, streaming, Delta change data feed). Iceberg via Kafka Connect (`DATA_SOURCE` and loading jobs), v4.3 | [R43] |
| AWS Neptune | Export node and edge CSVs (openCypher or Gremlin format) or RDF to S3, then **bulk loader**. Neptune Analytics imports CSV, Parquet or N-Triples from S3 (`CreateGraphUsingImportTask`), with incremental `neptune.load` / `neptune.read()` | [R44] |
| Microsoft Fabric Graph | Define node and edge types **mapped to lakehouse tables in OneLake**. Ingested on model save. Queried with GQL or NL2GQL (preview) | [R21] |
| Google Spanner Graph / BigQuery Graph | `CREATE PROPERTY GRAPH` over tables or views (SQL/PGQ DDL). Queried with GQL or `GRAPH_TABLE`. BigQuery Graph can span Iceberg tables in external catalogues | [R24][R25] |
| Ontop (open source) | VKG over Databricks or Spark through R2RML; SPARQL rewritten to SQL | [R7] |

**Common steps across vendors:**
1. Model the graph schema: node and edge types, keys, properties, mapped to tables.
2. Prepare **node tables and edge tables** in the lakehouse with stable keys. Use one row per node or edge (per period for measured edges). Use typed columns, deduplicate, and conform IDs.
3. Choose **copy** (bulk load, then incremental via change data feed or streaming) or **virtualise** (query rewriting), or both.
4. Enforce constraints: uniqueness and existence on load, and validation after load.
5. Govern: map lakehouse permissions (Unity Catalog) to the graph, mask PII, and keep lineage.
6. Serve: graph query language, graph algorithms, and GraphRAG or NL-to-query for LLM agents.
7. Operate: monitor freshness and counts, and run regression competency queries after each load.

Our pipeline already matches steps 1–3 and partly 4. The gaps are 4 (business constraints), 5 (graph-level PII and row-filter policy) and 7 (CQ regression).

---

## 7. Recommended end-to-end curation process

Roles:
- **Ontology steward**: data architect who owns `ontology.yaml` and the FIBO alignment.
- **Domain SMEs**: fund finance/IR, PE portfolio monitoring, credit risk.
- **Data engineering**: pipelines.
- **Data governance/DQ**: rules, access control, PII.
- **AI/ML engineering**: extraction and matchers.
- **Curators**: operations analysts who review queues.
- **Consumers**: analysts, agents, IR.

| # | Stage | Inputs | Outputs | Owner (R = responsible / A = approves) | Exit criteria |
|---|---|---|---|---|---|
| 1 | **Scope and competency questions** | Use cases (LP look-through, credit risk, IR), section 9 CQ list, ILPA/EDCI requirements | Versioned CQ catalogue (`model/competency_questions.yaml`, proposed) with an owner, priority and expected answer shape for each CQ | R: domain SMEs; A: ontology steward | Each priority CQ maps to classes and relations |
| 2 | **Ontology design and alignment** | CQs, PM-CDM, FIBO/Commons/GLEIF/PROV-O/SKOS | `ontology.yaml` change: classes, relations, properties, constraints, `fibo_ref` with match type; changelog entry; semver bump | R: ontology steward; A: architecture review | IRIs resolve in the pinned FIBO release; no breaking change without a major version bump |
| 3 | **Source inventory and conformance** | Client feeds, PM-CDM contracts | Conformed silver/gold tables with keys, valid-time and record-time columns, data contracts | R: data engineering; A: data governance | Contracts pass; keys unique |
| 4 | **Declarative mapping** | Ontology, conformed tables | Node and edge SQL per class and relation (current approach), optionally R2RML/RML for an RDF projection | R: data engineering; A: ontology steward | Every relation has a mapping or is explicitly derived or curated |
| 5 | **Identity and entity resolution** | Nodes of party classes, external IDs (LEI L1/L2, PermID, registry IDs), curated decisions table | Identifier nodes and edges; `SAME_AS` links with score and method; cluster IDs (golden records); review-band candidates | R: data engineering + ML; A: curators | Precision ≥ target on a labelled pair set; all decisions persisted |
| 6 | **Document ingestion and LLM extraction** | Board packs, credit memos, compliance certificates, LPAs and side letters | Candidate assertions with evidence spans, model and prompt versions, confidence, and linked entity candidates | R: AI/ML; A: domain SMEs (schema) | Schema-valid; evidence present |
| 7 | **Curation (human-in-the-loop)** | ER review band, extraction review band, DQ exceptions | Accepted, rejected or edited assertions in `kg.curated_assertions` (author, timestamp, reason) | R: curators; A: domain SMEs | Queue SLA met (for example, review before quarter-end LP reporting) |
| 8 | **Assembly and provenance stamping** | Outputs of 4–7 | `kg.nodes` / `kg.edges` with source, source record key, run ID, method, agent, confidence, valid time and record time; precedence applied | R: data engineering | Deterministic rebuild from the same inputs |
| 9 | **Validation** | Assembled graph, constraint set | `kg.graph_quality` (structural) plus `kg.constraint_violations` (business shapes); optional SHACL report on the RDF projection | R: data governance; A: ontology steward | Zero blocking violations; warnings triaged |
| 10 | **CQ regression and release** | Validated graph, CQ queries with expected results on fixtures | Release manifest (ontology version, source table versions, ER decision version, model versions); Delta tag `kg_release=YYYYQn.r` | R: data engineering; A: domain SMEs | All priority CQs pass |
| 11 | **Serve and govern** | Release | Graph views or SQL/PGQ definitions, agent tools (Genie / MCP), row and column policy, PII masking | R: platform; A: data governance | Access policy applied; consumers pinned to a release |
| 12 | **Monitor and feed back** | Usage, agent errors, user feedback, new FIBO/ILPA/EDCI releases | Change requests, new CQs, retraining sets, deprecations | R: ontology steward; A: architecture review | Quarterly ontology review aligned to the FIBO release cadence |

**Cadence:**
- Structured stages 3–5 and 8–10 run on every pipeline refresh.
- Extraction and curation (6–7) run continuously, with a **quarter-end freeze**. Freeze the LP-reporting release after NAV finalisation, and record restatements as new record-time versions; do not overwrite.

---

## 8. Ontology guidance specific to private markets

### 8.1 FIBO mappings for each PM-ONT class (verified against `edmcouncil/fibo` master, 2026Q3)

| PM-ONT class | Current `fibo_ref` | Verified? | Recommended mapping (match type) | Notes |
|---|---|---|---|---|
| `Investor` | `fibo-fbc-fct-fse:Investor` | **No such class.** FSE only references `fibo-be-oac-opty:Investor` | `fibo-be-oac-opty:Investor` (close); role in fund: `fibo-be-ptr-ptr:LimitedPartner` and `fibo-sec-fund-fund:FundHolder` (narrower) | Map `investor_type` values to subtypes: PUBLIC/CORPORATE_PENSION → `fibo-sec-fund-fund:PensionFund`; SOVEREIGN_WEALTH → `fibo-sec-fund-fund:SovereignWealthFund`; INSURANCE → `fibo-fbc-fct-fse:InsuranceCompany`; family office → `fibo-be-fct-fct:FamilyOffice`; fund of funds → `fibo-sec-fund-fund:FundOfFunds` |
| `Fund` | `fibo-sec-fund-fund:Fund` | **Not declared** in Funds.rdf | `fibo-sec-fund-fund:PrivateEquityFund` / `fibo-sec-fund-fund:PrivateCreditFund` by `strategy` (narrower); both ⊑ `fibo-sec-sec-pls:PrivateFund`; legal form `fibo-be-ptr-ptr:LimitedPartnership` | Use a per-strategy `fibo_ref` (map keyed by strategy). Consider `fibo-sec-fund-fund:ClosedEndInvestment` for term structure |
| `GeneralPartner` | `fibo-be-le-lp:GeneralPartner` | **No such IRI.** Class is `fibo-be-ptr-ptr:GeneralPartner` | The firm we model is the **manager**, so the role is `fibo-sec-fund-fund:FundManager` (close), played by a `cmns-org:LegalEntity`. The fund-level GP entity is `fibo-be-ptr-ptr:GeneralPartner` (narrower) | FIBO's GeneralPartner is a partner in one partnership (a DeJureControllingInterestParty), not the sponsor firm. GLEIF uses `IS_FUND-MANAGED_BY` |
| `Company` | `fibo-be-le-lp:LegalPerson` | **Moved** to `cmns-org:LegalPerson` (FIBO re-declares a restriction on it) | `fibo-be-le-cb:PrivatelyHeldCompany` (close) or `cmns-org:LegalEntity` (broader); control role `fibo-be-oac-cpty:ControlledParty` | Note `fibo-be-le-lp:SpecialPurposeVehicle` for HoldCo/BidCo |
| `Borrower` | `fibo-fbc-dae-dbt:Borrower` | Yes (Release; ⊑ `Debtor`, `ContractParty`) | Keep, but note it is a **role**. The entity is `cmns-org:LegalEntity` | Same entity may also be a `Company` (our `SAME_ENTITY_AS`) |
| `Loan` | `fibo-loan-ln-ln:Loan` | Yes (Release) | Our grain is the *facility*: `fibo-fbc-dae-dbt:CreditFacility` / `CommittedCreditFacility` (close); revolvers `fibo-fbc-dae-dbt:RevolvingLineOfCredit`; term loans `fibo-loan-spc-com:CommercialLoan`; syndicated or club `fibo-sec-dbt-dln:SyndicatedLoan` | Map `facility_type` vocabulary to these; `seniority` to `fibo-loan-ln-ln:LenderLienPosition` |
| `Sponsor` | none | n/a | `fibo-be-oac-cpty:EntityControllingParty` (close, a role) played by the same firm entity as a `FundManager` | No FIBO "financial sponsor" class found (**uncertain**) |
| `Sector` | none | n/a | `fibo-fnd-arr-cls:IndustrySectorClassifier` within an `IndustrySectorClassificationScheme` (narrower) | Record the scheme (platform taxonomy vs GICS/NAICS/NACE) and the code |
| `Country` | none | n/a | `cmns-loc:Country` (exact) | Key on ISO 3166-1 alpha-2 (already) |
| `Region` | none | n/a | `cmns-loc:GeographicRegion` (close) | Platform-defined grouping |
| `Index` | none | n/a | `fibo-ind-mkt-bas:EquityIndex` (narrower) or `ReferenceIndex` | IND maturity not checked (**uncertain**) |
| `Document` | none | n/a | `cmns-doc:Record` / `cmns-doc:LegalDocument` (close) for LPAs and credit agreements; `prov:Entity` | `DESCRIBES` aligns with `cmns-doc:refersTo` (property seen in FIBO imports) |
| `Entity`, `Attribute` | none | n/a | `owl:Class` / `owl:DatatypeProperty` (meta), or `dcat`/`dqv` | Semantic layer |
| `Term`, `Vocabulary` | none | n/a | `skos:Concept` / `skos:ConceptScheme` (exact) | Glossary and code lists |
| `ConformedTable` | none | n/a | `dcat:Dataset` (close) | Metadata layer |

**Relation alignment:**

| PM-ONT relation | Recommended alignment |
|---|---|
| `COMMITTED_TO` | Promote to a `Commitment` node: `fibo-fnd-agr-ctr:ContractualCommitment` under the `fibo-be-ptr-ptr:PartnershipAgreement` (LPA) / subscription agreement |
| `HAS_STAKE_IN` | `fibo-sec-fund-fund:FundHolding` / `FundPosition` |
| `MANAGED_BY` | GLEIF `IS_FUND-MANAGED_BY`; FIBO `FundManager` role |
| `INVESTED_IN` | `fibo-be-oac-opty:InvestmentEquity` / `fibo-be-oac-cown:Shareholding` |
| `HOLDS_LOAN` | Fund in `fibo-fbc-dae-dbt:Lender` role on the `CreditAgreement` |
| `BORROWED_BY` | `fibo-fbc-dae-dbt:Borrower` role |
| `SPONSORED_BY` | `fibo-be-oac-cpty` controlling party |
| `LOCATED_IN` | `cmns-loc:hasCountry` |
| `IN_SECTOR` | Classifier link, likely `cmns-cls:isClassifiedBy` (**uncertain**, not opened) |
| `SAME_*` | Do **not** export as `owl:sameAs` unless curated. Use `skos:exactMatch` or a scored link |

### 8.2 Modelling guidance for PE and private credit
1. **Separate the organisation from its roles ("party-in-role").**
   - Introduce one `Organization` (legal entity) class keyed by an internal party ID with an LEI. GP, Sponsor, Lender, Company, Borrower and institutional Investor become role labels or role edges on it.
   - This removes the need for `SAME_FIRM_AS` and `SAME_ENTITY_AS` as *ER edges between classes*. ER happens once, at the Organization level, and roles hang off the resolved entity. This is how FIBO and GLEIF think about it.
   - In an LPG, either:
     - multi-label a node (`:Organization:Borrower`), or
     - keep class-specific nodes plus a `REPRESENTS` edge to the Organization. This is the less disruptive option for our `'<Class>:<key>'` IDs.
2. **Keep the fund vehicle structure.** Model main fund, parallel funds, feeders, AIVs, co-invest vehicles, continuation vehicles and SPVs (`FEEDER_TO`, `PARALLEL_TO`, `SUBFUND_OF`, `CONTINUATION_OF`). This matches GLEIF fund relationships. LP look-through and continuation-vehicle conflicts depend on it.
3. **Reify contracts and events that carry their own facts:**
   - Commitment (with side letter, fee discount, close number);
   - Loan facility vs **tranche/position** (per-fund holdings of a syndicated or club facility);
   - Covenant (definition) vs CovenantTest (observation);
   - Amendment (event);
   - Valuation (versioned observation);
   - FundFinancingFacility.
4. **Separate observations from structure.**
   - Structural edges have valid time.
   - Quarterly *observations* (NAV share, fair value, rating, headroom) go on `as_of` edges (current approach) or observation nodes.
   - Raw time series (cash flows, prices) stay in the lakehouse, referenced by key. They should not become graph elements.
5. **Make currency explicit.** Every amount has an amount, currency, FX rate date and basis. `amount_usd` alone hides FX policy.
6. **Use one vocabulary per code list, and map it.** Our `vocabularies.yaml` should carry `skos:exactMatch` to ILPA line items (cash-flow types), EDCI metric codes, GICS/NAICS (sector) and ISO codes.
7. **Be careful with naming and ID choices:**
   - Do not encode names in keys. `GeneralPartner`, `Sponsor` and `Sector` currently use normalised names or free text as `node_key`, so renames and spelling variants create new nodes.
   - Mint `party_id`s and keep names as `label` plus `alias` properties.

---

## 9. Competency questions for PE and private credit

Coverage against today's `ontology.yaml`:
- ✅ answerable now
- ◐ partially (missing properties, history or reification)
- ✗ needs new classes or relations

| # | Persona | Competency question | Elements needed | Today |
|---|---|---|---|---|
| CQ1 | LP | What is LP *X*'s look-through fair-value exposure by sector and by country as of quarter *Q*, across all funds (equity and credit)? | HAS_STAKE_IN × (INVESTED_IN ∪ HOLDS_LOAN→BORROWED_BY) × IN_SECTOR/LOCATED_IN | ✅ |
| CQ2 | LP | Which LPs are committed to more than one fund of the same manager, and what are their total commitment and **unfunded** amount as of *Q*? | COMMITTED_TO, MANAGED_BY, unfunded from capital account | ◐ (no unfunded on edge) |
| CQ3 | LP | Which LPs are indirectly exposed (through any fund) to a borrower that is on non-accrual or in default this quarter? | HAS_STAKE_IN, HOLDS_LOAN (loan_status), BORROWED_BY | ✅ |
| CQ4 | LP | Which LPs hold side-letter rights (MFN, co-invest, excuse rights, fee discounts) in fund *F*, and which other LPs are entitled to MFN election on them? | Commitment node, SideLetter, Provision | ✗ |
| CQ5 | LP | How does LP *X*'s net TVPI/IRR in each fund compare with the fund's PME versus its benchmark index? | HAS_STAKE_IN props, BENCHMARKED_AGAINST, PME metric | ◐ |
| CQ6 | LP | Which LPs co-invested alongside fund *F* in company *C*? | CoInvestmentVehicle, INVESTED_IN from vehicles, COMMITTED_TO | ✗ |
| CQ7 | GP | Which funds are still in their investment period, and how much dry powder and recallable capital remain? | Fund props (investment_period_end_date), unfunded, recallable distributions | ◐ |
| CQ8 | GP | Which portfolio companies or borrowers are held by more than one of our funds (cross-fund allocation / conflict review)? | INVESTED_IN, HOLDS_LOAN | ✅ |
| CQ9 | GP | What fund-level leverage exists (subscription lines, NAV facilities), who are the lenders, and what is drawn vs borrowing base? | FundFinancingFacility, Lender, FINANCED_BY | ✗ (canonical entity exists, not in graph) |
| CQ10 | GP | Which vehicles form fund family *F* (parallel, feeder, AIV, continuation vehicle), and what is the aggregate NAV? | FEEDER_TO / PARALLEL_TO / CONTINUATION_OF | ✗ |
| CQ11 | GP | Which key persons are named in fund *F*'s LPA, and on which other funds' boards or committees do they sit? | Person, KEY_PERSON_OF, BOARD_MEMBER_OF | ✗ |
| CQ12 | PE | Which portfolio companies are also borrowers in our credit funds, and what is our combined equity plus debt exposure? | SAME_ENTITY_AS (or Organization), INVESTED_IN, LENDS_TO | ✅ (name-match quality caveat) |
| CQ13 | PE | Which companies had a CEO or CFO change in the last four quarters, and how did their valuation marks move? | Person, MANAGEMENT_CHANGE event (from documents), Valuation | ✗ |
| CQ14 | PE | Which companies' board documents flagged liquidity or covenant concerns, and are any of them also borrowers with headroom under 15%? | Document→MENTIONS/FLAGS, SAME_ENTITY_AS, covenant headroom | ◐ (signals in `ai_extract` table, not in graph) |
| CQ15 | PE | What is the history of fair value, method and multiple for investment *I*, including restatements, as known at each reporting date? | Valuation observation (version, reported_at), bitemporal | ✗ |
| CQ16 | PE | Which companies are majority-controlled (≥50%) by our funds vs minority positions, by sector? | INVESTED_IN with ownership_pct, control role | ◐ |
| CQ17 | Credit | Which loans failed a maintenance covenant or have headroom under 10% this quarter; were waivers granted; and which funds and LPs are exposed? | Covenant, CovenantTest, HOLDS_LOAN, HAS_STAKE_IN | ◐ (`min_covenant_headroom` property only) |
| CQ18 | Credit | Which facilities were amended in the last 12 months (repricing, maturity extension, PIK toggle, covenant reset), and does amendment frequency cluster by sponsor? | Amendment, AMENDED_BY, SPONSORED_BY | ✗ |
| CQ19 | Credit | What is total exposure to sponsor *S* across all borrowers, funds and facility types (sponsor concentration)? | SPONSORED_BY, LENDS_TO | ✅ |
| CQ20 | Credit | Which borrowers share an ultimate parent (LEI Level 2), meaning hidden group concentration across funds? | Identifier(LEI), PARENT_OF | ✗ |
| CQ21 | Credit | What is the maturity wall by quarter and fund for facilities with internal rating ≥ 4 (watch list)? | Loan.maturity_date, HOLDS_LOAN rating | ◐ |
| CQ22 | Credit | Which borrowers were downgraded by ≥ 2 rating notches between two quarters? | HOLDS_LOAN as_of history | ◐ (rating is an edge string property) |
| CQ23 | Credit | Which floating-rate loans reference SOFR vs EURIBOR, where is the floor in the money, and what is the weighted spread? | ReferenceRate node, REFERENCES_RATE | ◐ (props only) |
| CQ24 | Credit | Which other lenders (agents, co-lenders) sit alongside us in club or syndicated facilities, and where do we act as agent? | Lender/Organization, SYNDICATE_MEMBER_OF, AGENT_OF | ✗ |
| CQ25 | Credit | Do PE portfolio companies of sponsor *S* that also borrow from us show worse covenant performance than non-sponsor borrowers? | SAME_FIRM_AS, SPONSORED_BY, CovenantTest | ◐ |
| CQ26 | IR | For LP *X* and quarter *Q*, which statements (capital account, ILPA Reporting Template, capital call notices) were issued, and do they reconcile to the final NAV report? | Report/Statement nodes, NAV report version | ✗ |
| CQ27 | IR | What sources (tables, documents, extraction runs, reviewers) support figure *Y* in the Q3 LP letter for fund *F*? | Provenance: source record keys, run IDs, `DERIVED_FROM` | ◐ (`source` = table list only) |
| CQ28 | IR | Which LPs must be notified of a key-person event, GP removal or LPA amendment in fund *F*? | Person, KEY_PERSON_OF, Commitment, Agreement | ✗ |
| CQ29 | IR/ESG | Which EDCI core metrics are missing for portfolio companies of fund *F* for reporting year *T*? | EsgMetricObservation, EDCI vocabulary | ✗ |
| CQ30 | Governance | What did the graph say about fund *F*'s exposure to borrower *B* as of *Q*, **as known on date *D*** (before restatement)? | Transaction time / release snapshots | ✗ |
| CQ31 | Governance | Which entity-resolution links and AI-extracted edges are below the confidence threshold or not yet reviewed, and who reviewed the rest? | review_status, reviewer, confidence | ◐ (confidence only) |
| CQ32 | Governance | Which legal entities (funds, borrowers, companies, LPs) have no LEI or other external identifier? | Identifier nodes/properties | ✗ |
| CQ33 | Governance | Which canonical attributes feed edge type *E*, and what glossary terms define them? | Semantic layer (HAS_ATTRIBUTE, DEFINED_BY), mapping→attribute link | ◐ (no edge→attribute link) |
| CQ34 | Agent | Given a free-text question naming a company, which node(s) is it, and how confident is that resolution? | Aliases, identifiers, ER clusters | ◐ |

---

## 10. Gap analysis vs `model/ontology.yaml` (and the hydration code)

### 10.1 What is already good
- The declarative ontology, with SQL mappings per class and relation, plays the role R2RML does and is client-independent (hydrated from conformed silver/gold).
- Stable `node_id = '<Class>:<key>'` and content-hashed `edge_id`.
- Provenance columns `source`, `method`, `confidence` and `hydrated_at` exist on every node and edge in `src/pm_canonical/graph.py`. This is PROV-O "lite".
- Valid time (`valid_from`/`valid_to`) and observation time (`as_of_date`) on edges, plus numeric weights.
- Structural validation in `kg.graph_quality`: dangling endpoints and domain/range violations.
- A semantic and metadata layer that links the graph to PM-CDM, the glossary and vocabularies, which helps LLM grounding.

### 10.2 Corrections (do first)
| Item | Finding | Fix |
|---|---|---|
| `Investor.fibo_ref` | `fibo-fbc-fct-fse:Investor` does not exist | `fibo-be-oac-opty:Investor` plus role `fibo-be-ptr-ptr:LimitedPartner` |
| `Fund.fibo_ref` | `fibo-sec-fund-fund:Fund` not declared | Per-strategy `PrivateEquityFund` / `PrivateCreditFund` |
| `GeneralPartner.fibo_ref` | `fibo-be-le-lp:GeneralPartner` does not exist | `fibo-sec-fund-fund:FundManager` (close); `fibo-be-ptr-ptr:GeneralPartner` for the fund-level GP entity |
| `Company.fibo_ref` | `fibo-be-le-lp:LegalPerson` moved to `cmns-org:LegalPerson` | `fibo-be-le-cb:PrivatelyHeldCompany` |
| `fibo_ref` format | Single CURIE, no prefix declarations, no match type | `fibo_refs: [{iri, match: exact\|narrower\|close}]`, plus a `prefixes:` block and `fibo_release: master_2026Q3`; CI check that IRIs resolve |
| Canonical vs ontology mismatch | `model/canonical/loan_servicing.yaml` `loan_facility.graph` declares `LENDS_TO` fund→borrower with `loan_id` per facility. `ontology.yaml` defines `LENDS_TO` as a *derived quarterly aggregate*, and the facility itself is the `Loan` node | Change the canonical hint to the `Loan` node plus `BORROWED_BY`/`HOLDS_LOAN`, or mark it `derived` |
| Missing doc | `ontology.yaml` refers to `docs/knowledge_graph.md` for the curation queue, but the file does not exist | Write it, or point to this note |
| ER normaliser collisions | `normalize_sql` strips `holdings`, `group`, `co`, `sa`, etc. "Apex Holdings Ltd" and "Apex Group" both become `apex`, a likely false merge. Distinct firms with generic names collide. Hard-coded `confidence 0.9` for `name_match` is not calibrated | Add blocking on country and sector, LEI-first matching, scored matching with review band (section 2.3), and a persisted decision table. Report collision counts in `graph_quality` |
| History loss | `INVESTED_IN` filters `unrealized_value > 0` and `HOLDS_LOAN` filters `is_open`, so exited and realised positions disappear from later quarters (fine) **and there is no edge representing the exit** | Add `EXITED`/`REPAID` events, or close `valid_to` on the structural edge |
| Free-text keys | `Sector` keyed by sector string; `GeneralPartner`/`Sponsor` keyed by normalised name, so they lack stable IDs | Introduce `party_id` and the sector code scheme |

### 10.3 Classes to add
| Class | Why (CQs) | FIBO / standard alignment | Source |
|---|---|---|---|
| `Organization` (resolved legal entity; GP, Sponsor, Company, Borrower, Lender, institutional Investor attach to it) | CQ12, 19, 20, 24, 32, 34 | `cmns-org:LegalEntity`; LEI | ER output plus GLEIF L1 |
| `Identifier` (or an `identifiers` map plus `HAS_IDENTIFIER` edge): scheme ∈ {LEI, PermID, FIGI, CIK, registry, Form ADV/PF ID, vendor IDs, source-system keys} | CQ20, 32, 34 | `fibo-be-le-lei:LegalEntityIdentifier`, `cmns-id` | GLEIF, OpenFIGI, internal |
| `Commitment` (reify `COMMITTED_TO`) and `SideLetter`/`Provision` | CQ2, 4, 28 | `fibo-fnd-agr-ctr:ContractualCommitment`, `fibo-be-ptr-ptr:PartnershipAgreement` | `fact_commitment`; documents |
| `Vehicle` relationships (parallel, feeder, AIV, co-invest, continuation) | CQ6, 10 | GLEIF fund relationships | Fund admin |
| `Covenant` and `CovenantTest` | CQ17, 25 | `fibo-fnd-agr-ctr` (BreachOfCovenant) | `fact_covenant_test`, `dim_loan_facility` |
| `Amendment` (event) | CQ18 | `fibo-loan-ln-ev` (Provisional) | `canonical.facility_amendment` |
| `Valuation` (versioned observation) | CQ15 | `fibo-md-*` (Provisional), `prov:Entity` | `fact_valuation`, history |
| `FundFinancingFacility` and `Lender` role | CQ9 | `fibo-fbc-dae-dbt:CommittedCreditFacility`, `Lender` | `canonical.fund_financing_facility` |
| `ReferenceRate` | CQ23 | `fibo-ind-*` interest rate benchmarks (**uncertain** IRI) | `reference_rate` |
| `Person` (key persons, board members, deal leads, relationship managers). PII-governed | CQ11, 13, 28 | `cmns-pts`/`fibo-fnd-aap-ppl` | Documents, CRM |
| `Report` / `Statement` (capital account statement, NAV report version, ILPA template submission) | CQ26, 27 | `cmns-doc:Record` | `capital_account_statement`, `fund_nav_report` |
| `EsgMetricObservation` (EDCI) | CQ29 | EDCI metric codes as `skos:Concept` | ESG feed |
| `ExtractionRun` / `Activity` and `Assertion` (candidate facts with review state) | CQ27, 31 | `prov:Activity`, `prov:Entity` | Stages 6–7 |

### 10.4 Relations to add
- **Identity:**
  - `HAS_IDENTIFIER` (any → Identifier);
  - `REPRESENTS` / `PLAYS_ROLE` (Class node → Organization);
  - `SAME_AS` as a generic, scored, reviewable link that replaces the per-pair `SAME_FIRM_AS` and `SAME_ENTITY_AS` over time;
  - `NOT_SAME_AS` (curated negative).
- **Ownership:**
  - `DIRECT_PARENT_OF` / `ULTIMATE_PARENT_OF`, from LEI L2, with `relationship_period` and `status`;
  - `CONTROLS` (Sponsor/Fund → Company, with control type).
- **Fund structure:** `FEEDER_TO`, `PARALLEL_TO`, `SUBFUND_OF`, `CONTINUATION_OF`, `CO_INVESTS_WITH`.
- **Credit:**
  - `HAS_COVENANT` (Loan → Covenant);
  - `TEST_OF` (CovenantTest → Covenant);
  - `AMENDED_BY` (Loan → Amendment);
  - `REFERENCES_RATE` (Loan → ReferenceRate);
  - `FINANCED_BY` (Fund → FundFinancingFacility);
  - `PROVIDED_BY` (Facility → Organization as Lender);
  - `AGENT_OF` / `SYNDICATE_MEMBER_OF`.
- **PE:**
  - `HAS_VALUATION` (investment edge or Investment node → Valuation);
  - `EXITED` (Fund → Company, with exit type and date).
- **People:** `KEY_PERSON_OF`, `BOARD_MEMBER_OF`, `EMPLOYED_BY`, `DEAL_LEAD_ON`.
- **Documents:**
  - widen `DESCRIBES` range to [Company, Borrower, Fund, Loan];
  - `MENTIONS` (Document → any, from extraction, with evidence span);
  - `SUPPORTS` (Document → Assertion).
- **Provenance:** `DERIVED_FROM` (edge or Assertion → source record / Document), `GENERATED_BY` (→ ExtractionRun), `REVIEWED_BY` (→ Person/curator).
- **Semantic ↔ business link:** `MAPPED_FROM` (Relation/Class → Attribute/ConformedTable). Derive it from the mapping SQL so CQ33 is answerable.

### 10.5 Properties to add
| Scope | Properties | Rationale |
|---|---|---|
| All nodes and edges | `source_system`, `source_record_key`, `pipeline_run_id`, `ontology_version`, `recorded_at` (transaction time), `superseded_at` | PROV-O lineage to a specific row; bitemporality. Today `source` is a table list and `hydrated_at` is rebuild time |
| AI or curated elements | `agent` (model ID/version or user), `prompt_version`, `evidence` (doc ID, page, span, quote), `review_status` ∈ {auto_accepted, pending, accepted, rejected, edited}, `reviewed_by`, `reviewed_at`, `modality` (asserted, hedged, negated) | Section 5 |
| ER links | `match_score`, `match_features`, `decision` (auto/curated), `decision_id` | Reproducible ER |
| Party nodes | `lei`, `lei_status`, `legal_name`, `aliases[]`, `legal_form` (ISO 20275), `jurisdiction`, `status` (active/merged/dissolved) | Identity |
| Fund | `vehicle_type`, `domicile`, `legal_structure` (already in PM-CDM, not projected), `fund_family_id`, `lei` | Fund structure |
| Measured edges | `currency`, `amount_local`, `fx_rate`, `fx_date`, `currency_basis`, `period_type` (quarter-end / LTM) | Explicit FX and units |
| COMMITTED_TO / Commitment | `is_gp_commitment` (in PM-CDM, not projected), `unfunded_as_of`, `side_letter_ids` | CQ2, CQ4 |
| INVESTED_IN | `ownership_pct`, `security_type`, `control_type`, `exit_date`, `realized_value` | CQ16 |
| HOLDS_LOAN | Typed (non-string) `internal_risk_rating`; `non_accrual_flag`; `days_past_due` | CQ22 (properties are `map<string,string>`; numeric filtering needs casts) |
| Classes and relations (T-box) | `fibo_refs` with match type; `cardinality` (`src_max`, `dst_min`/`dst_max`); `constraints` (SQL predicates); `deprecated`, `replaced_by`; `owner`; `competency_questions: [CQ..]` | Validation, versioning, traceability |

### 10.6 Validation shapes to add (compile to SQL checks; optionally SHACL)
- `Loan` has exactly one `BORROWED_BY` and at least one `HOLDS_LOAN` per open quarter.
- `Fund` has exactly one `MANAGED_BY`.
- `valid_from <= valid_to`. `as_of_date` is a quarter-end. `0 <= share <= 1`.
- Σ `HAS_STAKE_IN.share` per (fund, as_of) is approximately 1 (tolerance). Σ `HOLDS_LOAN.share` per (fund, as_of) = 1.
- A loan past `maturity_date` must not appear as `is_open` unless an amendment extended it.
- No `SAME_AS` cluster contains two different LEIs. No node has an LEI that GLEIF lists as `RETIRED`/`MERGED` without a successor link.
- AI-extracted edges with `review_status='pending'` are excluded from LP-reporting releases.

### 10.7 Versioning to add
- `ontology.yaml`: `version` exists (1.0.0). Add a `changelog`, a `fibo_release` pin, and `deprecated` and `replaced_by` on classes and relations.
- Graph releases: a Delta table tag per release plus a `kg.release_manifest` table covering ontology version, silver/gold table versions, ER decision-set version and model/prompt versions. Agents query a pinned release, which answers CQ30 together with record time.

### 10.8 Prioritised backlog
1. **P0 (correctness).**
   - Fix the 4 `fibo_ref`s.
   - Fix the canonical `LENDS_TO` hint.
   - Harden name matching: blocking, collision report, persisted decisions.
   - Project the PM-CDM fields already available (`is_gp_commitment`, `domicile`, `legal_structure`, `ownership_pct`).
2. **P1 (identity and trust).**
   - `Organization` plus `Identifier` (LEI via the GLEIF API), and LEI L2 parent edges.
   - Provenance properties (`source_record_key`, `pipeline_run_id`, `recorded_at`).
   - Curated-assertion table and review queue.
   - Business validation shapes.
   - CQ regression suite for ✅/◐ CQs.
3. **P2 (coverage).**
   - Covenant and CovenantTest, Amendment, Valuation, FundFinancingFacility and Lender, fund-vehicle relationships.
   - Document `MENTIONS` from schema-guided extraction with evidence.
4. **P3 (interoperability).**
   - RDF projection plus SHACL.
   - ILPA and EDCI vocabulary mappings.
   - SQL/PGQ or GQL graph definition when an engine is adopted.

---

## 11. Uncertainties and items to re-verify
- **FIBO:**
  - IRIs were verified against `master`. The 2026Q4 release could move more classes to OMG Commons, so re-check on each release.
  - I did not open the Commons ontologies themselves. `cmns-loc:Country`, `cmns-loc:GeographicRegion`, `cmns-doc:Record` and `cmns-doc:refersTo` were seen as references inside FIBO files. `cmns-cls:isClassifiedBy` is assumed.
  - No FIBO class for a "financial sponsor" or "financial maintenance covenant" was found in the modules checked.
- **Databricks:** I found no native SQL/PGQ or GQL support. Check current release notes.
- **Neo4j Virtual Graph:** the GA vs preview status is inconsistent across Neo4j pages.
- **SHACL 1.2 / RDF 1.2:** last confirmed status was Working Draft and Candidate Recommendation (mid-2026). They may have advanced.
- **RML Working Group:** whether it has been formally chartered.
- **ILPA:** implementation dates for the templates conflict across ILPA documents. EDCI 2026 metric changes were seen only in vendor material.
- **Open Protocol:** I found no private-markets version.
- **GLEIF figures:** counts are from a mid-2026 snapshot.
- **PermID, OpenFIGI, Splink, LOT, Grüninger & Fox, Hogan et al., OWL-Time:** cited from background knowledge; URLs not re-fetched this session.

---

## 12. References (all accessed 2026-12-13)
- [R1] Grüninger, M. & Fox, M.S. (1995). *Methodology for the Design and Evaluation of Ontologies.* IJCAI-95 Workshop on Basic Ontological Issues in Knowledge Sharing. (background)
- [R2] Poveda-Villalón, M. et al. (2022). *LOT: An industrial oriented ontology engineering framework.* Engineering Applications of AI 111. https://doi.org/10.1016/j.engappai.2022.104755 (background)
- [R3] Hogan, A. et al. (2021). *Knowledge Graphs.* ACM Computing Surveys 54(4). https://arxiv.org/abs/2003.02320 (background)
- [R4] W3C. *R2RML: RDB to RDF Mapping Language* (Recommendation, 2012). https://www.w3.org/TR/r2rml/
- [R5] W3C KG Construction CG. *RML-Core*. https://kg-construct.github.io/rml-core/spec/docs/ ; activity: https://www.w3.org/groups/cg/kg-construct/activity/2026/
- [R6] *Proposed RML Working Group Charter.* https://kg-construct.github.io/rml-wg-charter
- [R7] Ontop guide (supported databases include Databricks ≥5.0.0; Spark federator ≥4.2.0). https://ontop.inf.unibz.it/guide/ ; https://ontop-vkg.org/
- [R8] Stardog docs: *Virtual Graphs – Mapping Data Sources*; *Specific data source considerations (Databricks)*. https://docs.stardog.com/virtual-graphs/mapping-data-sources ; https://docs.stardog.com/virtual-graphs/data-sources/specific-data-source-considerations
- [R9] Neo4j: *Getting Started With Neo4j Virtual Graph on Databricks*; *Neo4j Virtual Graph is now generally available*; docs. https://neo4j.com/blog/developer/graph-and-lakehouse-friends-at-last/ ; https://neo4j.com/blog/news/neo4j-virtual-graph-is-now-generally-available/ ; https://neo4j.com/docs/aura/virtual-graph/
- [R10] GLEIF. *Level 2 Data: Relationship Record (RR-CDF) Format* (v2.1; relationship types and periods). https://www.gleif.org/en/about-lei/common-data-file-format/relationship-record-cdf-format
- [R11] GLEIF. *Level 2 data: who owns whom*; *RR-CDF 2.1 documentation*; *Reporting Exceptions format*. https://www.gleif.org/en/lei-data/access-and-use-lei-data/level-2-data-who-owns-whom ; https://www.gleif.org/content/4_lei-data/1_access-and-use-lei-data/4_level-2-data-relationship-record-rr-cdf-2-1-format/rr-cdf_version_2.1-documentation.html ; https://www.gleif.org/en/about-lei/common-data-file-format/level-2-data-reporting-exceptions-format
- [R12] GLEIF ontologies (L1, L2). https://gleif.org/ontology/pylodev2/GLEIF_L2.html
- [R13] LSEG PermID. https://permid.org/ (background)
- [R14] OpenFIGI. https://www.openfigi.com/ (background)
- [R15] Splink (probabilistic record linkage). https://moj-analytical-services.github.io/splink/ (background)
- [R16] W3C. *PROV-O: The PROV Ontology* (Recommendation, 2013). https://www.w3.org/TR/prov-o/
- [R17] W3C. *RDF 1.2 Concepts and Abstract Data Model* (CR 2026-04-07); *What's New in RDF 1.2*. https://www.w3.org/TR/2026/CR-rdf12-concepts-20260407/ ; https://www.w3.org/TR/rdf12-new/
- [R18] W3C. *Time Ontology in OWL*. https://www.w3.org/TR/owl-time/ (background)
- [R19] W3C. *Shapes Constraint Language (SHACL)* (Recommendation, 2017). https://www.w3.org/TR/shacl/
- [R20] W3C. *SHACL 1.2 Core – publication history*; Data Shapes WG activity 2026. https://www.w3.org/standards/history/shacl12-core/ ; https://www.w3.org/groups/wg/data-shapes/activity/2026/
- [R21] Microsoft Learn. *Graph in Microsoft Fabric – overview, how graph works, limitations*. https://learn.microsoft.com/fabric/graph/overview ; https://learn.microsoft.com/fabric/graph/how-graph-works ; https://learn.microsoft.com/en-sg/fabric/graph/limitations
- [R22] ISO/IEC 39075:2024 *Information technology — Database languages — GQL*. https://www.iso.org/standard/76120.html ; https://webstore.iec.ch/publication/94107
- [R23] Oracle. *Property graphs in Oracle Database 23ai: the SQL/PGQ standard*; *SQL Property Graphs* (26.1 docs). https://blogs.oracle.com/database/post/property-graphs-in-oracle-database-23ai-the-sql-pgq-standard ; https://docs.oracle.com/en/database/oracle/property-graph/26.1/spgdg/sql-property-graphs.html
- [R24] Google Cloud. *Spanner Graph schema overview*; *Spanner Graph and ISO standards*. https://docs.cloud.google.com/spanner/docs/graph/schema-overview ; https://docs.cloud.google.com/spanner/docs/graph/iso-standards
- [R25] Google Cloud. *BigQuery Graph and ISO standards*; *BigQuery Graph: connecting data and AI at scale*. https://docs.cloud.google.com/bigquery/docs/graph-iso-standards ; https://cloud.google.com/blog/products/data-analytics/bigquery-graph-connecting-data-and-ai-at-scale/
- [R26] ten Wolde, D. et al. *DuckPGQ: Bringing SQL/PGQ to DuckDB*, PVLDB 16 (2023), https://doi.org/10.14778/3611540.3611614 ; extension: https://duckdb.org/community_extensions/extensions/duckpgq.html
- [R27] PostgreSQL. *Release 19 notes*; Neon *PostgreSQL 19: SQL/PGQ* (revert 2026-09-07); Command Prompt *Two features just left PostgreSQL 19*. https://www.postgresql.org/docs/current/release-19.html ; https://neon.com/postgresql/postgresql-19/sql-pgq-graph-queries ; https://www.commandprompt.com/blog/two-features-just-left-postgresql-19/
- [R28] PuppyGraph. *Databricks graph database* (Unity Catalog graph partner). https://www.puppygraph.com/blog/databricks-graph-database ; Neo4j for Databricks: https://neo4j.com/databricks/
- [R29] EDM Council. *FIBO* specification and GitHub (release `master_2026Q3`, 2026-10-20; files SEC/Funds/Funds.rdf, BE/Partnerships/Partnerships.rdf, FBC/DebtAndEquities/Debt.rdf, LOAN/LoansGeneral/Loans.rdf, BE/OwnershipAndControl/*.rdf, BE/LegalEntities/*.rdf, SEC/Debt/DistributedLoans.rdf, FND/Arrangements/ClassificationSchemes.rdf, IND/MarketIndices/BasketIndices.rdf, MD/CIVTemporal/FundsTemporal.rdf, FBC/DebtAndEquities/CreditRatings.rdf). https://spec.edmcouncil.org/fibo/ ; https://github.com/edmcouncil/fibo
- [R30] OMG. *Commons Ontology Library* (namespaces `https://www.omg.org/spec/Commons/...`, as imported by FIBO). https://www.omg.org/spec/Commons/
- [R31] GLEIF. *Download the Concatenated Files* (L2 RR and REPEX record counts). https://www.gleif.org/en/lei-data/gleif-concatenated-file/lei-download
- [R32] ILPA. *Reporting Template*. https://ilpa.org/industry-guidance/templates-standards-model-documents/reporting-template
- [R33] ILPA. *Performance Template* (incl. Suggested Guidance, Granular Methodology v1.1). https://ilpa.org/industry-guidance/templates-standards-model-documents/performance-template ; https://ilpa.org/wp-content/uploads/2025/04/ILPA-Performance-Template-Suggested-Guidance-Granular-Methodology-v1.1.pdf
- [R34] ILPA. *ILPA Releases Updated Reporting Template and New Performance Template*; *Templates FAQs v1.1*. https://ilpa.org/news/ilpa-releases-updated-reporting-template-and-new-performance-template-for-industry-adoption/ ; https://ilpa.org/wp-content/uploads/2025/04/ILPA-Templates-FAQs-v1.1.pdf
- [R35] ILPA. *Updated ILPA Templates Hub*; *Combined Overview ILPA Templates* (Sept 2025). https://ilpa.org/industry-guidance/templates-standards-model-documents/updated-ilpa-templates-hub ; https://ilpa.org/wp-content/uploads/2025/09/Combined-Overview-ILPA-Templates.pdf
- [R36] ILPA. *ESG Data Convergence Initiative*. https://ilpa.org/ilpa_esg_roadmap/esg_data_convergence_project/
- [R37] Open Protocol (OPERA) manual (hosted by ESMA). https://www.esma.europa.eu/sites/default/files/open_protocol_manual_i_revised_and_clean_1.pdf
- [R38] Bian, H. (2025). *LLM-empowered knowledge graph construction: A survey.* https://arxiv.org/abs/2510.20345
- [R39] *Are Large Language Models Effective Knowledge Graph Constructors?* (2025). https://arxiv.org/html/2510.11297v1
- [R40] Zhang, B. & Soh, H. (2024). *Extract, Define, Canonicalize: An LLM-based Framework for Knowledge Graph Construction.* https://arxiv.org/abs/2404.03868
- [R41] Ilves et al. (2026). Schema-constrained KG extraction benchmark (KaLLM workshop). https://aclanthology.org/2026.kallm-1.21/
- [R42] Neo4j Connector for Apache Spark. https://neo4j.com/docs/spark/current/ (background)
- [R43] TigerGraph. *Load from Spark DataFrame*; *Load from Data Lakehouse*; *Load from Apache Iceberg* (v4.3). https://docs.tigergraph.com/dev/data-loader-guides/load-from-spark-dataframe ; https://www.tigergraph.com/docs/tigergraph-server/4.3/data-loading/load-from-lakehouse ; https://www.tigergraph.com/docs/tigergraph-server/4.3/data-loading/load-from-iceberg
- [R44] AWS. *Neptune bulk loader – openCypher load format*; *Neptune Analytics – loading data formats, batch load, bulk import*. https://docs.aws.amazon.com/neptune/latest/userguide/bulk-load-tutorial-format-opencypher.html ; https://docs.aws.amazon.com/neptune-analytics/latest/userguide/loading-data-formats.html ; https://docs.aws.amazon.com/neptune-analytics/latest/userguide/batch-load.html
