# DataGuard Excel — Architecture

| البند | القيمة |
|---|---|
| الإصدار | 0.1 (Phase 0) — **مقترح بانتظار الاعتماد** |
| النمط | Modular Monolith + Layered (Clean/Hexagonal) |
| القرارات المرجعية | `TECHNICAL_DECISIONS.md` (ADR-001 … ADR-031) |

---

## 1. أهداف المعمارية حسب الأولوية

الترتيب ملزم (Master Prompt §17):

1. **سلامة البيانات** — الأصل لا يُلمس؛ كل تغيير له old/new وموقع ومعاملة.
2. **الحفاظ على Excel** — ترقيع جراحي للأجزاء المتأثرة فقط + تحقق بعد الكتابة.
3. **صحة المطابقة** — درجات قابلة للتفسير، لا ثقة زائفة من الحقول الناقصة.
4. **المعاملات والاستعادة** — Commit ذري متعدد الملفات + Journal + Recovery.
5. الاكتمال الوظيفي ← 6. الأمن دون اتصال ← 7. الأداء ← 8. جودة الواجهة.

---

## 2. السياق (System Context)

```mermaid
flowchart LR
    U["المستخدم<br/>(Admin / Operator / Reviewer)<br/>مستخدم محلي واحد في V1"]
    subgraph PC["جهاز Windows واحد — بدون إنترنت"]
        APP["DataGuard Excel"]
        FS[("ملفات المستخدم<br/>XLSX / XLSM / CSV / XLS<br/>قراءة فقط")]
        OUT[("مجلدات التصدير<br/>المصرح بها")]
    end
    U -->|"متصفح localhost<br/>أو نافذة Desktop"| APP
    APP -->|"قراءة rb فقط"| FS
    APP -->|"كتابة ذرية + تحقق"| OUT
    APP -. "ممنوع: Cloud / CDN / Telemetry / AI API" .-> NET(("الإنترنت"))
```

---

## 3. الحاويات وأوضاع التشغيل

### 3.1 Mode A — Local Web

```mermaid
flowchart TB
    subgraph Browser["المتصفح (Chrome/Edge)"]
        SPA["React SPA (dist مبني محلياً)"]
    end
    subgraph Backend["dataguard-backend (Python 3.13, Uvicorn)"]
        API["FastAPI /api/v1"]
        STATIC["StaticFiles: يخدم SPA من نفس الأصل"]
        CORE["Application + Domain"]
        INFRA["Infrastructure: Excel / DB / FS / Matching"]
        JOBS["Job Runner (threads)"]
    end
    L["launcher (scripts/run_web.py)<br/>منفذ حر + OTP + فتح المتصفح"]
    DATA[("data/<br/>catalog.db, workspaces/, logs/")]

    L -->|"spawn + env(TOKEN, PORT)"| Backend
    L -->|"open http://127.0.0.1:PORT/auth/bootstrap?otp=…"| Browser
    SPA -->|"fetch نفس الأصل + Cookie + X-DataGuard-CSRF"| API
    API --> CORE --> INFRA --> DATA
    CORE --> JOBS
```

- الخادم يربط `127.0.0.1:<port>` فقط ويخدم الواجهة من نفس الأصل ⇒ **لا حاجة لـ CORS** في وضع Web.
- الإيقاف: زر "إيقاف الخادم" في الإعدادات (`POST /api/v1/system/shutdown`) + Ctrl+C في الطرفية + ملف PID في `data/run/` لاكتشاف نسخة عالقة.

### 3.2 Mode B — Windows Desktop (Tauri 2)

