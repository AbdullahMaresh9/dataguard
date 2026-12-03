# DataGuard Excel — Technical Decisions (ADR Log)

| البند | القيمة |
|---|---|
| المرحلة | Phase 0 — Engineering Foundation |
| الحالة | **مقترح — بانتظار الاعتماد** (Proposed, pending approval) |
| تاريخ التحقق من الإصدارات | 2026-12-01 (من سجلات PyPI وnpm وcrates.io مباشرةً) |
| المراجع | `uploads/SRS.txt` (SRS v1.0) — `uploads/DataGuard Excel MASTER ENGINEERING BUILD PROMPT.txt` |

> **قاعدة التوثيق:** كل قرار يُصنَّف بمستوى الدليل:
> - **[V-SPIKE]** تم التحقق منه بتجربة فعلية في Phase 0 (`spikes/phase0/out/spike_results.txt`).
> - **[V-REG]** تم التحقق منه من بيانات السجل الرسمي (PyPI / npm / crates.io) أو من الحزمة نفسها.
> - **[V-RUN]** تم التحقق منه بتشغيل فعلي داخل المشروع في Phase 1 (اختبار أو أداة، في بيئة Linux للتطوير).
> - **[V-DOC]** مستند إلى الوثائق الرسمية للمكتبة (تمت قراءتها في Phase 0).
> - **[ASSUMED]** افتراض هندسي لم يُختبر بعد ويجب التحقق منه في المرحلة المذكورة.

---

## فهرس القرارات

| ADR | العنوان | الحالة | الدليل |
|---|---|---|---|
| 001 | Modular Monolith + Layered/Clean Architecture مع فرض حدود الطبقات آلياً | Proposed | — |
| 002 | بيئة التشغيل: Python 3.13.x و Node.js 24 LTS | Proposed | V-REG |
| 003 | التخزين: `catalog.db` + قاعدة SQLite مستقلة لكل Workspace | Proposed | — |
| 004 | خزنة الأصول غير القابلة للتعديل (Immutable Original Vault) | Proposed | V-SPIKE (جزئي) |
| 005 | نسخ عمل بإصدارات + Commit ذري عبر تبديل المؤشرات (Pointer Swap) | **Amended → 037** | — |
| 006 | Record Store داخل SQLite كنموذج التحرير، مع Record UID ثابت | Proposed | — |
| 007 | **Surgical OOXML Patch Writer** كمسار الحفظ الأساسي — منع حفظ مصنفات المستخدم عبر openpyxl | Proposed | **V-SPIKE** |
| 008 | ~~العمليات الهيكلية (حذف/نقل صف) عبر Reference Shifter~~ | **Superseded → 036** | V-SPIKE |
| 009 | الاستيراد المتدفق (Streaming) عبر lxml iterparse ومنع التحميل الكامل للملفات الكبيرة | Proposed | **V-SPIKE** |
| 010 | سياسة الصيغ: حفظ التعبيرات، لا إعادة حساب، علامة `fullCalcOnLoad`، تمييز القيم المخزنة القديمة | Proposed | **V-SPIKE** |
| 011 | كتابة النصوص المعدلة كـ `inlineStr` | Proposed (مشروط) | V-SPIKE + ASSUMED |
| 012 | XLS قراءة فقط، XLSM عبر Patch Writer دون لمس VBA، XLSB/ODS/Strict خارج النطاق | Proposed | V-REG |
| 013 | CSV: ترقيع على مستوى الأسطر يحافظ على البايتات الأصلية | Proposed | ASSUMED |
| 014 | الشبكة: AG Grid Community (Infinite Row Model) خلف `GridAdapter` | Proposed | **V-REG** (فحص الحزمة) |
| 015 | المهام الطويلة: Job Runner داخلي + Polling | Proposed | — |
| 016 | عقود API: REST `/api/v1` + Problem Details + توليد الأنواع من OpenAPI | Proposed | V-REG |
| 017 | الأمن المحلي: Loopback، فحص Host/Origin، Token لكل تشغيل، CSP | Proposed (**Amended → 035**) | — |
| 018 | ~~Desktop: Tauri 2 + PyInstaller onedir + Job Object + WebView2~~ | **Superseded → 035** | V-DOC + V-REG |
| 019 | التطبيع العربي: تنفيذ داخلي (رفض PyArabic لأن ترخيصها GPL) | Proposed | V-REG |
| 020 | نموذج حساب درجة المطابقة (Coverage-aware Weighted Score) | Proposed | — |
| 021 | تجميع التكرارات: أزواج + مكونات مترابطة مع فحص التماسك، دون دمج تلقائي | Proposed | — |
| 022 | سجل التدقيق Append-only بسلسلة Hash، منفصل عن سجلات التشغيل | Proposed | — |
| 023 | ~~التقارير: XlsxWriter، CSV، PDF عبر طباعة HTML~~ | **Superseded → 038** | V-REG |
| 024 | TypeScript 6.0.x بدلاً من 7.x | Proposed | **V-REG** |
| 025 | Pandas 3.x محصورة في التحليل، لا تُستخدم لكتابة المصنفات | Proposed | V-REG |
| 026 | Alembic ببيئتي ترحيل (catalog/workspace) و batch mode | Proposed | — |
| 027 | i18n: i18next، العربية افتراضياً، رسائل الخادم بمفاتيح | Proposed | V-REG |
| 028 | الخطوط محلية عبر Fontsource (OFL-1.1) | Proposed | V-REG |
| 029 | أداة تجميع Python: PyInstaller (رفض Nuitka حسب بيانات الترخيص الحالية) | Proposed | V-REG |
| 030 | نموذج Undo/Redo: تاريخ خطي على مستوى العملية + عمليات تعويضية بعد الـ Commit | Proposed (**Amended → 037**) | — |
| 031 | توليد عميل API بـ `@hey-api/openapi-ts` بدلاً من `openapi-typescript` | Proposed | **V-REG** |
| 032 | بوابة التراخيص الآلية لاعتماديات التشغيل | Proposed | V-RUN |
| 033 | تعديلات سلسلة الأدوات المكتشفة في Phase 1 (ESLint 10، httpx2، رفض `cn`…) | Proposed | V-RUN |
| 034 | تعطيل القياس عن بُعد المدمج في FastAPI | Proposed | V-RUN |
| 035 | **Web فقط دون إنترنت** + توزيع كمجلد PyInstaller مع `DataGuardExcel.exe` يفتح المتصفح | **Accepted** (قرار المالك) | — |
| 036 | **لا عمليات هيكلية** في V1 (حذف/نقل/نسخ/إدراج صفوف) | **Accepted** (قرار المالك) | — |
| 037 | معاملات مبسطة: حفظ ملف واحد، لا Checkpoints ولا نسخ احتياطي، الأصل + الإصدار الحالي فقط | **Accepted** (قرار المالك) | — |
| 038 | **لا تقارير ولا لوحة مؤشرات** في V1 | **Accepted** (قرار المالك) | — |

---

## ADR-001 — Modular Monolith + Layered Architecture

**السياق:** الوثيقة تشترط Modular Monolith بأربع طبقات، وأن لا يعتمد الـ Domain على FastAPI/React/OpenPyXL/SQLite.

**القرار:**
- Backend واحد (عملية واحدة) مقسّم إلى وحدات أعمال (Bounded Modules): `workspace`, `inspection`, `grid`, `cleaning`, `validation`, `matching`, `duplicates`, `reconciliation`, `operations`, `transactions`, `preservation`, `export`, `reporting`, `audit`.
- الطبقات: `api` → `application` → `domain` ← `infrastructure` (الـ Infrastructure تنفذ واجهات Ports المعرّفة في الـ Domain).
- **فرض الحدود آلياً** باستخدام `import-linter` (BSD-2-Clause) بعقود من نوع *layers* و *forbidden*: يمنع `app.domain` من استيراد `fastapi`, `sqlalchemy`, `openpyxl`, `lxml`, `pandas`, `app.infrastructure`, `app.api`. يُشغَّل في CI كاختبار فاشل عند المخالفة.
- حقن الاعتماديات: Composition Root واحد في `app/core/container.py` (حقن يدوي عبر Factories + `Depends` في طبقة API فقط). لا مكتبة DI خارجية في V1.

**البدائل المرفوضة:** Microservices (تعقيد تشغيلي بلا فائدة محلياً)؛ Monolith بلا حدود (يخالف الاشتراط ويضعف الاختبار).

---

## ADR-002 — بيئة التشغيل: Python 3.13.x و Node.js 24 LTS

**الأدلة [V-REG]:**
- جميع حزم Backend المختارة تشترط `requires_python >= 3.11` (fastapi 0.165.0، SQLAlchemy 2.1.9، pandas 3.1.2، RapidFuzz 3.14.6، uvicorn 0.55.0…).
- تتوفر عجلات `cp313-win_amd64` لكل الحزم ذات الامتدادات الأصلية: rapidfuzz، lxml، pydantic-core، orjson، python-calamine، pandas، numpy، greenlet، SQLAlchemy (تم الفحص من PyPI).
- PyInstaller 6.22.3 يدعم `>=3.8,<3.16`.
- **تعارض مكتشف:** بيئة Phase 0 تحتوي **Node v20.20.2**، بينما: `vitest 5.1.2` يتطلب `^22.12 || ^24 || >=26`، `jsdom 31` يتطلب `^22.22.2 || ^24.15 || >=26`، `react-router 8.5.3` و `i18next 27` يتطلبان `>=22`. أما `vite 8.4.0` فيقبل `^20.19 || >=22.12`.

**القرار:** Python **3.13.x** (64-bit) للخادم، و **Node.js 24 LTS** لأدوات البناء والاختبار فقط (Node لا يُشحن مع التطبيق). يُثبَّت الإصدار عبر `.python-version` و `.nvmrc` و `engines` في `package.json`.

**ملاحظة:** Python free-threaded (3.13t) غير مستخدم — لا توجد عجلات `cp313t` لمعظم الحزم [V-REG].

---

## ADR-003 — التخزين: catalog.db + قاعدة لكل Workspace

