# DataGuard Excel — Testing & Data Integrity Strategy

| البند | القيمة |
|---|---|
| الحالة | خطة — **لم يُنفذ أي اختبار للمنتج بعد** (لا يوجد كود منتج في Phase 0) |
| ما نُفذ فعلاً في Phase 0 | تجارب استكشافية (Spikes) فقط — `spikes/phase0/` — وليست جزءاً من مجموعة الاختبارات |

---

## 1. المبادئ

1. **سلامة البيانات أولاً**: اختبارات A–J إلزامية وحاجزة (Blocking) لكل إصدار ولكل PR يمس Excel/العمليات/المعاملات.
2. **لا Mock لمسارات Excel الحرجة**: اختبارات الحفظ والتحقق تعمل على ملفات حقيقية على القرص.
3. **ملفات Excel حقيقية**: إلى جانب الملفات المولدة برمجياً، مجموعة **Golden** محفوظة من Microsoft Excel نفسه.
4. **القياس قبل الوعد**: أهداف الأداء تُعتمد بعد القياس على جهاز مرجعي (NFR-03).
5. **لا تقرير "نجاح" دون مخرجات**: كل تشغيل CI يحفظ تقارير JUnit/coverage/Playwright كـ Artifacts.

---

## 2. هرم الاختبارات والأدوات

| الفئة | الأداة | النطاق | المكان |
|---|---|---|---|
| Unit | pytest + hypothesis | Domain rules (تطبيع، تحقق، درجات مطابقة)، value objects، مُحلل المراجع، ReferenceShifter | `backend/tests/unit` |
| Integration | pytest | Repositories + SQLite حقيقي، Vault، Patch Writers على ملفات، Job Runner، Commit Coordinator | `backend/tests/integration` |
| API | pytest + httpx TestClient + schemathesis | كل نقطة نهاية: نجاح/أخطاء/Problem Details/If-Match/Idempotency/أمن Host-Origin | `backend/tests/api` |
| Round-trip Excel | pytest | Manifest قبل/بعد لكل Fixture × كل نوع عملية | `backend/tests/roundtrip` |
| Data integrity (A–J) | pytest (+ Playwright لـ J) | §5 | `backend/tests/integrity` |
| UI (component) | Vitest 5 + React Testing Library + jsdom | مكونات وhooks، حالات تحميل/خطأ، RTL | `apps/web/tests` |
| E2E | Playwright 1.65 | سيناريوهات المستخدم الكاملة على الخادم الحقيقي (Web mode) | `e2e/` |
| Accessibility | @axe-core/playwright | الصفحات الرئيسية؛ عدم الاعتماد على اللون وحده | `e2e/a11y` |
| Offline | pytest-socket + Playwright route guard + فحص dist | §6 | `backend/tests/offline`, `e2e/offline` |
| Performance | pytest-benchmark + psutil | §7 | `backend/tests/performance` (يدوي/ليلي) |
| Architecture | import-linter | حدود الطبقات | CI |
| Desktop smoke | Playwright/WebDriver على WebView2 أو سكربت PowerShell | الإقلاع، Health، إغلاق يقتل الخادم، Dialog | Windows CI (Phase 12) |

**أهداف التغطية (مقترحة):** Domain ≥ 90% أسطر/فروع؛ infrastructure/excel ≥ 85%؛ الإجمالي Backend ≥ 80%؛ Frontend features ≥ 70%. التغطية لا تُغني عن اختبارات A–J.

---

## 3. اختبارات الخصائص (Property-based) — Hypothesis

