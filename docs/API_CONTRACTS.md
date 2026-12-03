# DataGuard Excel — API Contracts (React ⇄ FastAPI)

| البند | القيمة |
|---|---|
| الإصدار | `v1` — مسودة (منفذ منها `/system/health` و `/system/info` فقط — Phase 1). النطاق وفق `SCOPE_V1.md` |
| مصدر الحقيقة بعد التنفيذ | OpenAPI المولّد من FastAPI ← `shared/contracts/openapi.json` ← عميل TS مولّد بـ `@hey-api/openapi-ts` (ADR-031) |
| الأساس | `http://127.0.0.1:<port>/api/v1` |

> هذا المستند يحدد **الشكل والسلوك المتفق عليه**. أي اختلاف لاحق بين التنفيذ وهذا المستند يجب أن يُحدَّث هنا في نفس الـ PR.

---

## 1. القواعد العامة

| الموضوع | القاعدة |
|---|---|
| الترميز | JSON UTF-8. أسماء الحقول **camelCase** (Pydantic `alias_generator=to_camel`, `populate_by_name=True`). |
| المعرفات | ULID كنص (`"01JF3Z…"`). |
| الزمن | ISO-8601 UTC. |
| الأرقام الحرجة | قيم الخلايا تُرسل دائماً مع `raw` نصي (انظر §3) — لا تعتمد الواجهة على JSON number لقيم الخلايا. |
| الإصدارات | المسار `/api/v1`. تغيير غير متوافق ⇒ `/api/v2`. |
| المصادقة | Web: Cookie `dg_session` (HttpOnly, SameSite=Strict) + Header `X-DataGuard-CSRF` لكل طلب غير GET. لا وضع Desktop ولا Bearer (ADR-035). |
| فحوص الشبكة | Host allowlist، Origin allowlist (ADR-017). الفشل ⇒ `403 HOST_NOT_ALLOWED` / `ORIGIN_NOT_ALLOWED`. |
| التزامن | الطلبات المغيرة لبيانات المساحة ترسل `If-Match: "<workspaceRevision>"`. عدم التطابق ⇒ `412 CONCURRENCY_CONFLICT`. الاستجابات تعيد `ETag: "<revision>"`. |
| عدم التكرار | `POST` المغيّرة تقبل `Idempotency-Key` (ULID من الواجهة)؛ تكرار المفتاح يعيد نفس النتيجة. |
| المهام الطويلة | `202 Accepted` + `{"jobId": "…"}` + Header `Location: /api/v1/jobs/{id}`. |
| الترقيم | `?limit=&cursor=` للقوائم (افتراضي 50، أقصى 500). الشبكة تستخدم نطاقات صفوف (§6). |
| حجم الطلب | حد رفع قابل للضبط (افتراضي مقترح 200MB للملف)؛ تجاوز ⇒ `413 FILE_TOO_LARGE`. |
| اللغة | الخادم لا يعيد نصوصاً مترجمة؛ يعيد `messageKey` + `params`. |

---

## 2. نموذج الأخطاء (RFC 9457 Problem Details)

`Content-Type: application/problem+json`

```json
{
  "type": "https://dataguard.local/problems/preservation-risk-blocked",
  "title": "Operation blocked by preservation policy",
  "status": 409,
  "code": "PRESERVATION_RISK_BLOCKED",
  "messageKey": "errors.preservation.blocked",
  "params": { "feature": "sparklines", "sheet": "الطلاب" },
  "details": [ { "feature": "x14:sparklineGroups", "risk": "BLOCK", "reasonKey": "risk.cell_edit.unsupported_feature" } ],
  "traceId": "01JF…"
}
```

> `type` معرّف URI ثابت ولا يتم طلبه عبر الشبكة.

| code | HTTP | المعنى |
|---|---|---|
| `VALIDATION_ERROR` | 422 | مدخلات غير صالحة (تفاصيل حقلية في `details`) |
| `NOT_FOUND` | 404 | مورد غير موجود |
| `CONCURRENCY_CONFLICT` | 412 | `If-Match` لا يطابق الـ revision الحالي |
| `CONFIRMATION_REQUIRED` | 409 | عملية مدمرة بلا رمز تأكيد صالح |
| `CONFIRMATION_MISMATCH` | 409 | الرمز لا يطابق المعاينة الحالية (تغيرت البيانات) |
| `PRESERVATION_RISK_BLOCKED` | 409 | تقييم المخاطر منع العملية |
| `UNRESOLVED_CONFLICT` | 409 | دمج/تسوية بحقول غير محسومة المصدر (BR-06/BR-08) |
| `STALE_PROPOSAL` | 409 | قيمة الخلية تغيرت بعد توليد الاقتراح |
| `UNSUPPORTED_FORMAT` | 415 | XLSB / ODS / Strict / مشفر … |
| `FILE_TOO_LARGE` | 413 | |
| `UNSAFE_ARCHIVE` | 422 | Zip bomb / Path traversal / XML خطير |
| `DUPLICATE_FILE` | 409 | نفس الـ sha256 موجود فعلاً (مع `existingFileId`) |
| `PATH_NOT_ALLOWED` | 403 | مجلد التصدير المضبوط خارج الجذور المسموحة |
| `JOB_NOT_CANCELLABLE` | 409 | |
| `EXPORT_VERIFICATION_FAILED` | 500 | الملف الناتج فشل في التحقق (لم يُعتمد) |
| `UNSAVED_CHANGES` | 409 | تصدير ملف به تغييرات غير محفوظة |
| `SAVE_IN_PROGRESS` | 409 | حفظ آخر جارٍ لنفس الملف |
| `HOST_NOT_ALLOWED` / `ORIGIN_NOT_ALLOWED` / `UNAUTHORIZED` | 403/403/401 | |
| `CSRF_FAILED` | 403 | Header `X-DataGuard-CSRF` مفقود أو لا يطابق الجلسة (Phase 2) |
| `PRECONDITION_REQUIRED` | 428 | طلب مغيّر بلا `If-Match` (Phase 2) |
| `WORKSPACE_NAME_TAKEN` | 409 | اسم مستخدم لمساحة غير مؤرشفة (Phase 2) |
| `WORKSPACE_UNAVAILABLE` | 409 | مجلد/قاعدة المساحة مفقودة أو فشل `quick_check` (Phase 2) |
| `WORKSPACE_ARCHIVED` | 409 | عملية غير مسموحة على مساحة مؤرشفة |
| `RUN_NOT_READY` | 409 | تشغيل تحقق/تنظيف لم يكتمل أو فشل أو أُلغي أو حلّ محله تشغيل أحدث (Phase 5) |
| `PROFILE_NAME_TAKEN` | 409 | اسم ملف تحقق/تنظيف/مطابقة مستخدم في المساحة (Phase 5، والمطابقة في Phase 6) |
| `BLOCKING_REQUIRED` | 422 | مطابقة بلا مفاتيح تجميع والأزواج الممكنة > 1,000,000 (`params.pairs`, `params.limit`) (Phase 6) |
| `TOO_MANY_PAIRS` | 422 | مفاتيح التجميع تولّد أكثر من 10,000,000 زوج مرشح؛ يُعلَّم التشغيل `failed` مع `stats.code` (Phase 6) |
| `INTEGRITY_VIOLATION` | 500 | بايتات/بيانات لا تطابق المسجل (لا تُتجاهل بصمت) |
| `INTERNAL_ERROR` | 500 | بدون تفاصيل حساسة |