**القرار:**
- `data/database/catalog.db`: سجل مساحات العمل، إعدادات التطبيق، قوالب الملفات الشخصية العامة.
- `data/workspaces/<workspace_id>/workspace.db`: كل كيانات المساحة (الملفات، الأوراق، السجلات، القضايا، الملفات الشخصية، العمليات، التدقيق، التصدير…).
- إعدادات SQLite: `journal_mode=WAL`، `foreign_keys=ON` لكل اتصال، `synchronous=FULL`، `busy_timeout=5000`.
- مبدأ **Single Writer**: كل الكتابات تمر عبر قائمة كتابة متسلسلة (Write Queue) لكل Workspace لتجنب `database is locked`.
- لا تُخزَّن ملفات المصنفات داخل SQLite (اشتراط صريح)؛ تُخزَّن كملفات مع SHA-256 في القاعدة.

**المبررات:** عزل كامل لكل مساحة (حذف/نقل المجلد)، سلامة المراجع (FK) داخل المساحة، تقليل حجم القاعدة الواحدة، تفادي قيود FK عبر قواعد `ATTACH`.

**المقايضة:** لا توجد مفاتيح أجنبية بين `catalog.db` و `workspace.db` — تُفحص الاتساقية برمجياً عند الفتح.

---

## ADR-004 — خزنة الأصول غير القابلة للتعديل

**القرار:**
- عند الاستيراد يُنسخ الملف (Streaming copy) إلى `data/workspaces/<id>/vault/originals/<sha256>.<ext>`، ويُحسب SHA-256 أثناء النسخ، ثم يُعاد حسابه من النسخة ويُقارن (Copy verification).
- تُضبط النسخة كـ Read-only على مستوى نظام الملفات.
- **الملف الأصلي في موقع المستخدم لا يُفتح أبداً للكتابة** (يُفتح بوضع `rb` فقط). يُسجل الـ Hash الأصلي ويُعاد فحصه في اختبار TEST A.
- الملفات المتطابقة (نفس Hash) داخل المساحة تُكتشف وتُعرض للمستخدم (FR-01).

**الدليل [V-SPIKE جزئي]:** تجربة الترقيع أثبتت أن Hash الملف المصدر بقي ثابتاً بعد إنتاج نسخة معدلة (`source hash unchanged`).

---

## ADR-005 — نسخ عمل بإصدارات + Commit ذري عبر تبديل المؤشرات

> **⚠️ مُعدَّل بـ ADR-037 (تبسيط النطاق، SCOPE_V1):** كل حفظ يخص **ملفاً واحداً**؛ لا معاملات متعددة الملفات ولا Checkpoints؛ يُحتفظ بالأصل + الإصدار الحالي فقط. آلية تبديل المؤشر نفسها باقية لأنها تضمن عدم فساد الملف عند الانقطاع.

**المشكلة:** المعاملات متعددة الملفات (TEST G) لا يمكن جعلها ذرية عبر استبدال ملفات في مكانها (لا توجد ذرية عبر عدة `rename`).

**القرار:**
- كل ملف مصدر له **Working Copy** عبارة عن سلسلة **إصدارات غير قابلة للتعديل** `vault/versions/<file_id>/v000N.xlsx`.
- جدول `working_copies` يحتوي `current_version_id` (مؤشر).
- بروتوكول الـ Commit (يُفصَّل في `ARCHITECTURE.md §8`):
  1. **Prepare:** توليد كل ملف جديد في `staging/`، ثم التحقق منه (إعادة القراءة + مقارنة Manifest + فحص الفروقات المتوقعة).
  2. **Journal:** تسجيل `commit_transactions(state='prepared')` مع قائمة الملفات المرحلية.
  3. **Commit:** نقل الملفات المرحلية إلى `versions/` (rename داخل نفس القرص)، ثم **معاملة SQLite واحدة** تحدّث مؤشرات كل الملفات + حالة العملية + سجل التدقيق.
  4. **Recovery:** عند الإقلاع، أي معاملة بحالة `prepared`/`preparing` تُلغى وتُحذف ملفاتها المرحلية؛ المؤشرات القديمة تبقى صالحة.
- النتيجة: الملفان إما يتقدمان معاً أو لا يتقدم أي منهما — لأن نقطة الالتزام الوحيدة هي معاملة SQLite.

---

## ADR-006 — Record Store داخل SQLite + Record UID ثابت

**القرار:**
- عند الاستيراد تُستخرج بيانات كل ورقة إلى جدول `records` (صف لكل سجل) مع:
  - `uid` (ULID) ثابت طوال عمر السجل،
  - `origin_row` (رقم الصف في الأصل — لا يتغير)،
  - `current_row` (رقم الصف في نسخة العمل الحالية — ثابت في V1 لعدم وجود عمليات هيكلية، ADR-036)،
  - `original_values` و `current_values` (JSON مُرمّز بأنواع، انظر `API_CONTRACTS.md §3`).
- الشبكة والتحقق والمطابقة تقرأ من الـ Record Store وليس من ملف Excel مباشرة.
- ملف Excel يُحدَّث فقط عند **الحفظ (Commit)** عبر Preservation Engine (ADR-007) بتطبيق عناصر العمليات المعلقة.

**المبررات:** أداء الشبكة (صفحات من SQLite)، تتبع دقيق (old/new لكل خلية)، Undo سريع قبل الحفظ، تحديد موقع أي قضية بثبات.

---

## ADR-007 — Surgical OOXML Patch Writer كمسار الحفظ الأساسي

**الدليل [V-SPIKE] — تجربة `roundtrip_openpyxl.py` (openpyxl 3.1.5) على ملف اختبار غني بالخصائص، تحميل ثم حفظ بلا أي تعديل:**
- تم حذف امتدادات `x14` بالكامل: **25 → 0** (Data Bar 2010، Sparklines **4 → 0**) مع تحذيرات صريحة من openpyxl: *"Conditional Formatting extension is not supported and will be removed"*، *"Sparkline Group extension is not supported and will be removed"*.
- **القيم المخزنة للصيغ اختفت**: `F2` cached value بعد الحفظ = `None` (الصيغة نفسها بقيت `=D2*2`).
- أُعيد كتابة **21 جزءاً من أصل 23** (فقط جزءان بقيا متطابقين بايتياً)، وتمت إعادة هيكلة التعليقات وحذف `sharedStrings.xml` وتحويل النصوص إلى inline.

**الدليل [V-SPIKE] — تجربة `surgical_patch.py`:** تعديل خليتين (نص + رقم منسق) مع نسخ كل الأجزاء الأخرى كما هي:
- تغيّر **جزء واحد فقط** (`xl/worksheets/sheet1.xml`) من 23، والباقي متطابق بايتياً.
- داخل الجزء المعدل: الخلايا المختلفة هي **فقط** `B3` و `D3`؛ كل العناصر خارج `sheetData` متطابقة.
- فهرس النمط محفوظ (`D3: s=3 → s=3`) وتنسيق الرقم `#,##0.00` محفوظ؛ الصيغ بقيت صيغاً.
- الملف الناتج يُفتح بـ openpyxl بنجاح. **لم يتم التحقق من فتحه في Microsoft Excel** (غير متاح في البيئة).

**القرار:**
- **لا يُستخدم openpyxl لحفظ مصنفات المستخدم** (XLSX/XLSM) في أي مسار افتراضي.
- مسار الحفظ الأساسي `SurgicalPatchWriter` (lxml): يعيد كتابة أجزاء الـ Worksheet المتأثرة فقط (وعند الحاجة `workbook.xml` لعلامة `calcPr`، و `[Content_Types].xml`/العلاقات عند حذف `calcChain.xml`)، وينسخ كل ما عداها بايت-ببايت بنفس ترتيب ونوع الضغط.
- openpyxl يُستخدم في: (1) فحص مساعد/تحقق متقاطع للقراءة، (2) اختبارات المقارنة. لا يكتب في التطبيق إلا في حالة واحدة: تحويل ملف XLS (قراءة فقط) إلى XLSX جديد بالقيم فقط بوضع `write_only` (`EXCEL_PRESERVATION.md §7.4`)؛ لا تقارير ولا مصنفات أخرى (ADR-038).
- كل كتابة يتبعها **Post-write Verification** (ADR-010 و `EXCEL_PRESERVATION.md §6`).

**المخاطر:** (R-01) يجب إثبات قبول Excel للملفات المرقعة دون "Repair" عبر اختبار يدوي على Excel 365/Windows في Phase 3 و Phase 8.

---

## ADR-008 — العمليات الهيكلية عبر Reference Shifter مقيَّد

> **⚠️ مُلغى بـ ADR-036 (SCOPE_V1 — S-5):** لا عمليات هيكلية في V1، فلا يُبنى `StructuralPatchWriter` ولا `ReferenceShifter`. يبقى دليل الـ Spike أدناه سبباً موثقاً لخطورة هذه العمليات إن طُلبت مستقبلاً.

**الدليل [V-SPIKE] — تجربة `structural_ops_openpyxl.py`:** بعد `delete_rows(2)` في openpyxl:
- الصيغة `=SUM(A1:A6)` بقيت كما هي (المتوقع `=SUM(A1:A5)`)، و `=A5*2` لم تُزح.
- النطاقات المدمجة، Data Validation، Conditional Formatting، و Defined Names **لم تُحدَّث** (`D5:E5`، `F5:F6`، `G5:G6`، `Sheet!$A$5`).
- النتيجة: استخدام `insert_rows/delete_rows` في openpyxl **يُفسد المراجع بصمت** ← مرفوض.

