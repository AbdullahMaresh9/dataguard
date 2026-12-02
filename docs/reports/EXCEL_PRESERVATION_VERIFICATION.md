# تقرير التحقق من الحفاظ على ملفات Excel

**نوع الوثيقة:** وثيقة هندسية للتسليم (معيار خروج المرحلة 8). ليست ميزة في التطبيق.
**التاريخ:** 2026-12-02. **الإصدار المختبَر:** فرع العمل بعد إيداع المرحلة 8.
**بيئة التحقق الآلي:** Linux sandbox، Python 3.13، openpyxl/lxml (قراءة فقط)، Chromium headless للواجهة.

**الحدود:**
- لم يُفتح أي ملف ناتج في Microsoft Excel، ولم يُشغَّل شيء على Windows.
- كل ما في هذا التقرير مثبت آلياً على ملفات مولّدة (XlsxWriter، وحزمة مكتوبة يدوياً تحاكي بنية Excel).
- البنود التي لا يحكم فيها إلا Excel نفسه (EV-01/02/03/05) لها ملفات جاهزة وبروتوكول في §6، ونتيجتها **معلّقة**.

---

## 1. ما الذي يُضمن، وكيف

التطبيق لا يعيد إنشاء المصنف أبداً. تعديل الخلية «جراحي»: يُعاد كتابة جزء XML الورقة المعدلة وحده، بنسخ متدفق لكل ما عدا الخلايا المستهدفة. باقي أجزاء الحزمة تُنسخ كما هي بايتاً ببايت.

التصدير (المرحلة 8) **نسخة بايتية من آخر إصدار محفوظ**. لا يعيد الكتابة، ويُعاد التحقق منه **مستقلاً** قبل التسليم:

| الفحص (`verification.checks`) | ما يثبته |
|---|---|
| `sha256_matches_version` | الملف الناتج مطابق SHA-256 للإصدار المحفوظ. يكشف تلف ملف الإصدار على القرص أيضاً. |
| `csv_decodes` | (CSV) الملف يُقرأ بترميزه ولهجته الأصليين. |
| `container_safe` | الحزمة تجتاز فحوص الأمان نفسها التي يجتازها أي ملف مستورد: Zip bomb، المسارات، XXE، التوقيع. |
| `manifest_equal` | Manifest جديد يُبنى من الملف الناتج، ويساوي Manifest الإصدار المخزن عند حفظه. يشمل: الأجزاء وترتيبها وبصماتها، العلاقات، الأوراق، الأسماء المعرّفة، الأنماط، الدمج، CF، DV، الجداول، الحماية، بصمات الصفوف. |
| `vba_preserved` | (XLSM) `hasVba` كما هو، والامتداد ونوع المحتوى macro-enabled. |
| `independent_reopen` | الملف يُفتح بقارئ مستقل (openpyxl قراءة فقط) بكل أوراقه. |
| `written` · `sheets` · `cell_values` | (XLS ⇒ XLSX بالقيم فقط) كل ورقة موجودة، وكل قيمة خلية تساوي المصدر. |

النشر ذري:
1. يُكتب ملف مؤقت `.<name>.<hex>.tmp` في مجلد الوجهة نفسه، ويُسجَّل مساره في `export_jobs.temp_relpath`.
2. يُتحقق من SHA-256 الملف المؤقت.
3. يُنشر بـ `os.link` ثم حذف المؤقت. هذا لا يستبدل ملفاً موجوداً أبداً، ويفشل إن ظهر الاسم أثناء التصدير. أما الاستبدال المؤكد صراحة فيستخدم `replace`.
4. أي فشل يحذف المؤقت. انقطاع العملية يُنظَّف عند إعادة فتح المساحة (`EXPORT_INTERRUPTED`).

الملف الأصلي في الـ Vault والإصدارات المحفوظة لا تُفتح للكتابة إطلاقاً.

---

## 2. اختبارات السلامة الإلزامية للمرحلة

### H: البنية قبل/بعد التصدير
`tests/integrity/test_export_integrity.py::test_h_exported_structure_equals_source_plus_expected_diffs`، على 5 ملفات:
- `tables_filters`: جدول، DV، CF عادي، data bar من x14، autofilter، ورقة محمية.
- `merged_hidden`: دمج، صفوف وأعمدة مخفية، ارتفاع مخصص.
- `unsupported_features`: تعليق VML، sparkline، مخطط، ارتباط تشعبي.
- `dates_1904`.
- `long_numbers`.