---

## 3. الأنواع المشتركة (Shared Schemas)

```ts
// موقع الخلية — يربط كل نتيجة بمكانها الأصلي والحالي (Prompt M2)
type CellLocation = {
  fileId: string; worksheetId: string; sheetName: string;
  recordUid?: string;           // المعرف الثابت للسجل
  row: number; col: number;     // 1-based في نسخة العمل الحالية
  ref: string;                  // "B25"
  originRow?: number; originRef?: string;  // في الملف الأصلي
};

// قيمة خلية مُرمّزة بالنوع — "raw" هو النص الحرفي كما في XML (يمنع فقدان الدقة)
type CellValue =
  | { t: "z" }                                          // فارغة
  | { t: "s"; raw: string; rich?: boolean }              // نص (rich=true: تنسيق جزئي سيُفقد عند التعديل)
  | { t: "n"; raw: string; display?: string }            // رقم: raw="12345678901234567"
  | { t: "b"; raw: "0" | "1" }
  | { t: "d"; raw: string; serial?: string; display?: string } // تاريخ (ISO + الرقم التسلسلي، يراعي date1904)
  | { t: "e"; raw: string }                              // خطأ Excel مثل "#N/A"
  | { t: "f"; formula: string; cached?: CellValue; stale?: boolean; kind?: "normal"|"shared"|"array" };

type CellMeta = { styleId?: number; numFmt?: string; hidden?: boolean; merged?: string; locked?: boolean };

type Severity = "critical" | "warning" | "info";
type MatchClass = "exact" | "high" | "medium" | "low" | "none" | "conflicting";

type Job = {
  id: string; kind: string;
  status: "queued"|"running"|"succeeded"|"failed"|"cancelling"|"cancelled"|"interrupted";
  progress: number;            // 0..1
  stageKey?: string; messageKey?: string; params?: Record<string, unknown>;
  cancellable: boolean;
  result?: unknown; error?: Problem;
  createdAt: string; startedAt?: string; finishedAt?: string;
};

type Page<T> = { items: T[]; nextCursor?: string; total?: number };
```

---

## 4. النظام والمصادقة

| Method | Path | الوصف | الاستجابة |
|---|---|---|---|
| GET | `/system/health` | جاهزية الخادم (بدون مصادقة؛ لا يكشف بيانات) | `{status:"ready"\|"starting", version}` |
| GET | `/system/info` | الوضع، الإصدارات، مسار البيانات، حدود الإعدادات | `SystemInfo` |
| POST | `/system/shutdown` | إيقاف منظم (يرفض إن كان هناك حفظ جارٍ ⇒ 409) | `202` |
| GET | `/auth/bootstrap?otp=` | يستهلك OTP لمرة واحدة، يضبط Cookie، يعيد توجيه إلى `/` | `303` |
| GET | `/system/offline-check` | تقرير ذاتي: لا اتصالات صادرة، CSP مفعلة، الأصول محلية — **لم يُنفذ بعد** (مخطط لـ P8/P10) | `OfflineReport` |
| POST | `/auth/launcher-otp` | داخلي للمُشغّل فقط (خارج OpenAPI): يتطلب `X-DataGuard-Launcher` من ملف القفل، يعيد OTP جديداً للتشغيل الثاني | `{otp}` |

---

## 5. مساحات العمل والملفات

| Method | Path | الوصف | الطلب | الاستجابة |
|---|---|---|---|---|
| GET | `/workspaces` | قائمة المساحات | — | `Page<Workspace>` |
| POST | `/workspaces` | إنشاء | `{name}` | `201 Workspace` |
| GET | `/workspaces/{wsId}` | تفاصيل + revision + إحصاءات | — | `Workspace` |
| PATCH | `/workspaces/{wsId}` | إعادة تسمية / أرشفة / استعادة (منفذ في P2). `settings` مؤجل لصفحة الإعدادات | `{name?, archived?}` + If-Match (بدونه ⇒ 428، قديم ⇒ 412 + `ETag` الحالي) | `Workspace` |
| POST | `/workspaces/{wsId}/integrity-check` | فحص سلامة كامل كمهمة قابلة للإلغاء: `integrity_check` + `foreign_key_check` + سلسلة التدقيق (منفذ في P2) | — | `202 {jobId}` + `Location` |
| POST | `/workspaces/{wsId}/open` | فتح (ترحيل + فحص + Recovery) | — | `{workspace, recovery: RecoveryReport}` |
| GET | `/workspaces/{wsId}/session` | حالة الجلسة المحفوظة | — | `UiState` |
| PUT | `/workspaces/{wsId}/session` | حفظ حالة الجلسة | `UiState` | `204` |
| POST | `/workspaces/{wsId}/files` | رفع ملف/ملفات — multipart، الحقل `files` مكرراً (حتى 20 ملفاً؛ الطريقة الوحيدة للاستيراد؛ لا استيراد بالمسارات — ADR-035). الملف المرفوض عند الفحص لا يُفشل الدفعة بل يظهر في `rejected`؛ الملف المكرر (نفس sha256) يُعاد بـ `duplicateOf` ولا يُحلَّل ثانية إلا إن كان تحليله السابق فاشلاً | multipart | `202 {files: SourceFile[], rejected: [{filename, code, messageKey, params}], jobId \| null}` |
| GET | `/workspaces/{wsId}/files` | قائمة الملفات | `?status=` | `Page<SourceFile>` |
| GET | `/files/{fileId}` | تفاصيل الملف | — | `SourceFile` |
| DELETE | `/files/{fileId}` | إزالة من المساحة (الأصل لا يُحذف) — **يتطلب تأكيداً** | `{confirm:true}` + If-Match | `200 SourceFile(status=removed)` |
| POST | `/files/{fileId}/replace` | استبدال بنسخة جديدة — معاينة الأثر ثم تأكيد | multipart + `confirmationToken?` | `200 ReplacePreview` أو `202 {jobId}` |
| GET | `/files/{fileId}/history` | تاريخ الاستيراد | — | `ImportHistoryEntry[]` |

