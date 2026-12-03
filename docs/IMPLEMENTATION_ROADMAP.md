# DataGuard Excel — Implementation Roadmap

| البند | القيمة |
|---|---|
| الحالة | المراحل 0–4 منفذة محلياً (التقارير في `docs/reports/PHASE0..4_REPORT.md`). **معلّق خارج هذه البيئة:** تشغيل CI على GitHub، والتحقق على Windows، و EV-01/02 في Excel 365 الحقيقي. التالي: Phase 5 |
| النطاق | **V1 المبسّط** وفق `SCOPE_V1.md` (2026-12-01): Web فقط دون إنترنت، لا Desktop، لا نسخ احتياطي/Checkpoints، لا تقارير/لوحة مؤشرات، لا عمليات هيكلية |
| قاعدة الانتقال | لا انتقال لمرحلة تالية مع اختبارات حرجة فاشلة في المرحلة الحالية (Prompt §12) |
| تعريف الإنجاز | Prompt §15 — منطق + واجهة متصلة + API متحقق + أخطاء + اختبارات + توثيق + تحقق يدوي |

> لا تحتوي هذه الخارطة تقديرات زمنية بالأيام لأن حجم الفريق والجهاز المرجعي غير محددين بعد؛ تُضاف بعد الاعتماد.

---

## نظرة عامة على الاعتماديات

```mermaid
flowchart LR
    P0["P0 Foundation ✔ (docs)"] --> P1["P1 Repo & Env ✔"]
    P1 --> P2["P2 Local Runtime, Security & DB"]
    P2 --> P3["P3 Import, Inspector & Safe Save"]
    P3 --> P4["P4 Grid Viewer/Editor + Undo"]
    P4 --> P5["P5 Cleaning & Validation"]
    P5 --> P6["P6 Matching"]
    P6 --> P7["P7 Duplicates, Comparison & Reconciliation"]
    P7 --> P8["P8 Export & Preservation Verification"]
    P8 --> P9["P9 Windows Packaging (ready folder)"]
    P9 --> P10["P10 QA & Release"]
    P3 -. "تحقق Excel مبكر EV-01/02" .-> P8
```

### مقابلة المراحل القديمة بالجديدة

| الخارطة السابقة (14 مرحلة) | بعد التبسيط (11 مرحلة) |
|---|---|
| P2 Runtime & DB | P2 (بلا تغيير، مع launcher بدل Tauri لاحقاً) |
| P3 Import & Inspector | P3 + الحفظ الآمن لملف واحد والاسترداد (كان جزء منه في P9) |
| P4 Grid | P4 + Undo/Redo الكامل + استعادة الأصل |
| P5 / P6 | P5 / P6 بلا تغيير |
| P7 Duplicates + P8 Reconciliation & Operations | **P7 واحدة**، بالعمليات غير الهيكلية فقط |
| P9 Transactions & Recovery | **أُلغيت كمرحلة**: الحفظ الذري والاسترداد في P3، Undo في P4؛ Checkpoints والمعاملات متعددة الملفات محذوفة |
| P10 Preservation & Export | P8 (بلا تقارير) |
| P11 Dashboard & Reporting | **محذوفة** (سجل التدقيق يُعرض في P8) |
| P12 Tauri Desktop | **استُبدلت** بـ P9: مجلد PyInstaller + `DataGuardExcel.exe` |
| P13 QA & Release | P10 |

---

## Phase 0 — Engineering Foundation ✔

**المخرجات:** `docs/SRS.md`, `ARCHITECTURE.md`, `DATABASE.md`, `API_CONTRACTS.md`, `EXCEL_PRESERVATION.md`, `TESTING_STRATEGY.md`, `IMPLEMENTATION_ROADMAP.md`, `TECHNICAL_DECISIONS.md`, `PHASE0_REPORT.md` + `spikes/phase0/`؛ ثم `SCOPE_V1.md` (تبسيط النطاق).

**ما زال مفتوحاً:** Q-05 (العتاد والحد الأقصى للحجم)، Q-12 (البند 4 الفارغ)، Q-13 (الملف الموحد)؛ توفير Golden fixtures من Excel وجهاز Windows مع Excel 365 للتحقق اليدوي.