**القرار:**
- تنفيذ `StructuralPatchWriter` + `ReferenceShifter` داخلي يعمل على XML ويزيح: الصفوف (`<row r>` و `<c r>`)، `dimension`، `mergeCells`، `conditionalFormatting@sqref`، `dataValidation@sqref`، `autoFilter@ref`، `hyperlinks`، مراجع `tables/*.xml`، `definedNames`، الصيغ في **كل الأوراق** (باستخدام Tokenizer للصيغ — `openpyxl.formula.tokenizer` كأداة تحليل فقط، أو Tokenizer داخلي)، و Shared Formulas.
- **Gate إلزامي:** تُمنع العملية الهيكلية إذا احتوت الورقة/المصنف على عناصر خارج قائمة الإزاحة المدعومة والمختبرة (مثل: Drawings مرتبطة بخلايا في النطاق المزاح، تعليقات VML، Pivot Caches تشير للورقة، Charts تشير للنطاق، Slicers، Sparklines، External Links، Array/Dynamic Array formulas في النطاق، x14 extensions تحتوي مراجع). يُعرض للمستخدم سبب المنع وبدائل آمنة (مثل: "تفريغ محتوى الصف ووسمه" أو "تصدير مصنف منفصل").
- **نطاق V1:** حذف صف، إدراج صف في نهاية منطقة البيانات (Append) مع توسيع Excel Table إن وجدت، النقل = (Append في الهدف + حذف من المصدر) داخل معاملة واحدة. الإدراج في منتصف البيانات يُفعَّل فقط بعد نجاح اختبارات الإزاحة.

---

## ADR-009 — الاستيراد المتدفق ومنع التحميل الكامل

**الدليل [V-SPIKE] — `perf_indicative.py` و `full_load_memory.py` (بيئة 2 vCPU / 1.9 GB — ليست الجهاز المرجعي):** ملف 100,000 صف × 10 أعمدة (6.9 MB):

| الطريقة | الزمن | ذروة الذاكرة RSS |
|---|---:|---:|
| openpyxl `read_only=True` | 7.85–9.02 s | 56 MB |
| lxml `iterparse` (مع sharedStrings) | 3.16–3.29 s | 20–25 MB |
| openpyxl تحميل كامل | 12.38–12.73 s | **454 MB** |

**القرار:**
- القراءة الأساسية للخلايا عبر `lxml.etree.iterparse` على أجزاء الأوراق مع تنظيف العناصر المعالجة (ذاكرة ثابتة تقريباً).
- استخراج البنية (Manifest) بتحليل الأجزاء غير البيانية مباشرة (workbook.xml، styles.xml، rels، tables…) مع تخطي `sheetData`.
- **يُمنع** التحميل الكامل بـ openpyxl للملفات فوق حد قابل للضبط (افتراضي مقترح: 20 MB حجم مضغوط أو 2 مليون خلية)؛ تحت الحد يُسمح به للتحقق المتقاطع في الاختبارات فقط.
- تقدير خطي (غير مُتحقق): 500 ألف صف بتحميل كامل ≈ 2.2 GB — غير مقبول.

---

## ADR-010 — سياسة الصيغ وإعادة الحساب

**الدليل [V-SPIKE]:** بعد تعديل `D3` من 250 إلى 260 بالترقيع، بقيت القيمة المخزنة لـ `F3 (=D3*2)` = **500.0** (قديمة؛ الصحيح 520 بعد الحساب).

**القرار:**
- لا يوجد محرك حساب معتمد ← **لا ندّعي إعادة الحساب**.
- تُحفظ تعبيرات الصيغ حرفياً. لا تُستبدل صيغة بقيمتها المخزنة إطلاقاً (TEST I).
- عند أي تعديل في مصنف يحتوي صيغاً: يُضبط `<calcPr fullCalcOnLoad="1"/>` في `workbook.xml` ليعيد Excel الحساب عند الفتح.
- في الواجهة: الخلايا التي تحتوي صيغاً في مصنف عُدِّل تُوسم بـ "قيمة مخزنة قد تكون قديمة" (Stale cached value) مع عرض الصيغة.
- عند تحويل خلية صيغة إلى قيمة: يُحذف `xl/calcChain.xml` مع علاقته و Override نوع المحتوى (Excel يعيد بناءه). [ASSUMED — ملفات التحقق جاهزة منذ Phase 8 (`scripts/make_ev_files.py`، تقرير التحقق §6)؛ النتيجة معلّقة حتى تشغيلها على Excel 365 (EV-03)].
- تعديل خلية تنتمي إلى Shared Formula رئيسية أو Array/Dynamic Array (`t="array"`, `cm=`) يُمنع في V1 مع شرح.

---

## ADR-011 — كتابة النصوص المعدلة كـ inlineStr (مشروط)

**القرار:** النصوص الجديدة تُكتب كـ `t="inlineStr"` داخل الخلية، فلا يُلمس `sharedStrings.xml` (يبقى متطابقاً بايتياً).
**الدليل:** openpyxl يقرأ الناتج بشكل صحيح [V-SPIKE]. **غير مُتحقق** من سلوك Excel (يُفترض أنه يقبل inlineStr لأنه جزء من ECMA-376، لكن يجب الإثبات) [ASSUMED].
**البديل الاحتياطي:** إلحاق النص بنهاية `sharedStrings.xml` وتحديث `count/uniqueCount` (تعديل جزء إضافي واحد). يُفعَّل إن فشل اختبار Excel اليدوي.
**تحذير:** خلية Rich Text (Runs متعددة) تفقد تنسيق الأجزاء عند التعديل ← يُعرض تحذير ويُطلب تأكيد.

---

## ADR-012 — مسارات الصيغ المختلفة

| الصيغة | V1 | القراءة | الكتابة | ملاحظات |
|---|---|---|---|---|
| XLSX | مدعوم | lxml (+openpyxl تحقق) | SurgicalPatchWriter | المسار الأساسي |
| CSV | مدعوم | csv + charset-normalizer | CSV line patcher (ADR-013) | لا توجد تنسيقات للحفاظ عليها |
| XLSM | محوّل توافق | مثل XLSX | SurgicalPatchWriter؛ `vbaProject.bin` يُنسخ بايتياً؛ الامتداد ونوع المحتوى يبقيان macro-enabled | **لا تنفيذ للماكرو إطلاقاً**؛ لا يوجد في المنظومة أي مكون قادر على تنفيذه |
| XLS | محوّل قراءة فقط | python-calamine 0.10.0 (MIT) أساسي، xlrd 2.0.2 (BSD) احتياطي | **لا كتابة فوق XLS**؛ التصدير إلى XLSX جديد مع تحذير صريح بفقدان التنسيق | |
| XLSB، ODS، Strict OOXML، ملفات مشفرة | خارج V1 | كشف ومنع برسالة واضحة | — | يمكن لاحقاً قراءة XLSB/ODS عبر calamine |

---

## ADR-013 — CSV: ترقيع يحافظ على البايتات

**القرار:** كشف الترميز (UTF-8/UTF-8-BOM/UTF-16/Windows-1256) عبر `charset-normalizer` مع تأكيد المستخدم عند انخفاض الثقة، وكشف الفاصل والاقتباس ونهايات الأسطر. كل القيم تُقرأ **كنصوص** (لا استنتاج أنواع → لا ضياع للأصفار البادئة). عند الحفظ: الأسطر غير المعدلة تُنسخ ببايتاتها الأصلية، والأسطر المعدلة فقط يُعاد ترميزها بنفس الإعدادات المكتشفة. [ASSUMED — يُختبر في Phase 3].
**حالة خاصة:** CSV يحتوي حقولاً متعددة الأسطر داخل اقتباس — يُحلل كسجل منطقي واحد ويُحتفظ بخريطة (byte offset ↔ record).

---

## ADR-014 — الشبكة: AG Grid Community خلف GridAdapter

**الأدلة [V-REG]** — فحص الحزمة `ag-grid-community@36.3.0` مباشرة:
- الترخيص **MIT** (`LICENSE.txt`: *Copyright (c) 2015-2026 AG GRID LTD*).
- `InfiniteRowModelModule` و `UndoRedoEditModule` **موجودان** في الحزمة المجانية.
- `enableRtl?: boolean` موجود في `GridOptions`.
- `ClipboardModule`، `CellSelectionModule` (تحديد النطاقات)، `ContextMenuModule`، `FindModule` **غير موجودة** في Community (أمثلة الوثائق الرسمية تستوردها من `ag-grid-enterprise`).
- حجم `dist` ≈ 7.7 MB (يُضمَّن محلياً — لا CDN).

**مقارنة البدائل:**

| المكتبة | الإصدار | الترخيص | RTL | Virtualization | ملاحظات القرار |
|---|---|---|---|---|---|
| **AG Grid Community** | 36.3.0 | MIT | نعم (`enableRtl`) | صفوف وأعمدة | **مختار**؛ ميزات Enterprise محظورة |
| react-data-grid | 7.0.0-beta.64 | MIT | نعم (`direction`) [V-DOC سابق، يُعاد التحقق] | نعم | **احتياطي**؛ لا يزال Beta |
| Glide Data Grid | 6.0.3 | MIT | غير مؤكد [ASSUMED: ضعيف] | Canvas | إمكانية الوصول أضعف؛ RTL غير مؤكد |
| Handsontable | 19.0.0 | `SEE LICENSE IN LICENSE.txt` (تجاري) | نعم | نعم | **مرفوض** — ترخيص تجاري |
| Univer | 1.6.2 | Apache-2.0 | — | — | محرك جداول كامل بنموذج خاص؛ يكرر منطق الخادم؛ ثقيل |
| Fortune-sheet / x-data-spreadsheet | 1.0.4 / 1.1.9 | MIT | — | يحمّل كل البيانات بالذاكرة | مرفوض للبيانات الكبيرة |
| TanStack Table + Virtual | 9.3.1 / 3.14.31 | MIT | يدوي | يدوي | خيار "بناء ذاتي" إذا فشل الخياران أعلاه |

**القرار:**
- AG Grid Community بنموذج **Infinite Row Model** — الصفوف تُجلب على كتل من FastAPI (`API_CONTRACTS.md §6`)، الترتيب والتصفية تُنفذ في الخادم.
- واجهة `GridAdapter` في `apps/web/src/features/grid/adapter/` تعزل المكتبة (لتبديلها دون تغيير الميزات).
- الميزات غير المتاحة في Community تُبنى داخلياً: قائمة سياق (shadcn `ContextMenu`)، بحث (عبر API + تنقل)، نسخ خلية واحدة/صف (Clipboard API للمتصفح)، الانتقال إلى عنوان خلية.
- **يُمنع** استيراد `ag-grid-enterprise` بقاعدة ESLint (`no-restricted-imports`) وفحص في CI.
- Undo/Redo **لا يعتمد** على `UndoRedoEditModule` كمصدر حقيقة؛ المصدر هو سجل العمليات في الخادم (ADR-030). يمكن استخدامه فقط كـ UX محلي قبل الإرسال — القرار: **عدم استخدامه** لتجنب ازدواج الحالة.

