# DataGuard Excel — Implementation Roadmap

| البند | القيمة |
|---|---|
| الحالة | Phase 0 مكتملة توثيقياً؛ **Phase 1 منفذة محلياً — بانتظار تشغيل CI الفعلي على GitHub والتحقق على Windows** (`docs/reports/PHASE1_REPORT.md`) |
| قاعدة الانتقال | لا انتقال لمرحلة تالية مع اختبارات حرجة فاشلة في المرحلة الحالية (Prompt §12) |
| تعريف الإنجاز | Prompt §15 — منطق + واجهة متصلة + API متحقق + أخطاء + اختبارات + توثيق + تحقق يدوي |

> لا تحتوي هذه الخارطة تقديرات زمنية بالأيام لأن حجم الفريق والجهاز المرجعي غير محددين بعد؛ تُضاف بعد الاعتماد.

---

## نظرة عامة على الاعتماديات

```mermaid
flowchart LR
    P0["P0 Foundation ✔ (docs)"] --> P1["P1 Repo & Env"]
    P1 --> P2["P2 Runtime & DB"]
    P2 --> P3["P3 Import & Inspector"]
    P3 --> P4["P4 Grid Viewer/Editor"]
    P3 --> P5["P5 Cleaning & Validation"]
    P4 --> P5
    P5 --> P6["P6 Matching"]
    P6 --> P7["P7 Duplicates & Comparison"]
    P7 --> P8["P8 Reconciliation & Operations"]
    P8 --> P9["P9 Transactions & Recovery"]
    P9 --> P10["P10 Preservation & Export"]
    P10 --> P11["P11 Dashboard & Reports"]
    P11 --> P12["P12 Tauri Desktop"]
    P12 --> P13["P13 QA & Release"]
    P3 -. "Spike مبكر: EV-01/02 على Excel" .-> P10
    P2 -. "Commit Coordinator الأساسي" .-> P9
```

> **تعديل مقترح على ترتيب الوثيقة:** أجزاء من Preservation (Surgical writer لتعديل الخلايا + التحقق بعد الكتابة) وأجزاء من Transactions (Versions + Commit ذري) **تُبنى مبكراً** في P3/P4 لأن تعديل الخلية (P4) لا يكتمل حسب تعريف الإنجاز بدون حفظ آمن. P9 و P10 يكملان العمليات الهيكلية، Checkpoints، Recovery الكامل، والتصدير.

---

## Phase 0 — Engineering Foundation ✔ (هذه المرحلة)

**المخرجات:** `docs/SRS.md`, `ARCHITECTURE.md`, `DATABASE.md`, `API_CONTRACTS.md`, `EXCEL_PRESERVATION.md`, `TESTING_STRATEGY.md`, `IMPLEMENTATION_ROADMAP.md`, `TECHNICAL_DECISIONS.md`, `PHASE0_REPORT.md` + `spikes/phase0/`.

**قائمة اعتماد الخروج (تتطلب قرار صاحب المشروع):**
- [ ] اعتماد القرارات ADR-001…031 (أو تعديلها).
- [ ] الإجابة على الأسئلة المفتوحة في `SRS.md §10` (Q-01…Q-12).
- [ ] تحديد الجهاز المرجعي للأداء.
- [ ] الالتزام بتوفير Golden fixtures من Excel + جهاز Windows مع Excel 365 للتحقق اليدوي.
- [ ] اعتماد بيئة التطوير (Node 24 LTS، Python 3.13، Rust stable، Windows للبناء).
- [ ] توضيح البند رقم 4 الفارغ في طلب Phase 0.

---

## Phase 1 — Repository & Environment Setup