```mermaid
sequenceDiagram
    autonumber
    participant T as Tauri (Rust)
    participant B as Backend (PyInstaller onedir)
    participant W as WebView2 (React SPA)
    T->>T: single-instance lock؛ توليد TOKEN (256-bit)؛ اختيار منفذ حر
    T->>B: spawn مع env DG_TOKEN, DG_PORT, DG_MODE=desktop, DG_DATA_DIR
    T->>T: إسناد العملية إلى Windows Job Object (KILL_ON_JOB_CLOSE)
    loop حتى 20 ثانية
        T->>B: GET /api/v1/system/health
    end
    B-->>T: 200 {status: "ready", version}
    T->>W: إظهار النافذة
    W->>T: invoke("get_backend_config")
    T-->>W: {baseUrl: "http://127.0.0.1:PORT", token}
    W->>B: fetch + Authorization: Bearer TOKEN (CORS: origin tauri المسموح فقط)
    Note over T,B: عند الإغلاق: POST /system/shutdown ثم انتظار 5 ثوانٍ ثم إنهاء قسري؛<br/>عند التعطل: Job Object يقتل الخادم تلقائياً
```

- مربعات الحوار الأصلية (فتح/حفظ) عبر `tauri-plugin-dialog`؛ المسار المختار يُرسل للخادم الذي يتحقق منه.
- لا `shell` ولا `fs` مكشوفة للـ WebView (Capabilities مقيدة).
- WebView2 يُثبَّت عبر `offlineInstaller` داخل مُثبّت NSIS (ADR-018).

### 3.3 الفروق بين الوضعين (تُعزل خلف واجهة `RuntimeBridge` في الواجهة)

| القدرة | Web | Desktop |
|---|---|---|
| اختيار الملفات | `<input type=file>` + سحب وإفلات ← رفع multipart | Dialog أصلي ← `POST /files/import-paths` (المسار) أو سحب وإفلات |
| مسار الأصل لدى المستخدم | غير معروف (المتصفح لا يكشفه) | معروف ويُسجّل |
| التصدير | تنزيل عبر المتصفح أو حفظ في مجلد تصدير مضبوط | Dialog حفظ أصلي ← مسار يُتحقق منه |
| المصادقة | Cookie HttpOnly + CSRF header | Bearer token من Rust |
| دورة حياة الخادم | launcher | Tauri + Job Object |

---

## 4. طبقات الـ Backend وقواعد الاعتماد

```mermaid
flowchart TB
    subgraph P["Presentation — app/api"]
        R["routes/* (FastAPI routers)"]
        S["schemas/* (Pydantic DTOs, camelCase)"]
        MW["middleware: host/origin/auth/csrf, problem+json, request-id"]
    end
    subgraph A["Application — app/application"]
        UC["use_cases/* (أوامر واستعلامات)"]
        SV["services/* (تنسيق: Unit of Work, Job Runner, Commit Coordinator)"]
    end
    subgraph D["Domain — app/domain (Python نقي)"]
        E["entities/*"]
        VO["value_objects/* (CellRef, CellValue, RecordUID, Score…)"]
        RU["rules/* (normalization, validation, matching scoring)"]
        I["interfaces/* (Ports: WorkbookReader, WorkbookWriter, Repositories, Clock, IdGen, FileVault)"]
    end
    subgraph IN["Infrastructure — app/infrastructure"]
        X["excel/* (ooxml reader, manifest, risk, patch writers, csv, xls adapters)"]
        DB["database/* (SQLAlchemy models, repositories, UoW, alembic)"]
        F["filesystem/* (vault, staging, atomic writes, path guard)"]
        M["matching/* (RapidFuzz comparators, blocking index)"]
    end
    W["workers/* (Job Runner implementation)"]
    C["core/* (config, container/DI, logging)"]
    SEC["security/* (tokens, path policy)"]

    R --> UC
    UC --> E & RU & I
    SV --> I
    X -. implements .-> I
    DB -. implements .-> I
    F -. implements .-> I
    M -. implements .-> I
    C --> R & SV & IN
```

**قواعد مفروضة آلياً (import-linter، تفشل CI عند المخالفة):**

