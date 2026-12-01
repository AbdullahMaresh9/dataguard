# تقرير المرحلة 2 — التشغيل المحلي والأمن وقواعد البيانات

**التاريخ:** 2026-12-01 · **النطاق:** `IMPLEMENTATION_ROADMAP.md` Phase 2، ضمن `SCOPE_V1.md`. تخطّينا Q-05 و Q-12 بقرار المستخدم.
**بيئة التحقق:** Linux sandbox (Debian 13, Python 3.13.18, SQLite 3.46.1, Node 24.23.0, Chromium/Playwright). **لم يُشغَّل أي شيء على Windows بعد.**

---

## 1. ما نُفّذ (مقابل مهام المرحلة)

| مهمة الخارطة | التنفيذ | الملفات الرئيسية |
|---|---|---|
| `app/launcher.py` | منفذ حر على 127.0.0.1 (يُسلَّم المقبس نفسه لـ Uvicorn، فلا سباق على المنفذ)، رمز جلسة و OTP بطول 256-bit، فتح المتصفح الافتراضي، قفل نسخة واحدة في `data/run/`، تسليم التشغيل الثاني إلى النسخة العاملة بـ OTP جديد، إيقاف منظم، رسالة واضحة عند انشغال المنفذ. `python -m app` يستخدم نقطة الدخول نفسها. | `app/launcher.py`، `app/__main__.py` |
| Middleware | Request-Id ← Host allowlist ← Origin allowlist (للطلبات المغيّرة) ← Cookie `dg_session` ← CSRF. يضيف CSP وترويسات الأمن إلى **كل** استجابة، بما فيها أخطاء 500. | `app/api/middleware/security.py`، `app/security/{tokens,host_origin}.py` |
| Problem Details | `application/problem+json` مع `code` و `messageKey` و `params` و `traceId`. أخطاء التحقق لا تعيد قيم المدخلات. | `app/api/errors.py` |
| catalog.db + workspace.db + Alembic | بيئتان مستقلتان (`c0001` و `w0001`) تُشغَّلان برمجياً. عند الترقية تُؤخذ نسخة أمان مؤقتة، ثم الترقية، ثم `integrity_check` و `foreign_key_check`، مع الاستعادة إن فشلت الترقية (ADR-026 مع التوضيح). | `infrastructure/database/migrations/` |
| PRAGMAs + Single Writer | WAL و `synchronous=FULL` و `foreign_keys` و `busy_timeout`. `BEGIN IMMEDIATE` تحت قفل كاتب واحد لكل قاعدة. | `infrastructure/database/engine.py` |
| Unit of Work | `SqliteDatabase.write()`: معاملة واحدة تُثبَّت أو تُلغى بالكامل. التغيير وقيد التدقيق الخاص به يُكتبان في المعاملة نفسها. | `engine.py`، `workspace_store.py` |
| Repositories | سجل المساحات (ULID، `workspaces/<id>`). المساحة الواحدة بـ revision وتزامن متفائل. الاسم فريد بين المساحات غير المؤرشفة فقط. كشف المجلد المفقود (`missing`) دون حذف أي شيء. إعادة مزامنة الاسم في catalog من workspace.db. | `workspace_store.py` |
| Job Runner + polling + الاسترداد | ThreadPool محدود. التقدّم و heartbeat يُحفظان في workspace.db. الإلغاء تعاوني. الفشل يُخزَّن كـ Problem. عند الفتح تُعلَّم المهام اليتيمة `interrupted` ويُسجَّل ذلك في التدقيق. | `app/workers/job_runner.py`، `job_store.py` |
| Workspaces CRUD + صفحة Workspace Manager | API: list/create/get/patch/open/integrity-check، و `/jobs/{id}` و cancel، و `/audit` و `/audit/verify`، و `/system/shutdown`. الواجهة متصلة بالخادم الحقيقي: إنشاء، تصفية، إعادة تسمية بـ If-Match، أرشفة واستعادة، فتح مع تقرير الاسترداد، فحص السلامة مع متابعة التقدّم والإلغاء، شاشة "يلزم تسجيل الدخول"، وزر إيقاف الخادم بتأكيد. | `api/routes/workspaces.py`، `apps/web/src/features/workspaces/` |
| audit_logs + Triggers + سلسلة Hash | Triggers تمنع UPDATE و DELETE. `entry_hash = sha256(prev_hash ‖ canonical_json)`. مرساة `audit_head_seq` و `audit_head_hash` في صف المساحة تكشف حذف القيود من نهاية السجل. | `w0001_initial.py`، `rules/audit_chain.py`، `audit_store.py` |
| Vault + Path Guard + الكتابة الذرية | خزنة بالـ sha256 للقراءة فقط، مع إعادة حساب البصمة من القرص وحد للحجم. Path Guard يرفض: `..`، والمسارات النسبية، و ADS، وأسماء أجهزة Windows، والروابط الرمزية الخارجة عن الجذر. الكتابة الذرية: temp ← fsync ← replace ← fsync(dir). (تُستخدم فعلياً بدءاً من P3.) | `infrastructure/filesystem/`، `security/path_policy.py` |
| structlog بلا قيم خلايا | JSONL في `data/logs/app.jsonl` بتدوير يومي، وسجلات Uvicorn و Alembic بالصيغة نفسها. لا يُسجَّل query string (وفيه OTP) ولا access log. معالج يحجب المفاتيح الحساسة. | `app/core/logging.py` |