**تحقق مطلوب (Phase 4 Spike):** RTL + Infinite Row Model + تحرير خلية + تثبيت رأس + تنقل لوحة مفاتيح، على 500 ألف صف.

**نتيجة الـ Spike والتنفيذ (المرحلة 4) — القرار ثابت، لم يُحتج إلى الاحتياطي:**
- Spike مستقل (Vite + React 19 + `ag-grid-community@36.3.0`): 500,000 صف بـ Infinite Row Model، نحو 470 عقدة DOM في الشبكة، `enableRtl` مع تحرير نص عربي، `aria-rowcount` صحيح، صفر طلبات خارجية.
- في التطبيق (`scripts/e2e/phase4_scale.mjs`، جهاز غير مرجعي): أول كتلة 0.83 ث، القفز إلى منتصف/نهاية الـ 500k بنحو 0.25 ث، DOM ثابت (~508 عقدة، 30 صفاً مرسوماً)، تحرير خلية في الصف 499,990 ثم تراجع. التفاصيل: `docs/reports/PHASE4_REPORT.md`.
- **التحرير:** `readOnlyEdit` + `onCellEditRequest` — الشبكة لا تغيّر بياناتها؛ كل تحرير يصبح Operation في الخادم ثم يُعاد تحميل الكتلة. لا ازدواج حالة.
- **الوحدات المسجلة (Community فقط):** InfiniteRowModel، TextEditor، TextFilter، CellStyle، Tooltip، RowApi، RenderApi، ScrollApi، ColumnApi، Locale؛ و Validation في وضع التطوير فقط.
- **العزل:** `features/grid/adapter/GridAdapter.tsx` هو الملف الوحيد الذي يستورد `ag-grid-*` (قاعدة ESLint `no-restricted-imports` لبقية الملفات). العقد المحايد: `GridQuery` / `GridColumn` / `GridCell` / `GridHandle{goTo, edit, focus}`؛ واختبارات الميزة تستبدل المحول بمحول وهمي.
- **التحميل الكسول:** المحرر في حزمة مستقلة (`WorkbookEditor-*.js` ≈ 1.08MB) لا تُحمَّل إلا عند فتح ملف؛ الحزمة الرئيسية ≈ 444KB.
- **فحص العمل دون إنترنت:** الحزمة تحتوي نصين خاملين من AG Grid يُضافان صراحةً لقائمة السماح في `scripts/check_offline_dist.py` مع السبب: `https://www.ag-grid.com` (نص رسائل) وقالب رابط Google Fonts (لا يُستخدم: لا نضبط `googleFont`، والـ CSP يمنعه أصلاً).
- **لوحة المفاتيح:** `onCellKeyDown` لا يمنع السلوك الافتراضي في v36؛ الاختصارات تمر عبر `suppressKeyboardEvent`.

---

## ADR-015 — المهام الطويلة: Job Runner داخلي + Polling

**القرار:**
- جدول `jobs` في `workspace.db` يحفظ الحالة والتقدم والمرحلة والنتيجة.
- Job Runner داخلي (ThreadPoolExecutor بعدد عمّال محدود) — المهام الثقيلة CPU في RapidFuzz (`process.cdist(workers=-1)`) تعمل بخيوط C++ وتُحرر الـ GIL. [V-SPIKE: cdist 5,000×5,000 = 25 مليون زوج في ~2 ثانية على 2 vCPU].
- لا `multiprocessing` في V1 (يعقّد PyInstaller وتعدد كتّاب SQLite).
- التقدم يُعرض بـ **Polling** (`GET /api/v1/jobs/{id}`) عبر TanStack Query `refetchInterval` (500–1000ms). WebSocket مؤجل (لا يمكن إرسال Header مصادقة في WebSocket من المتصفح، ويضيف تعقيداً بلا حاجة).
- الإلغاء تعاوني (Cancellation Token يُفحص بين الدُفعات) ومسموح فقط للمهام التحليلية أو مرحلة Prepare؛ مرحلة Commit **غير قابلة للإلغاء** (`cancellable=false`).
- عند الإقلاع: مهام بحالة `running` تتحول إلى `interrupted` ويُعرض للمستخدم خيار الإعادة.

---

## ADR-016 — عقود API

**القرار:** REST مُصدَّر بـ `/api/v1`، JSON بأسماء camelCase (Pydantic `alias_generator=to_camel`)، أخطاء بصيغة RFC 9457 `application/problem+json` مع `code` ثابت و `messageKey` للترجمة. الـ OpenAPI المولّد من FastAPI هو **مصدر الحقيقة**؛ يُولَّد عميل TypeScript إلى `shared/contracts/` ويُفحص الانحراف في CI. التفاصيل في `API_CONTRACTS.md`.

---

## ADR-017 — الأمن المحلي

> **⚠️ مُعدَّل بـ ADR-035:** لا وضع Desktop؛ البنود الخاصة بـ Tauri (Origin `tauri://`، Bearer من Rust، المسارات المختارة من Dialog) لم تعد سارية. المصادقة الوحيدة: رابط إقلاع لمرة واحدة + Cookie + CSRF.

**القرار:**
1. الربط على `127.0.0.1` فقط (ليس `0.0.0.0` ولا `localhost` الذي قد يحل إلى IPv6/شبكة). منفذ عشوائي حر افتراضياً.
2. **فحص Host header** (مسموح: `127.0.0.1:<port>` و `localhost:<port>`) — يحمي من DNS Rebinding.
3. **فحص Origin** لكل طلب مغيّر للحالة؛ قائمة مسموحة صريحة (نفس الأصل فقط: `http://127.0.0.1:<port>`).
4. **Token لكل تشغيل** (256-bit عشوائي): Web Mode — رابط إقلاع لمرة واحدة `/auth/bootstrap?otp=…` يضبط Cookie `HttpOnly; SameSite=Strict` + Header إضافي `X-DataGuard-CSRF` للطلبات المغيّرة. (بند Desktop/Bearer أُلغي — ADR-035.)
5. CSP صارمة: `default-src 'self'; connect-src 'self' http://127.0.0.1:*; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; font-src 'self'; object-src 'none'; frame-ancestors 'none'`.
6. لا Telemetry، لا خطوط/سكربتات بعيدة، فحص بناء يرفض أي URL خارجي في `dist/` (باستثناء النصوص الوصفية المسموحة صراحة).
7. حماية المسارات: الكتابة مسموحة فقط داخل جذور مصرح بها (`data/` ومجلد التصدير المضبوط في الإعدادات؛ لا مسارات من Dialog — ADR-035). تطبيع المسار ورفض `..` والروابط الرمزية الخارجة عن الجذر.
8. نموذج التهديد خارج النطاق: برمجيات خبيثة تعمل بنفس حساب المستخدم (يمكنها قراءة الملفات مباشرة).

---

## ADR-018 — Desktop: Tauri 2

> **⚠️ مُلغى بـ ADR-035 (SCOPE_V1 — S-1/S-2):** لا تطبيق Desktop ولا Tauri ولا Rust ولا WebView2. يبقى من هذا القرار فقط: PyInstaller `--onedir` والبناء على Windows.

**الأدلة:** [V-REG] `tauri` crate 2.13.0، `@tauri-apps/cli` 2.13.0، `tauri-plugin-dialog` 2.9.0، `tauri-plugin-single-instance` 2.5.5. [V-DOC] وثائق Tauri: وضع `downloadBootstrapper` (الافتراضي) **يتطلب إنترنت** لتثبيت WebView2، بينما `offlineInstaller` (~127MB) "Recommended for offline environments"، و `fixedVersion` (~180MB). الـ Sidecar عبر `bundle.externalBin` مع لاحقة Target Triple.

**القرار:**
- Backend يُجمَّع بـ **PyInstaller `--onedir`** ويُضمَّن كـ `bundle.resources`، ويُشغَّل من Rust (وليس من JavaScript) بمسار ثابت. سبب تفضيل onedir على onefile: لا فك ضغط إلى `%TEMP%` عند كل تشغيل (إقلاع أسرع، إنذارات مضاد فيروسات أقل). **[ASSUMED]** يُقاس في Phase 12؛ الاحتياطي: onefile كـ `externalBin`.
- Rust يولّد Token ومنفذاً، يمرّرهما للخادم عبر متغيرات بيئة، ينتظر `GET /api/v1/system/health`، ثم يعرض النافذة.
- العملية الابنة تُربط بـ **Windows Job Object** (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) عبر crate `windows` (0.101.0) أو `win32job` (2.1.0) لضمان إنهاء الخادم حتى لو تعطل التطبيق.
- `tauri-plugin-single-instance` لمنع تشغيلين على نفس البيانات.
- Capabilities: `dialog:allow-open`, `dialog:allow-save`، والأوامر المخصصة فقط. **لا** `shell` ولا `fs` مكشوفة للواجهة.
- مُثبّت **NSIS** مع `webviewInstallMode: offlineInstaller`.
- **قيد:** البناء يجب أن يتم على Windows (PyInstaller لا يدعم Cross-compile). بيئة Phase 0 هي Linux دون Rust.

---

## ADR-019 — التطبيع العربي داخلياً

**الدليل [V-REG]:** `PyArabic 0.6.15` ترخيصه **GPL** ← غير متوافق مع توزيع تطبيق مغلق المصدر محتمل. `arabic-reshaper` (MIT) و `python-bidi` (LGPL) مخصصان للعرض وليس للتطبيع.

