# DataGuard Excel — تقرير إنجاز Phase 0 (Engineering Foundation)

| البند | القيمة |
|---|---|
| التاريخ | 2026-12-01 |
| الحالة | **مكتملة توثيقياً — بانتظار الاعتماد**. Phase 1 **لم تبدأ**. |
| النطاق المنفذ | تحليل، تصميم، توثيق، وتجارب استكشافية محدودة (Spikes) لإثبات القرارات الحرجة |

---

## 1. ما تم إنجازه

| # | البند المطلوب | الحالة | المخرج |
|---|---|---|---|
| 1 | فحص بيئة التطوير والأدوات والإصدارات | ✔ منفذ فعلياً (§2) | هذا التقرير |
| 2 | تحليل المتطلبات الوظيفية وغير الوظيفية | ✔ | `SRS.md` (FR-01…FR-14 بمعرفات فرعية، NFR، BR-01…17، AC-01…19، فجوات وأسئلة) |
| 3 | مراجعة المعمارية وتحديد التعارضات | ✔ 16 تعارضاً موثقاً بقراراتها | `ARCHITECTURE.md §15` |
| 4 | (البند فارغ في الطلب) | — لم يُفترض محتواه | سؤال Q-12 |
| 5 | مخطط Architecture تفصيلي | ✔ (14 مخطط Mermaid — تم التحقق آلياً من صحة صياغتها بـ `mermaid.parse` v11) | `ARCHITECTURE.md` |
| 6 | تصميم قاعدة البيانات والعلاقات | ✔ (catalog + workspace، 30+ جدولاً، قيود وفهارس ومعاملات وترحيلات) | `DATABASE.md` |
| 7 | API Contracts بين React و FastAPI | ✔ (مسودة — غير منفذة) | `API_CONTRACTS.md` |
| 8 | استراتيجية معالجة Excel والحفاظ على خصائصها | ✔ + أدلة تجريبية | `EXCEL_PRESERVATION.md` |
| 9 | خطة إدارة الأصول ونسخ العمل والتعديلات والمعاملات | ✔ | `ARCHITECTURE.md §6, §8` · ADR-004/005/006/030 |
| 10 | تشغيل Web محلياً و Desktop عبر Tauri | ✔ (تصميم) | `ARCHITECTURE.md §3` · ADR-017/018 |
| 11 | خطة اختبارات سلامة البيانات | ✔ (A–J + K–R) | `TESTING_STRATEGY.md` |
| 12 | المكتبات وإصداراتها وتراخيصها وتوافقها | ✔ (من السجلات الرسمية مباشرة) | `TECHNICAL_DECISIONS.md` — مصفوفة المكتبات |
| 13 | هيكل المشروع النهائي | ✔ (موثق؛ **لم يُنشأ** — من مهام Phase 1) | `ARCHITECTURE.md §16` |
| 14 | ملفات التوثيق الهندسي | ✔ 8 ملفات مطلوبة + هذا التقرير | `docs/` |

---

## 2. نتائج فحص البيئة (منفذة فعلياً)

| الأداة | النتيجة | الملاحظة |
|---|---|---|
| نظام التشغيل | Debian 13 (trixie)، Linux 6.1، x86_64 | ليست Windows ⇒ لا بناء Desktop هنا |
| الموارد | 2 vCPU، 1.9 GB RAM، 21 GB قرص متاح | ليست جهازاً مرجعياً للأداء |
| Python | 3.13.18 + pip 26.2.2 | ✔ مطابق للهدف |
| SQLite (عبر Python) | 3.46.1، FTS5 ✔، JSON ✔ | يجب التحقق من FTS5 في Python الخاص بـ Windows |
| حزم Python مثبتة مسبقاً | openpyxl 3.1.5، pandas 2.2.3، pydantic 2.14.4، pytest 9.0.3، lxml 6.1.3، numpy 2.3.5، xlrd 2.0.2، httpx 0.28.1 | FastAPI/SQLAlchemy/RapidFuzz غير مثبتة |
| Node.js / npm | **v20.20.2** / 10.8.2 | ⚠️ **غير كافٍ**: Vitest 5 و jsdom 31 و react-router 8 و i18next 27 تتطلب ≥ 22 |
| pnpm / yarn / bun / uv / poetry | غير موجودة | |
| Rust / Cargo | **غير موجود** | مطلوب لـ Tauri (Phase 12) |
| Git | 2.47.3 | ✔ |
| gcc / make | 14.2 / 4.4.1 | |
| Java | OpenJDK 11 | غير مطلوب |
| Microsoft Excel / LibreOffice | **غير متاح** | ⇒ لا يمكن التحقق من فتح الملفات في Excel |
| Docker / Wine | غير متاح | |
| الوصول للشبكة (وقت التطوير) | PyPI ✔، npm ✔، crates.io ✔ | استُخدم لجلب بيانات الإصدارات والتراخيص فقط |