| الخاصية | الوصف |
|---|---|
| Idempotence | `normalize(normalize(x)) == normalize(x)` لكل قاعدة تطبيع |
| No-op safety | قاعدة معطلة لا تغير أي قيمة |
| Preservation of line breaks | `collapse_spaces` لا يحذف `\n` داخل النص متعدد الأسطر |
| Missing-data monotonicity | جعل حقل فارغاً **لا يرفع** الدرجة ولا التصنيف أبداً |
| Symmetry | `score(a,b) == score(b,a)` للمقارنات المتماثلة |
| Exact requires full coverage | لا `exact` إذا كان أي حقل ناقصاً |
| Conflict override | اختلاف حقل `conflict_if_different` الحاضر ⇒ ليس `exact/high/medium` |
| Reference shift round-trip | `shift(delete r) ∘ shift(insert r)` يعيد المراجع غير المتأثرة كما هي |
| CellValue codec | `decode(encode(v)) == v` لكل الأنواع بما فيها أرقام 17 خانة |
| Address codec | `ref → (row,col) → ref` لكل العناوين حتى `XFD1048576` |

---

## 4. ملفات الاختبار (Fixtures)

### 4.1 مولدة برمجياً (حتمية — `scripts/gen_fixtures.py`)

تُولد بـ XlsxWriter و openpyxl (للقراءة فقط عند الحاجة) وأحياناً XML يدوي، ببذرة ثابتة:

| Fixture | المحتوى |
|---|---|
| `normal_students.xlsx` | بيانات سليمة (معرف، اسم رباعي، هاتف، قسم، مبلغ، تاريخ) |
| `empty_cells.xlsx` | خلايا فارغة في أعمدة إلزامية + صفر حقيقي مقابل فارغ |
| `incomplete_names.xlsx` | أسماء ثنائية/ثلاثية/رباعية + أسماء مركبة (عبد الله، أبو بكر، عبدالرحمن) |
| `hamza_variants.xlsx` | أحمد/احمد/إبراهيم/ابراهيم/آمنة/امنة، ى/ي، ة/ه، تطويل، تشكيل |
| `spaces_invisible.xlsx` | مسافات متعددة، NBSP (U+00A0)، U+200B/200C/200D/200E/200F، U+202A–202E، U+2066–2069، BOM، نص متعدد الأسطر |
| `duplicates_exact.xlsx` | تكرار تام داخل ورقة وبين ورقتين |
| `duplicates_approx.xlsx` | تكرار تقريبي (همزات، مسافات، ترتيب أجزاء) + أسماء متشابهة لأشخاص **مختلفين** (معرفات مختلفة) |
| `conflicts.xlsx` | نفس المعرف بأسماء/هواتف مختلفة |
| `cols_renamed_a.xlsx` / `cols_renamed_b.xlsx` | نفس البيانات بأسماء أعمدة وترتيب مختلفين وورقة مختلفة |
| `formulas.xlsx` | صيغ عادية، عبر الأوراق، مطلقة/نسبية، shared formula، array formula، أسماء معرفة |
| `merged_hidden.xlsx` | دمج، صفوف/أعمدة مخفية، ارتفاعات/عروض مخصصة |
| `styles_formats.xlsx` | خطوط، تعبئة، حدود، محاذاة، تنسيقات أرقام/تواريخ/نسب، معرفات بتنسيق `@` و `00000` |
| `tables_filters.xlsx` | Excel Table + AutoFilter + DV + CF (عادي و x14) |
| `unsupported_features.xlsx` | Sparklines، تعليقات، صور، مخطط، Pivot (حيث يمكن توليده) |
| `long_numbers.xlsx` | معرفات 16–20 رقماً كنص وكرقم |
| `dates_mixed.xlsx` | تواريخ تسلسلية، نصوص بتنسيقات متعددة، `date1904=true` |
| `macro.xlsm` | `vbaProject.bin` ثابت (ملف ثنائي من مصدر Golden) |
| `legacy.xls` | ملف XLS (من مصدر Golden — لا يمكن توليده بالمكتبات المختارة) |
| `csv_*.csv` | UTF-8، UTF-8-BOM، UTF-16LE، Windows-1256، فاصل `;`، حقول متعددة الأسطر، CRLF/LF |
| `large_10k/100k/500k.xlsx` | تُولد عند الطلب (لا تُحفظ في git) |
| `malicious_*.xlsx` | Zip bomb صغير، مسار `../`، XXE، ملف مشفر، امتداد مزيف |
| `corrupt_*.xlsx` | Zip مقطوع، XML غير صالح |

