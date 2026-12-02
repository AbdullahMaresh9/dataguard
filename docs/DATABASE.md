# DataGuard Excel — Database Design

| البند | القيمة |
|---|---|
| المحرك | SQLite (الإصدار المضمّن مع Python؛ في بيئة Phase 0: 3.46.1 مع FTS5 و JSON) |
| ORM | SQLAlchemy 2.1 (Declarative + Core للاستعلامات الكثيفة) |
| الترحيلات | Alembic 1.20 — بيئتان: `catalog` و `workspace` (`render_as_batch=True`) |
| الحالة | **تصميم مقترح** — لم يُنشأ أي مخطط فعلي بعد (Phase 2) |

---

## 1. المبادئ

1. **قاعدتان:** `catalog.db` (عامة) + `workspace.db` لكل مساحة عمل (ADR-003).
2. **المفاتيح الأساسية:** `TEXT` بصيغة ULID (26 حرفاً، قابلة للترتيب زمنياً) — ما عدا الجداول الكثيفة التي تستخدم `INTEGER` داخلياً.
3. **الزمن:** `TEXT` بصيغة ISO-8601 UTC (`2026-12-01T10:00:00.000Z`).
4. **التعدادات:** `TEXT` مع `CHECK (col IN (...))`.
5. **JSON:** أعمدة `TEXT` تحتوي JSON صالح (`CHECK (json_valid(col))`) ويُتحقق من شكلها بـ Pydantic في طبقة Infrastructure.
6. **سلامة المراجع:** `PRAGMA foreign_keys=ON` لكل اتصال (يُفحص باختبار). `ON DELETE RESTRICT` افتراضياً؛ `CASCADE` فقط للبيانات المشتقة القابلة لإعادة الحساب (نتائج التشغيلات).
7. **لا تُخزَّن ملفات المصنفات** في القاعدة؛ فقط المسار النسبي + SHA-256 + الحجم.
8. **PRAGMAs:** `journal_mode=WAL`، `synchronous=FULL`، `busy_timeout=5000`، `temp_store=MEMORY`، `cache_size=-65536` (64MB).
9. **Single Writer** لكل `workspace.db`؛ القراءات متزامنة (WAL).
10. **فحص عند الفتح:** `PRAGMA quick_check` (كل فتح) و `integrity_check` + `foreign_key_check` (بعد الترحيل/الاسترجاع).

---

## 2. `catalog.db`

```mermaid
erDiagram
    WORKSPACE_REGISTRY ||--o{ RECENT_ACTIVITY : has
    APP_SETTINGS
    PROFILE_TEMPLATES
```

| الجدول | الأعمدة الأساسية | القيود |
|---|---|---|
| `workspace_registry` | `id` PK, `name`, `root_relpath`, `schema_revision`, `status` (`active`,`archived`,`missing`), `created_at`, `last_opened_at` | `UNIQUE(root_relpath)`, `UNIQUE(name) WHERE status<>'archived'` |
| `app_settings` | `key` PK, `value_json`, `updated_at` | `json_valid` |
| `profile_templates` | `id` PK, `kind` (`validation`,`cleaning`,`matching`), `name`, `payload_json`, `version`, `created_at`, `updated_at` | `UNIQUE(kind,name)` — قوالب **بلا** مراجع ملفات |
| `recent_activity` | `id` PK, `workspace_id` FK→workspace_registry, `at`, `kind` | |

---

## 3. `workspace.db` — مخطط العلاقات

```mermaid
erDiagram
    WORKSPACE ||--o{ SOURCE_FILES : contains
    SOURCE_FILES ||--o{ IMPORT_HISTORY : logs
    SOURCE_FILES ||--o{ WORKBOOK_VERSIONS : versions
    SOURCE_FILES ||--|| WORKING_COPIES : pointer
    WORKBOOK_VERSIONS ||--o| WORKBOOK_MANIFESTS : describes
    SOURCE_FILES ||--o{ WORKSHEETS : has
    WORKSHEETS ||--o{ WORKSHEET_COLUMNS : has
    WORKSHEETS ||--o{ RECORDS : has
    WORKSPACE ||--o{ CANONICAL_FIELDS : defines
    CANONICAL_FIELDS ||--o{ COLUMN_MAPPINGS : maps
    WORKSHEET_COLUMNS ||--o{ COLUMN_MAPPINGS : mapped

    VALIDATION_PROFILES ||--o{ VALIDATION_RULES : has
    VALIDATION_PROFILES ||--o{ VALIDATION_RUNS : runs
    VALIDATION_RUNS ||--o{ VALIDATION_ISSUES : finds
    VALIDATION_RULES ||--o{ VALIDATION_ISSUES : detects
    RECORDS ||--o{ VALIDATION_ISSUES : about

    CLEANING_PROFILES ||--o{ CLEANING_RULES : has
    CLEANING_PROFILES ||--o{ CLEANING_RUNS : runs
    CLEANING_RUNS ||--o{ CLEANING_PROPOSALS : proposes
    RECORDS ||--o{ CLEANING_PROPOSALS : about

    MATCHING_PROFILES ||--o{ MATCHING_RULES : has
    MATCHING_PROFILES ||--o{ MATCHING_RUNS : runs
    MATCHING_RUNS ||--o{ MATCH_GROUPS : groups
    MATCH_GROUPS ||--o{ MATCH_CANDIDATES : contains
    RECORDS ||--o{ MATCH_CANDIDATES : left_or_right

    OPERATIONS ||--o{ OPERATION_ITEMS : contains
    OPERATIONS ||--o| OPERATIONS : reverts
    RECORDS ||--o{ OPERATION_ITEMS : targets
    SOURCE_FILES ||--o{ SAVE_JOURNAL : saves
    SAVE_JOURNAL ||--o{ OPERATIONS : commits
    OPERATIONS ||--o{ AUDIT_LOGS : audited
    EXPORT_JOBS }o--|| WORKBOOK_VERSIONS : from
    JOBS ||--o| EXPORT_JOBS : runs
```

