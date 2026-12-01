# DataGuard Excel — تقرير Phase 1 (Repository & Environment Setup)

| البند | القيمة |
|---|---|
| التاريخ | 2026-12-01 |
| المرجع | `docs/IMPLEMENTATION_ROADMAP.md` — Phase 1 |
| بيئة التنفيذ | Sandbox Linux (Debian 13، x86_64، 2 vCPU، 1.9GiB) — **ليست** جهاز Windows المرجعي |
| الحالة | منفذة ومتحقق منها محلياً على Linux. **لم يُشغَّل CI على GitHub، ولم يُتحقق على Windows.** |

> **ملاحظة لاحقة (تبسيط النطاق — `docs/SCOPE_V1.md`):** بعد هذا التقرير أُلغي وضع Desktop (حُذف `apps/desktop/`)، ونُقل XlsxWriter من اعتماديات التشغيل إلى `dev` فقط، وأُضيف عقد import-linter سادس يمنع استيراده في `app`. البنود أدناه تصف حالة Phase 1 كما سُلّمت.

> **قاعدة هذا التقرير:** ✅ = نُفذ فعلياً وظهرت نتيجته. ⚠️ = جزئي. ❌ = لم يُنفذ/لم يُتحقق. لا يُعدّ أي بند ناجحاً بالاستنتاج.

---

## 1. ما تم إنجازه

### المستودع والأدوات
- مستودع git (`main`) بهيكل `ARCHITECTURE.md §16`، مع `.gitignore` (يمنع رفع `data/` والمصنفات وقواعد البيانات) و `.gitattributes` (LF، و CRLF لملفات `.ps1`، والمصنفات ثنائية).
- `.python-version` = 3.13، و `.nvmrc` = 24، و `engines` في `package.json` تحدد `node >=24.11 <25`.
- **Backend:**
  - `pyproject.toml` بإصدارات مثبتة.
  - `requirements.lock` (38 حزمة تشغيل) و `requirements-dev.lock` بتجزئات SHA-256 (`uv pip compile --universal --generate-hashes`).
  - التثبيت بـ `--require-hashes`.
- **Frontend:** npm workspaces مع `package-lock.json` وإصدارات دقيقة بلا `^`.

### Backend
- `create_app` يوفر:
  - `GET /api/v1/system/health`
  - `GET /api/v1/system/info`، ويعرض إصدار Python و SQLite ومدى توفر FTS5/JSON بفحص فعلي.
  - `/api/v1/openapi.json`
- Swagger و ReDoc **معطلان** لأنهما يحملان أصولاً من CDN.
- الإعدادات (`DG_*`): `host` من نوع `Literal["127.0.0.1"]`، فأي قيمة أخرى تُرفض عند الإقلاع ولا تُتجاهل بصمت. المنافذ أقل من 1024 مرفوضة.
- **اكتشاف أثناء التنفيذ (ADR-034):**
  - FastAPI 0.165 يحتوي قياساً عن بُعد مدمجاً عبر OpenTelemetry، ويمكن تفعيل مصدّرات OTLP له من متغيرات البيئة.
  - عطّلته صراحةً في `create_app`، وأضفت اختباراً يثبت بقاءه معطلاً حتى مع ضبط `FASTAPI_OTEL_AUTO_CONFIGURE=true`.

### عقود الطبقات (`backend/.importlinter`): 5 عقود
1. `api > application > domain`.
2. Domain نقي: يُمنع عليه fastapi/pydantic/sqlalchemy/openpyxl/lxml/pandas/rapidfuzz… وأي طبقة خارجية.
3. Application لا يستورد الويب ولا infrastructure.
4. API لا يستورد infrastructure مباشرة.
5. محولا Excel و Matching مستقلان.

### قواعد المنع
| ما يُمنع | آلية المنع |
|---|---|
| `.to_excel(`، `read_excel`، `ExcelWriter`، و `.save(` في ملفات تستورد openpyxl | فحص مصدر (`test_forbidden_calls.py`) |
| `ag-grid-enterprise` | قاعدة ESLint `no-restricted-imports` (اختُبرت بملف تجريبي وفشلت كما يجب) + فحص `package-lock.json` |
| Handsontable و Sentry و PostHog | فحص `package-lock.json` |