| | |
|---|---|
| الهدف | مستودع قابل للبناء والاختبار بأدوات مثبتة الإصدارات، دون ميزات أعمال |
| المهام | هيكل المجلدات (`ARCHITECTURE.md §16`)؛ `pyproject.toml` + lockfile (uv أو pip-tools)؛ `package.json` (npm workspaces) + lockfile؛ Node 24 + `.nvmrc`؛ Python 3.13 + `.python-version`؛ ruff/mypy/eslint/prettier/tsc؛ import-linter بعقود الطبقات؛ قاعدة منع `ag-grid-enterprise` و `to_excel`؛ Vite + React + TS 6 + Tailwind 4 + shadcn (RTL) + خط عربي محلي؛ صفحة Shell RTL واحدة **تعرض نتيجة `/system/health` الحقيقية** فقط؛ FastAPI `create_app` + `/system/health` + `/system/info`؛ CI Linux (lint، type، unit، import-linter، offline dist check)؛ فحص تراخيص آلي للاعتماديات (pip-licenses / license-checker) |
| التحقق المطلوب | `@hey-api/openapi-ts` مع TS 6؛ توافق `@vitejs/plugin-react 6` مع Vite 8؛ shadcn RTL مع Tailwind 4؛ FTS5 في Python الخاص بـ Windows |
| معايير الخروج | CI أخضر؛ `npm run build` ينتج dist بلا URL خارجي؛ `pytest` يعمل بـ `--disable-socket`؛ import-linter يفشل عمداً على مخالفة اختبارية؛ تقرير التراخيص بلا GPL/AGPL/تجاري في اعتماديات التشغيل |

## Phase 2 — Local Runtime & Database

| | |
|---|---|
| الهدف | تشغيل Web محلي آمن + قواعد البيانات + الترحيلات + Job Runner |
| المهام | `scripts/run_web.py` (منفذ حر، OTP، فتح المتصفح، PID، إيقاف)؛ Middleware: Host/Origin/Token/CSRF/Problem Details/Request-Id؛ CSP؛ catalog.db + workspace.db + Alembic (بيئتان) + اختبارات الترحيل؛ PRAGMAs + Single Writer؛ Unit of Work؛ Repositories أساسية؛ Job Runner + polling API + interrupted recovery؛ Workspaces CRUD + صفحة Workspace Manager متصلة؛ audit_logs مع Triggers وسلسلة Hash؛ Vault + Path Guard + atomic write utils؛ structlog بلا قيم |
| معايير الخروج | اختبارات أمن API (Host خاطئ، Origin خاطئ، بلا Token، بلا CSRF ⇒ رفض)؛ الخادم لا يستمع إلا على 127.0.0.1 (اختبار)؛ ترحيل up/down؛ O (audit append-only)؛ Q جزئي (مهام منقطعة) |

## Phase 3 — Excel Import & Workbook Inspector

| | |
|---|---|
| الهدف | استيراد آمن + Manifest + تقييم مخاطر + Record Store + أول حفظ جراحي متحقق |
| المهام | فحوص أمان الحاوية؛ رفع multipart + import-paths؛ كشف التكرار بالـ Hash؛ استبدال/إزالة بتأكيد؛ Package inventory؛ Structural manifest؛ Risk assessment (§4 من EXCEL_PRESERVATION)؛ iterparse streaming → records؛ كشف الرأس + تأكيد؛ CSV (ترميز/فاصل) ؛ XLS adapter (قراءة فقط)؛ XLSM (كشف VBA)؛ `SurgicalPatchWriter` (خلايا) + Post-write verification + Versions (v0001) + Commit بسيط لملف واحد؛ صفحات File Import و Workbook Inspector متصلة؛ مولد Fixtures؛ **Spike تحقق Excel (EV-01, EV-02)** |
| معايير الخروج | A، B، C، H (لتعديل خلايا)، I، R؛ malicious/corrupt fixtures مرفوضة برسائل صحيحة؛ أول قياس أداء استيراد على الجهاز المرجعي (10k/100k/500k)؛ EV-01/02 موثقان |

## Phase 4 — Spreadsheet Viewer & Editor