---

## 4. تعريف الجداول (`workspace.db`)

> الترميز: `PK` مفتاح أساسي، `FK→t` مفتاح أجنبي، `NN` NOT NULL، `U` فريد. كل الجداول تحتوي `created_at NN` ما لم يُذكر غير ذلك.

### 4.1 المساحة والملفات

#### `workspace` (صف واحد)
| العمود | النوع | القيود / الوصف |
|---|---|---|
| id | TEXT | PK (= معرف السجل في catalog) |
| name | TEXT | NN |
| settings_json | TEXT | NN, json_valid (حدود الحجم، العتبات الافتراضية، مجلد التصدير) |
| revision | INTEGER | NN DEFAULT 0 — يزيد مع كل تغيير بيانات؛ يُستخدم للتزامن المتفائل (`If-Match`) |
| ops_seq | INTEGER | NN DEFAULT 0 — آخر رقم تسلسلي للعمليات |

`CHECK ((SELECT count(*) FROM workspace) <= 1)` يُفرض بـ Trigger.

#### `source_files` (SourceFiles)
| العمود | النوع | القيود / الوصف |
|---|---|---|
| id | TEXT | PK |
| display_name | TEXT | NN |
| original_filename | TEXT | NN |
| format | TEXT | NN CHECK IN (`xlsx`,`xlsm`,`csv`,`xls`) |
| sha256 | TEXT | NN, CHECK length=64 |
| size_bytes | INTEGER | NN CHECK ≥ 0 |
| original_mtime | TEXT | NULL |
| vault_relpath | TEXT | NN U |
| status | TEXT | NN CHECK IN (`new`,`analyzing`,`analyzed`,`has_issues`,`processed`,`failed`,`removed`) |
| compatibility | TEXT | NULL CHECK IN (`full`,`limited`,`read_only`,`blocked`) |
| risk_summary_json | TEXT | NULL json_valid |
| csv_dialect_json | TEXT | NULL (ترميز، فاصل، اقتباس، BOM، نهاية سطر) |
| replaced_by_id | TEXT | NULL FK→source_files |
| removed_at | TEXT | NULL |

فهارس/قيود: `UNIQUE INDEX ux_source_files_sha_active ON source_files(sha256) WHERE removed_at IS NULL` (منع استيراد نفس الملف مرتين فعّالاً — مع عرض تحذير للمستخدم بدلاً من الخطأ الصامت)، `INDEX(status)`.

> **الإزالة** من المساحة = `status='removed'`, `removed_at`؛ لا حذف فعلي للصفوف (للحفاظ على مراجع التدقيق). الملف الأصلي لدى المستخدم لا يُمس.

#### `import_history`
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| source_file_id | TEXT | NN FK→source_files |
| action | TEXT | NN CHECK IN (`import`,`replace`,`remove`,`reinspect`,`duplicate_detected`) |
| sha256 | TEXT | NN |
| detail_json | TEXT | NULL |
| at | TEXT | NN |

`INDEX(source_file_id, at)`.

#### `workbook_versions`
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| source_file_id | TEXT | NN FK→source_files |
| version_no | INTEGER | NN CHECK ≥ 1 |
| parent_version_id | TEXT | NULL FK→workbook_versions |
| kind | TEXT | NN CHECK IN (`initial_copy`,`committed`,`restored_original`) |
| relpath | TEXT | NN U |
| sha256 | TEXT | NN |
| size_bytes | INTEGER | NN |
| verification_status | TEXT | NN CHECK IN (`passed`,`failed`,`not_applicable`) |
| verification_report_json | TEXT | NULL |
| save_id | TEXT | NULL FK→save_journal |
| purged_at | TEXT | NULL (وقت حذف الملف المادي بعد استبداله) |

`UNIQUE(source_file_id, version_no)`.

> **الاحتفاظ (ADR-037):** لكل ملف صف واحد فقط لإصدار حالي فعلي على القرص (+ `initial_copy` إن لم يُحفظ بعد). بعد نجاح الحفظ يُحذف ملف الإصدار السابق ويُعلَّم صفه `purged_at` — يبقى الصف لأن سجل التدقيق يشير إليه. `version_no` يستمر في الزيادة.

#### `working_copies`
| العمود | النوع | القيود |
|---|---|---|
| source_file_id | TEXT | PK, FK→source_files |
| current_version_id | TEXT | NN FK→workbook_versions |
| base_version_id | TEXT | NN FK→workbook_versions (v0001 = نسخة الأصل؛ يُستخدم لـ "استعادة الأصل") |
| updated_at | TEXT | NN |

Trigger: `current_version_id` يجب أن ينتمي لنفس `source_file_id`.

#### `workbook_manifests`
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| version_id | TEXT | NN U FK→workbook_versions |
| relpath | TEXT | NN (`manifests/<version_id>.json.gz`) |
| sha256 | TEXT | NN |
| generator_version | TEXT | NN |
| summary_json | TEXT | NN (عدد الأوراق، الخصائص المكتشفة، أعلام المخاطر) |

> الـ Manifest الكامل (قد يكون كبيراً بسبب بصمات الصفوف) يُخزن كملف مضغوط؛ القاعدة تحفظ الملخص والـ Hash.

### 4.2 الأوراق والأعمدة والسجلات

