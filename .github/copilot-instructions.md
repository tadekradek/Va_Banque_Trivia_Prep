# Repository Copilot instructions

## ChatGPT/OpenAI prompt context

Unless the user clearly says otherwise, do not instruct ChatGPT/OpenAI to inspect, interpret, identify, or otherwise use an uploaded image as model context. Do not include uploaded image data or image URLs in model requests; base assistance on text provided by the user.

## Purpose and priorities

This is a modular Python Streamlit app developed largely through natural-language requests. The developer knows Python and must remain able to navigate, understand, debug, and manually modify the application. Prioritize correctness, preservation of working behavior, simplicity, clear responsibilities, readable code, and feature independence. Avoid speculative infrastructure and unnecessary abstraction.

### 1. Stable feature-first architecture

- Keep `app.py` responsible for initialization, configuration, navigation, and shared layout. Use sidebar pages for major workflows and tabs for related subsections. Keep `pages/` as thin entry points.
- Put each substantial capability in `features/<name>/`. Feature-specific UI, calculations, data access, state, context providers, and operations should live together, separated into modules only when complexity warrants it.
- A component is reusable UI; a service coordinates non-UI operations; a repository encapsulates persistence; a model defines data; a context provider selects information for AI. Reuse does not automatically mean a new global service.
- Expose clear feature interfaces such as `render()` or named service functions. Avoid importing another page's implementation or reaching into unrelated feature internals. Keep dependencies explicit and avoid circular imports.
- Use `snake_case` for modules/functions/variables, `PascalCase` for classes, and `UPPER_SNAKE_CASE` for constants. Prefer simple functions, meaningful names, type hints for interfaces, and testable logic over clever abstractions. Do not create empty layers or generic misc/helper dumping grounds.

### 2. Targeted inspection and minimal edits

For each task follow LOCATE -> INSPECT -> MODIFY -> VALIDATE.

- Start with the feature or file named by the user. If unclear, consult `docs/FEATURE_MAP.md`, then perform targeted searches. Read the primary file and direct dependencies first.
- Avoid full-repository scans and repeated reads for small localized changes. Expand inspection only when shared state, services, imports, data contracts, errors, or regression risks require it. Never sacrifice correctness to reduce token usage.
- Modify the smallest coherent set of files; do not rewrite whole modules for a minor edit, change unrelated UI, upgrade dependencies casually, or perform opportunistic refactoring.
- Group small related changes into logical batches. Keep unrelated high-risk changes separate. For significant architectural work, briefly explain affected files, dependencies, and risks before implementation; implement routine edits directly unless the user requested planning only.
- If the user points to a specific file, treat it as the starting scope, not an absolute prohibition on necessary supporting changes. After a bug, fix and validate it before adding unrelated features.

### 3. Page, component, and service responsibilities

- UI modules render Streamlit widgets, gather inputs, and display results. Calculations and business rules should have explicit inputs/outputs and avoid importing Streamlit where practical. Data access belongs in data modules/repositories, not scattered UI callbacks.
- Reuse common selectors, chat windows, file uploaders, and player interfaces through clear components when actually shared. Keep a complex music player as a cohesive music feature with its own UI, playback operations, library, and state; only promote genuinely cross-feature infrastructure to shared folders.
- Do not duplicate calculations, data-loading logic, or authoritative datasets. Do not introduce elaborate abstractions just to eliminate a few similar lines. Favor clear feature ownership over maximal deduplication.

### 4. Data, state, and Streamlit reruns

- Separate durable data from temporary `st.session_state`. Use one authoritative source for shared datasets and stable identifiers; repositories/services may hide database or file details where helpful.
- Keep namespaced state keys and explicit cross-page selection contracts. Preserve widget keys, callbacks, default values, caching, and initialization order when moving code. Session state is not durable storage or cross-user state.
- Respect reruns: `st.tabs` may execute inactive content; avoid repeated expensive calculations and API calls. Cache only when safe for freshness, privacy, mutation, and correctness. Forms and explicit actions may be better than eager computation.
- Use `st.expander(title, expanded=False)` for user-facing feature/detail containers that users should be able to open and close; keep the descriptive title beside Streamlit's arrow and start every such container collapsed on app start/restart. Reserve `st.container` for layout-only grouping, and keep actions that should remain visible outside the expander.
- Preserve file formats, storage paths, units, calculation conventions, dataset provenance, and versions where relevant. Do not assume audio playback continues seamlessly across page navigation.
- Keep user-provided CSV/XLSX source files and their SQLite databases in the repository-root `data/` directory, outside `Va_Banque_Project/`; this directory is intentionally git-ignored. Runtime features must query the corresponding database, never require or reread source spreadsheets/CSVs during app startup or reruns. Import new or changed files explicitly with `python import_datasets.py` from `Va_Banque_Project/`; `--force` refreshes static datasets, never overwrites the app-managed paintings inventory. When the app changes database-backed records, write the corresponding human-readable CSV export in `data/` in the same operation.

### 5. Shared AI and context

- Reuse model communication infrastructure and generic chat UI across features where appropriate. Keep feature-specific prompts, model settings, context providers, and conversation histories isolated unless deliberate sharing is required.
- Context providers should select relevant information from calculations, state, databases, or documents. Prefer direct queries for exact structured data, keyword/metadata search when adequate, and RAG only when semantic retrieval is justified.
- Never dump all session state or complete datasets into model context by default. Send only authorized, relevant information. Preserve source references where useful. Never hardcode API keys or expose confidential data to unapproved model endpoints.
- Whenever the default shared Vabanque model context in `features/vabanque_engine/prompts.py` changes, append its complete new text as the next numbered version in `features/vabanque_engine/model_context_versions.json`, including when Copilot makes the change. Preserve every earlier version and keep the latest archived text synchronized with the updated default. The app's “Update model Context” button also appends user-edited versions to this file.
- Keep AI integration separate from Streamlit UI so provider changes do not require rewriting every page. Avoid unnecessary agent frameworks.

### 6. Correctness and change safety

- Preserve working behavior, navigation, layout, formulas, output formats, imports, and public interfaces unless the request intentionally changes them. Explain necessary breaking changes.
- Validate important inputs and handle expected errors clearly. Do not silently suppress exceptions, invent missing data, or replace failed calculations with misleading defaults.
- Add/update pytest tests for important business rules, transformations, data access, and regressions. For quantitative calculations use independently established expected results and appropriate numerical tolerances. Run relevant checks; never claim tests passed unless actually run.
- Protect uncommitted work. Establish a Git rollback point before risky migration; do not discard user changes, rewrite history, or modify production data without authorization.
- If a change touches shared services, state, or data contracts, inspect affected consumers and verify representative dependent features.

### 7. Documentation and human handoff

- Keep `docs/FEATURE_MAP.md` accurate: capability -> page -> primary files. Update `docs/ARCHITECTURE.md` when responsibilities, major dependencies, or data flows change. Add short feature READMEs only when they help navigation.
- After meaningful changes, summarize: what changed, files touched, exact location of main logic, dependencies introduced, tests actually run, and manual verification still needed. Keep trivial-change summaries brief.
- When code becomes hard to navigate, propose focused refactoring with regression protection rather than rewriting the whole app. Avoid architectural drift and new patterns for each feature.

### Final self-check

Can the developer answer: Where is this feature? Where do its inputs originate? Which function contains its logic? What state/data does it share? How can it be modified, removed, and tested? If not, simplify or document it before completing the task.