| العقد | النوع | المحتوى |
|---|---|---|
| layers | layers | `app.api` > `app.application` > `app.domain` |
| domain-purity | forbidden | `app.domain` ✗ `fastapi, starlette, pydantic, sqlalchemy, openpyxl, lxml, pandas, rapidfuzz, xlsxwriter, app.infrastructure, app.api` |
| app-no-web | forbidden | `app.application` ✗ `fastapi, starlette` |
| infra-isolation | independence | `app.infrastructure.excel` ⟂ `app.infrastructure.matching` |
| no-pandas-excel-io | forbidden (grep + test) | استدعاءات `to_excel` / `read_excel` |

> ملاحظة: الـ Domain لا يستخدم Pydantic (حتى لا يرتبط بإطار)؛ يستخدم `dataclasses(frozen=True)` و `enum`.

---

## 5. الوحدات (Modules) ومسؤولياتها

| # | الوحدة | المسؤولية | Ports الرئيسية | المتطلبات |
|---|---|---|---|---|
| M1 | workspace | المساحات، الاستيراد، الإزالة، الاستبدال، Hash، تاريخ الاستيراد، استعادة الجلسة | `FileVault`, `WorkspaceRepository` | FR-01 |
| M2 | inspection | Manifest، اكتشاف الرأس ومنطقة البيانات، تقييم التوافق والمخاطر | `WorkbookInspector`, `ManifestStore` | FR-02, FR-11 |
| M3 | grid | صفحات السجلات، البحث، الترتيب/التصفية (View Snapshots)، التنقل للخلية/القضية | `RecordRepository`, `SearchIndex` | FR-03 |
| M4 | cleaning | قواعد التطبيع، تشغيلات المعاينة، الاقتراحات، تحويل المعتمد إلى عمليات | `CleaningRepository` | FR-04 |
| M5 | validation | قواعد التحقق، التشغيلات، القضايا، الملخصات | `ValidationRepository` | FR-05 |
| M6 | matching | الملفات الشخصية، Blocking، المقارنات، الدرجات، المرشحون، المجموعات | `Comparator`, `BlockingIndex` | FR-06 |
| M7 | duplicates | تكرار داخل/بين الملفات، مجموعات، التماسك | (يعيد استخدام M6) | FR-07 |
| M8 | reconciliation | مقارنة جانبية، تصنيف النتائج، اختيار القيمة المرجعية لكل حقل | — | FR-08 |
| M9 | operations | بناء العمليات، المعاينة، رمز التأكيد، التطبيق على Record Store | `OperationRepository` | FR-09 |
| M10 | transactions | Commit Coordinator، Checkpoints، Undo/Redo، Rollback، Recovery | `VersionStore`, `CommitJournal` | FR-10 |
| M11 | preservation | Patch Writers، Reference Shifter، التحقق بعد الكتابة | `WorkbookWriter` | FR-11 |
| M12 | export | التصدير الآمن، التقارير، التحقق قبل الاعتماد | `ReportWriter` | FR-12 |
| M13 | reporting | مؤشرات لوحة التحكم والتقارير | — | FR-13 |
| M14 | audit | سجل التدقيق المتسلسل، التصدير | `AuditRepository` | FR-14 |

---

## 6. نموذج البيانات المفاهيمي (النسخ والحالات)

```mermaid
flowchart LR
    O["Original (Vault)<br/>غير قابل للتعديل<br/>sha256"] -->|"نسخ عند الاستيراد"| V0["Version v0001<br/>= نسخة بايتية من الأصل"]
    V0 -->|"Commit/Checkpoint<br/>(Patch Writer)"| V1["Version v0002"]
    V1 --> V2["Version v0003 …"]
    WC["working_copies.current_version_id<br/>(مؤشر)"] -.-> V2
    RS["Record Store (SQLite)<br/>original_values / current_values"] -->|"عناصر العمليات المعلقة"| PW["Patch Writer"]
    PW --> V2
    V2 -->|"Export (نسخة إلى مسار المستخدم)"| EX["ملف مُصدَّر<br/>(لا يُكتب فوق الأصل افتراضياً)"]
```