#### `worksheets` (Worksheets)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| source_file_id | TEXT | NN FK→source_files |
| sheet_index | INTEGER | NN (الترتيب الأصلي، 0-based) |
| original_name | TEXT | NN |
| part_name | TEXT | NULL (`xl/worksheets/sheet1.xml`) |
| state | TEXT | NN CHECK IN (`visible`,`hidden`,`veryHidden`) |
| dimension_ref | TEXT | NULL |
| max_row / max_col | INTEGER | NN |
| header_row | INTEGER | NULL (يكتشفه النظام ويؤكده المستخدم) |
| data_first_row / data_last_row | INTEGER | NULL |
| is_rtl | INTEGER | NN CHECK IN (0,1) |
| is_protected | INTEGER | NN CHECK IN (0,1) |
| features_json | TEXT | NN (merged, cf, dv, tables, filters, drawings, comments…) |
| record_count | INTEGER | NN DEFAULT 0 |

`UNIQUE(source_file_id, sheet_index)`, `UNIQUE(source_file_id, original_name)`.

#### `worksheet_columns`
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| worksheet_id | TEXT | NN FK→worksheets |
| col_index | INTEGER | NN (1-based) |
| col_letter | TEXT | NN |
| header_text | TEXT | NULL |
| header_normalized | TEXT | NULL |
| inferred_type | TEXT | NULL CHECK IN (`text`,`number`,`date`,`bool`,`identifier`,`phone`,`email`,`mixed`,`empty`) |
| stats_json | TEXT | NULL (عدد الفراغات، أمثلة، أطوال) |
| is_hidden | INTEGER | NN |

`UNIQUE(worksheet_id, col_index)`.

#### `canonical_fields`
حقول موحدة على مستوى المساحة (مثل: `student_id`، `full_name`، `phone`).
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| key | TEXT | NN U |
| label_ar / label_en | TEXT | NN / NULL |
| semantic_type | TEXT | NN CHECK IN (`identifier`,`name`,`phone`,`email`,`date`,`number`,`text`,`category`) |

#### `column_mappings` (ColumnMappings)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| worksheet_column_id | TEXT | NN U FK→worksheet_columns (العمود يُربط بحقل واحد) |
| canonical_field_id | TEXT | NN FK→canonical_fields |
| method | TEXT | NN CHECK IN (`manual`,`suggested_accepted`) |
| suggestion_score | REAL | NULL |

`UNIQUE(canonical_field_id, worksheet_column_id)`؛ Trigger يمنع ربط عمودين من **نفس الورقة** بنفس الحقل الموحد.

#### `records` — مخزن السجلات
| العمود | النوع | القيود |
|---|---|---|
| rid | INTEGER | PK (rowid) — مفتاح داخلي فقط لربط `records_fts` (content_rowid)؛ لا يظهر في الـ API |
| uid | TEXT | UNIQUE NOT NULL (ULID — Stable Record Identifier؛ هو المعرّف الوحيد في الـ API والعمليات) |
| worksheet_id | TEXT | NN FK→worksheets |
| origin_row | INTEGER | NN (رقم الصف في الأصل) |
| current_row | INTEGER | NN (= `origin_row` دائماً في V1 — لا عمليات هيكلية، ADR-036؛ يُبقى العمود لتوافق مستقبلي) |
| original_values | TEXT | NN (JSON مصفوفة `CellValue`) |
| current_values | TEXT | NN (JSON مصفوفة `CellValue`) |
| origin_row_hash | TEXT | NN (SHA-256 للقيم الأصلية) |
| search_text | TEXT | NN (نص مطبع للبحث) |

فهارس:
- `UNIQUE(worksheet_id, origin_row)`
- `CHECK(current_row = origin_row)` (يُزال فقط إن أُضيفت عمليات هيكلية في إصدار لاحق بقرار موثق)
- عدد صفوف `records` لكل ورقة لا يتغير بعد الاستيراد (اختبار D′)
- جدول FTS5 خارجي المحتوى `records_fts(search_text, content='records', content_rowid='rid')`. **انحراف موثّق (Phase 3):** كان التصميم `uid` مفتاحاً أساسياً، لكن FTS5 يحتاج rowid عددياً، فأُضيف `rid INTEGER PRIMARY KEY` وبقي `uid` فريداً. [يتطلب التحقق من توفر FTS5 في Python الخاص بـ Windows — Phase 2].

> **القيم:** كل خلية مُرمّزة `{"t":"s|n|b|d|e|f|z","raw":"...","f":"=...","s":3}` (`z` = فارغة؛ `raw` نص حرفي كما في XML لمنع فقدان الدقة). انظر `API_CONTRACTS.md §3`.
> **تقدير الحجم [ASSUMED]:** ~200–400 بايت لكل سجل من 10 أعمدة لكل نسخة قيم ⇒ 500 ألف سجل ≈ 200–400MB. يُقاس في Phase 3.

#### `view_snapshots` / `view_rows` (مؤقتة)
| الجدول | الأعمدة |
|---|---|
| `view_snapshots` | `id` PK, `worksheet_id` FK, `sort_json`, `filter_json`, `row_count`, `created_at`, `expires_at` |
| `view_rows` | `view_id` FK (CASCADE), `position` INTEGER, `record_uid` FK; `PRIMARY KEY(view_id, position)` — `WITHOUT ROWID` |

### 4.3 التحقق (Validation)

#### `validation_profiles` (ValidationProfiles)
`id` PK, `name` NN, `description`, `is_default` (0/1), `version` INTEGER NN, `updated_at`. `UNIQUE(name)`.

#### `validation_rules` (ValidationRules)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| profile_id | TEXT | NN FK→validation_profiles (CASCADE) |
| rule_type | TEXT | NN CHECK IN (`required`,`empty_cell`,`text_length`,`word_count`,`name_completeness`,`numeric_range`,`date_valid`,`email`,`phone`,`unique`,`allowed_values`,`regex`,`custom_column`,`cross_field`,`numeric_precision`,`invisible_chars`) |
| scope | TEXT | NN CHECK IN (`file`,`sheet`,`column`,`row`,`cell`) |
| canonical_field_id | TEXT | NULL FK→canonical_fields |
| worksheet_column_id | TEXT | NULL FK→worksheet_columns |
| params_json | TEXT | NN json_valid |
| severity | TEXT | NN CHECK IN (`critical`,`warning`,`info`) |
| enabled | INTEGER | NN |
| order_index | INTEGER | NN |