### 4.2 Golden fixtures (محفوظة من Microsoft Excel — **مطلوبة من صاحب المشروع أو تُنشأ على جهاز Windows**)

السبب: الملفات المولدة بالمكتبات لا تمثل بنية الملفات التي يحفظها Excel (ترتيب العناصر، `mc:Ignorable`، `x14ac`، `xr:uid`، calcChain، شكل shared formulas…). المطلوب ≥ 15 ملفاً، تشمل ملفات عربية حقيقية مُجهلة (Anonymized) من بيئة الاستخدام الفعلية، و XLSM و XLS، وملفات مصدرة من أنظمة أخرى، ومن LibreOffice و Google Sheets.

---

## 5. اختبارات سلامة البيانات الإلزامية (A–J)

> كل اختبار يعمل على **كل** Fixture مناسب (Parametrized)، ويُشغّل في CI لكل PR. الفشل = منع الدمج.

| ID | الهدف | الخطوات | التأكيدات (Assertions) |
|---|---|---|---|
| **A** | الأصل لا يتغير | حساب sha256 لملف المستخدم ← استيراد ← فحص كامل ← تحقق/تنظيف/مطابقة ← تعديل ← Commit ← تصدير | sha256 ملف المستخدم ونسخة الـ Vault **مطابقان** للأصل؛ `mtime` لملف المستخدم لم يتغير؛ الـ Vault للقراءة فقط؛ (Desktop) لم يُفتح الملف بوضع كتابة (مراقبة عبر غلاف `open` في الاختبار) |
| **B** | تعديل خلية لا يمس غيرها | `cell_set` على خلية ← Commit | Diff الـ Manifest: جزء الورقة فقط (± `workbook.xml` لـ calcPr)؛ بصمات كل الصفوف عدا صف الهدف متطابقة؛ داخل الصف كل الخلايا الأخرى متطابقة؛ كل الأجزاء الأخرى متطابقة **بايتياً** |
| **C** | الخلية المعدلة تحتفظ بنمطها | تعديل خلايا منسقة (رقم مالي، تاريخ، نص بحدود وتعبئة) | `s` قبل = بعد؛ `numFmt` محفوظ؛ `styles.xml` متطابق بايتياً؛ القيمة الجديدة صحيحة النوع |
| **D** | نقل سجل دون فقد/تكرار | `row_move` سجل من ورقة/ملف إلى آخر ← Commit | عدد السجلات: المصدر −1، الهدف +1؛ مجموعة بصمات (كل السجلات الأخرى) في المصدر والهدف مطابقة لما قبل؛ قيم السجل المنقول مطابقة؛ لا ظهور مزدوج لـ `record_uid` كـ active؛ المراجع المزاحة صحيحة |
| **E** | الدمج يتبع المصدر المعتمد | `merge_records` مع `fieldSources` مختلط (يسار/يمين/مخصص) | كل حقل في السجل الرئيسي = المصدر المحدد بالضبط؛ السجل الثانوي حسب `secondaryAction`؛ محاولة دمج بحقل مختلف غير محسوم ⇒ `UNRESOLVED_CONFLICT` ولا تغيير |
| **F** | حذف ثم تراجع | `row_delete` ← (أ) Undo قبل Commit؛ (ب) Commit ثم Undo (تعويضي) ثم Commit | بعد التراجع: بصمات كل الصفوف مطابقة لما قبل الحذف (الموقع والقيم والنمط وارتفاع الصف)؛ المراجع المزاحة عادت؛ سجل التدقيق يحتوي الحدثين |
| **G** | معاملة بين مصنفين + فشل | `row_transfer` A→B ← حقن فشل عند كل نقطة: `after_prepare_A`, `after_prepare_B`, `before_commit_point`, `after_promote`، + قتل العملية (subprocess kill) في منتصف Commit ثم إعادة الإقلاع | بعد الفشل/Recovery: مؤشرا A و B على الإصدارات السابقة؛ ملفاتهما sha256 مطابقة لما قبل؛ Record Store مطابق لما قبل؛ لا ملفات staging يتيمة؛ `commit_transactions` = `aborted`؛ عند النجاح: الاثنان تقدما معاً |
| **H** | البنية قبل/بعد التصدير | تصدير مصنف مصحح | Manifest الناتج = Manifest المصدر + الفروقات المتوقعة فقط (أوراق، ترتيب، أسماء، دمج، CF، DV، جداول، أسماء معرفة، خصائص، أجزاء) |
| **I** | الصيغ سليمة | تعديل خلايا تعتمد عليها صيغ + خلايا مجاورة لصيغ + Commit + تصدير | كل `<f>` موجود ومطابق نصاً؛ لا خلية صيغة تحولت إلى قيمة؛ `fullCalcOnLoad=1`؛ القيم المخزنة القديمة موسومة `stale` في API |
| **J** | التشغيل دون إنترنت | (1) Backend: pytest-socket يمنع أي اتصال غير loopback لكل المجموعة. (2) Playwright: `context.route('**', …)` يرفض أي طلب لغير `127.0.0.1` ويفشل الاختبار إن حدث؛ تنفيذ السيناريو الكامل (استيراد ← فحص ← تحقق ← تنظيف ← مطابقة ← دمج ← Undo ← تصدير). (3) فحص `dist/` بحثاً عن `http(s)://` خارجي في JS/CSS/HTML. (4) Desktop: تشغيل على جهاز Windows **بلا شبكة** (محول معطل) — يدوي موثق | صفر طلبات خارجية؛ كل الوظائف الأساسية تعمل؛ الخطوط والأيقونات محلية |