| المفهوم | التعريف |
|---|---|
| **Original** | البايتات المستوردة كما هي، في الـ Vault، للقراءة فقط. لا يُكتب عليها أبداً. |
| **Working Copy** | سلسلة إصدارات لكل ملف + مؤشر للإصدار الحالي. |
| **Version** | ملف مادي غير قابل للتعديل ناتج عن Commit متحقق منه. |
| **Pending Changes** | عناصر عمليات مطبقة على Record Store ولم تُكتب بعد في ملف. |
| **Operation** | وحدة تغيير معتمدة (Change Set) قد تشمل عدة ملفات وعدة عناصر. |
| **Operation Item** | تغيير ذري (خلية / إدراج صف / حذف صف / نقل) مع موقع قبل/بعد وقيم قبل/بعد. |
| **Checkpoint** | لقطة مسماة = مجموعة (ملف ← إصدار) + رقم آخر عملية. |
| **Commit** | تحويل العمليات المعلقة إلى إصدارات ملفات جديدة بشكل ذري. |
| **Export** | نسخ إصدار متحقق منه (أو تقرير) إلى مسار خارجي بكتابة ذرية. |

---

## 7. التدفقات الرئيسية

### 7.1 الاستيراد والفحص

```mermaid
sequenceDiagram
    autonumber
    participant UI
    participant API
    participant UC as ImportFiles UseCase
    participant V as FileVault
    participant INS as OoxmlInspector
    participant DB as workspace.db
    UI->>API: POST /workspaces/{id}/files (multipart) أو /files/import-paths
    API->>UC: execute
    UC->>V: stream copy → staging + sha256 أثناء النسخ
    V->>V: إعادة حساب sha256 من النسخة والمقارنة؛ نقل إلى vault/originals؛ Read-only
    UC->>DB: source_files(status=new) + import_history
    UC-->>API: 202 + jobId (inspection)
    Note over UC,INS: Job: فحص الأمان (zip bomb, path traversal, encryption, strict) ←<br/>Manifest (أجزاء، أوراق، أنماط، دمج، CF، DV، جداول، أسماء…) ←<br/>تقييم المخاطر ← كشف الرأس ← استخراج السجلات بالتدفق ← إنشاء v0001
    INS->>DB: worksheets, worksheet_columns, records, workbook_manifests, workbook_versions(v0001)
    UI->>API: GET /jobs/{jobId} (polling)
```

### 7.2 تعديل خلية (من الشبكة)

```mermaid
sequenceDiagram
    autonumber
    participant G as Grid
    participant API
    participant OP as Operations
    participant DB
    G->>API: POST /operations {type: cell_set, items:[{recordUid, col, newValue}], baseRevision}
    API->>OP: build + preview (risk: rich text؟ shared formula؟ DV؟ protected sheet؟)
    alt عملية غير مدمرة وبلا مخاطر
        OP->>DB: معاملة واحدة: operations(applied) + operation_items(old/new) + records.current_values + audit_logs + workspace.revision++
        API-->>G: 200 {operation, revision}
    else تحتاج تأكيداً
        API-->>G: 200 {status: previewed, preview, confirmationToken}
        G->>API: POST /operations/{id}/approve {confirmationToken}
    end
    Note over DB: الملف لا يُكتب الآن — يُكتب عند Checkpoint/Commit (7.3)
```

### 7.3 Commit / Checkpoint (يشمل نقل سجل بين مصنفين — TEST G)

انظر §8.

### 7.4 التحقق والتنظيف والمطابقة

جميعها مهام (Jobs) تقرأ من Record Store، وتكتب نتائج (issues / proposals / candidates) إلى جداولها، **ولا تغير البيانات**. التطبيق الفعلي يتم فقط عبر Operations بعد موافقة المستخدم.

---

## 8. بروتوكول المعاملات متعددة الملفات (Commit Coordinator)