```ts
type SourceFile = {
  id: string; displayName: string; originalFilename: string;   // المتصفح لا يكشف المسار الأصلي
  format: "xlsx"|"xlsm"|"csv"|"xls"; sha256: string; sizeBytes: number; originalMtime?: string;
  status: "new"|"analyzing"|"analyzed"|"has_issues"|"processed"|"failed"|"removed";
  compatibility?: "full"|"limited"|"read_only"|"blocked";
  sheetCount?: number; recordCount?: number;
  duplicateOf?: string;          // عند اكتشاف ملف مستورد سابقاً
  currentVersion?: { id: string; versionNo: number; sha256: string };
  pendingChanges: number;
};
```

---

## 6. المصنفات والأوراق والشبكة

| Method | Path | الوصف | الاستجابة |
|---|---|---|---|
| GET | `/workbooks/{fileId}/manifest` | ملخص الـ Manifest للإصدار الحالي | `ManifestSummary` |
| GET | `/workbooks/{fileId}/risk` | تقييم التوافق والمخاطر | `RiskAssessment` |
| GET | `/workbooks/{fileId}/worksheets` | الأوراق بالترتيب الأصلي | `Worksheet[]` |
| GET | `/worksheets/{wsId}` | تفاصيل الورقة (الأبعاد، الرأس، الأعمدة، الخصائص) | `WorksheetDetail` |
| PUT | `/worksheets/{wsId}/header` | تأكيد/تعديل صف الرأس ومنطقة البيانات (يعيد الاستخراج كـ Job) | `202 {jobId}` |
| POST | `/worksheets/{wsId}/views` | إنشاء View Snapshot (ترتيب/تصفية/بحث) | `{viewId, rowCount}` |
| GET | `/worksheets/{wsId}/rows` | كتلة صفوف للشبكة | `RowBlock` |
| GET | `/worksheets/{wsId}/cells/{ref}` | تفاصيل خلية: الأصلية/الحالية/الصيغة/النمط/القضايا/التاريخ | `CellDetail` |
| GET | `/worksheets/{wsId}/locate` | `?ref=A25` أو `?issueId=` أو `?recordUid=` ⇒ موضع في الـ view | `{viewRowIndex, colId, location}` |
| GET | `/worksheets/{wsId}/issues/navigate` | `?viewId=&from=B25&direction=next\|prev\|first&severity=` | `{issue?, location?}` |
| POST | `/worksheets/{wsId}/search` | بحث نصي (مطبع اختيارياً) | `Page<CellLocation & {snippet}>` |
| GET | `/worksheets/{wsId}/views/{viewId}/rows` | `?start=&end=` (مواضع 0-based، end حصري، ≤ 500) ⇒ صفوف الـ view مع `originals` للأعمدة المعدلة (وضع عرض الأصلي) | `ViewRowBlock` |

> **ملاحظات التنفيذ (المرحلة 4):**
> - صفوف الـ view تُقرأ من مسار مستقل `/views/{viewId}/rows` بدلاً من `viewId` على `/rows`؛ يبقى `/rows?startRow&endRow` بأرقام صفوف Excel للمفتش.
> - `POST /views` يعيد `{viewId, worksheetId, rowCount, natural}`. الـ view الطبيعي (بدون ترتيب/تصفية/بحث) يشمل صف الرأس ولا يُخزَّن؛ غير الطبيعي يستبعد صف الرأس. يُحتفظ بآخر 4 views لكل ورقة وتُحذف عند فتح مساحة العمل؛ view منتهٍ ⇒ 404 (أعد الإنشاء).
> - `locate` يدعم `?ref=` و`?viewId=` الآن فقط (`issueId` في المرحلة 5) ويعيد `{row, col, ref, recordUid?, viewIndex?}`؛ غياب `viewIndex` = الصف خارج الـ view.
> - `search` جسمه `{q, afterRow, limit≤200}` ويعيد `{items[{recordUid,row,col,ref,text}], nextAfterRow?}` (ترقيم بالصف بدلاً من cursor معتم). البحث يطبق التطبيع العربي لمفاتيح المطابقة دائماً (ADR-019) على الفهرس والاستعلام معاً.

```ts
// GET /worksheets/{wsId}/rows?viewId=&startRow=0&endRow=200&cols=1-30
type RowBlock = {
  viewId: string; startRow: number; endRow: number; rowCount: number;  // rowCount = إجمالي الـ view
  columns: { index: number; letter: string; header?: string; hidden: boolean }[];
  rows: {
    recordUid: string; row: number;               // رقم صف Excel (ثابت — لا عمليات هيكلية)
    cells: (CellValue & { m?: CellMeta; edited?: boolean; issue?: Severity })[];
  }[];
};

type RiskAssessment = {
  fileId: string; versionId: string;
  overall: "OK"|"WARN"|"READ_ONLY"|"BLOCKED";
  features: { feature: string; present: boolean; count?: number;
              cellEdit: "OK"|"WARN"|"BLOCK";      // لا تقييم هيكلي — ADR-036
              reasonKey: string; locations?: string[] }[];
};
```

---

## 7. التحقق (Validation)

| Method | Path | الوصف |
|---|---|---|
| GET/POST | `/validation/profiles` | قائمة / إنشاء ملف شخصي |
| GET/PUT/DELETE | `/validation/profiles/{id}` | (الحذف مرفوض إن كانت هناك تشغيلات — يُؤرشف) |
| POST | `/validation/profiles/{id}/rules` · PUT/DELETE `/validation/rules/{ruleId}` | إدارة القواعد |
| POST | `/validation/runs` | `{profileId, scope:{fileIds?, worksheetIds?}}` ⇒ `202 {runId, jobId}` |
| GET | `/validation/runs/{runId}` | الحالة والإحصاءات (تشمل Passed لكل قاعدة) |
| GET | `/validation/runs/{runId}/issues` | `?severity=&status=&worksheetId=&ruleId=&cursor=` ⇒ `Page<ValidationIssue>` |
| PATCH | `/validation/issues/{issueId}` | `{status:"ignored", reason}` (ليس تعديل بيانات) |

```ts
type ValidationRule = {
  id: string; ruleType: "required"|"empty_cell"|"text_length"|"word_count"|"name_completeness"|
    "numeric_range"|"date_valid"|"email"|"phone"|"unique"|"allowed_values"|"regex"|"custom_column"|
    "cross_field"|"numeric_precision"|"invisible_chars";
  scope: "file"|"sheet"|"column"|"row"|"cell";
  target: { canonicalFieldId?: string; worksheetColumnId?: string };
  params: Record<string, unknown>;   // مخطط لكل نوع، مثل name_completeness: {minParts:4, compoundPrefixes:["عبد","أبو"]}
  severity: Severity; enabled: boolean; order: number;
};
type ValidationIssue = {
  id: string; ruleId: string; ruleType: string; severity: Severity;
  location: CellLocation; originalValue?: CellValue;
  explanationKey: string; explanationParams?: Record<string, unknown>;
  suggestedValue?: CellValue; status: "open"|"resolved"|"ignored"|"superseded";
};
```

