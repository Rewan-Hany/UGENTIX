# UGENTIX · Architecture

[Overview](../README.md) · [Technical handbook](technical-guide.md) · [Windows setup](../README-WINDOWS-AR.md)

These views follow the Windows build with the local writer enabled. The public build can run without the writer. Arrows in the data flow view carry data. Numbers in the collaboration view identify messages.

## 1. Context diagram

```mermaid
flowchart LR
    U["Product team"] -->|URL, goals, time budget| X["UGENTIX"]
    X -->|Report, sources, proposed work| U
    X <-->|Browser actions and page responses| W["Website under test"]
    X <-->|Visitor decisions and research questions| C["Gemini and Groq"]
    X <-->|Grounded search or search API| S["Gemini Search and Tavily"]
    X <-->|Fetch readable passages| P["Independent publishers"]
    X <-->|Writing and summaries on loopback| L["Qwen3 via llama.cpp"]
    X -.->|Writing fallback if local fails| C
    classDef core fill:#194973,color:#fff,stroke:#163452
    class X core
```

The local model runs on the machine hosting the backend. Cloud requests may include URLs, page text and excerpts. Each extracted team copy uses its own database while provider quotas remain shared.

## 2. Data flow diagram

```mermaid
flowchart TB
    U["User"] -->|URL and settings| A["1 · Validate and queue"]
    A --> D[(Accounts and runs)]
    A --> B["2 · Explore with Chromium"]
    B -->|Screenshots| E[(Evidence directory)]
    B -->|Steps and findings| D
    B -->|Product context| R["3 · Research product and audience"]
    R <-->|Queries and results| S["Search providers"]
    R <-->|Page text| W["Source websites"]
    R -->|Deduplicated passages with IDs| M["4 · Draft analysis and actions"]
    D -->|Findings| M
    M <-->|Structured request and draft| L["Local writer or cloud fallback"]
    M --> V["5 · Validate references"]
    R -->|Original excerpts| V
    V -->|Accepted sections and gaps| D
    D --> H["6 · Assemble report"]
    E --> H
    H -->|Report and progress| U
```

A search result is a lead. A readable passage can support a claim. The product page alone cannot establish that a buyer segment exists.

## 3. Use case diagram

```mermaid
flowchart LR
    U["Signed-in team member"]
    O["Local operator"]
    subgraph System["UGENTIX"]
        T(["Start a test"])
        F(["Follow or stop a run"])
        I(["Inspect issue evidence and repair"])
        M(["Review sources, competitors and ICP"])
        P(["Review marketing and action plans"])
        B(["Compare optimization budgets"])
        Q(["Ask about the report"])
        R(["Retest after a change"])
        K(["Configure keys and inspect writer status"])
    end
    U --> T
    U --> F
    U --> I
    U --> M
    U --> P
    U --> B
    U --> Q
    U --> R
    O --> K
    R -.->|New run| T
```

The operator describes a setup responsibility. Public deployments can restrict provider management.

## 4. Class diagram

Persistence and model routing have separate lifetimes. The first group represents SQLAlchemy records. The second shows runtime dependencies.

```mermaid
classDiagram
    class User {
        string user_id
    }
    class Application {
        string application_id
        string target_url
    }
    class Simulation {
        string simulation_id
        string simulation_status
        JSON actions
        JSON report_summary
    }
    class Issue {
        string issue_id
        string simulation_id
    }
    User "1" --> "0..*" Application : owns
    User "1" --> "0..*" Simulation : starts
    Application "1" --> "0..*" Simulation : tested in
    Simulation "1" --> "0..*" Issue : records
    User "1" --> "0..*" Notification : receives
    User "1" --> "0..*" PasswordReset : requests
    Simulation "1" --> "0..1" AnalysisArabic : translated as
    Issue "1" --> "0..1" IssueArabic : translated as
    class LLMClient {
        complete()
        complete_json()
    }
    class ProviderManager {
        complete()
        complete_json()
    }
    LLMClient --> ProviderManager : delegates
    ProviderManager --> HealthRegistry : tracks attempts
    ProviderManager ..> LocalWriter : optional
    OpenAICompatProvider <|-- LocalWriter
```

See [records](../ugentix-backend/app/models.py), [provider manager](../ugentix-backend/ai_engine/llm/manager.py) and [writer factory](../ugentix-backend/ai_engine/llm/writer.py).

## 5. Sequence diagram

```mermaid
sequenceDiagram
    actor U as Team member
    participant A as FastAPI
    participant B as Browser worker
    participant C as Gemini or Groq
    participant S as Research pipeline
    participant L as Local Qwen3
    participant D as Storage
    U->>A: Submit URL
    A->>D: Create queued simulation
    A-->>U: 202 and run identifier
    A->>B: Start exploration
    loop Within configured limits
        B->>C: Request next visitor decision
        opt Cloud routes unavailable and text input supported
            B->>L: Request text decision
        end
        B->>D: Save observed steps and evidence
    end
    A->>S: Research product with available context
    S->>C: Request audience questions when context exists
    S->>S: Search, fetch pages and merge passages
    S-->>A: Source IDs, excerpts and coverage
    alt Evidence supports a section
        A->>L: Draft from findings or excerpts
        opt Writer unavailable or request fails
            A->>C: Try eligible cloud slots
        end
        A->>A: Check references and output shape
        A->>D: Store accepted results and gaps
    else Missing evidence
        A->>D: Record incomplete section
    end
    U->>A: Open report
    A->>D: Read owned run
    A-->>U: Available results and limitations
```

This is a logical sequence. The API represents both the request handler and background orchestration. A refresh can reuse a completed journey.

## 6. Collaboration diagram

```mermaid
flowchart LR
    UI["React dashboard"] -->|1 · Submit| API["FastAPI routes"]
    API -->|2 · Schedule| B["Engine and visitors"]
    B -->|3 · Decide| P["Provider manager"]
    B -->|4 · Persist observations| D[(Database and evidence)]
    API -->|5 · Supply context| R["Intelligence router"]
    R -->|6 · Plan questions| P
    R -->|7 · Collect passages| S["Market client"]
    R -->|8 · Provide IDs and excerpts| A["Strategy and action writer"]
    A -->|9 · Request draft| P
    P -->|9a · Local first for writing| L["Qwen3"]
    P -->|9b · Cloud first for decisions| C["Gemini and Groq"]
    A -->|10 · Return validated sections| R
    R -->|11 · Report data| API
    API -->|12 · Render results| UI
```

The market client has its own provider chain. A generation key switch cannot restore a blocked source page or replenish search credits.
