# DataGuard Excel — Excel Processing & Preservation Strategy

| البند | القيمة |
|---|---|
| الحالة | استراتيجية مقترحة + أدلة تجريبية أولية من Phase 0 |
| القرارات | ADR-004، 005، 007، 009، 010، 011، 012، 013، 036، 037 (ADR-008 مُلغى) |
| النطاق | `SCOPE_V1.md`: **تعديل قيم خلايا موجودة فقط** — لا حذف/إدراج/نقل صفوف ولا مصنفات جديدة |
| الأدلة | `spikes/phase0/` — النتائج الحرفية في `spikes/phase0/out/spike_results.txt` |

> **مبدأ الصدق:** لا تُعلن أي خاصية "محفوظة" إلا بعد وجود اختبار آلي يثبت ذلك (ومع Excel حقيقي حيث يلزم). الجدول في §4 يميز بوضوح بين "مُتحقق في Spike" و"مخطط للاختبار" و"ممنوع".

---

## 1. السياسة العامة (Fail-safe)

1. **الأصل غير قابل للتعديل** — يُنسخ إلى الـ Vault للقراءة فقط؛ ملف المستخدم الأصلي يُفتح `rb` فقط.
2. **التعديل يتم على إصدارات جديدة** — لا كتابة فوق أي إصدار موجود.
3. **ترقيع جراحي** — فقط الأجزاء (XML parts) المتأثرة تُعاد كتابتها؛ الباقي يُنسخ بايت-ببايت.
4. **Manifest قبل، Manifest بعد، Diff مقابل المتوقع** — أي فرق غير متوقع = فشل وإلغاء.
5. **عند الشك: امنع واشرح** — أي خاصية غير مفهومة أو غير مدعومة في نطاق العملية ⇒ منع مع شرح وبدائل؛ **لا حذف صامت إطلاقاً**.
6. **لا تنفيذ لأي محتوى** — لا ماكرو، لا روابط خارجية تُحدَّث، لا DDE، لا OLE.
7. **لا ادعاء لإعادة الحساب** — الصيغ تُحفظ نصاً، والقيم المخزنة توسم بأنها قد تكون قديمة.

---

## 2. الأدلة التجريبية من Phase 0

البيئة: Linux، Python 3.13.18، openpyxl 3.1.5، lxml 6.1.3، XlsxWriter 3.3.5. ملف الاختبار (`make_fixture.py`) يحتوي: ورقة RTL عربية، أنماط وتنسيقات أرقام وتواريخ، صيغ، خلايا مدمجة، صف وعمود مخفيان، عرض/ارتفاع مخصص، تجميد، Data Validation، Conditional Formatting (عادي + Data Bar 2010 بامتداد x14)، تعليق، ارتباط تشعبي، صورة، Sparkline، جدول Excel، فلتر تلقائي، مخطط بياني، اسم معرف، خصائص مستند مخصصة.

### 2.1 Round-trip بـ openpyxl (تحميل ثم حفظ بلا تعديل)

| الملاحظة | النتيجة |
|---|---|
| تحذيرات openpyxl | "Unknown extension…", "Conditional Formatting extension is not supported and will be removed", "Sparkline Group extension is not supported and will be removed" |
| عناصر `x14`/`extLst` في الورقة 1 | **25 → 0** |
| Sparkline groups | **4 → 0** |
| القيمة المخزنة لصيغة `F2` | **`None`** بعد الحفظ (الصيغة `=D2*2` بقيت) |
| أجزاء الحزمة | 23 جزءاً؛ **2 فقط** بقيا متطابقين بايتياً؛ حُذف `sharedStrings.xml` وأُعيدت هيكلة أجزاء التعليقات |
| بقيت موجودة (بعد إعادة كتابة) | CF العادي، DV، الدمج، التجميد، rightToLeft، الصورة والمخطط (أُعيدت كتابتهما)، الارتباط، الأعمدة المخفية، الأسماء المعرفة، الخصائص المخصصة |

**الاستنتاج:** openpyxl غير صالح كمسار حفظ لمصنفات المستخدم.

### 2.2 الترقيع الجراحي (`surgical_patch.py`)