المسار: استيراد ← تعديل ← حفظ ← تصدير ← تنزيل. ثم التأكيدات التالية:
- التنزيل = ملف الإصدار بايتاً ببايت.
- `workbook` (أوراق، ترتيب، حالة، أسماء معرفة، كل شيء عدا `calcPr`)، و`features`، و`styles`: متساوية بين الأصل والناتج.
- لكل ورقة، كل مفاتيح الـ Manifest عدا الخلايا متساوية: الدمج، CF، DV، الجداول، autofilter، الارتباطات، الرسومات، الأعمدة والصفوف، العرض، الحماية.
- بصمات الصفوف: نفس مجموعة الصفوف. الصفوف المتغيرة هي **بالضبط** صفوف التعديلات. بصمات كل الأوراق الأخرى متطابقة.
- الأجزاء: نفس الأجزاء بنفس الترتيب. الأجزاء المتغيرة ⊆ {جزء الورقة المعدلة، `workbook.xml`، `sharedStrings.xml`}، وجزء الورقة متغير فعلاً. كل العلاقات متطابقة.

`test_h_unedited_file_exports_byte_identical_to_the_original`: مصنف لم يُعدَّل يُصدَّر مطابقاً بايتياً للأصل المرفوع.

### I: الصيغ سليمة
| الاختبار | التأكيد |
|---|---|
| `test_i_formulas_survive_export` | كل عنصر `<f>` في كل ورقة متطابق نصاً قبل/بعد: صيغ عادية، SUM، صيغة مصفوفة، اسم معرّف. `fullCalcOnLoad="1"`، و`formulaCount=8` في تقرير التحقق، وخلية الصيغة التابعة موسومة `stale` في API. |
| `test_i_calc_chain_kept_when_no_formula_cell_changes` | تعديل B2 (مُدخل لصيغة D2): `calcChain.xml` وعلاقته و Override متطابقة بايتياً. |
| `test_i_calc_chain_removed_with_its_relationship_when_a_formula_becomes_a_value` | D6 (`=SUM`) ⇒ قيمة: `calcChain.xml` وعلاقته و Override حُذفت. `fullCalcOnLoad="1"`. باقي الصيغ (D2 المشتركة) كما هي. |
| `test_i_shared_formulas_master_blocked_dependent_unshared` | الخلية الرئيسية للصيغة المشتركة D2:D4 ⇒ `409 PRESERVATION_RISK_BLOCKED` (`SHARED_FORMULA_MASTER`) حتى مع إقرار. التابعة D3 ⇒ `409 CONFIRMATION_REQUIRED` مع `SHARED_FORMULA_DEPENDENT`، ثم بعد الإقرار تصبح `<f>B3*3</f>` مستقلة. الرئيسية `<f t="shared" ref="D2:D4" si="0">` والتابعة الأخرى D4 بايتياً. |
| `test_i_array_formula_range_is_blocked` | خلية داخل نطاق صيغة مصفوفة ⇒ `ARRAY_FORMULA` محظور. |

### P: فشل التصدير لا يترك ملفاً جزئياً
| الاختبار | الحقن | التأكيد |
|---|---|---|
| `test_p_disk_full_while_publishing_leaves_no_partial_file` | `ENOSPC` بعد كتابة ثلث الملف المؤقت في مجلد الوجهة | `failed`، `EXPORT_TARGET_INVALID {reason: disk_full}`، مجلد الوجهة و`staging/` فارغان، حدث `export.failed` بنتيجة `failure`. |
| `test_p_disk_full_while_staging_leaves_nothing` | `ENOSPC` أثناء النسخ إلى `staging/` (تنزيل ومجلد) | لا شيء في الوجهة ولا في `staging/` ولا في `exports/`. |
| `test_p_invalid_export_folder_fails_cleanly` | المجلد المضبوط أصبح ملفاً عادياً | `EXPORT_TARGET_INVALID`، الملف الموجود لم يُلمس. |
| `test_p_damaged_version_fails_verification_and_publishes_nothing` | ملف الإصدار تلف على القرص | `EXPORT_VERIFICATION_FAILED {check: sha256_matches_version}`، لا شيء منشور في الوضعين. |
| `test_p_manifest_mismatch_fails_verification` | Manifest الناتج يختلف (دمج «مفقود») | `EXPORT_VERIFICATION_FAILED {check: manifest_equal, paths: ["/sheets[0]/mergeCells[len]"]}`، لا شيء منشور. |
| `test_p_name_taken_during_the_export_is_not_overwritten` | ملف بالاسم نفسه يظهر بين التحقق والنشر | `CONFIRMATION_REQUIRED`، ملف الطرف الآخر سليم، لا مؤقت متبقٍ. |
| `test_p_power_cut_during_publish_recovers` | عملية فرعية تُقتل (`os._exit`) في منتصف كتابة الملف المؤقت | قبل الاسترداد: مؤقت جزئي **ولا ملف نهائي**، والحالة `verifying`. بعد إعادة الفتح: لا مؤقت ولا staging، والحالة `failed` مع `EXPORT_INTERRUPTED`، وتصدير جديد ينجح. |
| نقاط الحقن `export_after_verify`, `export_before_publish` | `DATAGUARD_TEST_CRASH_AT` (وضع الاختبار فقط) | مسجلة في `EXPORT_FAULT_POINTS` ومقبولة في التحقق من نقاط الحقن. |