---

## 3. ما تم التحقق منه فعلياً مقابل ما لم يُتحقق منه

### 3.1 تم تنفيذه فعلياً
- استعلام إصدارات وتراخيص ومتطلبات `requires_python`/`engines`/`peerDependencies` لكل المكتبات المقترحة من PyPI و npm و crates.io.
- فحص توفر عجلات `cp313-win_amd64` للحزم الأصلية (rapidfuzz، lxml، pydantic-core، orjson، python-calamine، pandas، numpy، greenlet، SQLAlchemy).
- تنزيل حزمة `ag-grid-community@36.3.0` وفحص محتواها: الترخيص MIT؛ وجود `InfiniteRowModelModule` و `UndoRedoEditModule` و `enableRtl`؛ غياب `ClipboardModule`/`CellSelectionModule`/`ContextMenuModule`/`FindModule`.
- قراءة وثائق Tauri الرسمية (أوضاع تثبيت WebView2، الـ Sidecar) ووثيقة shadcn/ui الخاصة بـ RTL.
- **ست تجارب Spike** (النتائج الحرفية في `spikes/phase0/out/spike_results.txt`):
  1. openpyxl round-trip بلا تعديل: حذف امتدادات x14 (25→0) و Sparklines (4→0)، فقدان القيم المخزنة للصيغ، إعادة كتابة 21 من 23 جزءاً.
  2. الترقيع الجراحي: تغيّر جزء واحد فقط، وخليتان فقط داخله، النمط محفوظ، الأصل لم يتغير.
  3. `delete_rows` في openpyxl لا يزيح الصيغ/الدمج/DV/CF/الأسماء.
  4. أداء القراءة (مؤشر): lxml أسرع ~2.5× وأقل ذاكرة من openpyxl read-only.
  5. التحميل الكامل لـ openpyxl: 454MB لـ 100 ألف صف × 10 أعمدة.
  6. RapidFuzz cdist: 25 مليون مقارنة في ~2 ثانية.
- التحقق الآلي من صحة صياغة مخططات Mermaid الـ 14.

### 3.2 لم يُنفذ / لم يُتحقق منه (بصراحة)
- **لا يوجد كود منتج، ولا اختبارات منتج** — لم يُنفذ أي من اختبارات A–J.
- لم يُنشأ هيكل المشروع ولا أي ملف إعداد (Phase 1).
- لم تُثبّت مكتبات المشروع (FastAPI، SQLAlchemy، React، Tauri…) ولم يُختبر توافقها الفعلي معاً — التوافق المذكور مبني على البيانات المعلنة في السجلات فقط.
- **لم يُفتح أي ملف ناتج في Microsoft Excel.**
- لم يُختبر AG Grid فعلياً (RTL، Infinite Row Model، التحرير) — فقط فحص محتوى الحزمة.
- لم يُختبر Tauri ولا PyInstaller ولا WebView2.
- أرقام الأداء مؤشرات من بيئة غير مرجعية ولا تصلح كأهداف.
- مراجعة التراخيص مبنية على بيانات السجلات وملف LICENSE لحزمة واحدة (AG Grid)؛ ليست مراجعة قانونية.

---

## 4. القرارات التقنية المعتمدة (مقترحة للاعتماد)

أهمها (القائمة الكاملة ADR-001…031 في `TECHNICAL_DECISIONS.md`):