**القرار:** وحدة `app/domain/rules/text/arabic.py` نقية (بدون اعتماديات) تحتوي قواعد مستقلة قابلة للتفعيل منفردة. **فصل جوهري:**
- **Matching Normalization**: تُطبق على نسخ مؤقتة لحساب المفاتيح والدرجات فقط، **لا تغير البيانات**.
- **Cleaning Proposals**: تنتج اقتراحات (قيمة أصلية / مقترحة) تتطلب موافقة قبل أن تصبح عمليات.

القواعد وقيمها الافتراضية في `SRS.md §FR-04`.

**ملاحظة تنفيذ (المرحلة 4):** الوحدة منفذة بـ 12 قاعدة `ArabicRule` قابلة للتفعيل منفردة. أول استخدام فعلي هو **البحث** في الشبكة: `search.fold` = القواعد الافتراضية (`SEARCH_DEFAULT` = `MATCHING_DEFAULT`: الكل عدا التاء المربوطة وحوامل الهمزة و ZWJ) ثم NFKC و casefold ومسافات مفردة. الناتج يُخزَّن في `records.search_text` / `records_fts` فقط — نص مشتق، والقيم الأصلية والحالية لا تُمس. مثال مختبَر: البحث بـ «ابراهيم» يجد «إبراهيم». **قيد معروف:** الملفات المستوردة قبل إيداع المرحلة 4 (`49be515`) تحتفظ بالطي القديم في `search_text` حتى تُزال من المساحة ويُعاد استيرادها (الملف المُزال لا يُعدّ مكرراً). لا توجد بيانات مستخدمين سابقة لهذا الإصدار، لذا لم تُضف هجرة لإعادة الطي.

---

## ADR-020 — نموذج حساب درجة المطابقة

لكل زوج (a, b) ولكل حقل i بوزن `wᵢ ≥ 0` ودرجة مقارنة `sᵢ ∈ [0,1]`:

- `presentᵢ` = القيمتان غير فارغتين بعد التطبيع.
- **Score** = Σ(present) wᵢ·sᵢ / Σ(present) wᵢ
- **Coverage** = Σ(present) wᵢ / Σ(all) wᵢ
- سياسة القيم الناقصة لكل حقل: `skip` (يُستبعد من البسط والمقام) أو `penalize` (يدخل المقام بدرجة 0).
- **قيود التصنيف:**
  - `Exact Match`: كل الحقول المقارنة `sᵢ = 1` **و** Coverage = 1 **و** كل الحقول الإلزامية حاضرة.
  - أي تصنيف ≥ Medium يتطلب `Coverage ≥ minCoverage` (افتراضي 0.6) وحضور كل الحقول الإلزامية؛ وإلا يُخفَّض إلى `Low` مع سبب `INSUFFICIENT_EVIDENCE`.
  - حقل بسياسة `conflict_if_different` (مثل الرقم الوطني) حاضر في الطرفين ومختلف ← `Conflicting Match` إذا كانت بقية الدرجة ≥ Medium، وإلا `No Match`.
- الحدود الافتراضية (قابلة للضبط): High ≥ 90، Medium ≥ 75، Low ≥ 60، أقل = No Match.
- **ضمان رياضي يُختبر بـ Hypothesis:** إضافة حقل فارغ لا يرفع الدرجة أبداً؛ إزالة بيانات لا ترفع التصنيف.
  - **توضيح Phase 6 (الصياغة السابقة أقوى من النموذج):** الضمان الثاني صحيح لحقول `penalize` بلا سياسة تعارض، **وليس** لحقول `skip`: إفراغ حقل مختلف يُخرجه من البسط والمقام فقد ترتفع الدرجة (5 حقول متساوية الوزن `[1,1,1,1,0]` = 80 متوسط؛ `[1,1,1,1,—]` = 100 مرتفع). الحدود التي تبقى صحيحة ومختبرة: لا `Exact` مع أي حقل ناقص (Coverage < 1)، وتحت `minCoverage` لا يتجاوز التصنيف `Low`. هذا هو معنى `skip` المطلوب (القيمة الناقصة ليست دليلاً ضد التطابق)؛ من يريد العكس يختار `penalize`.
  - **المتعارض يبقى متعارضاً:** زوج `Conflicting` بتغطية غير كافية يبقى `Conflicting` (مع `INSUFFICIENT_EVIDENCE`) ولا يُخفَّض إلى `Low`، لأن الاختلاف في المعرف دليل يجب أن يراه المراجع.
- **Blocking:** مفاتيح لكل ملف شخصي (معرف مطبع، أول/آخر جزء من الاسم بعد التطبيع الهيكلي، Sorted Neighborhood) مع حد أقصى لحجم الكتلة وتحذير عند تجاوزه. لا مقارنة شاملة O(n²) إلا لمجموعات صغيرة (حد قابل للضبط).
  - **كما نُفذ (Phase 6):** بلا مفاتيح صريحة تُشتق من الحقول الأساسية: `exact` للمعرفات، و`first_token` + `last_token` للأسماء. الكتلة الأكبر من `maxBlockSize` (2,000) **تُتخطى وتُعرض** في الإحصاءات، أو تُقارن بنافذة Sorted Neighborhood إن ضُبط `window` (الترتيب بقيمة حقل المفتاح كاملة، بكلمات مرتبة للمقارنات غير الحساسة للترتيب). المقارنة الشاملة حتى 1,000,000 زوج؛ وسقف 10,000,000 زوج مرشح بعد التجميع (`TOO_MANY_PAIRS`).
  - **القياس:** عند 100k سجل بأسماء من مجموعة محدودة تصبح كتل الأسماء كبيرة فتُتخطى ويضيع ثلث التكرارات المزروعة؛ نافذة 20 تعيد الاسترجاع إلى ≈ 97% (PHASE6_REPORT §4). لذلك تعرض الواجهة الكتل المتخطاة مع توصية بالنافذة.
- كل مرشح يُخزَّن مع شرح لكل حقل (القيمتان المطبعتان، المقارن، الدرجة، الوزن، المساهمة).

---

## ADR-021 — تجميع التكرارات

**القرار:** حساب الأزواج المرشحة ثم مكونات مترابطة (Union-Find). لتجنب "السلسلة" (A≈B، B≈C، لكن A≉C) يُحسب `minPairScore` لكل مجموعة؛ المجموعات ذات التماسك المنخفض توسم `low_cohesion` ويُقترح تقسيمها. **لا دمج ولا حذف تلقائي** — كل إجراء يتطلب قراراً صريحاً ومعاينة.

---

## ADR-022 — سجل التدقيق

**القرار:** جدول `audit_logs` Append-only مفروض بـ Triggers (`BEFORE UPDATE/DELETE → RAISE(ABORT)`)، مع سلسلة Hash (`entry_hash = SHA-256(prev_hash ‖ canonical_json(entry))`) لكشف العبث. التراجع يُسجَّل كحدث جديد ولا يحذف سابقه. سجلات التشغيل (`data/logs/*.jsonl`) لا تحتوي قيم خلايا — فقط معرفات ومواقع. التصدير إلى CSV/XLSX.

---

## ADR-023 — التقارير

> **⚠️ مُلغى بـ ADR-038 (SCOPE_V1 — S-4):** لا تقارير ولا PDF في V1؛ XlsxWriter أداة اختبار فقط.

**القرار:** مصنفات التقارير **الجديدة** تُكتب بـ **XlsxWriter 3.3.5 (BSD-2-Clause)** بوضع `constant_memory` ودعم `right_to_left()`. CSV عبر وحدة `csv`. **PDF في V1 = طباعة صفحة التقرير HTML** (`window.print()` في المتصفح/WebView2) لأن تشكيل العربية و BiDi في مكتبات PDF الخالصة بـ Python (ReportLab) يتطلب `arabic-reshaper` + `python-bidi` (LGPL) وجودة غير مضمونة، و WeasyPrint يتطلب مكتبات Pango أصلية ثقيلة على Windows. [ASSUMED: دعم الطباعة في WebView2 — يُتحقق في Phase 11/12].

---

## ADR-024 — TypeScript 6.0.x

**الدليل [V-REG]:** أحدث TypeScript = 7.0.2، لكن `typescript-eslint 8.74.0` يعلن `peerDependencies.typescript: ">=4.8.4 <6.1.0"`.
**القرار:** تثبيت **TypeScript 6.0.3**. إعادة التقييم عند صدور typescript-eslint يدعم 7.x.

---

## ADR-025 — Pandas 3.x محصورة

**القرار:** Pandas 3.1.2 تُستخدم للتجميع والإحصاء وتجهيز أعمدة المطابقة فقط (لا تقارير — ADR-038). **ممنوع** `DataFrame.to_excel` أو `read_excel` في مسارات المصنفات (فحص آلي بـ import-linter/grep في CI). كل القراءات بأنواع صريحة (`dtype="string"`/`object`) لمنع تحويل المعرفات إلى أرقام. Pandas 3 غيّر نوع النصوص الافتراضي و Copy-on-Write — يُغطى باختبارات.

---

## ADR-026 — الترحيلات

Alembic 1.20.1 ببيئتين: `migrations/catalog` و `migrations/workspace`. `render_as_batch=True` (قيود ALTER في SQLite). عند فتح مساحة عمل: نسخة احتياطية (SQLite Online Backup API) ← ترحيل إلى head ← `PRAGMA integrity_check` و `foreign_key_check`.

> **توضيح (Phase 2، 2026-12-01):** "النسخة" هنا **نسخة أمان تقنية مؤقتة** لقاعدة البيانات فقط، تُكتب في `staging/` فقط عند وجود ترقية مخطط فعلية لقاعدة موجودة، وتُحذف فور نجاح الترقية والفحص، وتُستخدم لاستعادة الملف إن فشلت الترقية. ليست ميزة نسخ احتياطي ولا Checkpoint ولا تظهر للمستخدم، ولا تتعارض مع ADR-037 / SCOPE_V1 S-3. التنفيذ: `app/infrastructure/database/migrations/runner.py` (اختبار: `test_failed_upgrade_restores_previous_file`).

---

## ADR-027 — i18n