```mermaid
stateDiagram-v2
    [*] --> preparing: begin(operation_ids, files)
    preparing --> prepared: كل الملفات المرحلية كُتبت وتحققت
    preparing --> aborted: فشل كتابة/تحقق أي ملف
    prepared --> committed: معاملة SQLite واحدة (تحديث المؤشرات + الحالات + التدقيق)
    prepared --> aborted: فشل قبل نقطة الالتزام
    committed --> [*]
    aborted --> [*]: حذف الملفات المرحلية؛ المؤشرات القديمة كما هي
```

خطوات تفصيلية:

1. **Lock:** قفل كتابة على مستوى الـ Workspace (Single Writer).
2. **Snapshot inputs:** لكل ملف متأثر: `base = current_version`، و`items = pending operation_items` مرتبة.
3. **Preflight risk:** لكل ملف: Risk Assessment على العناصر (خلايا/هيكلية). أي `BLOCK` ⇒ إلغاء قبل الكتابة.
4. **Prepare (لكل ملف):** `staging/<tx_id>/<file_id>.xlsx.tmp` ← Patch Writer ← `fsync` ← إعادة فتح ← Manifest جديد ← **Diff مقابل المتوقع** (فقط الخلايا/الصفوف المستهدفة تغيرت؛ كل الهياكل الأخرى مطابقة) ← sha256.
5. **Journal:** `commit_transactions(state='prepared', staged_json)` + `fsync` للقاعدة (synchronous=FULL).
6. **Promote files:** `os.replace(staging → versions/<file_id>/v000N.xlsx)` (نفس القرص). الملفات الجديدة لا يشير إليها شيء بعد ⇒ آمن.
7. **Commit point:** معاملة SQLite واحدة: `workbook_versions` جديدة + `working_copies.current_version_id` لكل الملفات + `operations.status='committed'` + `audit_logs` + `commit_transactions.state='committed'`.
8. **Cleanup:** حذف `staging/<tx_id>`.

**Recovery عند الإقلاع:** لكل `commit_transactions` بحالة `preparing|prepared`: حذف ملفات staging وأي ملف version غير مُشار إليه، وسم المعاملة `aborted`، إبقاء العمليات المعلقة كما هي (يمكن إعادة المحاولة). ⇒ لا حالة جزئية ممكنة لأن نقطة الالتزام الوحيدة هي الخطوة 7.

**حقن الأعطال (للاختبار):** نقاط `FaultPoint` مسماة (`after_prepare_file_1`, `before_commit_point`, `after_promote`, …) تُفعّل في الاختبارات فقط (TEST G).

---

## 9. محرك الحفاظ على Excel (ملخص — التفاصيل في `EXCEL_PRESERVATION.md`)

```mermaid
flowchart LR
    IN["Base version (xlsx/xlsm)"] --> MAN1["Manifest قبل"]
    ITEMS["Operation items"] --> RISK{"Risk Assessment"}
    MAN1 --> RISK
    RISK -->|BLOCK| STOP["منع + شرح + بدائل"]
    RISK -->|OK / WARN مؤكد| PW["SurgicalPatchWriter<br/>(+ StructuralPatchWriter عند الحاجة)"]
    IN --> PW
    PW --> TMP["ملف مؤقت"]
    TMP --> MAN2["Manifest بعد"]
    MAN1 & MAN2 & ITEMS --> VERIFY{"Diff = المتوقع؟"}
    VERIFY -->|لا| DISCARD["حذف المؤقت + فشل العملية"]
    VERIFY -->|نعم| PROMOTE["ترقية (Commit/Export)"]
```

---

## 10. الشبكة (Grid) وبروتوكول البيانات

