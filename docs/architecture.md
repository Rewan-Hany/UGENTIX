# UGENTIX architecture

[Back to README](../README.md) · [Context](#1-context-diagram) · [Data flow](#2-data-flow-diagram) · [Use cases](#3-use-case-diagram) · [Classes](#4-class-diagram) · [Sequence](#5-sequence-diagram) · [Collaboration](#6-collaboration-diagram)

The six views follow a single quick analysis from URL submission to a saved report. The first three describe the product boundary. The remaining views explain its implementation.

## 1. Context diagram

The browser under test, model providers and web search are separate dependencies. A working model key alone does not establish that a market source is readable.

```mermaid
flowchart LR
    U["Product owner or tester"] -->|URL, goals, limits| X(("0 · UGENTIX"))
    X -->|Progress, findings and plans| U
    X -->|Browser actions| W["Target website"]
    W -->|Pages and responses| X
    X -->|Page context and evidence| L["Gemini or Groq"]
    L -->|Decisions and proposals| X
    X -->|Queries| S["Search providers"]
    S -->|Candidate URLs| X
    X -->|Page requests| P["Public market sources"]
    P -->|Readable passages| X
    classDef core fill:#4338ca,stroke:#312e81,color:#fff
    class X core
```

[Application entry point](../ugentix-backend/app/main.py) · [Provider manager](../ugentix-backend/ai_engine/llm/manager.py)

## 2. Data flow diagram

**Level 1** · Numbered processes transform data. D1 and D2 are logical groups of database records. D3 stores images separately. Arrows name the data exchanged.

```mermaid
flowchart TD
    U[User] -->|Account and URL| A([1.0 Register run])
    A -->|Owner and application| D1[(D1 Accounts and applications)]
    A -->|Run ID and settings| B([2.0 Observe journeys])
    B <-->|Actions and page states| W[Target site]
    B <-->|Observations and decisions| M[Model providers]
    B -->|Screenshots and previews| D3[(D3 Evidence files)]
    B -->|Steps, issues and file references| D2[(D2 Simulations and issues)]
    B -->|Product and domain| C([3.0 Research market])
    C <-->|Queries and URLs| S[Search APIs]
    C <-->|Requests and passages| E[Source pages]
    C -->|Verified passages and source IDs| F([4.0 Analyze and prioritize])
    D2 -->|Grouped findings| F
    F <-->|Evidence and proposed actions| M
    F -->|Research, strategy and repair plan| D2
    D1 -->|Ownership| G([5.0 Serve report])
    D2 -->|Run summary and status| G
    D3 -->|Requested images| G
    G -->|Report and evidence| U
    classDef store fill:#ccfbf1,stroke:#0f766e,color:#134e4a
    class D1,D2,D3 store
```

[Run orchestration](../ugentix-backend/app/services/runner.py) · [Evidence selection](../ugentix-backend/app/routers/intelligence.py) · [Optimization](../ugentix-backend/ai_engine/intelligence/optimization.py)

## 3. Use case diagram

The primary actor is a signed-in user. Rounded nodes represent use cases. A dashed **include** arrow points to a required activity. An **extend** arrow points from an optional action to the base use case.

```mermaid
flowchart LR
    U["Signed-in user"]
    subgraph App["UGENTIX"]
        direction TB
        A([Start quick analysis])
        B([Observe visitor journeys])
        C([Research the market])
        D([Track or stop a run])
        E([Review report])
        F([Inspect evidence and fix preview])
        G([Refresh sources and ICP])
        H([Compare repair budgets])
        I([Retest and compare findings])
        A -. include .-> B
        A -. include .-> C
        F -. extend .-> E
        G -. extend .-> E
        H -. extend .-> E
        I -. extend .-> E
    end
    U --- A
    U --- D
    U --- E
    B --- W[Target website]
    B --- L[Model providers]
    C --- S[Web search and sources]
    G --- S
```

Quick analysis requests market research by default. A custom API submission can disable it. [Test routes](../ugentix-backend/app/routers/tests.py) · [Analysis routes](../ugentix-backend/app/routers/analyses.py)

## 4. Class diagram

Selected SQLAlchemy entities and foreign keys. A report is stored on a Simulation. Each Issue can reference several image files in its evidence field.

```mermaid
classDiagram
    class User {
        string user_id
        string email
    }
    class Application {
        string application_id
        string user_id
        string application_name
        string target_url
    }
    class Simulation {
        string simulation_id
        string application_id
        string user_id
        string simulation_status
        JSON test_configuration
        JSON agent_run_status
        JSON journey_steps
        JSON report_summary
    }
    class Issue {
        string issue_id
        string simulation_id
        string application_id
        string user_id
        string code
        string severity
        string page_url
        JSON evidence
    }
    class Notification {
        string user_id
    }
    class AnalysisArabic {
        string analysis_id
    }
    class IssueArabic {
        string issue_id
    }
    User "1" --> "0..*" Application : owns
    User "1" --> "0..*" Simulation : starts
    User "1" --> "0..*" Issue : owns
    User "1" --> "0..*" Notification : receives
    Application "1" --> "0..*" Simulation : has
    Application "1" --> "0..*" Issue : tracks
    Simulation "1" --> "0..*" Issue : records
    Simulation "1" --> "0..1" AnalysisArabic : localized view
    Issue "1" --> "0..1" IssueArabic : localized view
```

[Database model definitions](../ugentix-backend/app/models.py)

## 5. Sequence diagram

The API returns a run ID before the browser finishes. Progress polling and the background job proceed independently.

```mermaid
sequenceDiagram
    actor User
    participant UI as Dashboard
    participant API as FastAPI
    participant DB as Database
    participant R as Runner
    participant B as Browser engine
    participant L as Provider manager
    participant M as Market client
    User->>UI: Submit website URL
    UI->>API: POST /api/tests/quick
    API->>DB: Save queued simulation
    API->>R: Start background job
    API-->>UI: 202 and simulation ID
    par Progress
        loop While queued or running
            UI->>API: GET /api/analyses/{id}/progress
            API->>DB: Read current run
            API-->>UI: Stages and visitor states
        end
    and Analysis
        R->>B: Start configured visitors
        loop Until finished or stopped
            B->>L: Request next decision
            L->>L: Try primary model
            opt Eligible failure and fallback configured
                L->>L: Try fallback model
            end
            L-->>B: Decision or unavailable
            B->>DB: Persist observations via DbSink
        end
        B-->>R: Browser summary
        opt Research enabled and run active
            R->>M: Search and read candidate pages
            M-->>R: Evidence and source status
            R->>R: Calculate repair priorities
            opt Verified passages available
                R->>L: Request cited marketing proposals
                L-->>R: Proposals or failure
            end
        end
        opt Observed findings and run active
            R->>L: Request engineering actions
            L-->>R: Actions or failure
        end
        R->>DB: Save report sections and final state
    end
    UI->>API: GET /api/analyses/{id}
    API-->>UI: Authorized report
    UI-->>User: Show results and gaps
```

[Progress view](../ugentix-frontend/src/pages/analysis/AnalysisPage.tsx) · [Background job](../ugentix-backend/app/services/runner.py)

## 6. Collaboration diagram

This communication view numbers messages between collaborators. Decimal numbers group calls within one activity. The dashboard can poll throughout the run.

```mermaid
flowchart LR
    UI["client · React UI"] -->|1. Submit URL via NewTestPage| API["API · tests and analyses"]
    API -->|1.1 Create simulation| DB[(SQL database)]
    API -->|1.2 Start job| R["runner · _run"]
    R -->|2. Run visitors| B["engine · RealEngine"]
    B -->|2.1 Request decisions| L["models · LLMClient"]
    B -->|2.2 Record observations| K["sink · DbSink"]
    K -->|2.3 Persist steps and issues| DB
    R -->|3. Collect sources| M["research · MarketIntelligence"]
    M -->|3.1 Return evidence| R
    R -->|4. Analyze findings and market| I["intelligence · analyse"]
    I -->|4.1 Return priorities| R
    R -->|5. Request plans| A["strategy and action writers"]
    A -->|5.1 Generate cited proposals| L
    R -->|6. Store summary| DB
    UI -->|7. Request report| API
    API -->|7.1 Read owned run| DB
    API -->|7.2 Return report| UI
    classDef core fill:#4338ca,stroke:#312e81,color:#fff
    class R core
```

[Model client](../ugentix-backend/ai_engine/llm/client.py) · [Market client](../ugentix-backend/ai_engine/market/client.py) · [Marketing writer](../ugentix-backend/ai_engine/intelligence/strategy.py) · [Action writer](../ugentix-backend/ai_engine/intelligence/action_writer.py)