## Phase 1 — Repository & Environment Setup ✔ (محلياً)

| | |
|---|---|
| الهدف | مستودع قابل للبناء والاختبار بأدوات مثبتة الإصدارات، دون ميزات أعمال |
| ما نُفذ | هيكل المجلدات؛ lockfiles بتجزئات (uv) و `package-lock.json`؛ ruff/mypy/eslint/prettier/tsc؛ import-linter (5 عقود)؛ منع `ag-grid-enterprise` و `to_excel`؛ Vite + React + TS 6 + Tailwind 4 + shadcn RTL + خط محلي؛ صفحة Shell واحدة تعرض `/system/health` الحقيقية؛ CI (Linux + Windows)؛ فحص offline؛ بوابة التراخيص |
| المتبقي للخروج | تشغيل CI فعلياً على GitHub (Linux + Windows)؛ FTS5 في Python الخاص بـ Windows |

## Phase 2 — Local Runtime, Security & Database ✔ (محلياً، Linux)

| | |
|---|---|
| الهدف | تشغيل Web محلي آمن + قواعد البيانات + الترحيلات + Job Runner |
| المهام | `app/launcher.py` (منفذ حر، رمز جلسة، OTP، فتح المتصفح الافتراضي، ملف قفل لنسخة واحدة، إيقاف) — هو نفسه نقطة دخول `DataGuardExcel.exe` لاحقاً (ADR-035)؛ Middleware: Host/Origin/Cookie/CSRF/Problem Details/Request-Id؛ CSP؛ catalog.db + workspace.db + Alembic (بيئتان) + اختبارات الترحيل؛ PRAGMAs + Single Writer؛ Unit of Work؛ Repositories أساسية؛ Job Runner + polling API + استرداد المهام المنقطعة؛ Workspaces CRUD + صفحة Workspace Manager متصلة؛ audit_logs مع Triggers وسلسلة Hash؛ Vault + Path Guard + أدوات الكتابة الذرية؛ structlog بلا قيم خلايا |
| معايير الخروج | اختبارات أمن API (Host خاطئ، Origin خاطئ، بلا Cookie، بلا CSRF ⇒ رفض)؛ الخادم لا يستمع إلا على 127.0.0.1 (اختبار)؛ OTP يُستخدم مرة واحدة؛ ترحيل up/down؛ O (audit append-only)؛ Q جزئي (مهام منقطعة) |

## Phase 3 — Excel Import, Inspector & Safe Save

| | |
|---|---|
| الهدف | استيراد آمن + Manifest + تقييم مخاطر + Record Store + حفظ جراحي ذري متحقق لملف واحد |
| المهام | فحوص أمان الحاوية؛ **رفع multipart فقط**؛ كشف التكرار بالـ Hash؛ استبدال/إزالة بتأكيد؛ Package inventory؛ Structural manifest؛ Risk assessment؛ iterparse streaming → records؛ كشف الرأس + تأكيد؛ CSV (ترميز/فاصل)؛ XLS (قراءة فقط)؛ XLSM (كشف VBA)؛ `SurgicalPatchWriter` (خلايا) + التحقق بعد الكتابة؛ **الحفظ الذري لملف واحد** (staging ← تحقق ← versions ← تبديل المؤشر ← حذف الإصدار السابق) + **الاسترداد عند الإقلاع** (ADR-037)؛ صفحات File Import و Workbook Inspector متصلة؛ مولد Fixtures؛ **Spike تحقق Excel (EV-01, EV-02)** |
| معايير الخروج | A، B، C، H (لتعديل الخلايا)، I، R، **G′** (حقن فشل + قتل العملية أثناء الحفظ)، Q (أثناء الاستيراد والحفظ)؛ الملفات الخبيثة/التالفة مرفوضة برسائل صحيحة؛ أول قياس أداء استيراد (10k/100k/500k)؛ EV-01/02 موثقان |

## Phase 4 — Spreadsheet Viewer & Editor