| | |
|---|---|
| الهدف | شبكة احترافية RTL على بيانات كبيرة مع تحرير حقيقي |
| المهام | Spike AG Grid (RTL + Infinite + تحرير + 500k) — احتياطي react-data-grid إن فشل؛ `GridAdapter`؛ `rows` API + View Snapshots + ترتيب/تصفية في الخادم؛ بحث (FTS5)؛ الانتقال لعنوان؛ عرض الأصلي/الحالي؛ عرض الصيغة + stale؛ تحرير خلية ⇒ Operation؛ Undo/Redo (الخادم)؛ قائمة سياق داخلية؛ نسخ خلية؛ لوحة تفاصيل الخلية؛ تثبيت الرأس؛ لوحة المفاتيح؛ زر Commit/Checkpoint |
| معايير الخروج | E2E تحرير ← Commit ← إعادة فتح؛ أداء التمرير على 500k (DOM ثابت)؛ F (حذف غير متاح بعد ⇒ F لتراجع تعديل خلية)؛ N؛ axe بلا مخالفات حرجة؛ J (Playwright) يبدأ |

## Phase 5 — Cleaning & Validation Engines

| | |
|---|---|
| المهام | قواعد التطبيع (ADR-019) مع إعدادات افتراضية آمنة؛ كشف المحارف غير المرئية؛ تشغيلات المعاينة؛ اقتراحات + قرارات + تطبيق كـ Operation؛ Stale detection؛ قواعد التحقق الـ 16؛ اكتمال الأسماء مع البادئات المركبة؛ القضايا + التنقل بينها في الشبكة؛ ربط الأعمدة بالحقول الموحدة؛ صفحات Data Cleaning و Data Validation |
| معايير الخروج | Hypothesis (§3)؛ M؛ معايير قبول SRS: الخلايا الفارغة، الأسماء الناقصة، المسافات، توحيد الألف، الانتقال للمشكلة |

## Phase 6 — Configurable Matching Engine

| | |
|---|---|
| المهام | الملفات الشخصية + القواعد + اللقطات؛ المقارنات (RapidFuzz)؛ Blocking + حدود الكتل؛ نموذج الدرجة (ADR-020)؛ الشرح لكل حقل؛ التصنيفات؛ one-to-many/many-to-one؛ اقتراح ربط الأعمدة؛ صفحة Matching Configuration؛ مجموعة أزواج معلمة (labeled) لقياس الدقة/الاسترجاع |
| معايير الخروج | خصائص Hypothesis للدرجات؛ K، L؛ دقة/استرجاع موثقة على البيانات المعلمة؛ قياس أداء 100k×100k مع Blocking |

## Phase 7 — Duplicate Detection & Comparison

| | |
|---|---|
| المهام | تكرار داخل/بين الملفات (تام/جزئي/تقريبي/بالمعرف)؛ Union-Find + التماسك؛ صفحات Duplicate Groups و Comparison Workspace (جنباً إلى جنب مع تلوين الفروقات على مستوى الخلية + أيقونات)؛ قرارات غير مدمرة (keep both/ignore/split) |
| معايير الخروج | L؛ اكتشاف التكرارات التامة والتقريبية على fixtures؛ عرض الفروقات على مستوى الخلية (E2E) |

## Phase 8 — Reconciliation & Data Operations

| | |
|---|---|
| المهام | جلسات التسوية والتصنيفات؛ اختيار السجل المرجعي ومصدر كل حقل؛ المعاينة؛ العمليات: fill_empty، merge_records، row_delete/restore، row_move/copy/transfer، set_reference؛ `StructuralPatchWriter` + `ReferenceShifter` + Gate؛ دورة confirmationToken؛ صفحة Reconciliation و Operation Review |
| معايير الخروج | D، E، F (حذف/استعادة)، EV-04، EV-06؛ رفض الدمج غير المحسوم؛ رفض العمليات الهيكلية على أوراق بخصائص ⛔ مع شرح |

## Phase 9 — Transactions & Recovery

| | |
|---|---|
| المهام | Commit Coordinator متعدد الملفات + Fault points؛ Checkpoints (يدوية/تلقائية)؛ استعادة Checkpoint؛ استعادة الأصل؛ Undo/Redo بعد Commit (تعويضي)؛ Recovery عند الإقلاع؛ سياسة الاحتفاظ والتنظيف |
| معايير الخروج | **G** (كل نقاط الحقن + قتل العملية)، Q، F بعد Commit |