i18next 27 + react-i18next 18 (MIT). العربية افتراضية و `dir="rtl"` على `<html>`. الخادم يعيد `messageKey` + `params` ولا يعيد نصوصاً مترجمة (يتيح الإنجليزية لاحقاً). Tailwind v4 بخصائص منطقية (`ms-*`, `pe-*`, `start-*`). shadcn/ui يدعم RTL رسمياً عبر `rtl: true` في `components.json` [V-DOC].

---

## ADR-028 — الخطوط

`@fontsource/ibm-plex-sans-arabic` أو `@fontsource/noto-sans-arabic` 5.3.0 (OFL-1.1) مضمنة محلياً. خط أرقام/شيفرة أحادي المسافة للخلايا والمعرفات. لا Google Fonts.

---

## ADR-029 — PyInstaller

**الدليل [V-REG]:** PyInstaller 6.22.3: *GPLv2-or-later with a special exception* (الاستثناء يسمح بتوزيع التطبيقات المجمعة بأي ترخيص). Nuitka 4.4: بيانات PyPI الحالية تُظهر **AGPLv3+** ← مرفوض حتى يُراجع قانونياً.

---

## ADR-030 — Undo/Redo

> **⚠️ مُعدَّل بـ ADR-037:** لا "استعادة Checkpoint" ولا Undo عابر لعدة ملفات؛ بعد الحفظ يتم Undo بعملية تعويضية فقط، إضافة إلى "استعادة النسخة الأصلية".

**القرار:** التاريخ على مستوى **العملية المعتمدة** (Operation) لكل Workspace — خطي؛ عملية جديدة بعد Undo تُسقط فرع Redo.
- قبل الـ Commit: Undo = عكس عناصر العملية في Record Store (من `old_value`) ووسمها `reverted`.
- بعد الـ Commit: Undo = **عملية تعويضية** جديدة (`reverts_operation_id`) تُعتمد وتُحفظ مثل أي عملية، أو "استعادة الأصل" للملف كاملاً (لا Checkpoints — ADR-037).
- Undo العابر لعدة ملفات يتم كوحدة واحدة (نفس بروتوكول ADR-005).
- التراجع لا يمس ملفات التصدير المنتهية (هي مخرجات مستقلة).

---

## ADR-031 — توليد عميل API

**الدليل [V-REG]:** `openapi-typescript 7.13.0` يعلن `peer typescript ^5.x` (يتعارض مع ADR-024)، بينما `@hey-api/openapi-ts 0.99.0` (MIT) يقبل `>=5.5.3 || >=6.0.0`.
**القرار:** `@hey-api/openapi-ts` مع تثبيت الإصدار بدقة (لأنه قبل 1.0). الكود المولد يُحفظ في المستودع ويُفحص انحرافه في CI.

---

## ADR-032 — بوابة التراخيص الآلية (Phase 1)

**السياق:** أجاب صاحب المشروع (Q-02، 2026-12-01) بأن التطبيق **لن يُوزَّع تجارياً**. هذا يخفف خطر التراخيص لكنه لا يلغيه (التوزيع الداخلي ما زال توزيعاً، وقد يتغير القرار لاحقاً).
**القرار:** الإبقاء على السياسة المحافظة: لا GPL/AGPL/LGPL/SSPL/BUSL/تجاري/مجهول في **اعتماديات التشغيل**. MPL-2.0 مسموح (ملفات المكتبة دون تعديل). أدوات التطوير التي لا تُشحن (hypothesis MPL، pyinstaller GPL+استثناء) خارج نطاق البوابة.
**التنفيذ:** `scripts/check_licenses.py` يفحص كل حزمة في `backend/requirements.lock` (تشغيل فقط) وشجرة `npm ls --omit=dev` لـ `apps/web`، ويفشل على المرفوض أو غير المعروف، ويُنتج `docs/reports/licenses_runtime.md`. منطق الحكم مغطى باختبار `tests/architecture/test_license_policy.py`. يعمل في CI. **[V-RUN]**

## ADR-033 — تعديلات سلسلة الأدوات المكتشفة أثناء Phase 1

| البند | ما وُجد | القرار |
|---|---|---|
| ESLint | `eslint@9.39.5` يطبع تحذير "no longer supported"؛ `eslint-plugin-jsx-a11y@6.10.2` (آخر إصدار) يعلن peer `eslint ^3…^9` فقط | **ESLint 10.16.0** + `@eslint/js 10.0.1`، **بدون jsx-a11y**. تعويض إمكانية الوصول: `@axe-core/playwright` في اختبارات E2E (Phase 4+) + مراجعة يدوية. إعادة التقييم عند صدور jsx-a11y يدعم ESLint 10. |
| TestClient | Starlette 1.10 يطلق `StarletteDeprecationWarning`: استخدام `httpx` مع TestClient مهجور، والبديل `httpx2` | **httpx2 2.17.0** (BSD-3-Clause، pydantic/httpx2) بدلاً من httpx 0.29.0 — أداة اختبار فقط. |
| shadcn CLI 4.23.1 | المكونات المولدة تستورد `cn` من حزمة npm جديدة باسم `cn` (0.5.2، MIT، shadcn-ui) وتضيفها للاعتماديات | **رُفضت الحزمة** لحداثتها (0.x، شهر واحد) في مشروع أولويته السلامة. الاستيراد أُعيد إلى `@/lib/utils` (clsx 2.1.1 + tailwind-merge 3.7.2). عند كل `shadcn add` يجب تكرار هذا الاستبدال (يكشفه `tsc`/ESLint لعدم وجود الحزمة). |
| shadcn RTL | `components.json` بـ `"rtl": true` | تحقق فعلي: المكونات المولدة (button/card/badge/alert) خالية من الأصناف الفيزيائية `ml/mr/pl/pr/left/right`. **[V-RUN]** |
| TS 6 | `baseUrl` مهجور في TypeScript 6 (TS5101) | استخدام `paths` فقط بدون `baseUrl`. |
| `@hey-api/openapi-ts` | خيار `output.format` مهجور | `output.postProcess: ['prettier']`. التوليد يعمل مع TS 6.0.3. **[V-RUN]** |
| عميل fetch | `new Request('/api/..')` يرفض العناوين النسبية خارج المتصفح | `baseUrl = window.location.origin` (نفس الأصل دائماً، لا مضيف مُضمَّن في الحزمة). |
| أدوات البيئة | Node **24.23.0** (LTS Krypton، تحقق SHA-256)، npm 11.21.3، uv **0.13.10**، Python 3.13.18 | مثبتة في `.nvmrc` (24) و`.python-version` (3.13) و CI. |

## ADR-034 — تعطيل القياس عن بُعد المدمج في FastAPI

**الدليل [V-RUN]:** `fastapi 0.165.0` يعتمد إلزامياً على `opentelemetry-api>=1.44` ويحتوي `fastapi.telemetry` الذي يُفعّل افتراضياً tracing/metrics/logs، ويمكنه **إضافة مصدّرات OTLP تلقائياً** إذا ضُبط `FASTAPI_OTEL_AUTO_CONFIGURE=true` ومتغيرات `OTEL_EXPORTER_OTLP_*` وكانت حزم المصدّر مثبتة.
**القرار:** `create_app` يمرر `telemetry={tracing, metrics, logs, operation_spans, auto_configure: False}` صراحةً، فلا يستطيع أي متغير بيئة إعادة تفعيله. `opentelemetry-api` وحده لا يرسل شيئاً (لا SDK ولا مصدّر).
**الاختبار:** `tests/offline/test_no_telemetry.py` — يتحقق من أن `enabled()` = False حتى مع ضبط متغيرات البيئة، ومن عدم تثبيت `opentelemetry-sdk/exporter/instrumentation` أو `sentry`. وفي الواجهة: قاعدة ESLint وفحص lockfile يمنعان `@sentry/*` و `posthog-js`.

## ADR-035 — Web فقط دون إنترنت + مجلد تشغيل جاهز (يلغي ADR-018)

**السياق:** قرار صاحب المشروع (SCOPE_V1 S-1، S-2): التطبيق يعمل عبر المتصفح دون إنترنت، لا Desktop، ويُوزَّع كمجلد جاهز دون تثبيت Python.
**القرار:**
- **البناء:** PyInstaller `--onedir` (ADR-029) على Windows ينتج `DataGuardExcel/` يحتوي `DataGuardExcel.exe` + الخادم + `web/` (ملفات `dist` المبنية؛ فعلياً داخل `_internal\web` — انظر تفاصيل التنفيذ أدناه). لا Rust، لا Tauri، لا WebView2، لا مُثبّت NSIS. التوزيع = نسخ المجلد (أو ملف zip).
- **التشغيل (`DataGuardExcel.exe`):**
  1. اختيار منفذ حر على `127.0.0.1`، وتوليد رمز الجلسة (256-bit) ورمز إقلاع لمرة واحدة (OTP).
  2. تشغيل Uvicorn داخل نفس العملية.
  3. انتظار `/api/v1/system/health` ثم فتح **المتصفح الافتراضي** على `http://127.0.0.1:<port>/auth/bootstrap?otp=…` (Edge مثبت مسبقاً على Windows 10/11).
  4. نافذة طرفية مرئية تعرض: "DataGuard Excel يعمل — أغلق هذه النافذة لإيقافه"، مع الرابط لإعادة الفتح. إغلاقها يوقف الخادم. يتوفر أيضاً زر "إيقاف الخادم" في الإعدادات.
  5. **نسخة واحدة فقط:** ملف قفل في مجلد البيانات يحتوي المنفذ وسراً محلياً؛ التشغيل الثاني يطلب OTP جديداً من النسخة العاملة ويفتح المتصفح عليها بدلاً من تشغيل خادم ثانٍ. **نُفذ في Phase 2 (Linux فقط):** قفل نظام تشغيل حصري على `data/run/instance.lock` (`fcntl.flock` / `msvcrt.locking`) يتحرر تلقائياً بموت العملية، و `data/run/instance.json` (صلاحيات 0600 على POSIX) يحتوي `{pid, port, secret}`؛ التشغيل الثاني يستدعي `POST /api/v1/auth/launcher-otp` مع `X-DataGuard-Launcher: <secret>`. فرع Windows (`msvcrt`) مكتوب لكنه **لم يُختبر** على Windows بعد [ASSUMED → يُتحقق بتشغيل `.github/workflows/package.yml` / `scripts/windows/smoke_package.ps1` على Windows — Phase 9].