1. **Surgical OOXML Patch Writer** هو مسار الحفظ الوحيد لمصنفات المستخدم؛ openpyxl لا يكتب فوقها؛ Pandas لا تُستخدم للحفظ.
2. **Post-write verification** عبر Manifest قبل/بعد ومقارنة بالفروقات المتوقعة؛ أي فرق غير متوقع = إلغاء.
3. **Vault للأصول (read-only) + إصدارات غير قابلة للتعديل + Commit ذري بتبديل المؤشرات داخل معاملة SQLite** ⇒ يحل TEST G.
4. **Record Store في SQLite** مع Record UID ثابت كنموذج للتحرير والفحص والمطابقة؛ الكتابة للملف عند Checkpoint/Commit.
5. **العمليات الهيكلية عبر Reference Shifter داخلي مع Gate يمنع** أي عملية تمس خصائص غير مدعومة.
6. **لا إعادة حساب للصيغ**؛ `fullCalcOnLoad=1` + وسم القيم المخزنة بأنها قديمة.
7. **AG Grid Community (MIT) بنموذج Infinite Row Model** خلف `GridAdapter`، مع منع ميزات Enterprise.
8. قاعدة `catalog.db` + قاعدة SQLite لكل مساحة عمل (WAL، FK، Single Writer، Alembic ببيئتين).
9. أمن محلي: `127.0.0.1` فقط، فحص Host/Origin، Token لكل تشغيل، CSRF، CSP.
10. Desktop: Tauri 2 + PyInstaller onedir يُشغَّل من Rust + Windows Job Object + **WebView2 offlineInstaller**.
11. Python 3.13 / **Node 24 LTS** / **TypeScript 6.0.3** / `@hey-api/openapi-ts`.
12. تطبيع عربي داخلي (رفض PyArabic GPL)، مع فصل تطبيع المطابقة عن اقتراحات التنظيف.
13. نموذج درجة مطابقة مدرك للتغطية (Coverage) لا يمنح ثقة زائفة من الحقول الناقصة، مع Blocking.
14. سجل تدقيق Append-only بـ Triggers وسلسلة Hash.
15. المهام الطويلة بـ Job Runner داخلي + Polling (WebSocket مؤجل).

---

## 5. المخاطر التقنية المكتشفة

| # | الخطر | الشدة | الحالة / التخفيف |
|---|---|---|---|
| R-01 | قبول Excel للملفات المرقعة جراحياً (inlineStr، حذف calcChain، fullCalcOnLoad) غير مُثبت | **عالية** | تحقق يدوي مبكر على Excel 365 (EV-01..03) في Phase 3 |
| R-02 | openpyxl يُتلف المصنفات عند الحفظ (مُثبت بالتجربة) | **عالية** | تم تجنبه بقرار ADR-007 |
| R-03 | الإزاحة الصحيحة للمراجع في العمليات الهيكلية معقدة | **عالية** | Gate صارم، نطاق V1 محدود (Append + Delete)، اختبارات مقابل Excel |
| R-04 | تعديل خلية تعتمد عليها صيغ يترك قيماً مخزنة قديمة (مُثبت) | متوسطة | ADR-010 |
| R-05 | Node 20 في البيئة غير متوافق مع أدوات الاختبار المختارة | متوسطة | Node 24 LTS في Phase 1 |
| R-06 | TypeScript 7 غير متوافق مع typescript-eslint؛ openapi-typescript غير متوافق مع TS 6 | منخفضة | TS 6.0.3 + @hey-api/openapi-ts (قبل 1.0 ⇒ تثبيت دقيق) |
| R-07 | ميزات شبكة أساسية (نسخ نطاقات، قائمة سياق، بحث) Enterprise في AG Grid | متوسطة | بناء داخلي محدود؛ احتياطي react-data-grid |
| R-08 | WebView2 الافتراضي يحتاج إنترنت أثناء التثبيت | متوسطة | `offlineInstaller` (+~127MB للمثبت) |
| R-09 | بناء Desktop يتطلب Windows؛ البيئة الحالية Linux بلا Rust | متوسطة | CI على Windows من Phase 1 |
| R-10 | أداء 500 ألف سجل (حجم SQLite، زمن الاستيراد) غير مقاس | متوسطة | قياس مرجعي في Phase 3 قبل البناء فوقه |
| R-11 | Fixtures المولدة بالمكتبات لا تمثل ملفات Excel الحقيقية | **عالية** | Golden fixtures من Excel وملفات حقيقية مُجهلة |
| R-12 | PDF عربي | منخفضة | طباعة HTML؛ يُتحقق من WebView2 |
| R-13 | تراخيص: PyArabic (GPL)، Nuitka (AGPL حسب PyPI)، Handsontable (تجاري)، python-bidi (LGPL) | منخفضة بعد القرار | مرفوضة/غير مستخدمة؛ فحص تراخيص آلي في CI |
| R-14 | الأرقام الطويلة المخزنة كأرقام فقدت دقتها في المصدر نفسه | متوسطة | كشف وتحذير؛ لا ادعاء استعادة |
| R-15 | ملفات CSV بترميز Windows-1256 قد تُكشف خطأً | منخفضة | تأكيد المستخدم عند انخفاض الثقة |

---

## 6. المكتبات المختارة (ملخص)