`CHECK (scope IN ('file','sheet') OR canonical_field_id IS NOT NULL OR worksheet_column_id IS NOT NULL)`.

#### `validation_runs`
`id` PK, `profile_id` FK, `profile_snapshot_json` NN (نسخة القواعد وقت التشغيل لضمان قابلية إعادة الإنتاج), `scope_json` (ملفات/أوراق), `job_id` FK→jobs, `status` CHECK IN (`queued`,`running`,`completed`,`failed`,`cancelled`,`superseded`), `stats_json` (يشمل عدد **Passed** لكل قاعدة), `started_at`, `finished_at`.

#### `validation_issues` (ValidationIssues)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK (Issue ID) |
| run_id | TEXT | NN FK→validation_runs (CASCADE) |
| rule_id | TEXT | NN FK→validation_rules |
| severity | TEXT | NN CHECK IN (`critical`,`warning`,`info`) |
| source_file_id | TEXT | NN FK→source_files |
| worksheet_id | TEXT | NN FK→worksheets |
| record_uid | TEXT | NULL FK→records (NULL للقضايا على مستوى الورقة/الملف) |
| cell_ref | TEXT | NULL (`B25` — في نسخة العمل وقت الفحص) |
| row_num / col_num | INTEGER | NULL |
| origin_cell_ref | TEXT | NULL (العنوان في الأصل) |
| original_value | TEXT | NULL (CellValue JSON) |
| explanation_key | TEXT | NN (مفتاح ترجمة) |
| explanation_params_json | TEXT | NULL |
| suggested_value | TEXT | NULL |
| status | TEXT | NN CHECK IN (`open`,`resolved`,`ignored`,`superseded`) |
| resolved_by_op_id | TEXT | NULL FK→operations |

فهارس: `(run_id, severity, status)`, `(worksheet_id, row_num, col_num)`, `(record_uid)`.

> "Passed" لا يُخزن لكل خلية (تضخم)؛ يُخزن كعدادات في `validation_runs.stats_json`.

### 4.4 التنظيف (Cleaning)

#### `cleaning_profiles` (CleaningProfiles)
`id` PK, `name` U NN, `description`, `version`, `updated_at`.

#### `cleaning_rules`
`id` PK, `profile_id` FK (CASCADE), `rule_type` CHECK IN (`trim`,`collapse_spaces`,`nbsp`,`invisible_chars`,`bidi_marks`,`alef_normalize`,`alef_maqsura`,`taa_marbuta`,`tatweel`,`diacritics`,`arabic_digits`,`persian_letters`,`presentation_forms`,`numeric_text`,`date_format`,`custom_regex_replace`), `target_json` (أعمدة/حقول), `params_json`, `enabled`, `order_index`.

#### `cleaning_runs`
`id` PK, `profile_id` FK, `profile_snapshot_json` NN, `job_id`, `status`, `stats_json`, `started_at`, `finished_at`.

#### `cleaning_proposals` (CleaningProposals)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| run_id | TEXT | NN FK→cleaning_runs (CASCADE) |
| record_uid | TEXT | NN FK→records |
| worksheet_id | TEXT | NN FK→worksheets |
| col_index | INTEGER | NN |
| cell_ref | TEXT | NN |
| original_value | TEXT | NN (CellValue JSON) |
| base_value_hash | TEXT | NN (Hash القيمة الحالية وقت الاقتراح ⇒ كشف الاقتراحات القديمة) |
| proposed_value | TEXT | NN |
| applied_rules_json | TEXT | NN (قائمة القواعد التي غيرت القيمة) |
| status | TEXT | NN CHECK IN (`proposed`,`approved`,`rejected`,`applied`,`reverted`,`stale`) |
| operation_item_id | TEXT | NULL FK→operation_items |

`UNIQUE(run_id, record_uid, col_index)`؛ `INDEX(run_id, status)`.

#### انحرافات موثّقة (Phase 5 — الترحيل `w0004`)
- **مرجع العمود:** الجداول `column_mappings` و`validation_rules` تشير إلى العمود بالزوج `(worksheet_id, col_index)` بدلاً من `worksheet_column_id`، لأن صفوف `worksheet_columns` يُعاد بناؤها عند تغيير صف الرأس بينما موضع العمود ثابت (لا عمليات هيكلية — ADR-036). منع ربط عمودين من نفس الورقة بحقل واحد صار `UNIQUE(worksheet_id, canonical_field_id)` بدلاً من Trigger، و`UNIQUE(worksheet_id, col_index)` يضمن حقلاً واحداً لكل عمود.
- **`archived`:** لملفات التحقق والتنظيف عمود `archived` (0/1). حذف ملف له تشغيلات يؤرشفه ويُعاد تسميته `~<آخر 6 أحرف من المعرف>` لتحرير الاسم الفريد؛ `runs.profile_id` يصبح `ON DELETE SET NULL`.
- **`validation_issues.rule_id` بلا FK:** التشغيل يحفظ نسخة القواعد في `profile_snapshot_json`، فتبقى القضية قابلة للتفسير بعد تعديل القاعدة أو حذفها. أُضيف `rule_type` و`status_reason` (سبب التجاهل) للقضايا.
- **`seq`:** للقضايا والاقتراحات عمود `seq` تسلسلي داخل التشغيل مع فهرس `(run_id, seq)` لترقيم الصفحات بمؤشر (keyset) بدلاً من OFFSET.
- **`cleaning_proposals`:** أُضيف `source_file_id` و`row_num` و`decided_at`؛ و`operation_id` (FK→operations) بدلاً من `operation_item_id` لأن الاقتراح يُطبَّق ضمن عملية `cleaning_apply` واحدة لكل ملف (≤ 10,000 خلية لكل عملية).
- **التسلسل (CASCADE):** كل ما يشير إلى ورقة أو سجل يُحذف تتابعياً، فإعادة تحليل الملف (تغيير صف الرأس) تحذف نتائجه القديمة مع سجلاته القديمة.
- **سقف التخزين:** يُخزَّن حتى 200,000 قضية/اقتراح لكل تشغيل؛ ما زاد يُعدّ في `stats_json` (`truncated=true`) ولا يُخزن.
- **التراجع والاستعادة:** التراجع عن عملية `cleaning_apply` أو استعادة الأصل يعيد اقتراحاتها إلى `reverted`، ويعيد فتح القضايا التي حلّتها (`resolved` → `open`). تغيّر قيمة الخلية بعد التشغيل يجعل الاقتراح `stale` عند القرار/التطبيق (مقارنة `base_value_hash`). عند بدء التشغيل بعد عطل، تُعلَّم تشغيلات التحقق/التنظيف العالقة (`queued`/`running`) بأنها `failed` (`{"error":"interrupted"}`) وتبقى نتائجها الجزئية معروضة.
- **القواعد:** أُضيف نوع التنظيف `hamza_carriers` (اختياري، معطل افتراضياً).