**الإعدادات:**
- مجلد البيانات في النسخة المجمّعة: `%LOCALAPPDATA%\DataGuardExcel\data`، ويمكن تغييره بـ `DG_DATA_DIR`. في بيئة التطوير: `<repo>/data`.
- `DG_DEV_ORIGIN` يسمح بأصل Vite أثناء التطوير فقط.
- Vite يمرّر `/api` و `/auth` إلى الخادم مع `changeOrigin`، وأزلنا تعليق Tauri القديم.

## 2. معايير الخروج — الحالة الفعلية

| المعيار | الحالة | الدليل (اختبارات نُفذت فعلياً) |
|---|---|---|
| Host خاطئ ⇒ رفض | ✔ | `test_wrong_host_rejected_even_when_signed_in` |
| Origin خاطئ ⇒ رفض | ✔ | `test_wrong_origin_rejected`، `test_cross_site_fetch_without_origin_rejected` |
| بلا Cookie ⇒ 401 | ✔ | `test_no_cookie_unauthorized`، `test_forged_cookie_unauthorized` |
| بلا CSRF ⇒ رفض | ✔ | `test_missing_or_wrong_csrf_rejected` |
| الاستماع على 127.0.0.1 فقط | ✔ (Linux) | `test_end_to_end_launch` يقرأ `/proc/net/tcp*` ولا يجد مستمعاً إلا على `0100007F`. و `test_bind_loopback_only` |
| OTP لمرة واحدة | ✔ | `test_otp_is_single_use`، `test_expired_otp_rejected`، وأيضاً عبر HTTP حقيقي في `test_end_to_end_launch` |
| ترحيل up/down | ✔ | `test_upgrade_downgrade_upgrade[catalog/workspace]`، `test_failed_upgrade_restores_previous_file` |
| O (audit append-only) | ✔ | `test_update_and_delete_blocked_by_triggers`، `test_tampered_value_detected`، `test_truncation_detected_by_head_anchor` |
| Q جزئي (مهام منقطعة) | ✔ | `test_recovery_marks_orphaned_jobs_interrupted` |

**تحقق من الواجهة في متصفح حقيقي (Playwright + Chromium، والخادم يخدم `dist` كما في النسخة المجمّعة):**
- فتح `/` بلا جلسة أظهر شاشة "يلزم تسجيل الدخول".
- رابط OTP ضبط الكوكيز (`dg_session` HttpOnly/Strict و `dg_csrf` Strict).
- نجح كل من: الإنشاء، رفض الاسم المكرر (409)، الفتح، إعادة التسمية، فحص السلامة ("المساحة سليمة"، وسلسلة من قيدين)، الأرشفة، والتبديل إلى الإنجليزية (`dir=ltr`).
- لم يُرسَل أي طلب إلى أصل خارجي.
- أخطاء الكونسول اثنان فقط ومتوقعان: 401 (فتح متعمد بلا جلسة) و 409 (اسم مكرر متعمد).
- لقطات الشاشة: `phase2_signin_required.png` و `phase2_workspaces_ar.png` و `phase2_workspaces_en.png`.

## 3. نتائج البوابات (نُفذت فعلياً على الشجرة النهائية)