## Phase 10 — Preservation & Export

| | |
|---|---|
| المهام | إكمال مصفوفة §4 باختبارات؛ calcChain؛ shared formulas؛ XLSM؛ التصدير (مصحح/منفصل/موحد) بكتابة ذرية + تحقق؛ تقارير XLSX (XlsxWriter) و CSV؛ صفحة التصدير؛ Golden fixtures round-trip |
| معايير الخروج | H، I، P؛ EV-03، EV-05؛ **تقرير التحقق من الحفاظ على Excel** (Deliverable 13) |

## Phase 11 — Dashboard & Reporting

| | |
|---|---|
| المهام | مؤشرات لوحة التحكم (تعريف رسمي لكل مؤشر)؛ الفلاتر؛ تقارير التحقق/التكرار/التنظيف/المطابقة/التدقيق؛ عرض HTML قابل للطباعة PDF؛ صفحات Dashboard و Reports و Audit History؛ تصدير سجل التدقيق؛ التحقق من السلسلة |
| معايير الخروج | Unit لكل مؤشر مقابل بيانات معروفة؛ E2E التقارير؛ طباعة PDF عربية صحيحة (تحقق يدوي) |

## Phase 12 — Tauri Desktop Packaging

| | |
|---|---|
| المتطلبات | جهاز/Runner Windows، Rust stable + MSVC، WebView2، PyInstaller |
| المهام | `src-tauri` + Capabilities مقيدة؛ backend spawn + health + Job Object + shutdown؛ single-instance؛ Dialogs أصلية + import-paths؛ PyInstaller onedir (قياس الإقلاع مقارنة بـ onefile)؛ NSIS + `offlineInstaller`؛ مسار البيانات `%LOCALAPPDATA%`؛ التثبيت والإزالة (مع خيار الإبقاء على البيانات)؛ توقيع الكود (اختياري — يحتاج شهادة) |
| معايير الخروج | Smoke: تثبيت ← تشغيل ← استيراد ← تعديل ← تصدير ← إغلاق (الخادم ينتهي) ← قتل التطبيق قسرياً (الخادم ينتهي) ← إزالة؛ J على Desktop بلا شبكة؛ لا منافذ خارج loopback |

## Phase 13 — Full QA & Release

| | |
|---|---|
| المهام | تشغيل كل المجموعات؛ اختبار انحدار أداء؛ تحقق يدوي على Excel لكل Golden fixtures؛ دليل المستخدم العربي؛ تعليمات التثبيت؛ وثيقة القيود المعروفة؛ تقرير التشغيل دون اتصال؛ تقرير الحفاظ على Excel؛ قائمة التراخيص الخارجية (THIRD_PARTY_NOTICES)؛ Artifacts الإنتاج |
| معايير الخروج | كل اختبارات A–R خضراء؛ معايير قبول SRS §6 كلها مُتحقق منها ومُوثقة؛ لا عيوب حرجة مفتوحة |

---

## المخاطر على مستوى الخارطة

| # | الخطر | الأثر | التخفيف |
|---|---|---|---|
| RM-01 | عدم توفر Excel/Windows للتحقق اليدوي | لا يمكن إعلان الحفاظ على الخصائص | التزام مسبق من صاحب المشروع (شرط خروج P0) |
| RM-02 | ReferenceShifter أعقد من المتوقع | تأخر P8 | نطاق V1 محدود + Gate؛ Append-only للنقل |
| RM-03 | فشل AG Grid Community في متطلب حرج (RTL/تحرير) | إعادة عمل P4 | `GridAdapter` + احتياطي مُقيّم مبكراً |
| RM-04 | أداء 500k سجل في SQLite/JSON | تجربة بطيئة | قياس في P3 قبل البناء فوقه؛ بدائل: تخزين عمودي/ضغط |
| RM-05 | بيئة البناء Windows غير متاحة حتى P12 | اكتشاف متأخر لمشكلات التجميع | CI Windows مبكراً من P1 (بناء backend فقط) |