### 4.5 المطابقة والتكرار

#### `matching_profiles` (MatchingProfiles)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| name | TEXT | NN U |
| purpose | TEXT | NN CHECK IN (`match`,`duplicates`,`reconcile`) |
| source_worksheet_id | TEXT | NN FK→worksheets (المصدر ⇒ الملف المصدر ضمنياً) |
| target_worksheet_id | TEXT | NULL FK→worksheets (NULL = داخل نفس الورقة/تكرار ذاتي) |
| thresholds_json | TEXT | NN (`exact`,`high`,`medium`,`low`,`minCoverage`) |
| blocking_json | TEXT | NN |
| missing_value_policy | TEXT | NN CHECK IN (`skip`,`penalize`) — الافتراضي للحقول |
| version | INTEGER | NN |
| updated_at | TEXT | NN |

#### `matching_rules` (MatchingRules)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| profile_id | TEXT | NN FK (CASCADE) |
| source_column_id | TEXT | NN FK→worksheet_columns |
| target_column_id | TEXT | NULL FK→worksheet_columns |
| role | TEXT | NN CHECK IN (`primary`,`secondary`,`excluded`) |
| comparator | TEXT | NN CHECK IN (`exact`,`normalized_exact`,`ratio`,`token_sort`,`token_set`,`partial`,`numeric_tolerance`,`date_equal`,`identifier`) |
| weight | REAL | NN CHECK (weight ≥ 0) |
| required | INTEGER | NN |
| field_threshold | REAL | NULL CHECK BETWEEN 0 AND 100 |
| normalization_json | TEXT | NN |
| missing_policy | TEXT | NULL (يتجاوز الافتراضي) |
| conflict_policy | TEXT | NN CHECK IN (`none`,`conflict_if_different`) |

`UNIQUE(profile_id, source_column_id)`.

#### `matching_runs`
`id` PK, `profile_id` FK, `profile_snapshot_json` NN, `job_id`, `status`, `stats_json` (أزواج مرشحة، مقارنات منفذة، أحجام الكتل، الكتل المتجاوزة للحد), `started_at`, `finished_at`.

#### `match_groups` (MatchGroups)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| run_id | TEXT | NN FK (CASCADE) |
| group_type | TEXT | NN CHECK IN (`pair`,`one_to_many`,`many_to_one`,`many_to_many`,`duplicate_cluster`) |
| classification | TEXT | NN CHECK IN (`exact`,`high`,`medium`,`low`,`none`,`conflicting`) |
| max_score / min_pair_score | REAL | NN |
| cohesion_flag | TEXT | NULL CHECK IN (`ok`,`low_cohesion`) |
| status | TEXT | NN CHECK IN (`open`,`kept_both`,`resolved`,`ignored`,`split`) |
| decision_op_id | TEXT | NULL FK→operations |

#### `match_candidates` (MatchCandidates)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| run_id | TEXT | NN FK (CASCADE) |
| group_id | TEXT | NULL FK→match_groups |
| left_record_uid | TEXT | NN FK→records |
| right_record_uid | TEXT | NN FK→records |
| score | REAL | NN CHECK BETWEEN 0 AND 100 |
| coverage | REAL | NN CHECK BETWEEN 0 AND 1 |
| classification | TEXT | NN (نفس قيم المجموعة) |
| reasons_json | TEXT | NN (شرح لكل حقل: القيم المطبعة، المقارن، الدرجة، الوزن، المساهمة، حاضر/ناقص) |
| flags_json | TEXT | NULL (`INSUFFICIENT_EVIDENCE`, `CONFLICT:<field>`) |
| status | TEXT | NN CHECK IN (`candidate`,`confirmed`,`rejected`) |

`UNIQUE(run_id, left_record_uid, right_record_uid)`, `CHECK(left_record_uid <> right_record_uid)`، وللتكرار الذاتي `CHECK(left_record_uid < right_record_uid)` يُفرض في طبقة التطبيق. فهارس: `(run_id, classification)`, `(left_record_uid)`, `(right_record_uid)`.