| الفحص | النتيجة |
|---|---|
| Hash الملف المصدر بعد العملية | **دون تغيير** |
| الأجزاء المتغيرة | **`xl/worksheets/sheet1.xml` فقط** من 23 |
| الخلايا المختلفة داخل الجزء | **`B3`, `D3` فقط** (الخليتان المستهدفتان) |
| العناصر خارج `sheetData` (CF، DV، x14، دمج…) | **متطابقة** |
| فهرس النمط للخلية المنسقة `D3` | `s=3 → s=3`؛ تنسيق الرقم `#,##0.00` محفوظ |
| الصيغ | بقيت صيغاً |
| القيمة المخزنة لـ `F3 = D3*2` بعد تعديل D3 | **500.0 (قديمة)** ⇒ يثبت ضرورة ADR-010 |
| فتح الملف الناتج | openpyxl: نجح. **Excel: لم يُختبر** |

### 2.3 العمليات الهيكلية في openpyxl (`structural_ops_openpyxl.py`)

بعد `delete_rows(2)`: الصيغ، النطاقات المدمجة، DV، CF، والأسماء المعرفة **لم تُزح** ⇒ فساد صامت للمراجع. ⇒ ADR-008، ثم **حُذفت العمليات الهيكلية من V1 بالكامل** (ADR-036). يبقى هذا الدليل مبرراً لعدم استخدام openpyxl لأي تعديل هيكلي مستقبلاً.

### 2.4 الذاكرة والأداء (مؤشرات فقط — ليست الجهاز المرجعي)

100 ألف صف × 10 أعمدة: openpyxl read-only ≈ 8–9 ث / 56MB؛ lxml iterparse ≈ 3.2 ث / 20–25MB؛ openpyxl تحميل كامل ≈ 12.5 ث / **454MB**.

---

## 3. خط المعالجة (Pipeline)

```mermaid
flowchart TB
    A["ملف مُدخل"] --> S1{"فحص أمان الحاوية"}
    S1 -->|"مشفر (CFB EncryptedPackage) / XLSB / ODS / Strict"| X1["UNSUPPORTED_FORMAT (رسالة واضحة)"]
    S1 -->|"Zip bomb / مسارات خطرة / XML خطير"| X2["UNSAFE_ARCHIVE"]
    S1 -->|سليم| S2["نسخ إلى Vault + sha256 + تحقق"]
    S2 --> S3["Package Inventory<br/>([Content_Types].xml + rels + hashes)"]
    S3 --> S4["Structural Manifest<br/>(workbook.xml, styles, sheets بدون sheetData, tables, names…)"]
    S4 --> S5["Feature & Risk Assessment"]
    S5 --> S6["Streaming cell extraction (lxml iterparse)<br/>+ بصمات الصفوف"]
    S6 --> S7["Header & data region detection → تأكيد المستخدم"]
    S7 --> S8["Record Store + v0001 (نسخة بايتية)"]
```

### 3.1 فحوص أمان الحاوية (قبل أي تحليل)