| | |
|---|---|
| الهدف | شبكة RTL على بيانات كبيرة مع تحرير حقيقي وتراجع |
| المهام | Spike AG Grid (RTL + Infinite + تحرير + 500k) — احتياطي react-data-grid إن فشل؛ `GridAdapter`؛ `rows` API + View Snapshots + ترتيب/تصفية في الخادم؛ بحث (FTS5)؛ الانتقال لعنوان؛ عرض الأصلي/الحالي؛ عرض الصيغة + stale؛ تحرير خلية/تعبئة فارغة ⇒ Operation؛ **Undo/Redo** قبل الحفظ وبعده (تعويضي)؛ **زر "حفظ"**؛ **"استعادة النسخة الأصلية"** بتأكيد؛ قائمة سياق داخلية؛ نسخ خلية؛ لوحة تفاصيل الخلية؛ تثبيت الرأس؛ لوحة المفاتيح |
| معايير الخروج | E2E تحرير ← حفظ ← إعادة فتح؛ **F′** (تعديل ثم تراجع، قبل الحفظ وبعده)؛ N؛ أداء التمرير على 500k (DOM ثابت)؛ axe بلا مخالفات حرجة؛ J (Playwright) يبدأ |

## Phase 5 — Cleaning & Validation Engines

| | |
|---|---|
| المهام | قواعد التطبيع (ADR-019) مع إعدادات افتراضية آمنة؛ كشف المحارف غير المرئية؛ تشغيلات المعاينة؛ اقتراحات + قرارات + تطبيق كـ Operation؛ Stale detection؛ قواعد التحقق؛ اكتمال الأسماء مع البادئات المركبة؛ القضايا + التنقل بينها في الشبكة + **أعداد مختصرة في الصفحة**؛ ربط الأعمدة بالحقول الموحدة؛ صفحات Data Cleaning و Data Validation |
| معايير الخروج | Hypothesis؛ M؛ معايير قبول SRS: الخلايا الفارغة، الأسماء الناقصة، المسافات، توحيد الألف، الانتقال للمشكلة |

## Phase 6 — Configurable Matching Engine

| | |
|---|---|
| المهام | الملفات الشخصية + القواعد + اللقطات؛ المقارنات (RapidFuzz)؛ Blocking + حدود الكتل + عرض إحصاءاتها في الصفحة؛ نموذج الدرجة (ADR-020)؛ الشرح لكل حقل؛ التصنيفات؛ one-to-many/many-to-one؛ اقتراح ربط الأعمدة؛ صفحة Matching Configuration؛ مجموعة أزواج معلمة لقياس الدقة/الاسترجاع |
| معايير الخروج | خصائص Hypothesis للدرجات؛ K، L؛ دقة/استرجاع موثقة؛ قياس أداء 100k×100k مع Blocking |

## Phase 7 — Duplicates, Comparison & Reconciliation

| | |
|---|---|
| المهام | تكرار داخل/بين الملفات (تام/جزئي/تقريبي/بالمعرف)؛ Union-Find + التماسك؛ صفحة Duplicate Groups؛ Comparison Workspace (جنباً إلى جنب مع تلوين الفروقات + أيقونات)؛ جلسات التسوية والتصنيفات؛ اختيار السجل المرجعي ومصدر كل حقل؛ المعاينة؛ العمليات: `merge_fields`، `reconcile_apply`، `keep_both`، `mark_ignored`، `choose_primary` (SCOPE_V1 §4)؛ دورة confirmationToken؛ صفحة Reconciliation |
| معايير الخروج | L، E، **D′**؛ رفض الدمج غير المحسوم (`UNRESOLVED_CONFLICT`)؛ لا تغيير لعدد الصفوف في أي عملية (اختبار)؛ اكتشاف التكرارات التامة والتقريبية على fixtures؛ عرض الفروقات على مستوى الخلية (E2E) |

## Phase 8 — Export & Preservation Verification