اختبارات سلامة إضافية:

| ID | الهدف |
|---|---|
| K | مطابقة مزدوجة: تشغيل المطابقة مرتين على نفس البيانات ⇒ نتائج متطابقة (حتمية) |
| L | لا دمج/حذف تلقائي: أي تشغيل مطابقة/تكرار لا ينشئ عمليات |
| M | اقتراح قديم: تعديل خلية بعد توليد اقتراح تنظيف ⇒ `STALE_PROPOSAL` |
| N | التزامن: طلب بـ revision قديم ⇒ 412 ولا تغيير |
| O | سجل التدقيق: محاولة UPDATE/DELETE مباشرة على `audit_logs` تفشل؛ التحقق من السلسلة يكتشف العبث |
| P | تصدير فاشل (قرص ممتلئ محاكى/مسار غير صالح/فشل تحقق) ⇒ لا ملف نهائي جزئي في المسار الهدف |
| Q | استرداد بعد انقطاع: قتل الخادم أثناء استيراد/تحقق/Commit ⇒ إعادة الإقلاع تعرض حالة متسقة وقابلة للمتابعة |
| R | CSV: ملف بعد تعديل سطر واحد — كل الأسطر الأخرى متطابقة بايتياً؛ الترميز و BOM ونهايات الأسطر محفوظة |

---

## 6. استراتيجية Offline

| الطبقة | الآلية |
|---|---|
| Python tests | `pytest --disable-socket --allow-hosts=127.0.0.1` افتراضياً لكل المجموعة |
| Build | `scripts/check_offline_dist.py`: يفشل إن وُجد URL خارجي في أصول `dist` (قائمة استثناءات صريحة لنصوص الترخيص/التعليقات) أو `@import url(http` أو `<link href="http` |
| Runtime CSP | اختبار API يتحقق من Header الـ CSP في وضع Web، و `tauri.conf.json` في Desktop |
| E2E | حارس Playwright على كل الطلبات |
| Dependencies | فحص أن `package.json` لا يحتوي حزم Telemetry/Analytics؛ تعطيل Telemetry لأدوات البناء غير مطلوب للتشغيل لكنه يُوثق |
| Desktop | فحص يدوي موثق بلا شبكة + التحقق من أن المثبت لا يحاول تنزيل WebView2 (`offlineInstaller`) |