- AG Grid Community — **Infinite Row Model** (ADR-014): الشبكة تطلب كتل صفوف (`startRow`, `endRow`) ← `GET /worksheets/{id}/rows`.
- الترتيب/التصفية تُنفذ في الخادم وتنتج **View Snapshot** (جدول مؤقت `view_rows(view_id, position, record_uid)`) لضمان ترقيم ثابت أثناء التمرير حتى مع التعديلات.
- أعمدة كثيرة: Column virtualization في AG Grid؛ الخادم يعيد الأعمدة المطلوبة فقط عند تجاوز حد (مثلاً > 200 عمود).
- كل خلية تُرسل كـ `CellValue` مُرمّز بالنوع مع `raw` نصي (يمنع فقدان الدقة في JavaScript — `API_CONTRACTS.md §3`).
- التمييز البصري للقضايا: لون + أيقونة + نص بديل (`aria-label`) — ليس اللون وحده.
- `navigate(ref)`: الخادم يحول `A25` (أو Issue ID) إلى `{rowIndex في الـ view, colId}` ثم `ensureIndexVisible` + `setFocusedCell`.

---

## 11. بنية الواجهة (Frontend)

| الطبقة | المحتوى | الملكية |
|---|---|---|
| `app/` | Router، Providers (QueryClient، i18n، Theme، RuntimeBridge)، Layout RTL | — |
| `features/<feature>/` | صفحات ومكونات وhooks كل ميزة (15 صفحة) | — |
| `services/api/` | العميل المولّد من OpenAPI + معالجة الأخطاء + المصادقة | — |
| حالة الخادم | TanStack Query (كل بيانات API؛ مفاتيح موحدة؛ invalidation بعد العمليات) | Query |
| حالة الواجهة | Zustand (المساحة النشطة، التحديد الحالي في الشبكة، تفضيلات العرض، الثيم) | Zustand |
| حالة الشبكة | داخل AG Grid + `GridAdapter` | Grid |

قواعد:
- **لا معالجة لملفات Excel في المتصفح** (لا SheetJS ولا غيرها).
- كل زر مرتبط بإجراء حقيقي مع حالات تحميل/نجاح/خطأ؛ لا أزرار تزيينية (يُفحص في مراجعة الكود + E2E).
- الصفحات الـ 15 تُبنى تدريجياً في مراحلها؛ لا صفحات فارغة قبل وجود الخلفية الخاصة بها.

---

## 12. التخزين على القرص

```
data/                                   ← DG_DATA_DIR (Desktop: %LOCALAPPDATA%\DataGuardExcel\data)
├── database/
│   └── catalog.db
├── workspaces/
│   └── <workspace_id>/
│       ├── workspace.db
│       ├── vault/
│       │   ├── originals/<sha256>.<ext>        (read-only)
│       │   └── versions/<file_id>/v0001.xlsx … (immutable)
│       ├── manifests/<version_id>.json.gz
│       ├── staging/<tx_id>/                     (مؤقت؛ يُنظف عند الإقلاع)
│       └── exports-tmp/
├── backups/                            ← نسخ SQLite قبل الترحيل + نسخ احتياطية يدوية
├── logs/                               ← app-YYYYMMDD.jsonl (بدون قيم خلايا)
└── run/                                ← backend.pid, port (Web mode)
```

سياسة الاحتفاظ (قابلة للضبط): الإبقاء على كل الإصدارات المرتبطة بـ Checkpoint + آخر N=10 إصدارات لكل ملف؛ الحذف يتم بأمر صريح "تنظيف" مع معاينة الحجم.

---

## 13. الأمن (ملخص ADR-017)

| التهديد | الضبط |
|---|---|
| الوصول من الشبكة | ربط `127.0.0.1` فقط؛ اختبار يتحقق من عدم الاستماع على واجهات أخرى |
| موقع ويب خبيث يرسل طلبات للـ localhost (CSRF) | Origin allowlist + `SameSite=Strict` + Header CSRF مخصص + Bearer في Desktop |
| DNS Rebinding | Host header allowlist |
| ملفات خبيثة | فحص Zip (حجم غير مضغوط، نسبة ضغط، عدد الأجزاء، أسماء `..`)، XML بدون Entities/Network، كشف التشفير، عدم تنفيذ ماكرو، حد حجم ملف |
| Path traversal في الكتابة | Path Guard بجذور مسموحة + `resolve()` + رفض الروابط الرمزية الخارجة |
| تسرب بيانات في السجلات | سجلات التشغيل بدون قيم؛ القيم فقط في `audit_logs` داخل المساحة |
| اعتماد على الشبكة | CSP؛ فحص `dist`؛ pytest-socket؛ Playwright يمنع أي طلب غير `127.0.0.1` |