| | |
|---|---|
| المهام | إكمال مصفوفة الحفاظ باختبارات؛ calcChain؛ shared formulas؛ XLSM (الحفاظ على VBA)؛ **تصدير الملف المصحح** (تنزيل أو مجلد تصدير مضبوط) بكتابة ذرية + تحقق؛ صفحة التصدير؛ صفحة **سجل التدقيق** (عرض + تصفية + التحقق من السلسلة، دون تصدير)؛ Golden fixtures round-trip |
| معايير الخروج | H، I، P؛ EV-03، EV-05؛ **تقرير التحقق من الحفاظ على Excel** (وثيقة هندسية للتسليم، لا ميزة في التطبيق) |

## Phase 9 — Windows Packaging (المجلد الجاهز)

> **الحالة (2026-12-01):** الأدوات والاختبارات منفذة ومتحقق منها على Linux (المواصفة نفسها، Smoke دون شبكة من مسار عربي بمسافات، E2E المتصفح على النسخة المجمعة). تشغيل البناء والـ Smoke على Windows الحقيقي معلّق حتى توفر جهاز أو Runner — `docs/reports/PHASE9_REPORT.md`.

| | |
|---|---|
| المتطلبات | جهاز/Runner Windows، Python 3.13، PyInstaller 6.x |
| المهام | `scripts/windows/build_package.ps1`: `npm run build` ثم PyInstaller `--onedir` ينتج `DataGuardExcel/` (exe + الخادم + `web/`)؛ مجلد البيانات `%LOCALAPPDATA%\DataGuardExcel\data`؛ أيقونة واسم؛ zip للتوزيع؛ قياس الحجم وزمن الإقلاع؛ فحص مضاد الفيروسات الافتراضي (Defender) للمجلد |
| معايير الخروج | Smoke على Windows **بلا شبكة**: فك المجلد ← تشغيل `DataGuardExcel.exe` ← يفتح المتصفح ← استيراد ← تعديل ← حفظ ← تصدير ← إغلاق نافذة التشغيل (الخادم ينتهي)؛ تشغيل ثانٍ يفتح النسخة العاملة بدل خادم جديد؛ J بلا شبكة؛ لا منافذ خارج loopback؛ تشغيل المجلد من مسار يحتوي أحرفاً عربية ومسافات |

## Phase 10 — Full QA & Release

| | |
|---|---|
| المهام | تشغيل كل المجموعات؛ اختبار انحدار أداء؛ تحقق يدوي على Excel لكل Golden fixtures؛ دليل المستخدم العربي (مختصر)؛ تعليمات التشغيل؛ وثيقة القيود المعروفة؛ قائمة التراخيص الخارجية (THIRD_PARTY_NOTICES)؛ Artifacts الإنتاج |
| معايير الخروج | كل اختبارات A–R (بالصياغة المعدلة D′/F′/G′) خضراء؛ معايير قبول SRS §6 كلها مُتحقق منها ومُوثقة؛ لا عيوب حرجة مفتوحة |

---

## المخاطر على مستوى الخارطة

| # | الخطر | الأثر | التخفيف |
|---|---|---|---|
| RM-01 | عدم توفر Excel/Windows للتحقق اليدوي | لا يمكن إعلان الحفاظ على الخصائص | التزام مسبق من صاحب المشروع |
| ~~RM-02~~ | ~~ReferenceShifter أعقد من المتوقع~~ | — | **أُزيل** (لا عمليات هيكلية — ADR-036) |
| RM-03 | فشل AG Grid Community في متطلب حرج (RTL/تحرير) | إعادة عمل P4 | `GridAdapter` + احتياطي مُقيّم مبكراً |
| RM-04 | أداء 500k سجل في SQLite/JSON | تجربة بطيئة | قياس في P3 قبل البناء فوقه |
| RM-05 | مشكلات التجميع على Windows تُكتشف متأخراً | تأخر P9 | CI Windows من P1؛ بناء تجريبي بـ PyInstaller مبكراً (نهاية P3) |
| RM-06 | برامج الحماية قد تحجب exe غير موقّع أو تحذر منه | صعوبة التشغيل | onedir (لا فك ضغط في TEMP)؛ توقيع الكود اختياري إن توفرت شهادة |