### Frontend (`apps/web`)
- **الحزمة:** Vite 8.4.0 + React 19.3.1 + TypeScript 6.0.3 (strict) + Tailwind 4.3.5.
- **shadcn:** CLI 4.23.1 مع `rtl: true`، ومكونات button/card/badge/alert فقط، أي ما تحتاجه الصفحة الوحيدة.
- **الترجمة:** i18next، العربية افتراضياً و `dir="rtl"`، والإنجليزية بـ `dir="ltr"`. الترجمات مضمّنة في الحزمة دون تحميل شبكي.
- **الخط:** IBM Plex Sans Arabic محلياً عبر `@fontsource` (OFL-1.1)، دون CDN.
- **عميل API:** مولَّد بـ `@hey-api/openapi-ts` 0.99.0 من `shared/contracts/openapi.json`، ويُصدَّر العقد بـ `scripts/export_openapi.py`.
- **الصفحة الوحيدة:** Shell يعرض نتيجة `/system/health` و `/system/info` **الحقيقية** في ثلاث حالات:
  - جارٍ الفحص.
  - متصل مع التفاصيل.
  - تعذّر الاتصال، مع رسالة الخطأ الفعلية وزر إعادة المحاولة.
  - أي قدرة SQLite مفقودة تُعرض "غير متوفر" ولا تُخفى. لا توجد قوائم أو صفحات وهمية.
- **خادم التطوير:** proxy لـ `/api` إلى `127.0.0.1:8765`، والمتصفح يستخدم نفس الأصل دائماً.

### السكربتات و CI
- `scripts/check_offline_dist.py`: يرفض ما يلي في `dist`:
  - أي مرجع بعيد في HTML أو CSS.
  - أي URL مطلق في JS خارج قائمة سماح مبررة، تضم 7 سلاسل خاملة: معرّفات XML namespace ونصوص رسائل خطأ React و i18next.
  - أي أصل محلي مفقود.
  - أي source map.
- `scripts/check_licenses.py`:
  - يفحص اعتماديات التشغيل فقط (Python من `requirements.lock`، و npm عبر `--omit=dev`).
  - يرفض GPL و AGPL و LGPL و SSPL و BUSL والتجاري وغير المعروف.
  - يُنتج `docs/reports/licenses_runtime.md`.
- `scripts/dev.sh`، و `scripts/windows/setup.ps1`، و `scripts/windows/dev.ps1`.
- `.github/workflows/ci.yml`: مصفوفة `ubuntu-latest` + `windows-latest` بـ 17 خطوة، تشمل:
  - ruff و mypy و import-linter و pytest مع التغطية.
  - انحراف OpenAPI وانحراف العميل المولد.
  - ESLint و tsc و Vitest و Prettier.
  - البناء وفحص offline وبوابة التراخيص.
  - فحص FTS5/JSON على Windows.
- `apps/desktop/README.md`: عنصر نائب فقط، ولا Rust أو Tauri قبل Phase 12.

### التوثيق
- `SRS.md §10`:
  - Q-02 مُجاب: لن يُوزَّع تجارياً.
  - Q-05 مُجاب جزئياً: Windows + Excel 365. لم يُحدد العتاد ولا الحد الأقصى للحجم، فيبقى افتراض 200MB/500k صف غير مؤكد.
  - Q-12 ما زال مفتوحاً.
- `TECHNICAL_DECISIONS.md`: أضفت ADR-032 (بوابة التراخيص)، و ADR-033 (تعديلات الأدوات المكتشفة)، و ADR-034 (تعطيل القياس عن بُعد في FastAPI)، وحدّثت مصفوفة المكتبات، وأضفت مستوى الدليل **[V-RUN]**.
- `IMPLEMENTATION_ROADMAP.md`: تحديث الحالة.
- `README.md` جذري، و `backend/README.md` أُعيدت كتابته (كان يحتوي `\n` حرفياً).

---

## 2. نتائج التحقق الفعلية (Linux، 2026-12-01)

نُفذت كل خطوات CI على **نسخة git نظيفة** (`git clone` ثم بيئة جديدة من الـ lockfiles)، ثم أُعيدت على مجلد العمل بعد آخر تعديل:

| الفحص | النتيجة |
|---|---|
| تثبيت Python بـ `--require-hashes` | ✅ |
| SQLite: FTS5 و JSON (Linux، 3.46.1) | ✅ `fts5=True, json=True` |
| `ruff check` + `ruff format --check` (app، tests، scripts) | ✅ 0 أخطاء، 51 ملفاً |
| `mypy --strict` (حزمة `app`) | ✅ 0 أخطاء، 28 ملفاً |
| `lint-imports` | ✅ 5 عقود سليمة |
| `pytest` (بـ `--disable-socket`) | ✅ **51 ناجحاً**، تغطية `app` = 85% |
| انحراف OpenAPI / العميل المولد | ✅ لا انحراف |
| ESLint (type-checked strict) | ✅ 0 أخطاء، 0 تحذيرات |
| `tsc -b` | ✅ |
| Vitest | ✅ **6 ناجحة** |
| Prettier | ✅ |
| `npm run build` | ✅ (JS 365KB، gzip 115KB) |
| `check_offline_dist.py` | ✅ 11 ملفاً، لا مراجع بعيدة |
| `check_licenses.py` | ✅ 130 حزمة تشغيل (38 Python + 92 npm)، لا مرفوض |

**تحقق يدوي في متصفح حقيقي** (Chromium headless عبر Playwright 1.65.1، على الخادم الفعلي `python -m app` الذي يقدم `dist` على `127.0.0.1:8765`):
- **صفر** طلبات لأي مضيف غير `127.0.0.1`، و**صفر** أخطاء في الـ console.
- `<html lang="ar" dir="rtl">` افتراضياً، والتبديل إلى English يجعلها `dir="ltr"`.
- `document.fonts.check` يؤكد تحميل خط IBM Plex Sans Arabic المحلي للنص العربي.
- لقطتا شاشة: `docs/reports/phase1_shell_ar.png` و `docs/reports/phase1_shell_en.png`.
- **عيب اكتُشف وأُصلح:** القيم اللاتينية (الإصدارات والعنوان) كانت تُدفع إلى الطرف الأيسر في الوضع العربي، بسبب `dir="ltr"` مع `text-start` على الخلية. الحل عزل النص فقط بـ `<bdi dir="ltr">`، ثم أُعيد التحقق باللقطة.

**الاستماع على الشبكة:** `ss -ltnp` أظهر عملية uvicorn على `127.0.0.1:8765` فقط. أما المستمع `169.254.0.21:8765` الظاهر فهو موجّه بيئة الـ sandbox وليس عمليتنا، إذ لا يُنسب لـ PID التطبيق. اختبار آلي لهذا الشرط مقرر في Phase 2.

---

## 3. معايير الخروج لـ Phase 1 (من الخارطة)

| المعيار | الحالة | الدليل / الملاحظة |
|---|---|---|
| CI أخضر | ⚠️ | كل خطوات CI نجحت يدوياً على نسخة نظيفة (Linux). **لم يُشغَّل الـ workflow على GitHub** لعدم وجود مستودع بعيد، ومهمة `windows-latest` **لم تُشغَّل إطلاقاً**. ملف YAML حُلّل نحوياً فقط. |
| `npm run build` ينتج dist بلا URL خارجي | ✅ | `check_offline_dist.py` + فحص المتصفح (0 طلبات خارجية). يوجد 7 سلاسل URL خاملة في JS مُدرجة صراحةً بسبب كل منها. |
| `pytest` يعمل بـ `--disable-socket` | ✅ | `addopts` في `pyproject.toml` + اختبار يثبت أن الاتصال بـ `1.1.1.1:443` يُحجب. |
| import-linter يفشل عمداً على مخالفة اختبارية | ✅ | `test_contracts_detect_a_domain_violation`: ينسخ `app` ويضيف `import fastapi` في domain، فيفشل العقد `BROKEN`. |
| تقرير التراخيص بلا GPL/AGPL/تجاري في التشغيل | ✅ | `docs/reports/licenses_runtime.md` + اختبار منطق الحكم (18 حالة). |

| بند "التحقق المطلوب" | الحالة |
|---|---|
| `@hey-api/openapi-ts` مع TS 6 | ✅ التوليد والأنواع و tsc تعمل |
| `@vitejs/plugin-react 6` مع Vite 8 | ✅ build + dev server + HMR |
| shadcn RTL مع Tailwind 4 | ✅ مع تحفّظ: CLI يولد استيراداً من حزمة `cn` الجديدة، فرفضتها واستبدلتها (ADR-033) |
| FTS5 في Python الخاص بـ Windows | ❌ **لم يُتحقق**. الخطوة جاهزة في CI وفي `setup.ps1`. |

---