---

## 7. الأداء

| الحجم المرجعي | المقاييس |
|---|---|
| 10k، 100k، 500k سجل × 10–20 عموداً | زمن الاستيراد الكامل، ذروة الذاكرة، حجم `workspace.db`، زمن أول كتلة للشبكة (p50/p95)، زمن التحقق (10 قواعد)، زمن المطابقة (profile 4 حقول) مع عدد المقارنات بعد Blocking، زمن Commit لتعديل 1 / 1,000 خلية، زمن التصدير |

- **الجهاز المرجعي**: يجب أن يحدده صاحب المشروع (مثال مقترح: Windows 11، 4 أنوية، 8GB RAM، SSD).
- مؤشرات Phase 0 (بيئة 2 vCPU / 1.9GB Linux — **ليست مرجعية**): قراءة 100k صف بـ lxml ≈ 3.2 ث / 20–25MB؛ RapidFuzz cdist 5,000×5,000 ≈ 2 ث.
- الواجهة: لا مهمة > 50ms في الخيط الرئيسي عند التمرير (Playwright trace)؛ الشبكة تعرض 500k صف دون تحميلها كلها (عدد عقد DOM ثابت تقريباً).
- عتبات القبول تُكتب في هذا الملف بعد أول قياس مرجعي (Phase 3/6) وتصبح اختبارات انحدار ليلية (±20%).

---

## 8. بوابات CI لكل مرحلة

| البوابة | المحتوى | حاجزة؟ |
|---|---|---|
| Lint/Type | ruff، mypy (strict للـ domain)، eslint، tsc | نعم |
| Architecture | import-linter؛ منع `ag-grid-enterprise`؛ منع `to_excel/read_excel` | نعم |
| Unit + Integration + API | pytest، vitest | نعم |
| Integrity A–I + K–R | pytest integrity | نعم (من Phase 3 فما بعد حسب توفر الوحدات) |
| Contracts | إعادة توليد OpenAPI + diff + schemathesis | نعم |
| E2E + Offline (J) | Playwright | نعم من Phase 4 |
| Performance | ليلي | لا (تحذير عند انحدار) |
| Windows build + smoke | Windows runner | نعم من Phase 12 |
| Excel manual verification | `EXCEL_PRESERVATION.md §10` | نعم لإصدار الإنتاج |

---

## 9. مصفوفة التتبع (مختصرة)

| المتطلب | الاختبارات |
|---|---|
| FR-01 | API files، A، Q، malicious/corrupt fixtures |
| FR-02 | Manifest unit/integration، round-trip، H |
| FR-03 | E2E grid، locate/navigate API، performance UI |
| FR-04 | Hypothesis تطبيع، M، E2E تنظيف |
| FR-05 | Unit لكل قاعدة، API validation |
| FR-06/07 | Hypothesis درجات، K، L، دقة/استرجاع على fixtures معلمة (labeled pairs) |
| FR-08 | E، API reconciliation، E2E |
| FR-09 | B، C، D، E، F |
| FR-10 | F، G، Q |
| FR-11 | B، C، H، I، round-trip، EV-01..06 |
| FR-12 | H، P |
| FR-13 | Unit للمؤشرات (تعريف كل مؤشر)، E2E dashboard |
| FR-14 | O، تحقق أن كل عملية تنتج حدث تدقيق |
| NFR-01 | J |
| NFR-02 | أمن API (Host/Origin/Token/CSRF)، malicious fixtures، path guard |
| NFR-03 | §7 |
| NFR-04 | G، P، Q |
| NFR-05 | axe، اختبارات لوحة المفاتيح، RTL snapshot |
| NFR-06 | import-linter، coverage |