---

## 8. التنظيف (Cleaning)

| Method | Path | الوصف |
|---|---|---|
| GET/POST | `/cleaning/profiles` · `/cleaning/profiles/{id}` | إدارة الملفات والقواعد |
| POST | `/cleaning/preview` | معاينة فورية لقيمة نصية (للإعدادات): `{value, rules}` ⇒ `{proposed, appliedRules, invisibleChars[]}` |
| POST | `/cleaning/runs` | `{profileId, scope}` ⇒ `202 {runId, jobId}` — **Preview Only** (لا تغيير بيانات) |
| GET | `/cleaning/runs/{runId}/proposals` | `?status=&ruleType=&worksheetId=` ⇒ `Page<CleaningProposal>` |
| POST | `/cleaning/runs/{runId}/decisions` | `{approve: id[] , reject: id[]}` أو `{approveAll:true, filter}` |
| POST | `/cleaning/runs/{runId}/apply` | ينشئ **Operation** (`batch_clean`) من المعتمد فقط ⇒ `OperationPreview` (يتبع دورة §11) |

```ts
type CleaningProposal = {
  id: string; location: CellLocation;
  originalValue: CellValue; proposedValue: CellValue;
  appliedRules: { ruleType: string; descriptionKey: string }[];
  invisibleChars?: { codepoint: string; name: string; index: number }[];
  status: "proposed"|"approved"|"rejected"|"applied"|"reverted"|"stale";
};
```

---

### انحرافات موثّقة — §7/§8/§9 كما نُفذت في Phase 5
- **المجموعات متداخلة تحت المساحة:** `GET/POST /workspaces/{wsId}/validation/profiles`، `…/validation/runs`، `…/cleaning/profiles`، `…/cleaning/runs`، `…/canonical-fields`، `GET/PUT …/column-mappings`. الكيانات تبقى بمسارات مسطحة وتُحدد بالمعرف: `/validation/{profiles,rules,runs,issues}/{id}`، `/cleaning/{profiles,runs}/{id}`، `DELETE /canonical-fields/{id}`.
- **الهدف:** `target: {canonicalFieldId?} | {worksheetId, col}` (بدلاً من `worksheetColumnId` — انظر DATABASE.md §4.4 انحرافات). قواعد التنظيف تأخذ `targets[]` (فارغة = كل الأعمدة النصية، مع تخطي أعمدة المعرفات/الهواتف تلقائياً). نطاقا `row`/`cell` يتطلبان `params.rowFrom`.
- **عدادات مختصرة:** `GET /validation/runs/{id}/counts` ⇒ `{bySeverity, byStatus, byRule}` و`GET /cleaning/runs/{id}/counts` ⇒ `{byStatus, byRule}`.
- **تطبيق اقتراح قضية:** `POST /validation/issues/{id}/apply-suggestion` `{acknowledgedRisks[]}` (مع `If-Match`) ينشئ عملية `cell_set` ويعلّم القضية `resolved`.
- **التطبيق:** `POST /cleaning/runs/{id}/apply` `{proposalIds[] | fileId, acknowledgedRisks[]}` مع `If-Match` ⇒ `{operation, applied, remaining}`؛ عملية `cleaning_apply` واحدة لملف واحد وحتى 10,000 خلية لكل استدعاء (`remaining` لما تبقى). لا رمز تأكيد مستقل: مخاطر `WARN` تُعاد كـ `409 CONFIRMATION_REQUIRED` مع `params.risks` ويُعاد الطلب بعد إقرارها في `acknowledgedRisks`؛ مخاطر `BLOCK` ترفض العملية كلها (`PRESERVATION_RISK_BLOCKED`) — نفس فحص `cell_set` المسبق. الأوراق للقراءة فقط (CSV/XLS) تُتخطى عند التشغيل (`stats.skippedWorksheets`) فلا تُولد لها اقتراحات.
- **القرارات:** `{approve[], reject[], reset[]}` أو `{approveAll|rejectAll: true, filter:{status?, ruleType?, worksheetId?, fileId?}}`، وتُنفَّذ على دفعات (keyset) لدعم 500 ألف اقتراح؛ تتطلب تشغيلاً مكتملاً (`RUN_NOT_READY`).
- **المعاينة:** `POST /cleaning/preview` `{value, rules}` ⇒ `{value, rules[{ruleType, descriptionKey}], invisibleChars[]}`.
- **الإصدار (Revision):** إعدادات الملفات والقرارات وحالة القضايا لا ترفع `revision` الملف (ليست تعديل بيانات) لكنها تُدقق جميعها؛ التطبيقان فقط يأخذان `If-Match` ويرفعان الإصدار. التراجع عبر `POST /transactions/{undo,redo}` (§11) ويعيد الاقتراحات إلى `reverted` والقضايا إلى `open`.
- **التدقيق المجمّع:** أحداث تدقيق خلايا عملية التطبيق (حدث لكل خلية) تُضاف إلى نفس سلسلة الـ Hash بإدراج جماعي واحد (`append_audit_many`) بدلاً من إدراج لكل حدث — للأداء فقط (10k خلية: 14.6s ⇐ 4.0s). القرارات تُدقق بحدث ملخص واحد لكل طلب (`cleaning.decisions` مع الأعداد).
- **نوع العملية:** `cleaning_apply` (بدلاً من `batch_clean` في جدول §8).

## 9. المطابقة والتكرار والتسوية

| Method | Path | الوصف |
|---|---|---|
| GET/POST | `/matching/profiles` · GET/PUT/DELETE `/matching/profiles/{id}` | ملفات المطابقة |
| POST | `/matching/column-suggestions` | `{sourceWorksheetId, targetWorksheetId}` ⇒ اقتراحات ربط أعمدة مع درجات (لا تُعتمد تلقائياً) |
| PUT | `/workspaces/{wsId}/column-mappings` | حفظ ربط الأعمدة بالحقول الموحدة |
| POST | `/matching/runs` | `{profileId}` ⇒ `202 {runId, jobId}` |
| GET | `/matching/runs/{runId}` | إحصاءات (مقارنات، أحجام الكتل، تحذيرات Blocking) |
| GET | `/matching/runs/{runId}/groups` | `?classification=&status=&groupType=` ⇒ `Page<MatchGroup>` |
| GET | `/matching/groups/{groupId}` | تفاصيل المجموعة + المرشحون + القيم الكاملة جنباً إلى جنب |
| POST | `/matching/groups/{groupId}/decision` | `keep_both` / `ignore` / `confirm_pair` / `reject_pair` / `split` (قرارات غير مدمرة) |
| POST | `/duplicates/runs` | `{profileId, scope:"within_file"\|"across_files", fileIds}` ⇒ `202` |
| GET | `/duplicates/runs/{runId}/groups` | مثل المطابقة + `cohesionFlag` |
| POST | `/reconciliation/sessions` | `{matchingRunId}` ⇒ ملخص: onlyInSource/onlyInTarget/identical/partial/missingFields/conflicts/duplicateCandidates |
| GET | `/reconciliation/sessions/{id}/items` | `?category=` ⇒ أزواج مع فروقات على مستوى الخلية |
| POST | `/reconciliation/sessions/{id}/resolutions` | `{pairId, referenceRecord: "left"\|"right", fieldSources:{[col]: "left"\|"right"\|{custom: CellValue}}}` |
| POST | `/reconciliation/sessions/{id}/preview` | ⇒ `OperationPreview` لكل التعديلات المحسومة (غير المحسوم يبقى بلا تغيير — BR-08) |