---

## 3. XLSM والماكرو (الجانب الآلي من EV-05)

`test_xlsm_vba_and_signature_bytes_survive_edit_save_export`: XLSM فيه `vbaProject.bin`، ثم `vbaProjectSignature.bin` مربوط كما يربطه Excel (علاقة من `vbaProject.bin` + Override). المسار: تعديل ← حفظ ← تصدير XLSM. التأكيدات:
- `vbaProject.bin` و`vbaProjectSignature.bin` و`xl/_rels/vbaProject.bin.rels` و`[Content_Types].xml`: متطابقة بايتياً.
- نوع المحتوى `application/vnd.ms-excel.sheet.macroEnabled.main+xml` موجود.
- نفس الأجزاء. المتغير ⊆ {الورقة، workbook.xml}. `vba_preserved` في تقرير التحقق.
- طلب تصدير XLSM بصيغة `xlsx` ⇒ `422 {reason: format_not_allowed, expected: "xlsm"}` (`test_exports_api`).
- لا تنفيذ: اختبارات معمارية تمنع استيراد أي وحدة COM/automation (`win32com`، `pythoncom`، `comtypes`، …) في الكود، وتتحقق في عملية منفصلة أنها غير محمّلة بعد استيراد التطبيق.

**ما لا يثبته الاختبار الآلي:** أن Excel يقبل التوقيع بعد تعديل الخلايا. التوقيع يغطي مشروع VBA فقط، ونحن لا نلمسه، لكن الحكم لـ Excel. هذا هو EV-05.

## 4. XLS القديم (§7.4)
- `xls_converted`: XLSX جديد **بالقيم فقط**، مع تحذير صريح في الواجهة.
- يُتحقق من كل ورقة وكل قيمة خلية مقابل المصدر (`cell_values`). النص الذي يبدأ بـ `= + - @` يُكتب نصاً، ويُعدّ `sanitisedCells`.
- كاتب openpyxl هنا هو الاستثناء الموثق الوحيد لـ `save`. يحرسه اختبار معماري: الوحدة لا يستوردها إلا `export_writer`.
- `test_xls_round_trip_through_conversion`: كل قيمة ونوع يعود كما هو بعد إعادة الاستيراد.

## 5. Round trips (Golden)
`tests/roundtrip/test_export_roundtrip.py`، 17 حالة:
- 15 Fixture مولداً (XLSX وCSV بخمسة ترميزات/لهجات)، و`macro.xlsm` موقّع، وXLS عبر التحويل.
- المسار لكل ملف: استيراد ← تعديل خلية ← حفظ ← تصدير ← إعادة استيراد الملف المصدَّر.

التأكيدات:
- `exp.sha256` = sha256 الإصدار.
- Manifest الملف المصدَّر = Manifest الإصدار (`manifest_diff == []`).
- كل خلية مقروءة من الملف المصدَّر = قراءة المساحة، والخلية المعدلة تحمل القيمة الجديدة.
- الأصل المرفوع ونسخة الـ Vault بنفس sha256 (TEST A يشمل خطوة التصدير).

**ملفات Excel الحقيقية:** أي ملف يُوضع في `backend/tests/fixtures/golden_excel/` يدخل هذا الاختبار تلقائياً. المجلد فارغ حالياً. المطلوب (TESTING_STRATEGY §4.2) ≥ 15 ملفاً محفوظاً من Excel يقدمها صاحب المشروع. هذا أكبر فجوة متبقية في الإثبات: كل ما سبق على ملفات من XlsxWriter، وعلى حزمة واحدة مكتوبة يدوياً تحاكي Excel (`mc:Ignorable`، `x14ac`، `xr:uid`، shared formulas، calcChain، inlineStr، rich text).

---

## 6. بروتوكول التحقق اليدوي على Excel (EV-01/02/03/05)

**التحضير:**
- إنتاج الملفات: `cd backend && .venv/bin/python ../scripts/make_ev_files.py [OUT_DIR] [SIGNED_XLSM]`. الافتراضي `fixtures-out/ev/`.
- EV-03 وEV-05 يمران بمسار **التصدير** الفعلي (وظيفة تصدير متحقق منها، ثم نسخة التنزيل). EV-01/02 نسخ الإصدار المحفوظ.
- البيئة: Excel 365 على Windows. سجّل رقم الإصدار والبناء (File ← Account ← About Excel)، والإعدادات الافتراضية (Protected View مفعّل).