#### انحرافات موثّقة (Phase 6 — الترحيل `w0005`)
- **مرجع العمود:** `matching_rules` تأخذ `source_col` و`target_col` (موضع العمود في ورقتي الملف الشخصي) بدلاً من `source_column_id`/`target_column_id` — نفس سبب Phase 5 (§4.4). `UNIQUE(profile_id, source_col)`. في التكرار الذاتي (`target_worksheet_id` = NULL) يكون `target_col = source_col`.
- **أعمدة إضافية:**
  - `matching_profiles`: `description` و`archived` (حذف ملف له تشغيلات يؤرشفه كما في Phase 5).
  - `matching_rules`: `params_json` (مثل `tolerance` للمقارن الرقمي) و`order_index`.
  - `match_groups` و`match_candidates`: `seq` (ترقيم keyset)، و`status_reason`، و`decided_at`.
  - `match_groups`: `left_count` و`right_count` و`candidate_count`.
  - `match_candidates`: `left_row` و`right_row` (رقم الصف في كل طرف ⇒ الانتقال إلى الخلية دون قراءة السجل).
- **`thresholds_json`:** المفاتيح `high`,`medium`,`low`,`minCoverage` (لا `exact`: التطابق التام شرط لا عتبة — ADR-020).
- **`blocking_json`:** `{keys:[{sourceCol, method, length}], maxBlockSize, window}` (`window` = Sorted Neighborhood داخل الكتل الكبيرة فقط؛ بلا مفاتيح تُشتق تلقائياً من الحقول الأساسية).
- **`matching_runs.status`** يضيف `superseded` (تشغيل أحدث لنفس الملف الشخصي اكتمل)؛ النتائج تبقى للعرض للقراءة فقط. التشغيلات العالقة بعد عطل تُعلَّم `failed` (`interrupted`) كما في Phase 5. `stats_json` يحفظ إحصاءات Blocking كاملة (انظر API §9 انحرافات) ورمز الفشل `code` عند الفشل.
- **حالات المجموعة المستخدمة في v1:** `open` و`ignored` فقط. القيم `kept_both`/`resolved`/`split` و`cohesion_flag` و`decision_op_id` محجوزة للمرحلة 7 (لا عمليات في المطابقة — اختبار L). قرار الزوج (`confirmed`/`rejected`) على مستوى `match_candidates.status`.
- **التخزين والذاكرة:** حتى 200,000 مرشح لكل تشغيل (الأقوى أولاً، `truncated` في الإحصاءات)؛ المجموعات والشروح تُكتب على دفعات من 2,000 مجموعة.

#### Phase 7 — الترحيل `w0006` (التكرار والدمج والتسوية)
- **`match_groups.primary_record_uid`** (NULL، FK→records، `ON DELETE SET NULL`): السجل الأساسي المختار (`choose_primary`) أو سجل الدمج.
- **حالات المجموعة المفعّلة:** `open`، `ignored`، `kept_both` (قرار «الإبقاء على الاثنين»)، `resolved` (دُمجت). `split` ما زالت محجوزة. `decision_op_id` يشير إلى عملية القرار؛ القرارات `keep_both`/`mark_ignored`/`choose_primary` تُسجَّل كصف في `operations` بلا عناصر وبلا تراجع وبلا تغيير في `revision` (FR-09.06). المجموعة المدموجة لا تقبل قراراً آخر حتى يُتراجع عن الدمج: التراجع يعيدها `open`، والإعادة `resolved` (ما دام `decision_op_id` يشير إلى ذلك الدمج)، واستعادة الأصل تعيد فتحها وتمسح `decision_op_id`.
- **`cohesion_flag`** و`duplicateKind` لا يُخزَّنان: يُحسبان عند العرض (`cohesion` للمجموعات من 3 سجلات فأكثر: `ok` إن كان كل زوج داخلي ≥ العتبة المتوسطة، وإلا `low_cohesion`؛ أكثر من 200 سجل ⇒ `low_cohesion` دون فحص).

#### `reconciliation_sessions`
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| run_id | TEXT | NN U FK→matching_runs (CASCADE) — جلسة واحدة لكل تشغيل |
| source_worksheet_id / target_worksheet_id | TEXT | NN FK→worksheets |
| fields_json | TEXT | NN JSON — أزواج الأعمدة المقارنة `[{left, right, header}]` (أعمدة الملف الشخصي أولاً ثم العناوين المتساوية) |
| stats_json | TEXT | NN JSON — `{items, categories{…}}` |
| created_at | TEXT | NN |

#### `reconciliation_items`
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| session_id | TEXT | NN FK (CASCADE) |
| seq | INTEGER | NN — ترقيم keyset |
| category | TEXT | NN CHECK IN (`only_source`,`only_target`,`identical`,`partial`,`missing_fields`,`conflict`,`duplicate`) |
| left_record_uid / right_record_uid | TEXT | NULL FK→records؛ `CHECK` أحدهما على الأقل |
| left_row / right_row | INTEGER | NULL |
| candidate_id / group_id | TEXT | NULL FK (`SET NULL`) |
| score | REAL | NULL |
| diff_json | TEXT | NULL — حالة كل حقل وقت الإنشاء بحرف: `E` متساوٍ، `D` مختلف، `L`/`R` ناقص في الأيسر/الأيمن، `B` فارغ في الاثنين (للعرض تُحسب الحالة من القيم الحالية) |
| resolution_json | TEXT | NULL |
| status | TEXT | NN CHECK IN (`open`,`resolved`,`applied`,`skipped`) — `identical` ⇒ `resolved` عند الإنشاء |
| operation_id | TEXT | NULL FK→operations — عملية `reconcile_apply` التي طبّقته؛ التراجع يعيده `open` |
| decided_at | TEXT | NULL |

فهارس: `(session_id, seq)`، `(session_id, category)`، `(operation_id)`. المرشحون المرفوضون وفئة `none` لا يدخلون الجلسة؛ مرشح في مجموعة ليست `pair` ⇒ `duplicate`؛ السجلات بلا مرشح ⇒ `only_source`/`only_target`.

### 4.6 العمليات والمعاملات