- **Backend:** FastAPI 0.165.0، Uvicorn 0.55.0، Pydantic 2.14.4، SQLAlchemy 2.1.9، Alembic 1.20.1، lxml 6.2.1، defusedxml 0.7.1، openpyxl 3.1.5 (قراءة/تحقق فقط)، XlsxWriter 3.3.5 (تقارير جديدة)، python-calamine 0.10.0 + xlrd 2.0.2 (XLS)، pandas 3.1.2 (تحليل فقط)، RapidFuzz 3.14.6، charset-normalizer 3.5.3، python-ulid 4.2.0، structlog 26.1.0، orjson 3.13.0، PyInstaller 6.22.3.
- **Frontend:** React 19.3.1، TypeScript 6.0.3، Vite 8.4.0، Tailwind 4.3.5، shadcn/ui (CLI 4.23.1، RTL)، radix-ui 1.8.1، lucide-react 1.84.0، Zustand 5.1.0، TanStack Query 5.108.4، AG Grid Community 36.3.0، react-router 8.5.3، i18next 27.2.10، zod 4.6.7، Fontsource (OFL).
- **اختبارات:** pytest 9.2.0، hypothesis، pytest-socket، schemathesis، import-linter، Vitest 5.1.2، Testing Library 16.3.3، Playwright 1.65.1، axe-core.
- **Desktop:** Tauri 2.13.0، tauri-plugin-dialog 2.9.0، tauri-plugin-single-instance 2.5.5، windows crate (Job Objects).

كل التراخيص في مسار التشغيل: MIT / BSD / Apache-2.0 / ISC / PSF / OFL / MPL-2.0 (orjson جزئياً). أدوات التطوير MPL-2.0 (hypothesis، axe) لا تُشحن.

---

## 7. القيود المعروفة

1. لا إعادة حساب للصيغ — القيم المخزنة قد تكون قديمة حتى يُفتح الملف في Excel.
2. XLS قراءة فقط؛ XLSB/ODS/Strict/المشفرة غير مدعومة في V1.
3. العمليات الهيكلية تُمنع على الأوراق التي تحتوي خصائص غير مدعومة في نطاقها (Sparklines، x14، تعليقات VML، Drawings مرتبطة، Pivot، Slicers، External links، Array formulas…).
4. الإدراج في منتصف البيانات غير مدعوم في V1 (الإلحاق فقط).
5. تعديل خلية Rich Text يفقد التنسيق الجزئي (بتحذير)؛ تعديل الخلية الرئيسية لـ Shared Formula ممنوع.
6. لا إنشاء أنماط جديدة في V1 (لا تعديل `styles.xml`).
7. مستخدم محلي واحد؛ لا صلاحيات منفصلة.
8. في وضع Web لا يُعرف مسار الملف الأصلي لدى المستخدم ولا يمكن اختيار مجلد حفظ من المتصفح.
9. PDF عبر الطباعة من الواجهة وليس توليداً في الخادم.
10. لا ادعاء لأي حفاظ على خاصية قبل وجود اختبار آلي + تحقق يدوي على Excel حيث يلزم.

---

## 8. الخطوات المطلوبة لاعتماد الانتقال إلى Phase 1

1. **مراجعة واعتماد** `TECHNICAL_DECISIONS.md` (ADR-001…031) — أو طلب تعديل قرارات محددة.
2. **الإجابة على الأسئلة المفتوحة** `SRS.md §10` (Q-01…Q-12)، وخصوصاً: Q-02 (نوع التوزيع/الترخيص)، Q-05 (الجهاز المرجعي والأحجام)، Q-06 (Golden fixtures + Excel 365)، Q-12 (البند 4 الفارغ).
3. **الالتزام بموارد التحقق:** جهاز Windows 10/11 مع Excel 365 + ملفات حقيقية مُجهلة (≥ 15 ملفاً متنوعاً).
4. **اعتماد بيئة التطوير:** Node 24 LTS، Python 3.13، Rust stable + MSVC على Windows، وتوفير CI على Windows (GitHub Actions أو بديل).
5. **اعتماد معايير خروج Phase 1** كما في `IMPLEMENTATION_ROADMAP.md`.
6. بعد الاعتماد: تحديث حالة المستندات من "Proposed" إلى "Accepted" وبدء Phase 1.

---

## 9. ملفات Phase 0

```
dataguard-excel/
├── docs/
│   ├── SRS.md
│   ├── ARCHITECTURE.md
│   ├── DATABASE.md
│   ├── API_CONTRACTS.md
│   ├── EXCEL_PRESERVATION.md
│   ├── TESTING_STRATEGY.md
│   ├── IMPLEMENTATION_ROADMAP.md
│   ├── TECHNICAL_DECISIONS.md
│   └── PHASE0_REPORT.md
└── spikes/phase0/
    ├── README.md
    ├── make_fixture.py · roundtrip_openpyxl.py · surgical_patch.py
    ├── structural_ops_openpyxl.py · perf_indicative.py · full_load_memory.py
    └── out/ (spike_results.txt + 3 ملفات xlsx ناتجة)
```