| الفحص | الحد الافتراضي المقترح (قابل للضبط) |
|---|---|
| حجم الملف | 200 MB |
| مجموع الأحجام غير المضغوطة | 2 GB |
| نسبة الضغط لأي جزء | > 200:1 ⇒ رفض (مع حد أدنى للحجم لتفادي الإيجابيات الكاذبة للأجزاء الصغيرة) |
| عدد الأجزاء | 10,000 |
| أسماء الأجزاء | رفض `..`، المسارات المطلقة، `\` |
| XML | lxml بـ `resolve_entities=False`, `no_network=True`, `load_dtd=False`؛ رفض `<!DOCTYPE` |
| التوقيع | XLSX/XLSM: Zip `PK\x03\x04`؛ XLS/مشفر: CFB `D0 CF 11 E0`؛ فحص `EncryptedPackage` للتمييز |
| النوع | الاعتماد على المحتوى وليس الامتداد؛ عدم تطابق الامتداد والمحتوى ⇒ تحذير |

---

## 4. مصفوفة دعم الخصائص (Feature Support Matrix)

> عمود "العمليات الهيكلية" حُذف من المصفوفة لأن V1 لا يتضمن عمليات هيكلية (ADR-036).

الرموز: ✅V = مُتحقق في Spike Phase 0 · ✅T = مغطى باختبار آلي في مجموعة الاختبارات (Phase 8) · 🧪 = لا يوجد Fixture يحتوي الخاصية بعد (يُغطى عند توفر Golden fixtures — §4.2 في TESTING_STRATEGY) · 🖥️ = يتطلب تحققاً يدوياً على Excel · ⛔ = يُمنع · ⚠️ = يُسمح مع تحذير وتأكيد.

> **حالة Phase 8:** كل صف أدناه يذكر الاختبار الآلي الذي يثبته. "بايتياً" تعني أن الجزء نفسه (ملف XML/ثنائي داخل الحزمة) متطابق SHA-256 قبل وبعد: اختبار H يفرض أن الأجزاء المتغيرة بعد تعديل خلية محصورة في `{جزء الورقة المعدلة، workbook.xml، sharedStrings.xml}` وأن كل جزء آخر وكل العلاقات متطابقة. التصدير نسخة بايتية من الإصدار المحفوظ يُعاد التحقق منها مستقلاً (SHA-256 + Manifest + إعادة فتح مستقلة)، فكل ما يثبت للحفظ يثبت للتصدير. التقرير الكامل: `docs/reports/EXCEL_PRESERVATION_VERIFICATION.md`.

| الخاصية | الكشف في Manifest | تعديل قيمة خلية (Surgical) | الاختبار الآلي |
|---|---|---|---|
| قيم الخلايا (نص/رقم/منطقي/تاريخ) | ✅T | ✅T (نص، رقم، منطقي، تاريخ، نظام 1904) 🖥️ EV-01 | `test_roundtrip_*`، `test_export_round_trip[*]`، `test_patch_writer`، `test_h_*[dates_1904]` |
| نمط الخلية (خط، تعبئة، حدود، محاذاة، تنسيق رقم) | ✅T | ✅T (فهرس النمط محفوظ؛ `styles.xml` بايتياً) | `test_c_edited_cells_keep_their_style`، H (`styles`) |
| عرض الأعمدة / ارتفاع الصفوف | ✅T | ✅T | H على `merged_hidden` (cols/rows في Manifest) |
| صفوف/أعمدة مخفية | ✅T | ✅T | H على `merged_hidden` |
| الخلايا المدمجة | ✅T | ✅T؛ ⛔ تعديل خلية غير-أولى داخل نطاق مدمج | H على `merged_hidden`؛ `test_phase3_rules` (`MERGED_CELL`) |
| الصيغ العادية | ✅T | ✅T (كل `<f>` متطابق نصاً)؛ تعديل الصيغة نفسها ⚠️ | `test_i_formulas_survive_export`، `test_i_formulas_survive_and_are_marked_stale` |
| Shared formulas | ✅T | ⛔ للخلية الرئيسية؛ الخلايا التابعة ⚠️ `SHARED_FORMULA_DEPENDENT` (تُفك إلى صيغة مستقلة؛ الرئيسية والتابعة الأخرى بايتياً) | `test_i_shared_formulas_master_blocked_dependent_unshared`، `test_shared_master_blocked_dependent_warned_array_blocked` |
| Array / Dynamic arrays (`t="array"`, `cm`) | ✅T | ⛔ داخل النطاق | `test_i_array_formula_range_is_blocked` |
| القيم المخزنة للصيغ | ✅T | تبقى؛ توسم stale + `fullCalcOnLoad=1` ✅T 🖥️ EV-02 | `test_i_formulas_survive_export` |
| `calcChain.xml` | ✅T | يبقى بايتياً إن لم تتغير خلايا صيغ ✅T؛ يُحذف مع علاقته و Override إن حُوّلت صيغة إلى قيمة ✅T 🖥️ EV-03 | `test_i_calc_chain_kept_*`، `test_i_calc_chain_removed_*` |
| أسماء الأوراق وترتيبها وحالتها | ✅T | ✅T (workbook.xml لا يُلمس إلا لـ calcPr) | H (`workbook.sheets`) |
| التجميد (panes) / RTL / sheetViews | ✅T | ✅T | `test_b_cell_edit_touches_nothing_else` (خارج sheetData بايتياً) |
| Auto filter | ✅T | ✅T | H على `tables_filters` |
| Excel Tables | ✅T | ✅T (جزء الجدول بايتياً)؛ تعديل خلية رأس جدول ⛔ | H على `tables_filters` |
| Defined names | ✅T | ✅T | H (`definedNames`)، `test_i_formulas_survive_export` (`=SUM(Totals)`) |
| Data validation | ✅T | ✅T؛ قيمة تخالف قاعدة DV ⇒ ⚠️ | H على `tables_filters` |
| Conditional formatting (عادي) | ✅T | ✅T | H على `tables_filters` |
| CF / DV امتدادات x14 | ✅T | ✅T (لا تُلمس) | H على `tables_filters` (data bar 2010 = `x14`) |
| Sparklines | ✅T | ✅T | H على `unsupported_features` |
| ارتباطات تشعبية | ✅T | ✅T | H على `unsupported_features` |
| تعليقات (Legacy VML) / Threaded comments | ✅T (VML) 🧪 (threaded) | ✅T (الأجزاء بايتياً)؛ تعديل خلية عليها تعليق: مسموح | H على `unsupported_features` |
| صور / أشكال / مخططات (Drawings) | ✅T | ✅T (بايتياً) | H على `unsupported_features` (chart) |
| Pivot tables / caches | 🧪 | مسموح ⚠️ (Pivot لا يتحدث إلا عند Refresh في Excel) | قاعدة "كل جزء آخر بايتياً" عامة؛ لا Fixture بعد |
| Slicers / Timelines | 🧪 | مسموح (لا تُلمس) | كالسابق |
| External links | 🧪 | مسموح (لا تُلمس؛ لا تحديث) | كالسابق |
| Workbook / document properties (core, app, custom) | ✅T | ✅T (بايتياً) | H (`package.parts`) |
| Theme | ✅T | ✅T (بايتياً) | H (`package.parts`) |
| حماية الورقة / المصنف | ✅T | ⚠️ تعديل ورقة محمية يتطلب تأكيداً صريحاً | H على `tables_filters` (ورقة F محمية) |
| VBA (`vbaProject.bin`) في XLSM | ✅T | ✅T `vbaProject.bin` و `vbaProjectSignature.bin` وعلاقتهما و `[Content_Types].xml` بايتياً؛ الامتداد ونوع المحتوى macro-enabled؛ XLSM ⇒ XLSX ممنوع؛ **لا تنفيذ ولا COM** 🖥️ EV-05 | `test_xlsm_vba_and_signature_bytes_survive_edit_save_export`، `test_export_round_trip[macro.xlsm]`، `test_forbidden_calls` (COM) |
| ActiveX / Form controls / OLE | 🧪 | مسموح (لا تُلمس) | قاعدة "كل جزء آخر بايتياً"؛ لا Fixture بعد |
| Rich text داخل خلية | ✅T | ⚠️ يفقد التنسيق الجزئي عند التعديل | `test_rich_shared_string_is_never_reused`، `test_phase3_rules` (`RICH_TEXT_LOST`) |
| Custom XML parts / Power Query (`customXml`, DataMashup) | 🧪 | لا تُلمس | قاعدة "كل جزء آخر بايتياً"؛ لا Fixture بعد |

**ملاحظة:** كل "✅V" تعني أن الـ Spike أثبت بقاء الجزء/العنصر دون تغيير في **ملف مولد بـ XlsxWriter**. يجب إعادة الإثبات على **ملفات محفوظة من Microsoft Excel** (Golden fixtures — انظر `TESTING_STRATEGY.md §4.2`).

---

## 5. الـ Manifest (البنية المرجعية)

ملف JSON مضغوط لكل إصدار (`manifests/<version_id>.json.gz`). لا يحتوي قيم خلايا نصية (فقط Hashes).

```json
{
  "manifestVersion": 1,
  "generator": "dataguard-manifest/0.1",
  "file": { "sha256": "…", "format": "xlsx", "sizeBytes": 13223 },
  "package": {
    "parts": [ { "name": "xl/worksheets/sheet1.xml", "contentType": "…worksheet+xml", "sha256": "…", "size": 4521, "compressType": 8 } ],
    "relationships": [ { "source": "xl/workbook.xml", "id": "rId1", "type": "…/worksheet", "target": "worksheets/sheet1.xml", "external": false } ]
  },
  "workbook": {
    "date1904": false, "calcPr": { "calcId": "191029", "fullCalcOnLoad": false },
    "sheets": [ { "index": 0, "name": "الطلاب", "sheetId": 1, "state": "visible", "part": "xl/worksheets/sheet1.xml" } ],
    "definedNames": [ { "name": "Amounts", "localSheetId": null, "hidden": false, "value": "'الطلاب'!$D$2:$D$4" } ],
    "protection": null, "hasVba": false, "externalLinks": 0
  },
  "styles": { "sha256": "…", "cellXfsCount": 6, "numFmts": { "164": "#,##0.00" } },
  "sheets": [ {
    "index": 0,
    "dimension": "A1:H10",
    "sheetViews": { "rightToLeft": true, "pane": { "ySplit": 1, "state": "frozen" } },
    "cols": [ { "min": 2, "max": 2, "width": 30, "hidden": false, "style": null } ],
    "rowProps": { "count": 9, "sha256": "…", "custom": [ { "r": 5, "ht": 30 }, { "r": 8, "hidden": true } ] },
    "mergeCells": [ "A6:C6" ],
    "conditionalFormatting": [ { "sqref": "D2:D4", "sha256": "…" } ],
    "dataValidations": [ { "sqref": "C2:C100", "sha256": "…" } ],
    "autoFilter": null, "tableParts": [], "hyperlinks": [ { "ref": "A10", "rId": "rId1" } ],
    "drawing": true, "legacyDrawing": true, "extLst": { "present": true, "uris": [ "{78C0D931-…}", "{05C60535-…}" ] },
    "protection": null,
    "nonDataElementsSha256": "…",
    "cells": { "rowFingerprints": "rows/0.bin", "formulaCount": 4, "sharedFormulaCount": 0, "arrayFormulaCount": 0 }
  } ],
  "features": { "x14ConditionalFormatting": true, "sparklines": true, "comments": true, "drawings": true, "charts": true, "pivot": false, "slicers": false, "vba": false }
}
```

**بصمات الصفوف:** لكل صف: `SHA-256(r ‖ للكل خلية: ref, t, s, f, v_raw)` وجزئياً لكل خلية عند الحاجة للتشخيص. تتيح التحقق من "كل الخلايا غير المستهدفة لم تتغير" (TEST B) بتكلفة خطية.

---

## 6. التحقق بعد الكتابة (Post-write Verification)

```
expected = ExpectedDiff.from(operation_items)
    # مثال: cells_changed = {sheet0: {B3, D3}}, parts_allowed_to_change = {sheet1.xml, workbook.xml(calcPr only)}