#### `operations` (Operations)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK (Operation ID) |
| seq | INTEGER | NN U (تسلسل أحادي الاتجاه) |
| op_type | TEXT | NN CHECK IN (`cell_set`,`merge_fields`,`cleaning_apply`,`reconcile_apply`,`keep_both`,`mark_ignored`,`choose_primary`,`compensation`,`restore_original`) — SCOPE_V1 §4 |
| status | TEXT | NN CHECK IN (`draft`,`previewed`,`applied`,`committing`,`committed`,`failed`,`reverted`,`rolled_back`,`rejected`) |
| destructive | INTEGER | NN |
| approval | TEXT | NN CHECK IN (`not_required`,`pending`,`approved`,`rejected`) |
| approved_by | TEXT | NULL (`local-user` في V1) |
| approved_at | TEXT | NULL |
| confirmation_token_hash | TEXT | NULL (Hash المعاينة التي وافق عليها المستخدم) |
| reason | TEXT | NULL (سبب التغيير — FR-14) |
| source_context_json | TEXT | NULL (`{"cleaningRunId":…}` أو `{"matchGroupId":…}`) |
| reverts_op_id | TEXT | NULL FK→operations |
| save_id | TEXT | NULL FK→save_journal (آخر حفظ كتب عناصرها) |
| idempotency_key | TEXT | NULL U |
| validation_result_json | TEXT | NULL (نتيجة التحقق بعد التنفيذ) |
| error_json | TEXT | NULL |
| applied_at / committed_at | TEXT | NULL |

فهارس: `(status)`, `(save_id)`.

> `keep_both` / `mark_ignored` / `choose_primary` لا تنتج `operation_items` ولا تكتب في الملف؛ تحدّث `match_groups` فقط وتُدقق. `restore_original` عملية مدمرة تتطلب تأكيداً: تعيد `current_values = original_values` لكل سجلات الملف وتنشئ إصداراً `restored_original` (نسخة بايتية من v0001).

#### `operation_items` (OperationItems)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| operation_id | TEXT | NN FK→operations |
| item_seq | INTEGER | NN |
| kind | TEXT | NN CHECK IN (`cell_set`) — تعديل خلية موجودة فقط (ADR-036) |
| source_file_id | TEXT | NN FK→source_files |
| worksheet_id | TEXT | NN FK→worksheets |
| record_uid | TEXT | NN FK→records |
| col_index | INTEGER | NN |
| location_json | TEXT | NN (`{"sheet":"…","row":25,"col":2,"ref":"B25"}` — الموقع ثابت قبل/بعد) |
| old_value | TEXT | NN (CellValue) |
| new_value | TEXT | NN (CellValue) |
| status | TEXT | NN CHECK IN (`pending`,`applied`,`committed`,`reverted`,`failed`) |

`UNIQUE(operation_id, item_seq)`؛ `INDEX(source_file_id, status)` (لجمع العناصر المعلقة لكل ملف عند الـ Commit)؛ `INDEX(record_uid)`.

#### `save_journal` (يحل محل `commit_transactions` و `checkpoints` — ADR-037)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| source_file_id | TEXT | NN FK→source_files (ملف واحد لكل حفظ) |
| kind | TEXT | NN CHECK IN (`save`,`restore_original`) |
| state | TEXT | NN CHECK IN (`writing`,`verified`,`committed`,`aborted`) |
| base_version_id | TEXT | NN FK→workbook_versions |
| staged_relpath | TEXT | NULL |
| expected_sha256 | TEXT | NULL |
| new_version_id | TEXT | NULL FK→workbook_versions |
| error_json | TEXT | NULL |
| updated_at | TEXT | NN |

`INDEX(state)` — Recovery عند الإقلاع يعالج كل صف بحالة `writing|verified` (`ARCHITECTURE.md §8`). هذا هو "سجل الحفظ البسيط لكل ملف".

> **محذوف (SCOPE_V1 S-3):** جداول `checkpoints` و `checkpoint_versions` و `commit_transactions` متعددة الملفات.

### 4.7 التدقيق والتصدير والمهام

#### `audit_logs` (AuditLogs) — Append-only
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| seq | INTEGER | NN U |
| at | TEXT | NN |
| event_type | TEXT | NN (`operation.applied`, `operation.committed`, `operation.reverted`, `file.imported`, `file.removed`, `file.restored_original`, `export.completed`, `decision.recorded`, …) |
| actor | TEXT | NN (`local-user`) |
| operation_id | TEXT | NULL FK→operations |
| operation_item_id | TEXT | NULL FK→operation_items |
| source_file_id | TEXT | NULL FK→source_files |
| worksheet_name | TEXT | NULL |
| location | TEXT | NULL (`B25` أو `row 25`) |
| old_value / new_value | TEXT | NULL |
| reason | TEXT | NULL |
| approval_status | TEXT | NULL |
| result | TEXT | NN CHECK IN (`success`,`failure`) |
| rollback_status | TEXT | NN CHECK IN (`none`,`reverted`,`rolled_back`) |
| prev_hash | TEXT | NN |
| entry_hash | TEXT | NN U |

Triggers: `BEFORE UPDATE ON audit_logs → RAISE(ABORT,'audit log is append-only')` و `BEFORE DELETE` كذلك. تغيير حالة التراجع يتم بإضافة حدث جديد يشير للعملية (وليس تعديل الصف). `INDEX(operation_id)`, `INDEX(at)`، و (P8، w0007، لمرشحات صفحة سجل التدقيق) `INDEX(event_type)`, `INDEX(source_file_id)`.