```ts
type MatchingProfile = {
  id: string; name: string; purpose: "match"|"duplicates"|"reconcile";
  sourceWorksheetId: string; targetWorksheetId?: string;
  rules: { sourceColumnId: string; targetColumnId?: string; role: "primary"|"secondary"|"excluded";
           comparator: "exact"|"normalized_exact"|"ratio"|"token_sort"|"token_set"|"partial"|
                       "numeric_tolerance"|"date_equal"|"identifier";
           weight: number; required: boolean; fieldThreshold?: number;
           normalization: NormalizationConfig; missingPolicy?: "skip"|"penalize";
           conflictPolicy: "none"|"conflict_if_different" }[];
  thresholds: { high: number; medium: number; low: number; minCoverage: number };
  blocking: { keys: { columnId: string; method: "exact"|"first_token"|"last_token"|"prefix"; length?: number }[];
              maxBlockSize: number; sortedNeighborhoodWindow?: number };
  missingValuePolicy: "skip"|"penalize";
};
type MatchCandidate = {
  id: string; left: CellLocation & { values: CellValue[] }; right: CellLocation & { values: CellValue[] };
  score: number; coverage: number; classification: MatchClass;
  reasons: { field: string; comparator: string; leftNorm?: string; rightNorm?: string;
             present: boolean; similarity?: number; weight: number; contribution: number; reasonKey: string }[];
  flags: string[];   // "INSUFFICIENT_EVIDENCE", "CONFLICT:national_id"
};
```

### انحرافات موثّقة — §9 كما نُفذ في Phase 6
- **النطاق:** المطابقة بين ورقتين والتكرار داخل ورقة واحدة (`targetWorksheetId: null`) بنفس الملف الشخصي ونفس المسارات. مسارات `/duplicates/*` و`/reconciliation/*` للمرحلة 7.
- **المجموعات متداخلة تحت المساحة:** `GET/POST /workspaces/{wsId}/matching/profiles` (إنشاء ⇒ `201`)، `POST …/matching/column-suggestions`، `GET/POST …/matching/runs`. الكيانات بمسارات مسطحة: `GET/PUT/DELETE /matching/profiles/{id}` (الحذف ⇒ `{deleted, archived}`)، `GET /matching/runs/{id}`، `GET /matching/runs/{id}/groups?classification=&status=&groupType=&cursor=&limit=`، `GET /matching/runs/{id}/counts` ⇒ `{byClassification, byGroupType, byStatus, candidatesByStatus}`، `GET /matching/groups/{id}` ⇒ المجموعة + المرشحون بالشرح + `records[{recordUid, worksheetId, row, values[]}]` (القيم الحالية كاملة جنباً إلى جنب).
- **الملف الشخصي:** القواعد `rules[{sourceCol, targetCol, comparator, role, weight, required, fieldThreshold?, normalization, missingPolicy?, conflictPolicy, tolerance}]`؛ `blocking: {keys[{sourceCol, method, length}], maxBlockSize, window?}`؛ لا `purpose` في الطلب (يُشتق). التحديث `PUT` بالجسم كاملاً مع `version` في الجسم (بدلاً من `If-Match`) ⇒ `412 CONCURRENCY_CONFLICT` عند عدم التطابق.
- **اقتراح الأعمدة:** `{sourceWorksheetId, targetWorksheetId?}` ⇒ `items[{sourceCol, targetCol, score, comparator, role, conflictPolicy, reasons[{key, params}]}]`. نوع العمود يُستنتج من عنوانه وعينة من قيمه (معرف/هاتف/تاريخ/بريد/اسم/نص) فيُقترح المقارن والدور، و`conflict_if_different` للمعرّفات فقط. **لا يُحفظ شيء**: الواجهة تعرض الاقتراحات كخيارات ويختار المستخدم.
- **التشغيل:** `POST …/matching/runs {profileId}` ⇒ `202 {runId, jobId}` + `Location`. إحصاءات `stats`: `recordsLeft/Right`، `possiblePairs`، `comparisons`، `reductionPct`، `blocks`، `largestBlock`، `oversizedBlocks`، `oversized[{key, value, size, handled: "skipped"|"window"}]`، `recordsWithoutKey`، `pairsBeforeDedup`، `fullComparison`، `blockingKeys`، `keyLabels` (مثل `B:first_token`)، `defaultBlocking` (المفاتيح مشتقة تلقائياً)، `candidates`، `storedCandidates`، `truncated`، `byClassification`، `groups`، `groupsByType`. عند الفشل `{error, code?}`.
- **القرار:** `POST /matching/groups/{id}/decision {action, candidateId?, reason?}` مع `action` ∈ `ignore`|`reopen` (المجموعة) و`confirm_pair`|`reject_pair`|`reset_pair` (مرشح من المجموعة، `candidateId` إلزامي). القرارات غير مدمرة: لا `If-Match`، لا عمليات، لا تغيير في `revision` (اختبار L)، وتُدقق كلها؛ تتطلب تشغيلاً مكتملاً (`RUN_NOT_READY` لتشغيل حلّ محله آخر). `keep_both`/`split` للمرحلة 7.
- **عدم تطابق الخلية:** النتائج لقطة وقت التشغيل؛ تعديل الخلايا لاحقاً لا يغيّرها (أعد التشغيل). تفاصيل المجموعة تعرض القيم **الحالية**.