actual   = Manifest(after).diff(Manifest(before))

ASSERT actual.parts_changed  ⊆ expected.parts_allowed_to_change
ASSERT actual.parts_added    = expected.parts_added   (عادةً ∅)
ASSERT actual.parts_removed  = expected.parts_removed (عادةً ∅ أو calcChain)
ASSERT لكل ورقة: nonDataElementsSha256 متطابق
ASSERT لكل ورقة: عدد الصفوف و dimension لم يتغيرا
ASSERT بصمات الصفوف: الصفوف المتغيرة = الصفوف المستهدفة فقط
ASSERT للخلايا المستهدفة: القيمة الجديدة == المطلوبة، s (النمط) == السابق
ASSERT عدد الصيغ لم يتغير إلا بما تقتضيه العملية؛ لا صيغة تحولت إلى قيمة
ASSERT الملف يُفتح بقارئ مستقل (openpyxl read-only) دون أخطاء
```

أي فشل ⇒ حذف الملف المؤقت، العملية `failed`، تسجيل التقرير في `verification_report_json`، **عدم** تغيير المؤشر.

---

## 7. الكُتّاب (Writers)

### 7.1 `SurgicalPatchWriter` — تعديل قيم الخلايا

1. فتح الـ Zip المصدر، تجميع العناصر حسب الجزء.
2. لكل جزء ورقة متأثر: تحليل بـ lxml (للأوراق الكبيرة: تحليل متدفق وإعادة كتابة متدفقة لـ `sheetData` مع تعديل الصفوف المستهدفة فقط) — **الحفاظ على**: التصريحات `xmlns`، `mc:Ignorable`، ترتيب العناصر، السمات غير المعروفة.
3. لكل خلية مستهدفة: الإبقاء على `r` و `s` (وأي سمات أخرى غير `t`)؛ إزالة `<v>/<is>/<f>` السابقة؛ كتابة القيمة الجديدة:

| النوع الجديد | الكتابة |
|---|---|
| نص | `t="inlineStr"` + `<is><t xml:space="preserve">…</t></is>` (ADR-011؛ `xml:space` عند وجود مسافات طرفية) |
| رقم | بدون `t` + `<v>` بتمثيل `repr` الأقصر القابل للعودة؛ الأعداد الصحيحة كما هي نصياً |
| منطقي | `t="b"` + `<v>0|1</v>` |
| تاريخ | رقم تسلسلي حسب `date1904` مع إبقاء نمط التاريخ الموجود؛ إن لم يكن للخلية نمط تاريخ ⇒ ⚠️ (لا نُنشئ أنماطاً جديدة في V1 لأن ذلك يعدل `styles.xml`) |
| فارغة | إزالة `<v>` وإبقاء `<c r s>` (يحفظ التنسيق) |
| صيغة | `<f>` بدون `<v>` + `fullCalcOnLoad` |

4. إن لم تكن الخلية موجودة في XML (خلية فارغة بلا نمط): إدراج `<c>` في موضعها الصحيح ترتيبياً داخل `<row>` (وإنشاء `<row>` إن لزم) مع نمط العمود الافتراضي إن وجد (`<col style>`).
5. إن وُجدت صيغ في المصنف وتغيرت قيم: تعديل `workbook.xml` → `calcPr@fullCalcOnLoad="1"` فقط.
6. كتابة Zip جديد بنفس ترتيب الأجزاء ونوع الضغط (`ZipInfo` الأصلي)، `fsync`، ثم التحقق (§6).

### 7.2 ~~`StructuralPatchWriter` + `ReferenceShifter`~~ — محذوف

لا حذف ولا إدراج ولا نقل صفوف في V1 (ADR-036، SCOPE_V1 S-5). لذلك لا يوجد كاتب هيكلي ولا مُزيح مراجع، ولا خطر إزاحة المراجع (R-03). أي حاجة مستقبلية تتطلب ADR جديداً واختبارات مقابل Excel الحقيقي قبل التنفيذ.

### 7.3 `CsvLinePatcher`

- الإبقاء على: الترميز، BOM، الفاصل، الاقتباس، نهاية السطر، وجود سطر أخير فارغ.
- الأسطر/السجلات غير المعدلة تُنسخ ببايتاتها الأصلية؛ المعدلة فقط يُعاد ترميزها (اقتباس الحقل فقط إن احتوى فاصلاً/اقتباساً/سطراً جديداً، أو إن كان مقتبساً في الأصل).
- لا تحويل أنواع: كل القيم نصوص ⇒ الأصفار البادئة والمعرفات الطويلة محفوظة.
- عدد الأسطر/السجلات لا يتغير (لا حذف/إدراج — ADR-036).

### 7.4 XLS (قراءة فقط)

- القراءة عبر python-calamine (قيم) — الأنماط غير متاحة بدقة.
- لا كتابة فوق XLS. "حفظ التعديلات" = تصدير XLSX جديد (القيم فقط، عبر openpyxl بوضع `write_only`) بتحذير صريح: "التنسيقات والصيغ والخصائص الخاصة بـ XLS لن تُنقل" (SRS G-05، Q-01).
- هذا هو الاستثناء الوحيد لقاعدة "لا مصنفات جديدة" (ADR-038)، وهو تحويل لملف المستخدم نفسه وليس تقريراً.

### 7.5 ~~مصنفات جديدة~~ — محذوف

لا تقارير (ADR-038) ولا "تصدير السجلات إلى مصنف منفصل" في V1. المخرج الوحيد هو الملف المصحح نفسه (نسخة من الإصدار الحالي المتحقق منه)، أو XLSX محوّل لملفات XLS (§7.4). الملف الموحد من عدة ملفات مؤجل (Q-13).

---

## 8. أنواع البيانات والدقة

| الحالة | السياسة |
|---|---|
| معرف/هاتف مخزن نصاً (`"0771234567"`) | يبقى نصاً؛ لا تحويل لرقم في أي مسار |
| رقم بتنسيق `00000` (يظهر بأصفار) | القيمة الرقمية تبقى؛ `display` يُحسب بمنسق أرقام فرعي؛ التحقق يعتمد على القيمة المعروضة عند اختيار ذلك في القاعدة |
| رقم > 15 رقماً معنوياً مخزن كرقم | ⚠️ قضية `numeric_precision`: الدقة فُقدت **في الملف المصدر نفسه** (Excel يحفظ IEEE-754)؛ لا يمكن استعادتها؛ يُقترح تحويله لنص فقط بموافقة ومع توضيح أن الأرقام الأخيرة غير موثوقة |
| تمثيل القيمة عبر API | `raw` نصي دائماً (JavaScript Number يفقد الدقة فوق 2^53) |
| التواريخ | تحويل الرقم التسلسلي مع مراعاة `date1904` وخطأ 1900 الكبيس (اليوم 60)؛ التاريخ يُعرف من نمط الخلية (numFmt) |
| الصفر مقابل الفارغ | `{"t":"n","raw":"0"}` ≠ `{"t":"z"}` في كل القواعد |
| النصوص التي تبدو أرقاماً | تبقى نصوصاً؛ قاعدة `numeric_text` تقترح فقط |
| أخطاء Excel (`#N/A`) | نوع `e` مستقل؛ لا تُعامل كنص |