- **مجلد البيانات:** `%LOCALAPPDATA%\DataGuardExcel\data` افتراضياً (قابل للتغيير بـ `DG_DATA_DIR`)، لا داخل مجلد البرنامج، حتى يعمل التطبيق من أي مكان (حتى من مجلد للقراءة فقط) ويمكن استبدال المجلد عند التحديث دون فقد البيانات.
- **الملفات:** الاستيراد **بالرفع عبر المتصفح فقط** (يُنسخ الملف إلى الخزنة). التصدير: تنزيل عبر المتصفح، أو كتابة في مجلد تصدير يضبطه المستخدم في الإعدادات (يتحقق منه Path Guard).
- **الأمن (تعديل ADR-017):** Origin المسموح = نفس الأصل فقط؛ المصادقة = OTP ← Cookie `HttpOnly; SameSite=Strict` + Header CSRF. لا CORS.
**العواقب:** حجم أصغر وتعقيد أقل (لا Rust/Job Object/WebView2). المقابل: الواجهة في تبويب متصفح عادي (لا نافذة مستقلة)، والمستخدم لا يرى مسار الملف الأصلي على جهازه (المتصفح لا يكشفه) — يُعرض اسم الملف وبصمته بدلاً منه.

### تفاصيل التنفيذ (Phase 9)