### انحرافات موثّقة — §9 كما نُفذ في Phase 7
- **لا `/duplicates/*`:** التكرار هو نفس تشغيل المطابقة على ورقة واحدة. المرشح يحمل `duplicateKind` ∈ `exact`|`by_id`|`partial`|`fuzzy` (محسوب: تام = تصنيف `exact`؛ بالمعرّف = حقل `identifier` حاضر بتشابه 1؛ جزئي = درجة 100 مع حقل ناقص؛ وإلا تقريبي). المجموعة تحمل `cohesion` (`ok`|`low_cohesion`|null) و`primaryRecordUid` و`decisionOpId`.
- **تفاصيل المجموعة** تضيف `fields[{leftCol, rightCol, header}]`: الأعمدة التي يقارنها الدمج (كل أعمدة الورقة في التكرار الذاتي؛ أعمدة الملف الشخصي ثم العناوين المتساوية بين ورقتين) — نفس ما يستخدمه الخادم.
- **القرار:** `action` يضيف `keep_both` و`choose_primary` (`recordUid` إلزامي، من سجلات المجموعة). كلاهما و`ignore` يُسجَّل عملية DB-only (انظر §10). `reopen` يمسح الأساسي والقرار. مجموعة `resolved` ⇒ `422` حتى التراجع عن الدمج.
- **التسوية:** بدلاً من `/reconciliation/sessions`:
  - `POST /matching/runs/{runId}/reconciliation` ⇒ `201` (أو `200` إن وُجدت) `ReconciliationSession {id, runId, sourceWorksheetId, targetWorksheetId, fields[], categories{}, statusCounts{}, items, createdAt}`. يتطلب تشغيلاً مكتملاً بين ورقتين (`422 reason=single_sheet_run`).
  - `GET /matching/runs/{runId}/reconciliation` ⇒ الجلسة أو `null` (لم تبدأ بعد — حالة عادية لا خطأ).
  - `GET /reconciliation/{id}` و`GET /reconciliation/{id}/items?category=&status=&cursor=&limit=` ⇒ `items[{item, left, right, states[]}]`: القيم **الحالية** للسجلين وحالة كل حقل (`equal`|`different`|`missing_left`|`missing_right`|`both_missing`) — الواجهة تعرضها بلون **ورمز ونص** (`=`, `≠`, `∅`, `—`).
  - `POST /reconciliation/items/{id}/status {status: "open"|"skipped", reason?}`: «ترك دون تغيير» (BR-08) أو إعادة الفتح. العنصر المطبَّق لا يُغيَّر إلا بالتراجع.
  - التطبيق عبر `POST /operations {type:"reconcile_apply"}` (§10)، لا مسار `resolutions`/`preview` منفصل.

---

## 10. العمليات (Operations) — دورة المعاينة والتأكيد

```mermaid
sequenceDiagram
    participant UI
    participant API
    UI->>API: POST /operations {type, items, reason?} + If-Match + Idempotency-Key
    API-->>UI: 200 OperationPreview {operationId, status:"previewed", destructive, impact, risks, confirmationToken?}
    alt destructive أو risks=WARN
        UI->>UI: حوار تأكيد يعرض الأثر بالتفصيل (القيم قبل/بعد، الخلايا المتأثرة)
        UI->>API: POST /operations/{id}/approve {confirmationToken}
    else غير مدمرة
        Note over API: تُطبق مباشرة (approval=not_required) وتُعاد Operation(status=applied)
    end
    API-->>UI: 200 Operation {status:"applied", revision}
```

| Method | Path | الوصف |
|---|---|---|
| POST | `/operations` | إنشاء + معاينة (`cell_set`, `merge_fields`, `keep_both`, `mark_ignored`, `choose_primary`). `cleaning_apply` و `reconcile_apply` تُنشأ من مساراتها (§7، §9). لا عمليات صفوف (ADR-036) |
| GET | `/operations/{id}` | التفاصيل مع العناصر |
| POST | `/operations/{id}/approve` | `{confirmationToken}` — الرمز = HMAC(محتوى المعاينة + revision)؛ أي تغيير في البيانات بعد المعاينة ⇒ `CONFIRMATION_MISMATCH` |
| POST | `/operations/{id}/reject` | رفض المعاينة |
| GET | `/workspaces/{wsId}/operations` | `?status=&type=&fileId=` ⇒ سجل العمليات |

```ts
type OperationRequest =
  | { type: "cell_set"; items: { recordUid: string; col: number; newValue: CellValue }[]; reason?: string }
  | { type: "merge_fields"; primaryRecordUid: string; secondaryRecordUid: string;
      fieldSources: Record<number, "primary" | "secondary" | { custom: CellValue }>; reason?: string }
      // يكتب في خلايا السجل الأساسي فقط؛ السجل الثانوي لا يتغير في الملف (SCOPE_V1 §4)
  | { type: "keep_both" | "mark_ignored"; matchGroupId: string; reason?: string }
  | { type: "choose_primary"; matchGroupId: string; recordUid: string };
      // الثلاثة الأخيرة قرارات في قاعدة البيانات فقط — لا تكتب في الملف

type OperationPreview = {
  operationId: string; status: "previewed"|"applied";
  destructive: boolean;
  impact: { fileId: string; cellsChanged: number;      // ملف واحد دائماً
            sample: { location: CellLocation; oldValue?: CellValue; newValue?: CellValue }[] };
  risks: RiskAssessment["features"];
  confirmationToken?: string;
};
```

### انحرافات موثّقة — §10 كما نُفذ في Phase 7
- **`POST /operations`** يقبل اتحاداً مميَّزاً بـ`type` (نوع غير معروف ⇒ `422`). `If-Match` إلزامي لـ`cell_set`/`merge_fields`/`reconcile_apply`. لا `Idempotency-Key` بعد (قيد معروف).
  - `cell_set` يُطبَّق مباشرة كما في Phase 4.
  - `merge_fields {primaryRecordUid, secondaryRecordUid, matchGroupId?, fieldSources[{col, source: "primary"|"secondary"|"custom", secondaryCol?, value?}], reason?}` — `col` عمود السجل الأساسي؛ `secondaryCol` الافتراضي من أزواج المجموعة. حقل مختلف أو ناقص في الأساسي بلا مصدر ⇒ `409 UNRESOLVED_CONFLICT {fields[{col, header}]}`. دمج لا يغيّر شيئاً ⇒ `422 reason=no_changes`.
  - `reconcile_apply {entries[{itemId, referenceSide: "left"|"right", fields[{col, source: "reference"|"keep"|"custom", referenceCol?, value?}]}], reason?}` (حتى 500 عنصر، ملف واحد): يُنسخ من السجل المرجعي إلى الآخر للحقول المختارة فقط؛ الباقي بلا تغيير (BR-08). عنصر في ورقة واحدة ⇒ `422 reason=single_side`.
  - `keep_both`/`mark_ignored {matchGroupId}` و`choose_primary {matchGroupId, recordUid}` ⇒ `Operation(status=applied, itemCount=0)` — لا خلايا ولا تراجع ولا `revision`.