#### `export_jobs` (ExportJobs) — منفذ في P8 (ترحيل `w0007_exports`)
| العمود | النوع | القيود |
|---|---|---|
| id | TEXT | PK |
| source_file_id | TEXT | NN FK→source_files ON DELETE CASCADE *(إضافة P8: قائمة التصدير لكل ملف)* |
| export_type | TEXT | NN CHECK IN (`corrected_workbook`,`xls_converted`) — لا تقارير (ADR-038)؛ الملف الموحد مؤجل (Q-13) |
| format | TEXT | NN CHECK IN (`xlsx`,`xlsm`,`csv`) |
| source_version_id | TEXT | NULL FK→workbook_versions ON DELETE SET NULL |
| source_version_no | INTEGER | NN *(إضافة P8: يبقى معروفاً بعد حذف الإصدار؛ يدخل في الاسم الافتراضي)* |
| params_json | TEXT | NN |
| target | TEXT | NN CHECK IN (`download`,`export_folder`) |
| file_name | TEXT | NN *(إضافة P8: الاسم المنقّح للملف الناتج)* |
| target_path | TEXT | NULL (المسار النهائي عند `export_folder` فقط) |
| temp_relpath | TEXT | NULL (الملف المؤقت في مجلد الوجهة أثناء النشر؛ يحذفه الاسترداد) |
| stored_relpath | TEXT | NULL *(إضافة P8: نسخة التنزيل `exports/{id}.{fmt}` داخل المساحة؛ يُحتفظ بآخر 10)* |
| status | TEXT | NN CHECK IN (`queued`,`running`,`verifying`,`completed`,`failed`,`cancelled`) |
| verification_report_json | TEXT | NULL |
| error_json | TEXT | NULL *(إضافة P8: `{code, messageKey, params}`)* |
| sha256 | TEXT | NULL |
| size_bytes | INTEGER | NULL *(إضافة P8)* |
| overwritten | INTEGER | NN DEFAULT 0 *(إضافة P8: استُبدل ملف موجود بعد تأكيد صريح)* |
| job_id | TEXT | NULL — **بلا FK** (انحراف P8: سجل `jobs` قد يُنظف قبل سجل التصدير؛ الرابط معلوماتي) |
| created_at | TEXT | NN |
| finished_at | TEXT | NULL |
| purged_at | TEXT | NULL *(إضافة P8: وقت حذف نسخة التنزيل القديمة)* |

`INDEX(source_file_id)`, `INDEX(status)`. الاسترداد عند فتح المساحة: كل صف `queued`/`running`/`verifying` ⇒ `failed` مع `EXPORT_INTERRUPTED`، حذف الملف المؤقت وملف `staging/`، وحدث تدقيق `export.failed`. إعداد مجلد التصدير محفوظ في `app_settings` (الكتالوج) بالمفتاح `export.folder`.

#### `jobs`
`id` PK, `kind` NN, `status` CHECK IN (`queued`,`running`,`succeeded`,`failed`,`cancelling`,`cancelled`,`interrupted`), `progress` REAL CHECK 0..1, `stage_key`, `message_key`, `cancellable` INTEGER, `payload_json`, `result_json`, `error_json`, `started_at`, `finished_at`, `heartbeat_at`. `INDEX(status)`.

#### `ui_state`
`key` PK, `value_json`, `updated_at` — لاستعادة الجلسة (الورقة المفتوحة، الموضع، الفلاتر).

---

## 5. المعاملات على مستوى القاعدة

| حالة الاستخدام | حدود المعاملة |
|---|---|
| تطبيق عملية (قبل الحفظ) | معاملة واحدة: `operations` + `operation_items` + `records.current_values` + `audit_logs` + `workspace.revision/ops_seq` |
| حفظ ملف واحد | خطوة 7 في `ARCHITECTURE.md §8`: `workbook_versions` + `working_copies` + `operations` + `operation_items` + `audit_logs` + `save_journal` |
| تشغيل تحقق/تنظيف/مطابقة | كتابة النتائج على دفعات (Batch inserts) داخل معاملات متوسطة الحجم؛ التشغيل يُعلَّم `completed` في النهاية فقط؛ التشغيل السابق يُعلَّم `superseded` |
| استيراد السجلات | دفعات من 5,000 صف لكل معاملة (يُضبط بالقياس)؛ الملف لا يصبح `analyzed` إلا بعد اكتمال الكل |

**التزامن المتفائل:** كل طلب مغيّر يرسل `If-Match: "<revision>"`؛ إن اختلف ⇒ `412 Precondition Failed` مع `currentRevision`.

---

## 6. الترحيلات (Migrations)

- `backend/app/infrastructure/database/migrations/catalog/` و `…/workspace/`.
- كل ترحيل: Upgrade **و** Downgrade (حيث أمكن)، واختبار آلي: إنشاء قاعدة من الصفر ← head ← downgrade ← upgrade.
- قبل الترحيل: نسخة مؤقتة من القاعدة عبر `sqlite3.Connection.backup()` إلى `staging/` تُحذف فور نجاح الترحيل و `integrity_check` (حماية تقنية للترقية فقط — ليست ميزة نسخ احتياطي؛ لا مجلد `backups/` — ADR-037).
- إصدار المخطط يُسجل في `alembic_version` وفي `catalog.workspace_registry.schema_revision`.
- اختبار "مخطط ORM = مخطط الترحيلات" (`alembic check`) في CI.

---

## 7. سلامة البيانات — فحوص آلية

| الفحص | التوقيت |
|---|---|
| `PRAGMA foreign_keys` = 1 لكل اتصال | اختبار وحدة + عند فتح الاتصال |
| `PRAGMA quick_check` | كل فتح مساحة |
| `integrity_check` + `foreign_key_check` | بعد الترحيل والاستعادة |
| سلسلة Hash في `audit_logs` | أمر "تحقق من سجل التدقيق" + اختبار |
| `working_copies.current_version` ملفه موجود و sha256 مطابق | عند الفتح (lazy) وقبل Commit/Export |
| ملفات `vault/originals` مطابقة لـ `source_files.sha256` | عند الفتح (عينات) + أمر فحص كامل |
| لا صفوف `save_journal` عالقة (`writing`/`verified`) ولا ملفات مؤقتة يتيمة في `staging/` | Recovery عند الإقلاع |