---

## 9. XLSM وأمان الماكرو

- الامتداد ونوع المحتوى الرئيسي (`application/vnd.ms-excel.sheet.macroEnabled.main+xml`) يبقيان كما هما في الإصدارات والتصدير؛ تصدير XLSM إلى `.xlsx` يُمنع (سيجعل Excel يرفض الملف أو يفقد الماكرو) إلا بقرار صريح "إزالة الماكرو" — **غير مدعوم في V1**.
- `vbaProject.bin` و `vbaProjectSignature.bin` (إن وجد) يُنسخان بايتياً. [ASSUMED] التوقيع الرقمي لـ VBA يغطي مشروع VBA فقط؛ يجب التحقق في Excel أن التوقيع يبقى صالحاً بعد تعديل الخلايا.
- لا يوجد في النظام أي مكون قادر على تنفيذ VBA؛ اختبار آلي يتحقق من عدم استيراد أي مكتبة COM/automation.

---

## 10. عناصر تتطلب التحقق على Microsoft Excel (Manual Verification Protocol)

لا يمكن التحقق منها في بيئة Linux الحالية (لا Excel ولا LibreOffice):

| # | البند | المرحلة |
|---|---|---|
| EV-01 | الملف المرقع (inlineStr) يُفتح دون رسالة "We found a problem with some content" | Phase 3 (Spike مبكر) |
| EV-02 | `fullCalcOnLoad=1` يعيد حساب القيم عند الفتح | Phase 3 |
| EV-03 | حذف `calcChain.xml` لا يسبب Repair | Phase 8 |
| ~~EV-04~~ | ~~نتائج `ReferenceShifter`~~ — غير منطبق (ADR-036) | — |
| EV-05 | XLSM بعد التعديل: الماكرو موجود، التوقيع (إن وجد) صالح، لا رسائل إصلاح | Phase 8 |
| ~~EV-06~~ | ~~الجدول الموسّع بعد Append~~ — غير منطبق (ADR-036) | — |