| # | الملف | الخطوات | النجاح | النتيجة |
|---|---|---|---|---|
| EV-01 | `ev01_text_number_date.xlsx` | فتح الملف | لا رسالة "We found a problem with some content". B3 نص عربي، E3 = 1234.5، F3 = 28/02/2025. RTL والتجميد والعرض والأنماط كالأصل. | ⏳ |
| EV-02 | `ev02_recalc_on_load.xlsx` | فتح ثم مقارنة قبل أي تعديل | D2 = 50، D6 = 630، Summary!B1/B2 = 630 فور الفتح (لا 20/600). | ⏳ |
| EV-02 | `ev02_formula_overwritten.xlsx` | فتح | لا رسالة إصلاح رغم حذف calcChain. D2 = 22، D6 = 999. | ⏳ |
| EV-03 | `ev03_calcchain_removed.xlsx` | فتح، ثم حفظ باسم جديد في Excel، ثم إغلاق وإعادة فتح | لا رسالة إصلاح في الفتحين. D2:D4 صيغ مشتركة سليمة (22/40/60 بعد الحساب). D6 = 999. Excel يعيد إنشاء calcChain عند الحفظ. | ⏳ |
| EV-03 | `ev03_calcchain_kept.xlsx` | فتح | لا رسالة إصلاح. D2 = 22، D6 = SUM محسوبة من جديد. | ⏳ |
| EV-05 | `ev05_macro_edited.xlsm` (من XLSM حقيقي يقدمه صاحب المشروع، يُفضَّل بمشروع VBA موقّع) | فتح، ثم تمكين المحتوى، ثم Developer ← Visual Basic ← Tools ← Digital Signature، ثم تشغيل ماكرو | يُفتح macro-enabled دون رسالة إصلاح. الوحدات كلها موجودة وتعمل. التوقيع ما زال «صالحاً» وباسم الموقّع نفسه. B2 في الورقة الأولى = "EV-05 edited". | ⏳ |

لكل بند: لقطة شاشة لنافذة Excel بعد الفتح، ولقطة لأي رسالة. تُسجَّل النتيجة في `docs/reports/EXCEL_VERIFICATION_<date>.md` بالجدول أعلاه (✅/❌ + ملاحظات + رقم إصدار Excel).

**إذا فشل بند:**
- EV-03 ❌: يُعاد النظر في حذف calcChain. البديل: إبقاؤه مع إزالة إدخالات الخلايا المحوّلة فقط. هذا الافتراض موسوم [ASSUMED] في TECHNICAL_DECISIONS §calcChain.
- EV-05 ❌ (توقيع غير صالح): يُفحص هل يتأثر التوقيع بتغيير `[Content_Types].xml` أو ترتيب أجزاء الـ Zip، ويُوثَّق قيد.

---

## 7. ما تغيّر في الكود بسبب هذا التحقق
- **خلل حقيقي أصلحه اختبار H على `dates_1904`:** كتابة **رقم** في خلية منسقة كتاريخ كانت تُفشل الحفظ بـ `SAVE_VERIFICATION_FAILED {check: target_value}`. السبب أن قارئ التحقق يفك الخلية كتاريخ. أصبح المقارن يقبل الرقم إذا طابق الرقم التسلسلي للتاريخ (`verifier.values_match`).
- **تحذير الخلية التابعة لصيغة مشتركة:** كان الكاتب يفكها إلى صيغة مستقلة دون تحذير. أصبح هناك `SHARED_FORMULA_DEPENDENT` (⚠️، يتطلب إقراراً)، والـ Manifest يسجل `sharedRanges`.
  - Manifests الإصدارات المحفوظة قبل هذا التغيير لا تحمل المفتاح. مقارن التصدير يتجاهل غيابه في المتوقع فقط (`LATER_MANIFEST_KEYS`)، ولا يتجاهل فقدانه من الناتج أبداً.
- **نقطة حقن قابلة للاختبار** في كتابة الملف المؤقت (`LocalExportFiles._write_chunk`)، لاختبارات امتلاء القرص وانقطاع الكهرباء.

## 8. الخلاصة
| البند | الحالة |
|---|---|
| H، I، P | ✅ آلياً (19 اختباراً في `test_export_integrity.py`، إضافة إلى H/I للحفظ من المرحلة 3) |
| مصفوفة الحفاظ §4 | كل صف مربوط باختبار. Pivot وSlicers وExternal links وActiveX وCustom XML وThreaded comments بلا Fixture بعد (🧪)، ومحميّة فقط بقاعدة «كل جزء آخر بايتياً» |
| XLSM | ✅ آلياً (البايتات ونوع المحتوى ومنع التحويل ولا COM)؛ ⏳ EV-05 على Excel |
| calcChain | ✅ آلياً (يبقى/يُحذف مع العلاقة و Override)؛ ⏳ EV-03 على Excel |
| ملفات Excel حقيقية (Golden) | ❌ غير متوفرة. الاختبار جاهز ويلتقطها تلقائياً |