- **المعاينة:** `merge_fields` و`reconcile_apply` تُعاد **دائماً** `status: "previewed", approval: "pending"` مع `impact {fileId, cellsChanged, sample[≤50]{location{fileId, worksheetId, sheet, recordUid, row, col, ref}, oldValue, newValue}}` و`risks[]` و`destructive` (استبدال قيمة موجودة) و`confirmationToken`. المعاينة لا تكتب عناصر ولا تغيّر `revision` ولا تدخل سجل التراجع (اختبار L).
- **الموافقة:** الرمز = HMAC-SHA256(مفتاح عشوائي للجلسة، nonce + revision + بصمة الخطة)؛ يُخزَّن تجزئته فقط، وهو لاستخدام واحد. رمز خاطئ أو `revision` تغيّر منذ المعاينة ⇒ `409 CONFIRMATION_MISMATCH`. المفتاح لا ينجو من إعادة التشغيل (أعد المعاينة). تطبيق الدمج يعلّم المجموعة `resolved`، وتطبيق التسوية يعلّم العناصر `applied`؛ التراجع يعكسهما.
- **`POST /operations/{id}/reject {reason?}`** ⇒ `status: "rejected"`. **`GET /workspaces/{wsId}/operations?status=&type=&fileId=&cursor=&limit=`** ⇒ `{items, nextCursor}`.

قواعد ملزمة يتحقق منها الخادم (ليست الواجهة فقط):
- `merge_fields` بدون مصدر لكل حقل مختلف ⇒ `UNRESOLVED_CONFLICT` (BR-06).
- `merge_fields` بين سجلين في ملفين مختلفين مسموح: الكتابة في ملف السجل الأساسي فقط.
- كل عملية تحدد سجلات صريحة؛ لا عمليات "على كل ما يطابق" بدون قائمة UIDs مُثبتة في المعاينة.
- لا عملية تغيّر عدد الصفوف أو مواقعها؛ أي طلب بنوع غير مدرج ⇒ `422 VALIDATION_ERROR`.

---

## 11. الحفظ والتراجع والاستعادة (ADR-037)

| Method | Path | الوصف |
|---|---|---|
| GET | `/workspaces/{wsId}/history` | المكدس: آخر العمليات القابلة للتراجع/الإعادة |
| POST | `/transactions/undo` | `{workspaceId}` ⇒ معاينة التراجع ثم تأكيد (نفس دورة §10). بعد الحفظ يكون تعويضياً (عملية `compensation`) |
| POST | `/transactions/redo` | كذلك |
| POST | `/files/{fileId}/save` | كتابة التغييرات المعلقة لهذا الملف في إصدار جديد متحقق منه بشكل ذري ⇒ `202 {jobId, saveId}` (غير قابل للإلغاء بعد مرحلة الكتابة) |
| GET | `/saves/{saveId}` | حالة الحفظ (`writing`/`verified`/`committed`/`aborted`) + نتيجة التحقق |
| POST | `/files/{fileId}/restore-original` | إعادة نسخة العمل إلى الأصل (v0001) — مدمرة، تتطلب تأكيداً (معاينة بعدد الخلايا المعدلة التي ستُفقد) |
| GET | `/workspaces/{wsId}/recovery` | نتيجة الاسترداد الأخير عند الإقلاع (حفظ أُلغي، مهام انقطعت) |

> **ملاحظات التنفيذ (المرحلة 4):**
> - `undo`/`redo` تتطلب `If-Match` (428/412) وتُنفَّذ مباشرة دون دورة معاينة: الواجهة تعرض الخطوة التالية من `GET /history` قبل الضغط. الاستجابة `{operationId, direction, mode: reverted|compensation, compensationId?, fileId?, cells, revision}` مع `ETag`. عملية غير محفوظة ⇒ `reverted` (تُعاد القيم فوراً)؛ محفوظة ⇒ `compensation` (تغييرات معلقة يكتبها الحفظ التالي). أخطاء: `409 NOTHING_TO_UNDO`، `409 UNDO_NOT_POSSIBLE` (قيمة لا يمكن استعادتها، مثل صيغة غير معروفة)، `409 SAVE_IN_PROGRESS`، `412` عند تغير الحالة.
> - `GET /files/{fileId}/restore-original` معاينة `{editedCells, pendingChanges, versionNo}`. `POST` بجسم `{confirm, reason?}` و`If-Match`؛ بدون `confirm` ⇒ `409 CONFIRMATION_REQUIRED` بنفس المعاملات؛ لا تغييرات ⇒ `422 VALIDATION (reason=no_changes)`؛ XLS ⇒ `409 FILE_NOT_EDITABLE`. النجاح ⇒ `202 {jobId, saveId}`؛ الإصدار الجديد مطابق بايتياً للأصل (sha256)، وتُمسح التغييرات المعلقة وتاريخ التراجع للملف.

> **محذوف (SCOPE_V1 S-3):** `/transactions/commit` متعدد الملفات، `/checkpoints`، `/checkpoints/{id}/restore`، `/transactions/{txId}`.

---

## 12. التصدير والتدقيق

| Method | Path | الوصف |
|---|---|---|
| POST | `/exports` | `{fileId, format: "xlsx"\|"xlsm"\|"csv" (= صيغة الملف الأصلية؛ ملفات XLS ⇒ "xlsx" محوّل بالقيم فقط), target: {mode:"download"} \| {mode:"export_folder"}, fileName?, overwrite? }` ⇒ `202 {exportId, jobId}` + `Location`. التصدير لإصدار محفوظ فقط؛ وجود تغييرات غير محفوظة ⇒ `409 UNSAVED_CHANGES {pendingChanges}`. صيغة مختلفة عن صيغة الملف ⇒ `422 VALIDATION_ERROR {reason: format_not_allowed, expected}` (XLSM لا يُصدَّر XLSX أبداً). في `export_folder`: الاسم موجود ولم يُرسل `overwrite: true` ⇒ `409 CONFIRMATION_REQUIRED {reason: target_exists, fileName}`؛ مجلد بالاسم نفسه ⇒ `422 EXPORT_TARGET_INVALID {reason: target_is_folder}` |
| GET | `/exports?workspaceId=&fileId=&limit=` | آخر عمليات التصدير (الأحدث أولاً) ⇒ `{items: ExportDto[]}` *(إضافة P8)* |
| GET | `/exports/{id}` | الحالة + تقرير التحقق (`verification.checks`) أو `error {code, messageKey, params}` |
| GET | `/exports/{id}/download` | تنزيل الملف بعد `completed` فقط (`Content-Disposition`: اسم ASCII بديل + `filename*` UTF-8؛ `Cache-Control: no-store`). غير ذلك ⇒ `409 EXPORT_NOT_READY` |
| GET · PUT | `/settings/export-folder` | `{path, isDefault}` · `{path: string \| null}` (null = الافتراضي `~/Documents/DataGuardExcel Exports`). مسار نسبي/`..`/أجهزة ⇒ `403 PATH_NOT_ALLOWED`؛ داخل بيانات التطبيق أو غير قابل للكتابة ⇒ `422 EXPORT_TARGET_INVALID` *(إضافة P8)* |
| GET | `/audit` | `?workspaceId=&from=&to=&fileId=&operationId=&eventType=&limit=&cursor=` ⇒ `Page<AuditEntry>` (عرض فقط، الأحدث أولاً). `from` شامل؛ `to` شامل (تاريخ بلا وقت = اليوم كاملاً بتوقيت UTC؛ الواجهة ترسل لحظات بتوقيت المستخدم المحلي)؛ `eventType` المنتهي بـ `*` = بادئة (`file.*`). تاريخ غير صالح أو `from > to` أو نمط حدث غير صالح ⇒ `422 VALIDATION_ERROR {param}` |
| GET | `/audit/event-types?workspaceId=` | أنواع الأحداث الموجودة (مرتبة) لقائمة التصفية ⇒ `{items: string[]}` *(إضافة P8)* |
| POST | `/audit/verify` | التحقق من سلسلة الـ Hash ⇒ `{valid, checked, firstBrokenSeq?}` |
| GET | `/jobs/{jobId}` · POST `/jobs/{jobId}/cancel` | الحالة / إلغاء (إن كان `cancellable`؛ التصدير غير قابل للإلغاء) |