البروتوكول: Excel 365 (Windows، إصدار موثق) — فتح كل ملف ناتج من مجموعة `golden_excel/` بعد كل عملية، تسجيل لقطة شاشة + النتيجة في `docs/reports/EXCEL_VERIFICATION_<date>.md`. **مطلوب من صاحب المشروع توفير جهاز/شخص لتنفيذه.** الملفات تُنتج بـ `scripts/make_ev_files.py` (EV-01/02/03 تلقائياً؛ EV-05 من مصنف XLSM حقيقي يقدمه صاحب المشروع)، والخطوات ونموذج تسجيل النتيجة في `docs/reports/EXCEL_PRESERVATION_VERIFICATION.md` §6.

---

## 11. مخاطر معروفة

| # | الخطر | التخفيف |
|---|---|---|
| PR-01 | Excel يرفض/يصلح ملفات مرقعة بسبب تفصيل غير متوقع في XML | تحقق يدوي مبكر (EV-01..03) + Golden fixtures من Excel |
| ~~PR-02~~ | ~~منطق إزاحة المراجع معقد~~ | **أُزيل** — لا عمليات هيكلية (ADR-036) |
| PR-03 | أوراق ضخمة: إعادة كتابة جزء ورقة 500 ألف صف عند كل حفظ | كتابة متدفقة لـ sheetData؛ تجميع التعديلات المعلقة في حفظ واحد |
| PR-04 | ملفات أنتجتها أدوات غير Excel (بنية XML غير معتادة) | Golden fixtures متنوعة (Excel، LibreOffice، Google Sheets export، أدوات تصدير أنظمة) |
| PR-05 | Rich text، shared formulas، array formulas | منع/تحذير صريح في V1 |