- **المواصفة:** `packaging/DataGuardExcel.spec` (onedir، `console=True`، بلا UPX، `contents_directory="_internal"`). الناتج: `DataGuardExcel\DataGuardExcel.exe` + `_internal\` (بيئة Python + الخادم + `web\`) + `README.txt` + `THIRD_PARTY_LICENSES.md`. ملفات ترحيل Alembic تُشحن كمصادر `.py` لأن Alembic يسرد `versions/*.py` وقت التشغيل.
- **البناء:** `scripts/windows/build_package.ps1` (Windows PowerShell 5.1 و 7): `npm ci && npm run build` ← فحص عدم وجود مراجع خارجية ← بيئة بناء من `backend/requirements-build.lock` (التشغيل + PyInstaller 6.22.3، بتجزئات، مقيدة بـ `requirements.lock`) ← PyInstaller ← فحص Defender (`MpCmdRun -Scan -ScanType 3 -DisableRemediation`) ← zip + SHA-256 ← `build-info.json`. توقيع Authenticode اختياري (`-CertThumbprint`). `scripts/build_package.sh` يبني المواصفة نفسها على Linux للتحقق فقط.
- **الإغلاق على Windows:** معالج `SetConsoleCtrlHandler` يحوّل إغلاق النافذة / تسجيل الخروج / إيقاف الجهاز / Ctrl+Break إلى إيقاف منظم وينتظر (≤ 4 ث) انتهاء الخادم قبل أن ينهي Windows العملية؛ `timeout_graceful_shutdown=3`. `LauncherServer` يمنع Uvicorn من إعادة رفع SIGTERM/SIGBREAK بعد الإيقاف (كان يقتل العملية قبل حذف `instance.json`).
- **الطرفية:** المخرجات المعاد توجيهها تُفتح UTF-8 (`ensure_utf8_streams`) حتى لا تُسقط الرسائل العربية المشغّل؛ عنوان النافذة «DataGuard Excel»؛ عند فشل الإقلاع في النسخة المجمعة تبقى النافذة مفتوحة («اضغط Enter»).
- **الأيقونة:** `packaging/assets/DataGuardExcel.ico` (16–256 px) يولدها `make_icon.py` بالمكتبة القياسية فقط؛ مورد الإصدار (VERSIONINFO) يُولَّد من `APP_VERSION`.
- **الاختبار:** `scripts/package_smoke.py` (فحوص المرحلة كلها) يشغّله `scripts/windows/smoke_package.ps1` بعد حجب اتصالات exe الصادرة في جدار الحماية؛ على Linux داخل `unshare -rn`. `scripts/e2e/run.sh` يقبل `DG_BIN` لتشغيل اختبارات المتصفح على النسخة المجمعة.
- **غير مشحون:** pandas (مُعلن في الاعتماديات لكن لا يستورده التطبيق، فلا يضمه PyInstaller)، setuptools، pytest، xlsxwriter.

## ADR-036 — لا عمليات هيكلية في V1 (يلغي ADR-008)

**السياق:** SCOPE_V1 S-5. دليل Phase 0 أظهر أن العمليات الهيكلية أعلى مصدر خطر على سلامة الملفات (R-03).
**القرار:** كل كتابة في ملف Excel هي **تعديل قيمة خلية موجودة** (`cell_set`، `merge_fields`، اعتماد التنظيف، تطبيق التسوية). لا حذف/إدراج/نقل/نسخ صفوف، ولا يتغير عدد الصفوف أو مواقعها. لا يُبنى `StructuralPatchWriter` ولا `ReferenceShifter`. الدمج = نسخ قيم الحقول المختارة إلى السجل الأساسي؛ السجل الآخر يبقى في الملف دون تغيير (ويمكن وسمه داخل التطبيق كـ "تمت معالجته").
**العواقب:** يُلغى R-03؛ تُعاد صياغة الاختبارات D/F/G (SCOPE_V1 §5)؛ تبقى العمليات الهيكلية ممكنة كتوسعة مستقبلية بقرار جديد.

### تعديل ADR-036 (Phase 8.1، بطلب المالك): حذف صف كامل / عمود كامل فقط

**السياق:** طلب المالك «حذف الصف كاملاً» و«حذف العمود كاملاً» من قائمة الزر الأيمن في المحرر، بسياسة «آمنة»: معاينة ثم تأكيد ثم إمكانية التراجع؛ تحديث المراجع التي يمكن إزاحتها بأمان؛ ومنع الحذف مع شرح إذا كانت صيغ أو جداول Excel أو رسوم بيانية تشير إلى النطاق.
**القرار:**
- عملية هيكلية **واحدة فقط**: حذف صفوف/أعمدة كاملة من ورقة واحدة (حتى 5000 فهرس). لا إدراج ولا نقل ولا نسخ. بقية ADR-036 سارية.
- **ليست عملية معلّقة:** تُطبَّق كحفظ مستقل يكتب إصداراً جديداً متحققاً منه (`staging → verify → versions → commit`) وتشترط عدم وجود تعديلات غير محفوظة في الملف (`STRUCT_UNSAVED`).
- **كاتب جراحي** (`structure_writer.py`، لا openpyxl): يحذف `<row>`/`<c>` ويعيد ترقيم ما بعدها ويزيح: الخلايا المدمجة، التنسيق الشرطي (ومعادلاته النسبية بإعادة التثبيت على أول خلية باقية)، التحقق من البيانات (ومعادلاته)، الروابط، النطاقات المحمية، `ignoredErrors`، فواصل الصفحات، `<cols>` (العرض/الإخفاء)، التصفية التلقائية، تحديد/تجميد الأجزاء، والأسماء المعرفة البسيطة. البنود التي تقع كلها داخل الحذف تُزال كما يفعل Excel.
- **يُمنع مع شرح** (`PRESERVATION_RISK_BLOCKED` 409): أي صيغة في المصنف، جداول Excel، رسوم/صور، تعليقات، كائنات/عناصر تحكم، امتدادات x14، جداول محورية، XLS، معادلة تنسيق/تحقق تشير إلى خلايا محذوفة أو أوراق أخرى، أسماء معرّفة بمعادلات، حالة فرز، معايير تصفية على أعمدة متأثرة، CSV لا يُعاد كتابته بايتياً.
- **التراجع:** آخر حذف قابل للتراجع ما دام الإصدار الحالي هو ناتجه؛ يعيد السجلات والأعمدة وتعريفاتها إلى مواضعها (`structure_edits.undo_json`) ويكتب نسخة الأساس كإصدار جديد. «استعادة النسخة الأصلية» تعكس كل الحذوفات.
- **السجلات:** الصفوف المحذوفة تبقى في Record Store بموضع سالب (حذف ناعم، لأن مفاتيح أجنبية تشير إليها)؛ كل القراءات تصفّي `origin_row > 0`. الترحيل `w0008` يسمح بتحديث `origin_row` فقط.
- **المطابقة:** أي حذف أو تعديل خلية أو دمج بعد تشغيل مطابقة يجعل نتائجه «قديمة» (تبقى معروضة مع شريط تحذير وزر إعادة تشغيل)، وتُمنع القرارات والدمج والتسوية على السجلات التي تغيّرت (`RECORDS_CHANGED` 409).
**العواقب:** يعود جزء محدود من R-03 مع ضوابط: تحقق بعد الكتابة، اختبارات بايتية للأجزاء غير المتأثرة، منع كل ما لا يُزاح بأمان. يبقى التحقق على Excel 365 الحقيقي مطلوباً (يُضاف إلى بروتوكول EV).

## ADR-037 — معاملات مبسطة: حفظ ملف واحد، لا Checkpoints ولا نسخ احتياطي (يعدّل ADR-005 و ADR-030)

**السياق:** SCOPE_V1 S-3. بعد حذف النقل بين الملفات لم تعد هناك عملية تعدّل ملفين معاً.
**القرار:**
- التعديلات تُسجل أولاً في Record Store (قاعدة البيانات) وتظهر فوراً في الشبكة، وتُكتب في الملف عند **"حفظ"** (Commit) أو قبل التصدير.
- **الحفظ لملف واحد:** كتابة الإصدار الجديد في `staging/` ← تحقق بعد الكتابة ← نقله إلى `versions/` ← معاملة SQLite واحدة تبدّل المؤشر وتسجل التدقيق ← حذف الإصدار السابق. عند الانقطاع قبل تبديل المؤشر يبقى الإصدار السابق سليماً؛ وعند الإقلاع تُحذف الملفات المؤقتة اليتيمة.
- **الاحتفاظ:** الأصل في الخزنة (للقراءة فقط، لا يُحذف إلا بحذف الملف من مساحة العمل بتأكيد) + **الإصدار الحالي فقط**. لا Checkpoints، لا مجلد `backups/`، لا نسخ يدوية. (يحسم Q-11.)
- **Undo/Redo:** قبل الحفظ = عكس العملية في Record Store؛ بعد الحفظ = عملية تعويضية تُحفظ كأي عملية.
- **"استعادة النسخة الأصلية":** عملية بتأكيد صريح تنشئ إصداراً جديداً من نسخة الخزنة وتسجَّل في التدقيق.
- لا يوجد جدول/واجهة Checkpoints، ولا `commit_transactions` متعددة الملفات (يبقى سجل حفظ بسيط لكل ملف للاسترداد: جدول `save_journal` — `DATABASE.md §4.6`).

## ADR-038 — لا تقارير ولا لوحة مؤشرات (يلغي ADR-023)

**السياق:** SCOPE_V1 S-4.
**القرار:** لا مصنفات تقارير، لا CSV للتقارير، لا PDF، لا صفحة Dashboard، لا وحدة M13. كل صفحة تعرض أعدادها المختصرة (مثل "12 مجموعة تكرار — 3 غير محسومة") وقوائمها داخلها فقط. سجل التدقيق يُعرض ويُصفّى داخل التطبيق دون تصدير. **XlsxWriter يُزال من اعتماديات التشغيل** (`requirements.lock`)؛ يبقى في مجموعة `dev` فقط لتوليد ملفات الاختبار (fixtures) الغنية بالخصائص التي لا يكتبها openpyxl (sparklines، x14) — لا يُشحن في المجلد الجاهز. المخرج الوحيد من التطبيق هو **ملف Excel/CSV المصحح**.

## مصفوفة المكتبات (Library Matrix)

> الإصدارات أدناه هي **أحدث إصدار مستقر في السجل بتاريخ 2026-12-01**. **تحديث Phase 1:** التثبيت الفعلي تم في `backend/requirements*.lock` (uv، بتجزئات) و `package-lock.json`؛ هذه الملفات هي المرجع عند أي اختلاف. التثبيت الفعلي (Lockfiles) كان مقرراً في Phase 1 مع `pip-compile`/`uv lock` و `package-lock.json`. "متوافق" يعني توافق متطلبات الإصدار المعلنة فقط — لا يعني أنه اختُبر داخل المشروع.

### Backend (Python 3.13)

| المكتبة | الإصدار | الترخيص | الغرض | ملاحظات التوافق |
|---|---|---|---|---|
| fastapi | 0.165.0 | MIT | طبقة API | py>=3.11؛ يجلب opentelemetry-api 1.45.2 (Apache-2.0) — معطل صراحةً ADR-034 |
| uvicorn | 0.55.0 | BSD-3-Clause | خادم ASGI | بدون `--reload` في الإنتاج |
| starlette | 1.10.0 | BSD-3-Clause | (اعتمادية FastAPI) | تثبيت عبر fastapi |
| pydantic | 2.14.4 | MIT | المخططات والتحقق | |
| pydantic-settings | 2.16.3 | MIT | الإعدادات | |
| SQLAlchemy | 2.1.9 | MIT | ORM / Core | عجلة abi3 متاحة |
| alembic | 1.20.1 | MIT | الترحيلات | batch mode |
| openpyxl | 3.1.5 | MIT | قراءة مساعدة / تحقق متقاطع / Tokenizer | **ليس للكتابة فوق مصنفات المستخدم** |
| lxml | 6.2.1 | BSD-3-Clause | تحليل وترقيع OOXML | `resolve_entities=False`, `no_network=True` |
| defusedxml | 0.7.1 | PSF | حماية XML (يستخدمه openpyxl تلقائياً عند وجوده) | |
| python-calamine | 0.10.0 | MIT | قراءة XLS (وXLSB/ODS لاحقاً) | |
| xlrd | 2.0.2 | BSD | قراءة XLS احتياطية | XLS فقط |
| pandas | 3.1.2 | BSD-3-Clause | تحليل (مطابقة/تكرار) | أنواع صريحة إلزامياً |
| numpy | 2.5.5 | BSD-3-Clause | (اعتمادية) | |
| RapidFuzz | 3.14.6 | MIT | التشابه النصي | `cdist(workers=-1)` |
| charset-normalizer | 3.5.3 | MIT | كشف ترميز CSV | |
| python-ulid | 4.2.0 | MIT | معرفات ULID | |
| orjson | 3.13.0 | MPL-2.0 AND (Apache-2.0 OR MIT) | JSON سريع | MPL-2.0 متطلبات على ملفات المكتبة نفسها فقط |
| structlog | 26.1.0 | MIT OR Apache-2.0 | سجلات منظمة | |
| python-multipart | 0.0.34 | Apache-2.0 | رفع الملفات (Web) | |
| psutil | 7.2.2 | BSD-3-Clause | قياس الذاكرة/الموارد | |
| pyinstaller | 6.22.3 | GPLv2+ مع استثناء | تجميع مجلد التشغيل (ADR-035) — أداة بناء لا تُشحن كمكتبة | Windows فقط للبناء |

### اختبارات وجودة (Python)

| المكتبة | الإصدار | الترخيص |
|---|---|---|
| pytest | 9.2.0 | MIT |
| pytest-asyncio | 1.5.0 | Apache-2.0 |
| pytest-cov | 7.1.0 | MIT |
| pytest-socket | 0.8.1 | MIT (منع الشبكة في الاختبارات) |
| pytest-timeout | 2.4.0 | MIT |
| pytest-benchmark | 5.3.1 | BSD-2-Clause |
| hypothesis | 6.170.27 | MPL-2.0 (أداة تطوير فقط، لا تُشحن) |
| schemathesis | 4.34.4 | MIT (اختبار عقود OpenAPI) |
| httpx2 | 2.17.0 | BSD-3-Clause (نقل TestClient — ADR-033؛ حلّ محل httpx 0.29.0) |
| import-linter | 2.17 | BSD-2-Clause |
| ruff | 0.17.6 | MIT |
| mypy | 2.4.1 | MIT |

### Frontend (Node 24 LTS للبناء)

| المكتبة | الإصدار | الترخيص | ملاحظات |
|---|---|---|---|
| react / react-dom | 19.3.1 | MIT | |
| typescript | **6.0.3** | Apache-2.0 | ADR-024 |
| vite | 8.4.0 | MIT | node `^20.19 \|\| >=22.12` |
| @vitejs/plugin-react | 6.3.0 | MIT | peer `vite ^8` |
| tailwindcss / @tailwindcss/vite | 4.3.5 | MIT | |
| shadcn (CLI) | 4.23.1 | MIT | يولد كوداً داخل المستودع |
| radix-ui | 1.8.1 | MIT | |
| class-variance-authority | 0.7.1 | Apache-2.0 | |
| lucide-react | 1.84.0 | ISC | |
| zustand | 5.1.0 | MIT | |
| @tanstack/react-query | 5.108.4 | MIT | |
| ag-grid-community / ag-grid-react | 36.3.0 | MIT | ADR-014 |
| react-router | 8.5.3 | MIT | node >=22.22 للبناء |
| i18next / react-i18next | 27.2.10 / 18.0.3 | MIT | node >=22 |
| zod | 4.6.7 | MIT | تحقق النماذج |
| react-hook-form | 7.92.0 | MIT | |
| sonner | 2.0.8 | MIT | الإشعارات |
| @fontsource/ibm-plex-sans-arabic | 5.3.0 | OFL-1.1 | |
| @hey-api/openapi-ts | 0.99.0 | MIT | ADR-031 |

### اختبارات Frontend

| المكتبة | الإصدار | الترخيص | ملاحظات |
|---|---|---|---|
| vitest / @vitest/coverage-v8 | 5.1.2 | MIT | node >=22.12 |
| @testing-library/react | 16.3.3 | MIT | |
| jsdom | 31.0.1 | MIT | node >=22.22.2 |
| @playwright/test | 1.65.1 | Apache-2.0 | |
| @axe-core/playwright | 4.14.1 | MPL-2.0 | فحص إمكانية الوصول (أداة تطوير) |
| eslint / @eslint/js / typescript-eslint | 10.16.0 / 10.0.1 / 8.74.0 | MIT | peer TS <6.1؛ بدون jsx-a11y (ADR-033) |
| eslint-plugin-react-hooks | 7.1.1 | MIT | |
| @testing-library/jest-dom / user-event / dom | 8.0.0 / 14.6.13 / 10.4.2 | MIT | |
| clsx / tailwind-merge | 2.1.1 / 3.7.2 | MIT | دالة `cn` المحلية (ADR-033) |
| prettier | 3.10.1 | MIT | |

### Desktop (Rust)

> **أُزيل بالكامل (ADR-035):** لا tauri ولا crates ولا `@tauri-apps/*`.

### مكتبات مرفوضة

| المكتبة | السبب |
|---|---|
| Handsontable | ترخيص تجاري |
| ag-grid-enterprise | ترخيص تجاري — ممنوع استيراده |
| PyArabic | GPL |
| Nuitka | AGPLv3+ حسب بيانات PyPI الحالية |
| WeasyPrint | يتطلب Pango/GTK أصلية على Windows |
| TypeScript 7.x | خارج نطاق peer لـ typescript-eslint |
| openapi-typescript 7.x | peer TS ^5 |
| Pandas `to_excel` كوسيلة حفظ | يفقد التنسيقات والبنية (اشتراط صريح) |
| XlsxWriter (كاعتمادية تشغيل) | لا تقارير في V1 (ADR-038)؛ مسموح في `dev` لتوليد fixtures فقط |
| Tauri 2 وكل crates الـ Desktop | لا Desktop في V1 (ADR-035) |
| `cn` (npm 0.5.x) | حديثة جداً (0.x) — ADR-033 |
| eslint-plugin-jsx-a11y 6.10.2 | لا يدعم ESLint 10 (peer) — ADR-033 |
| eslint 9.x | غير مدعوم من المطورين — ADR-033 |