---

## 14. المراقبة والأخطاء

- كل طلب له `X-Request-Id`؛ الأخطاء بصيغة Problem Details مع `traceId`.
- سجلات JSON منظمة (structlog) بمستويات؛ تدوير يومي؛ لا قيم خلايا.
- استثناءات الـ Domain مُصنفة (`DomainError` ← `ValidationFailed`, `PreservationRiskBlocked`, `ConcurrencyConflict`, `StaleProposal`…) وتُحوَّل إلى رموز HTTP في طبقة API فقط.

---

## 15. التعارضات التقنية المكتشفة وقراراتها

| # | التعارض | المصدر | القرار |
|---|---|---|---|
| C-01 | "Use targeted workbook modifications" و "Do not rebuild unrelated workbook contents" vs. openpyxl يعيد كتابة الحزمة كاملة ويحذف x14 ويُسقط القيم المخزنة | Prompt §M11 + Spike | Patch Writer جراحي (ADR-007) |
| C-02 | "Move/Delete row" vs. openpyxl `delete_rows` لا يحدّث المراجع | Prompt §M9 + Spike | Reference Shifter مقيد + Gate (ADR-008) |
| C-03 | "Bundled Python as sidecar" + أوفلاين vs. WebView2 الافتراضي يحتاج إنترنت | Prompt §8 + Tauri docs | `offlineInstaller` (ADR-018) |
| C-04 | Node 20 في البيئة vs. Vitest 5 / jsdom 31 / react-router 8 / i18next 27 تحتاج ≥22 | Registry | Node 24 LTS (ADR-002) |
| C-05 | أحدث TypeScript 7 vs. typescript-eslint < 6.1 | Registry | TS 6.0.3 (ADR-024) |
| C-06 | openapi-typescript peer TS ^5 vs. TS 6 | Registry | @hey-api/openapi-ts (ADR-031) |
| C-07 | "Delete/Undo/Recovery" + "Never modify originals" vs. ذرية الملفات المتعددة | Prompt §M10 | Versions + Pointer Swap (ADR-005) |
| C-08 | Grid يحتاج Clipboard/Range selection/Context menu vs. هذه Enterprise في AG Grid | Package check | بناء داخلي محدود + منع enterprise (ADR-014) |
| C-09 | Pandas في الـ Stack vs. منع Pandas كوسيلة حفظ وخطر تحويل المعرفات لأرقام | Prompt §M11 | Pandas محصورة + أنواع صريحة (ADR-025) |
| C-10 | تقارير PDF (SRS FR-13) vs. صعوبة تشكيل العربية في مكتبات PDF بايثون | SRS | طباعة HTML (ADR-023) |
| C-11 | "Undo/Redo" في الشبكة vs. مصدر الحقيقة في الخادم | Prompt §M3 | التاريخ في الخادم فقط (ADR-030) |
| C-12 | التحرير الفوري vs. التكلفة العالية لكتابة الملف عند كل تعديل | Prompt §M3/M11 | Record Store + Commit عند Checkpoint (ADR-006) |
| C-13 | WebSocket للتقدم vs. عدم إمكان إرسال Headers مصادقة | Prompt §10 | Polling (ADR-015) |
| C-14 | تعديل خلية تعتمد عليها صيغ vs. عدم وجود محرك حساب | Spike | `fullCalcOnLoad` + وسم Stale (ADR-010) |
| C-15 | PyArabic ضمن الخيارات الطبيعية vs. GPL | Registry | تنفيذ داخلي (ADR-019) |
| C-16 | "Select export folder" (SRS FR-12) في وضع Web vs. المتصفح لا يسمح باختيار مسار | SRS | تنزيل أو مجلد تصدير مضبوط في الخادم |