## 4. القرارات الجديدة في هذه المرحلة (تفاصيلها في ADR-032…034)

1. **ESLint 10.16.0 بدون `eslint-plugin-jsx-a11y`:** ESLint 9 أصبح غير مدعوم، و jsx-a11y لا يعلن دعم ESLint 10. سيُعوَّض فحص إمكانية الوصول بـ axe في E2E.
2. **`httpx2` 2.17.0 بدل `httpx`:** Starlette 1.10 أعلن هجر httpx في TestClient.
3. **رفض حزمة `cn` (0.5.x):** الإبقاء على clsx + tailwind-merge. يجب تكرار الاستبدال بعد كل `shadcn add`.
4. **تعطيل القياس عن بُعد المدمج في FastAPI صراحةً**، مع اختبار يثبت ذلك.
5. **الإبقاء على منع GPL/AGPL في التشغيل** رغم أن التوزيع غير تجاري (احتياط).
6. **عميل fetch يستخدم `window.location.origin`:** بقي نفس الأصل، وأصبح قابلاً للاختبار خارج المتصفح.

---

## 5. القيود والمخاطر المعروفة

- **لا تحقق على Windows** حتى الآن:
  - لم تُشغَّل سكربتات PowerShell.
  - لم يُتحقق من FTS5 في CPython لـ Windows.
  - لم يُبنَ المشروع على Windows.
- **CI على GitHub لم يُشغَّل.** إصدارات actions (checkout/setup-python/setup-node v7) أُخذت من GitHub API، لكن الـ workflow نفسه لم يُنفذ.
- `scripts/dev.sh` لم يُشغَّل كسكربت. شُغّل مكوّناه (الخادم و Vite) يدوياً بنجاح.
- `mypy` يغطي `app` فقط، لا `tests` ولا `scripts`.
- لا يوجد حد أدنى إلزامي للتغطية في CI بعد. القيمة الحالية 85% تُعرض فقط.
- **لا طبقة أمن بعد**، فهي ضمن Phase 2:
  - غير موجود: Host/Origin، والرمز لكل تشغيل، و CSRF، و CSP، و Problem Details.
  - الخادم الحالي مقيد بـ loopback فقط.
- خادم Vite في الـ sandbox شُغّل بـ `DG_DEV_HOST=0.0.0.0` **لغرض المعاينة فقط**. القيمة الافتراضية `127.0.0.1`، والمنتج لا يستخدم Vite أصلاً.
- اختبار المتصفح نُفذ بسكربت مؤقت خارج المستودع. حزمة Playwright E2E تُضاف رسمياً في Phase 4 (`e2e/`).
- بيئة الـ sandbox محدودة الذاكرة (1.9GiB)، و `/tmp` فيها tmpfs. ESLint قُتل مرتين (OOM) عند تشغيل نسخة CI داخل `/tmp`، ونجح بعد نقلها إلى القرص. هذا قيد بيئة لا عيب في المشروع، لكنه يعني أن ESLint بأنواع كاملة يحتاج قرابة 1GB.
- ما زال مفتوحاً من Phase 0:
  - R-01: قبول Excel للملفات المرقعة.
  - Q-05: الحد الأقصى للحجم ومواصفات العتاد.
  - Q-12: البند 4 الفارغ.
  - فجوات اتساق صغيرة في `TESTING_STRATEGY.md`: اسم مجلد `golden_excel/`، واختبارا `alembic check` و `PRAGMA foreign_keys`. ستُعالج في Phase 2 عند إضافة قواعد البيانات.

---

## 6. خطوات الاعتماد قبل Phase 2

1. رفع المستودع إلى GitHub (أو خادم git داخلي) وتشغيل `ci.yml`. المطلوب نجاح مهمتي ubuntu و windows.
2. على جهاز Windows + Excel 365:
   - تشغيل `scripts\windows\setup.ps1` وتسجيل ناتج `probe_sqlite()` (FTS5/JSON).
   - تشغيل `npm run build` ثم `backend\.venv\Scripts\python -m app` وفتح `http://127.0.0.1:8765`.
3. تزويدنا بمواصفات الجهاز المرجعي (أنوية/ذاكرة/قرص) والحد الأقصى المتوقع لحجم الملف وعدد الصفوف (Q-05).
4. اعتماد ADR-032…034.
5. توضيح البند 4 (Q-12) أو إسقاطه رسمياً.