| البوابة | النتيجة |
|---|---|
| ruff check / format | نجحت، و 99 ملفاً منسقة |
| mypy | 71 ملفاً بلا أخطاء |
| import-linter | 7/7 عقود محفوظة (جديد: `security-standalone`) |
| pytest | **117 ناجحاً** (كانت 51 في نهاية P1) |
| export_openapi --check | العقد محدّث، وأُعيد توليد عميل TS |
| check_licenses | 129 حزمة تشغيل، نجح |
| eslint / tsc | نجحا |
| vitest | **14 ناجحاً** (كانت 6) |
| vite build + check_offline_dist | نجحا، 11 ملفاً بلا مراجع خارجية |

## 4. مشكلات اكتُشفت أثناء المرحلة وأُصلحت

1. **جلسة القراءة كانت تعمل rollback يُبطل الكائنات المحمّلة** (DetachedInstanceError). أصلحناها بإغلاق الجلسة دون rollback صريح.
2. **أخطاء 500 كانت تُعالَج خارج الـ middleware** فتخرج بلا Request-Id وبلا CSP. أصبحت تُلتقط داخله، مع اختبار.
3. **سجلات Uvicorn كانت نصاً عادياً** داخل ملف JSONL. أصبحت تمر عبر `ProcessorFormatter`.
4. **إعادة التشغيل على منفذ ثابت فشلت أثناء TIME_WAIT.** أضفنا `SO_REUSEADDR` على POSIX مع الإبقاء على `SO_EXCLUSIVEADDRUSE` في Windows، ورسالة واضحة بدل traceback، مع اختبار.
5. **قاعدة الاسم كانت ترفض Tab وسطر جديد** قبل ضغط المسافات. صارت تضغط المسافات أولاً، وما زالت ترفض الأحرف غير المرئية واتجاه النص (U+200B و U+202E).

## 5. انحرافات وقيود صريحة (لم تُخفَ)

- **Windows لم يُختبر إطلاقاً:** قفل `msvcrt`، و `SO_EXCLUSIVEADDRUSE`، ومسار `%LOCALAPPDATA%`، وفتح Edge. الكود مكتوب لكنه [ASSUMED] حتى P9.
- **catalog.db و workspace.db قاعدتان منفصلتان،** فلا معاملة ذرية واحدة تشملهما. ترتيب الكتابة: workspace ← catalog داخل معاملة workspace، و workspace.db هو المرجع ويُعاد مزامنة الاسم منه عند الفتح. حالة النافذة الضيقة موثقة في `workspace_store.py`.
- `/jobs/{id}` يجد مهام العملية الحالية، ومهام المساحات المفتوحة في هذه العملية فقط. مهام مساحة لم تُفتح بعد لا يمكن الوصول إليها بالمعرف.
- `/audit` في P2 يدعم `workspaceId` و `limit` و `cursor` فقط، وبقية المرشحات مع صفحة التدقيق (P8).
- `PATCH /workspaces` يقبل `{name?, archived?}`، و `settings` مؤجل. وثّقنا ذلك في API_CONTRACTS.
- `/system/offline-check` غير منفّذ (موثّق).
- رفض الإيقاف أثناء الحفظ (409) يأتي مع الحفظ في P3.
- `Idempotency-Key` غير منفّذ بعد (لا توجد عمليات POST غير متكررة الأثر في P2 سوى الإنشاء، والاسم الفريد يمنع التكرار).
- الجلسات في الذاكرة فقط، وإعادة تشغيل الخادم تتطلب رابط دخول جديداً (مقصود).
- الخزنة و Path Guard مختبران وحدوياً فقط، واستخدامهما الفعلي في الاستيراد والتصدير يبدأ في P3 و P8.

## 6. ما لم يُنفّذ عمداً (خارج P2)

الاستيراد، والمفتش، والحفظ الجراحي (P3)، والشبكة (P4)، وما بعدها. لا توجد صفحات أو أزرار شكلية لهذه الوحدات.

## 7. الخطوة التالية

**Phase 3 — Import, Inspector & Safe Save:** رفع multipart إلى الخزنة، وفحوص أمان الحاوية، و manifest وتقييم المخاطر، و Record Store، و `SurgicalPatchWriter` مع الحفظ الذري و G′. ما زال مطلوباً تشغيل CI على GitHub وتجربة `setup.ps1` و `dev.ps1` على Windows مع Excel 365.