---

## 16. هيكل المشروع النهائي

```
dataguard-excel/
├── apps/
│   ├── web/
│   │   ├── index.html
│   │   ├── package.json · vite.config.ts · tsconfig.json · eslint.config.js · components.json
│   │   ├── public/                      (أيقونات محلية فقط)
│   │   ├── src/
│   │   │   ├── app/                     (router, providers, layout, runtime-bridge)
│   │   │   ├── components/              (ui/ ← shadcn مولّد، common/)
│   │   │   ├── features/
│   │   │   │   ├── dashboard/  workspaces/  import/  inspector/  grid/ (adapter/)
│   │   │   │   ├── cleaning/  validation/  matching/  comparison/  duplicates/
│   │   │   │   ├── reconciliation/  operations/  audit/  reports/  settings/
│   │   │   ├── hooks/  services/ (api/, runtime/)  stores/  types/  styles/  i18n/ (ar.json, en.json)
│   │   └── tests/                       (vitest + RTL)
│   └── desktop/
│       └── src-tauri/
│           ├── Cargo.toml · tauri.conf.json · build.rs
│           ├── capabilities/default.json
│           ├── src/ (main.rs, backend.rs ← spawn/health/job-object, commands.rs)
│           └── resources/backend/       (ناتج PyInstaller onedir — لا يُحفظ في git)
├── backend/
│   ├── pyproject.toml · requirements.lock · .importlinter · alembic.ini
│   ├── app/
│   │   ├── main.py                      (create_app)
│   │   ├── api/ routes/ schemas/ middleware/ errors.py
│   │   ├── application/ services/ use_cases/
│   │   ├── domain/ entities/ interfaces/ rules/ (text/, validation/, matching/) value_objects/ errors.py
│   │   ├── infrastructure/
│   │   │   ├── excel/ (ooxml/, manifest/, risk/, writers/, csv/, xls/)
│   │   │   ├── database/ (models/, repositories/, uow.py, migrations/catalog/, migrations/workspace/)
│   │   │   ├── filesystem/ (vault.py, staging.py, atomic.py, path_guard.py)
│   │   │   └── matching/ (comparators.py, blocking.py)
│   │   ├── workers/ (job_runner.py, cancellation.py)
│   │   ├── security/ (tokens.py, host_origin.py, path_policy.py)
│   │   └── core/ (config.py, container.py, logging.py, fault_points.py)
│   └── tests/
│       ├── unit/  integration/  api/  integrity/ (A–J)  roundtrip/  performance/  offline/
│       └── fixtures/ (generators/, golden_excel/ ← ملفات محفوظة من Excel حقيقي)
├── shared/
│   └── contracts/ (openapi.json, ts/ ← مولّد)
├── e2e/ (Playwright: web + offline + a11y)
├── data/ (database/, workspaces/, backups/, logs/)   ← في .gitignore (عدا .gitkeep)
├── docs/
├── scripts/ (run_web.py, build_backend.ps1, build_desktop.ps1, gen_contracts.*, gen_fixtures.py, check_offline_dist.py)
├── spikes/phase0/                       (أدلة Phase 0 — ليست كود إنتاج)
├── .github/workflows/ (ci-linux.yml, build-windows.yml)
├── .nvmrc · .python-version · .editorconfig · .gitignore
└── README.md
```

تحسينات على الهيكل المقترح في الوثيقة (مع الحفاظ على الفصل): إضافة `api/middleware`، `infrastructure/excel/{ooxml,manifest,risk,writers}`، `tests/integrity`، `e2e/`، `spikes/`، `core/fault_points.py`.