رموز أخطاء التصدير: `UNSAVED_CHANGES` 409 · `EXPORT_SOURCE_CHANGED` 409 (حُفظ إصدار جديد بين الطلب والتنفيذ) · `EXPORT_NOT_READY` 409 · `EXPORT_TARGET_INVALID` 422 (`reason`: `inside_app_data`، `not_a_folder`، `not_writable`، `target_is_folder`، `disk_full`، `io_error`) · `EXPORT_VERIFICATION_FAILED` 500 (`params.check` = الفحص الذي فشل) · `EXPORT_INTERRUPTED` (يُسجَّل في `error` بعد الاسترداد عند إعادة فتح المساحة).

> **محذوف (SCOPE_V1 S-4):** `/reports/dashboard` و `DashboardStats`، `/reports/{kind}`، تصدير سجل التدقيق. الأعداد المختصرة تأتي ضمن استجابات كل صفحة (مثل `ValidationRun.summary`، `MatchingRun.stats`). `exportType` الموحد/المنفصل مؤجل (Q-13).

```ts
type AuditEntry = {
  id: string; seq: number; at: string; eventType: string; actor: string;
  operationId?: string; fileId?: string; sheetName?: string; location?: string;
  oldValue?: CellValue; newValue?: CellValue; reason?: string;
  approvalStatus?: string; result: "success"|"failure"; rollbackStatus: "none"|"reverted"|"rolled_back";
  detail?: Record<string, string|number|boolean|null>;   // P8: scalar fields of the event detail (e.g. exportId, format)
};
type ExportDto = {
  id: string; fileId: string; exportType: "corrected_workbook"|"xls_converted"; format: "xlsx"|"xlsm"|"csv";
  target: "download"|"export_folder"; fileName: string; targetPath: string|null; sourceVersionNo: number;
  status: "queued"|"running"|"verifying"|"completed"|"failed"|"cancelled"; downloadable: boolean;
  sha256: string|null; sizeBytes: number|null; overwritten: boolean; verification: object|null;
  error: Problem|null; jobId: string|null; createdAt: string; finishedAt: string|null;
};
```

---

## 13. سياسة توليد العقود والتحقق منها

1. FastAPI يولّد `openapi.json` ← `scripts/export_openapi.py` يحفظه في `shared/contracts/openapi.json` ← `npm run contracts:gen` يولّد `apps/web/src/api/generated/`.
2. CI: إعادة التوليد ثم `git diff --exit-code` (أي انحراف = فشل).
3. اختبارات عقد آلية: `schemathesis` ضد الخادم المحلي (حالات حدية، رموز الأخطاء، Problem Details).
4. الواجهة لا تعرّف أنواع API يدوياً؛ تستورد من `src/api/generated` فقط.

## Phase 8.1 — حذف صفوف/أعمدة كاملة، قوالب قواعد المطابقة، النتائج القديمة

| الطريقة | المسار | الوصف |
|---|---|---|
| POST | `/files/{fileId}/structure/preview` | `{worksheetId, axis: "row"\|"col", indexes[1..5000]}` ← `{blockers[], warnings[], adjustments{}, removed{nonEmptyCells, records, headers, samples[]}, canApply}`. لا يغيّر شيئاً |
| POST | `/files/{fileId}/structure/delete` | الجسم نفسه + `confirm: true` و `If-Match` ← 202 `{jobId, saveId}`. أخطاء: 409 `CONFIRMATION_REQUIRED`، 409 `PRESERVATION_RISK_BLOCKED` (`params.blockers`)، 412/428 |
| GET | `/files/{fileId}/structure/last` | آخر حذف `{id, axis, indexes, status, createdAt, undoable}` أو `null` |
| POST | `/files/{fileId}/structure/undo` | `{editId}` + `If-Match` ← 202. ليس الأخير/حُفظ بعده ⇒ 409 `UNDO_NOT_POSSIBLE` |
| GET | `/workspaces/{id}/matching/templates` | القواعد المحفوظة بأسماء العناوين (تُحفظ تلقائياً مع كل ملف مطابقة؛ الاسم نفسه يحدّث القالب) |
| POST | `/workspaces/{id}/matching/templates/apply` | `{sourceWorksheetId, targetWorksheetId?, templateId?}` ← أنسب قالب معاد توجيهه إلى أعمدة هذه الأوراق `{template, rules[], missing[], coverage, thresholds, blocking, missingValuePolicy}` أو `null` (تغطية < 50٪). لا يحفظ شيئاً |
| DELETE | `/workspaces/{id}/matching/templates/{templateId}` | حذف قالب |

- `column-suggestions`: يقبل الآن الورقة نفسها مصدراً وهدفاً (التكرار داخل ورقة) ويعيد الأعمدة التي تميّز السجل (سبب `identifies_record`)؛ وسبب جديد `header_synonym` لعنوانين من مجموعة المرادفات نفسها (`domain/rules/header_match.py`).
- `MatchingRunDto` += `stale: bool`, `staleReasons: ("edited"|"structure")[]`. `GroupDetailDto` += `changedRecords: string[]`.
- قرارات المجموعة (عدا `ignore`/`reopen`)، `merge_fields`، و`reconcile_apply` على سجلات تغيّرت بعد التشغيل ⇒ 409 `RECORDS_CHANGED`.
